"""
part5_age59.py -- the Part 5 system for ages 0-59 months, meant for the web application.
Population: all 1,630 valid children 0-59 months. The feeding question (I43) was not asked from 24 months on, so an unknown
feeding premise is handled by partial firing: its three memberships are set to 1, in the GA, in training and in prediction.
Settings fixed in advance: anchor strength 2.0 (the value chosen most often in Parts 3 and 4), GA seeds 42/123/777 chosen on training fitness.
Arms: GA only, GA + anchored ANFIS (web model), height index alone, and the saved web model of 2026 (centimetres and grams, its own
override for unknown feeding; it was tuned on 311 of the children under 24 months, so its figures there are optimistic).
Usage: python part5_age59.py [--quick]   ->  results/age59_table.csv, results/age59_oof.pkl, results/web_model.json
"""
import argparse, json, multiprocessing as mp_, os, pickle, sys, time
from concurrent.futures import ProcessPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np, pandas as pd
import part5_base as B, part5_data as D, part5_norm as N, part5_train as T, part5_experiments as E
_H = {}; LAM = 2.0
BANDS = {'0-59': (0, 59), '0-23': (0, 23), '24-59': (24, 59), '0-5': (0, 5), '6-11': (6, 11), '12-23': (12, 23), '24-35': (24, 35), '36-47': (36, 47), '48-59': (48, 59)}

def fit(X, y, cfg):
    ref = N.fit_ref(X); Z = N.apply(X, ref); mask = np.isnan(X['mp']); ov = np.ones((len(y), 3))
    old = T.forward; T.forward = lambda g, X_, C=None, *a, **k: old(g, X_, C, ov, mask) if not a and not k else old(g, X_, C, *a, **k)
    try: g, f, seed, fits = T.run_ga_multiseed(Z, y, seeds=cfg['seeds'], pop_size=cfg['pop'], n_gen=cfg['gen'])
    finally: T.forward = old
    m = T.train_anfis(g, Z, y, mp_ov=ov, mp_mask=mask, lam_c=LAM, lam_m=LAM, iters=cfg['iters'])
    return dict(ref=ref, g_ga=g, ga_fit=f, ga_seed=seed, m=m)

def score(M, X, stage='anfis'):
    Z = N.apply(X, M['ref']); mask = np.isnan(X['mp']); ov = np.ones((len(mask), 3))
    if stage == 'ga': s, c = B.forward(M['g_ga'], Z, None, ov, mask)
    else: s, c = B.forward(M['m']['g'], Z, M['m']['C'], ov, mask)
    return s, c['ok'], -Z['tb']

def _fold(t):
    r, f, tr, te = t; X, y, cfg = _H['X'], _H['y'], _H['cfg']; M = fit(E._sub(X, tr), y[tr], cfg); Xt = E._sub(X, te)
    sg, okg, z = score(M, Xt, 'ga'); sa, oka, _ = score(M, Xt); return r, te, sg, sa, z, oka

def old_web(P, path):
    """The saved web model applied as the app applies it, including the override for an unknown feeding age."""
    import importlib.util
    mf = json.load(open(path))['mf_params']; g = np.concatenate([np.concatenate([np.array(mf[v][k][1], float) for k in mf[v]]) for v in ('usia', 'tb_l', 'tb_p', 'bb_l', 'bb_p', 'mpasi')])
    save = [getattr(B, k) for k in ('LO', 'HI')]
    X = D.as_X(P); unk = np.isnan(X['mp']); X['mp'] = np.nan_to_num(X['mp'], nan=0.0); s, _ = B.forward(g, X); fl = T.flag_vec(s)
    return s, np.where(unk, np.where(X['usia'] < 6, 0, np.maximum(fl, 1)), fl)

def export_model(M, cfg, trained_on, metrics=None):
    """The fitted system as plain JSON for the web application."""
    g = B.eff_genes(M['m']['g']); mf = {}
    U = ['Muda', 'Sedang', 'Tua']; H = ['Pendek', 'Normal', 'Tinggi']; W = ['Kurang', 'Normal', 'Lebih', 'Obesitas']; Q = ['TerlaCepat', 'Normal', 'Lambat']
    for v, ks in dict(usia=U, tb_l=H, tb_p=H, bb_l=W, bb_p=W, mpasi=Q).items():
        mf[v] = {k: [dict(closed='trap_closed').get(t, t), [float(q) for q in g[g0:g0 + (3 if t == 'tri' else 4)]]] for k, (g0, t) in zip(ks, B.SETS['mp' if v == 'mpasi' else v])}
    return dict(model_type='part5_normalised', mf_params=mf, rule_consequents=[[U[r[0]], H[r[1]], W[r[2]], Q[r[3]], r[4], float(c)] for r, c in zip(B.RULES, M['m']['C'])],
        reference={str(k): v for k, v in M['ref'].items()}, sd_floor=N.FLOOR, unknown_feeding='partial_firing',
        ga=dict(pop_size=cfg['pop'], n_gen=cfg['gen'], best_fitness=M['ga_fit'], seed=M['ga_seed']), trained_on=trained_on, metrics=metrics or {})

