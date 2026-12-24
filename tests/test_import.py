import pandas as pd

from src.db.mongo import get_db
from src.ingestion.import_parquet import import_all
from tests.helpers import make_discharge, make_weather


def test_impor_idempoten_dan_kolom_debit(tmp_path):
    w = pd.concat([make_weather("a", days=3), make_weather("b", days=3)], ignore_index=True)
    d = pd.concat([make_discharge("a", days=3), make_discharge("b", days=3)], ignore_index=True)
    wp, dp = tmp_path / "w.parquet", tmp_path / "d.parquet"
    w.to_parquet(wp, index=False); d.to_parquet(dp, index=False)
    db = get_db()
    db["raw_weather"].drop(); db["raw_discharge"].drop()

    r1 = import_all(db, wp, dp, batch_size=50, log=lambda *_: None)
    assert db["raw_weather"].count_documents({}) == 2 * 3 * 24 and db["raw_discharge"].count_documents({}) == 6
    assert r1[0]["baris_baru_masuk"] == 144

    r2 = import_all(db, wp, dp, batch_size=50, log=lambda *_: None)     # impor ulang: tidak menggandakan
    assert db["raw_weather"].count_documents({}) == 144 and r2[0]["baris_baru_masuk"] == 0

    doc = db["raw_discharge"].find_one({"location_id": "a"})
    assert "timestamp" in doc and doc["data_type"] == "historical"      # 'date' disimpan sebagai 'timestamp'
