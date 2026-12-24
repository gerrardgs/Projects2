"""
part5_base.py  --  Part 5 (Part 3 with height and weight normalised for age and sex) for STUNTOR.

Self-contained, vectorised (numpy) re-implementation of the zero-order Takagi-Sugeno
FIS in fuzzytrainv2.py, plus an analytic backward pass so that membership-function (MF)
parameters and rule consequents can be trained by gradient descent (ANFIS style).

Nothing in the existing project files is modified. If fuzzytrainv2.py is importable
(it needs deap and matplotlib), call check_against_fuzzytrainv2() to assert that the
constants below are identical to the original ones.
"""
import numpy as np

# ----------------------------------------------------------------------------
# Rule base: 108 patterns (shared by both sexes -> 216 rules). Letters per position:
#   usia  M=Muda S=Sedang T=Tua
#   tb    P=Pendek N=Normal T=Tinggi
#   bb    K=Kurang N=Normal L=Lebih O=Obesitas
#   mpasi C=TerlaCepat N=Normal L=Lambat
# ----------------------------------------------------------------------------
_R = {
 'high':   "TPKC TPKN TPKL SPKC SPKL SPKN TPNC TPNL MPKC MPKL",
 'medium': "MPKN MPNC MPNL SPNC SPNL SPNN TPNN SNKC SNKL TNKC TNKL TNKN "
           "MPLC MPLN MPLL SPLC SPLN SPLL TPLC TPLN TPLL MPOC MPON MPOL SPOC SPON SPOL TPOC TPON TPOL",
 'low':    "MPNN MNKN MNKC MNKL SNKN MNNC MNNL SNNC SNNL TNNC TNNL MTKC MTKN MTKL STKC STKN STKL TTKC TTKN TTKL",
 'normal': "MNNN SNNN TNNN MTNN STNN TTNN MTNC MTNL STNC STNL TTNC TTNL MNLN SNLN TNLN MNLC MNLL SNLC SNLL TNLC TNLL "
           "MTLC MTLN MTLL STLC STLN STLL TTLC TTLN TTLL MNOC MNON MNOL SNOC SNON SNOL TNOC TNON TNOL "
           "MTOC MTON MTOL STOC STON STOL TTOC TTON TTOL",
}
CONSEQUENT = {'high': 90.0, 'medium': 65.0, 'low': 35.0, 'normal': 10.0}
FALLBACK = 35.0          # defuzzify_sugeno() returns CONSEQUENTS['low'] if no rule fires
_UI = {'M': 0, 'S': 1, 'T': 2}; _TI = {'P': 0, 'N': 1, 'T': 2}
_BI = {'K': 0, 'N': 1, 'L': 2, 'O': 3}; _MI = {'C': 0, 'N': 1, 'L': 2}
RULES = []
for _cls, _s in _R.items():
    for _t in _s.split():
        RULES.append((_UI[_t[0]], _TI[_t[1]], _BI[_t[2]], _MI[_t[3]], _cls))
assert len(RULES) == 108 and len({r[:4] for r in RULES}) == 108, "rule table must cover the 3x3x4x3 grid once"
RU = np.array([r[0] for r in RULES]); RT = np.array([r[1] for r in RULES])
RB = np.array([r[2] for r in RULES]); RM = np.array([r[3] for r in RULES])
RCLS = np.array([r[4] for r in RULES])
C0 = np.array([CONSEQUENT[c] for c in RCLS])          # expert consequents (anchor)
CLASS_ID = np.array([['high', 'medium', 'low', 'normal'].index(c) for c in RCLS])
_OH = []
for _idx, _S in ((RU, 3), (RT, 3), (RB, 4), (RM, 3)):
    oh = np.zeros((108, _S)); oh[np.arange(108), _idx] = 1; _OH.append(oh)

