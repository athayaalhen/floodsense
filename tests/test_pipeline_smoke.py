"""Smoke test: ETL + training dari ujung ke ujung pada data sintetis kecil."""
import json

import pandas as pd

from src.common.config import load_thresholds
from src.db.mongo import get_db
from src.modeling.train import train_and_evaluate
from src.processing.etl_historical import run_etl, write_features_mongo
from tests.helpers import synthetic_long


def test_etl_dan_training_ujung_ke_ujung(spark, cfg, tmp_path):
    locs = ["sungai_a", "sungai_b"]
    w, d = synthetic_long(locs, start="2018-01-01", days=1096)
    w2, d2 = synthetic_long(["tanpa_debit"], start="2018-01-01", days=1096, seed=9, discharge_ok=False)
    w, d = pd.concat([w, w2], ignore_index=True), pd.concat([d, d2], ignore_index=True)
    wp, dp, fp = tmp_path / "w.parquet", tmp_path / "d.parquet", tmp_path / "features"
    w.to_parquet(wp, index=False); d.to_parquet(dp, index=False)

    cfg["model"].update({"train_end": "2019-12-31", "validation_start": "2019-01-01", "max_depth_grid": [4, 6], "num_trees": 20})
    rep = run_etl(spark, cfg, wp, dp, fp, log=lambda *_: None)
    assert rep["baris_cuaca_per_jam_dibaca"] == 3 * 1096 * 24
    assert rep["baris_fitur_harian"] == 3 * 1096                          # 1 baris per lokasi-hari
    assert rep["lokasi_layak_model"] == locs and rep["lokasi_tidak_layak"] == ["tanpa_debit"]

    db = get_db()
    db["features"].drop(); db["model_metrics"].drop()
    assert write_features_mongo(spark.read.parquet(str(fp)), db, log=lambda *_: None) == 3 * 1096

    models = tmp_path / "models"
    m = train_and_evaluate(spark, spark.read.parquet(str(fp)), cfg, load_thresholds(), models, db, log=lambda *_: None)
    assert m["locations_used"] == locs                                    # lokasi tanpa debit tidak ikut
    assert m["train_rows"] > 0 and m["test_rows"] > 0
    for name in ("majority", "persistence", "random_forest"):
        assert 0.0 <= m["models"][name]["f1_macro"] <= 1.0
    assert set(m["escalation"]) == {"persistence", "random_forest"}
    assert m["escalation"]["persistence"]["recall"] == 0.0
    assert (models / "random_forest_pipeline").exists()
    th = json.loads((models / "thresholds_calibrated.json").read_text())
    assert set(th["per_location"]) == set(locs)
    assert db["model_metrics"].count_documents({}) == 1
