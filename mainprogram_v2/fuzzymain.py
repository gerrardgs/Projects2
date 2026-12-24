#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from flask import Flask, render_template, request, redirect, url_for, jsonify
import pandas as pd
import numpy as np
import json
import os
import csv
import sys
import math
import shutil
import threading
from datetime import datetime

# ============================================================================
# PATH CONFIGURATION
# ============================================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TRAIN_DIR = os.path.join(os.path.dirname(BASE_DIR), 'train')

MODEL_DIR       = os.path.join(BASE_DIR, 'model')
MODEL_PATH      = os.path.join(MODEL_DIR, 'web_model.json')   # model Part 5: tinggi dan berat dinormalisasi menurut umur
RAW_DATASET     = os.path.join(TRAIN_DIR, 'dataset', 'Individu_balita_2023_merged.csv')
PART5_DIR       = os.path.join(TRAIN_DIR, 'part5')
WHO_ZS_DIR      = os.path.join(TRAIN_DIR, 'zs')

HISTORY_DIR     = os.path.join(BASE_DIR, 'history')
HISTORY_CSV     = os.path.join(HISTORY_DIR, 'history.csv')

os.makedirs(HISTORY_DIR, exist_ok=True)

WHO_TABLE_PATHS = {
    'boys_0_24':   os.path.join(WHO_ZS_DIR, 'boys02.xlsx'),
    'boys_24_60':  os.path.join(WHO_ZS_DIR, 'boys25.xlsx'),
    'girls_0_24':  os.path.join(WHO_ZS_DIR, 'girls02.xlsx'),
    'girls_24_60': os.path.join(WHO_ZS_DIR, 'girls25.xlsx'),
}


# ============================================================================
# FUZZY LOGIC (fungsi keanggotaan dan aturan identik dengan fuzzytrainv2.py)
# ============================================================================
def trapezoid(x, a, b, c, d):
    # Fungsi keanggotaan trapesium dengan dukungan bentuk BAHU (shoulder)
    # untuk himpunan di ujung domain. Konsisten dengan definisi pada pipeline
    # pelatihan (fuzzytrainv2.py):
    #   - Bila a == b (himpunan terendah): sisi kiri berbentuk bahu, sehingga
    #     seluruh x <= b memiliki derajat keanggotaan penuh (mu = 1). Ini
    #     menjamin nilai ekstrem rendah (mis. MP-ASI 0 / belum diberi) tetap
    #     memiliki keanggotaan penuh.
    #   - Bila c == d (himpunan tertinggi): sisi kanan berbentuk bahu, sehingga
    #     seluruh x >= c memiliki keanggotaan penuh (mis. MP-ASI >= 12 bulan).
    # Himpunan tengah (a < b dan c < d) tetap trapesium biasa.
    left_shoulder = (a == b)
    right_shoulder = (c == d)
    if left_shoulder and x <= b:
        return 1.0
    if right_shoulder and x >= c:
        return 1.0
    if x <= a or x >= d:
        return 0.0
    elif a < x < b:
        return (x - a) / (b - a)
    elif b <= x <= c:
        return 1.0
    elif c < x < d:
        return (d - x) / (d - c)
    return 0.0

def triangle(x, a, b, c):
    return trapezoid(x, a, b, b, c)

def trapezoid_closed(x, a, b, c, d):
    # Trapesium TERTUTUP murni (tanpa bahu) - dipakai untuk variabel Usia agar
    # batas 0-59 bulan tegas. Konsisten dengan fuzzytrainv2.py.
    if x <= a or x >= d:
        return 0.0
    elif a < x < b:
        return (x - a) / (b - a)
    elif b <= x <= c:
        return 1.0
    elif c < x < d:
        return (d - x) / (d - c)
    return 0.0

def eval_mf(x, mf_type, params):
    if mf_type == 'trap':
        return trapezoid(x, *params)
    elif mf_type == 'trap_closed':
        return trapezoid_closed(x, *params)
    elif mf_type == 'tri':
        return triangle(x, *params)
    return 0.0


CONSEQUENTS = {'high': 90, 'medium': 65, 'low': 35, 'normal': 10}
FALLBACK = float(CONSEQUENTS['low'])   # skor bila tidak ada aturan yang aktif

