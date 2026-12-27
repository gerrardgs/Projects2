# STUNTOR web v2

Versi perbaikan dari `mainprogram`. Folder lama tidak diubah. Kedua versi dapat dijalankan berdampingan (beri port berbeda).

## Menjalankan

```bash
cd Projects2/mainprogram_v2
pip install -r requirements_web.txt
python fuzzymain.py            # http://127.0.0.1:5000
STUNTOR_PORT=5001 python fuzzymain.py
python -m pytest tests -q      # uji otomatis, selalu pada salinan sementara
```

Folder `../train/zs` (tabel WHO) wajib ada. Tombol Retrain juga membutuhkan `../train/part5` dan
`../train/dataset/Individu_balita_2023_merged.csv`.

## Cara kerja

1. Tinggi (cm) dan berat (gram) diubah menjadi indeks menurut umur dan jenis kelamin. Kurva acuannya dipelajari dari
   1.630 anak SKI 2023 Kalimantan Tengah umur 0 sampai 59 bulan. Tabel WHO tidak dipakai di langkah ini.
2. Sistem fuzzy Sugeno orde nol dengan 108 aturan. Batas himpunan disetel GA lalu tahap neuro-fuzzy (ANFIS), dan tiap
   aturan punya konsekuen hasil pelatihan.
3. Skor 0 sampai 100 dibaca sebagai Normal (sampai 22,5), STUNTING LOW, MEDIUM, atau HIGH.
4. Label WHO dihitung terpisah dari tabel LMS. **Bila keduanya berbeda, halaman hasil memberi peringatan dan label WHO
   yang diutamakan.**

Model tersimpan di `model/web_model.json`, termasuk angka validasi silangnya (`metrics.cross_validated`).

## MP-ASI

- Kosong / tidak tahu: aturan dinilai dari umur, tinggi, dan berat saja. Tidak ada lagi label paksa.
- Belum diberi: anak sampai 5 bulan dihitung tepat waktu (6 bulan), sama seperti data latih. Anak yang lebih tua dihitung
  mulai paling cepat pada umurnya sekarang.
- Pertanyaan MP-ASI pada SKI hanya diajukan untuk anak di bawah 24 bulan. Untuk anak 24 sampai 59 bulan pengaruh jawaban
  MP-ASI pada skor belum teruji pada data.

## Batas input

Umur 0 sampai 59 bulan, tinggi 35 sampai 130 cm, berat 1.500 sampai 30.000 gram, panjang lahir 25 sampai 60 cm. Rentang ini
sama dengan pembersihan data latih.

## Retrain

Hanya dapat dipanggil dari komputer yang menjalankan aplikasi. Model lama disalin ke `model/backup_*.json`. Model baru dipakai
hanya bila F1 dan sensitivitasnya pada anak SKI tidak turun lebih dari 0,01; bila lebih buruk, model lama tetap aktif. Di
belakang proxy, semua permintaan tampak lokal, jadi pasang login dulu sebelum aplikasi ditaruh di server.

## Batasan

- Hasil adalah kesesuaian dengan standar WHO, bukan prediksi stunting di masa depan dan bukan diagnosis.
- Data latih hanya dari satu provinsi. 108 aturan belum ditinjau panel ahli.
- Riwayat berisi nama anak dan tersimpan sebagai CSV biasa tanpa enkripsi.
