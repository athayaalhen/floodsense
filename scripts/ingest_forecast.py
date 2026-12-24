
"""Jalankan ingestion API sekali untuk menguji koneksi dan penyimpanan MongoDB."""
import time

from src.common.config import load_locations, load_settings
from src.db.mongo import bulk_upsert, ensure_indexes, get_db, utcnow
from src.ingestion.api_clients import fetch_weather, fetch_discharge


def main():
    settings = load_settings()
    cfg = settings["api_ingestion"]
    locations = load_locations()
    db = get_db()
    db.command("ping")
    ensure_indexes(db)

    fetched_at = utcnow()
    weather_total = 0
    discharge_total = 0
    failures = []

    print(f"Database tujuan: {db.name}")
    print(f"Mulai ingestion API untuk {len(locations)} lokasi.")
    print(
        f"Jendela data: {cfg['past_days']} hari lampau + "
        f"{cfg['forecast_days']} hari prakiraan."
    )

    for index, location in enumerate(locations, start=1):
        location_id = location["location_id"]

        try:
            # Ambil kedua respons sebelum menyimpan ke MongoDB.
            weather_docs = fetch_weather(location, cfg, fetched_at)
            discharge_docs = fetch_discharge(location, cfg, fetched_at)

            if not weather_docs:
                raise ValueError("Respons cuaca tidak menghasilkan dokumen.")

            if not discharge_docs:
                raise ValueError("Respons debit tidak menghasilkan dokumen.")

            weather_ops = bulk_upsert(
                db["api_weather"],
                weather_docs,
                ["location_id", "timestamp"],
            )
            weather_total += weather_ops

            discharge_ops = bulk_upsert(
                db["api_discharge"],
                discharge_docs,
                ["location_id", "timestamp"],
            )
            discharge_total += discharge_ops

            print(
                f"[{index}/{len(locations)}] {location_id}: "
                f"cuaca {len(weather_docs)} dokumen, "
                f"debit {len(discharge_docs)} dokumen."
            )

        except Exception as exc:
            failures.append({
                "location_id": location_id,
                "error": str(exc),
            })
            print(
                f"[{index}/{len(locations)}] "
                f"{location_id}: GAGAL - {exc}"
            )

        if index < len(locations):
            time.sleep(float(cfg["request_interval_seconds"]))

    print("\nRingkasan ingestion:")
    print(f"Operasi upsert api_weather   : {weather_total:,}")
    print(f"Operasi upsert api_discharge : {discharge_total:,}")
    print(f"Lokasi berhasil              : {len(locations) - len(failures)}")
    print(f"Lokasi gagal                 : {len(failures)}")

    print("\nCollection API:")
    for name in ("api_weather", "api_discharge"):
        collection = db[name]
        total = collection.count_documents({})
        recent = collection.count_documents({
            "record_period": "recent"
        })
        forecast = collection.count_documents({
            "record_period": "forecast"
        })

        print(f"{name}: {total:,}")
        print(f"  recent   : {recent:,}")
        print(f"  forecast : {forecast:,}")

    print("\nCollection historis:")
    print(
        f"raw_weather   : "
        f"{db['raw_weather'].count_documents({}):,}"
    )
    print(
        f"raw_discharge : "
        f"{db['raw_discharge'].count_documents({}):,}"
    )

    status = "success"
    if failures:
        status = (
            "failed"
            if len(failures) == len(locations)
            else "partial"
        )

    db["pipeline_runs"].insert_one({
        "task": "ingest_forecast",
        "started_at": fetched_at,
        "finished_at": utcnow(),
        "status": status,
        "weather_rows": weather_total,
        "discharge_rows": discharge_total,
        "failures": failures,
    })

    if failures:
        for item in failures:
            print(f"- {item['location_id']}: {item['error']}")

        raise SystemExit(
            "Ingestion tidak sepenuhnya berhasil; "
            "periksa error di atas."
        )

    print("HASIL: INGESTION API BERHASIL")


if __name__ == "__main__":
    main()
