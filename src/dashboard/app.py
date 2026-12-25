"""Dashboard FloodSense. Jalankan: streamlit run src/dashboard/app.py (hanya membaca MongoDB)."""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd
import streamlit as st

from src.common.config import load_locations, load_settings
from src.dashboard import components as ui
from src.dashboard import data, theme
from src.db.mongo import get_db, utcnow

STAGES = [("Ambil Data", "ingest_forecast", ("weather_rows", "discharge_rows")),
          ("Olah Data", "etl_recent", ("feature_rows_upserted",)),
          ("Prediksi Risiko", "predict", ("rows_output",))]
# status proses memakai biru/abu: hijau, kuning, merah khusus tingkat risiko
STATUS = {"success": ("Berhasil", "blue"), "partial": ("Sebagian", "gray"), "failed": ("Gagal", "gray")}


@st.cache_resource
def database():
    return get_db()


def number(value, fmt="{:.2f}"):
    return "-" if value is None or pd.isna(value) else fmt.format(value)


def guide():
    with st.expander("Cara Membaca Dashboard Ini"):
        st.markdown(
            "- 🟢 **AMAN**: debit sungai di bawah ambang waspada lokasi tersebut.\n"
            "- 🟡 **WASPADA**: debit termasuk tinggi dibanding riwayat lokasi itu.\n"
            "- 🔴 **SIAGA**: debit termasuk sangat tinggi dibanding riwayat lokasi itu.\n"
            "- ⚠️ **Peringatan peningkatan risiko**: kondisi hari berikutnya diperkirakan naik satu tingkat atau lebih. "
            "Peringatan bisa keliru dan tidak semua kenaikan terdeteksi.\n"
            "- **Sumber data**: Open-Meteo dan model debit GloFAS. Debit adalah perkiraan, bukan pengukuran sensor sungai. "
            "Ikuti informasi resmi BPBD untuk tindakan keselamatan.")


def predictions(db):
    """Kembalikan (frame, as_of) atau None setelah menampilkan keadaan kosong."""
    frame, as_of, stale = data.latest_predictions(db)
    if frame.empty:
        st.info("Belum ada penilaian. Prediksi akan tampil setelah proses data selesai dijalankan.")
        return None
    st.caption(f"Data debit {as_of:%d-%m-%Y} (UTC). Prediksi untuk {as_of + timedelta(days=1):%d-%m-%Y}.")
    if stale:
        st.info(f"Pembaruan terakhir memakai debit {as_of:%d-%m-%Y}")
    return frame, as_of


def page_summary(db):
    result = predictions(db)
    if result is None:
        return
    frame, as_of = result
    levels = frame["current_level"]
    siaga, waspada, aman = int((levels == 2).sum()), int((levels == 1).sum()), int((levels == 0).sum())
    alerts, missing = int((frame["alert"] == True).sum()), int(levels.isna().sum())
    text = f"Dari **{len(frame)} lokasi**: {siaga} SIAGA, {waspada} WASPADA, dan {aman} AMAN."
    text += f" **{alerts} lokasi** berpotensi naik." if alerts else " Tidak ada peringatan kenaikan."
    if missing:
        text += f" {missing} lokasi belum memiliki data."
    with st.container(border=True, key="glass_summary"):
        st.markdown(f"{'🔴' if siaga else '🟡' if waspada else '⚪' if missing else '🟢'} {text}")

    run = data.last_run(db)
    updated = data.wib(run["finished_at"]) if run else "-"
    cards = [("Lokasi SIAGA", siaga, "red", "Perlu perhatian", "Tidak ada"),
             ("Lokasi WASPADA", waspada, "yellow", "Pantau", "Tidak ada"),
             ("Peringatan Peningkatan Risiko", alerts, "blue", "Berpotensi naik", "Tidak ada")]
    columns = st.columns([1, 1, 1.2, 1.3])
    for i, (column, (label, value, colour, active, idle)) in enumerate(zip(columns, cards)):
        with column.container(border=True, height="stretch", key=f"glass_card_{i}"):
            theme.dot(colour if value else "gray")
            st.metric(label, value)
            st.badge(active if value else idle, color=colour if value else "gray")
    with columns[3].container(border=True, height="stretch", key="glass_card_time"):
        theme.dot("blue" if run else "gray")
        st.metric("Data Terakhir Diperbarui", updated[:5] + updated[10:16] if run else "-")
        st.caption(updated)

    st.subheader("Peta persebaran risiko")
    ui.risk_map(frame)
    st.subheader("Lokasi dengan risiko tertinggi")
    ui.show_table(ui.risk_table(frame, data.discharge_changes(db, as_of)).head(5))

    names = dict(zip(frame["location_id"], frame["name"]))
    chosen = st.selectbox("Lihat detail lokasi", list(names), index=None, format_func=names.get,
                          placeholder="Pilih lokasi", key="summary_location")
    if chosen:
        row = frame[frame["location_id"] == chosen].iloc[0]
        with st.container(border=True, key="glass_detail"):
            st.markdown(f"**{row['name']}**")
            a, b, c = st.columns(3)
            a.metric("Kondisi Sekarang", ui.level_text(row.get("current_level")))
            b.metric("Prediksi Besok", ui.level_text(row.get("alert_level")))
            c.metric("Debit Sungai", number(row.get("q"), "{:.2f} m³/s"))
            st.caption("Grafik riwayat tersedia di halaman Monitoring Lokasi.")
    guide()


