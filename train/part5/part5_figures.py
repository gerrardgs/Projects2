#!/usr/bin/env python3
"""Draws the three manuscript figures of Part 5 from the data and the saved result tables. Run from Projects2/train/part5 :
    python part5_figures.py [--raw ...] [--rumah ...] [--zs ...] [--part3 ../part3/results/ablation_table.csv] [--part4 ../part4/results/ablation_table.csv] [--out figures]
Figure 1: length and weight against age, raw and as learned indices (references fitted on all 389 children, illustration only).
Figure 2: AUROC with raw units, with the height index, and with both indices, 95% cluster-bootstrap intervals.
Figure 3: membership functions before and after the neuro-fuzzy stage and the 108 consequents (in-sample fit on all 389 children, anchor 2.0).
Also writes results/insample_fit.csv with the learned consequent of every rule."""
import argparse, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import matplotlib
if __name__ == '__main__': matplotlib.use('Agg')
import matplotlib.pyplot as plt, numpy as np, pandas as pd
import part5_base as B, part5_data as D, part5_norm as N, part5_train as T
STY = {'font.size': 8, 'axes.spines.top': False, 'axes.spines.right': False, 'legend.frameon': False, 'savefig.dpi': 400, 'savefig.bbox': 'tight'}
BLUE, RED, GREY, ORANGE = '#1F5FA8', '#C0392B', '#7A7A7A', '#B5541C'

def letters(axs):
    for ax, l in zip(np.ravel(axs), 'abcd'): ax.set_title(l, loc='left', fontweight='bold', fontsize=10)

def fig_index(P):
    X = D.as_X(P); Z = N.apply(X, N.fit_ref(X)); fig, axs = plt.subplots(2, 2, figsize=(7.05, 5.2), layout='constrained')
    for ax, v, lab in zip(axs.flat, (X['tb'], Z['tb'], X['bb'] / 1000, Z['bb']), ('Length (cm)', 'Height index', 'Weight (kg)', 'Weight index')):
        for sx, mk, nm in ((1, 'o', 'boys'), (2, 's', 'girls')):
            for y, kw, t in ((0, dict(facecolors='none', edgecolors='#9A9A9A', linewidths=.5, s=7), 'not stunted'), (1, dict(color=RED, linewidths=0, s=9), 'stunted')):
                m = (P.sex.values == sx) & (P.y.values == y); ax.scatter(P.usia.values[m], v[m], marker=mk, label=f'{t}, {nm}' if ax is axs[0, 1] else None, **kw)
        ax.set_xlabel('Age (months)'); ax.set_ylabel(lab); ax.margins(.04)
    axs[0, 0].axhline(70, color='#1F4E79', lw=1, ls='--', label='boys\u2019 former "short" set ends (70 cm)'); axs[1, 0].axhline(8, color='#1F4E79', lw=1, ls=':', label='boys\u2019 former "under" set ends (8 kg)')
    for ax in axs[:, 1]: ax.axhline(0, color='#6B6B6B', lw=.6)
    letters(axs); fig.legend(loc='outside lower center', ncols=3, fontsize=7); return fig

def fig_auroc(o, h, n, x):
    rows = [('Initial sets, no tuning', 'A0_init'), ('GA only', 'A1_GA'), ('Gradient only, no GA', 'B1_grad_only'), ('GA + membership tuning', 'B2b_GA+MF'), ('GA + rule consequents', 'B2_GA+cons'),
            ('GA + ANFIS, no anchor penalty', 'B4a_no_penalty'), ('GA + ANFIS, anchored (proposed)', 'B3_nested')]
    refs = [('Logistic regression, raw inputs', n, 'L1_logreg'), ('Height index alone, no fuzzy system', x, 'L0_z_only')]
    fig, ax = plt.subplots(figsize=(6.9, 4.1), layout='constrained'); K = len(rows) + 2
    def pt(T_, k, y, c, mk, lab, **kw): ax.errorbar(T_.loc[k, 'auroc'], y, xerr=[[T_.loc[k, 'auroc'] - T_.loc[k, 'auroc_lo']], [T_.loc[k, 'auroc_hi'] - T_.loc[k, 'auroc']]], fmt=mk, ms=4.5, color=c, lw=1.2, label=lab, **kw)
    for i, (l, k) in enumerate(rows):
        pt(o, k, K - i + .24, GREY, 's', None if i else 'centimetres and grams'); pt(h, k, K - i, BLUE, 'o', None if i else 'height index, weight in grams', mfc='white'); pt(n, k, K - i - .24, BLUE, 'o', None if i else 'height and weight indices')
    for j, (l, T_, k) in enumerate(refs): pt(T_, k, 2 - j, ORANGE, 'D', None if j else 'reference, not fuzzy')
    ax.axhline(2.5, color='#BBBBBB', lw=.6); ax.set_yticks(range(K, 0, -1), [r[0] for r in rows + refs]); ax.set_xlim(.45, 1.01); ax.set_ylim(.5, K + .6); ax.xaxis.grid(True, color='#E6E6E6', lw=.6); ax.set_axisbelow(True)
    ax.set_xlabel('Out-of-fold AUROC (95% cluster-bootstrap interval)'); fig.legend(loc='outside lower center', ncols=2); return fig

