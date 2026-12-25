"""predict dua keluaran, dashboard, dan alur penuh di MongoDB tiruan (API palsu)."""
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import joblib
import mongomock
import numpy as np
import pytest

from src.common.config import ROOT, load_locations
from src.common.constants import FEATURE_COLUMNS
from src.db import mongo
from src.modeling import predict

LOCS = [l["location_id"] for l in load_locations()]


class AlwaysWaspada:
    classes_ = np.array([0, 1, 2])

    def predict(self, x):
        return np.ones(len(x), dtype=int)

    def predict_proba(self, x):
        return np.tile([.2, .7, .1], (len(x), 1))


def midnight(days_ago=0):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days_ago)


def feature(loc, q, days_ago=1, **extra):
    row = dict({c: 1.0 for c in FEATURE_COLUMNS}, location_id=loc, date=midnight(days_ago),
               use_for_model=True, q=q)
    return dict(row, **extra)


@pytest.fixture
def fake_models(tmp_path):
    meta = {"model_name": "lightgbm", "trained_at": "t", "locations_used": ["a", "b", "c", "d"],
            "thresholds": {k: {"waspada": 10, "siaga": 20} for k in "abcd"}}
    joblib.dump({"model": AlwaysWaspada(), "metadata": meta}, tmp_path / "alert.joblib")
    return tmp_path


def test_two_outputs(fake_models):
    db = mongomock.MongoClient().t
    db.features.insert_many([feature("a", 5), feature("b", 25), feature("c", 10, rain_7d=None),
                             feature("d", 5, days_ago=2)])   # d kedaluwarsa
    result = predict.predict_latest(db, fake_models)
    got = {p["location_id"]: p for p in result["predictions"]}
    assert (got["a"]["current_label"], got["a"]["alert"]) == ("AMAN", True)
    assert got["a"]["alert_score"] == pytest.approx(.8)
    assert (got["b"]["current_label"], got["b"]["alert"]) == ("SIAGA", False)
    assert (got["c"]["current_label"], got["c"]["alert"]) == ("WASPADA", None)
    assert result["missing_locations"] == ["c", "d"] and "d" not in got
    predict.predict_latest(db, fake_models)
    assert db.predictions.count_documents({}) == 3          # idempoten


def test_real_alert_model_and_no_spark():
    bundle = joblib.load(ROOT / "models" / "alert.joblib")
    assert sorted(bundle["metadata"]["locations_used"]) == sorted(LOCS)
    code = "import sys, src.modeling.predict, src.dashboard.data; assert 'pyspark' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def run_dashboard():
    """None jika streamlit tidak terpasang (image pipeline); sisa alur tetap diuji."""
    try:
        from streamlit.testing.v1 import AppTest
    except ImportError:
        return None
    app = AppTest.from_file(str(ROOT / "src" / "dashboard" / "app.py"), default_timeout=60).run()
    assert not app.exception
    return app


def test_pipeline_end_to_end_and_dashboard(monkeypatch, spark):
    from scripts import ingest_forecast
    from src.ingestion import api_clients
    from src.processing import etl_recent

    def fake_api(url, params, **_):
        days = [midnight(n) for n in range(params["past_days"], -params["forecast_days"], -1)]
        if "daily" in params:
            return {"daily": {"time": [f"{d:%Y-%m-%d}" for d in days], "river_discharge": [12.0] * len(days)}}
        times = [f"{d + timedelta(hours=h):%Y-%m-%dT%H:%M}" for d in days for h in range(24)]
        values = {"precipitation": .5, "temperature_2m": 27, "relative_humidity_2m": 80,
                  "wind_speed_10m": 5, "pressure_msl": 1010}
        return {"hourly": dict({k: [v] * len(times) for k, v in values.items()}, time=times)}

    monkeypatch.setattr(mongo, "_MOCK_CLIENT", mongomock.MongoClient())
    monkeypatch.setattr(api_clients, "request_json", fake_api)
    monkeypatch.setattr(ingest_forecast.time, "sleep", lambda s: None)
    monkeypatch.setattr(etl_recent, "get_spark", lambda *a: spark)
    monkeypatch.setattr(spark, "stop", lambda: None)
    monkeypatch.setattr(sys, "argv", ["etl_recent"])
    db = mongo.get_db()

    app = run_dashboard()                                                  # database kosong
    assert app is None or any("Belum ada penilaian" in i.value for i in app.info)

    # pengganti hasil ETL historis: daftar lokasi layak
    db.features.insert_many([{"location_id": l, "date": midnight(400), "use_for_model": True} for l in LOCS])
    ingest_forecast.main()
    assert db.api_weather.count_documents({}) == 28 * 24 * 12 == 8064
    assert db.api_discharge.count_documents({}) == 28 * 12 == 336
    etl_recent.main()
    assert db.features.count_documents({}) == 12 + 7 * 12
    assert predict.main() == 0
    assert db.predictions.count_documents({}) == 12
    assert [r["status"] for r in db.pipeline_runs.find()] == ["success"] * 3

    app = run_dashboard()
    if app is not None:
        assert not app.error
        assert any(m.label == "Data Terakhir Diperbarui" for m in app.metric)
