"""Metrik evaluasi (numpy, tanpa sklearn) dan pembanding sederhana.

Cara pakai CLI:  python -m src.modeling.evaluate   (menampilkan models/metrics_latest.json)
"""
import json
import sys

import numpy as np

from src.common.config import load_settings, path_of
from src.modeling.labels import LEVEL_NAMES


def classification_report(y_true, y_pred, labels=(0, 1, 2), names=LEVEL_NAMES) -> dict:
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    k = len(labels)
    cm = np.zeros((k, k), dtype=int)                       # baris = kelas sebenarnya, kolom = prediksi
    for i, a in enumerate(labels):
        for j, b in enumerate(labels):
            cm[i, j] = int(((y_true == a) & (y_pred == b)).sum())
    support = cm.sum(axis=1)
    tp = np.diag(cm).astype(float)
    pred_n = cm.sum(axis=0).astype(float)
    precision = np.divide(tp, pred_n, out=np.zeros(k), where=pred_n > 0)
    recall = np.divide(tp, support, out=np.zeros(k), where=support > 0)
    f1 = np.divide(2 * precision * recall, precision + recall, out=np.zeros(k), where=(precision + recall) > 0)
    w = support / support.sum() if support.sum() else np.zeros(k)
    return {
        "accuracy": float(tp.sum() / cm.sum()) if cm.sum() else 0.0,
        "f1_macro": float(f1.mean()), "f1_weighted": float((f1 * w).sum()),
        "precision_macro": float(precision.mean()), "recall_macro": float(recall.mean()),
        "per_class": {names[i]: {"precision": float(precision[i]), "recall": float(recall[i]),
                                  "f1": float(f1[i]), "support": int(support[i])} for i in range(k)},
        "confusion_matrix": {"labels": list(names), "matrix": cm.tolist()},
    }


def escalation_report(level_now, level_next, level_pred) -> dict:
    """Deteksi KENAIKAN risiko: kelas besok lebih tinggi dari kelas hari ini. Bandingkan dengan prevalensi (tebakan acak)."""
    now, nxt, pred = map(np.asarray, (level_now, level_next, level_pred))
    actual, flagged = nxt > now, pred > now
    tp = int((actual & flagged).sum())
    prec = tp / flagged.sum() if flagged.sum() else 0.0
    rec = tp / actual.sum() if actual.sum() else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return {"prevalensi_kenaikan": float(actual.mean()), "hari_kenaikan": int(actual.sum()),
            "precision": float(prec), "recall": float(rec), "f1": float(f1),
            "alarm_total": int(flagged.sum()), "alarm_benar": tp}


def main():
    p = path_of(load_settings()["model"]["models_dir"]) / "metrics_latest.json"
    if not p.exists():
        sys.exit("Metrik belum ada. Jalankan dulu: python -m src.modeling.train")
    m = json.loads(p.read_text(encoding="utf-8"))
    print(f"Dilatih: {m['trained_at']} | baris latih {m['train_rows']:,} | baris uji {m['test_rows']:,}")
    print(f"{'Pembanding':<28}{'F1-macro':>10}{'F1-weighted':>13}{'Recall SIAGA':>14}")
    for name in m["models"]:
        r = m["models"][name]
        print(f"{name:<28}{r['f1_macro']:>10.3f}{r['f1_weighted']:>13.3f}{r['per_class']['SIAGA']['recall']:>14.3f}")
    print("Selected:", m.get("selected_by_validation", "random_forest"))

if __name__ == "__main__":
    main()
