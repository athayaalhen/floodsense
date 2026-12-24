"""ETL incremental FloodSense: MongoDB raw_* -> MongoDB features.

Membaca konteks historis yang cukup untuk menghitung lag/rolling, tetapi hanya
menulis ulang fitur pada periode terbaru. Fitur tetap dihitung oleh features.py.
Jalankan:
    python -m src.processing.etl_recent
    python -m src.processing.etl_recent --output-days 7 --context-days 10
"""
import argparse
import math
from datetime import datetime, timedelta, timezone

import pandas as pd
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType, StringType, StructField, StructType, TimestampType, DateType
)

from src.common.config import load_settings
from src.db.mongo import bulk_upsert, ensure_indexes, get_db, utcnow
from src.processing.features import (
    FEATURE_COLUMNS,
    build_features,
    clean_discharge,
    clean_weather,
    get_spark,
)


WEATHER_SCHEMA = StructType([
    StructField("location_id", StringType(), False),
    StructField("timestamp", TimestampType(), True),
    StructField("precipitation", DoubleType(), True),
    StructField("temperature_2m", DoubleType(), True),
    StructField("relative_humidity_2m", DoubleType(), True),
    StructField("wind_speed_10m", DoubleType(), True),
    StructField("pressure_msl", DoubleType(), True),
])

DISCHARGE_SCHEMA = StructType([
    StructField("location_id", StringType(), False),
    StructField("date", DateType(), True),
    StructField("river_discharge", DoubleType(), True),
])