# ----------------------------------------------------------------------------
# Gene layout (77 genes, identical to fuzzytrainv2.decode_individual)
# ----------------------------------------------------------------------------
INIT_GENES = np.array(
    [0, 0, 6, 18,  12, 30, 48,  42, 52, 59, 59,                                   # usia
     38, 38, 55, 70,  60, 70, 100, 110,  100, 110, 130, 130,                       # tb_l
     38, 38, 53, 68,  58, 68, 98, 108,  98, 108, 130, 130,                         # tb_p
     1500, 1500, 5000, 8000,  6000, 8000, 15000, 18000,  15000, 18000, 22000,
     20000, 23000, 30000, 30000,                                                   # bb_l
     1500, 1500, 4500, 7500,  5500, 7500, 14000, 17000,  14000, 17000, 21000,
     19000, 22000, 28000, 28000,                                                   # bb_p
     0, 0, 3, 5,  4, 5.5, 6.5, 8,  7, 8, 12, 12], dtype=float)                     # mpasi
GENE_BOUNDS = np.array(
    [(0,0),(0,0),(3,12),(12,24), (6,18),(20,36),(36,54), (30,48),(42,56),(59,59),(59,59),
     (35,42),(35,42),(45,60),(60,80), (50,70),(60,80),(90,105),(100,115), (90,105),(100,115),(125,135),(125,135),
     (35,42),(35,42),(43,58),(58,75), (48,65),(58,75),(88,103),(98,113), (88,103),(98,113),(125,135),(125,135),
     (1000,2000),(1000,2000),(3000,6000),(6000,10000), (4000,8000),(6000,10000),(13000,17000),(16000,20000),
     (13000,17000),(16000,20000),(20000,24000), (18000,22000),(21000,25000),(28000,32000),(28000,32000),
     (1000,2000),(1000,2000),(2500,5500),(5500,9000), (3500,7000),(5500,9000),(12000,16000),(15000,19000),
     (12000,16000),(15000,19000),(19000,23000), (17000,21000),(20000,24000),(26000,30000),(26000,30000),
     (0,0),(0,0),(2,4),(3,6), (3,5),(4,6),(5.5,7.5),(6,9), (5.5,7.5),(6,9),(12,12),(12,12)], dtype=float)
assert len(INIT_GENES) == 77 and len(GENE_BOUNDS) == 77
LO, HI = GENE_BOUNDS[:, 0], GENE_BOUNDS[:, 1]

# ---------------------------------------------------------------------------- PART 4 (variant C1)
# Height enters as an age- and sex-normalised index z = (height - m_sex(age)) / sd_sex(age), where the
# reference curves are fitted on each training fold (part5_norm.py). Genes 11-34 therefore live on the
# z scale, and the same design starting point is used for both sexes. These starting points and bounds
# are a design choice motivated by the -2 SD convention of the WHO standard; they are NOT expert values.
_TBZ_INIT = [-6, -6, -2.5, -1.5,  -2.5, -1.5, 1.5, 2.5,  1.5, 2.5, 6, 6]
_TBZ_BOUNDS = [(-6, -6), (-6, -6), (-4, -1), (-3, 0),  (-4, -1), (-3, 0), (0, 3), (1, 4),  (0, 3), (1, 4), (6, 6), (6, 6)]
INIT_GENES[11:23] = _TBZ_INIT; INIT_GENES[23:35] = _TBZ_INIT
GENE_BOUNDS[11:23] = _TBZ_BOUNDS; GENE_BOUNDS[23:35] = _TBZ_BOUNDS
# PART 5: weight enters as an index of the same form. Genes 35-64 live on the z scale. The under/normal/over limits
# mirror the height sets (fixed before any Part 5 result was seen); 'Obesitas' starts one unit above 'Lebih'. Design choice, NOT expert values.
_BBZ_INIT = [-6, -6, -2.5, -1.5,  -2.5, -1.5, 1.5, 2.5,  1.5, 2.5, 3.5,  2.5, 3.5, 6, 6]
_BBZ_BOUNDS = [(-6, -6), (-6, -6), (-4, -1), (-3, 0),  (-4, -1), (-3, 0), (0, 3), (1, 4),  (0, 3), (1, 4), (2, 5),  (1, 4), (2, 5), (6, 6), (6, 6)]
INIT_GENES[35:50] = _BBZ_INIT; INIT_GENES[50:65] = _BBZ_INIT
GENE_BOUNDS[35:50] = _BBZ_BOUNDS; GENE_BOUNDS[50:65] = _BBZ_BOUNDS
LO, HI = GENE_BOUNDS[:, 0], GENE_BOUNDS[:, 1]
assert np.all((INIT_GENES >= LO) & (INIT_GENES <= HI))

