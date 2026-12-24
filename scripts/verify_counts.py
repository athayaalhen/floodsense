"""Buktikan jumlah record. Sumber: MongoDB (default) atau langsung Parquet.

Contoh:  python scripts/verify_counts.py
         python scripts/verify_counts.py --source parquet
Keluar dengan kode 1 jika jumlah tidak sesuai harapan.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common.config import load_settings, path_of   # noqa: E402

EXPECT_WEATHER, EXPECT_DISCHARGE, MIN_ROWS = 1_157_184, 48_216, 1_000_000


def main():
    cfg = load_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["mongo", "parquet"], default="mongo")
    ap.add_argument("--expect-weather", type=int, default=EXPECT_WEATHER)
    ap.add_argument("--expect-discharge", type=int, default=EXPECT_DISCHARGE)
    a = ap.parse_args()

    if a.source == "parquet":
        import pyarrow.parquet as pq
        weather = pq.ParquetFile(str(path_of(cfg["data"]["raw_weather_parquet"]))).metadata.num_rows
        discharge = pq.ParquetFile(str(path_of(cfg["data"]["raw_discharge_parquet"]))).metadata.num_rows
        extra = {}
    else:
        from src.db.mongo import get_db
        db = get_db()
        weather, discharge = db["raw_weather"].count_documents({}), db["raw_discharge"].count_documents({})
        extra = {c: db[c].count_documents({}) for c in ("features", "predictions", "model_metrics")}

    print(f"Sumber: {a.source}")
    print(f"raw_weather   : {weather:>12,}  (harapan {a.expect_weather:,})")
    print(f"raw_discharge : {discharge:>12,}  (harapan {a.expect_discharge:,})")
    for k, v in extra.items():
        print(f"{k:<14}: {v:>12,}")
    ok = weather == a.expect_weather and discharge == a.expect_discharge and weather > MIN_ROWS
    print("HASIL: " + ("OK, cuaca > 1.000.000 dan jumlah sesuai" if ok else "TIDAK SESUAI, periksa impor"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