# 108 Rules eksplisit (identik dengan fuzzytrainv2.py)
RULES_108 = [
    ('Tua','Pendek','Kurang','TerlaCepat','high'),
    ('Tua','Pendek','Kurang','Normal','high'),
    ('Tua','Pendek','Kurang','Lambat','high'),
    ('Sedang','Pendek','Kurang','TerlaCepat','high'),
    ('Sedang','Pendek','Kurang','Lambat','high'),
    ('Sedang','Pendek','Kurang','Normal','high'),
    ('Tua','Pendek','Normal','TerlaCepat','high'),
    ('Tua','Pendek','Normal','Lambat','high'),
    ('Muda','Pendek','Kurang','TerlaCepat','high'),
    ('Muda','Pendek','Kurang','Lambat','high'),
    ('Muda','Pendek','Kurang','Normal','medium'),
    ('Muda','Pendek','Normal','TerlaCepat','medium'),
    ('Muda','Pendek','Normal','Lambat','medium'),
    ('Sedang','Pendek','Normal','TerlaCepat','medium'),
    ('Sedang','Pendek','Normal','Lambat','medium'),
    ('Sedang','Pendek','Normal','Normal','medium'),
    ('Tua','Pendek','Normal','Normal','medium'),
    ('Sedang','Normal','Kurang','TerlaCepat','medium'),
    ('Sedang','Normal','Kurang','Lambat','medium'),
    ('Tua','Normal','Kurang','TerlaCepat','medium'),
    ('Tua','Normal','Kurang','Lambat','medium'),
    ('Tua','Normal','Kurang','Normal','medium'),
    ('Muda','Pendek','Lebih','TerlaCepat','medium'),
    ('Muda','Pendek','Lebih','Normal','medium'),
    ('Muda','Pendek','Lebih','Lambat','medium'),
    ('Sedang','Pendek','Lebih','TerlaCepat','medium'),
    ('Sedang','Pendek','Lebih','Normal','medium'),
    ('Sedang','Pendek','Lebih','Lambat','medium'),
    ('Tua','Pendek','Lebih','TerlaCepat','medium'),
    ('Tua','Pendek','Lebih','Normal','medium'),
    ('Tua','Pendek','Lebih','Lambat','medium'),
    ('Muda','Pendek','Obesitas','TerlaCepat','medium'),
    ('Muda','Pendek','Obesitas','Normal','medium'),
    ('Muda','Pendek','Obesitas','Lambat','medium'),
    ('Sedang','Pendek','Obesitas','TerlaCepat','medium'),
    ('Sedang','Pendek','Obesitas','Normal','medium'),
    ('Sedang','Pendek','Obesitas','Lambat','medium'),
    ('Tua','Pendek','Obesitas','TerlaCepat','medium'),
    ('Tua','Pendek','Obesitas','Normal','medium'),
    ('Tua','Pendek','Obesitas','Lambat','medium'),
    ('Muda','Pendek','Normal','Normal','low'),
    ('Muda','Normal','Kurang','Normal','low'),
    ('Muda','Normal','Kurang','TerlaCepat','low'),
    ('Muda','Normal','Kurang','Lambat','low'),
    ('Sedang','Normal','Kurang','Normal','low'),
    ('Muda','Normal','Normal','TerlaCepat','low'),
    ('Muda','Normal','Normal','Lambat','low'),
    ('Sedang','Normal','Normal','TerlaCepat','low'),
    ('Sedang','Normal','Normal','Lambat','low'),
    ('Tua','Normal','Normal','TerlaCepat','low'),
    ('Tua','Normal','Normal','Lambat','low'),
    ('Muda','Tinggi','Kurang','TerlaCepat','low'),
    ('Muda','Tinggi','Kurang','Normal','low'),
    ('Muda','Tinggi','Kurang','Lambat','low'),
    ('Sedang','Tinggi','Kurang','TerlaCepat','low'),
    ('Sedang','Tinggi','Kurang','Normal','low'),
    ('Sedang','Tinggi','Kurang','Lambat','low'),
    ('Tua','Tinggi','Kurang','TerlaCepat','low'),
    ('Tua','Tinggi','Kurang','Normal','low'),
    ('Tua','Tinggi','Kurang','Lambat','low'),
    ('Muda','Normal','Normal','Normal','normal'),
    ('Sedang','Normal','Normal','Normal','normal'),
    ('Tua','Normal','Normal','Normal','normal'),
    ('Muda','Tinggi','Normal','Normal','normal'),
    ('Sedang','Tinggi','Normal','Normal','normal'),
    ('Tua','Tinggi','Normal','Normal','normal'),
    ('Muda','Tinggi','Normal','TerlaCepat','normal'),
    ('Muda','Tinggi','Normal','Lambat','normal'),
    ('Sedang','Tinggi','Normal','TerlaCepat','normal'),
    ('Sedang','Tinggi','Normal','Lambat','normal'),
    ('Tua','Tinggi','Normal','TerlaCepat','normal'),
    ('Tua','Tinggi','Normal','Lambat','normal'),
    ('Muda','Normal','Lebih','Normal','normal'),
    ('Sedang','Normal','Lebih','Normal','normal'),
    ('Tua','Normal','Lebih','Normal','normal'),
    ('Muda','Normal','Lebih','TerlaCepat','normal'),
    ('Muda','Normal','Lebih','Lambat','normal'),
    ('Sedang','Normal','Lebih','TerlaCepat','normal'),
    ('Sedang','Normal','Lebih','Lambat','normal'),
    ('Tua','Normal','Lebih','TerlaCepat','normal'),
    ('Tua','Normal','Lebih','Lambat','normal'),
    ('Muda','Tinggi','Lebih','TerlaCepat','normal'),
    ('Muda','Tinggi','Lebih','Normal','normal'),
    ('Muda','Tinggi','Lebih','Lambat','normal'),
    ('Sedang','Tinggi','Lebih','TerlaCepat','normal'),
    ('Sedang','Tinggi','Lebih','Normal','normal'),
    ('Sedang','Tinggi','Lebih','Lambat','normal'),
    ('Tua','Tinggi','Lebih','TerlaCepat','normal'),
    ('Tua','Tinggi','Lebih','Normal','normal'),
    ('Tua','Tinggi','Lebih','Lambat','normal'),
    ('Muda','Normal','Obesitas','TerlaCepat','normal'),
    ('Muda','Normal','Obesitas','Normal','normal'),
    ('Muda','Normal','Obesitas','Lambat','normal'),
    ('Sedang','Normal','Obesitas','TerlaCepat','normal'),
    ('Sedang','Normal','Obesitas','Normal','normal'),
    ('Sedang','Normal','Obesitas','Lambat','normal'),
    ('Tua','Normal','Obesitas','TerlaCepat','normal'),
    ('Tua','Normal','Obesitas','Normal','normal'),
    ('Tua','Normal','Obesitas','Lambat','normal'),
    ('Muda','Tinggi','Obesitas','TerlaCepat','normal'),
    ('Muda','Tinggi','Obesitas','Normal','normal'),
    ('Muda','Tinggi','Obesitas','Lambat','normal'),
    ('Sedang','Tinggi','Obesitas','TerlaCepat','normal'),
    ('Sedang','Tinggi','Obesitas','Normal','normal'),
    ('Sedang','Tinggi','Obesitas','Lambat','normal'),
    ('Tua','Tinggi','Obesitas','TerlaCepat','normal'),
    ('Tua','Tinggi','Obesitas','Normal','normal'),
    ('Tua','Tinggi','Obesitas','Lambat','normal'),
]


