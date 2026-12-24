"""
part5_norm.py -- learned, label-free normalisation of height AND weight for age and sex.

For each sex and each measure v (height in cm, weight in g), on the TRAINING rows of a fold only:
  location  m(t)  = b0 + b1 * sqrt(t)                      (OLS of v on sqrt(age in months))
  scale     sd(t) = sqrt(pi/2) * (c0 + c1 * sqrt(t))      (OLS of |residual| on sqrt(age); for a normal
                                                             residual E|e| = sd * sqrt(2/pi)), floored at 0.5 cm / 100 g
  index     z     = (v - m(t)) / sd(t)
The outcome is never used, so test children are normalised exactly like new patients.
No WHO table enters the model. Height is treated exactly as in Part 4.
"""
import numpy as np
FLOOR = {'tb': 0.5, 'bb': 100.0}

def _ols(x, y):
    A = np.column_stack([np.ones_like(x), x]); return np.linalg.lstsq(A, y, rcond=None)[0]

def fit_ref(X):
    ref = {}
    for sx in np.unique(X['sex']):
        m = X['sex'] == sx; t = np.sqrt(X['usia'][m]); ref[int(sx)] = {}
        for v in ('tb', 'bb'):
            h = X[v][m]; b = _ols(t, h); r = np.abs(h - (b[0] + b[1] * t)); c = _ols(t, r)
            ref[int(sx)][v] = dict(b0=float(b[0]), b1=float(b[1]), c0=float(c[0]), c1=float(c[1]))
    return ref

def z_index(X, ref, v):
    z = np.full(len(X[v]), np.nan)
    for sx, q in ref.items():
        p = q[v]; m = X['sex'] == sx; t = np.sqrt(X['usia'][m])
        sd = np.maximum(np.sqrt(np.pi / 2) * (p['c0'] + p['c1'] * t), FLOOR[v])
        z[m] = (X[v][m] - (p['b0'] + p['b1'] * t)) / sd
    return z

def z_height(X, ref): return z_index(X, ref, 'tb')

def apply(X, ref):
    Y = dict(X); Y['tb'] = z_index(X, ref, 'tb'); Y['bb'] = z_index(X, ref, 'bb'); return Y
