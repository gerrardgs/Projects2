"""
part4_train.py -- GA (same operators/settings as fuzzytrainv2.py) and the ANFIS gradient stage
anchored to the expert rule base. Depends on part4_base.py and deap.
"""
import random
import numpy as np
from deap import base, creator, tools, algorithms
from part4_base import (forward, backward, clip_repair, eff_genes, INIT_GENES, LO, HI, FREE, C0, CLASS_ID, GENE_BOUNDS)

if not hasattr(creator, 'P3FitnessMax'): creator.create('P3FitnessMax', base.Fitness, weights=(1.0,))
if not hasattr(creator, 'P3Individual'): creator.create('P3Individual', list, fitness=creator.P3FitnessMax)

THR = 22.5   # priority flag is 'Normal' iff round(score,2) <= 22.5 ...

def binary_from_score(s):
    # ... or exactly 75.00: all four output memberships are 0 there and argmax then returns 'Normal'
    # (a quirk of get_priority_flag() in the original code, reproduced on purpose for like-for-like results).
    return (flag_vec(s) > 0).astype(int)

def flag_vec(s):
    """Vectorised get_priority_flag(): 0 Normal, 1 LOW, 2 MEDIUM, 3 HIGH (first max wins)."""
    s = np.round(np.asarray(s, float), 2)
    mn = np.where(s <= 0, 1.0, np.clip(np.where(s <= 15, 1.0, (30 - s) / 15), 0, 1))
    ml = np.clip(np.minimum((s - 15) / 15, (60 - s) / 30), 0, 1)
    mm = np.clip(np.minimum((s - 45) / 15, (75 - s) / 15), 0, 1)
    mh = np.where(s >= 100, 1.0, np.clip(np.minimum((s - 75) / 15, 1.0), 0, 1))
    return np.argmax(np.stack([mn, ml, mm, mh], 1), axis=1)

# ---------------------------------------------------------------- GA
def ga_fitness_fn(X, y):
    y = np.asarray(y)
    def f(ind):
        g = np.clip(np.asarray(ind, float), LO, HI)
        s, _ = forward(g, X)
        p = binary_from_score(s)
        tp = np.sum((p == 1) & (y == 1)); fp = np.sum((p == 1) & (y == 0)); fn = np.sum((p == 0) & (y == 1))
        tn = len(y) - tp - fp - fn
        prec = tp / (tp + fp) if tp + fp else 0.0; rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        return (0.6 * f1 + 0.4 * (tp + tn) / len(y),)
    return f

def run_ga(X, y, seed, pop_size=80, n_gen=60):
    """Same GA as Task 6 of fuzzytrainv2.py (pop 80, 60 gen, tournament 3, cxBlend .3, cx .6, mut .3/.15, sigma 15% of range)."""
    random.seed(seed); np.random.seed(seed)
    init = [float(v) for v in INIT_GENES]
    tb = base.Toolbox()
    def create():
        ind = []
        for i, g in enumerate(init):
            lo, hi = GENE_BOUNDS[i]
            ind.append(max(lo, min(hi, g + random.gauss(0, abs(hi - lo) * 0.1))))
        return creator.P3Individual(ind)
    def mutate(ind, indpb=0.15):
        for i in range(len(ind)):
            if random.random() < indpb:
                lo, hi = GENE_BOUNDS[i]
                ind[i] = max(lo, min(hi, ind[i] + random.gauss(0, abs(hi - lo) * 0.15)))
        return (ind,)
    tb.register('individual', create); tb.register('population', tools.initRepeat, list, tb.individual)
    tb.register('evaluate', ga_fitness_fn(X, y)); tb.register('mate', tools.cxBlend, alpha=0.3)
    tb.register('mutate', mutate); tb.register('select', tools.selTournament, tournsize=3)
    pop = tb.population(n=pop_size); pop[0] = creator.P3Individual(init)
    stats = tools.Statistics(lambda i: i.fitness.values); stats.register('max', np.max)
    pop, lb = algorithms.eaSimple(pop, tb, cxpb=0.6, mutpb=0.3, ngen=n_gen, stats=stats, verbose=False)
    best = tools.selBest(pop, 1)[0]
    return np.clip(np.array(best, float), LO, HI), float(best.fitness.values[0]), lb.select('max')

def run_ga_multiseed(X, y, seeds=(42, 123, 777), **kw):
    """Best seed chosen by TRAINING fitness only (the original script chose by test F1)."""
    res = [run_ga(X, y, s, **kw) for s in seeds]
    i = int(np.argmax([r[1] for r in res]))
    return res[i][0], res[i][1], seeds[i], [r[1] for r in res]

# ---------------------------------------------------------------- readout and ANFIS training
def _sig(z): return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))

def platt(s, y, iters=50, ridge=1e-6):
    """Newton fit of p = sigmoid(a*s + b). Returns (a, b)."""
    s = np.asarray(s, float); y = np.asarray(y, float)
    mu, sd = s.mean(), s.std() + 1e-9; z = (s - mu) / sd
    th = np.array([0.0, np.log(max(y.mean(), 1e-3) / max(1 - y.mean(), 1e-3))])
    for _ in range(iters):
        p = _sig(th[0] * z + th[1]); W = p * (1 - p) + 1e-9
        Xd = np.stack([z, np.ones_like(z)], 1)
        grad = Xd.T @ (p - y) + ridge * th; H = (Xd * W[:, None]).T @ Xd + ridge * np.eye(2)
        step = np.linalg.solve(H, grad); th -= step
        if np.abs(step).max() < 1e-8: break
    a = th[0] / sd; b = th[1] - th[0] * mu / sd
    return float(a), float(b)

