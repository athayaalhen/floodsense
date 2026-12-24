# Perbaikan dasar sebelum Streamlit

- Semua 12 lokasi dipertahankan; hanya lokasi eligible dipakai model. ETL incremental tetap menyimpan fitur lokasi lain.
- Inference hanya memakai fitur kemarin UTC, menerima subset lokasi dengan fitur finite, mencatat missing_locations. Jika semua gagal, task gagal. Konsumen wajib query target_date yang sesuai; prediksi lama tetap tersimpan sebagai riwayat. Jika prediksi hari yang sama pernah berhasil lalu fitur hilang, cek juga missing_locations pada pipeline_runs terbaru.
- API baru ditulis ke api_weather/api_discharge, bukan raw historis. ETL membaca arsip dan API dengan prioritas arsip pada timestamp sama. Dokumen forecast lama di raw masih dibaca sebagai fallback; arsip yang sudah tertimpa perlu dipulihkan dari backup (jangan drop database tanpa backup). Data API lampau merupakan estimasi, bukan pengukuran lapangan. Snapshot forecast per waktu pengambilan belum disimpan.
- Laporan sintetis dihapus; fixture tes memakai direktori sementara. Buat ulang laporan produksi. Untuk eksperimen ETL gunakan --reports-dir dan --output terpisah.
- Eksperimen model terpisah: Logistic Regression, Decision Tree, Random Forest (Spark ML), majority dan persistence. Tuning memakai validasi temporal; hasil test tidak memilih parameter. Tidak mengganti model produksi. XGBoost/LightGBM belum ditambahkan.
- .env tidak disertakan; gunakan .env.example, ganti password. MongoDB port dibatasi localhost. Rotasi kredensial jika pernah dibagikan.
- Label adalah risiko debit relatif historis, bukan peringatan banjir resmi. Hari data UTC; tampilan aplikasi nantinya WIB.

## Jalankan dari folder proyek

```sh
cp .env.example .env
# Edit kredensial .env sebelum start
 docker compose up -d mongodb
 docker compose run --rm pipeline python -m src.processing.etl_historical --to-mongo
 docker compose run --rm pipeline python -m src.modeling.compare
 docker compose run --rm pipeline python -m pytest -q
 docker compose run --rm pipeline python -m scripts.ingest_forecast
 docker compose run --rm pipeline python -m src.processing.etl_recent
 docker compose run --rm pipeline python -m src.modeling.predict
```

Laporan: data/reports/location_eligibility.csv, etl_report.json, model_comparison.json. Model RF lama dan metrics_latest.json tetap disimpan. Setelah evaluasi, tentukan model deployment dan latih ulang bila perlu. Periksa ulang kelayakan tiap lokasi dari laporan produksi. Jangan menganggap lokasi non-eligible aman.

Validasi di lingkungan penyuntingan: compileall berhasil; pytest tidak dapat dikoleksi karena mongomock belum terpasang; PySpark dan PyArrow juga tidak tersedia, Docker tidak ditemukan. Belum ada hasil eksperimen baru, regenerasi ETL, atau uji integrasi runtime. Jadwal Airflow masih per jam; logging ETL dan migrasi database penuh belum dikerjakan.