# (gene start, type) per fuzzy set; 'closed' = no shoulder, 'tri' = triangle (a,b,c)
SETS = {
 'usia': [(0, 'closed'), (4, 'tri'), (7, 'closed')],
 'tb_l': [(11, 'trap'), (15, 'trap'), (19, 'trap')],
 'tb_p': [(23, 'trap'), (27, 'trap'), (31, 'trap')],
 'bb_l': [(35, 'trap'), (39, 'trap'), (43, 'tri'), (46, 'trap')],
 'bb_p': [(50, 'trap'), (54, 'trap'), (58, 'tri'), (61, 'trap')],
 'mp':   [(65, 'trap'), (69, 'trap'), (73, 'trap')],
}
TIE_LEFT = [11, 23, 35, 50, 65]     # lowest set of tb/bb/mpasi: b := a  (left shoulder)
TIE_RIGHT = [19, 31, 46, 61, 73]    # highest set: c := d (right shoulder)
DEAD = np.zeros(77, bool)           # genes that are tied (not free)
for g in TIE_LEFT: DEAD[g + 1] = True
for g in TIE_RIGHT: DEAD[g + 2] = True
FREE = (HI > LO) & ~DEAD            # genes that can move

def eff_genes(g):
    e = np.array(g, dtype=float)
    for t in TIE_LEFT: e[t + 1] = e[t]
    for t in TIE_RIGHT: e[t + 2] = e[t + 3]
    return e

def clip_repair(g):
    """Clip to GA bounds and keep a<=b<=c<=d inside every fuzzy set."""
    g = np.clip(np.array(g, dtype=float), LO, HI)
    for sets in SETS.values():
        for g0, typ in sets:
            n = 3 if typ == 'tri' else 4
            seg = np.maximum.accumulate(g[g0:g0 + n])
            g[g0:g0 + n] = np.clip(seg, LO[g0:g0 + n], HI[g0:g0 + n])
            g[g0:g0 + n] = np.maximum.accumulate(g[g0:g0 + n])
    return g

def _P(e, sets):
    rows, closed = [], []
    for g0, typ in sets:
        if typ == 'tri': rows.append([e[g0], e[g0 + 1], e[g0 + 1], e[g0 + 2]])
        else: rows.append(list(e[g0:g0 + 4]))
        closed.append(typ == 'closed')
    return np.array(rows), np.array(closed)

def _trap(x, P, closed, grad):
    """Vectorised twin of fuzzytrainv2.trapezoid / trapezoid_closed (shoulders when a==b or c==d)."""
    x = x[:, None]
    a, b, c, d = (P[None, :, k] for k in range(4))
    cl = closed[None, :]
    one = ((a == b) & ~cl & (x <= b)) | ((c == d) & ~cl & (x >= c))
    zero = (x <= a) | (x >= d)
    ba = np.where(b > a, b - a, 1.0); dc = np.where(d > c, d - c, 1.0)
    mu = np.where(one, 1.0, np.where(zero, 0.0,
         np.where(x < b, (x - a) / ba, np.where(x <= c, 1.0, (d - x) / dc))))
    if not grad: return mu, None
    nz = ~one & ~zero
    rr = nz & (x < b); ff = nz & ~(x < b) & ~(x <= c)
    dP = np.zeros(mu.shape + (4,))
    dP[..., 0] = np.where(rr, (x - b) / ba ** 2, 0.0)
    dP[..., 1] = np.where(rr, -(x - a) / ba ** 2, 0.0)
    dP[..., 2] = np.where(ff, (d - x) / dc ** 2, 0.0)
    dP[..., 3] = np.where(ff, (x - c) / dc ** 2, 0.0)
    return mu, dP

