"""Latih LightGBM untuk peringatan kenaikan risiko (tanpa Spark, dari tabel fitur).

Jalankan:  python -m src.modeling.alert
Aturan alarm sama dengan evaluasi: kelas prediksi besok > kelas hari ini.
Parameter dipilih dari hasil validasi di metrics_latest.json; data uji hanya untuk laporan.
"""
import json

import joblib
import numpy as np
import pandas as pd

from src.common.config import load_settings, path_of
from src.common.constants import FEATURE_COLUMNS, level_of
from src.modeling.evaluate import escalation_report


def train_alert(cfg: dict) -> dict:
    from lightgbm import LGBMClassifier
    from sklearn.utils.class_weight import compute_sample_weight

    m = cfg["model"]
    models = path_of(m["models_dir"])
    metrics = json.loads((models / "metrics_latest.json").read_text(encoding="utf-8"))
    th = metrics["thresholds"]
    best = max(metrics["tuning"]["lightgbm"], key=lambda x: x["f1_macro"])["param"]

    df = pd.read_parquet(path_of(cfg["data"]["features_parquet"]))
    df = df[df["use_for_model"] & df["location_id"].isin(th)]
    cols = FEATURE_COLUMNS + ["target_discharge_t1"]
    df = df[np.isfinite(df[cols].astype(float)).all(axis=1)].sort_values(["location_id", "date"])
    now = np.array([level_of(q, th[l]) for l, q in zip(df["location_id"], df["q"])])
    nxt = np.array([level_of(q, th[l]) for l, q in zip(df["location_id"], df["target_discharge_t1"])])
    train = (pd.to_datetime(df["target_date"]) <= pd.Timestamp(m["train_end"])).to_numpy()

    model = LGBMClassifier(num_leaves=best, n_estimators=150, learning_rate=.05,
                           n_jobs=2, random_state=m["seed"], verbosity=-1)
    model.fit(df.loc[train, FEATURE_COLUMNS], nxt[train],
              sample_weight=compute_sample_weight("balanced", nxt[train]))
    test = escalation_report(now[~train], nxt[~train], model.predict(df.loc[~train, FEATURE_COLUMNS]))

    meta = {"model_name": "lightgbm", "num_leaves": best, "trained_at": metrics["trained_at"],
            "thresholds": th, "locations_used": metrics["locations_used"],
            "validation": metrics["validation"]["lightgbm"]["escalation"], "test": test}
    joblib.dump({"model": model, "metadata": meta}, models / "alert.joblib.tmp")
    (models / "alert.joblib.tmp").replace(models / "alert.joblib")
    return meta


if __name__ == "__main__":
    meta = train_alert(load_settings())
    for split in ("validation", "test"):
        r = meta[split]
        print(f"{split}: precision {r['precision']:.3f} | recall {r['recall']:.3f} | "
              f"alarm benar {r['alarm_benar']}/{r['alarm_total']}")
