"""Pembaca konfigurasi. Semua parameter ada di config/*.yaml, bukan di kode."""
import os
from pathlib import Path

import yaml

# Folder proyek. Di Docker bisa diubah lewat env FLOODSENSE_HOME.
ROOT = Path(os.getenv("FLOODSENSE_HOME", Path(__file__).resolve().parents[2]))


def _read_yaml(name: str) -> dict:
    with open(ROOT / "config" / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_settings() -> dict:
    return _read_yaml("settings.yaml")


def load_thresholds() -> dict:
    return _read_yaml("thresholds.yaml")


def load_locations():
    """Daftar lokasi sebagai list of dict (location_id, name, latitude, longitude, river_basin)."""
    import csv
    with open(ROOT / "config" / "locations_jatim.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["latitude"], r["longitude"] = float(r["latitude"]), float(r["longitude"])
    return rows


def path_of(relative: str) -> Path:
    """Ubah path relatif di settings.yaml menjadi path absolut di bawah ROOT."""
    p = Path(relative)
    return p if p.is_absolute() else ROOT / p
