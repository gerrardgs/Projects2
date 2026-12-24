"""
part5_data.py -- rebuilds the SKI 2023 analysis populations exactly as fuzzytrainv2.py (Task 1-3B),
and adds (i) PSU/strata for clustered resampling, (ii) children excluded by listwise deletion, kept
with an explicit missing-premise state, (iii) WHO 3-level severity from the same z-score.
"""
import numpy as np, pandas as pd

MPASI_CODE_MAP = {'a': 0.25, 'b': 0.5, 'c': 1.0, 'd': 2.0, 'e': 3.0, 'f': 4.0, 'g': 5.0, 'h': 6.0,
                  'i': 7.0, 'j': 8.0, 'k': 9.0, 'l': 10.0, 'm': 11.0, 'n': 12.0}
NOISE_PBL = ['88', '88.8', '99', '99.9']; NOISE_BB = ['88.8', '88.3', '99.9']
P_AT_AGE_LE5_AS_MONTH = 6.0   # assumption (documented): 'Tidak berlaku' at age <=5 mo = not yet started, recommended start 6 mo

def _num(s):
    return pd.to_numeric(s.astype(str).str.strip().replace({'': np.nan, ' ': np.nan}), errors='coerce')

def load_who(paths):
    """paths: dict boys_0_24, boys_24_60, girls_0_24, girls_24_60 -> {(sex, month): (L, M, S)}; 24-60 table wins at month 24."""
    lk = {}
    for key, sex in (('boys_0_24', 1), ('boys_24_60', 1), ('girls_0_24', 2), ('girls_24_60', 2)):
        t = pd.read_excel(paths[key]); t.columns = t.columns.str.strip()
        for _, r in t.iterrows():
            lk[(sex, int(r['Month']))] = (float(r['L']), float(r['M']), float(r['S']))
    return lk

def zscore(x, L, M, S):
    return np.where(L != 0, ((x / M) ** np.where(L != 0, L, 1) - 1) / (np.where(L != 0, L, 1) * S), np.log(x / M) / S)

def build_frame(raw_csv, rumah_csv, who_paths):
    raw = pd.read_csv(raw_csv, low_memory=False)
    d = pd.DataFrame({'ID_balita': raw['ID_balita'].astype(str), 'IDRT': raw['IDRT'],
                      'usia': pd.to_numeric(raw['Umur_BLN'], errors='coerce'),
                      'sex': pd.to_numeric(raw['Jenis Kelamin'], errors='coerce'),
                      'tb': _num(raw['Panjang Badan Anak'])})
    bb = raw['Berat Badan Saat Data Diambil'].astype(str).str.strip()
    d['bb'] = _num(raw['Berat Badan Saat Data Diambil']).where(~bb.isin(NOISE_BB)) * 1000
    pb = raw['Panjang Badan Lahir'].astype(str).str.strip()
    d['pbl'] = _num(raw['Panjang Badan Lahir']).where(~pb.isin(NOISE_PBL))
    mc = raw['I43_MP ASI'].astype(str).str.strip().str.lower()
    d['mp_code'] = mc
    d['mp'] = mc.map(MPASI_CODE_MAP)
    d['core_ok'] = (d.usia.between(0, 59) & d.sex.isin([1, 2]) & d.tb.between(35, 130) & d.bb.between(1500, 30000))
    d['pbl_ok'] = d.pbl.between(25, 60)
    d['mp_state'] = np.where(d.mp.between(0, 12), 'ok',
                     np.where((mc == 'p') & (d.usia <= 5), 'p5', 'unk'))
    d.loc[d.mp_state == 'p5', 'mp'] = P_AT_AGE_LE5_AS_MONTH
    lk = load_who(who_paths)
    z = np.full(len(d), np.nan)
    ok = d.core_ok.values
    for i in np.where(ok)[0]:
        L, M, S = lk[(int(d.sex.iat[i]), int(d.usia.iat[i]))]
        z[i] = zscore(np.array(d.tb.iat[i]), L, M, S)
    d['haz'] = z
    d['y'] = (d.haz < -2.0).astype(float).where(ok)
    d['sev'] = np.where(d.haz < -3, 2, np.where(d.haz < -2, 1, 0))
    if rumah_csv is None:                       # fallback: households as clusters
        d['psu'] = 'RT_' + d['IDRT'].astype(str)
        return d
    rt = pd.read_csv(rumah_csv, sep=';', decimal=',', usecols=['IDRT', 'STRATA', 'PSU'], low_memory=False).drop_duplicates('IDRT')
    d = d.merge(rt, on='IDRT', how='left')
    d['psu'] = d['STRATA'].astype(str) + '_' + d['PSU'].astype(str)
    return d

def population(d, name):
    """P389 current pipeline | P_ext: pbl not required and 'p'(<=5mo) kept | P_all: + children <24mo with unknown mpasi | P_1630: all valid, unknown mpasi allowed."""
    c = d.core_ok
    if name == 'P389': m = c & d.pbl_ok & (d.mp_state == 'ok')
    elif name == 'P462': m = c & d.pbl_ok & d.mp_state.isin(['ok', 'p5'])
    elif name == 'P_ext': m = c & d.mp_state.isin(['ok', 'p5'])
    elif name == 'P_all': m = c & (d.usia < 24)
    elif name == 'P_1630': m = c
    else: raise ValueError(name)
    return d[m].reset_index(drop=True)

def as_X(df):
    return {'usia': df.usia.values.astype(float), 'tb': df.tb.values.astype(float), 'bb': df.bb.values.astype(float),
            'mp': df.mp.values.astype(float), 'sex': df.sex.values.astype(int)}
