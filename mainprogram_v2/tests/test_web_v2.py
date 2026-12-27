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

# ---- penjelasan skor
def ski(A):
    if not os.path.exists(CHECK): pytest.skip('web_model_check.npz not found')
    d = np.load(CHECK); return [(int(u), int(j), float(t), float(b), None if np.isnan(m) else float(m)) for u, j, t, b, m in zip(d['usia'], d['sex'], d['tb'], d['bb'], d['mp'])]
def test_explanations_add_up_to_the_score_on_all_ski_children(A):
    M, n = A.trained_model, 0
    for u, j, t, b, m in ski(A):
        z = [A.normalise(v, u, j, k, M) for v, k in ((t, 'tb'), (b, 'bb'))]; x = A.explain(u, j, *z, m, M); s = A.defuzzify_sugeno(A.evaluate_rules(A.fuzzify(u, *z, m, j, M['_mf']), M['_cons']))
        if x is None: assert s == A.FALLBACK; continue
        assert abs(sum(r['sumbangan'] for r in x['aturan']) - s) <= .005 * (len(x['aturan']) + 1) + 1e-9
        assert abs(x['skor_acuan'] + sum(q['poin'] for q in x['masukan']) - s) <= .025 and len(x['masukan']) == (2 if m is None else 3); n += 1
    assert n > 1600
def test_reference_child_has_no_contributions(A):
    for a, j in itertools.product(range(60), (1, 2)): assert all(q['poin'] == 0 for q in A.explain(a, j, 0., 0., 6., A.trained_model)['masukan'])
def test_shapley_matches_a_hand_worked_game(A):
    v = {(): 0, ('a',): 10, ('b',): 20, ('a', 'b'): 50}; assert A.shapley(lambda s: v[tuple(sorted(s))], ['a', 'b']) == {'a': 20., 'b': 30.}
def test_height_boundary_really_flips_and_is_nearest(A):
    M, n = A.trained_model, 0
    for a, z in itertools.product((3, 11, 23, 24, 40, 57), np.arange(-4, 1.1, .5)):
        p = A.who_lookup[(2, a)]; t, w = round(p['M'] * (1 + z * p['S']), 1), typical_weight(A, a, 2); r = run(A, a, 2, t, w); q = r['penjelasan']['batas_tinggi']
        if q is None: continue
        n += 1; assert run(A, a, 2, q['tinggi'], w)['fuzzy_label'] == q['menjadi'] != r['fuzzy_label'] and q['dekat'] == any('dekat batas' in c for c in r['catatan'])
        for d in (1, -1):
            if q['selisih'] > .1: assert run(A, a, 2, round(t + d * (q['selisih'] - .1), 1), w)['fuzzy_label'] == r['fuzzy_label']
    assert n > 20
@pytest.mark.parametrize('mp', ['-1', '0', '6'])
def test_result_page_explains_the_score(cl, mp):
    t = cl.post('/predict', data={**OK, 'tb': '70', 'mpasi': mp}).text; assert 'Mengapa skornya' in t and 'Aturan yang menentukan skor' in t and ('MP-ASI tidak diketahui' in t) == (mp == '-1')

# ---- segel riwayat
def fill(cl, n=4):
    for i in range(n): cl.post('/predict', data={**OK, 'nama': f'Anak "{i}", á', 'tb': str(70 + i)})
def lines(A): return open(A.HISTORY_CSV, encoding='utf-8', newline='').read().splitlines(keepends=True)
def put(A, x): open(A.HISTORY_CSV, 'w', encoding='utf-8', newline='').writelines(x)
def test_untouched_history_is_intact(A, cl):
    fill(cl); c = A.check_history(); assert c['utuh'] and c['bersegel'] == 4 and 'Riwayat utuh' in cl.get('/history').text and len(A.get_history()) == 4
@pytest.mark.parametrize('how', ['edit', 'delete', 'swap', 'insert', 'unseal'])
def test_tampering_is_seen_and_blocks_retrain(A, cl, how):
    fill(cl, 6); x = lines(A)
    if how == 'edit': x[2] = x[2].replace(',71.0,', ',91.0,'); assert '91.0' in x[2]
    if how == 'delete': del x[2]
    if how == 'swap': x[2], x[3] = x[3], x[2]
    if how == 'insert': x.insert(3, x[2])
    if how == 'unseal': x[2] = x[2].rsplit(',', 1)[0] + '\r\n'
    put(A, x); c = A.check_history(); assert not c['utuh'] and c['berubah'][0] in (2, 3); assert 'pernah diubah' in cl.get('/history').text
    b = open(A.MODEL_PATH, 'rb').read(); r = cl.post('/retrain').get_json(); assert not r['success'] and 'diubah di luar aplikasi' in r['message'] and open(A.MODEL_PATH, 'rb').read() == b
    fill(cl, 1); assert not A.check_history()['utuh']
def test_checkpoint_shows_deleted_last_row_and_silent_reseal(A, cl):
    fill(cl); r = cl.post('/history/titik-segel'); assert r.status_code == 200 and set(r.get_json()) == {'baris', 'segel', 'waktu'} and 'Anak' not in r.text
    fill(cl, 1); x = lines(A); assert A.check_history()['titik_cocok'] and A.check_history()['utuh']
    put(A, x[:-2]); c = A.check_history(); assert not c['berubah'] and c['titik_tidak_cocok'] and not c['utuh']
    y = [q.replace(',71.0,', ',91.0,') for q in x]; prev, out = A.GENESIS, [y[0]]
    for q in csv.reader(y[1:]): prev = A._seal(prev, q[:16]); b = io.StringIO(); csv.writer(b).writerow(q[:16] + [prev]); out.append(b.getvalue())
    put(A, out); c = A.check_history(); assert not c['berubah'] and c['titik_tidak_cocok'] and not c['utuh']
def test_no_checkpoint_for_empty_history(A, cl): assert cl.post('/history/titik-segel').status_code == 302 and A.write_checkpoint() is None
def test_old_history_without_seals_still_works_and_is_covered(A, cl):
    fill(cl, 3); old = [q.rsplit(',', 1)[0] + '\r\n' for q in lines(A)]; put(A, old); assert A.check_history()['utuh'] and A.check_history()['tanpa_segel'] == 3
    fill(cl, 2); c = A.check_history(); assert c['utuh'] and (c['tanpa_segel'], c['bersegel']) == (3, 2) and len(A.get_history()) == 5 and all(q['nama'].startswith('Anak') for q in A.get_history())
    x = lines(A); x[1] = x[1].replace(',70.0,', ',90.0,'); put(A, x); assert not A.check_history()['utuh']
def test_reseal_after_a_legitimate_correction(A, cl):
    fill(cl); A.write_checkpoint(); x = lines(A); del x[2]; put(A, x); A.reseal_history(); f = os.listdir(A.HISTORY_DIR)
    assert A.check_history()['utuh'] and len(A.get_history()) == 3 and any(q.startswith('history_backup_') for q in f) and any(q.startswith('arsip_titik') for q in f)
def test_parallel_saves_keep_the_chain(A):
    import threading as th
    d = dict(nama='x', usia=12, jk=1, tb=75., bb=9000., pbl=49., mpasi=6.); r = run(A, 12, 1, 75., 9000.); t = [th.Thread(target=lambda: [A.save_to_history(d, r) for _ in range(5)]) for _ in range(6)]
    [q.start() for q in t]; [q.join() for q in t]; c = A.check_history(); assert c['utuh'] and c['bersegel'] == 30