# ============================================================================
# MODEL & WHO LOADING
# ============================================================================
def load_trained_model(path=None):
    """Muat model Part 5. Tanpa model ini aplikasi tidak boleh menilai anak, jadi galat dibiarkan muncul."""
    path = path or MODEL_PATH
    with open(path, 'r', encoding='utf-8') as f:
        model = json.load(f)
    if model.get('model_type') != 'part5_normalised':
        raise ValueError(f"Bukan model Part 5: {path}")
    model['_mf'] = {v: {k: (t, p) for k, (t, p) in c.items()} for v, c in model['mf_params'].items()}
    model['_cons'] = {tuple(r[:4]): float(r[5]) for r in model['rule_consequents']}
    if set(model['_cons']) != {r[:4] for r in RULES_108}:
        raise ValueError("Tabel aturan pada model tidak lengkap")
    print(f"[OK] Model terlatih dimuat: {path}")
    return model


def load_who_tables():
    who_lookup = {}
    for table_key, fpath in WHO_TABLE_PATHS.items():
        if not os.path.exists(fpath):
            print(f"[!] WHO table tidak ditemukan: {fpath}")
            continue
        jk = 1 if 'boys' in table_key else 2
        df_who = pd.read_excel(fpath)
        df_who.columns = df_who.columns.str.strip()
        for _, row in df_who.iterrows():
            month = int(row['Month'])
            who_lookup[(jk, month)] = {
                'L': float(row['L']), 'M': float(row['M']), 'S': float(row['S'])
            }
    print(f"[OK] WHO LMS tables dimuat: {len(who_lookup)} entries")
    return who_lookup


