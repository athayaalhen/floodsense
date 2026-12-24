"""Dashboard FloodSense. Jalankan: streamlit run src/dashboard/app.py"""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

from src.dashboard import data
from src.db.mongo import get_db

LEVEL = {0: ("AMAN", "#1b9e4b", "#d8f5e2"), 1: ("WASPADA", "#e0a100", "#fff0bd"), 2: ("SIAGA", "#d62f2f", "#ffdada")}
PAGES = ["Dashboard", "Monitoring Risiko", "Monitoring Model", "Kesehatan Pipeline"]
CSS = """<style>
[data-testid=stSidebar]{background:linear-gradient(180deg,#0b3d91,#08285f)}
[data-testid=stSidebar] p,[data-testid=stSidebar] label,[data-testid=stSidebar] h2{color:#fff}
[data-testid=stSidebar] button p{color:#0b3d91}
.block-container{padding-top:3rem}
.card{border-radius:14px;padding:14px 18px;border:1px solid #dbe6f7;background:#e8f1ff;color:#10214b}
.card.red{background:#ffecec;border-color:#f6cccc}.card b{font-size:1.7rem;display:block}
.pill{float:right;background:#e3ecfb;border-radius:20px;padding:6px 14px;font-size:.85rem;color:#10214b}
table.s{width:100%;font-size:.85rem;border-collapse:collapse;color:#10214b}table.s td,table.s th{padding:6px;border-bottom:1px solid #e3e9f3;text-align:left}
.tag{border-radius:10px;padding:2px 10px;font-weight:700;font-size:.75rem}
</style>"""


@st.cache_resource
def database():
    return get_db()


def card(col, title, value, note, red=False):
    col.markdown(f'<div class="card{" red" if red else ""}">{title}<b>{value}</b><small>{note}</small></div>', unsafe_allow_html=True)


def series(db, locs, days):
    """Rentang tanggal kalender (bukan N dokumen terakhir), agar data 2025 tidak tersambung ke 2026."""
    last = db["features"].find_one({"location_id": {"$in": locs}}, sort=[("date", -1)])
    if not last:
        return pd.DataFrame()
    docs = db["features"].find({"location_id": {"$in": locs}, "date": {"$gt": last["date"] - timedelta(days=days)}},
                               {"_id": 0, "location_id": 1, "date": 1, "q": 1, "rain_1d": 1})
    return pd.DataFrame(list(docs)).sort_values("date")


def risk_map(frame):
    rows = []
    for r in frame.to_dict("records"):
        level = r.get("current_level")
        hexa = LEVEL[int(level)][1] if pd.notna(level) else "#8a8f99"
        rgb = [int(hexa[i:i + 2], 16) for i in (1, 3, 5)]
        rows.append({"name": r["name"], "lat": r["latitude"], "lon": r["longitude"], "c": rgb, "h": rgb + [60],
                     "s": 11000 if r.get("alert") == True else 6500,
                     "info": f"{LEVEL[int(level)][0] if pd.notna(level) else 'Tidak tersedia'}" + (" | berpotensi naik" if r.get("alert") == True else "")})
    dots = lambda colour, radius: pdk.Layer("ScatterplotLayer", rows, get_position="[lon, lat]", get_fill_color=colour,
                                            get_radius=radius, pickable=True)
    text = pdk.Layer("TextLayer", rows, get_position="[lon, lat]", get_text="name", get_size=12,
                     get_color=[16, 33, 75], get_pixel_offset=[0, -16])
    st.pydeck_chart(pdk.Deck([dots("h", "s"), dots("c", 2800), text], map_style="light", tooltip={"text": "{name}\n{info}"},
                             initial_view_state=pdk.ViewState(latitude=-7.75, longitude=112.6, zoom=7.1)), height=330)
    st.caption("Hijau AMAN · Kuning WASPADA · Merah SIAGA · Abu tidak tersedia. Lingkaran besar = ada peringatan "
               "kenaikan (ukuran bukan radius banjir).")


