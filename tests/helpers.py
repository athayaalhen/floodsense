"""Pembuat data sintetis kecil untuk tes."""
import numpy as np
import pandas as pd


def make_weather(location_id="loc1", start="2020-01-01", days=12, rain=1.0, seed=0):
    ts = pd.date_range(start, periods=days * 24, freq="h", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "location_id": location_id, "timestamp": ts,
        "precipitation": np.full(len(ts), float(rain)),
        "temperature_2m": 25 + rng.normal(0, 1, len(ts)),
        "relative_humidity_2m": rng.integers(60, 95, len(ts)).astype(float),
        "wind_speed_10m": rng.uniform(1, 10, len(ts)),
        "pressure_msl": 1008 + rng.normal(0, 1, len(ts)),
    })


def make_discharge(location_id="loc1", start="2020-01-01", days=12, base=10.0):
    dates = pd.date_range(start, periods=days, freq="D", tz="UTC")
    return pd.DataFrame({"location_id": location_id, "date": dates,
                         "river_discharge": [base + i for i in range(days)]})


def synthetic_long(locations, start="2018-01-01", days=1096, seed=1, discharge_ok=True):
    """Data per jam + debit harian yang masuk akal (debit mengikuti hujan secara persisten)."""
    rng = np.random.default_rng(seed)
    w_frames, d_frames = [], []
    for li, loc in enumerate(locations):
        ts = pd.date_range(start, periods=days * 24, freq="h", tz="UTC")
        doy = ts.dayofyear.values
        wet = 0.5 + 0.5 * np.cos(2 * np.pi * (doy - 20) / 365)
        rain = rng.exponential(0.4, len(ts)) * (rng.random(len(ts)) < 0.25 * wet + 0.05) * (1 + 3 * wet)
        w = pd.DataFrame({
            "location_id": loc, "timestamp": ts, "precipitation": rain,
            "temperature_2m": 26 + rng.normal(0, 1.5, len(ts)),
            "relative_humidity_2m": np.clip(80 + rng.normal(0, 8, len(ts)), 30, 100),
            "wind_speed_10m": rng.uniform(0, 15, len(ts)),
            "pressure_msl": 1009 + rng.normal(0, 1, len(ts)),
        })
        daily_rain = rain.reshape(days, 24).sum(axis=1)
        q = np.zeros(days); q[0] = 20
        for i in range(1, days):
            q[i] = 0.93 * q[i - 1] + 0.8 * daily_rain[i] + rng.normal(0, 0.3) + 1.0
        dates = pd.date_range(start, periods=days, freq="D", tz="UTC")
        d = pd.DataFrame({"location_id": loc, "date": dates,
                          "river_discharge": np.round(np.maximum(q, 0.1), 3) if discharge_ok else np.nan})
        w_frames.append(w); d_frames.append(d)
    return pd.concat(w_frames, ignore_index=True), pd.concat(d_frames, ignore_index=True)
