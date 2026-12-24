
from datetime import datetime, timezone
from unittest.mock import patch

import mongomock

from src.db.mongo import bulk_upsert


def test_created_at_preserved_on_upsert():
    db = mongomock.MongoClient()["test_floodsense"]
    collection = db["predictions"]

    collection.create_index(
        [("location_id", 1), ("as_of", 1)],
        unique=True,
    )

    t1 = datetime(2026, 12, 22, 6, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)

    doc = {
        "location_id": "blitar",
        "as_of": datetime(2026, 12, 21),
        "pred_label": "AMAN",
        "created_at": t1,
        "updated_at": t1,
    }

    bulk_upsert(
        collection,
        [doc],
        key_fields=["location_id", "as_of"],
        insert_only_fields=["created_at"],
    )

    first = collection.find_one({"location_id": "blitar"})

    doc["pred_label"] = "SIAGA"
    doc["created_at"] = t2
    doc["updated_at"] = t2

    bulk_upsert(
        collection,
        [doc],
        key_fields=["location_id", "as_of"],
        insert_only_fields=["created_at"],
    )

    second = collection.find_one({"location_id": "blitar"})

    assert collection.count_documents({}) == 1
    assert first["_id"] == second["_id"]
    assert first["created_at"] == second["created_at"]
    assert second["updated_at"] > first["updated_at"]
    assert second["pred_label"] == "SIAGA"


def test_bulk_upsert_backward_compatible():
    db = mongomock.MongoClient()["test_floodsense"]
    collection = db["features"]

    bulk_upsert(
        collection,
        [{"location_id": "blitar", "q": 10.0}],
        key_fields=["location_id"],
    )

    bulk_upsert(
        collection,
        [{"location_id": "blitar", "q": 15.0}],
        key_fields=["location_id"],
    )

    assert collection.count_documents({}) == 1
    assert collection.find_one()["q"] == 15.0


import pytest
from src.modeling import predict


@pytest.mark.parametrize(
    "missing, expected_status, expected_code",
    [
        ([], "success", 0),
        (["genteng"], "partial", 1),
    ],
)
def test_inference_exit_code(
    missing, expected_status, expected_code
):
    db = mongomock.MongoClient()["test_floodsense"]

    result = {
        "as_of": "2026-12-21",
        "target_date": "2026-12-22",
        "locations": 12 - len(missing),
        "missing_locations": missing,
        "upsert_operations": 12 - len(missing),
        "alerts": [],
        "predictions": [],
    }

    with patch.object(predict, "get_db", return_value=db), \
         patch.object(
             predict, "predict_latest", return_value=result
         ):

        exit_code = predict.main()

    run = db["pipeline_runs"].find_one()

    assert exit_code == expected_code
    assert run["status"] == expected_status
    assert run["missing_locations"] == missing
    assert db["pipeline_runs"].count_documents({}) == 1


def test_inference_failure_exit_code():
    db = mongomock.MongoClient()["test_floodsense"]

    with patch.object(predict, "get_db", return_value=db), \
         patch.object(
             predict,
             "predict_latest",
             side_effect=RuntimeError("Simulated inference failure"),
         ):

        exit_code = predict.main()

    run = db["pipeline_runs"].find_one()

    assert exit_code == 1
    assert run["status"] == "failed"
    assert run["error_type"] == "RuntimeError"
    assert db["pipeline_runs"].count_documents({}) == 1

