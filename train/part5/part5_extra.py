"""
part5_extra.py -- audit analyses for Part 5, on the SAME folds and bootstrap as part5_run.py:
  Z_index_only   the learned height index alone (score = -z, Platt read-out): how much of the result needs no fuzzy system
  Z_logreg       logistic regression on the height and weight indices plus age, sex and feeding age
and age-band AUROC of the main arms. The arms are named L* so that flag metrics (0-100 scale) are not computed for them.
Usage: python part5_extra.py <main_oof_boot.pkl> <raw csv> <rumahtangga csv> <zs folder> <out folder> [part3 main_oof_boot.pkl] [part4 main_oof_boot.pkl]
"""
import os, pickle, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import part5_data as D, part5_norm as N, part5_train as T, part5_experiments as E
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def main(pkl, raw, rum, zs, out, pkl3=None, pkl4=None):
    who = dict(boys_0_24=f'{zs}/boys02.xlsx', boys_24_60=f'{zs}/boys25.xlsx', girls_0_24=f'{zs}/girls02.xlsx', girls_24_60=f'{zs}/girls25.xlsx')
    P = D.population(D.build_frame(raw, rum, who), 'P389'); X = D.as_X(P); y = P.y.values.astype(int)
    oof, _ = pickle.load(open(pkl, 'rb')); R, n = oof['A1_GA']['s'].shape
    new = {a: dict(s=np.full((R, n), np.nan), p=np.full((R, n), np.nan), thr=np.full((R, n), np.nan)) for a in ('L0_z_only', 'L3_z_logreg')}
    for r, f, tr, te in E.make_folds(P, R, 5):
        Z = N.apply(X, N.fit_ref(E._sub(X, tr))); s = -Z['tb']; a, b = T.platt(s[tr], y[tr])
        new['L0_z_only']['s'][r, te] = s[te]; new['L0_z_only']['p'][r, te] = T._sig(a * s[te] + b); new['L0_z_only']['thr'][r, te] = E.youden_thr(s[tr], y[tr])
        M = np.stack([Z[c] for c in ('usia', 'sex', 'tb', 'bb', 'mp')], 1).astype(float); m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(M[tr], y[tr]); s = m.decision_function(M)
        new['L3_z_logreg']['s'][r, te] = s[te]; new['L3_z_logreg']['p'][r, te] = m.predict_proba(M[te])[:, 1]; new['L3_z_logreg']['thr'][r, te] = E.youden_thr(s[tr], y[tr])
    use = {**{a: oof[a] for a in ('A0_init', 'A1_GA', 'B1_grad_only', 'B3_nested', 'L1_logreg')}, **new}
    if pkl3:
        o3, _ = pickle.load(open(pkl3, 'rb')); use.update({'P3_' + a: o3[a] for a in ('A0_init', 'A1_GA', 'B3_nested')})
    if pkl4:
        o4, _ = pickle.load(open(pkl4, 'rb')); use.update({'P4_' + a: o4[a] for a in ('A0_init', 'A1_GA', 'B2_GA+cons', 'B3_nested')})
    use['B2_GA+cons'] = oof['B2_GA+cons']
    pt = E.point_table(use, P); st = E.boot_table(use, P, B_=1000)
    E.summarise(st, pt, ref_arms=('B3_nested', 'L0_z_only', 'P3_B3_nested', 'P4_B3_nested', 'P4_A1_GA', 'P4_B2_GA+cons')).to_csv(os.path.join(out, 'extra_table.csv'))
    band = pd.cut(P.usia, [-.5, 5.5, 11.5, 17.5, 23.5], labels=['0-5', '6-11', '12-17', '18-23']); rows = []
    for b in band.cat.categories:
        m = (band == b).values
        for a in use: rows.append(dict(age=b, n=int(m.sum()), stunted=int(y[m].sum()), arm=a, auroc=np.mean([E.auroc(y[m], use[a]['s'][r][m]) for r in range(R)]), sens_flag=np.nan if a.startswith('L') else np.mean([(T.flag_vec(use[a]['s'][r][m & (y == 1)]) > 0).mean() for r in range(R)]), spec_flag=np.nan if a.startswith('L') else np.mean([(T.flag_vec(use[a]['s'][r][m & (y == 0)]) == 0).mean() for r in range(R)])))
    pd.DataFrame(rows).to_csv(os.path.join(out, 'age_band_table.csv'), index=False)
if __name__ == '__main__': main(*sys.argv[1:])
