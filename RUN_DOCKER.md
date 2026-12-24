# Menjalankan FloodSense di Docker dan Airflow

Semua perintah dari folder proyek. Pakai `.env` milikmu (tidak disertakan dalam paket).
Angka "harapan" di bawah dihitung dari alur yang diuji dengan API palsu, dengan asumsi API mengembalikan data lengkap. Belum diuji di Docker.

## 1. MongoDB, data, dan tes
```sh
docker compose build pipeline
docker compose up -d mongodb
docker compose ps                      # mongodb: healthy
docker compose run --rm pipeline python scripts/verify_counts.py
```
Harapan: 1.157.184 cuaca dan 48.216 debit. Jika masih kosong:
```sh
docker compose run --rm pipeline python scripts/import_to_mongo.py --mode upsert
```
Lalu (wajib ada di MongoDB; aman diulang):
```sh
docker compose run --rm pipeline python -m src.processing.etl_historical --to-mongo
docker compose run --rm pipeline python -m pytest -q
```
Harapan: 48.216 baris fitur, dan `28 passed`.

Model peringatan (`models/alert.joblib`) sudah disertakan, jadi tidak perlu training ulang.
Jika `compare` dijalankan lagi, file itu otomatis dibuat ulang.

## 2. Satu putaran manual
```sh
docker compose run --rm pipeline python -m scripts.ingest_forecast
docker compose run --rm pipeline python -m src.processing.etl_recent
docker compose run --rm pipeline python -m src.modeling.predict
```
| Perintah | Yang seharusnya terlihat |
|---|---|
| ingest | `Lokasi berhasil : 12`, upsert cuaca `8,064`, debit sampai `336`, `HASIL: INGESTION API BERHASIL` |
| etl_recent | lokasi layak `12`, cuaca dibaca `6,912`, debit `204`, `feature_rows_upserted: 84` |
| predict | `locations: 12`, 12 baris `saat ini ... \| peringatan: ...`, tanpa `WARNING` |

Kelas dan jumlah peringatan tergantung data hari itu; nol peringatan itu normal.

## 3. Dashboard
```sh
docker compose --profile dashboard up -d --build dashboard
```
Buka http://localhost:8501. Harapan: 4 menu (Dashboard, Monitoring Risiko, Monitoring Model, Kesehatan Pipeline), total record sekitar 1.262.115
(lebih jika `pipeline_runs`/`predictions` sudah berisi), dan waktu pembaruan dalam WIB.
Halaman memuat ulang datanya tiap 60 detik.

## 4. Airflow
```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow up -d --build airflow
docker exec floodsense_v2_airflow cat /opt/airflow/standalone_admin_password.txt
docker exec floodsense_v2_airflow airflow dags list-import-errors
```
Harapan: tidak ada import error. Buka http://localhost:8080 (user `admin`), aktifkan
`floodsense_hourly_pipeline`, lalu Trigger. Tiga task hijau:
`ingest_api` → `incremental_etl` → `predict_risk`.
Saat diaktifkan, Airflow bisa langsung membuat satu run terjadwal selain run manualmu.

## 5. Bukti data dinamis
Ambil tangkapan layar halaman **Status Pipeline** sebelum dan sesudah run.
- Setiap run sukses: `pipeline_runs` bertambah 3 dan waktu pembaruan berubah.
- Koleksi data TIDAK bertambah tiap jam (upsert). Setelah ganti hari UTC (07.00 WIB),
  run berikutnya menambah sekitar 288 `api_weather`, 12 `api_discharge`, 12 `features`, 12 `predictions`.
  Untuk bukti yang kuat, ambil juga tangkapan layar di dua hari berbeda.

## Jika gagal
```sh
docker compose -f docker-compose.yml -f docker-compose.airflow.yml --profile airflow logs --tail 100 airflow
docker compose --profile dashboard logs --tail 100 dashboard
```
Kirimkan log task yang merah. `predict` sengaja keluar dengan kode 1 jika ada lokasi yang belum lengkap.
