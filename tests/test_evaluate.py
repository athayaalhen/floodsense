from src.modeling.evaluate import classification_report, escalation_report


def test_metrik_klasifikasi_hitung_tangan():
    y_true = [0, 0, 0, 0, 1, 1, 2, 2]
    y_pred = [0, 0, 0, 1, 1, 0, 2, 1]
    r = classification_report(y_true, y_pred)
    assert r["confusion_matrix"]["matrix"] == [[3, 1, 0], [1, 1, 0], [0, 1, 1]]
    assert abs(r["accuracy"] - 5 / 8) < 1e-9
    assert abs(r["per_class"]["AMAN"]["precision"] - 3 / 4) < 1e-9
    assert abs(r["per_class"]["SIAGA"]["recall"] - 0.5) < 1e-9
    assert abs(r["per_class"]["SIAGA"]["precision"] - 1.0) < 1e-9


def test_persistence_tidak_pernah_mendeteksi_kenaikan():
    now, nxt = [0, 0, 1, 1, 2], [1, 0, 2, 1, 2]
    e = escalation_report(now, nxt, now)                 # persistence: prediksi = kelas hari ini
    assert e["recall"] == 0.0 and e["alarm_total"] == 0 and e["hari_kenaikan"] == 2


def test_deteksi_kenaikan_presisi_recall():
    now, nxt, pred = [0, 0, 0, 1], [1, 0, 0, 2], [1, 1, 0, 2]
    e = escalation_report(now, nxt, pred)
    assert e["alarm_total"] == 3 and e["alarm_benar"] == 2
    assert abs(e["precision"] - 2 / 3) < 1e-9 and e["recall"] == 1.0
