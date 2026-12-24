"""Training Random Forest (Spark MLlib) untuk kelas risiko debit BESOK (t+1).

Aturan anti-bocor:
- Split berdasarkan target_date (waktu), bukan acak.
- Ambang persentil dihitung hanya dari data latih. Untuk tuning, ambang dihitung hanya dari data
  sebelum periode validasi; model akhir memakai ambang dari seluruh data latih.
- Fitur hanya dari hari t dan sebelumnya (lihat src/processing/features.py).

Jalankan:  python -m src.modeling.train
"""
import argparse
import json
import sys
from datetime import datetime, timezone

import pandas as pd
from pyspark.ml import Pipeline
from pyspark.ml.classification import RandomForestClassifier
from pyspark.ml.feature import StringIndexer, VectorAssembler
from pyspark.sql import functions as F

from src.common.config import load_settings, load_thresholds, path_of
from src.modeling.evaluate import classification_report, escalation_report
from src.modeling.labels import LEVEL_NAMES, LEVEL_OF, apply_labels, calibrate_thresholds, class_weights
from src.processing.features import FEATURE_COLUMNS, get_spark


def _weight_expr(weights: dict):
    expr = None
    for lvl, w in weights.items():
        cond = F.col("level_next") == lvl
        expr = F.when(cond, F.lit(float(w))) if expr is None else expr.when(cond, F.lit(float(w)))
    return expr.otherwise(F.lit(1.0))


def _fit(train_df, num_trees: int, max_depth: int, seed: int):
    indexer = StringIndexer(inputCol="risk_label", outputCol="label", stringOrderType="alphabetAsc")
    assembler = VectorAssembler(inputCols=FEATURE_COLUMNS, outputCol="features", handleInvalid="error")
    rf = RandomForestClassifier(featuresCol="features", labelCol="label", weightCol="weight",
                                numTrees=num_trees, maxDepth=max_depth, seed=seed)
    return Pipeline(stages=[indexer, assembler, rf]).fit(train_df)


def _predict_pdf(model, df) -> pd.DataFrame:
    """Prediksi -> pandas dengan kolom level_now, level_next, pred_level (0/1/2)."""
    names = model.stages[0].labels                        # urutan label hasil StringIndexer
    out = model.transform(df).select("location_id", "date", "level_now", "level_next", "prediction").toPandas()
    out["pred_level"] = out["prediction"].astype(int).map(lambda i: LEVEL_OF[names[i]])
    return out