def page_monitoring(db):
    locations = {l["location_id"]: l["name"] for l in load_locations()}
    a, b = st.columns([2, 1])
    loc = a.selectbox("Lokasi sungai", list(locations), format_func=locations.get, key="monitor_location")
    days = b.selectbox("Rentang waktu", [7, 14, 30], index=1, format_func=lambda d: f"{d} hari terakhir", key="monitor_days")
    result = predictions(db)
    row, hist = {}, data.history(db, loc, days)
    if result:
        frame, as_of = result
        row = frame[frame["location_id"] == loc].iloc[0].to_dict()
        if pd.isna(row.get("current_level")):
            st.info("Prediksi untuk lokasi ini belum tersedia.")

    rain, rain_date = None, None
    if not hist.empty:
        valid = hist.dropna(subset=["rain_1d"]) if "rain_1d" in hist else hist.iloc[0:0]
        if len(valid):
            rain, rain_date = valid.iloc[-1]["rain_1d"], valid.iloc[-1]["date"]
    with st.container(border=True, key="glass_monitor"):
        items = [("Kondisi Sekarang", ui.level_text(row.get("current_level"))),
                 ("Prediksi Besok", ui.level_text(row.get("alert_level"))),
                 ("Debit Terbaru", number(row.get("q"), "{:.2f} m³/s")),
                 ("Curah Hujan Terbaru", number(rain, "{:.1f} mm")),
                 ("Ambang WASPADA", number(row.get("threshold_waspada"), "{:.2f} m³/s")),
                 ("Ambang SIAGA", number(row.get("threshold_siaga"), "{:.2f} m³/s"))]
        st.html('<div class="fs-grid">' + "".join(
            f'<div class="fs-item"><small>{label}</small><strong>{value}</strong></div>' for label, value in items) + "</div>")
        if rain_date is not None:
            st.caption(f"Curah hujan tanggal {rain_date:%d-%m-%Y}.")
        if row.get("alert") == True:
            st.info("⚠️ Peringatan: risiko di lokasi ini berpotensi meningkat.")

    if len(hist) < 2 or not {"q", "rain_1d"} <= set(hist.columns):
        st.info("Data historis belum mencukupi untuk menampilkan grafik.")
    else:
        with st.container(key="glass_chart"):
            ui.trend_charts(hist, row.get("threshold_waspada"), row.get("threshold_siaga"))
            if len(hist) < days:
                st.caption(f"Baru tersedia {len(hist)} dari {days} hari.")
    if result:
        st.subheader("Semua lokasi")
        ui.show_table(ui.risk_table(frame, data.discharge_changes(db, as_of)))
    guide()


