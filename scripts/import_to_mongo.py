"""Impor data/backup/*.parquet ke MongoDB. Aman dijalankan berulang (tidak menggandakan data).

Contoh:  python scripts/import_to_mongo.py
         python scripts/import_to_mongo.py --mode upsert --locations surabaya,kediri
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common.config import load_settings, path_of          # noqa: E402
from src.db.mongo import get_db                                # noqa: E402
from src.ingestion.import_parquet import import_all            # noqa: E402


def main():
    cfg = load_settings()
    ap = argparse.ArgumentParser(description="Impor Parquet ke MongoDB")
    ap.add_argument("--weather", default=str(path_of(cfg["data"]["raw_weather_parquet"])))
    ap.add_argument("--discharge", default=str(path_of(cfg["data"]["raw_discharge_parquet"])))
    ap.add_argument("--mode", choices=["insert", "upsert"], default="insert")
    ap.add_argument("--batch-size", type=int, default=cfg["mongo"]["import_batch_size"])
    ap.add_argument("--locations", default=None, help="daftar location_id dipisah koma (untuk uji kecil)")
    a = ap.parse_args()
    locs = a.locations.split(",") if a.locations else None
    for r in import_all(get_db(), a.weather, a.discharge, a.mode, a.batch_size, locs):
        print(r)


if __name__ == "__main__":
    main()
