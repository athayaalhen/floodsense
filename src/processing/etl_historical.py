"""ETL historis: Parquet (cuaca per jam + debit harian) -> tabel fitur harian (Parquet + opsional MongoDB).

Jalankan:  python -m src.processing.etl_historical
Opsi:      --to-mongo   juga tulis ke collection 'features'
           --locations surabaya,kediri   (uji kecil)
"""
import argparse
import json
import sys
from datetime import datetime, timezone

import pandas as pd
from pyspark.sql import functions as F

from src.common.config import load_settings, path_of
from src.processing.features import (build_features, clean_discharge, clean_weather, get_spark,
                                     location_eligibility, read_parquet)


def run_etl(spark, cfg, weather_path, discharge_path, output_path, locations=None, log=print) -> dict:
    t0 = datetime.now(timezone.utc)
    q = cfg["quality"]
    weather_raw = read_parquet(spark, weather_path)
    discharge_raw = read_parquet(spark, discharge_path)
    if locations:
        weather_raw = weather_raw.filter(F.col("location_id").isin(locations))
        discharge_raw = discharge_raw.filter(F.col("location_id").isin(locations))

    n_weather_raw = weather_raw.count()
    weather = clean_weather(weather_raw, {k: tuple(v) for k, v in q["ranges"].items()}).cache()
    discharge = clean_discharge(discharge_raw).cache()
    n_weather = weather.count()
    log(f"Cuaca per jam: {n_weather_raw:,} baris dibaca, {n_weather:,} setelah cleaning")

    elig_cfg = q["location_eligibility"]
    elig = location_eligibility(discharge.filter(F.col("date") <= F.lit(cfg["model"]["train_end"])), elig_cfg["min_unique_discharge"], elig_cfg["max_zero_fraction"]).cache()
    feats = build_features(weather, discharge, cfg).join(elig.select("location_id", "use_for_model"), "location_id", "left")
    feats = feats.withColumn("use_for_model", F.coalesce(F.col("use_for_model"), F.lit(False))).cache()

    n_daily = feats.count()
    log(f"Tabel fitur harian: {n_daily:,} baris (1 baris per lokasi-hari)")
    (feats.coalesce(1).write.mode("overwrite").parquet(str(output_path)))
    log(f"Parquet fitur tersimpan: {output_path}")

    elig_pdf = elig.toPandas().sort_values("location_id")
    report = {
        "dibuat_utc": t0.isoformat(timespec="seconds"),
        "baris_cuaca_per_jam_dibaca": n_weather_raw,
        "baris_cuaca_setelah_cleaning": n_weather,
        "baris_fitur_harian": n_daily,
        "baris_siap_model": feats.filter("use_for_model AND target_discharge_t1 IS NOT NULL").count(),
        "lokasi_layak_model": elig_pdf.loc[elig_pdf.use_for_model, "location_id"].tolist(),
        "lokasi_tidak_layak": elig_pdf.loc[~elig_pdf.use_for_model, "location_id"].tolist(),
        "durasi_detik": round((datetime.now(timezone.utc) - t0).total_seconds(), 1),
    }
    reports_dir = path_of(cfg["model"]["reports_dir"])
    reports_dir.mkdir(parents=True, exist_ok=True)
    elig_pdf.to_csv(reports_dir / "location_eligibility.csv", index=False)
    (reports_dir / "etl_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def write_features_mongo(spark_df, db, log=print) -> int:
    """Tulis tabel fitur ke MongoDB (upsert per lokasi-tanggal). Data kecil (puluhan ribu baris)."""
    from src.db.mongo import bulk_upsert, ensure_indexes
    pdf = spark_df.toPandas()
    for c in ("date", "target_date"):
        pdf[c] = pd.Series([t.to_pydatetime() for t in pd.to_datetime(pdf[c], utc=True)], index=pdf.index, dtype=object)
    pdf = pdf.astype(object).where(pd.notna(pdf), None)
    ensure_indexes(db)
    n = bulk_upsert(db["features"], pdf.to_dict("records"), ["location_id", "date"])
    log(f"MongoDB features: {n:,} dokumen di-upsert")
    return n


def main():
    cfg = load_settings()
    ap = argparse.ArgumentParser(description="ETL historis FloodSense")
    ap.add_argument("--weather", default=str(path_of(cfg["data"]["raw_weather_parquet"])))
    ap.add_argument("--discharge", default=str(path_of(cfg["data"]["raw_discharge_parquet"])))
    ap.add_argument("--output", default=str(path_of(cfg["data"]["features_parquet"])))
    ap.add_argument("--locations", default=None)
    ap.add_argument("--reports-dir", default=None)
    ap.add_argument("--to-mongo", action="store_true")
    a = ap.parse_args()
    if a.reports_dir:
        cfg["model"]["reports_dir"] = a.reports_dir
    elif a.locations or a.weather != str(path_of(cfg["data"]["raw_weather_parquet"])) or a.discharge != str(path_of(cfg["data"]["raw_discharge_parquet"])):
        ap.error("ETL subset/custom membutuhkan --reports-dir dan --output terpisah")
    if (a.locations or a.reports_dir) and a.output == str(path_of(cfg["data"]["features_parquet"])):
        ap.error("Gunakan --output terpisah untuk ETL eksperimen")
    spark = get_spark(cfg, "FloodSense-ETL")
    try:
        locs = a.locations.split(",") if a.locations else None
        rep = run_etl(spark, cfg, a.weather, a.discharge, a.output, locs)
        if a.to_mongo:
            from src.db.mongo import get_db
            write_features_mongo(spark.read.parquet(a.output), get_db())
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    finally:
        spark.stop()


if __name__ == "__main__":
    sys.exit(main())