def page_evaluation(db):
    metrics, source = data.model_metrics(db)
    model = ((metrics or {}).get("models") or {}).get("lightgbm")
    if not model:
        st.info("Hasil evaluasi model belum tersedia.")
        return
    split = metrics.get("split", {})
    st.html('<div class="fs-model">Model peringatan kenaikan: LightGBM</div>')
    st.caption(f"Sumber: {source}. Data latih sampai {split.get('train_end', '-')}, diuji pada periode sesudahnya "
               f"({metrics.get('test_rows', '-')} baris).")
    with st.container(border=True, key="glass_scores"):
        a, b, c = st.columns(3)
        a.metric("Precision (Macro)", number(model.get("precision_macro"), "{:.3f}"))
        b.metric("Recall (Macro)", number(model.get("recall_macro"), "{:.3f}"))
        c.metric("F1 Macro", number(model.get("f1_macro"), "{:.3f}"))
    st.caption("Precision: seberapa sering tebakan model benar. Recall: seberapa banyak kejadian yang berhasil ditemukan. "
               "F1 menggabungkan keduanya. Macro berarti tiap kelas dihitung sama penting. Nilai 1 adalah sempurna.")

    esc = model.get("escalation") or {}
    siaga = (model.get("per_class") or {}).get("SIAGA") or {}
    st.subheader("Kemampuan mendeteksi kenaikan risiko")
    with st.container(border=True, key="glass_escalation"):
        a, b, c, d = st.columns(4)
        a.metric("Precision Kenaikan", number(esc.get("precision"), "{:.1%}"))
        b.metric("Recall Kenaikan", number(esc.get("recall"), "{:.1%}"))
        c.metric("Recall SIAGA", number(siaga.get("recall"), "{:.1%}"))
        d.metric("Precision SIAGA", number(siaga.get("precision"), "{:.1%}"))
    if esc:
        st.info(f"Dari {esc.get('alarm_total', '-')} peringatan kenaikan, {esc.get('alarm_benar', '-')} benar. "
                f"Ada {esc.get('hari_kenaikan', '-')} kejadian kenaikan pada data uji. Angka kenaikan mencakup semua "
                "kenaikan tingkat, sedangkan angka SIAGA mengukur pengenalan kelas SIAGA secara umum.")

    matrix = model.get("confusion_matrix")
    if matrix:
        st.subheader("Confusion Matrix")
        st.dataframe(pd.DataFrame(matrix["matrix"], index=[f"Sebenarnya {l}" for l in matrix["labels"]],
                                  columns=[f"Diprediksi {l}" for l in matrix["labels"]]), width="stretch")
        st.caption("Angka pada diagonal adalah tebakan yang benar.")

    st.subheader("Perbandingan dengan baseline dan model lain")
    names = {"majority": "Baseline: kelas terbanyak", "persistence": "Baseline: persistence",
             "logistic_regression": "Logistic Regression", "decision_tree": "Decision Tree",
             "random_forest": "Random Forest", "xgboost": "XGBoost", "lightgbm": "LightGBM"}
    st.dataframe(pd.DataFrame([{
        "Model": names.get(k, k), "F1 Macro": v.get("f1_macro"), "Precision": v.get("precision_macro"),
        "Recall": v.get("recall_macro"), "F1 Kenaikan": (v.get("escalation") or {}).get("f1"),
    } for k, v in metrics["models"].items()]), hide_index=True, width="stretch",
        column_config={c: st.column_config.NumberColumn(format="%.3f") for c in ("F1 Macro", "Precision", "Recall", "F1 Kenaikan")})
    st.caption("Persistence menganggap kondisi besok sama dengan hari ini, sehingga tidak pernah memberi peringatan "
               "kenaikan walaupun skor umumnya tinggi. Karena itu peringatan memakai LightGBM.")


def records(run, fields):
    values = [run[f] for f in fields if run.get(f) is not None]
    return sum(values) if values else None


def page_pipeline(db):
    st.markdown("**Ambil Data → Olah Data → Prediksi Risiko**")
    history = {task: data.task_runs(db, task) for _, task, _ in STAGES}
    if not any(history.values()):
        st.info("Pipeline belum pernah berjalan.")
    for column, (title, task, fields) in zip(st.columns(3), STAGES):
        run = history[task][0] if history[task] else {}
        label, colour = STATUS.get(run.get("status"), ("Belum ada", "gray"))
        with column.container(border=True, height="stretch", key=f"glass_card_{task}"):
            theme.dot("blue" if run.get("status") == "success" else "gray")
            st.markdown(f"**{title}**")
            st.badge(label, color=colour)
            count = records(run, fields)
            st.metric("Record pada run terakhir", "-" if count is None else f"{count:,}".replace(",", "."))
            st.caption(f"Terakhir: {data.wib(run.get('finished_at'))}")

    st.subheader("Riwayat run")
    for tab, (_, task, fields) in zip(st.tabs([s[0] for s in STAGES]), STAGES):
        with tab:
            if not history[task]:
                st.info("Belum ada riwayat.")
                continue
            st.dataframe(pd.DataFrame([{
                "Mulai": data.wib(r.get("started_at")), "Selesai": data.wib(r.get("finished_at")),
                "Status": STATUS.get(r.get("status"), (r.get("status"),))[0], "Record": records(r, fields),
            } for r in history[task]]), hide_index=True, width="stretch")

    st.subheader("Total record per koleksi")
    totals = data.counts(db)
    st.metric("Total record", f"{sum(totals.values()):,}".replace(",", "."))
    st.dataframe(pd.DataFrame(totals.items(), columns=["Koleksi", "Record"]), hide_index=True, width="stretch")
    latest = db["features"].find_one(sort=[("date", -1)])
    st.caption(f"Tanggal data olahan terbaru: {latest['date']:%d-%m-%Y}." if latest else "Data olahan belum tersedia.")


