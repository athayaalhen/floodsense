# FloodSense (tahap 1-3: data, ETL PySpark, model)

Sistem prediksi risiko banjir Jawa Timur: data cuaca per jam dan debit sungai harian (Open-Meteo) diolah dengan PySpark,
lalu Random Forest (Spark MLlib) memprediksi kelas risiko debit **besok** (AMAN / WASPADA / SIAGA).

> Bagian ini baru tahap 1-3. Ingestion berkala, Airflow, dashboard Streamlit, dan Docker penuh dibangun di tahap berikutnya.
> Lihat `STATUS.md` untuk daftar mana yang sudah teruji dan mana yang belum.

## Ide inti (untuk menjelaskan ke orang lain)

1. **1.157.184 baris cuaca per jam** (12 lokasi, 2015-2025) diolah PySpark, lalu diringkas menjadi **1 baris per lokasi-hari**.
   Alasan: debit sungai bersifat harian, jadi baris per jam akan mengulang label yang sama 24 kali dan membuat evaluasi menipu.
2. **Target:** kelas debit besok. Ambang P75 = WASPADA, P90 = SIAGA, dihitung **per lokasi dari data latih saja**.
3. **Split waktu:** latih sampai 2022, uji 2023-2025 (tidak diacak).
4. **Pembanding wajib:** kelas terbanyak dan *persistence* (besok = hari ini). Model hanya bermakna jika dibandingkan dengan keduanya.
5. **Lokasi layak model:** debit tidak kosong, >= 100 nilai unik, dan nol < 5%. Hasilnya 8 dari 12 lokasi; sisanya (Banyuwangi, Probolinggo kosong; Surabaya, Lamongan tidak informatif) tidak dipakai model dan **tidak diisi dengan data buatan**.

## Panduan menjalankan dari nol

Pilih salah satu cara: **A. Docker** (disarankan) atau **B. tanpa Docker** (Python 3.11 + Java 17).

### Langkah 0. Persiapan
- **Tujuan:** menyiapkan alat dan pengaturan.
- **Perintah (di folder `floodsense/`):**
  - Docker: pasang Docker Desktop (Windows: aktifkan WSL2). Lalu `cp .env.example .env` (Windows: `copy .env.example .env`) dan ganti `MONGO_ROOT_PASSWORD` serta `MONGO_URI` dengan password yang sama.
  - Tanpa Docker: `python -m venv .venv`, aktifkan, `pip install -r requirements.txt`, pasang Java 17, dan jalankan MongoDB sendiri.
- **Hasil:** `docker --version` menampilkan versi. RAM bebas minimal 4 GB; batasi WSL2 sekitar 5-6 GB di `.wslconfig` pada laptop 8 GB.
- **Waktu:** 15-30 menit (unduh Docker).
- **Jika gagal:** (1) virtualisasi belum aktif di BIOS; (2) WSL2 belum terpasang (`wsl --install`); (3) password di `.env` tidak sama di dua tempat.
- **Harus selesai sebelum:** langkah 1.

### Langkah 1. Nyalakan MongoDB
- **Tujuan:** menyalakan database dan memastikan sehat.
- **Perintah:** `docker compose up -d mongodb`, lalu `docker compose ps`
- **Hasil:** status `healthy` pada `floodsense_mongo`.
- **Waktu:** 1-3 menit (pertama kali mengunduh image).
- **Jika gagal:** (1) port 27017 dipakai aplikasi lain; (2) `.env` belum dibuat; (3) memori Docker terlalu kecil.
- **Harus selesai sebelum:** langkah 2.

### Langkah 2. Bangun wadah alat (sekali saja)
- **Tujuan:** menyiapkan image berisi Python, Java, dan PySpark.
- **Perintah:** `docker compose build pipeline`
- **Hasil:** berakhir tanpa tulisan *error*; `docker images` menampilkan `floodsense-pipeline`.
- **Waktu:** 8-15 menit (mengunduh dan membangun PySpark yang besar).
- **Jika gagal:**
  1. **`failed to receive status: rpc error ... EOF`** (koneksi ke mesin Docker putus, biasanya kehabisan memori): cek `docker ps`; jika error, buka ulang Docker Desktop dan tunggu *Engine running*. Buat `C:\Users\<nama>\.wslconfig` berisi `[wsl2]`, `memory=5GB`, `swap=6GB`, jalankan `wsl --shutdown`, buka lagi Docker Desktop, tutup aplikasi berat, lalu ulangi build. Jika masih gagal, coba `set COMPOSE_BAKE=false` (CMD) sebelum `docker compose build pipeline`.
  2. Koneksi internet terputus: ulangi perintah (lapisan yang selesai tidak diunduh ulang).
  3. Ruang disk kurang: `docker system df`, lalu `docker builder prune`.
- **Harus selesai sebelum:** langkah 3 dan seterusnya.