def train_and_evaluate(spark, features_df, cfg: dict, thr_cfg: dict, models_dir, mongo_db=None, log=print) -> dict:
    m = cfg["model"]
    perc = thr_cfg["label"]["percentiles"]
    t0 = datetime.now(timezone.utc)

    # 1) Data siap model: lokasi layak, fitur dan target lengkap
    base = features_df
    if "use_for_model" in base.columns:
        base = base.filter(F.col("use_for_model"))
    n_eligible = base.count()
    ready = base.dropna(subset=FEATURE_COLUMNS + ["target_discharge_t1"]).cache()
    n_ready = ready.count()
    log(f"Baris lokasi layak: {n_eligible:,} | siap model (fitur & target lengkap): {n_ready:,}")

    # 2) Split waktu berdasarkan target_date
    train_end, val_start = m["train_end"], m["validation_start"]
    train_core = ready.filter(F.col("target_date") < F.lit(val_start).cast("date"))
    validation = ready.filter((F.col("target_date") >= F.lit(val_start).cast("date")) &
                              (F.col("target_date") <= F.lit(train_end).cast("date")))
    train = ready.filter(F.col("target_date") <= F.lit(train_end).cast("date"))
    test = ready.filter(F.col("target_date") > F.lit(train_end).cast("date"))
    n_tr, n_va, n_te = train.count(), validation.count(), test.count()
    if min(n_tr, n_va, n_te) == 0:
        raise RuntimeError(f"Data tidak cukup untuk split: latih={n_tr}, validasi={n_va}, uji={n_te}")

    # 3) Tuning ringan: ambang hanya dari data SEBELUM validasi
    th_core = calibrate_thresholds(ready, perc, date_before=val_start)
    core_l, val_l = apply_labels(train_core, th_core, spark), apply_labels(validation, th_core, spark)
    w_core = class_weights(core_l.select("level_next").toPandas()["level_next"].tolist())
    core_l = core_l.withColumn("weight", _weight_expr(w_core))
    tuning = []
    for depth in m["max_depth_grid"]:
        model = _fit(core_l, m["num_trees"], depth, m["seed"])
        val_pdf = _predict_pdf(model, val_l)
        rep = classification_report(val_pdf["level_next"], val_pdf["pred_level"])
        tuning.append({"max_depth": depth, "num_trees": m["num_trees"], "validation_f1_macro": rep["f1_macro"]})
        log(f"  tuning depth={depth}: F1-macro validasi = {rep['f1_macro']:.3f}")
    best = max(tuning, key=lambda x: x["validation_f1_macro"])

    # 4) Model akhir: ambang dari seluruh data latih
    th_final = calibrate_thresholds(ready, perc, date_until=train_end)
    train_l, test_l = apply_labels(train, th_final, spark), apply_labels(test, th_final, spark)
    train_levels = train_l.select("level_next").toPandas()["level_next"].tolist()
    weights = class_weights(train_levels)
    train_l = train_l.withColumn("weight", _weight_expr(weights))
    model = _fit(train_l, m["num_trees"], best["max_depth"], m["seed"])
    pdf = _predict_pdf(model, test_l)

    # 5) Evaluasi + pembanding
    majority_level = max(set(train_levels), key=train_levels.count)
    results = {
        "majority": classification_report(pdf["level_next"], [majority_level] * len(pdf)),
        "persistence": classification_report(pdf["level_next"], pdf["level_now"]),
        "random_forest": classification_report(pdf["level_next"], pdf["pred_level"]),
    }
    escalation = {
        "persistence": escalation_report(pdf["level_now"], pdf["level_next"], pdf["level_now"]),
        "random_forest": escalation_report(pdf["level_now"], pdf["level_next"], pdf["pred_level"]),
    }
    rf = model.stages[-1]
    importance = {f: float(v) for f, v in zip(FEATURE_COLUMNS, rf.featureImportances.toArray())}

    metrics = {
        "trained_at": t0.isoformat(timespec="seconds"),
        "model_name": "RandomForestClassifier (Spark MLlib)",
        "target": "kelas debit besok (t+1): 0=AMAN, 1=WASPADA (>=P75), 2=SIAGA (>=P90), ambang per lokasi dari data latih",
        "features": FEATURE_COLUMNS,
        "split": {"train_end": train_end, "validation_start": val_start, "by": "target_date"},
        "train_rows": n_tr, "validation_rows": n_va, "test_rows": n_te,
        "rows_eligible": n_eligible, "rows_ready": n_ready,
        "locations_used": sorted(th_final.keys()),
        "class_distribution_train": {LEVEL_NAMES[k]: int(train_levels.count(k)) for k in sorted(set(train_levels))},
        "class_distribution_test": {LEVEL_NAMES[k]: int((pdf["level_next"] == k).sum()) for k in sorted(set(pdf["level_next"]))},
        "class_weights": {LEVEL_NAMES[k]: float(v) for k, v in sorted(weights.items())},
        "tuning": tuning, "selected": best,
        "models": results, "escalation": escalation,
        "feature_importance": dict(sorted(importance.items(), key=lambda kv: -kv[1])),
        "label_percentiles": perc,
        "durasi_detik": round((datetime.now(timezone.utc) - t0).total_seconds(), 1),
    }

    # 6) Simpan model, ambang, metrik
    models_dir.mkdir(parents=True, exist_ok=True)
    model.write().overwrite().save(str(models_dir / "random_forest_pipeline"))
    (models_dir / "thresholds_calibrated.json").write_text(json.dumps(
        {"calibrated_on": f"data latih sampai {train_end}", "percentiles": perc, "per_location": th_final},
        indent=2), encoding="utf-8")
    (models_dir / "metrics_latest.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    if mongo_db is not None:
        doc = dict(metrics, trained_at=t0)
        mongo_db["model_metrics"].insert_one(doc)
        log("Metrik disimpan ke MongoDB (model_metrics)")
    ready.unpersist()
    return metrics


def main():
    cfg, thr = load_settings(), load_thresholds()
    ap = argparse.ArgumentParser(description="Training Random Forest FloodSense")
    ap.add_argument("--features", default=str(path_of(cfg["data"]["features_parquet"])))
    ap.add_argument("--models-dir", default=str(path_of(cfg["model"]["models_dir"]) / "legacy_rf"))
    ap.add_argument("--no-mongo", action="store_true", help="jangan tulis metrik ke MongoDB")
    a = ap.parse_args()

    db = None
    if not a.no_mongo:
        try:
            from src.db.mongo import get_db
            db = get_db()
            db.command("ping")
        except Exception as exc:                                 # MongoDB belum menyala: tetap lanjut, simpan ke file
            print(f"PERINGATAN: MongoDB tidak tersedia ({type(exc).__name__}); metrik hanya disimpan ke file.")
            db = None
    spark = get_spark(cfg, "FloodSense-Train")
    try:
        from pathlib import Path
        metrics = train_and_evaluate(spark, spark.read.parquet(a.features), cfg, thr, Path(a.models_dir), db)
    finally:
        spark.stop()
    from src.modeling.evaluate import main as show
    show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
