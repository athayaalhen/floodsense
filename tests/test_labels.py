import numpy as np
import pandas as pd

from src.modeling.labels import apply_labels, calibrate_thresholds, class_weights

PERC = {"waspada": 75, "siaga": 90}


def _df(spark, values, start="2020-01-01"):
    dates = pd.date_range(start, periods=len(values), freq="D")
    return spark.createDataFrame(pd.DataFrame({"location_id": "a", "date": dates.date,
                                               "discharge_obs": values, "q": values, "target_discharge_t1": values}))


def test_ambang_hanya_dari_data_latih(spark):
    train = list(np.arange(1.0, 101.0))
    test = [1e6] * 50                                              # periode uji ekstrem
    df = _df(spark, train + test)
    th = calibrate_thresholds(df, PERC, date_until="2020-04-09")   # 100 hari pertama
    assert abs(th["a"]["waspada"] - np.percentile(train, 75)) < 1e-6
    assert abs(th["a"]["siaga"] - np.percentile(train, 90)) < 1e-6
    # menaikkan nilai di periode uji tidak boleh mengubah ambang
    th2 = calibrate_thresholds(_df(spark, train + [5.0] * 50), PERC, date_until="2020-04-09")
    assert th == th2


def test_batas_kelas_dan_nama_label(spark):
    df = _df(spark, [1.0, 5.0, 9.0, 10.0, 20.0, 30.0])
    out = apply_labels(df, {"a": {"waspada": 10.0, "siaga": 20.0}}).toPandas().sort_values("date")
    assert out["level_next"].tolist() == [0, 0, 0, 1, 2, 2]
    assert out["risk_label"].tolist() == ["AMAN", "AMAN", "AMAN", "WASPADA", "SIAGA", "SIAGA"]


def test_target_kosong_tetap_kosong(spark):
    out = apply_labels(_df(spark, [5.0, None, 25.0]), {"a": {"waspada": 10.0, "siaga": 20.0}}).toPandas().sort_values("date")
    assert pd.isna(out["level_next"].iloc[1]) and pd.isna(out["risk_label"].iloc[1])


def test_bobot_kelas_kebalikan_frekuensi():
    w = class_weights([0] * 8 + [1] * 1 + [2] * 1)
    assert abs(w[0] - 10 / (3 * 8)) < 1e-9 and abs(w[2] - 10 / 3) < 1e-9 and w[2] > w[0]