# ============================================================================
# INFERENCE
# ============================================================================
def calc_zscore(x, L, M, S):
    if L != 0:
        return round(((x / M) ** L - 1) / (L * S), 3)
    else:
        return round(np.log(x / M) / S, 3)


def get_zscore_lahir(jk, pbl_cm, who_lookup):
    key = (jk, 0)  # usia = 0 bulan (saat lahir)
    if key not in who_lookup:
        return None, None
    p = who_lookup[key]
    z = calc_zscore(pbl_cm, p['L'], p['M'], p['S'])
    label = 'Stunting' if z < -2.0 else 'Normal'
    return z, label


def get_zscore_ukur(jk, usia, tb_cm, who_lookup):
    key = (jk, int(usia))  # usia aktual saat pengukuran
    if key not in who_lookup:
        return None, None
    p = who_lookup[key]
    z = calc_zscore(tb_cm, p['L'], p['M'], p['S'])
    label = 'Stunting' if z < -2.0 else 'Normal'
    return z, label


def normalise(value, usia, jk, measure, model):
    """Indeks menurut umur dan jenis kelamin: (nilai - m(umur)) / sd(umur). measure: 'tb' (cm) atau 'bb' (gram)."""
    r = model['reference'][str(jk)][measure]
    t = math.sqrt(usia)
    sd = max(math.sqrt(math.pi / 2) * (r['c0'] + r['c1'] * t), model['sd_floor'][measure])
    return (value - (r['b0'] + r['b1'] * t)) / sd


def feeding_premise(mpasi, usia):
    """Nilai premis MP-ASI (bulan), atau None bila tidak diketahui.

    'Belum diberi MP-ASI' (0) bukan berarti diberi pada umur 0 bulan. Sesuai data latih, anak sampai 5 bulan yang
    belum diberi dihitung 6 bulan (tepat waktu). Anak yang lebih tua dan belum diberi dihitung mulai paling cepat pada
    umurnya sekarang (terlambat)."""
    if mpasi < 0:
        return None
    if mpasi == 0:
        return float(min(max(usia, 6), 12))
    return float(mpasi)


def fuzzify(usia, z_tb, z_bb, mpasi, jk, mf):
    # Himpunan umur bernilai 0 tepat pada 0 dan 59 bulan sehingga tidak ada aturan yang aktif.
    # Khusus untuk himpunan umur, aplikasi memakai 1 dan 58 bulan. Normalisasi tetap memakai umur asli.
    u = min(max(usia, 1), 58)
    tb_mf = mf['tb_l'] if jk == 1 else mf['tb_p']
    bb_mf = mf['bb_l'] if jk == 1 else mf['bb_p']
    return {
        'usia':  {k: eval_mf(u, *v) for k, v in mf['usia'].items()},
        'tb':    {k: eval_mf(z_tb, *v) for k, v in tb_mf.items()},
        'bb':    {k: eval_mf(z_bb, *v) for k, v in bb_mf.items()},
        # MP-ASI tidak diketahui: aturan dinilai dari tiga premis lainnya (sama seperti saat pelatihan)
        'mpasi': {k: 1.0 if mpasi is None else eval_mf(mpasi, *v) for k, v in mf['mpasi'].items()},
    }


def evaluate_rules(mu, cons):
    fired = []
    for usia_c, tb_c, bb_c, mpasi_c, _ in RULES_108:
        w = min(mu['usia'][usia_c], mu['tb'][tb_c], mu['bb'][bb_c], mu['mpasi'][mpasi_c])
        if w > 0:
            fired.append((w, cons[(usia_c, tb_c, bb_c, mpasi_c)]))
    return fired


def defuzzify_sugeno(fired_rules):
    if not fired_rules:
        return FALLBACK
    return round(sum(w * c for w, c in fired_rules) / sum(w for w, _ in fired_rules), 2)


def get_priority_flag(risk_score):
    mu_n = trapezoid(risk_score, -1, 0, 15, 30)
    if risk_score <= 0:
        mu_n = 1.0
    mu_l = triangle(risk_score, 15, 30, 60)
    mu_m = triangle(risk_score, 45, 60, 75)
    mu_h = trapezoid(risk_score, 75, 90, 100, 101)
    if risk_score >= 100:
        mu_h = 1.0
    mu_out = {'Normal': mu_n, 'STUNTING LOW': mu_l,
              'STUNTING MEDIUM': mu_m, 'STUNTING HIGH': mu_h}
    if not any(mu_out.values()):      # tepat 75,00: keempat himpunan bernilai 0
        return 'STUNTING MEDIUM'
    return max(mu_out, key=mu_out.get)


