"""
part5_experiments.py -- repeated PSU-grouped cross-validation of the ablation arms, metrics with
cluster-bootstrap CIs, and the missing-premise comparison.
"""
import numpy as np, pandas as pd, multiprocessing as mp_
from concurrent.futures import ProcessPoolExecutor
from scipy.stats import rankdata
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import average_precision_score
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
import part5_base as B
import part5_norm as N
import part5_train as T

_G = {}          # filled by the driver before the pool forks

# ----------------------------------------------------------------------------- metrics
def auroc(y, s):
    n1 = int(y.sum()); n0 = len(y) - n1
    if n1 == 0 or n0 == 0: return np.nan
    r = rankdata(s); return (r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)

def logit(p): p = np.clip(p, 1e-4, 1 - 1e-4); return np.log(p / (1 - p))

def calib(y, p, iters=50):
    """Intercept and slope of logistic recalibration y ~ a + b*logit(p) (damped Newton, tiny ridge on the slope)."""
    z = logit(p); X = np.stack([np.ones_like(z), z], 1); th = np.array([0.0, 1.0]); lam = np.array([0.0, 1e-4])
    def nll(t):
        eta = X @ t; return np.sum(np.logaddexp(0, eta) - y * eta) + 0.5 * np.sum(lam * t * t)
    cur = nll(th)
    for _ in range(iters):
        q = 1 / (1 + np.exp(-np.clip(X @ th, -30, 30))); W = q * (1 - q) + 1e-9
        g = X.T @ (q - y) + lam * th; H = (X * W[:, None]).T @ X + np.diag(lam) + 1e-9 * np.eye(2)
        st = np.linalg.solve(H, g); t = 1.0
        while t > 1e-4 and nll(th - t * st) > cur: t /= 2
        th = th - t * st; new = nll(th)
        if abs(cur - new) < 1e-10: break
        cur = new
    return th[0], th[1]

def qwk(flag, sev, K=4):
    O = np.zeros((K, K)); np.add.at(O, (flag, sev), 1)
    E = np.outer(O.sum(1), O.sum(0)) / O.sum(); W = (np.arange(K)[:, None] - np.arange(K)[None, :]) ** 2
    return 1 - (W * O).sum() / (W * E).sum()

def binm(y, pred):
    tp = np.sum((pred == 1) & (y == 1)); fp = np.sum((pred == 1) & (y == 0))
    fn = np.sum((pred == 0) & (y == 1)); tn = len(y) - tp - fp - fn
    prec = tp / (tp + fp) if tp + fp else 0.0; rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return dict(prec=prec, rec=rec, f1=f1, acc=(tp + tn) / len(y), spec=tn / (tn + fp) if tn + fp else 0.0)

METRICS = ['auroc', 'ap', 'brier', 'cal_int', 'cal_slope', 'spearman', 'qwk', 'prec', 'rec', 'f1', 'acc', 'spec', 'f1_y', 'rec_y', 'spec_y']

def metrics_one(y, s, p, haz, sev, thr_y, idx=None, flag=True):
    """thr_y: Youden threshold of the training fold that produced each out-of-fold score (array) or one number.
    flag=False for models whose score is not on the 0-100 risk scale (no 4-level flag): flag metrics are NaN."""
    thr_y = np.broadcast_to(np.asarray(thr_y, float), np.shape(y))
    if idx is not None: y, s, p, haz, sev, thr_y = y[idx], s[idx], p[idx], haz[idx], sev[idx], thr_y[idx]
    m = {}
    m['auroc'] = auroc(y, s); m['ap'] = average_precision_score(y, s) if 0 < y.sum() < len(y) else np.nan
    m['brier'] = np.mean((p - y) ** 2); m['cal_int'], m['cal_slope'] = calib(y, p)
    m['spearman'] = np.corrcoef(rankdata(s), rankdata(-haz))[0, 1]
    if flag:
        fl = T.flag_vec(s); m['qwk'] = qwk(fl, sev)
        b = binm(y, (fl > 0).astype(int)); m.update({k: b[k] for k in ('prec', 'rec', 'f1', 'acc', 'spec')})
    else:
        m.update({k: np.nan for k in ('qwk', 'prec', 'rec', 'f1', 'acc', 'spec')})
    by = binm(y, (s >= thr_y).astype(int)); m['f1_y'], m['rec_y'], m['spec_y'] = by['f1'], by['rec'], by['spec']
    return m

# ----------------------------------------------------------------------------- folds
def make_folds(df, n_rep=3, k=5, seed0=100):
    y = df.y.values.astype(int); g = pd.factorize(df.psu)[0]; out = []
    for r in range(n_rep):
        sg = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed0 + r)
        for f, (tr, te) in enumerate(sg.split(np.zeros(len(y)), y, g)): out.append((r, f, tr, te))
    return out

