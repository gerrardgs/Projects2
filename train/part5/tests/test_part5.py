"""
Automated tests for Part 5. Run from the part5 folder:

    STUNTOR_RAW=<Individu_balita_2023_merged.csv> STUNTOR_RUMAH=<rumahtangga.csv> STUNTOR_ZS=<zs folder> \
    STUNTOR_TRAIN=<folder with fuzzytrainv2.py>  python -m pytest tests -q

Defaults assume the layout Projects2/train/part5. Tests that need a missing file are skipped, never passed silently.
"""
import inspect, os, sys
import numpy as np, pandas as pd, pytest
HERE = os.path.dirname(os.path.abspath(__file__)); P4 = os.path.dirname(HERE); TRAIN = os.environ.get('STUNTOR_TRAIN', os.path.dirname(P4))
sys.path.insert(0, P4); sys.path.insert(1, TRAIN)
import part5_base as B, part5_norm as N, part5_train as T, part5_experiments as E, part5_data as D
from sklearn.metrics import roc_auc_score, f1_score, cohen_kappa_score, brier_score_loss

RAW = os.environ.get('STUNTOR_RAW', os.path.join(TRAIN, 'dataset', 'Individu_balita_2023_merged.csv'))
RUM = os.environ.get('STUNTOR_RUMAH', os.path.join(TRAIN, 'dataset', 'rumahtangga.csv'))
ZS = os.environ.get('STUNTOR_ZS', os.path.join(TRAIN, 'zs'))

@pytest.fixture(scope='module')
def frame():
    if not os.path.exists(RAW): pytest.skip('raw data not found')
    who = {k: f'{ZS}/{v}.xlsx' for k, v in dict(boys_0_24='boys02', boys_24_60='boys25', girls_0_24='girls02', girls_24_60='girls25').items()}
    return D.build_frame(RAW, RUM if os.path.exists(RUM) else None, who)

@pytest.fixture(scope='module')
def P(frame): return D.population(frame, 'P389')

@pytest.fixture(scope='module')
def F():
    return pytest.importorskip('fuzzytrainv2')

def rnd_genes(rng): return np.array([rng.uniform(lo, hi) if hi > lo else lo for lo, hi in B.GENE_BOUNDS])
def rnd_X(rng, n):
    return dict(usia=rng.integers(0, 60, n).astype(float), tb=rng.uniform(-8, 9, n), bb=rng.uniform(-8, 9, n),
                mp=rng.choice([0, .25, .5, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], n).astype(float), sex=rng.integers(1, 3, n))

# ---------------------------------------------------------------- structure
def test_rule_grid_and_gene_layout():
    assert len({r[:4] for r in B.RULES}) == 108
    assert len(B.INIT_GENES) == 77 and np.all(B.LO <= B.INIT_GENES) and np.all(B.INIT_GENES <= B.HI)
    assert B.FREE.sum() == 53

def test_only_height_and_weight_genes_differ_from_original(F):
    other = np.r_[0:11, 65:77]
    assert np.allclose(B.INIT_GENES[other], np.array(F.encode_initial(), float)[other])
    assert np.allclose(B.GENE_BOUNDS[other], np.array(F.GENE_BOUNDS, float)[other])

# ---------------------------------------------------------------- inference
def test_vectorised_inference_equals_original_scalar_code(F):
    rng = np.random.default_rng(0)
    for _ in range(25):
        g = rnd_genes(rng); mf = F.decode_individual(list(g)); X = rnd_X(rng, 60); s, _ = B.forward(g, X); fl = T.flag_vec(s)
        names = ['Normal', 'STUNTING LOW', 'STUNTING MEDIUM', 'STUNTING HIGH']
        for i in range(60):
            r, f, b = F.fuzzy_infer_single(X['usia'][i], X['tb'][i], X['bb'][i], X['mp'][i], int(X['sex'][i]), mf)
            assert abs(r - s[i]) < 0.0051, (r, s[i]); assert names[fl[i]] == f or abs(s[i] - round(s[i], 2)) > 0.0049