def predict(usia, jk, tb_cm, bb_gram, pbl_cm, mpasi_bulan, model, who_lookup):
    # Z-Score Lahir
    z_lahir, label_lahir = get_zscore_lahir(jk, pbl_cm, who_lookup)

    # Z-Score Saat Ukur
    z_ukur, label_ukur = get_zscore_ukur(jk, usia, tb_cm, who_lookup)

    # Fuzzy Inference pada tinggi dan berat yang sudah dinormalisasi menurut umur dan jenis kelamin
    z_tb = normalise(tb_cm, usia, jk, 'tb', model)
    z_bb = normalise(bb_gram, usia, jk, 'bb', model)
    fired = evaluate_rules(fuzzify(usia, z_tb, z_bb, feeding_premise(mpasi_bulan, usia), jk, model['_mf']), model['_cons'])
    risk_score = defuzzify_sugeno(fired)
    priority_flag = get_priority_flag(risk_score)
    fuzzy_label = 'Normal' if priority_flag == 'Normal' else 'Stunting'

    # Catatan yang harus dilihat pengguna
    catatan = []
    if not fired:
        catatan.append('Tidak ada aturan fuzzy yang aktif untuk data ini. Skor 35 hanya nilai bawaan; gunakan label WHO.')
    if label_ukur is not None and label_ukur != fuzzy_label:
        catatan.append(f'Hasil fuzzy ({fuzzy_label}) berbeda dari standar WHO ({label_ukur}). Ukur ulang anak dan utamakan label WHO.')

    # Klasifikasi Risiko berdasarkan Z-Score saat ukur
    if label_ukur == 'Stunting' and z_ukur is not None and z_ukur < -3.0:
        klasifikasi_risiko = 'Stunting Berat'
    elif label_ukur == 'Stunting':
        klasifikasi_risiko = 'Stunting'
    else:
        klasifikasi_risiko = 'Normal'

    if klasifikasi_risiko == 'Stunting Berat' and priority_flag != 'STUNTING HIGH':
        catatan.append('Menurut standar WHO anak ini stunting berat (z di bawah -3). Tangani sebagai prioritas tinggi walau flag fuzzy lebih rendah.')

    # Monitoring
    if label_lahir == 'Stunting' and fuzzy_label == 'Stunting':
        monitoring = 'Konsisten Buruk - Lahir stunting, saat ini masih berisiko'
    elif label_lahir == 'Stunting' and fuzzy_label == 'Normal':
        monitoring = 'Perkembangan BAIK - Lahir stunting, kondisi saat ini membaik'
    elif label_lahir == 'Normal' and fuzzy_label == 'Stunting':
        monitoring = 'Perkembangan BURUK - Lahir normal, saat ini berisiko stunting'
    else:
        monitoring = 'Konsisten Baik - Lahir normal, kondisi saat ini tetap baik'

    return {
        'z_score_lahir': z_lahir,
        'label_lahir': label_lahir,
        'z_score_ukur': z_ukur,
        'label_ukur': label_ukur,
        'klasifikasi_risiko': klasifikasi_risiko,
        'risk_score': risk_score,
        'priority_flag': priority_flag,
        'fuzzy_label': fuzzy_label,
        'monitoring': monitoring,
        'rules_fired': len(fired),
        'catatan': catatan,
    }


# ============================================================================
# HISTORY & AUTO-RETRAIN
# ============================================================================
HISTORY_HEADER = [
    'timestamp', 'nama', 'usia_bulan', 'jenis_kelamin', 'tinggi_badan_cm',
    'berat_badan_gram', 'pbl_cm', 'mpasi_bulan',
    'z_score_lahir', 'label_lahir', 'z_score_ukur', 'label_ukur',
    'risk_score', 'priority_flag', 'fuzzy_label', 'monitoring'
]


