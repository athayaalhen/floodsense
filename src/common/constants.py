"""Konstanta bersama. Sengaja tanpa dependensi agar predict dan dashboard tidak memuat Spark."""
LEVEL_NAMES = ["AMAN", "WASPADA", "SIAGA"]
FEATURE_COLUMNS = [
    "q", "q_lag1", "q_lag2", "q_lag3", "q_delta", "q_ratio",
    "rain_1d", "rain_3d", "rain_7d",
    "temp_mean", "temp_max", "rh_mean", "rh_max", "wind_mean", "pressure_mean",
    "month", "rainy_season",
]


def level_of(q: float, th: dict) -> int:
    """0 AMAN, 1 WASPADA (>= P75), 2 SIAGA (>= P90)."""
    return 2 if q >= th["siaga"] else 1 if q >= th["waspada"] else 0
