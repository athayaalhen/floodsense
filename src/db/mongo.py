"""Koneksi dan helper MongoDB (indeks, insert idempoten, upsert)."""
import os
from datetime import datetime, timezone

from pymongo import ASCENDING, UpdateOne
from pymongo.errors import BulkWriteError

from src.common.config import load_settings

# Definisi indeks: (collection, kolom, unik?)
INDEXES = [
    ("api_weather", [("location_id", ASCENDING), ("timestamp", ASCENDING)], True),
    ("api_discharge", [("location_id", ASCENDING), ("timestamp", ASCENDING)], True),
    ("raw_weather", [("location_id", ASCENDING), ("timestamp", ASCENDING)], True),
    ("raw_discharge", [("location_id", ASCENDING), ("timestamp", ASCENDING)], True),
    ("features", [("location_id", ASCENDING), ("date", ASCENDING)], True),
    ("predictions", [("location_id", ASCENDING), ("as_of", ASCENDING)], True),
    ("model_metrics", [("trained_at", ASCENDING)], False),
    ("pipeline_runs", [("started_at", ASCENDING)], False),
]

_MOCK_CLIENT = None


def get_db():
    """Ambil database MongoDB. Env FLOODSENSE_MONGOMOCK=1 memakai MongoDB tiruan (khusus tes)."""
    global _MOCK_CLIENT
    cfg = load_settings()["mongo"]
    if os.getenv("FLOODSENSE_MONGOMOCK") == "1":
        import mongomock
        if _MOCK_CLIENT is None:
            _MOCK_CLIENT = mongomock.MongoClient()
        return _MOCK_CLIENT[cfg["database"]]
    from pymongo import MongoClient
    uri = os.getenv(cfg["uri_env"], "mongodb://localhost:27017")
    client = MongoClient(uri, serverSelectionTimeoutMS=int(os.getenv("MONGO_TIMEOUT_MS", "5000")))
    return client[cfg["database"]]


def ensure_indexes(db) -> None:
    """Buat indeks (idempoten). Indeks unik membuat impor ulang tidak menduplikasi data."""
    for name, keys, unique in INDEXES:
        db[name].create_index(keys, unique=unique)


def insert_ignore_duplicates(collection, docs: list) -> int:
    """Insert cepat; dokumen yang kuncinya sudah ada (indeks unik) dilewati. Mengembalikan jumlah yang benar-benar masuk."""
    if not docs:
        return 0
    try:
        res = collection.insert_many(docs, ordered=False)
        return len(res.inserted_ids)
    except BulkWriteError as exc:
        errors = exc.details.get("writeErrors", [])
        if any(e.get("code") != 11000 for e in errors):   # selain duplikat = error sungguhan
            raise
        return len(docs) - len(errors)


def bulk_upsert(
    collection,
    docs: list,
    key_fields: list,
    batch: int = 5000,
    insert_only_fields=(),
) -> int:
    """Upsert berdasarkan key_fields tanpa menimpa field insert-only."""
    n = 0
    insert_only_fields = set(insert_only_fields)

    for i in range(0, len(docs), batch):
        ops = []

        for d in docs[i:i + batch]:
            query = {k: d[k] for k in key_fields}

            set_fields = {
                k: v for k, v in d.items()
                if k not in insert_only_fields
            }

            insert_fields = {
                k: v for k, v in d.items()
                if k in insert_only_fields
            }

            update = {"$set": set_fields}

            if insert_fields:
                update["$setOnInsert"] = insert_fields

            ops.append(
                UpdateOne(query, update, upsert=True)
            )

        if ops:
            collection.bulk_write(ops, ordered=False)
            n += len(ops)

    return n


def utcnow():
    return datetime.now(timezone.utc)
