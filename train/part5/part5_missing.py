"""
part5_missing.py -- missing-premise handling INSIDE the fuzzy system versus multiple imputation (MICE).
Premise of interest: mpasi (age at start of complementary feeding), unknown for children coded 'o',
blank, or 'p' above 5 months (and, structurally, for every child >=24 months, to whom I43 is not asked).

Strategies (GA stage is shared and fitted on children with a known premise only, so that the strategies
differ only in the gradient stage and in how an unknown premise enters inference):
  S1_complete_case  gradient stage on known-premise children; unknown-premise test children get no prediction
  S2a_partial       the three mpasi memberships of an unknown child are set to 1 (rule fires on the other
                    three premises; equals averaging the consequents of rules that differ only in mpasi)
  S2b_prior         mpasi memberships set to their mean over known training children (population prior)
  S3_mice           IterativeImputer(BayesianRidge, sample_posterior) fitted on the training fold only,
                    m imputations; one model per imputation; test predictions pooled (mean score / probability)
  S4_app_override   rule of the current web app: mpasi blank -> Normal if age < 6 months, otherwise Stunting
"""
import numpy as np, pandas as pd, multiprocessing as mp_
from concurrent.futures import ProcessPoolExecutor
from sklearn.experimental import enable_iterative_imputer  # noqa
from sklearn.impute import IterativeImputer
from sklearn.linear_model import BayesianRidge
import part5_base as B
import part5_norm as N
import part5_train as T
import part5_experiments as E

_M = {}

def _X(df):
    return {'usia': df.usia.values.astype(float), 'tb': df.tb.values.astype(float), 'bb': df.bb.values.astype(float),
            'mp': df.mp.values.astype(float), 'sex': df.sex.values.astype(int)}

def fold_missing(task):
    rep, f, tr, te = task
    X, y, cfg = _M['X'], _M['y'], _M['cfg']; aux = _M['aux']
    known = ~np.isnan(X['mp'])
    ref = N.fit_ref({k: v[tr] for k, v in X.items()})   # PART 5: height and weight references from the training fold only
    Xn = N.apply(X, ref)                                # normalised copy for the fuzzy models; X (raw) kept for MICE
    sub = lambda idx: {k: v[idx] for k, v in Xn.items()}
    trk = tr[known[tr]]
    g_ga, fit, seed, fits = T.run_ga_multiseed(sub(trk), y[trk], seeds=cfg['seeds'], pop_size=cfg['pop'], n_gen=cfg['gen'])
    Xtr, Xte, ytr = sub(tr), sub(te), y[tr]
    mtr, mte = ~known[tr], ~known[te]
    out = {}
    def put(name, s, p): out[name] = dict(s=s, p=p)
    # S1
    m = T.train_anfis(g_ga, sub(trk), y[trk], iters=cfg['iters'])
    s = np.full(len(te), np.nan); p = np.full(len(te), np.nan)
    kt = ~mte
    s[kt], p[kt] = T.predict(m, {k: v[kt] for k, v in Xte.items()})
    put('S1_complete_case', s, p)
    # S2a
    ov = np.ones((len(tr), 3)); ovt = np.ones((len(te), 3))
    m = T.train_anfis(g_ga, Xtr, ytr, mp_ov=ov, mp_mask=mtr, iters=cfg['iters'])
    s, p = T.predict(m, Xte, ovt, mte); put('S2a_partial', s, p)
    # S2b
    prior = B.mp_memberships(g_ga, X['mp'][trk]).mean(0)
    ov = np.tile(prior, (len(tr), 1)); ovt = np.tile(prior, (len(te), 1))
    m = T.train_anfis(g_ga, Xtr, ytr, mp_ov=ov, mp_mask=mtr, iters=cfg['iters'])
    s, p = T.predict(m, Xte, ovt, mte); put('S2b_prior', s, p)
    # S3 MICE inside the fold (outcome not used, so test children are imputed like new patients)
    A = np.column_stack([X['usia'], X['sex'], X['tb'], X['bb'], aux['pbl'], X['mp']])
    ss, pp = [], []
    for j in range(cfg['m']):
        imp = IterativeImputer(estimator=BayesianRidge(), sample_posterior=True, max_iter=10, random_state=1000 + j, min_value=0, max_value=np.nanmax(A[tr], 0))  # bounds from training rows only
        Atr = imp.fit_transform(A[tr]); Ate = imp.transform(A[te])
        Xi_tr = dict(Xtr); Xi_te = dict(Xte)
        Xi_tr['mp'] = np.clip(Atr[:, 5], 0, 12); Xi_te['mp'] = np.clip(Ate[:, 5], 0, 12)
        m = T.train_anfis(g_ga, Xi_tr, ytr, iters=cfg['iters'])
        a, b = T.predict(m, Xi_te); ss.append(a); pp.append(b)
    put('S3_mice', np.mean(ss, 0), np.mean(pp, 0))
    # S4
    s4 = np.where(X['usia'][te] >= 6, 90.0, 10.0); put('S4_app_override', np.where(mte, s4, np.nan), np.where(mte, (s4 > 50) * 1.0, np.nan))
    return rep, f, te, out, dict(rep=rep, fold=f, ga_seed=seed, ga_fit=fit, n_unknown_tr=int(mtr.sum()), n_unknown_te=int(mte.sum()))