def youden_thr(s, y):
    o = np.unique(s); best, bt = -9, 22.5
    for t in o:
        pr = s >= t; sens = (pr & (y == 1)).sum() / max((y == 1).sum(), 1); spec = ((~pr) & (y == 0)).sum() / max((y == 0).sum(), 1)
        if sens + spec > best: best, bt = sens + spec, t
    return bt

def _sub(X, i): return {k: v[i] for k, v in X.items()}

# ----------------------------------------------------------------------------- one fold, all arms
def fold_main(task):
    rep, f, tr, te = task
    X, y = _G['X'], _G['y']; cfg = _G['cfg']
    Xtr_raw, Xte_raw, ytr = _sub(X, tr), _sub(X, te), y[tr]
    ref = N.fit_ref(Xtr_raw)                       # PART 5: height and weight references fitted on the training fold only
    Xtr, Xte = N.apply(Xtr_raw, ref), N.apply(Xte_raw, ref)
    out, diag = {}, {'rep': rep, 'fold': f, 'n_tr': len(tr), 'n_te': len(te), 'ref': ref}
    g_ga, fit, seed, fits = T.run_ga_multiseed(Xtr, ytr, seeds=cfg['seeds'], pop_size=cfg['pop'], n_gen=cfg['gen'])
    diag.update(ga_seed=seed, ga_fit=fit, ga_fits=fits, g_ga=[float(v) for v in g_ga])
    def rec(name, s_tr, s_te, p_te, ok_te=None):
        out[name] = dict(s=s_te, p=p_te, thr=youden_thr(s_tr, ytr))
    def plat_arm(name, g, C=None):
        s_tr, _ = B.forward(g, Xtr, C); s_te, c = B.forward(g, Xte, C)
        a, b = T.platt(s_tr, ytr); rec(name, s_tr, s_te, T._sig(a * s_te + b)); diag['fallback_' + name] = int((~c['ok']).sum())
    def grad_arm(name, g0, **kw):
        m = T.train_anfis(g0, Xtr, ytr, iters=cfg['iters'], **kw)
        s_tr, _ = T.predict(m, Xtr); s_te, p_te = T.predict(m, Xte)
        rec(name, s_tr, s_te, p_te); diag['fallback_' + name] = int((~B.forward(m['g'], Xte, m['C'])[1]['ok']).sum())
        diag['dC_' + name] = float(np.abs(m['C'] - m['Ca']).mean()); diag['dC15_' + name] = float((np.abs(m['C'] - m['Ca']) > 15).mean())
        free = B.FREE; rng = np.where(B.HI > B.LO, B.HI - B.LO, 1.0)
        diag['dMF_' + name] = float((np.abs(m['g'] - g0) / rng)[free].mean())
        cm = [m['C'][B.CLASS_ID == c].mean() for c in range(4)]; diag['Cmeans_' + name] = cm
        return m
    plat_arm('A0_init', B.INIT_GENES)
    plat_arm('A1_GA', g_ga)
    grad_arm('B1_grad_only', B.INIT_GENES)
    grad_arm('B2_GA+cons', g_ga, learn_mf=False)
    grad_arm('B2b_GA+MF', g_ga, cons=None)
    grad_arm('B3_FULL', g_ga)
    grad_arm('B3_free_readout', g_ga, b0_mode='free')
    grad_arm('B3_weak', g_ga, lam_c=0.1, lam_m=0.1)
    grad_arm('B3_strong', g_ga, lam_c=2.0, lam_m=2.0)
    grad_arm('B3_vstrong', g_ga, lam_c=8.0, lam_m=8.0)
    # nested choice of the anchor strength (inner PSU-grouped 3-fold CV on the training fold only)
    grp = _G['g'][tr]; best_l, best_sc = None, -1
    sgk = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=0)
    inner = list(sgk.split(np.zeros(len(tr)), ytr, grp))
    for lam in cfg['grid']:
        sc = []
        for itr, iva in inner:
            mi = T.train_anfis(g_ga, _sub(Xtr, itr), ytr[itr], lam_c=lam, lam_m=lam, iters=cfg['iters'])
            sc.append(auroc(ytr[iva], T.predict(mi, _sub(Xtr, iva))[0]))
        if np.mean(sc) > best_sc: best_sc, best_l = np.mean(sc), lam
    diag['lam_nested'] = best_l
    grad_arm('B3_nested', g_ga, lam_c=best_l, lam_m=best_l)
    grad_arm('B4a_no_penalty', g_ga, lam_c=0.0, lam_m=0.0)
    grad_arm('B4b_no_expert_init', g_ga, cons_init='flat', lam_c=0.0)
    grad_arm('B5_class_tied', g_ga, cons='class')
    cols = ['usia', 'sex', 'tb', 'bb', 'mp']
    Mtr = np.stack([Xtr_raw[c] for c in cols], 1).astype(float); Mte = np.stack([Xte_raw[c] for c in cols], 1).astype(float)  # baselines on raw inputs, as in part 3
    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(Mtr, ytr)
    rec('L1_logreg', lr.decision_function(Mtr), lr.decision_function(Mte), lr.predict_proba(Mte)[:, 1])
    hg = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, l2_regularization=1.0, random_state=0).fit(Mtr, ytr)
    rec('L2_hgb', hg.predict_proba(Mtr)[:, 1], hg.predict_proba(Mte)[:, 1], hg.predict_proba(Mte)[:, 1])
    return rep, f, te, out, diag