def page_about(db):
    cfg = load_settings()["data"]
    st.subheader("Sumber data")
    st.markdown("- **Cuaca**: Open-Meteo (data historis untuk pelatihan, API prakiraan untuk operasional).\n"
                "- **Debit sungai**: Open-Meteo Flood API berbasis model GloFAS.\n\n"
                "Debit **bukan pengukuran langsung sensor sungai**, melainkan estimasi model.")
    st.subheader("Cakupan dan periode")
    locations = pd.DataFrame(load_locations())
    st.markdown(f"{len(locations)} lokasi di Jawa Timur. Data historis {cfg['start_date']} sampai {cfg['end_date']}, "
                "ditambah data terbaru dari proses berkala.")
    locations["river_basin"] = locations["river_basin"].str.replace(" (kandidat)", "", regex=False)
    st.dataframe(locations[["name", "river_basin"]].rename(columns={"name": "Lokasi", "river_basin": "Sungai / DAS"}),
                 hide_index=True, width="stretch")
    st.subheader("Proses pengolahan")
    st.markdown("Data cuaca per jam dibersihkan dan diringkas menjadi harian, digabung dengan debit, lalu dibuat "
                "ciri seperti debit beberapa hari sebelumnya dan akumulasi hujan. Kondisi sekarang ditentukan dari "
                "ambang debit; model LightGBM memperkirakan tingkat hari berikutnya.")
    st.subheader("Penentuan tingkat risiko")
    st.markdown("Ambang dihitung per lokasi dari riwayat debit pada data latih.\n\n"
                "- **AMAN**: di bawah persentil ke-75.\n- **WASPADA**: mulai persentil ke-75.\n"
                "- **SIAGA**: mulai persentil ke-90.")
    st.subheader("Keterbatasan")
    st.markdown("- Tingkat risiko menggambarkan debit yang tinggi, bukan kepastian terjadi banjir.\n"
                "- Model tidak divalidasi dengan catatan kejadian banjir.\n"
                "- Peringatan sering keliru dan sebagian kenaikan terlewat (lihat Evaluasi Model).\n"
                "- Sebagian lokasi berdekatan sehingga datanya sangat mirip.\n"
                "- Sistem tidak menggantikan peringatan resmi BMKG atau BPBD.")


def render(title, body, every):
    @st.fragment(run_every=every)
    def content():
        st.subheader(title)
        st.caption(f"Data dimuat: {data.wib(utcnow())}")
        try:
            body(database())
        except Exception as exc:
            st.info("Data belum dapat ditampilkan. Periksa koneksi database, lalu muat ulang.")
            print(f"dashboard error: {exc!r}", file=sys.stderr)
    content()


PAGES = [("Ringkasan", "Ringkasan Risiko Banjir Jawa Timur", "ringkasan", ":material/dashboard:", page_summary),
         ("Monitoring Lokasi", "Monitoring Lokasi", "lokasi", ":material/location_on:", page_monitoring),
         ("Evaluasi Model", "Evaluasi Model", "model", ":material/analytics:", page_evaluation),
         ("Pipeline Data", "Pipeline Data", "pipeline", ":material/sync:", page_pipeline),
         ("Tentang Data dan Batasan", "Tentang Data dan Batasan", "tentang", ":material/info:", page_about)]

st.set_page_config(page_title="FloodSense", page_icon="🌊", layout="wide")
theme.apply_style()
with st.sidebar:
    st.markdown("### 🌊 FloodSense")
    nav = st.container(key="nav")
    st.divider()
    every = st.selectbox("Auto-refresh", [30, 60, 300, None], index=1, key="refresh",
                         format_func=lambda s: "Mati" if s is None else f"{s} detik")
    st.button("Muat ulang data", icon=":material/refresh:", width="stretch")
pages = [st.Page(lambda t=title, f=body: render(t, f, every), title=name, url_path=url, icon=icon, default=i == 0)
         for i, (name, title, url, icon, body) in enumerate(PAGES)]
current = st.navigation(pages, position="hidden")
for page in pages:
    nav.page_link(page)
theme.header()   # di luar fragment: animasi tidak diulang saat auto-refresh
current.run()
