#!/usr/bin/env python3
"""
part4_run.py -- Part 4 (variant C1: height normalised for age and sex, reference fitted per training fold).
Reproduces every Part 4 result. Run from Projects2/train/part4 :

    python part4_run.py --stages main                # about 7 min (2 cores): ablation CV incl. nested lambda + bootstrap CIs
    python part4_run.py --stages missing             # about 5 min: missing-premise strategies vs MICE (+ bootstrap CIs)
    python part4_run.py --stages main,missing --quick   # smoke test with tiny budgets (not for reporting)

Nothing outside the part4 folder is modified. Needs numpy, pandas, scipy, scikit-learn, deap, openpyxl.
"""
import argparse, json, os, pickle, sys, time, warnings
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(1, os.path.join(HERE, '..'))  # parent holds fuzzytrainv2.py
import numpy as np, pandas as pd
import part4_base as B, part4_data as D, part4_train as T, part4_experiments as E
warnings.filterwarnings('ignore')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', default=os.path.join(HERE, '..', 'dataset', 'Individu_balita_2023_merged.csv'))
    ap.add_argument('--rumah', default=os.path.join(HERE, '..', 'dataset', 'rumahtangga.csv'),
                    help='household file with IDRT, STRATA, PSU (cluster resampling); if missing, IDRT is used as cluster')
    ap.add_argument('--zs', default=os.path.join(HERE, '..', 'zs'))
    ap.add_argument('--trainfile', default=os.path.join(HERE, '..', 'trainfile'))
    ap.add_argument('--out', default=os.path.join(HERE, 'results'))
    ap.add_argument('--stages', default='main,missing'); ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--quick', action='store_true'); ap.add_argument('--boot', type=int, default=1000)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); stages = a.stages.split(',')
    who = {'boys_0_24': f'{a.zs}/boys02.xlsx', 'boys_24_60': f'{a.zs}/boys25.xlsx',
           'girls_0_24': f'{a.zs}/girls02.xlsx', 'girls_24_60': f'{a.zs}/girls25.xlsx'}
    rumah = a.rumah if os.path.exists(a.rumah) else None
    if rumah is None: print('[!] rumahtangga.csv not found: clusters = IDRT (households), CIs will be slightly too narrow')
    d = D.build_frame(a.raw, rumah, who)
    cfg = dict(seeds=(42, 123, 777), pop=80, gen=60, iters=300, n_rep=3, k=5, m=5, grid=(0.1, 0.5, 2.0, 8.0))
    if a.quick: cfg.update(seeds=(42,), pop=20, gen=5, iters=40, n_rep=1, k=3, m=2, grid=(0.5, 2.0)); a.boot = 30
    P389 = D.population(d, 'P389')

    if 'validate' in stages:      # inherited from part 3; the comparison with fuzzytrainv2 is expected to differ in the 24 height genes (see tests/)
        rep = {}
        try: rep['matches_fuzzytrainv2'] = bool(B.check_against_fuzzytrainv2())
        except Exception as e: rep['matches_fuzzytrainv2'] = f'not run: {e}'
        mj = os.path.join(a.trainfile, 'trained_model.json')
        if os.path.exists(mj):
            mf = json.load(open(mj))['mf_params']; g = B.genes_from_mf_json(mf)
            s, _ = B.forward(g, D.as_X(P389)); pred = T.binary_from_score(s); y = P389.y.values.astype(int)
            rep['saved_model_confusion_all389'] = dict(TP=int(((pred == 1) & (y == 1)).sum()), TN=int(((pred == 0) & (y == 0)).sum()),
                                                      FP=int(((pred == 1) & (y == 0)).sum()), FN=int(((pred == 0) & (y == 1)).sum()))
        fin = os.path.join(a.trainfile, 'dataset_final.csv')
        if os.path.exists(fin):
            f = pd.read_csv(fin); rep['population_matches_dataset_final'] = bool(len(f) == len(P389) and np.allclose(f.tinggi_badan_cm.values, P389.tb.values))
        rep['n_populations'] = {p: int(len(D.population(d, p))) for p in ['P389', 'P462', 'P_ext', 'P_all', 'P_1630']}
        json.dump(rep, open(os.path.join(a.out, 'validation.json'), 'w'), indent=2); print(json.dumps(rep, indent=2))

    if 'main' in stages:
        t0 = time.time(); oof, diag, _ = E.run_main_cv(P389, cfg, workers=a.workers)
        pt = E.point_table(oof, P389); store = E.boot_table(oof, P389, B_=a.boot)
        tab = E.summarise(store, pt); tab.to_csv(os.path.join(a.out, 'ablation_table.csv')); diag.to_csv(os.path.join(a.out, 'fold_diagnostics.csv'), index=False)
        pickle.dump((oof, store), open(os.path.join(a.out, 'main_oof_boot.pkl'), 'wb')); print(tab[['auroc', 'auroc_lo', 'auroc_hi']].round(3)); print('main sec', round(time.time() - t0))

    if 'missing' in stages:
        import part4_missing as M
        t0 = time.time(); Pall = D.population(d, 'P_all'); oof, dg = M.run_missing_cv(Pall, cfg, workers=a.workers)
        pickle.dump((oof, dg), open(os.path.join(a.out, 'missing_oof.pkl'), 'wb')); dg.to_csv(os.path.join(a.out, 'missing_fold_diagnostics.csv'), index=False)
        ev, dl = M.eval_missing(oof, Pall, B_=a.boot); ev.to_csv(os.path.join(a.out, 'missing_table.csv'), index=False); dl.to_csv(os.path.join(a.out, 'missing_deltas.csv'), index=False)
        print(ev[['strategy', 'subset', 'n', 'auroc', 'auroc_lo', 'auroc_hi', 'f1', 'sens', 'spec']].round(3).to_string())
        print('missing sec', round(time.time() - t0))

if __name__ == '__main__':
    main()
