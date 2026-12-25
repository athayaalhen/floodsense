"""Komponen tampilan: peta, tabel, dan grafik."""
import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

LEVELS = {0: ("AMAN", "🟢", "green", [46, 125, 50]), 1: ("WASPADA", "🟡", "yellow", [240, 180, 0]),
          2: ("SIAGA", "🔴", "red", [198, 40, 40])}
MISSING = ("Tidak tersedia", "⚪", "gray", [150, 156, 166])


def level(value):
    return MISSING if value is None or pd.isna(value) else LEVELS[int(value)]


def level_text(value):
    name, icon = level(value)[:2]
    return f"{icon} {name}"


def risk_table(frame, changes):
    """Tabel tampilan, diurutkan: kondisi tertinggi, ada peringatan, lalu paling dekat ambang SIAGA."""
    rows = []
    for r in frame.to_dict("records"):
        q, siaga, change = r.get("q"), r.get("threshold_siaga"), changes.get(r["location_id"])
        progress = q / siaga * 100 if pd.notna(q) and pd.notna(siaga) and siaga else None
        current = r.get("current_level")
        rows.append({
            "_key": (current if pd.notna(current) else -1, r.get("alert") == True, progress or 0),
            "Lokasi": r["name"], "Kondisi Sekarang": level_text(current),
            "Prediksi Besok": level_text(r.get("alert_level")),
            "Peringatan": "⚠️ Berpotensi naik" if r.get("alert") == True else "Tidak ada" if r.get("alert") == False else "Tidak tersedia",
            "Debit Sungai": q, "Progres SIAGA": progress,
            "Tren": None if change is None else "↗ Naik" if change > 0 else "↘ Turun" if change < 0 else "→ Tetap",
        })
    rows.sort(key=lambda x: x.pop("_key"), reverse=True)
    return pd.DataFrame(rows)


def show_table(table):
    top = table["Progres SIAGA"].max()
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "Prediksi Besok": st.column_config.TextColumn(help="Perkiraan untuk satu hari setelah tanggal data."),
        "Debit Sungai": st.column_config.NumberColumn("Debit Sungai (m³/s)", format="%.2f"),
        "Progres SIAGA": st.column_config.ProgressColumn(
            "Progres ke Ambang SIAGA", format="%.0f%%", min_value=0,
            max_value=float(max(100, top)) if pd.notna(top) else 100.0,
            help="Debit dibanding ambang SIAGA. Bukan peluang banjir."),
    })


def risk_map(frame):
    st.markdown("🟢 AMAN　🟡 WASPADA　🔴 SIAGA　⚪ Data tidak tersedia　⭕ Cincin cyan: peringatan kenaikan")
    points = []
    for r in frame.to_dict("records"):
        name, _, _, colour = level(r.get("current_level"))
        alert = r.get("alert") == True
        risky = alert or name in ("WASPADA", "SIAGA")
        points.append({"name": r["name"], "lat": r["latitude"], "lon": r["longitude"], "colour": colour,
                       "alert": alert, "label": r["name"] if risky else "",
                       "info": name + (" · peringatan kenaikan" if alert else "")})
    position = "[lon, lat]"
    layers = [
        pdk.Layer("ScatterplotLayer", points, get_position=position, get_fill_color="colour", get_radius=3500,
                  radius_min_pixels=10, radius_max_pixels=18, stroked=True, get_line_color=[255, 255, 255],
                  line_width_min_pixels=2, pickable=True),
        pdk.Layer("ScatterplotLayer", [p for p in points if p["alert"]], get_position=position, filled=False,
                  stroked=True, get_line_color=[34, 195, 221], get_radius=6500, radius_min_pixels=18,
                  radius_max_pixels=28, line_width_min_pixels=3),
        pdk.Layer("TextLayer", [p for p in points if p["label"]], get_position=position, get_text="label",
                  get_size=14, get_color=[234, 244, 250], get_pixel_offset=[0, -30]),
    ]
    view = pdk.ViewState(latitude=-7.65, longitude=112.8, zoom=7.2)
    st.pydeck_chart(pdk.Deck(layers, initial_view_state=view, map_style="dark", tooltip={"text": "{name}\n{info}"}),
                    height=460)


def gradient(bottom, top):
    stops = [alt.GradientStop(color=bottom, offset=0), alt.GradientStop(color=top, offset=1)]
    return alt.Gradient(gradient="linear", stops=stops, x1=1, x2=1, y1=1, y2=0)


def trend_charts(history, waspada, siaga):
    """Dua grafik bertumpuk dengan sumbu waktu yang sama."""
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%d %b"))
    base = alt.Chart(history).encode(x=x)
    rain = base.mark_bar(color=gradient("#1264A3", "#A5E8F2")).encode(
        y=alt.Y("rain_1d:Q", title="Curah hujan (mm)"),
        tooltip=[alt.Tooltip("date:T", title="Tanggal"), alt.Tooltip("rain_1d:Q", title="Hujan (mm)", format=".1f")],
    ).properties(height=170, title="Curah hujan harian")
    layers = [base.mark_area(color=gradient("#1264A300", "#22C3DD80"), line={"color": "#22C3DD"}, point={"color": "#A5E8F2"}).encode(
        y=alt.Y("q:Q", title="Debit (m³/s)"),
        tooltip=[alt.Tooltip("date:T", title="Tanggal"), alt.Tooltip("q:Q", title="Debit (m³/s)", format=".2f")])]
    lines = [{"Ambang": n, "nilai": v} for n, v in (("WASPADA", waspada), ("SIAGA", siaga)) if pd.notna(v)]
    if lines:
        layers.append(alt.Chart(pd.DataFrame(lines)).mark_rule(strokeDash=[6, 4], strokeWidth=2).encode(
            y="nilai:Q", color=alt.Color("Ambang:N", scale=alt.Scale(domain=["WASPADA", "SIAGA"], range=["#ffd23f", "#ff5a5f"]),
                                         legend=alt.Legend(orient="top"))))
    discharge = alt.layer(*layers).properties(height=250, title="Debit sungai")
    st.altair_chart(alt.vconcat(rain, discharge).resolve_scale(x="shared"), width="stretch")