def insample(P):
    X = D.as_X(P); Z = N.apply(X, N.fit_ref(X)); y = P.y.values.astype(int); g, *_ = T.run_ga_multiseed(Z, y)
    return g, T.train_anfis(g, Z, y, lam_c=2.0, lam_m=2.0)

def fig_model(g, m):
    fig, axs = plt.subplots(1, 3, figsize=(7.05, 2.9), layout='constrained'); xx = np.linspace(-6, 6, 1201)
    names = {'tb_l': ['short', 'normal', 'tall'], 'bb_l': ['under', 'normal', 'over', 'obese']}; cols = ['#C0392B', '#1F5FA8', '#2E7D5B', '#8A5AA8']
    for ax, v, lab in ((axs[0], 'tb_l', 'Height index, boys'), (axs[1], 'bb_l', 'Weight index, boys')):
        for gg, ls in ((m['g_anchor'], '--'), (m['g'], '-')):
            Pm, c = B._P(B.eff_genes(gg), B.SETS[v]); mu = B._trap(xx, Pm, c, False)[0]
            for k, nm in enumerate(names[v]): ax.plot(xx, mu[:, k], ls=ls, color=cols[k], lw=1.1)
        for k, nm in enumerate(names[v]):
            top = xx[mu[:, k] > .98 * mu[:, k].max()]; ax.text({0: -5.9}.get(k, top.mean() if k < len(names[v]) - 1 else 5.9), 1.04 + .09 * (k == 2 and v == 'bb_l'), nm, color=cols[k], ha={0: 'left'}.get(k, 'center' if k < len(names[v]) - 1 else 'right'), fontsize=7)
        ax.set_xlabel(lab); ax.set_ylabel('Membership'); ax.set_ylim(-.03, 1.2); ax.set_yticks([0, .25, .5, .75, 1])
    ax = axs[2]; off = np.random.default_rng(0).uniform(-3, 3, 108); big = np.abs(m['C'] - m['Ca']) > 15
    ax.plot([0, 100], [0, 100], color='#BBBBBB', lw=.8); ax.scatter(m['Ca'][~big] + off[~big], m['C'][~big], s=9, facecolors='none', edgecolors=GREY, linewidths=.6, label='moved 15 points or less'); ax.scatter(m['Ca'][big] + off[big], m['C'][big], s=14, marker='^', color=RED, linewidths=0, label='moved more than 15')
    ax.set_xlabel('Expert consequent'); ax.set_ylabel('Learned consequent'); ax.set_xticks([10, 35, 65, 90]); ax.set_xlim(0, 100); ax.set_ylim(-3, 103); letters(axs)
    from matplotlib.lines import Line2D
    h, l = ax.get_legend_handles_labels(); fig.legend([Line2D([], [], color='k', ls='--', lw=1.1), Line2D([], [], color='k', lw=1.1)] + h, ['after the GA', 'after the neuro-fuzzy stage'] + l, loc='outside lower center', ncols=4, fontsize=7); return fig

def main(argv=None):
    ap = argparse.ArgumentParser(); d = lambda *p: str(HERE.joinpath('..', *p))
    for k, v in dict(raw=d('dataset', 'Individu_balita_2023_merged.csv'), rumah=d('dataset', 'rumahtangga.csv'), zs=d('zs'), part3=d('part3', 'results', 'ablation_table.csv'), part4=d('part4', 'results', 'ablation_table.csv'), out=str(HERE / 'figures'), results=str(HERE / 'results')).items(): ap.add_argument('--' + k, default=v)
    a = ap.parse_args(argv); os.makedirs(a.out, exist_ok=True); rd = lambda f: pd.read_csv(f, index_col=0)
    who = dict(boys_0_24=f'{a.zs}/boys02.xlsx', boys_24_60=f'{a.zs}/boys25.xlsx', girls_0_24=f'{a.zs}/girls02.xlsx', girls_24_60=f'{a.zs}/girls25.xlsx')
    P = D.population(D.build_frame(a.raw, a.rumah if os.path.exists(a.rumah) else None, who), 'P389'); g, m = insample(P)
    t = pd.DataFrame(B.RULES, columns=['age', 'height', 'weight', 'feeding', 'class']); t['expert'] = m['Ca']; t['learned'] = m['C'].round(2); t['change'] = (m['C'] - m['Ca']).round(2)
    Z = N.apply(D.as_X(P), N.fit_ref(D.as_X(P))); w = B.forward(m['g'], Z, m['C'], grad=True)[1]['w']; t['children_firing'] = (w > 0).sum(0); t.to_csv(os.path.join(a.results, 'insample_fit.csv'), index=False)
    print('mean |change|', round(t.change.abs().mean(), 2), '| moved > 15:', int((t.change.abs() > 15).sum()), '| rules never fired:', int((t.children_firing == 0).sum())); print(t[t.change.abs() > 15].to_string())
    figs = {'fig1_age_normalisation': fig_index(P), 'fig2_auroc_by_representation': fig_auroc(rd(a.part3), rd(a.part4), rd(os.path.join(a.results, 'ablation_table.csv')), rd(os.path.join(a.results, 'extra_table.csv'))), 'fig3_learned_model': fig_model(g, m)}
    out = {}
    for k, f in figs.items(): p = os.path.join(a.out, k + '.png'); f.savefig(p); out[p] = f
    return out
if __name__ == '__main__':
    plt.rcParams.update(STY); main()
