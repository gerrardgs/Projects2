"""
part4_norm.py -- learned, label-free normalisation of height for age and sex (variant C1).

For each sex, on the TRAINING rows of a fold only:
  location  m(t)  = b0 + b1 * sqrt(t)                      (OLS of height on sqrt(age in months))
  scale     sd(t) = sqrt(pi/2) * (c0 + c1 * sqrt(t))      (OLS of |residual| on sqrt(age); for a normal
                                                             residual E|e| = sd * sqrt(2/pi)), floored at 0.5 cm
  index     z     = (height - m(t)) / sd(t)
The outcome is never used, so test children are normalised exactly like new patients.
No WHO table enters the model.
"""
import numpy as np

def _ols(x, y):
    A = np.column_stack([np.ones_like(x), x]); return np.linalg.lstsq(A, y, rcond=None)[0]

def fit_ref(X):
    ref = {}
    for sx in np.unique(X['sex']):
        m = X['sex'] == sx; t = np.sqrt(X['usia'][m]); h = X['tb'][m]
        b = _ols(t, h); r = np.abs(h - (b[0] + b[1] * t)); c = _ols(t, r)
        ref[int(sx)] = dict(b0=float(b[0]), b1=float(b[1]), c0=float(c[0]), c1=float(c[1]))
    return ref

def z_height(X, ref):
    z = np.full(len(X['tb']), np.nan)
    for sx, p in ref.items():
        m = X['sex'] == sx; t = np.sqrt(X['usia'][m])
        sd = np.maximum(np.sqrt(np.pi / 2) * (p['c0'] + p['c1'] * t), 0.5)
        z[m] = (X['tb'][m] - (p['b0'] + p['b1'] * t)) / sd
    return z

def apply(X, ref):
    Y = dict(X); Y['tb'] = z_height(X, ref); return Y
