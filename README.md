# FloodSense v2 - sampai Airflow

Paket ini memakai hasil ekspor Colab asli (12 lokasi termasuk Bangil). Kraksaan tidak terdapat dalam ekspor final; untuk menggantinya perlu ekspor ulang dari runtime Colab dengan data cuaca dan debit Kraksaan, lalu ulangi semua tahap. Tidak ada data sintetis yang ditambahkan. Metadata screening tetap provisional: segmen sungai belum diverifikasi.

## 0. Persiapan
Docker Desktop aktif, terminal di folder floodsense. Disarankan RAM Docker 6-8 GB, ruang disk 15 GB. Gunakan proyek Compose baru `floodsense_v2` dan database `floodsense_v2`. Jika port 27017/8080 dipakai proyek lama, hentikan layanan lama tanpa menghapus volume. Salin `.env.example` menjadi `.env` (`cp .env.example .env` di Bash, `Copy-Item .env.example .env` di PowerShell). Ganti password pada kedua variabel yang relevan; gunakan karakter URL-safe. Jangan commit `.env`.

## 1. Build dan MongoDB
```sh
docker compose build pipeline
docker compose up -d mongodb
docker compose ps
```
## 2. Validasi dan impor dataset
```sh
docker compose run --rm pipeline python -m scripts.validate_dataset
docker compose run --rm pipeline python scripts/verify_counts.py --source parquet
docker compose run --rm pipeline python scripts/import_to_mongo.py --mode upsert
docker compose run --rm pipeline python scripts/verify_counts.py
```
Target 1.157.184 record cuaca dan 48.216 debit. Jika validasi gagal, berhenti; jangan memaksa training. Import idempoten. ETL historis membaca Parquet yang sama dengan yang diimpor ke MongoDB, bukan membaca raw MongoDB.

## 3. ETL historis
```sh
docker compose run --rm pipeline python -m src.processing.etl_historical --to-mongo
```
Periksa `data/reports/etl_report.json`, `location_eligibility.csv`, dan `data/processed/features`. Eligibility dihitung sampai 2022. Harapkan 12 lokasi; jika berbeda, periksa laporan.

## 4. Eksperimen dan deployment model
```sh
docker compose run --rm pipeline python -m src.modeling.compare
docker compose run --rm pipeline python -m src.modeling.evaluate
```
Spark untuk ETL; classifier lokal scikit-learn/XGBoost/LightGBM pada tabel fitur harian. Lima classifier dan majority/persistence memakai split target_date yang sama: core sebelum 2022, validasi 2022, test 2023-2025. Tuning dan pemilihan deployment berdasarkan F1-macro validasi termasuk baseline; test hanya untuk laporan. Model akhir dilatih ulang sampai 2022. Jika baseline menang, deployment menggunakan baseline, tanpa probabilitas palsu. Ambang P75/P90 dari periode latih per lokasi; bukan kejadian banjir aktual. Output `models/deployment.joblib`, `metrics_latest.json`, `thresholds_calibrated.json`, `data/reports/model_comparison.json`, dan MongoDB `model_metrics`. Jangan jalankan trainer RF lama untuk deployment. Hanya muat joblib hasil training sendiri.

## 5. Pengujian dan inference manual
```sh
docker compose run --rm pipeline python -m pytest -q
docker compose run --rm pipeline python -m scripts.ingest_forecast
docker compose run --rm pipeline python -m src.processing.etl_recent
docker compose run --rm pipeline python -m src.modeling.predict
```
Ingestion meminta 21 hari lampau dan 7 hari forecast agar konteks rolling tersedia sejak run pertama. API cuaca operasional berbeda dari ERA5 historis (potensi distribution shift). Prediksi menggunakan hari UTC sebelumnya untuk target hari UTC sekarang, bukan selalu besok menurut jam WIB. Periksa output missing_locations; tidak ada prediksi lama yang otomatis dipakai. Jika API gagal, periksa log dan ulangi setelah tersedia. Koleksi api_weather/api_discharge terpisah dari arsip.

## 6. Airflow
```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow up -d --build airflow
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow logs -f airflow
```
Buka http://localhost:8080. User admin; password standalone muncul di log atau file `/opt/airflow/standalone_admin_password.txt` (baca dengan `docker exec floodsense_v2_airflow cat /opt/airflow/standalone_admin_password.txt`). Aktifkan DAG `floodsense_hourly_pipeline`, klik Trigger DAG. Urutan ingest_api -> incremental_etl -> predict_next_day. Periksa ketiga task, log dan koleksi predictions/pipeline_runs. Jadwal per jam, max_active_runs=1, catchup=False. Training tidak otomatis. Jangan menjalankan inference manual bersamaan dengan DAG. Standalone/SQLite untuk demo lokal, bukan produksi.

## 7. Stop
```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow down
```
Jangan tambah `-v` kecuali ingin menghapus data. Jika ingin melanjutkan, jalankan up lagi; tidak perlu import ulang.

## Status validasi
Kode dikompilasi secara statis; Docker, Spark, PyArrow dan API belum dapat dijalankan di lingkungan pembuat paket. Hasil training dan DAG belum diklaim berhasil. Panduan lama di docs/legacy hanya arsip, jangan gunakan perintahnya. Streamlit belum dibuat.