def test_flag_equals_original_on_grid(F):
    names = ['Normal', 'STUNTING LOW', 'STUNTING MEDIUM', 'STUNTING HIGH']; g = np.round(np.arange(0, 100.005, 0.01), 2)
    assert [names[i] for i in T.flag_vec(g)] == [F.get_priority_flag(float(v)) for v in g]

def test_scores_bounded_and_finite_for_extreme_inputs():
    rng = np.random.default_rng(1); X = rnd_X(rng, 500); X['tb'][:50] = 1e6; X['tb'][50:100] = -1e6; X['bb'][100:150] = -1e6; X['bb'][150:200] = 1e6
    s, _ = B.forward(B.INIT_GENES, X); assert np.isfinite(s).all() and s.min() >= 10 - 1e-9 and s.max() <= 90 + 1e-9

def test_known_gap_at_age_0_and_59():
    X = dict(usia=np.array([0., 1., 58., 59.]), tb=np.zeros(4), bb=np.zeros(4), mp=np.full(4, 6.), sex=np.ones(4, int))
    ok = B.forward(B.INIT_GENES, X)[1]['ok']; assert list(ok) == [False, True, True, False]   # documented limitation

def test_lower_height_index_never_lowers_expert_score():
    z = np.linspace(-6, 0, 61); n = len(z)
    for sx in (1, 2):
        for age in (3., 12., 20.):
            X = dict(usia=np.full(n, age), tb=z, bb=np.zeros(n), mp=np.full(n, 6.), sex=np.full(n, sx))
            assert np.all(np.diff(B.forward(B.INIT_GENES, X)[0]) <= 1e-9)

# ---------------------------------------------------------------- gradients and training
def test_analytic_gradients_match_finite_differences():
    rng = np.random.default_rng(2); worst = 0; checked = 0
    for _ in range(4):
        g = B.clip_repair(rnd_genes(rng)); X = rnd_X(rng, 40); C = rng.uniform(5, 95, 108); r = rng.normal(size=40)
        s, c = B.forward(g, X, C, grad=True); dg, dC = B.backward(c, r); f = lambda gg, cc: float(r @ B.forward(gg, X, cc)[0])
        for j in np.where(B.FREE)[0]:
            h = 1e-6 * (B.HI[j] - B.LO[j]); a, b = g.copy(), g.copy(); a[j] += h; b[j] -= h
            fp, f0, fm = f(a, C), f(g, C), f(b, C); fd = (fp - fm) / (2 * h); one = ((fp - f0) / h, (f0 - fm) / h)
            if abs(one[0] - one[1]) * (B.HI[j] - B.LO[j]) > 1e-2: continue          # a kink (min or trapezoid corner)
            worst = max(worst, abs(fd - dg[j]) * (B.HI[j] - B.LO[j])); checked += 1
        for j in rng.choice(108, 15, replace=False):
            a, b = C.copy(), C.copy(); a[j] += 1e-3; b[j] -= 1e-3
            assert abs((f(g, a) - f(g, b)) / 2e-3 - dC[j]) < 1e-6
    assert checked > 150 and worst < 5e-2, (checked, worst)

def test_training_lowers_loss_and_respects_constraints(P):
    X = N.apply(D.as_X(P), N.fit_ref(D.as_X(P))); m = T.train_anfis(B.INIT_GENES, X, P.y.values, iters=80)
    assert m['hist'][-1] < m['hist'][0]; assert np.all((m['g'] >= B.LO) & (m['g'] <= B.HI)) and np.all((m['C'] >= 0) & (m['C'] <= 100))
    for sets in B.SETS.values():
        for g0, t in sets: assert np.all(np.diff(m['g'][g0:g0 + (3 if t == 'tri' else 4)]) >= 0)