def run_missing_cv(df, cfg, workers=2):
    _M['X'] = _X(df); _M['y'] = df.y.values.astype(int); _M['cfg'] = cfg; _M['aux'] = {'pbl': df.pbl.values.astype(float)}
    folds = E.make_folds(df, cfg['n_rep'], cfg['k'])
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp_.get_context('fork')) as ex: res = list(ex.map(fold_missing, folds))
    arms = list(res[0][3].keys()); n = len(df); R = cfg['n_rep']
    oof = {a: dict(s=np.full((R, n), np.nan), p=np.full((R, n), np.nan)) for a in arms}
    for rep, f, te, out, dg in res:
        for a in arms: oof[a]['s'][rep, te] = out[a]['s']; oof[a]['p'][rep, te] = out[a]['p']
    return oof, pd.DataFrame([r[4] for r in res])


# ----------------------------------------------------------------------------- evaluation
def _bin_metrics(y, pred):
    m = E.binm(y, pred); m['sens'] = m.pop('rec'); return m

def eval_missing(oof, df, B_=1000, seed=11):
    """Per strategy and subset (known / unknown / all rows of the population): AUROC, Brier, and flag-rule P/R/F1/specificity.
    Averages over CV repeats; 95% CI by cluster (PSU) bootstrap. Strategies that give no prediction for a row (S1 on unknown,
    S4 on known) are scored on the rows they cover only; their coverage is reported. 'S1+S4_app' = complete-case model for known
    children plus the app's override for unknown ones (binary metrics only: the two scores live on different scales)."""
    y = df.y.values.astype(int); unk = (df.mp_state == 'unk').values
    g = pd.factorize(df.psu)[0]; G = g.max() + 1; members = [np.where(g == k)[0] for k in range(G)]
    R = oof['S1_complete_case']['s'].shape[0]
    strat = list(oof) + ['S1+S4_app']
    def get(a, r):
        if a == 'S1+S4_app':
            s = np.where(unk, oof['S4_app_override']['s'][r], oof['S1_complete_case']['s'][r])
            pred = np.where(unk, (oof['S4_app_override']['s'][r] > 50) * 1.0, (T.binary_from_score(np.nan_to_num(oof['S1_complete_case']['s'][r])) * 1.0))
            pred = np.where(np.isnan(s), np.nan, pred); return s, oof['S1_complete_case']['p'][r], pred
        s = oof[a]['s'][r]; p = oof[a]['p'][r]
        if a == 'S4_app_override': pred = np.where(np.isnan(s), np.nan, (s > 50) * 1.0)
        else: pred = np.where(np.isnan(s), np.nan, T.binary_from_score(np.nan_to_num(s)) * 1.0)
        return s, p, pred
    subsets = {'known': ~unk, 'unknown': unk, 'all': np.ones(len(df), bool)}
    def one(a, sub, idx):
        res = []
        for r in range(R):
            s, p, pred = get(a, r); ok = sub & ~np.isnan(pred)
            if idx is not None: w = np.bincount(idx, minlength=len(df)); ok_idx = np.repeat(np.arange(len(df)), w)
            else: ok_idx = np.arange(len(df))
            ii = ok_idx[ok[ok_idx]]
            if len(ii) == 0: res.append({}); continue
            yy, ss, pp, pr = y[ii], s[ii], p[ii], pred[ii]
            m = _bin_metrics(yy, pr.astype(int)); m['n'] = len(ii); m['n_pos'] = int(yy.sum())
            if a != 'S1+S4_app' and a != 'S4_app_override' and 0 < yy.sum() < len(yy):
                m['auroc'] = E.auroc(yy, ss); m['brier'] = float(np.mean((pp - yy) ** 2))
            res.append(m)
        keys = set().union(*[set(x) for x in res]); return {k: np.nanmean([x.get(k, np.nan) for x in res]) for k in keys}
    point = {(a, sb): one(a, sub, None) for a in strat for sb, sub in subsets.items()}
    rng = np.random.default_rng(seed); store = {k: {} for k in point}
    for b in range(B_):
        idx = np.concatenate([members[k] for k in rng.integers(0, G, G)])
        for k in point:
            for mname, v in one(k[0], subsets[k[1]], idx).items(): store[k].setdefault(mname, np.full(B_, np.nan))[b] = v
    rows = []
    for k, pm in point.items():
        r = {'strategy': k[0], 'subset': k[1]}
        for mname, v in pm.items():
            r[mname] = v
            if mname not in ('n', 'n_pos'):
                lo, hi = np.nanpercentile(store[k][mname], [2.5, 97.5]); r[mname + '_lo'] = lo; r[mname + '_hi'] = hi
        rows.append(r)
    deltas = []
    for sb in ('known', 'unknown'):
        for a, ref in (('S2a_partial', 'S3_mice'), ('S2b_prior', 'S3_mice'), ('S2a_partial', 'S2b_prior'), ('S3_mice', 'S1_complete_case')):
            if sb == 'unknown' and 'S1_complete_case' in (a, ref): continue
            for mname in ('auroc', 'brier', 'f1', 'sens', 'spec'):
                d = store[(a, sb)].get(mname, np.full(B_, np.nan)) - store[(ref, sb)].get(mname, np.full(B_, np.nan))
                if np.isnan(d).all(): continue
                lo, hi = np.nanpercentile(d, [2.5, 97.5]); deltas.append(dict(subset=sb, a=a, ref=ref, metric=mname, delta=point[(a, sb)].get(mname, np.nan) - point[(ref, sb)].get(mname, np.nan), lo=lo, hi=hi))
    return pd.DataFrame(rows), pd.DataFrame(deltas)