def trend(hist, row, days):
    st.subheader(f"Tren curah hujan dan debit: {row['name']}")
    one = hist[hist["location_id"] == row["location_id"]] if not hist.empty else hist
    if one.empty:
        st.info("Belum ada data tren.")
        return
    base = alt.Chart(one).encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%d %b")))
    rain = base.mark_area(opacity=.3, color="#1769e0", line=True, point=True).encode(y=alt.Y("rain_1d:Q", title="Hujan (mm/hari)"))
    q = base.mark_line(color="#f08a00", point=True).encode(y=alt.Y("q:Q", title="Debit (m³/s)"))
    layers = [q]
    if pd.notna(row.get("threshold_siaga")):
        layers.append(alt.Chart(pd.DataFrame({"q": [row["threshold_siaga"]]})).mark_rule(color="#d62f2f", strokeDash=[6, 4]).encode(y="q:Q"))
    st.altair_chart(alt.layer(rain, alt.layer(*layers)).resolve_scale(y="independent").properties(height=250), width="stretch")
    st.caption(f"Biru = hujan, jingga = debit, garis merah = ambang siaga. Tersedia {len(one)} dari {days} hari.")


def status_table(frame):
    body = ""
    for r in frame.to_dict("records"):
        level = r.get("current_level")
        name, fg, bg = LEVEL[int(level)] if pd.notna(level) else ("N/A", "#555", "#eee")
        alert = r.get("alert")
        note = "Tidak tersedia" if alert is None or pd.isna(alert) else "⚠️ Berpotensi naik" if alert else "Tidak ada"
        q = f"{r['q']:.1f}" if pd.notna(r.get("q")) else "-"
        body += f'<tr><td>{r["name"]}</td><td>{q}</td><td>{note}</td><td><span class="tag" style="color:{fg};background:{bg}">{name}</span></td></tr>'
    st.subheader("Status per lokasi")
    st.markdown(f'<table class="s"><tr><th>Lokasi</th><th>Debit m³/s</th><th>Peringatan naik</th><th>Kondisi</th></tr>{body}</table>', unsafe_allow_html=True)


def model_panel(db, full=False):
    metrics, source = data.model_metrics(db)
    st.subheader("Ringkasan model (LightGBM)")
    if not metrics:
        st.info("Metrik belum ada.")
        return
    m = metrics["models"]["lightgbm"]
    cols = st.columns(4) if full else [*st.columns(2), *st.columns(2)]
    for col, (label, value) in zip(cols, [("F1 Macro", m["f1_macro"]), ("Recall SIAGA", m["per_class"]["SIAGA"]["recall"]),
                                                   ("Precision naik", m["escalation"]["precision"]), ("Recall naik", m["escalation"]["recall"])]):
        card(col, label, f"{value:.2f}", "uji 2023–2025")
    if full:
        st.dataframe(pd.DataFrame([{"Model": n, "F1 Macro": r["f1_macro"], "Precision naik": r["escalation"]["precision"],
                                    "Recall naik": r["escalation"]["recall"]} for n, r in metrics["models"].items()]).round(3),
                     hide_index=True, width="stretch")
        st.caption(f"Sumber: {source}. Persistence unggul di F1 Macro tetapi tidak pernah mendeteksi kenaikan. "
                   "Label berasal dari persentil debit, bukan catatan banjir.")


def pipeline_panel(db, full=False):
    st.subheader("Kesehatan pipeline")
    runs = list(db["pipeline_runs"].find({}, {"_id": 0}).sort("started_at", -1).limit(60))
    for col, (task, label) in zip(st.columns(3), [("ingest", "Ingest"), ("etl", "ETL"), ("predict", "Predict")]):
        run = next((r for r in runs if task in str(r.get("task", ""))), None)
        status = run.get("status", "-") if run else "belum ada"
        card(col, label, "✅" if status == "success" else "⚠️", status, red=status not in ("success", "belum ada"))
    written = [{"waktu": r["started_at"] + timedelta(hours=7), "task": r.get("task"), "record": r["rows_output"]}
               for r in runs if r.get("rows_output") is not None]
    if written:
        st.altair_chart(alt.Chart(pd.DataFrame(written)).mark_bar().encode(
            x=alt.X("yearmonthdatehoursminutes(waktu):O", title="Waktu run (WIB)"), y=alt.Y("record:Q", title="Record ditulis"),
            color="task:N").properties(height=200), width="stretch")
    if full:
        st.dataframe(pd.DataFrame(data.counts(db).items(), columns=["Koleksi", "Record"]), hide_index=True)
        st.dataframe(data.recent_runs(db), hide_index=True, width="stretch")