### Langkah 3. Cek file data (belum memakai MongoDB)
- **Perintah:** `docker compose run --rm pipeline python scripts/verify_counts.py --source parquet`
- **Hasil:** `raw_weather: 1,157,184`, `raw_discharge: 48,216`, `HASIL: OK, cuaca > 1.000.000 dan jumlah sesuai`.
- **Jika gagal:** angka berbeda berarti file Parquet tidak utuh; ekstrak ulang ZIP.

### Langkah 4. Impor data ke MongoDB
- **Tujuan:** memasukkan Parquet ke `raw_weather` dan `raw_discharge` (aman diulang, tidak menggandakan).
- **Perintah:** `docker compose run --rm pipeline python scripts/import_to_mongo.py`
- **Hasil:** `baris_baru_masuk` = 1157184 (cuaca) dan 48216 (debit). Menjalankan ulang harus menghasilkan 0.
- **Waktu:** beberapa menit (perkiraan; belum diukur di MongoDB sungguhan).
- **Jika gagal:** (1) tidak bisa konek, `MONGO_URI` harus memakai host `mongodb` dan Mongo harus *healthy*; (2) kehabisan memori, tambahkan `--batch-size 5000`; (3) terputus di tengah, jalankan lagi perintah yang sama.

### Langkah 5. Buktikan jumlah di MongoDB
- **Perintah:** `docker compose run --rm pipeline python scripts/verify_counts.py`
- **Hasil:** angka sama seperti langkah 3 dan `HASIL: OK`.

### Langkah 6. ETL PySpark (cleaning, ringkas jam ke hari, fitur, target)
- **Tujuan:** mengubah 1,16 juta baris per jam menjadi 48.216 baris lokasi-hari berisi fitur dan target esok hari.
- **Perintah:** `docker compose run --rm pipeline python -m src.processing.etl_historical --to-mongo`
- **Hasil:** `Tabel fitur harian: 48,216 baris`; `data/reports/etl_report.json` menunjukkan **8 lokasi layak model** dan 32.136 baris siap model. Di mesin saya ±25 detik.
- **Jika gagal:** (1) `OutOfMemory`, tutup aplikasi lain dan set `SPARK_DRIVER_MEMORY=2g`; (2) `--to-mongo` gagal, cek Mongo *healthy*.

### Langkah 7. Latih model
- **Perintah:** `docker compose run --rm pipeline python -m src.modeling.train`
- **Hasil:** tabel F1-macro untuk `majority`, `persistence`, `random_forest` dan deteksi kenaikan risiko; file di `models/`. Di mesin saya ±1,5 menit.
- **Jika gagal:** (1) fitur belum ada, ulangi langkah 6; (2) memori kurang, kecilkan `max_depth_grid` di `config/settings.yaml`.

### Langkah 8. Jalankan tes
- **Perintah:** `docker compose run --rm pipeline pytest -q`
- **Hasil:** `16 passed` (±1-2 menit).

| Langkah | Perintah singkat | Sekali / berulang | Durasi |
|---|---|---|---|
| 1 | `docker compose up -d mongodb` | sekali (menyala terus) | 1-3 mnt |
| 2 | `docker compose build pipeline` | sekali | 8-15 mnt |
| 3 | `verify_counts.py --source parquet` | kapan saja | detik |
| 4 | `import_to_mongo.py` | sekali | beberapa mnt |
| 5 | `verify_counts.py` | kapan saja | detik |
| 6 | `etl_historical --to-mongo` | sekali (ulang jika data berubah) | <3 mnt |
| 7 | `train` | sekali (+ mingguan opsional nanti) | 1-5 mnt |
| 8 | `pytest -q` | kapan saja | 1-2 mnt |

## Hasil model dan cara menjelaskannya

Angka resmi ada di `STATUS.md` dan `models/metrics_latest.json`. Intinya: **persistence mengalahkan Random Forest** pada klasifikasi
3 kelas, karena debit GloFAS berubah pelan. Nilai tambah model diuji lewat deteksi kenaikan risiko, yang tidak bisa dilakukan persistence.
Laporkan apa adanya; jangan mengklaim akurasi tinggi hanya karena kelas AMAN mendominasi.

## Batasan

- Cuaca historis adalah reanalysis ERA5 dan debit adalah simulasi GloFAS, **bukan sensor**.
- Label adalah persentil relatif terhadap riwayat lokal, bukan standar peringatan pemerintah.
- Prototipe akademik; tidak menggantikan peringatan resmi BMKG/BPBD.
- Debit GloFAS hanya diperbarui sekali sehari; sistem ini micro-batch, bukan streaming.

## Struktur folder

```
config/    locations_jatim.csv (12), settings.yaml, thresholds.yaml
src/       common/ db/ ingestion/ processing/ (features.py = satu-satunya logika fitur) modeling/
scripts/   import_to_mongo.py, verify_counts.py
tests/     16 tes yang memanggil kode proyek
data/      backup/ (Parquet asli), processed/, reports/
models/    metrik dan ambang hasil uji
docker/    Dockerfile.spark          docker-compose.yml (kerangka tahap 1-3)
```