def save_to_history(input_data, result):
    file_exists = os.path.exists(HISTORY_CSV)
    with open(HISTORY_CSV, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(HISTORY_HEADER)
        writer.writerow([
            datetime.now().isoformat(),
            input_data.get('nama', ''),
            input_data['usia'], input_data['jk'], input_data['tb'],
            input_data['bb'], input_data['pbl'], input_data['mpasi'],
            result['z_score_lahir'], result['label_lahir'],
            result['z_score_ukur'], result['label_ukur'],
            result['risk_score'], result['priority_flag'],
            result['fuzzy_label'], result['monitoring'],
        ])


def _read_history_df():
    """Baca history.csv secara tahan-galat TANPA mengubah file.

    File history bisa memiliki baris dengan jumlah kolom berbeda:
      - 15 kolom  -> skema lama (tanpa 'nama')
      - 16 kolom  -> skema baru (dengan 'nama' di posisi ke-2)
    Setiap baris dipetakan ke skema baru berdasarkan JUMLAH kolomnya, sehingga
    tidak ada data yang bergeser. Baris tanpa nama diberi nilai kosong.
    """
    if not os.path.exists(HISTORY_CSV):
        return pd.DataFrame(columns=HISTORY_HEADER)

    with open(HISTORY_CSV, 'r', newline='', encoding='utf-8') as f:
        raw = list(csv.reader(f))
    if not raw:
        return pd.DataFrame(columns=HISTORY_HEADER)

    # Kolom skema lama (15, tanpa 'nama') dan baru (16, dengan 'nama')
    OLD_COLS = [c for c in HISTORY_HEADER if c != 'nama']  # 15 kolom

    # Deteksi & lewati baris header bila ada (baris yang memuat 'timestamp')
    data_rows = []
    for r in raw:
        if not r:
            continue
        if r[0].strip().lower() == 'timestamp':
            continue  # baris header, lewati
        data_rows.append(r)

    records = []
    for r in data_rows:
        if len(r) >= len(HISTORY_HEADER):
            # 16+ kolom -> skema baru (ambil 16 pertama)
            rec = dict(zip(HISTORY_HEADER, r[:len(HISTORY_HEADER)]))
        elif len(r) == len(OLD_COLS):
            # 15 kolom -> skema lama, sisipkan nama kosong
            rec = dict(zip(OLD_COLS, r))
            rec['nama'] = ''
        else:
            # jumlah kolom tak terduga: petakan seadanya lalu lengkapi
            rec = dict(zip(HISTORY_HEADER, r))
            for c in HISTORY_HEADER:
                rec.setdefault(c, '')
            if 'nama' not in rec or rec.get('nama') is None:
                rec['nama'] = ''
        records.append(rec)

    df = pd.DataFrame(records, columns=HISTORY_HEADER)
    if 'nama' not in df.columns:
        df['nama'] = ''
    df['nama'] = df['nama'].fillna('')
    return df


def get_history():
    df = _read_history_df()
    if df.empty:
        return []
    return df.to_dict('records')


# Rentang sama dengan pembersihan data latih (part5_data.py)
LIMITS = {
    'tb':  (35, 130, 'Tinggi badan harus 35 sampai 130 cm'),
    'bb':  (1500, 30000, 'Berat badan harus 1.500 sampai 30.000 gram'),
    'pbl': (25, 60, 'Panjang badan lahir harus 25 sampai 60 cm'),
}
MPASI_VALUES = {-1, 0, 0.25, 0.5} | set(range(1, 13))


def parse_input(data):
    """Baca dan periksa input dari formulir atau API. Mengembalikan (data, daftar galat)."""
    out, errors = {'nama': str(data.get('nama') or '').strip()[:60]}, []
    names = {'usia': 'Usia', 'jk': 'Jenis kelamin', 'tb': 'Tinggi badan', 'bb': 'Berat badan', 'pbl': 'Panjang badan lahir', 'mpasi': 'MP-ASI'}
    for key, name in names.items():
        try:
            if isinstance(data.get(key), bool):
                raise ValueError
            out[key] = float(data.get(key))
            if not math.isfinite(out[key]):
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f'{name} harus berupa angka')
            out.pop(key, None)
    for key in ('usia', 'jk'):
        if key in out:
            if out[key] != int(out[key]):
                errors.append(f'{names[key]} harus bilangan bulat')
            out[key] = int(out[key])
    if 'usia' in out and not 0 <= out['usia'] <= 59:
        errors.append('Usia harus di bawah 60 bulan (0-59 bulan)')
    if 'jk' in out and out['jk'] not in (1, 2):
        errors.append('Jenis kelamin tidak valid')
    if 'mpasi' in out and out['mpasi'] not in MPASI_VALUES:
        errors.append('MP-ASI harus salah satu pilihan pada formulir')
    for key, (lo, hi, msg) in LIMITS.items():
        if key in out and not lo <= out[key] <= hi:
            errors.append(msg)
    return out, errors


_retrain_lock = threading.Lock()