def mp_memberships(genes, mp):
    """(n,3) memberships of the three mpasi sets (TerlaCepat, Normal, Lambat)."""
    e = eff_genes(genes); Pm, cm = _P(e, SETS['mp'])
    return _trap(np.nan_to_num(np.asarray(mp, float), nan=0.0), Pm, cm, False)[0]

def forward(genes, X, C=None, mp_ov=None, mp_mask=None, grad=False):
    """X: dict usia,tb,bb,mp (float arrays) and sex (1=L,2=P). Returns score s (n,) and a cache.
    mp_ov (n,3) / mp_mask (n,) replace the three mpasi memberships of the masked rows
    (used for missing-premise handling); those rows give no gradient to the mpasi MFs."""
    C = C0 if C is None else C
    e = eff_genes(genes)
    male = (np.asarray(X['sex']) == 1)[:, None]
    Pu, cu = _P(e, SETS['usia']); mu_u, d_u = _trap(X['usia'], Pu, cu, grad)
    Pl, cl_ = _P(e, SETS['tb_l']); Pp, cp_ = _P(e, SETS['tb_p'])
    mtl, dtl = _trap(X['tb'], Pl, cl_, grad); mtp, dtp = _trap(X['tb'], Pp, cp_, grad)
    mu_t = np.where(male, mtl, mtp)
    Pl, cl_ = _P(e, SETS['bb_l']); Pp, cp_ = _P(e, SETS['bb_p'])
    mbl, dbl = _trap(X['bb'], Pl, cl_, grad); mbp, dbp = _trap(X['bb'], Pp, cp_, grad)
    mu_b = np.where(male, mbl, mbp)
    Pm, cm = _P(e, SETS['mp'])
    xm = np.nan_to_num(np.asarray(X['mp'], float), nan=0.0)
    mu_m, d_m = _trap(xm, Pm, cm, grad)
    if mp_mask is not None and np.any(mp_mask):
        mu_m = mu_m.copy(); mu_m[mp_mask] = mp_ov[mp_mask]
        if grad: d_m = d_m.copy(); d_m[mp_mask] = 0.0
    A = np.stack([mu_u[:, RU], mu_t[:, RT], mu_b[:, RB], mu_m[:, RM]], axis=2)
    arg = A.argmin(2); w = A.min(2)
    den = w.sum(1); ok = den > 0; dens = np.where(ok, den, 1.0)
    s = np.where(ok, (w * C[None, :]).sum(1) / dens, FALLBACK)
    cache = dict(g=np.asarray(genes, float), C=C, w=w, arg=arg, den=dens, ok=ok, s=s, male=male[:, 0],
                 d=(d_u, dtl, dtp, dbl, dbp, d_m)) if grad else {'ok': ok}
    return s, cache