def _utc_naive(value):
    """PyMongo biasanya mengembalikan UTC-naive; Spark session menggunakan UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _number(value):
    if value is None:
        return None
    try:
        return float(value) if math.isfinite(float(value)) else None
    except (TypeError, ValueError):
        return None


def read_recent_raw(db, start_time, today):
    """Ambil cuaca dan debit dari MongoDB; debit hari ini/masa depan tidak dipakai."""
    query = {"timestamp": {"$gte": start_time}}
    weather_fields = {
        "_id": 0, "location_id": 1, "timestamp": 1,
        "precipitation": 1, "temperature_2m": 1,
        "relative_humidity_2m": 1, "wind_speed_10m": 1,
        "pressure_msl": 1,
    }
    discharge_fields = {
        "_id": 0, "location_id": 1, "timestamp": 1, "river_discharge": 1,
    }

    def merged(raw_name, api_name, fields):
        # Latest API estimates are separate from the historical archive.
        # Historical archive wins for overlapping timestamps.
        docs = {}
        for collection, filt in [(raw_name, dict(query, data_type="forecast")),
                                 (api_name, query),
                                 (raw_name, dict(query, data_type="historical"))]:
            for doc in db[collection].find(filt, fields):
                docs[(doc.get("location_id"), doc.get("timestamp"))] = doc
        return list(docs.values())

    weather_docs = merged("raw_weather", "api_weather", weather_fields)
    discharge_docs = merged("raw_discharge", "api_discharge", discharge_fields)

    weather_rows = []
    for doc in weather_docs:
        ts = _utc_naive(doc.get("timestamp"))
        if not doc.get("location_id") or ts is None:
            continue
        weather_rows.append((
            str(doc["location_id"]), ts,
            _number(doc.get("precipitation")),
            _number(doc.get("temperature_2m")),
            _number(doc.get("relative_humidity_2m")),
            _number(doc.get("wind_speed_10m")),
            _number(doc.get("pressure_msl")),
        ))

    discharge_rows = []
    for doc in discharge_docs:
        ts = _utc_naive(doc.get("timestamp"))
        if not doc.get("location_id") or ts is None or ts.date() >= today:
            continue
        discharge_rows.append((
            str(doc["location_id"]), ts.date(),
            _number(doc.get("river_discharge")),
        ))

    return weather_rows, discharge_rows


def get_eligible_locations(db):
    """Ambil daftar lokasi layak dari hasil ETL historis, bukan dari jendela 17 hari."""
    values = db["features"].distinct(
        "location_id", {"use_for_model": True}
    )
    return sorted(str(value) for value in values)


def write_recent_features(features_df, db, cutoff_date, log=print):
    """Upsert fitur periode terbaru dengan kunci yang sama seperti ETL historis."""
    from pyspark.sql import functions as F

    recent = features_df.filter(F.col("date") >= F.lit(cutoff_date))
    pdf = recent.toPandas()
    if pdf.empty:
        log("Tidak ada fitur pada periode output.")
        return 0

    # MongoDB menyimpan tanggal sebagai datetime UTC agar cocok dengan indeks historis.
    for col in ("date", "target_date"):
        if col in pdf.columns:
            pdf[col] = pd.to_datetime(pdf[col]).dt.tz_localize("UTC")

    pdf = pdf.astype(object).where(pd.notna(pdf), None)
    docs = pdf.to_dict("records")
    ensure_indexes(db)
    count = bulk_upsert(db["features"], docs, ["location_id", "date"])
    log(f"MongoDB features: {count:,} dokumen di-upsert")
    return count


def run_recent_etl(
    spark, db, cfg, output_days=7, context_days=10, log=print
):
    if context_days < 7:
        raise ValueError("context_days minimal 7 agar rolling rain_7d dapat dihitung.")

    now = utcnow()
    today = now.date()
    output_cutoff = today - timedelta(days=output_days)
    read_cutoff = today - timedelta(days=output_days + context_days)
    start_time = datetime.combine(read_cutoff, datetime.min.time(), tzinfo=timezone.utc)

    log(f"Periode output: {output_cutoff} sampai sebelum {today}")
    log(f"Periode baca: mulai {read_cutoff} (termasuk konteks lag/rolling)")

    eligible = get_eligible_locations(db)
    if not eligible:
        raise RuntimeError(
            "Tidak ditemukan use_for_model=True di collection features. "
            "Jalankan ETL historis dengan --to-mongo terlebih dahulu."
        )
    log(f"Lokasi layak model dari ETL historis: {len(eligible)}")

    weather_rows, discharge_rows = read_recent_raw(db, start_time, today)
    log(f"Dokumen cuaca dibaca: {len(weather_rows):,}")
    log(f"Dokumen debit historis/recent dibaca: {len(discharge_rows):,}")

    if not weather_rows:
        raise RuntimeError("Tidak ada data cuaca pada periode baca di raw_weather.")
    if not discharge_rows:
        raise RuntimeError("Tidak ada data debit pada periode baca di raw_discharge.")

    weather_raw = spark.createDataFrame(weather_rows, schema=WEATHER_SCHEMA)
    discharge_raw = spark.createDataFrame(discharge_rows, schema=DISCHARGE_SCHEMA)

    quality = cfg["quality"]
    ranges = {key: tuple(value) for key, value in quality["ranges"].items()}
    weather = clean_weather(weather_raw, ranges)
    discharge = clean_discharge(discharge_raw)

    # build_features adalah satu-satunya tempat feature engineering.
    features = build_features(weather, discharge, cfg)
    features = (
        features
        .withColumn("use_for_model", F.col("location_id").isin(eligible))
    )

    # Inference memakai hari yang sudah selesai. Hari ini tidak dipakai karena
    # agregasi 24 jamnya belum lengkap dan dapat mencampur jam prakiraan.
    features = features.filter(F.col("date") < F.lit(today))

    n_context = features.count()
    log(f"Baris fitur hasil perhitungan (termasuk konteks): {n_context:,}")

    # Pastikan seluruh kolom input model tersedia; jangan mengisi fitur hilang
    # secara diam-diam. predict.py akan memilih baris yang lengkap.
    missing = [name for name in FEATURE_COLUMNS if name not in features.columns]
    if missing:
        raise RuntimeError(f"Kolom fitur model tidak ditemukan: {missing}")

    n_output = write_recent_features(features, db, output_cutoff, log)
    return {
        "read_cutoff": str(read_cutoff),
        "output_cutoff": str(output_cutoff),
        "today_utc": str(today),
        "eligible_locations": eligible,
        "weather_rows_read": len(weather_rows),
        "discharge_rows_read": len(discharge_rows),
        "feature_rows_calculated": n_context,
        "feature_rows_upserted": n_output,
    }


def main():
    parser = argparse.ArgumentParser(description="ETL incremental FloodSense")
    parser.add_argument("--output-days", type=int, default=7)
    parser.add_argument("--context-days", type=int, default=10)
    args = parser.parse_args()

    cfg = load_settings()
    db = get_db()
    db.command("ping")
    spark = get_spark(cfg, "FloodSense-ETL-Recent")
    started = utcnow()
    try:
        result = run_recent_etl(
            spark, db, cfg,
            output_days=args.output_days,
            context_days=args.context_days,
        )
        db["pipeline_runs"].insert_one(dict(result, task="etl_recent", status="success", started_at=started, finished_at=utcnow()))
        print("\nRingkasan ETL incremental:")
        for key, value in result.items():
            print(f"{key}: {value}")
    except Exception as exc:
        db["pipeline_runs"].insert_one(dict(task="etl_recent", status="failed", started_at=started, finished_at=utcnow(), error=str(exc)))
        raise
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