def _flag_metrics(model, rows):
    tp = fp = fn = tn = 0
    for usia, jk, tb, bb, mp, y in rows:
        fired = evaluate_rules(fuzzify(usia, normalise(tb, usia, jk, 'tb', model), normalise(bb, usia, jk, 'bb', model), mp, jk, model['_mf']), model['_cons'])
        p = get_priority_flag(defuzzify_sugeno(fired)) != 'Normal'
        tp += p and y; fp += p and not y; fn += (not p) and y; tn += (not p) and not y
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {'sensitivity': tp / max(tp + fn, 1), 'specificity': tn / max(tn + fp, 1), 'f1': f1}


def auto_retrain(quick=False):
    """Latih ulang pada data SKI ditambah riwayat yang valid, dengan pipeline Part 5 yang sama.

    Model lama selalu dicadangkan. Model baru hanya dipakai bila F1 dan sensitivitasnya pada anak SKI tidak turun lebih
    dari 0,01. Ini pemeriksaan pengaman pada data latih, bukan ukuran kinerja; kinerja dilaporkan oleh validasi silang."""
    if not _retrain_lock.acquire(blocking=False):
        return False, "Retrain lain sedang berjalan"
    try:
        for need in (RAW_DATASET, os.path.join(PART5_DIR, 'part5_age59.py')):
            if not os.path.exists(need):
                return False, f"File tidak ditemukan: {os.path.basename(need)}"
        if PART5_DIR not in sys.path:
            sys.path.insert(0, PART5_DIR)
        import part5_age59 as A59
        import part5_data as D
        P = D.population(D.build_frame(RAW_DATASET, None, WHO_TABLE_PATHS), 'P_1630')
        base = P[['usia', 'sex', 'tb', 'bb', 'mp', 'y']].astype(float)
        hist = []
        for _, r in _read_history_df().iterrows():
            row, err = parse_input({'usia': r['usia_bulan'], 'jk': r['jenis_kelamin'], 'tb': r['tinggi_badan_cm'], 'bb': r['berat_badan_gram'], 'pbl': r['pbl_cm'], 'mpasi': r['mpasi_bulan']})
            if err:
                continue
            _, label = get_zscore_ukur(row['jk'], row['usia'], row['tb'], who_lookup)
            mp = feeding_premise(row['mpasi'], row['usia'])
            hist.append([row['usia'], row['jk'], row['tb'], row['bb'], np.nan if mp is None else mp, float(label == 'Stunting')])
        hist = pd.DataFrame(hist, columns=base.columns).drop_duplicates()
        if len(hist) < 5:
            return False, f"Riwayat valid yang berbeda terlalu sedikit ({len(hist)}, minimal 5)"
        both = pd.concat([base, hist], ignore_index=True)
        X = {k: both[k].values.astype(float) for k in ('usia', 'tb', 'bb', 'mp')}
        X['sex'] = both['sex'].values.astype(int)
        cfg = dict(seeds=(42,), pop=12, gen=3, iters=30) if quick else dict(seeds=(42, 123, 777), pop=80, gen=60, iters=300)
        new = A59.export_model(A59.fit(X, both['y'].values.astype(int), cfg), cfg, dict(children=len(both), from_history=len(hist), stunted=int(both['y'].sum())))
        new['timestamp'] = datetime.now().isoformat()
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        cand = os.path.join(MODEL_DIR, f'candidate_{stamp}.json')
        with open(cand, 'w', encoding='utf-8') as f:
            json.dump(new, f, indent=1)
        rows = [(int(r.usia), int(r.sex), r.tb, r.bb, None if np.isnan(r.mp) else r.mp, bool(r.y)) for r in base.itertuples()]
        a, b = _flag_metrics(load_trained_model(), rows), _flag_metrics(load_trained_model(cand), rows)
        detail = f"F1 {a['f1']:.3f} menjadi {b['f1']:.3f}, sensitivitas {a['sensitivity']:.3f} menjadi {b['sensitivity']:.3f} pada anak SKI"
        if b['f1'] < a['f1'] - 0.01 or b['sensitivity'] < a['sensitivity'] - 0.01:
            return False, f"Model baru tidak dipakai karena lebih buruk ({detail}). Model lama tetap aktif."
        shutil.copy2(MODEL_PATH, os.path.join(MODEL_DIR, f'backup_{stamp}.json'))
        os.replace(cand, MODEL_PATH)
        return True, f"Retrain berhasil: {len(both)} data (+{len(hist)} riwayat), {detail}. Model lama dicadangkan."
    finally:
        _retrain_lock.release()