class Adam:
    def __init__(self, n, lr): self.m = np.zeros(n); self.v = np.zeros(n); self.t = 0; self.lr = lr
    def step(self, g):
        self.t += 1; self.m = 0.9 * self.m + 0.1 * g; self.v = 0.999 * self.v + 0.001 * g * g
        mh = self.m / (1 - 0.9 ** self.t); vh = self.v / (1 - 0.999 ** self.t)
        return self.lr * mh / (np.sqrt(vh) + 1e-8)

def train_anfis(g_start, X, y, mp_ov=None, mp_mask=None, learn_mf=True, cons='rule', cons_init='expert',
                lam_c=0.5, lam_m=0.5, iters=300, lr_u=0.01, lr_c=0.5, weights=None, b0_mode='prev'):
    """Gradient training of a zero-order TS-FIS (ANFIS-style) with expert anchors.
    g_start : MF genes to start from (GA solution or INIT_GENES); also the anchor for the MF penalty.
    cons    : 'rule' (108 free consequents), 'class' (4 shifts tied per rule class) or None (frozen).
    cons_init: 'expert' (10/35/65/90 anchor) or 'flat' (all 50, no expert information).
    b0_mode : 'prev' (default) fixes the readout offset at logit(training prevalence), so that the original decision
              boundary s = 22.5 (flag != Normal) stays the boundary at which risk equals the base rate and the
              4-level flag keeps its meaning; 'free' lets the offset be learned (better calibrated, but the flag
              boundary then drifts away from 22.5).
    Loss = BCE(sigmoid(k (s - 22.5) + b0)) + lam_c*mean(((C-C_anchor)/50)^2) + lam_m*mean_free(((g-g_anchor)/range)^2)."""
    y = np.asarray(y, float); n = len(y)
    Ca = C0.copy() if cons_init == 'expert' else np.full(108, 50.0)
    g = clip_repair(g_start); g_anchor = g.copy(); rng = np.where(HI > LO, HI - LO, 1.0)
    nfree = max(int(FREE.sum()), 1)
    nd = 108 if cons == 'rule' else (4 if cons == 'class' else 0)
    delta = np.zeros(nd)
    s0, _ = forward(g, X, Ca, mp_ov, mp_mask)
    a, b = platt(s0, y)
    if not (a > 0): a, b = 0.1, -0.1 * THR
    lk, b0 = np.log(a), a * THR + b          # readout: p = sigmoid(k (s - 22.5) + b0), starts at the Platt fit
    if b0_mode == 'prev':
        pr = float(np.clip(y.mean(), 1e-3, 1 - 1e-3)); b0 = float(np.log(pr / (1 - pr))); lk = np.log(max(a, 0.05))
    opt_u = Adam(77, lr_u); opt_d = Adam(max(nd, 1), lr_c); opt_r = Adam(2, 0.02)
    hist = []
    w = np.ones(n) if weights is None else np.asarray(weights, float)
    w = w / w.sum()
    for it in range(iters):
        dexp = delta if cons == 'rule' else (delta[CLASS_ID] if cons == 'class' else 0.0)
        C = np.clip(Ca + dexp, 0, 100)
        s, cache = forward(g, X, C, mp_ov, mp_mask, grad=True)
        k = np.exp(lk); p = _sig(k * (s - THR) + b0)
        eps = 1e-9
        loss = -np.sum(w * (y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps)))
        pen_c = lam_c * np.mean(((C - Ca) / 50.0) ** 2)
        pen_m = lam_m * np.sum((((g - g_anchor) / rng) ** 2)[FREE]) / nfree
        hist.append(loss + (pen_c if cons else 0.0) + (pen_m if learn_mf else 0.0))
        dLds = (p - y) * k * w
        dg, dC = backward(cache, dLds)
        dlk = np.sum(w * (p - y) * (s - THR)) * k
        db0 = np.sum(w * (p - y))
        if learn_mf:
            u = (g - LO) / rng
            du = dg * rng * FREE + lam_m * 2 * ((g - g_anchor) / rng) * FREE / nfree
            u_new = u - opt_u.step(du) * FREE
            g = clip_repair(LO + np.clip(u_new, 0, 1) * rng)
        if cons:
            dCt = dC + lam_c * 2 * (C - Ca) / 2500.0 / 108
            dd = dCt if cons == 'rule' else np.bincount(CLASS_ID, weights=dCt, minlength=4)
            delta = delta - opt_d.step(dd)
            if cons == 'rule': delta = np.clip(Ca + delta, 0, 100) - Ca
        st = opt_r.step(np.array([dlk, db0]))
        lk -= st[0]
        if b0_mode == 'free': b0 -= st[1]
    dexp = delta if cons == 'rule' else (delta[CLASS_ID] if cons == 'class' else 0.0)
    C = np.clip(Ca + dexp, 0, 100)
    return dict(g=g, C=C, k=float(np.exp(lk)), b0=float(b0), hist=hist, g_anchor=g_anchor, Ca=Ca)

def predict(model, X, mp_ov=None, mp_mask=None):
    s, _ = forward(model['g'], X, model['C'], mp_ov, mp_mask)
    return s, _sig(model['k'] * (s - THR) + model['b0'])
