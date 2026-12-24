"""Functional tests of the STUNTOR web app, run on a COPY (fresh copy per test; the user's files are never touched).
Tests named test_F_* state desired behaviour that the app does NOT have on 23 December 2026: they are expected to fail until the app is fixed."""
import csv, importlib.util, io, itertools, json, os, shutil, sys, contextlib
import numpy as np, pytest
SRC = os.environ.get('STUNTOR_APP', os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')))  # Projects2
_n = itertools.count()
def load(root):
    name = f'fm{next(_n)}'
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, 'mainprogram', 'fuzzymain.py')); m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    with contextlib.redirect_stdout(io.StringIO()): spec.loader.exec_module(m)
    return m
@pytest.fixture()
def A(tmp_path):
    r = tmp_path / 'app'; shutil.copytree(SRC, r, ignore=shutil.ignore_patterns('part3', 'part4', 'unused', 'node_modules', '.git', '.venv', 'venv', '*.docx', '__pycache__')); m = load(str(r)); m.app.testing = False; m.root = str(r); return m
@pytest.fixture()
def cl(A): return A.app.test_client()
OK = dict(nama='Uji', usia='12', jk='1', tb='75', bb='9000', pbl='49', mpasi='6')
def nrows(A): return len(list(csv.reader(open(A.HISTORY_CSV, encoding='utf-8'))))

def test_pages(cl):
    for u in ['/', '/form', '/history', '/api/model-info']: assert cl.get(u).status_code == 200, u
    assert cl.get('/tidak-ada').status_code == 404 and cl.get('/predict').status_code == 405
def test_links_on_pages_resolve(cl):
    import re
    for u in ['/', '/form', '/history']:
        for h in set(re.findall(r'href="(/[^"#]*)"', cl.get(u).text)): assert cl.get(h).status_code == 200, (u, h)
def test_form_prediction_saves_one_row(A, cl):
    n = nrows(A); r = cl.post('/predict', data=OK); assert r.status_code == 200 and 'Priority Flag:' in r.text and nrows(A) == n + 1
def test_api_equals_form_logic(A, cl):
    j = cl.post('/api/predict', json={**OK}).get_json(); d = A.predict(12, 1, 75., 9000., 49., 6., A.mf_params, A.who_lookup); assert j == d
@pytest.mark.parametrize('bad', [dict(usia='60'), dict(usia='-1'), dict(jk='3'), dict(mpasi='13'), dict(mpasi='-2'), dict(tb=''), dict(tb='abc'), dict(usia='12.5')])
def test_form_rejects_invalid(A, cl, bad):
    n = nrows(A); r = cl.post('/predict', data={**OK, **bad}); assert r.status_code == 200 and 'Priority Flag:' not in r.text and nrows(A) == n
def test_missing_mpasi_override(A):
    for age in range(60):
        r = A.predict(age, 1, 75., 9000., 49., -1., A.mf_params, A.who_lookup); assert (r['fuzzy_label'] == 'Normal') == (age < 6)
def test_all_ages_sexes_options_no_crash(A, cl):
    for age, jk, (lab, mp) in itertools.product(range(60), (1, 2), A.MPASI_OPTIONS):
        r = A.predict(age, jk, 50 + age, 3000 + 200. * age, 49., float(mp), A.mf_params, A.who_lookup)
        assert 0 <= r['risk_score'] <= 100 and r['z_score_ukur'] is not None and (r['fuzzy_label'] == 'Normal') == (r['priority_flag'] == 'Normal')
def test_web_equals_training_code(A):
    sys.path.insert(0, os.path.join(A.root, 'train'))
    with contextlib.redirect_stdout(io.StringIO()): import fuzzytrainv2 as F
    assert A.RULES_108 == F.RULES_108; rng = np.random.default_rng(0)
    for _ in range(3000):
        a = (int(rng.integers(0, 60)), round(float(rng.uniform(40, 125)), 1), float(rng.uniform(1500, 30000)), float(rng.integers(0, 13)), int(rng.integers(1, 3)))
        r, f, b = F.fuzzy_infer_single(*a, A.mf_params); p = A.predict(a[0], a[4], a[1], a[2], 49., a[3], A.mf_params, A.who_lookup); assert (p['risk_score'], p['priority_flag']) == (r, f)
