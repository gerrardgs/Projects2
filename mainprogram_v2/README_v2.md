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

## Penjelasan skor (Explainable AI)

Halaman hasil dan `/api/predict` (kunci `penjelasan`) menjelaskan setiap skor. Penjelasan dihitung dari model yang sama dan
tidak mengubah skor.

1. **Aturan.** Aturan yang aktif, bobotnya, dan sumbangannya. Jumlah sumbangan sama dengan skor.
2. **Pengaruh masukan.** Nilai Shapley eksak untuk tinggi, berat, dan MP-ASI terhadap anak acuan (umur dan jenis kelamin sama,
   tinggi dan berat di kurva acuan, MP-ASI mulai 6 bulan).
3. **Jarak ke batas.** Tinggi terdekat yang mengubah hasil Normal/Stunting. Bila jaraknya paling jauh 0,7 cm, halaman meminta
   pengukuran ulang. Angka 0,7 cm adalah selisih maksimum dua pengukur pada WHO Multicentre Growth Reference Study.

Pada 1.630 anak data latih, 178 anak (10,9%) berada dalam jarak 0,7 cm dari batas. Dari 52 anak yang hasilnya berbeda dari label
WHO, 37 berasal dari kelompok itu. Angka ini dihitung pada data latih, jadi bukan ukuran kinerja. Penjelasan menunjukkan cara
model menghitung, bukan penyebab stunting.

## Segel riwayat dan cap waktu blockchain

Tiap baris `history/history.csv` membawa segel SHA-256 yang bergantung pada baris sebelumnya. Bila baris diubah, disisipkan, atau
dihapus di luar aplikasi, halaman riwayat memberi peringatan dan Retrain ditolak, karena riwayat dipakai sebagai data latih.

Segel saja tidak cukup bila orang yang sama menguasai berkas dan program. Untuk itu:

1. Klik **Unduh titik segel** pada halaman riwayat. Berkasnya hanya berisi jumlah baris, segel, dan waktu. Tidak ada data anak.
2. Opsional: beri cap waktu di blockchain Bitcoin melalui OpenTimestamps. Yang dikirim ke server publik hanya nilai hash.

```bash
pip install opentimestamps-client
ots stamp history/titik_segel_XXXX.json      # membuat titik_segel_XXXX.json.ots, simpan keduanya
ots upgrade history/titik_segel_XXXX.json.ots  # ulangi setelah beberapa jam
```

Pemeriksaan akhir (`ots verify`) membutuhkan simpul Bitcoin, atau unggah kedua berkas di https://opentimestamps.org.

Data anak tidak pernah ditaruh di blockchain, karena isinya tidak dapat dihapus atau dikoreksi lagi.

Setelah koreksi yang sah pada `history.csv` (misalnya orang tua meminta datanya dihapus), jalankan
`python fuzzymain.py --segel-ulang`. Berkas lama dicadangkan dan titik segel lama diarsipkan. Cadangan itu masih memuat data
lama, jadi hapus bila tujuannya penghapusan data.

## Ketidakseimbangan kelas

Data latih berisi 313 anak stunting dari 1.630 (19,2%). Model tidak memakai SMOTE atau
penyeimbangan lain. Lima cara diuji pada validasi silang yang sama (5 lipat, 3 ulangan, dikelompokkan menurut PSU):

| Cara | AUROC | Sensitivitas | Spesifisitas | F1 | Brier (makin kecil makin baik) |
|---|---|---|---|---|---|
| Tanpa penyeimbangan (dipakai) | 0,985 | 0,978 | 0,928 | 0,858 | 0,039 |
| Bobot kelas | 0,989 | 0,995 | 0,907 | 0,834 | 0,046 |
| SMOTE | 0,987 | 0,968 | 0,939 | 0,871 | 0,048 |
| Random oversampling | 0,986 | 0,977 | 0,933 | 0,866 | 0,052 |
| Random undersampling | 0,985 | 0,976 | 0,919 | 0,842 | 0,060 |
| Geser ambang (Youden) | 0,985 | 0,977 | 0,927 | 0,855 | 0,039 |

Tidak ada cara yang lebih baik di semua ukuran. SMOTE menaikkan F1 tetapi melewatkan lebih banyak anak stunting. Bobot kelas
menangkap lebih banyak anak stunting tetapi menambah peringatan palsu. Keduanya memperburuk ketepatan peluang (Brier).

Ketidakseimbangan sudah ditangani dalam rancangan model: lipatan terstratifikasi, fungsi kebugaran GA memakai F1, dan batas
Normal (22,5) dikunci pada risiko yang sama dengan prevalensi data latih, bukan 50%.

Skrip: `../train/part5/uji_ketidakseimbangan.py`. Angka lengkap: `../train/part5/results_lokal/ketidakseimbangan/uji_ketidakseimbangan.csv`.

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
- Riwayat berisi nama anak dan tersimpan sebagai CSV biasa tanpa enkripsi. Segel memperlihatkan perubahan, tetapi tidak mencegah orang
  membaca berkas.
