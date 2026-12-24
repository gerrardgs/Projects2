"""Automated tests of the STUNTOR web app v2, always on a temporary COPY. Run from Projects2/mainprogram_v2 : python -m pytest tests -q"""
import contextlib, csv, importlib.util, io, itertools, json, os, re, shutil, sys
import numpy as np, pytest
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRAIN = os.environ.get('STUNTOR_TRAIN_DIR', os.path.join(os.path.dirname(APP), 'train'))
CHECK = os.environ.get('STUNTOR_CHECK', os.path.join(TRAIN, 'part5', 'results', 'web_model_check.npz'))
_n = itertools.count()
def load(root):
    name = f'fv{next(_n)}'; spec = importlib.util.spec_from_file_location(name, os.path.join(root, 'fuzzymain.py')); m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    with contextlib.redirect_stdout(io.StringIO()): spec.loader.exec_module(m)
    return m
@pytest.fixture()
def A(tmp_path):
    r = tmp_path / 'mainprogram_v2'; shutil.copytree(APP, r, ignore=shutil.ignore_patterns('history', '__pycache__', 'tests')); os.symlink(os.path.abspath(TRAIN), tmp_path / 'train'); return load(str(r))
@pytest.fixture()
def cl(A): return A.app.test_client()
OK = dict(nama='Uji', usia='12', jk='1', tb='75', bb='9000', pbl='49', mpasi='6')
def nrows(A): return len(list(csv.reader(open(A.HISTORY_CSV, encoding='utf-8')))) if os.path.exists(A.HISTORY_CSV) else 0
def run(A, usia, jk, tb, bb, mp=6.): return A.predict(usia, jk, tb, bb, 49., mp, A.trained_model, A.who_lookup)
def typical_weight(A, usia, jk):
    r = A.trained_model['reference'][str(jk)]['bb']; return r['b0'] + r['b1'] * usia ** .5

def test_pages_and_links(cl):
    for u in ['/', '/form', '/history', '/api/model-info']: assert cl.get(u).status_code == 200, u
    for u in ['/', '/form', '/history']:
        for h in set(re.findall(r'href="(/[^"#]*)"', cl.get(u).text)): assert cl.get(h).status_code == 200, (u, h)
    assert cl.get('/tidak-ada').status_code == 404 and cl.get('/predict').status_code == 405
def test_form_prediction_saves_one_row(A, cl):
    r = cl.post('/predict', data=OK); assert r.status_code == 200 and 'Priority Flag:' in r.text and nrows(A) == 2 and 'Uji' in cl.get('/history').text
@pytest.mark.parametrize('mp', ['-1', '0', '0.25', '12'])
def test_every_kind_of_feeding_option_renders(cl, mp): assert 'Priority Flag:' in cl.post('/predict', data={**OK, 'mpasi': mp}).text
def test_api_equals_form_logic(A, cl): assert cl.post('/api/predict', json=OK).get_json() == run(A, 12, 1, 75., 9000.)
BAD = [dict(usia='60'), dict(usia='-1'), dict(usia='12.5'), dict(usia='200'), dict(jk='3'), dict(mpasi='13'), dict(mpasi='-2'), dict(mpasi='50'), dict(tb=''), dict(tb='abc'), dict(tb='nan'), dict(tb='inf'), dict(tb='-5'), dict(tb='750'), dict(bb='9'), dict(bb='nan'), dict(pbl='0')]
@pytest.mark.parametrize('bad', BAD)
def test_invalid_input_rejected_by_form_and_api(A, cl, bad):
    r = cl.post('/predict', data={**OK, **bad}); assert r.status_code == 200 and 'Priority Flag:' not in r.text and 'Periksa kembali' in r.text
    assert cl.post('/api/predict', json={**OK, **bad}).status_code == 400 and nrows(A) == 0
def test_api_bad_bodies(cl):
    assert cl.post('/api/predict', data='bukan json', content_type='text/plain').status_code == 400
    for b in ([], 'x', {}, {**OK, 'usia': None}, {**OK, 'usia': True}, {**OK, 'tb': [1]}): assert cl.post('/api/predict', json=b).status_code == 400
def test_web_equals_training_code_on_all_ski_children(A):
    if not os.path.exists(CHECK): pytest.skip('web_model_check.npz not found')
    d = np.load(CHECK); n = 0
    for u, j, t, b, m, s in zip(d['usia'], d['sex'], d['tb'], d['bb'], d['mp'], d['s']):
        if u in (0, 59): continue            # the app evaluates the age sets at 1 and 58 months there
        z = [A.normalise(v, int(u), int(j), k, A.trained_model) for v, k in ((t, 'tb'), (b, 'bb'))]
        f = A.evaluate_rules(A.fuzzify(int(u), *z, None if np.isnan(m) else m, int(j), A.trained_model['_mf']), A.trained_model['_cons']); assert abs(A.defuzzify_sugeno(f) - s) < 0.0051; n += 1
    assert n > 1500
def test_who_medians_give_zero(A):
    assert len(A.who_lookup) == 122
    for (jk, m), p in A.who_lookup.items(): assert A.get_zscore_ukur(jk, m, p['M'], A.who_lookup)[0] == 0
def test_rule_fires_at_every_age_and_option(A):
    for a, jk, (_, mp) in itertools.product(range(60), (1, 2), A.MPASI_OPTIONS):
        r = run(A, a, jk, A.who_lookup[(jk, a)]['M'], typical_weight(A, a, jk), float(mp)); assert r['rules_fired'] > 0 and 0 <= r['risk_score'] <= 100 and (r['fuzzy_label'] == 'Normal') == (r['priority_flag'] == 'Normal')
