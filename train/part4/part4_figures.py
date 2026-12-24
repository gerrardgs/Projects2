#!/usr/bin/env python3
"""Draws the two Part 4 figures from the data and the saved result tables. Run from Projects2/train/part4 :
    python part4_figures.py [--raw ...] [--rumah ...] [--zs ...] [--part3 ../part3/results/ablation_table.csv] [--out figures]
Fig. 4: length and learned height index against age (reference fitted on all 389 children, illustration only).
Fig. 5: AUROC before and after height normalisation, 95% cluster-bootstrap intervals."""
import argparse, os, sys
from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt, pandas as pd
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import part4_data as D, part4_norm as N
plt.rcParams.update({'font.size': 8, 'axes.spines.top': False, 'axes.spines.right': False, 'legend.frameon': False, 'savefig.dpi': 400, 'savefig.bbox': 'tight'})
ap = argparse.ArgumentParser()
ap.add_argument('--raw', default=str(HERE/'../dataset/Individu_balita_2023_merged.csv')); ap.add_argument('--rumah', default=str(HERE/'../dataset/rumahtangga.csv'))
ap.add_argument('--zs', default=str(HERE/'../zs')); ap.add_argument('--part3', default=str(HERE/'../part3/results/ablation_table.csv')); ap.add_argument('--out', default=str(HERE/'figures'))
a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)

who = dict(boys_0_24=f'{a.zs}/boys02.xlsx', boys_24_60=f'{a.zs}/boys25.xlsx', girls_0_24=f'{a.zs}/girls02.xlsx', girls_24_60=f'{a.zs}/girls25.xlsx')
P = D.population(D.build_frame(a.raw, a.rumah if os.path.exists(a.rumah) else None, who), 'P389'); X = D.as_X(P); z = N.z_height(X, N.fit_ref(X))
fig, axs = plt.subplots(1, 2, figsize=(7.05, 3.1), layout='constrained')
for ax, v, lab in ((axs[0], X['tb'], 'Length (cm)'), (axs[1], z, 'Height index z (learned reference)')):
    for sx, mk, nm in ((1, 'o', 'boys'), (2, 's', 'girls')):
        for y, kw, t in ((0, dict(facecolors='none', edgecolors='#9A9A9A', linewidths=.5, s=7), 'not stunted'), (1, dict(color='#C0392B', linewidths=0, s=9), 'stunted')):
            m = (P.sex.values == sx) & (P.y.values == y); ax.scatter(P.usia.values[m], v[m], marker=mk, label=f'{t}, {nm}' if ax is axs[1] else None, **kw)
    ax.set_xlabel('Age (months)'); ax.set_ylabel(lab)
axs[0].axhline(70, color='#1F4E79', lw=1, ls='--', label='(a) boys\u2019 "short" set ends, 70 cm'); axs[0].axhline(55, color='#1F4E79', lw=1, ls=':', label='(a) boys\u2019 "short" set fully true, 55 cm')
axs[1].axhline(0, color='#6B6B6B', lw=.6)
for ax, l in zip(axs, 'ab'): ax.set_title(l, loc='left', fontweight='bold')
fig.legend(loc='outside lower center', ncols=3, fontsize=7); fig.savefig(f'{a.out}/fig4_height_normalisation.png'); plt.close(fig)

o = pd.read_csv(a.part3, index_col=0); n = pd.read_csv(HERE/'results/ablation_table.csv', index_col=0); x = pd.read_csv(HERE/'results/extra_table.csv', index_col=0)
rows = [('Expert sets, no tuning', 'A0_init'), ('GA only', 'A1_GA'), ('Gradient only, no GA', 'B1_grad_only'), ('GA + membership tuning', 'B2b_GA+MF'), ('GA + rule consequents', 'B2_GA+cons'),
        ('GA + ANFIS, no anchor penalty', 'B4a_no_penalty'), ('GA + ANFIS, anchored (full)', 'B3_nested')]
refs = [('Logistic regression, raw inputs', n, 'L1_logreg'), ('Height index alone, no fuzzy system', x, 'L0_z_only')]
fig, ax = plt.subplots(figsize=(6.9, 3.7), layout='constrained'); K = len(rows) + 2
def pt(T, k, y, c, mk, lab): ax.errorbar(T.loc[k, 'auroc'], y, xerr=[[T.loc[k, 'auroc'] - T.loc[k, 'auroc_lo']], [T.loc[k, 'auroc_hi'] - T.loc[k, 'auroc']]], fmt=mk, ms=4.5, color=c, lw=1.2, label=lab)
for i, (l, k) in enumerate(rows):
    pt(o, k, K - i + .16, '#7A7A7A', 's', None if i else 'height in cm (before)'); pt(n, k, K - i - .16, '#1F5FA8', 'o', None if i else 'height index (after)')
for j, (l, T, k) in enumerate(refs): pt(T, k, 2 - j, '#B5541C', 'D', None if j else 'reference, not fuzzy')
ax.axhline(2.5, color='#BBBBBB', lw=.6); ax.set_yticks(range(K, 0, -1), [r[0] for r in rows + refs]); ax.set_xlim(.45, 1.01); ax.set_ylim(.5, K + .6); ax.xaxis.grid(True, color='#E6E6E6', lw=.6); ax.set_axisbelow(True)
ax.set_xlabel('Out-of-fold AUROC against WHO stunting status (95% cluster-bootstrap interval)')
fig.legend(loc='outside lower center', ncols=3); fig.savefig(f'{a.out}/fig5_before_after_auroc.png'); plt.close(fig)
