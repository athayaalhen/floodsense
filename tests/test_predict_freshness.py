from datetime import date, timedelta
import mongomock
from src.modeling.predict import _yesterday_rows, _utc_midnight
from src.processing.features import FEATURE_COLUMNS


def test_expired_and_invalid_q_excluded():
    db = mongomock.MongoClient().test
    today = date(2026, 12, 22)
    def row(loc, age, value):
        return dict(location_id=loc, date=_utc_midnight(today-timedelta(days=age)),
                    use_for_model=True, **{c: value for c in FEATURE_COLUMNS})
    db.features.insert_many([row('a', 1, 1.), row('b', 2, 1.), row('c', 1, float('inf'))])
    day, docs = _yesterday_rows(db, ['a','b','c'], today)
    assert day == today-timedelta(days=1)
    assert [d['location_id'] for d in docs] == ['a']   # b kedaluwarsa, c debit tidak valid
