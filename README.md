# FloodSense

Sistem pemantauan debit sungai dan peringatan kenaikan risiko untuk 12 lokasi di Jawa Timur.
Final Project Analisis Big Data, Kelompok 9.

| Nama | NRP |
|---|---|
| Athaya Salsabila Alhen | 5052241004 |
| Amelia Widiastuti | 5052241007 |
| Agata Corinna Aulia W. | 5052241036 |

Link Aplikasi: https://floodsense-app.streamlit.app/

## Kasus dan rancangan metode

**Kasus yang diangkat:** pemantauan tingkat risiko debit sungai pada 12 lokasi di Jawa Timur. Perubahan curah hujan dan debit perlu dipantau, tetapi nilai debit yang tergolong tinggi berbeda pada setiap sungai. Data cuaca dan debit juga berasal dari sumber serta interval waktu yang berbeda, sehingga perlu diintegrasikan dan diolah sebelum dapat digunakan untuk pemantauan.

**Tujuan analisis:** mengubah data cuaca dan estimasi debit menjadi informasi tingkat risiko per lokasi, serta mendeteksi potensi kenaikan tingkat risiko untuk membantu menentukan lokasi yang perlu dipantau lebih dahulu. Sistem tidak memprediksi genangan atau memastikan kejadian banjir.

**Rancangan metode:**
1. Mengumpulkan data cuaca dan estimasi debit dari Open-Meteo Weather API dan Flood API (GloFAS).
2. Melakukan validasi, pembersihan, penggabungan berdasarkan lokasi dan tanggal, serta agregasi data cuaca per jam menjadi fitur harian menggunakan Spark.
3. Membentuk fitur historis dan menetapkan label AMAN, WASPADA, dan SIAGA berdasarkan persentil debit per lokasi (P75 dan P90).
4. Membandingkan model klasifikasi (Logistic Regression, Decision Tree, Random Forest, XGBoost, dan LightGBM) dengan baseline menggunakan pemisahan data berdasarkan waktu.
5. Mengevaluasi model menggunakan F1-macro, precision, recall, confusion matrix, serta metrik khusus deteksi kenaikan risiko.
6. Menyimpan data dan hasil analisis di MongoDB, mengotomatisasi proses berkala dengan Airflow, lalu menyajikannya melalui dashboard Streamlit.

**Luaran proyek:** PPT presentasi dan aplikasi FloodSense sebagai output karya.

## Dua keluaran

- **Kondisi saat ini:** AMAN, WASPADA (mulai P75), atau SIAGA (mulai P90) dari debit kemarin (UTC). Ambang dihitung per lokasi dari data sampai 2022. Ini bukan prediksi.
- **Peringatan kenaikan:** muncul bila kelas perkiraan LightGBM untuk hari ini (UTC) lebih tinggi daripada kelas kemarin.

## Alur dan teknologi

Open-Meteo (cuaca, Flood API/GloFAS) → Python ingestion → Spark ETL → MongoDB → LightGBM → dashboard Streamlit. Airflow menjadwalkan `ingest_api` → `incremental_etl` → `predict_risk` tiap jam.

Lokasi: Bangil, Blitar, Bojonegoro, Driyorejo, Genteng, Jember, Kediri, Laren, Madiun, Malang, Mojokerto, Tulungagung.
Data historis 2015–2025: 1.157.184 baris cuaca per jam dan 48.216 baris debit harian.

## Hasil model (uji 2023–2025)

| Model | F1-macro | F1 kenaikan |
|---|---|---|
| Persistence (baseline) | 0,820 | 0,000 |
| Random Forest | 0,740 | 0,290 |
| XGBoost | 0,759 | 0,311 |
| LightGBM (dipakai untuk peringatan) | 0,764 | 0,332 |

Peringatan LightGBM: precision 0,237 (268 dari 1.133 alarm benar) dan recall 0,557. Persistence tidak pernah mendeteksi kenaikan, sehingga tidak dipakai sebagai peringatan.

## Persiapan

Butuh Docker Desktop (disarankan RAM 6–8 GB). Salin `.env.example` menjadi `.env`, lalu ganti password di kedua variabel. Jangan commit `.env`.
Untuk MongoDB Atlas, isi `MONGO_URI` dengan connection string Atlas (nama database diatur di `config/settings.yaml`).

**Setelah clone dari GitHub:** `data/backup/`, `data/processed/`, dan isi `models/` tidak ikut repositori. Salin dataset parquet ke `data/backup/`, lalu jalankan langkah 1 dan 2 berurutan.

## 1. Impor data dan ETL historis

```sh
docker compose build pipeline
docker compose up -d mongodb
docker compose run --rm pipeline python -m scripts.validate_dataset
docker compose run --rm pipeline python scripts/import_to_mongo.py --mode upsert
docker compose run --rm pipeline python scripts/verify_counts.py
docker compose run --rm pipeline python -m src.processing.etl_historical --to-mongo
```

## 2. Model

Lewati bila `models/alert.joblib` sudah ada.

```sh
docker compose run --rm pipeline python -m src.modeling.compare
```

Perintah ini membandingkan model dan membuat `alert.joblib` serta `metrics_latest.json`.

## 3. Data terbaru dan penilaian

```sh
docker compose run --rm pipeline python -m scripts.ingest_forecast
docker compose run --rm pipeline python -m src.processing.etl_recent --output-days 14 --context-days 7
docker compose run --rm pipeline python -m src.modeling.predict
```

`predict` keluar dengan kode 1 bila ada lokasi yang datanya belum lengkap.

## 4. Dashboard

```sh
docker compose --profile dashboard up -d --build dashboard
```

Buka http://localhost:8501. Tanpa Docker:

```sh
pip install -r src/dashboard/requirements.txt streamlit==1.69.0
streamlit run src/dashboard/app.py
```

Cara tanpa Docker membutuhkan `MONGO_URI` di environment (file `.env` tidak dibaca otomatis).

Halaman: Ringkasan, Monitoring Lokasi, Evaluasi Model, Pipeline Data, serta Tentang Data dan Batasan. Dashboard hanya membaca MongoDB. Tersedia auto-refresh 30/60/300 detik atau mati. Tema diatur di `.streamlit/config.toml` dan `src/dashboard/theme.py`; gambar latar di `src/dashboard/assets/background.jpg`.

## 5. Airflow

```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow up -d --build airflow
docker exec floodsense_v2_airflow cat /opt/airflow/standalone_admin_password.txt
```

Buka http://localhost:8080 (user `admin`), aktifkan `floodsense_hourly_pipeline`, lalu Trigger. Training tidak berjalan otomatis. Mode standalone ini untuk demo lokal.

## Tes

```sh
docker compose run --rm pipeline python -m pytest -q
```

## Menghentikan

```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow --profile dashboard down
```

Jangan tambah `-v` kecuali ingin menghapus data.

## Keterbatasan

- Debit adalah estimasi model GloFAS, bukan pengukuran sensor.
- Label berasal dari persentil debit, bukan catatan kejadian banjir.
- Precision peringatan rendah, dan skor model bukan peluang.
- Driyorejo dan Mojokerto memiliki deret hujan yang identik.
- Cuaca historis (ERA5) berbeda dari model cuaca operasional; pengaruhnya belum diuji.
- Sistem tidak menggantikan peringatan resmi BMKG atau BPBD.

## Status

28 tes otomatis lulus pada MongoDB tiruan sebelum redesign dashboard. Sesudah redesign, tes belum dijalankan ulang dan tampilan terbaru belum diperiksa oleh pembuat kode. Docker dan Airflow versi ini belum diverifikasi. Folder `docs/legacy` hanya arsip.