def content(page, choice, days):
    try:
        db = database()
        run = data.last_run(db)
        total = f"{sum(data.counts(db).values()):,}".replace(",", ".")
        st.markdown(f'<span class="pill">Terakhir diperbarui: {data.wib(run["finished_at"]) if run else "-"} · Total record: {total}</span>', unsafe_allow_html=True)
        st.title("🌊 Flood Early Warning Analytics")
        st.caption("Kondisi debit saat ini dan peringatan kenaikan risiko, Jawa Timur")
        if page == "Monitoring Model":
            return model_panel(db, full=True)
        if page == "Kesehatan Pipeline":
            return pipeline_panel(db, full=True)
        frame, as_of, stale = data.latest_predictions(db)
        if frame.empty:
            return st.info("Belum ada penilaian. Jalankan DAG atau predict.")
        if stale:
            st.error(f"Data kedaluwarsa: debit terakhir {as_of:%d-%m-%Y}.")
        if choice != "Semua lokasi":
            frame = frame[frame["name"] == choice]
        # fokus tren: lokasi dengan debit tertinggi relatif terhadap ambang siaga
        ratio = (frame.get("q") / frame.get("threshold_siaga")).fillna(-1)
        row = frame.loc[ratio.idxmax()]
        hist = series(db, list(frame["location_id"]), days)
        daily = hist.groupby("date")["rain_1d"].mean() if not hist.empty else pd.Series(dtype=float)
        rain = f"{daily.iloc[-1]:.1f} mm" if len(daily) else "-"
        rain_note = f"{daily.iloc[-1] - daily.iloc[-2]:+.1f} mm vs hari sebelumnya" if len(daily) > 1 else "rata-rata lokasi"
        cols = st.columns(4)
        risky = int((frame["current_level"] >= 1).sum())
        card(cols[0], "📍 Lokasi aktif", int(frame["current_level"].notna().sum()), f"dari {len(frame)} lokasi")
        card(cols[1], "⚠️ Waspada / Siaga", risky, f"{int((frame['alert'] == True).sum())} peringatan naik", red=True)
        card(cols[2], "🌧️ Curah hujan terakhir", rain, rain_note)
        card(cols[3], "💧 Debit terakhir", f"{row['q']:.1f} m³/s" if pd.notna(row.get("q")) else "-", row["name"])
        st.caption(f"Debit {as_of:%d-%m-%Y} (UTC, estimasi GloFAS). Peringatan untuk satu hari sesudahnya.")
        left, right = st.columns([3, 2])
        with left:
            st.subheader("Peta risiko")
            risk_map(frame)
            trend(hist, row, days)
        with right:
            status_table(frame)
            st.caption("Alarm sering keliru (precision uji sekitar 0,24).")
            if page == "Dashboard":
                model_panel(db)
                pipeline_panel(db)
    except Exception as exc:
        st.error(f"Gagal menampilkan data ({type(exc).__name__}). Periksa MongoDB dan log dashboard.")
        print(f"dashboard error: {exc!r}", file=sys.stderr)


st.set_page_config(page_title="FloodSense", page_icon="🌊", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)
with st.sidebar:
    st.header("🌊 FloodSense")
    page = st.radio("Menu", PAGES, label_visibility="collapsed")
    choice = st.selectbox("Lokasi", ["Semua lokasi"] + [l["name"] for l in data.load_locations()])
    days = st.selectbox("Rentang tren", [7, 14, 30], index=1, format_func=lambda d: f"{d} hari terakhir")
    every = st.selectbox("Auto-refresh", [30, 60, 300], index=1, format_func=lambda s: f"{s} detik")
    st.button("🔄 Refresh manual")
    st.caption("Micro-batch setiap 1 jam")
st.fragment(run_every=every)(content)(page, choice, days)
