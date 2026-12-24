"""Penilaian risiko harian FloodSense dengan dua keluaran terpisah (tanpa Spark).

1. Kondisi saat ini : kelas dari debit terbaru (kemarin, UTC) terhadap ambang P75/P90. Bukan prediksi.
2. Peringatan naik  : LightGBM; alarm jika kelas perkiraan hari ini (UTC) > kelas kemarin.

Jalankan:  python -m src.modeling.predict
Upsert idempoten berdasarkan (location_id, as_of).
"""
import math
import sys
import traceback
from datetime import datetime, time, timedelta, timezone

import joblib
import pandas as pd

from src.common.config import load_settings, path_of
from src.common.constants import FEATURE_COLUMNS, LEVEL_NAMES, level_of
from src.db.mongo import bulk_upsert, ensure_indexes, get_db, utcnow


def _utc_midnight(value) -> datetime:
    return datetime.combine(value, time.min, tzinfo=timezone.utc)


def _finite(value) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _yesterday_rows(db, locations, today=None):
    """Hanya kemarin (UTC): data kedaluwarsa tidak pernah dipakai diam-diam."""
    as_of = (today or utcnow().date()) - timedelta(days=1)
    docs = db["features"].find({"use_for_model": True, "location_id": {"$in": locations},
                                "date": _utc_midnight(as_of)}, {"_id": 0})
    return as_of, [d for d in docs if _finite(d.get("q"))]


def load_alert_bundle(models_dir) -> dict:
    path = models_dir / "alert.joblib"
    if not path.exists():
        raise FileNotFoundError(f"{path} tidak ada. Jalankan: python -m src.modeling.alert")
    return joblib.load(path)


def predict_latest(db, models_dir, today=None) -> dict:
    bundle = load_alert_bundle(models_dir)
    model, meta = bundle["model"], bundle["metadata"]
    expected = meta["locations_used"]
    as_of, docs = _yesterday_rows(db, expected, today)
    if not docs:
        raise RuntimeError(f"Tidak ada debit untuk {as_of}; penilaian tidak tersedia.")

    complete = [d for d in docs if all(_finite(d.get(c)) for c in FEATURE_COLUMNS)]
    scores = {}
    if complete:
        frame = pd.DataFrame(complete)[FEATURE_COLUMNS].astype(float)
        for d, level, proba in zip(complete, model.predict(frame), model.predict_proba(frame)):
            scores[d["location_id"]] = (int(level), dict(zip((int(c) for c in model.classes_), map(float, proba))))

    now = utcnow()
    out = []
    for d in docs:
        loc = d["location_id"]
        th = meta["thresholds"][loc]
        current = level_of(d["q"], th)
        level, proba = scores.get(loc, (None, None))
        out.append({
            "location_id": loc,
            "as_of": _utc_midnight(as_of),
            "target_date": _utc_midnight(as_of + timedelta(days=1)),
            # keluaran 1: kondisi saat ini
            "q": float(d["q"]),
            "q_filled": bool(d.get("q_filled")),
            "threshold_waspada": th["waspada"],
            "threshold_siaga": th["siaga"],
            "current_level": current,
            "current_label": LEVEL_NAMES[current],
            # keluaran 2: peringatan kenaikan (None = fitur tidak lengkap)
            "alert": None if level is None else level > current,
            "alert_level": level,
            "alert_label": None if level is None else LEVEL_NAMES[level],
            # skor model berbobot kelas, BUKAN peluang terkalibrasi
            "alert_score": None if proba is None else sum(p for c, p in proba.items() if c > current),
            "alert_model": meta["model_name"],
            "alert_model_trained_at": meta["trained_at"],
            "created_at": now,
            "updated_at": now,
        })

    ensure_indexes(db)
    upserted = bulk_upsert(db["predictions"], out, ["location_id", "as_of"], insert_only_fields=["created_at"])
    ready = {d["location_id"] for d in out if d["alert"] is not None}
    return {
        "as_of": as_of.isoformat(),
        "target_date": (as_of + timedelta(days=1)).isoformat(),
        "locations": len(out),
        "missing_locations": sorted(set(expected) - ready),
        "alerts": sorted(d["location_id"] for d in out if d["alert"]),
        "upsert_operations": upserted,
        "predictions": out,
    }


def main() -> int:
    run = {"task": "predict", "started_at": utcnow()}
    db = None
    try:
        cfg = load_settings()
        db = get_db()
        db.command("ping")
        result = predict_latest(db, path_of(cfg["model"]["models_dir"]))
        run.update(status="partial" if result["missing_locations"] else "success",
                   missing_locations=result["missing_locations"], alerts=result["alerts"],
                   as_of=result["as_of"], target_date=result["target_date"],
                   rows_input=result["locations"], rows_output=result["upsert_operations"],
                   finished_at=utcnow())
        db["pipeline_runs"].insert_one(run)

        for key in ("as_of", "target_date", "locations", "upsert_operations"):
            print(f"{key}: {result[key]}")
        for p in result["predictions"]:
            alert = {True: "PERINGATAN NAIK", False: "tidak ada", None: "tidak tersedia"}[p["alert"]]
            print(f"{p['location_id']}: saat ini {p['current_label']} | peringatan: {alert}")
        if result["missing_locations"]:
            print("WARNING: belum lengkap: " + ", ".join(result["missing_locations"]), file=sys.stderr)
            return 1
        return 0
    except Exception as exc:
        run.update(status="failed", error_type=type(exc).__name__, error=str(exc),
                   traceback=traceback.format_exc(), finished_at=utcnow())
        if db is not None:
            try:
                db["pipeline_runs"].insert_one(run)
            except Exception:
                pass
        print(f"ERROR inference: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
