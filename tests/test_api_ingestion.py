from datetime import datetime, timezone

from src.ingestion.api_clients import parse_utc, fetch_weather, fetch_discharge


def test_parse_utc_naive_time():
    result = parse_utc("2026-12-20T10:00")
    assert result.tzinfo == timezone.utc
    assert result.hour == 10


def test_fetch_weather_maps_api_fields(monkeypatch):
    from src.ingestion import api_clients

    def fake_request_json(url, params, **kwargs):
        return {
            "hourly": {
                "time": ["2026-12-20T00:00", "2026-12-20T01:00"],
                "precipitation": [0.2, 0.0],
                "temperature_2m": [27.0, 26.5],
                "relative_humidity_2m": [80, 82],
                "wind_speed_10m": [5, 6],
                "pressure_msl": [1010, 1011],
            }
        }

    monkeypatch.setattr(api_clients, "request_json", fake_request_json)
    cfg = {
        "weather_url": "https://example.test/weather",
        "weather_variables": [
            "precipitation", "temperature_2m", "relative_humidity_2m",
            "wind_speed_10m", "pressure_msl"
        ],
        "weather_field_map": {
            "precipitation": "precipitation",
            "temperature_2m": "temperature_2m",
            "relative_humidity_2m": "relative_humidity_2m",
            "wind_speed_10m": "wind_speed_10m",
            "pressure_msl": "pressure_msl",
        },
        "past_days": 7, "forecast_days": 7, "timeout_seconds": 10,
        "retries": 0, "retry_backoff_seconds": 1,
    }
    loc = {"location_id": "surabaya", "latitude": -7.245, "longitude": 112.74}
    docs = fetch_weather(loc, cfg, datetime.now(timezone.utc))

    assert len(docs) == 2
    assert docs[0]["location_id"] == "surabaya"
    assert docs[0]["precipitation"] == 0.2
    assert docs[0]["data_type"] == "forecast"


def test_fetch_discharge_skips_null_not_zero(monkeypatch):
    from src.ingestion import api_clients

    def fake_request_json(url, params, **kwargs):
        return {
            "daily": {
                "time": ["2026-12-20", "2026-12-21"],
                "river_discharge": [None, 12.5],
            }
        }

    monkeypatch.setattr(api_clients, "request_json", fake_request_json)
    cfg = {
        "flood_url": "https://example.test/flood",
        "past_days": 7, "forecast_days": 7, "timeout_seconds": 10,
        "retries": 0, "retry_backoff_seconds": 1,
    }
    loc = {"location_id": "blitar", "latitude": -8.1, "longitude": 112.2}
    docs = fetch_discharge(loc, cfg, datetime.now(timezone.utc))

    assert len(docs) == 1
    assert docs[0]["river_discharge"] == 12.5