def main():
    ap = argparse.ArgumentParser(); d = lambda *p: os.path.join(HERE, '..', *p)
    ap.add_argument('--raw', default=d('dataset', 'Individu_balita_2023_merged.csv')); ap.add_argument('--rumah', default=d('dataset', 'rumahtangga.csv')); ap.add_argument('--zs', default=d('zs'))
    ap.add_argument('--oldmodel', default=d('trainfile', 'trained_model.json')); ap.add_argument('--out', default=os.path.join(HERE, 'results')); ap.add_argument('--workers', type=int, default=2); ap.add_argument('--quick', action='store_true'); ap.add_argument('--boot', type=int, default=1000)
    a = ap.parse_args(); t0 = time.time(); os.makedirs(a.out, exist_ok=True)
    who = dict(boys_0_24=f'{a.zs}/boys02.xlsx', boys_24_60=f'{a.zs}/boys25.xlsx', girls_0_24=f'{a.zs}/girls02.xlsx', girls_24_60=f'{a.zs}/girls25.xlsx')
    P = D.population(D.build_frame(a.raw, a.rumah if os.path.exists(a.rumah) else None, who), 'P_1630'); y = P.y.values.astype(int); X = D.as_X(P)
    cfg = dict(seeds=(42, 123, 777), pop=80, gen=60, iters=300, R=3) if not a.quick else dict(seeds=(42,), pop=12, gen=3, iters=30, R=1)
    if a.quick: a.boot = 20
    _H.update(X=X, y=y, cfg=cfg); R = cfg['R']; n = len(y); print('children', n, 'stunted', y.sum(), 'feeding unknown', np.isnan(X['mp']).sum())
    S = {k: np.full((R, n), np.nan) for k in ('GA', 'GA+ANFIS', 'index')}; ok = np.zeros((R, n), bool)
    with ProcessPoolExecutor(a.workers, mp_context=mp_.get_context('fork')) as ex:
        for r, te, sg, sa, z, o in ex.map(_fold, E.make_folds(P, R, 5)): S['GA'][r, te] = sg; S['GA+ANFIS'][r, te] = sa; S['index'][r, te] = z; ok[r, te] = o
    print('cv sec', round(time.time() - t0), 'no rule fired per repeat', (~ok).sum(1))
    F = {k: np.stack([T.flag_vec(v) for v in S[k]]) for k in ('GA', 'GA+ANFIS')}
    if os.path.exists(a.oldmodel): so, fo = old_web(P, a.oldmodel); S['old web model'] = np.tile(so, (R, 1)); F['old web model'] = np.tile(fo, (R, 1))
    pickle.dump(dict(S=S, F=F, ok=ok, y=y, age=P.usia.values, sev=P.sev.values, haz=P.haz.values, psu=pd.factorize(P.psu)[0]), open(os.path.join(a.out, 'age59_oof.pkl'), 'wb'))
    grp = pd.factorize(P.psu)[0]; mem = [np.where(grp == k)[0] for k in range(grp.max() + 1)]; rng = np.random.default_rng(7)
    boots = [np.concatenate([mem[k] for k in rng.integers(0, len(mem), len(mem))]) for _ in range(a.boot)]; age = P.usia.values; sev = P.sev.values.astype(int); rows = []
    def met(k, i):
        o = dict(auroc=np.mean([E.auroc(y[i], S[k][r][i]) for r in range(R)]) if k != 'old web model' else np.nan)
        if k in F:
            b = [E.binm(y[i], (F[k][r][i] > 0).astype(int)) for r in range(R)]; o.update(sens=np.mean([q['rec'] for q in b]), spec=np.mean([q['spec'] for q in b]), prec=np.mean([q['prec'] for q in b]), f1=np.mean([q['f1'] for q in b]))
            sv = i[sev[i] == 2]; o['sens_severe'] = np.mean([(F[k][r][sv] > 0).mean() for r in range(R)]) if len(sv) else np.nan; o['qwk'] = np.mean([E.qwk(F[k][r][i], sev[i]) for r in range(R)])
        return o
    for bn, (lo, hi) in BANDS.items():
        inb = (age >= lo) & (age <= hi); i0 = np.where(inb)[0]
        for k in S:
            pt = met(k, i0); bs = pd.DataFrame([met(k, b[inb[b]]) for b in boots]) ; q = bs.quantile([.025, .975])
            rows.append(dict(age=bn, n=len(i0), stunted=int(y[i0].sum()), severe=int((sev[i0] == 2).sum()), arm=k, **{x: v for m, v0 in pt.items() for x, v in ((m, v0), (m + '_lo', q.loc[.025, m]), (m + '_hi', q.loc[.975, m]))}))
    tab = pd.DataFrame(rows); tab.to_csv(os.path.join(a.out, 'age59_table.csv'), index=False); print(tab[['age', 'n', 'stunted', 'arm', 'auroc', 'sens', 'spec', 'prec', 'f1', 'sens_severe', 'qwk']].round(3).to_string())
    M = fit(X, y, cfg); s_in, _, _ = score(M, X); cv = tab[tab.arm == 'GA+ANFIS'].set_index('age')
    met_cv = {b: {k: round(float(cv.loc[b, k]), 4) for k in ('auroc', 'sens', 'spec', 'prec', 'f1')} for b in ('0-59', '0-23', '24-59')}
    json.dump(export_model(M, cfg, dict(children=n, stunted=int(y.sum()), ages='0-59 months', source='SKI 2023 Central Kalimantan'), dict(cross_validated=met_cv)), open(os.path.join(a.out, 'web_model.json'), 'w'), indent=1)
    np.savez(os.path.join(a.out, 'web_model_check.npz'), usia=X['usia'], sex=X['sex'], tb=X['tb'], bb=X['bb'], mp=X['mp'], s=s_in, y=y); print('total sec', round(time.time() - t0))
if __name__ == '__main__': main()