# ============================================================================
# FLASK APP
# ============================================================================
app = Flask(__name__)

# Load model dan WHO tables saat startup
trained_model = load_trained_model()
who_lookup = load_who_tables()

# Pilihan MP-ASI mengikuti kategori resmi Buku Kode SKI 2023 (kolom I43:
# "Pada saat [NAMA] umur berapa Ibu mulai mengenalkan makanan/minuman selain
# ASI?"). Kategori di bawah 1 bulan pada kuesioner terbagi menjadi dua indikator
# berbasis HARI (0-7 hari dan 8-29 hari). Label ditampilkan dalam satuan hari,
# namun nilai numerik yang dikirim ke mesin fuzzy tetap dalam satuan BULAN
# (0,25 dan 0,5) agar perhitungan fungsi keanggotaan tidak berubah.
# Format tuple: (label_tampilan, nilai_bulan)
MPASI_OPTIONS = [
    ('Kosong / Tidak tahu', -1),
    ('Belum diberi MP-ASI', 0),
    ('0-7 hari', 0.25), ('8-29 hari', 0.5),
    ('1 bulan', 1), ('2 bulan', 2), ('3 bulan', 3), ('4 bulan', 4),
    ('5 bulan', 5), ('6 bulan', 6), ('7 bulan', 7), ('8 bulan', 8),
    ('9 bulan', 9), ('10 bulan', 10), ('11 bulan', 11), ('≥12 bulan', 12),
]


@app.route('/')
def landing():
    return render_template('landing.html')


@app.route('/form')
def index():
    return render_template('index.html', mpasi_options=MPASI_OPTIONS)


@app.route('/predict', methods=['POST'])
def predict_route():
    d, errors = parse_input(request.form)
    if errors:
        return render_template('index.html', mpasi_options=MPASI_OPTIONS, errors=errors, form_data={'nama': d['nama']})
    result = predict(d['usia'], d['jk'], d['tb'], d['bb'], d['pbl'], d['mpasi'], trained_model, who_lookup)
    save_to_history(d, result)
    mpasi_label = next(lab for lab, v in MPASI_OPTIONS if v == d['mpasi'])
    return render_template('result.html', nama=d['nama'], usia=d['usia'], jk=d['jk'],
                           jk_label='Laki-laki' if d['jk'] == 1 else 'Perempuan', tb=d['tb'], bb=d['bb'], pbl=d['pbl'],
                           mpasi=d['mpasi'], mpasi_label=mpasi_label, result=result)


@app.route('/history')
def history_page():
    records = get_history()
    return render_template('history.html', records=records)


@app.route('/retrain', methods=['POST'])
def retrain_route():
    global trained_model
    # Tanpa login, jadi retrain hanya boleh dari komputer yang menjalankan aplikasi, dan bukan dari situs lain.
    origin = request.headers.get('Origin')
    if request.remote_addr not in ('127.0.0.1', '::1') or (origin and origin != request.host_url.rstrip('/')):
        return jsonify({'success': False, 'message': 'Retrain hanya dapat dijalankan dari komputer server'}), 403
    success, message = auto_retrain()
    if success:
        trained_model = load_trained_model()
    return jsonify({'success': success, 'message': message})


@app.route('/api/predict', methods=['POST'])
def api_predict():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'No JSON data'}), 400
    d, errors = parse_input(data)
    if errors:
        return jsonify({'error': '; '.join(errors)}), 400
    result = predict(d['usia'], d['jk'], d['tb'], d['bb'], d['pbl'], d['mpasi'], trained_model, who_lookup)
    save_to_history(d, result)
    return jsonify(result)


@app.route('/api/model-info')
def api_model_info():
    m = trained_model
    return jsonify({'status': 'loaded', 'timestamp': m.get('timestamp', 'unknown'), 'ga_fitness': m.get('ga', {}).get('best_fitness', 'N/A'),
                    'trained_on': m.get('trained_on', {}), 'metrics': m.get('metrics', {})})


# ============================================================================
# MAIN
# ============================================================================
if __name__ == '__main__':
    # Bawaan: hanya komputer ini, tanpa debug. Untuk jaringan lain pakai server produksi (gunicorn) di belakang login.
    host, port = os.environ.get('STUNTOR_HOST', '127.0.0.1'), int(os.environ.get('STUNTOR_PORT', '5000'))
    print(f"STUNTOR v2 | model: {MODEL_PATH} | riwayat: {HISTORY_CSV} | http://{host}:{port}")
    app.run(debug=False, host=host, port=port)
