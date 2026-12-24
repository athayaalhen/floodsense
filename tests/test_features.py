"""Tes fitur: memanggil kode proyek sebenarnya (src/processing/features.py)."""
import numpy as np
import pandas as pd

from src.processing.features import FEATURE_COLUMNS, build_features, clean_discharge, clean_weather
from tests.helpers import make_discharge, make_weather

RANGES = {"precipitation": (0, 300), "temperature_2m": (-10, 50), "relative_humidity_2m": (0, 100),
          "wind_speed_10m": (0, 200), "pressure_msl": (800, 1100)}


def feats(spark, cfg, weather_pdf, discharge_pdf):
    w = clean_weather(spark.createDataFrame(weather_pdf), RANGES)
    d = clean_discharge(spark.createDataFrame(discharge_pdf))
    out = build_features(w, d, cfg).toPandas()
    out["date"] = pd.to_datetime(out["date"])
    return out.sort_values("date").reset_index(drop=True)


def test_hujan_harian_adalah_jumlah_24_jam_dan_butuh_20_jam_valid(spark, cfg):
    w = make_weather(days=6, rain=1.0)
    day5 = w["timestamp"].dt.date.astype(str) == "2020-01-05"
    w.loc[w[day5].index[:10], "precipitation"] = np.nan      # hanya 14 jam valid
    f = feats(spark, cfg, w, make_discharge(days=6))
    assert f.loc[f.date == "2020-01-02", "rain_1d"].iloc[0] == 24.0
    assert np.isnan(f.loc[f.date == "2020-01-05", "rain_1d"].iloc[0])    # hujan tidak diisi


def test_rolling_dan_lag_memakai_kalender_hari(spark, cfg):
    f = feats(spark, cfg, make_weather(days=10, rain=1.0), make_discharge(days=10, base=10.0))
    r = f.set_index("date")
    assert np.isnan(r.loc["2020-01-02", "rain_3d"]) and r.loc["2020-01-03", "rain_3d"] == 72.0
    assert np.isnan(r.loc["2020-01-06", "rain_7d"]) and r.loc["2020-01-07", "rain_7d"] == 168.0
    # debit = 10 + indeks hari -> lag harus mengambil hari-hari sebelumnya
    assert r.loc["2020-01-06", "q"] == 15.0
    assert (r.loc["2020-01-06", "q_lag1"], r.loc["2020-01-06", "q_lag2"], r.loc["2020-01-06", "q_lag3"]) == (14.0, 13.0, 12.0)
    assert r.loc["2020-01-06", "q_delta"] == 1.0
    assert abs(r.loc["2020-01-06", "q_ratio"] - 15 / 14) < 1e-9


def test_target_adalah_debit_teramati_esok_hari(spark, cfg):
    f = feats(spark, cfg, make_weather(days=8), make_discharge(days=8, base=10.0)).set_index("date")
    assert f.loc["2020-01-03", "target_discharge_t1"] == 13.0     # debit tanggal 4 = 10 + 3
    assert np.isnan(f.iloc[-1]["target_discharge_t1"])             # hari terakhir belum punya esok


def test_fitur_hari_t_tidak_berubah_jika_data_setelah_t_dihapus(spark, cfg):
    """Tes anti-bocor: fitur pada hari D harus sama persis walau data setelah D tidak ada."""
    w, d = make_weather(days=14, seed=3), make_discharge(days=14)
    full = feats(spark, cfg, w, d).set_index("date")
    cut = pd.Timestamp("2020-01-09", tz="UTC")
    part = feats(spark, cfg, w[w.timestamp < cut + pd.Timedelta(days=1)], d[d.date <= cut]).set_index("date")
    a, b = full.loc["2020-01-09", FEATURE_COLUMNS].astype(float), part.loc["2020-01-09", FEATURE_COLUMNS].astype(float)
    pd.testing.assert_series_equal(a, b, check_names=False)


def test_isi_maju_debit_maksimal_2_hari_dan_target_tetap_teramati(spark, cfg):
    d = make_discharge(days=10, base=10.0)
    d.loc[[4, 5, 6], "river_discharge"] = np.nan                  # hari ke-5,6,7 kosong (3 hari berturut-turut)
    f = feats(spark, cfg, make_weather(days=10), d).set_index("date")
    assert f.loc["2020-01-05", "q"] == 13.0 and f.loc["2020-01-05", "q_filled"]       # terisi dari hari ke-4
    assert f.loc["2020-01-06", "q"] == 13.0 and f.loc["2020-01-06", "q_filled"]
    assert np.isnan(f.loc["2020-01-07", "q"])                                          # hari ke-3 kosong tidak diisi
    assert np.isnan(f.loc["2020-01-04", "target_discharge_t1"])                        # target tidak memakai hasil isi maju
    assert (f["discharge_obs"].fillna(-1) != 0).all()                                  # tidak pernah diisi 0


def test_hari_tanpa_data_cuaca_tidak_menggeser_lag(spark, cfg):
    w = make_weather(days=8)
    w = w[w.timestamp.dt.date.astype(str) != "2020-01-05"]        # hari ke-5 tidak ada baris cuaca sama sekali
    f = feats(spark, cfg, w, make_discharge(days=8, base=10.0)).set_index("date")
    assert np.isnan(f.loc["2020-01-06", "q_lag1"])                 # lag kalender: kemarin tidak ada -> null, bukan hari ke-4
    assert f.loc["2020-01-06", "q_lag2"] == 13.0                   # lag 2 hari = hari ke-4
