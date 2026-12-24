"""Impor Parquet (data/backup) ke MongoDB: raw_weather dan raw_discharge.

Idempoten: ada indeks unik (location_id, timestamp), jadi menjalankan ulang tidak menggandakan data.
Mode 'insert' (default) paling cepat; mode 'upsert' menimpa data yang sudah ada.
"""
import time

import pandas as pd
import pyarrow.parquet as pq

from src.db.mongo import bulk_upsert, ensure_indexes, insert_ignore_duplicates


def _to_docs(df: pd.DataFrame) -> list:
    """DataFrame -> list dokumen. NaN menjadi None; timestamp menjadi datetime UTC."""
    df = df.copy()
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = pd.Series([t.to_pydatetime() for t in pd.to_datetime(df[col], utc=True)], index=df.index, dtype=object)
    df = df.astype(object).where(pd.notna(df), None)
    return df.to_dict("records")


def import_file(path, collection, kind: str, mode: str = "insert", batch_size: int = 10000,
                locations=None, log=print) -> dict:
    """Impor satu file Parquet. kind: 'weather' atau 'discharge'."""
    pf = pq.ParquetFile(str(path))
    total_file = pf.metadata.num_rows
    done_in, done_out, t0 = 0, 0, time.time()
    for batch in pf.iter_batches(batch_size=batch_size):
        df = batch.to_pandas()
        if locations:
            df = df[df["location_id"].isin(locations)]
        if kind == "discharge":                      # debit memakai kolom 'date' -> disimpan sebagai 'timestamp'
            df = df.rename(columns={"date": "timestamp"})
        df["data_type"] = "historical"
        docs = _to_docs(df)
        if mode == "upsert":
            done_out += bulk_upsert(collection, docs, ["location_id", "timestamp"])
        else:
            done_out += insert_ignore_duplicates(collection, docs)
        done_in += len(docs)
        if done_in % (batch_size * 10) < batch_size:
            log(f"  {collection.name}: diproses {done_in:,}/{total_file:,} baris ({time.time() - t0:.0f} dtk)")
    return {"collection": collection.name, "baris_file": total_file, "baris_diproses": done_in,
            "baris_baru_masuk": done_out, "detik": round(time.time() - t0, 1)}


def import_all(db, weather_path, discharge_path, mode="insert", batch_size=10000, locations=None, log=print):
    ensure_indexes(db)
    r1 = import_file(weather_path, db["raw_weather"], "weather", mode, batch_size, locations, log)
    r2 = import_file(discharge_path, db["raw_discharge"], "discharge", mode, batch_size, locations, log)
    return [r1, r2]