def test_severely_short_child_flagged_at_every_age(A):
    bad = [(jk, a) for jk in (1, 2) for a in range(60) for p in [A.who_lookup[(jk, a)]] if run(A, a, jk, p['M'] * (1 - 4 * p['S']), typical_weight(A, a, jk))['fuzzy_label'] != 'Stunting']; assert bad == [], bad
def test_median_height_child_not_flagged_at_any_age(A):
    bad = [(jk, a) for jk in (1, 2) for a in range(60) if run(A, a, jk, A.who_lookup[(jk, a)]['M'], typical_weight(A, a, jk))['fuzzy_label'] == 'Stunting']; assert bad == [], bad
def test_not_yet_fed_is_on_time_before_six_months_and_late_after(A):
    assert [A.feeding_premise(*q) for q in ((-1, 3), (0, 3), (0, 6), (0, 9), (0, 40), (0.25, 3), (7, 20))] == [None, 6., 6., 9., 12., .25, 7.]
def test_flag_has_no_hole(A): assert all((A.get_priority_flag(s / 100) == 'Normal') == (s <= 2250) for s in range(10001))
def test_warning_shown_when_fuzzy_and_who_disagree(A, cl):
    seen = 0
    for a, z in itertools.product(range(1, 59, 3), np.arange(-4, 1.01, .1)):
        p = A.who_lookup[(1, a)]; r = run(A, a, 1, round(p['M'] * (1 + z * p['S']), 1), typical_weight(A, a, 1)); d = r['fuzzy_label'] != r['label_ukur']; assert d == any('berbeda dari standar WHO' in c for c in r['catatan']); seen += d
    assert seen > 0
def test_severe_who_case_never_shown_without_warning(A):
    for jk, a in itertools.product((1, 2), range(60)):
        p = A.who_lookup[(jk, a)]; r = run(A, a, jk, round(p['M'] * (1 - 4 * p['S']), 1), typical_weight(A, a, jk)); assert r['klasifikasi_risiko'] == 'Stunting Berat' and (r['priority_flag'] == 'STUNTING HIGH' or any('stunting berat' in c for c in r['catatan']))
def test_xss_is_escaped(cl):
    r = cl.post('/predict', data={**OK, 'nama': '<script>alert(1)</script>'}); assert '<script>alert(1)' not in r.text and '<script>alert(1)' not in cl.get('/history').text
def test_history_missing_or_empty(A, cl):
    assert cl.get('/history').status_code == 200; open(A.HISTORY_CSV, 'w').close(); assert cl.get('/history').status_code == 200
def test_wrong_or_missing_model_stops_the_app(A, tmp_path):
    with pytest.raises(FileNotFoundError): A.load_trained_model(str(tmp_path / 'x.json'))
    f = tmp_path / 'old.json'; f.write_text(json.dumps({'mf_params': {}}))
    with pytest.raises(ValueError): A.load_trained_model(str(f))
def test_server_defaults_are_safe():
    s = open(os.path.join(APP, 'fuzzymain.py'), encoding='utf-8').read(); assert 'debug=True' not in s and "'127.0.0.1')" in s
def test_retrain_only_from_this_computer(cl):
    assert cl.post('/retrain', environ_overrides={'REMOTE_ADDR': '10.0.0.5'}).status_code == 403 and cl.post('/retrain', headers={'Origin': 'http://evil.example'}).status_code == 403
def test_retrain_refuses_short_history(A, cl):
    cl.post('/predict', data=OK); b = open(A.MODEL_PATH, 'rb').read(); r = cl.post('/retrain').get_json(); assert not r['success'] and open(A.MODEL_PATH, 'rb').read() == b
def _retrain(A, cl, monkeypatch, worse):
    pytest.importorskip('deap')
    for i in range(6): cl.post('/predict', data={**OK, 'tb': str(70 + i)})
    old = open(A.MODEL_PATH, 'rb').read(); f = A.auto_retrain; n = []
    monkeypatch.setattr(A, '_flag_metrics', lambda m, r: n.append(1) or {'f1': .5 if len(n) == 1 else (.3 if worse else .6), 'sensitivity': .9, 'specificity': .9})
    monkeypatch.setattr(A, 'auto_retrain', lambda: f(quick=True)); return old, cl.post('/retrain').get_json()
def test_retrain_better_model_is_used_and_old_one_backed_up(A, cl, monkeypatch):
    old, r = _retrain(A, cl, monkeypatch, False); assert r['success'], r; bk = [f for f in os.listdir(A.MODEL_DIR) if f.startswith('backup_')]
    assert len(bk) == 1 and open(os.path.join(A.MODEL_DIR, bk[0]), 'rb').read() == old and open(A.MODEL_PATH, 'rb').read() != old
    for v in A.trained_model['_mf'].values():
        for t, p in v.values(): assert list(p) == sorted(p)
    assert A.trained_model['trained_on']['from_history'] == 6 and cl.post('/predict', data=OK).status_code == 200
def test_retrain_worse_model_is_not_used(A, cl, monkeypatch):
    old, r = _retrain(A, cl, monkeypatch, True); assert not r['success'] and 'tidak dipakai' in r['message'] and open(A.MODEL_PATH, 'rb').read() == old
