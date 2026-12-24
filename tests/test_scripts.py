"""Tes skrip CLI: import_to_mongo.py dan verify_counts.py (dipanggil seperti dari terminal)."""
import importlib.util
import sys

import pandas as pd
import pytest

from src.common.config import ROOT
from src.db.mongo import get_db
from tests.helpers import make_discharge, make_weather


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_impor_lalu_verifikasi_jumlah(tmp_path, monkeypatch, capsys):
    w = pd.concat([make_weather("a", days=2), make_weather("b", days=2)], ignore_index=True)
    d = pd.concat([make_discharge("a", days=2), make_discharge("b", days=2)], ignore_index=True)
    wp, dp = tmp_path / "w.parquet", tmp_path / "d.parquet"
    w.to_parquet(wp, index=False); d.to_parquet(dp, index=False)
    db = get_db(); db["raw_weather"].drop(); db["raw_discharge"].drop()

    monkeypatch.setattr(sys, "argv", ["import_to_mongo.py", "--weather", str(wp), "--discharge", str(dp), "--batch-size", "40"])
    _load("import_to_mongo").main()
    assert db["raw_weather"].count_documents({}) == 96 and db["raw_discharge"].count_documents({}) == 4

    verify = _load("verify_counts")
    monkeypatch.setattr(sys, "argv", ["verify_counts.py", "--expect-weather", "96", "--expect-discharge", "4"])
    with pytest.raises(SystemExit) as e:                      # 96 baris < 1 juta -> harus GAGAL (syarat volume)
        verify.main()
    assert e.value.code == 1 and "TIDAK SESUAI" in capsys.readouterr().out
