# Status pembangunan (diperbarui 13 Desember 2026)

Tanda: ✅ teruji nyata di mesin saya | ⚠️ belum teruji, tolong verifikasi sendiri | ⏳ belum dibangun

| Tahap | Status | Bukti / catatan |
|---|---|---|
| Config (lokasi, settings, thresholds) | ✅ | Dibaca oleh kode dan tes |
| Impor Parquet -> MongoDB (kode) | ✅ pada MongoDB tiruan (mongomock) | `tests/test_import.py`, `tests/test_scripts.py`: idempoten, 'date' menjadi 'timestamp' |
| Impor 1,16 juta baris ke **MongoDB sungguhan** | ⚠️ | Mongo tidak ada di mesin saya. Perkiraan beberapa menit; lihat README langkah 2 |
| `verify_counts.py` | ✅ mode Parquet pada data asli (1.157.184 dan 48.216); ✅ mode Mongo pada Mongo tiruan | |
| ETL PySpark pada **data asli** | ✅ | 1.157.184 baris per jam -> 48.216 baris harian dalam ±25 detik (1 CPU) |
| Tes fitur (anti-bocor, rolling, lag, ffill) | ✅ | `tests/test_features.py` (6 tes) |
| Label persentil dari data latih saja | ✅ | `tests/test_labels.py` |
| Training Random Forest pada **data asli** | ✅ | ±1,5 menit; angka di bawah berasal dari eksekusi ini |
| Pembanding (mayoritas, persistence, deteksi kenaikan) | ✅ | `models/metrics_latest.json` |
| Docker: instalasi library di image | ✅ (log build pengguna) | Python 3.11 + pyspark 3.5.3, pandas 2.3.3, numpy 1.26.4, pyarrow 17.0.0, pymongo 4.9.2 terpasang tanpa konflik |
| Docker: penyimpanan image `pipeline` | ⚠️ | Sempat putus (`rpc error ... EOF`) pada laptop pengguna; Dockerfile diperbaiki (lapisan PySpark dipisah), belum terkonfirmasi berhasil |
| Docker Compose: MongoDB | ⚠️ | Ditulis, belum dikonfirmasi |
| Ingestion forecast (Forecast API + Flood API) | ⏳ | Tahap berikutnya |
| Prediksi berkala (`predict.py`, ETL micro-batch) | ⏳ | Tahap berikutnya |
| Airflow DAG | ⏳ | |
| Dashboard Streamlit | ⏳ | |
| Docker penuh (Airflow, Streamlit) | ⏳ | |

## Hasil uji pada data asli (dari `models/metrics_latest.json`, mesin saya)

Latih: target_date <= 2022-12-31 (23.263 baris). Uji: 2023-2025 (8.765 baris). 8 lokasi layak model.

| Model | F1-macro | F1-weighted | Recall SIAGA |
|---|---|---|---|
| Kelas terbanyak | 0,298 | 0,722 | 0,000 |
| **Persistence** (besok = hari ini) | **0,812** | 0,924 | 0,802 |
| Random Forest | 0,728 | 0,876 | 0,677 |

Deteksi kenaikan risiko (prevalensi 3,7%, 327 hari): Random Forest precision 0,196, recall 0,443, F1 0,272. Persistence tidak mendeteksi satu pun.

**Random Forest kalah dari persistence pada klasifikasi 3 kelas.** Ini sesuai dugaan (debit berubah pelan) dan dilaporkan apa adanya.