# ---------------------------------------------------------------- data and leakage
def test_population_and_labels(P):
    assert len(P) == 389 and int(P.y.sum()) == 64 and P.usia.max() < 24
    f = os.path.join(TRAIN, 'trainfile', 'dataset_final.csv')
    if not os.path.exists(f): pytest.skip('dataset_final.csv not found')
    f = pd.read_csv(f); assert np.allclose(f.tinggi_badan_cm, P.tb) and np.array_equal((f.label_who_ukur == 'Stunting').astype(int).values, P.y.astype(int).values)

def test_folds_are_disjoint_by_cluster_and_complete(P):
    for r in range(3):
        fs = [f for f in E.make_folds(P, 3, 5) if f[0] == r]; seen = np.concatenate([f[3] for f in fs]); assert sorted(seen) == list(range(len(P)))
        for _, _, tr, te in fs:
            assert not set(P.psu.values[tr]) & set(P.psu.values[te]); assert not set(P.IDRT.values[tr]) & set(P.IDRT.values[te])
            assert set(P.sex.values[tr]) == {1, 2} and 0 < P.y.values[te].sum() < len(te)

def test_reference_uses_no_label_and_no_test_row(P):
    assert list(inspect.signature(N.fit_ref).parameters) == ['X']; assert set(D.as_X(P)) == {'usia', 'tb', 'bb', 'mp', 'sex'}
    X = D.as_X(P); _, _, tr, te = E.make_folds(P, 1, 5)[0]; ref = N.fit_ref(E._sub(X, tr))
    X2 = {k: v.copy() for k, v in X.items()}; X2['tb'][te] += 50; X2['bb'][te] += 5000; assert N.fit_ref(E._sub(X2, tr)) == ref

CFG = dict(seeds=(42,), pop=12, gen=3, iters=25, n_rep=1, k=5, grid=(0.5,), m=1)
def _fold(P, y):
    X = D.as_X(P); E._G.update(X=X, y=y, cfg=CFG, g=pd.factorize(P.psu)[0]); return E.fold_main(E.make_folds(P, 1, 5)[0])

def test_test_labels_do_not_influence_predictions_and_runs_repeat(P):
    y = P.y.values.astype(int); a = _fold(P, y); te = a[2]; y2 = y.copy(); y2[te] = 1 - y2[te]; b = _fold(P, y2); c = _fold(P, y)
    for arm in a[3]:
        assert np.array_equal(a[3][arm]['s'], b[3][arm]['s']) and np.array_equal(a[3][arm]['p'], b[3][arm]['p']), arm
        assert np.array_equal(a[3][arm]['s'], c[3][arm]['s']), arm

def test_negative_control_shuffled_labels(P):
    au = []
    for seed in range(4):
        y = np.random.default_rng(seed).permutation(P.y.values.astype(int)); s = np.zeros(len(y))
        for _, _, tr, te in E.make_folds(P, 1, 5):
            X = D.as_X(P); ref = N.fit_ref(E._sub(X, tr)); Xn = N.apply(X, ref)
            m = T.train_anfis(B.INIT_GENES, E._sub(Xn, tr), y[tr], iters=100); s[te] = T.predict(m, E._sub(Xn, te))[0]
        au.append(roc_auc_score(y, s))
    assert 0.40 < np.mean(au) < 0.60, au

# ---------------------------------------------------------------- metrics
def test_metrics_against_sklearn(P):
    rng = np.random.default_rng(3); y = P.y.values.astype(int); s = np.round(rng.uniform(0, 100, len(y)), 1); p = rng.uniform(0.01, 0.99, len(y))
    m = E.metrics_one(y, s, p, P.haz.values, P.sev.values, 50.0); pred = T.binary_from_score(s)
    assert np.isclose(m['auroc'], roc_auc_score(y, s)) and np.isclose(m['f1'], f1_score(y, pred)) and np.isclose(m['brier'], brier_score_loss(y, p))