def test_who_medians_give_zero(A):
    assert len(A.who_lookup) == 122
    for (jk, m), p in A.who_lookup.items(): assert A.get_zscore_ukur(jk, m, p['M'], A.who_lookup)[0] == 0
def test_reproduces_saved_metrics(A):
    import pandas as pd
    d = pd.read_csv(A.DATASET_FINAL); y = d.label_who_ukur == 'Stunting'
    p = np.array([A.predict(int(r.usia_bulan), int(r.jenis_kelamin), r.tinggi_badan_cm, r.berat_badan_gram, r.pbl_cm, r.mpasi_bulan, A.mf_params, A.who_lookup)['fuzzy_label'] == 'Stunting' for r in d.itertuples()])
    m = A.trained_model['metrics']['all']; assert (int((p & y).sum()), int((p & ~y).sum()), int((~p & y).sum())) == (m['TP'], m['FP'], m['FN'])
def test_xss_is_escaped(cl):
    r = cl.post('/predict', data={**OK, 'nama': '<script>alert(1)</script>'}); assert '<script>alert(1)' not in r.text; assert '<script>alert(1)' not in cl.get('/history').text
def test_history_missing_or_empty(A, cl):
    os.remove(A.HISTORY_CSV); assert cl.get('/history').status_code == 200; open(A.HISTORY_CSV, 'w').close(); assert cl.get('/history').status_code == 200
def test_default_params_without_model(tmp_path):
    r = tmp_path / 'app'; shutil.copytree(SRC, r, ignore=shutil.ignore_patterns('part3', 'part4', 'unused', 'node_modules', '.git', '.venv', 'venv', '*.docx', '__pycache__')); os.remove(r / 'train/trainfile/trained_model.json'); m = load(str(r)); assert m.app.test_client().post('/predict', data=OK).status_code == 200

# --- checks that state DESIRED behaviour; a failure is a finding
def test_F_api_validates_age(cl): assert cl.post('/api/predict', json={**OK, 'usia': 200}).status_code == 400
def test_F_api_validates_sex(cl): assert cl.post('/api/predict', json={**OK, 'jk': 3}).status_code == 400
def test_F_form_rejects_nan(A, cl): n = nrows(A); cl.post('/predict', data={**OK, 'tb': 'nan'}); assert nrows(A) == n
def test_F_form_rejects_negative_height(A, cl): n = nrows(A); cl.post('/predict', data={**OK, 'tb': '-5'}); assert nrows(A) == n
def test_F_form_rejects_impossible_height(A, cl): n = nrows(A); cl.post('/predict', data={**OK, 'tb': '750'}); assert nrows(A) == n
def test_api_bad_json_is_4xx(cl): assert 400 <= cl.post('/api/predict', data='bukan json', content_type='text/plain').status_code < 500
def test_F_rule_fires_at_every_age(A):
    bad = [a for a in range(60) if A.predict(a, 1, A.who_lookup[(1, a)]['M'], 3500 + 250. * a, 49., 6., A.mf_params, A.who_lookup)['rules_fired'] == 0]; assert bad == [], bad
def test_F_median_height_child_not_flagged(A):
    bad = [(jk, a) for jk in (1, 2) for a in range(60) if A.predict(a, jk, A.who_lookup[(jk, a)]['M'], 9000. if a > 8 else 8000., 49., 6., A.mf_params, A.who_lookup)['fuzzy_label'] == 'Stunting']; assert bad == [], bad
def test_F_severely_short_child_flagged(A):
    bad = []
    for jk in (1, 2):
        for a in range(12, 60):
            p = A.who_lookup[(jk, a)]; h = p['M'] * (1 - 4 * p['S'])
            if A.predict(a, jk, h, 10000., 49., 6., A.mf_params, A.who_lookup)['fuzzy_label'] != 'Stunting': bad.append((jk, a))
    assert bad == [], (len(bad), 'of 96', bad[:5])
