
"""Validate actual Parquet before importing; no writes."""

import pandas as pd
from src.common.config import load_settings, load_locations, path_of


def main():
    cfg = load_settings()
    ids = {r["location_id"] for r in load_locations()}

    datasets = [
        (
            "weather",
            "timestamp",
            [
                "precipitation",
                "temperature_2m",
                "relative_humidity_2m",
                "wind_speed_10m",
                "pressure_msl",
            ],
            "h",
        ),
        (
            "discharge",
            "date",
            ["river_discharge"],
            "D",
        ),
    ]

    for kind, time, cols, freq in datasets:
        print(f"\n=== VALIDATING {kind.upper()} ===")

        d = pd.read_parquet(
            path_of(cfg["data"][f"raw_{kind}_parquet"])
        )

        # Validate schema
        required = {"location_id", time, *cols}
        assert required <= set(d.columns), (
            f"{kind}: schema mismatch"
        )

        # Validate locations
        assert set(d["location_id"]) == ids, (
            f"{kind}: location mismatch"
        )

        # Normalize timezone and timestamp precision
        d[time] = pd.to_datetime(
            d[time], utc=True
        ).astype("datetime64[ns, UTC]")

        # Validate keys
        assert not d[time].isna().any(), (
            f"{kind}: invalid timestamp"
        )

        assert not d.duplicated(
            ["location_id", time]
        ).any(), f"{kind}: duplicate keys"

        # Generate expected time grid
        expected = pd.date_range(
            cfg["data"]["start_date"],
            pd.Timestamp(cfg["data"]["end_date"])
            + pd.Timedelta(days=1),
            freq=freq,
            inclusive="left",
            tz="UTC",
        ).astype("datetime64[ns, UTC]")

        # Validate time grid per location
        for loc, g in d.groupby("location_id"):
            actual = pd.DatetimeIndex(
                g[time]
            ).sort_values()

            missing = expected.difference(actual)
            extra = actual.difference(expected)

            assert actual.equals(expected), (
                f"{kind}: time grid mismatch {loc}; "
                f"expected={len(expected)}, "
                f"actual={len(actual)}, "
                f"missing={len(missing)}, "
                f"extra={len(extra)}, "
                f"missing_sample={list(missing[:5])}, "
                f"extra_sample={list(extra[:5])}"
            )

            print(f"[OK] {loc}: {len(actual):,} records")

        print(f"Total records: {len(d):,}")
        print("Null values:", d[cols].isna().sum().to_dict())
        print("Duplicate keys: 0")

    print("\nDataset keys and time grid OK")


if __name__ == "__main__":
    main()
