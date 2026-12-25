"""Query MongoDB untuk dashboard (hanya membaca)."""
import json
from datetime import datetime, time, timedelta, timezone

import pandas as pd

from src.common.config import load_locations, load_settings, path_of
from src.db.mongo import utcnow

COLLECTIONS = ["raw_weather", "raw_discharge", "api_weather", "api_discharge",
               "features", "predictions", "pipeline_runs"]


def counts(db) -> dict:
    return {c: db[c].estimated_document_count() for c in COLLECTIONS}


def wib(value) -> str:
    """Tanggal dari PyMongo adalah UTC tanpa tzinfo."""
    if value is None:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone(timedelta(hours=7))).strftime("%d-%m-%Y %H:%M WIB")


def last_run(db):
    return db["pipeline_runs"].find_one({"finished_at": {"$exists": True}}, sort=[("finished_at", -1)])


def latest_predictions(db):
    """(tabel 12 lokasi untuk as_of terbaru, as_of, kedaluwarsa?)."""
    query = {"current_level": {"$exists": True}}
    newest = db["predictions"].find_one(query, sort=[("as_of", -1)])
    if newest is None:
        return pd.DataFrame(), None, False
    as_of = newest["as_of"]
    docs = {d["location_id"]: d for d in db["predictions"].find(dict(query, as_of=as_of), {"_id": 0})}
    rows = [dict(loc, **docs.get(loc["location_id"], {})) for loc in load_locations()]
    stale = as_of.date() < utcnow().date() - timedelta(days=1)
    return pd.DataFrame(rows), as_of.date(), stale


def history(db, location_id: str, days: int = 30) -> pd.DataFrame:
    """Rentang tanggal kalender, agar data lama tidak tersambung dengan data terbaru."""
    query = {"location_id": location_id}
    last = db["features"].find_one(query, sort=[("date", -1)])
    if not last:
        return pd.DataFrame()
    query["date"] = {"$gt": last["date"] - timedelta(days=days)}
    docs = db["features"].find(query, {"_id": 0, "date": 1, "q": 1, "rain_1d": 1}).sort("date", 1)
    return pd.DataFrame(list(docs))


def discharge_changes(db, as_of) -> dict:
    """Selisih debit hari as_of terhadap hari sebelumnya, per lokasi (hanya jika keduanya ada)."""
    end = datetime.combine(as_of, time.min)
    docs = db["features"].find({"date": {"$in": [end - timedelta(days=1), end]}},
                               {"_id": 0, "location_id": 1, "date": 1, "q": 1})
    values = {}
    for d in docs:
        if d.get("q") is not None:
            values.setdefault(d["location_id"], {})[d["date"].date()] = d["q"]
    previous = as_of - timedelta(days=1)
    return {k: v[as_of] - v[previous] for k, v in values.items() if as_of in v and previous in v}


def task_runs(db, task: str, limit: int = 20) -> list:
    return list(db["pipeline_runs"].find({"task": task}, {"_id": 0}).sort("started_at", -1).limit(limit))


def glofas_forecast(db, location_id: str) -> pd.DataFrame:
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    docs = list(db["api_discharge"].find({"location_id": location_id, "timestamp": {"$gte": today}},
                                         {"_id": 0, "timestamp": 1, "river_discharge": 1}).sort("timestamp", 1))
    return pd.DataFrame(docs).set_index("timestamp") if docs else pd.DataFrame()


def model_metrics(db):
    """(metrik, sumber). MongoDB dulu; file hanya jika koleksi masih kosong."""
    doc = db["model_metrics"].find_one(sort=[("trained_at", -1)])
    if doc:
        return doc, "MongoDB (model_metrics)"
    path = path_of(load_settings()["model"]["models_dir"]) / "metrics_latest.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")), "file models/metrics_latest.json"
    return None, None


def recent_runs(db, limit: int = 30) -> pd.DataFrame:
    docs = list(db["pipeline_runs"].find({}, {"_id": 0, "task": 1, "status": 1, "started_at": 1,
                                              "finished_at": 1, "error": 1}).sort("started_at", -1).limit(limit))
    for d in docs:
        d["started_at"], d["finished_at"] = wib(d.get("started_at")), wib(d.get("finished_at"))
    return pd.DataFrame(docs)