def backward(cache, dLds):
    """Gradient of sum_i dLds_i * s_i w.r.t. the 77 genes and the 108 consequents."""
    w, arg, den, ok, s, C = cache['w'], cache['arg'], cache['den'], cache['ok'], cache['s'], cache['C']
    f = (ok * dLds)[:, None]
    gw = (C[None, :] - s[:, None]) / den[:, None] * f
    dC = (w / den[:, None] * f).sum(0)
    G = [(gw * (arg == v)) @ _OH[v] for v in range(4)]          # dL/dmu per variable (n,S)
    d_u, dtl, dtp, dbl, dbp, d_m = cache['d']
    male = cache['male'][:, None]
    dg = np.zeros(77)
    def put(G_, dP, sets, rows=None):
        if rows is not None: G_ = G_ * rows
        dt = np.einsum('ns,nsk->sk', G_, dP)
        for (g0, typ), t in zip(sets, dt):
            if typ == 'tri': dg[g0] += t[0]; dg[g0 + 1] += t[1] + t[2]; dg[g0 + 2] += t[3]
            else: dg[g0:g0 + 4] += t
    put(G[0], d_u, SETS['usia'])
    put(G[1], dtl, SETS['tb_l'], male); put(G[1], dtp, SETS['tb_p'], ~male)
    put(G[2], dbl, SETS['bb_l'], male); put(G[2], dbp, SETS['bb_p'], ~male)
    put(G[3], d_m, SETS['mp'])
    for t in TIE_LEFT: dg[t] += dg[t + 1]; dg[t + 1] = 0.0
    for t in TIE_RIGHT: dg[t + 3] += dg[t + 2]; dg[t + 2] = 0.0
    return dg, dC

# ----------------------------------------------------------------------------
# Output side: priority flag exactly as get_priority_flag() in fuzzytrainv2.py
# ----------------------------------------------------------------------------
def _trapz(x, a, b, c, d):
    left = a == b; right = c == d
    if left and x <= b: return 1.0
    if right and x >= c: return 1.0
    if x <= a or x >= d: return 0.0
    if x < b: return (x - a) / (b - a)
    if x <= c: return 1.0
    return (d - x) / (d - c)

def flag_index(s):
    """0=Normal 1=LOW 2=MEDIUM 3=HIGH (argmax of output memberships, first max wins)."""
    s = np.atleast_1d(np.asarray(s, float)); out = np.zeros(len(s), int)
    for i, r in enumerate(s):
        mn = 1.0 if r <= 0 else _trapz(r, -1, 0, 15, 30)
        ml = _trapz(r, 15, 30, 30, 60); mm = _trapz(r, 45, 60, 60, 75)
        mh = 1.0 if r >= 100 else _trapz(r, 75, 90, 100, 101)
        out[i] = int(np.argmax([mn, ml, mm, mh]))
    return out

def genes_from_mf_json(mf):
    """Flatten the 'mf_params' dict of trained_model.json into the 77-gene vector."""
    g = []
    def add(var, names):
        for nm in names:
            typ, p = mf[var][nm]; g.extend(p)
    add('usia', ['Muda', 'Sedang', 'Tua']); add('tb_l', ['Pendek', 'Normal', 'Tinggi'])
    add('tb_p', ['Pendek', 'Normal', 'Tinggi']); add('bb_l', ['Kurang', 'Normal', 'Lebih', 'Obesitas'])
    add('bb_p', ['Kurang', 'Normal', 'Lebih', 'Obesitas']); add('mpasi', ['TerlaCepat', 'Normal', 'Lambat'])
    return np.array(g, float)

def check_against_fuzzytrainv2():
    """Run from Projects2/train: asserts rule table, initial genes and bounds equal the originals."""
    import fuzzytrainv2 as F
    mine = sorted((int(a), int(b), int(c), int(d), k) for a, b, c, d, k in RULES)
    um = {'Muda': 0, 'Sedang': 1, 'Tua': 2}; tm = {'Pendek': 0, 'Normal': 1, 'Tinggi': 2}
    bm = {'Kurang': 0, 'Normal': 1, 'Lebih': 2, 'Obesitas': 3}; mm = {'TerlaCepat': 0, 'Normal': 1, 'Lambat': 2}
    theirs = sorted((um[r[0]], tm[r[1]], bm[r[2]], mm[r[3]], r[4]) for r in F.RULES_108)
    assert mine == theirs, 'rule table differs'
    assert np.allclose(INIT_GENES, F.encode_initial()), 'initial genes differ'
    assert np.allclose(GENE_BOUNDS, np.array(F.GENE_BOUNDS, float)), 'gene bounds differ'
    assert F.CONSEQUENTS == {k: int(v) for k, v in CONSEQUENT.items()}, 'consequents differ'
    return True