def run_main_cv(df, cfg, workers=2, folds=None):
    _G['X'] = {'usia': df.usia.values.astype(float), 'tb': df.tb.values.astype(float), 'bb': df.bb.values.astype(float),
               'mp': df.mp.values.astype(float), 'sex': df.sex.values.astype(int)}
    _G['y'] = df.y.values.astype(int); _G['cfg'] = cfg; _G['g'] = pd.factorize(df.psu)[0]
    folds = folds or make_folds(df, cfg['n_rep'], cfg['k'])
    ctx = mp_.get_context('fork')
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex: res = list(ex.map(fold_main, folds))
    n = len(df); arms = list(res[0][3].keys()); R = cfg['n_rep']
    oof = {a: dict(s=np.full((R, n), np.nan), p=np.full((R, n), np.nan), thr=np.full((R, n), np.nan)) for a in arms}
    diags = []
    for rep, f, te, out, diag in res:
        for a in arms:
            oof[a]['s'][rep, te] = out[a]['s']; oof[a]['p'][rep, te] = out[a]['p']; oof[a]['thr'][rep, te] = out[a]['thr']
        diags.append(diag)
    return oof, pd.DataFrame(diags), folds

# ----------------------------------------------------------------------------- summaries
def point_table(oof, df, arms=None):
    y = df.y.values.astype(int); haz = df.haz.values; sev = df.sev.values.astype(int); rows = []
    for a in (arms or list(oof)):
        per = [metrics_one(y, oof[a]['s'][r], oof[a]['p'][r], haz, sev, oof[a]['thr'][r], flag=not a.startswith('L')) for r in range(oof[a]['s'].shape[0])]
        rows.append({'arm': a, **{m: (np.nan if np.all(np.isnan([p[m] for p in per])) else np.nanmean([p[m] for p in per])) for m in METRICS}})
    return pd.DataFrame(rows).set_index('arm')

def boot_table(oof, df, ref_arms=('B3_nested', 'A1_GA'), B_=1000, seed=7, arms=None):
    y = df.y.values.astype(int); haz = df.haz.values; sev = df.sev.values.astype(int)
    g = pd.factorize(df.psu)[0]; G = g.max() + 1; members = [np.where(g == k)[0] for k in range(G)]
    rng = np.random.default_rng(seed); arms = arms or list(oof); R = oof[arms[0]]['s'].shape[0]
    thr = {a: [oof[a]['thr'][r] for r in range(R)] for a in arms}
    store = {a: {m: np.zeros(B_) for m in METRICS} for a in arms}
    for b in range(B_):
        idx = np.concatenate([members[k] for k in rng.integers(0, G, G)])
        for a in arms:
            per = [metrics_one(y, oof[a]['s'][r], oof[a]['p'][r], haz, sev, thr[a][r], idx, flag=not a.startswith('L')) for r in range(R)]
            for m in METRICS:
                v = [p[m] for p in per]; store[a][m][b] = np.nan if np.all(np.isnan(v)) else np.nanmean(v)
    return store

def summarise(store, point, ref_arms=('B3_nested', 'A1_GA', 'B3_FULL'), keys=('auroc', 'ap', 'brier', 'cal_slope', 'spearman', 'qwk', 'f1', 'rec', 'spec', 'f1_y')):
    rows = []
    for a in store:
        r = {'arm': a}
        for m in METRICS:
            lo, hi = (np.nan, np.nan) if np.all(np.isnan(store[a][m])) else np.nanpercentile(store[a][m], [2.5, 97.5]); r[m] = point.loc[a, m]; r[m + '_lo'] = lo; r[m + '_hi'] = hi
        for ref in ref_arms:
            if ref in store and a != ref:
                for m in ('auroc', 'ap', 'brier', 'spearman', 'qwk', 'f1'):
                    d = store[a][m] - store[ref][m]
                    if np.all(np.isnan(d)): continue
                    lo, hi = np.nanpercentile(d, [2.5, 97.5])
                    r[f'd_{m}_vs_{ref}'] = point.loc[a, m] - point.loc[ref, m]; r[f'd_{m}_vs_{ref}_lo'] = lo; r[f'd_{m}_vs_{ref}_hi'] = hi
        rows.append(r)
    return pd.DataFrame(rows).set_index('arm')
