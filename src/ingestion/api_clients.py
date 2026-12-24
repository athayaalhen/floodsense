"""Klien API Open-Meteo Weather dan Flood (GloFAS)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def parse_utc(value: str) -> datetime:
    """Ubah waktu ISO dari API menjadi datetime UTC."""
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def request_json(url: str, params: dict, timeout: int = 30,
                 retries: int = 3, backoff_seconds: float = 2.0) -> dict:
    """Request JSON dengan retry exponential backoff."""
    query = urlencode(params)
    request = Request(
        f"{url}?{query}",
        headers={"User-Agent": "FloodSense-Academic-Project/1.0"}
    )
    last_error = None

    for attempt in range(retries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Respons API bukan objek JSON.")
            return payload
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            if attempt >= retries:
                break
            time.sleep(backoff_seconds * (2 ** attempt))

    raise RuntimeError(f"Request API gagal setelah {retries + 1} percobaan: {last_error}")


def fetch_weather(location: dict, api_cfg: dict, fetched_at: datetime) -> list[dict]:
    """Ambil cuaca per jam untuk jendela hari lampau dan prakiraan."""
    params = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "hourly": ",".join(api_cfg["weather_variables"]),
        "past_days": int(api_cfg["past_days"]),
        "forecast_days": int(api_cfg["forecast_days"]),
        "timezone": "GMT",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
    }
    payload = request_json(
        api_cfg["weather_url"], params,
        timeout=int(api_cfg["timeout_seconds"]),
        retries=int(api_cfg["retries"]),
        backoff_seconds=float(api_cfg["retry_backoff_seconds"]),
    )
    hourly = payload.get("hourly")
    if not hourly or "time" not in hourly:
        raise ValueError(f"Respons cuaca tidak memiliki hourly.time untuk {location['location_id']}")

    times = hourly["time"]
    today = datetime.now(timezone.utc).date()
    docs = []
    for i, raw_time in enumerate(times):
        timestamp = parse_utc(raw_time)
        doc = {
            "location_id": location["location_id"],
            "timestamp": timestamp,
            "data_type": "forecast",
            "record_period": "recent" if timestamp.date() < today else "forecast",
            "source": "open-meteo-weather",
            "fetched_at": fetched_at,
        }
        for api_name, db_name in api_cfg["weather_field_map"].items():
            values = hourly.get(api_name, [])
            doc[db_name] = values[i] if i < len(values) else None
        docs.append(doc)
    return docs


def fetch_discharge(location: dict, api_cfg: dict, fetched_at: datetime) -> list[dict]:
    """Ambil debit sungai harian dari Open-Meteo Flood API (GloFAS)."""
    params = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "daily": "river_discharge",
        "past_days": int(api_cfg["past_days"]),
        "forecast_days": int(api_cfg["forecast_days"]),
        "timezone": "GMT",
        "cell_selection": "land",
    }
    payload = request_json(
        api_cfg["flood_url"], params,
        timeout=int(api_cfg["timeout_seconds"]),
        retries=int(api_cfg["retries"]),
        backoff_seconds=float(api_cfg["retry_backoff_seconds"]),
    )
    daily = payload.get("daily")
    if not daily or "time" not in daily or "river_discharge" not in daily:
        raise ValueError(f"Respons debit tidak lengkap untuk {location['location_id']}")

    today = datetime.now(timezone.utc).date()
    docs = []
    for raw_date, discharge in zip(daily["time"], daily["river_discharge"]):
        # Nilai null tetap tidak diubah menjadi nol atau data buatan.
        if discharge is None:
            continue
        timestamp = parse_utc(f"{raw_date}T00:00:00+00:00")
        docs.append({
            "location_id": location["location_id"],
            "timestamp": timestamp,
            "river_discharge": float(discharge),
            "data_type": "forecast",
            "record_period": "recent" if timestamp.date() < today else "forecast",
            "source": "open-meteo-glofas",
            "fetched_at": fetched_at,
        })
    return docs
