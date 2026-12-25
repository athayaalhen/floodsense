"""Komponen tampilan: peta, tabel, dan grafik."""
import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

from src.common.constants import level_of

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
    st.html('<div class="fs-legend"><span>🟢 AMAN</span><span>🟡 WASPADA</span><span>🔴 SIAGA</span>'
            '<span>⚪ Data tidak tersedia</span><span><span class="fs-ring"></span> Cincin cyan: peringatan kenaikan</span></div>')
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


def discharge_position(q, waspada, siaga) -> str:
    """Kalimat posisi debit terhadap ambang, dihitung dari data aktual."""
    name = LEVELS[level_of(q, {"waspada": waspada, "siaga": siaga})][0]
    parts = [f"{abs(q - limit):.2f} m³/s {'di bawah' if q < limit else 'di atas' if q > limit else 'tepat pada'} ambang {label}"
             for label, limit in (("WASPADA", waspada), ("SIAGA", siaga))]
    return f"Posisi {LEVELS[level_of(q, {'waspada': waspada, 'siaga': siaga})][1]} **{name}**: {parts[0]}, dan {parts[1]}."


def latest_marker(base, latest, field, fmt, text_format):
    """Titik dan label nilai terbaru."""
    mark = alt.Chart(latest).encode(x="date:T", y=f"{field}:Q")
    point = mark.mark_point(size=190, filled=True, color="#FFFFFF", stroke="#22C3DD", strokeWidth=3, opacity=1)
    label = mark.mark_text(dy=-15, align="right", fontWeight="bold", color="#FFFFFF").encode(
        text=alt.Text(f"{field}:Q", format=fmt))
    return [point, label] if text_format else [label]


def trend_charts(history, waspada, siaga):
    """Dua grafik bertumpuk dengan rentang waktu yang sama, masing-masing dengan penjelasan."""
    dates = [history["date"].min().isoformat(), history["date"].max().isoformat()]
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%d %b"),
              scale=alt.Scale(domain=dates, padding=14))
    base = alt.Chart(history).encode(x=x)

    st.markdown("#### Curah hujan harian")
    st.caption("Jumlah air hujan dalam satu hari (mm). Batang makin tinggi berarti hujan hari itu makin banyak; "
               "bandingkan batang berurutan untuk melihat hujan bertambah atau berkurang.")
    rain_layers = [base.mark_bar(size=14, color=gradient("#22C3DD", "#A5E8F2")).encode(
        y=alt.Y("rain_1d:Q", title="Curah hujan (mm)"),
        tooltip=[alt.Tooltip("date:T", title="Tanggal"), alt.Tooltip("rain_1d:Q", title="Hujan (mm)", format=".1f")])]
    rain_valid = history.dropna(subset=["rain_1d"])
    if len(rain_valid):
        last = rain_valid.tail(1)
        rain_layers.append(alt.Chart(last).mark_bar(size=14, color="#FFFFFF").encode(x="date:T", y="rain_1d:Q"))
        rain_layers += latest_marker(base, last, "rain_1d", ".1f", False)
    st.altair_chart(alt.layer(*rain_layers).properties(height=180), width="stretch")
    if len(rain_valid):
        st.caption(f"Batang putih: data terbaru, {last['date'].iloc[0]:%d-%m-%Y}, {last['rain_1d'].iloc[0]:.1f} mm.")

    st.markdown("#### Debit sungai")
    st.caption("Debit adalah volume air sungai yang mengalir setiap detik (m³/s). Jika garis debit mencapai garis "
               "kuning, kondisinya WASPADA; jika mencapai garis merah, SIAGA.")
    layers = [base.mark_area(color=gradient("#22C3DD10", "#22C3DD80"), line={"color": "#22C3DD"},
                             point={"color": "#A5E8F2"}).encode(
        y=alt.Y("q:Q", title="Debit (m³/s)"),
        tooltip=[alt.Tooltip("date:T", title="Tanggal"), alt.Tooltip("q:Q", title="Debit (m³/s)", format=".2f")])]
    lines = [{"Ambang": n, "nilai": v} for n, v in (("WASPADA", waspada), ("SIAGA", siaga)) if pd.notna(v)]
    if lines:
        layers.append(alt.Chart(pd.DataFrame(lines)).mark_rule(strokeDash=[6, 4], strokeWidth=2).encode(
            y="nilai:Q", color=alt.Color("Ambang:N", scale=alt.Scale(domain=["WASPADA", "SIAGA"], range=["#ffd23f", "#ff5a5f"]),
                                         legend=alt.Legend(orient="top"))))
    valid = history.dropna(subset=["q"])
    if len(valid):
        last = valid.tail(1)
        layers += latest_marker(base, last, "q", ".2f", True)
    st.altair_chart(alt.layer(*layers).properties(height=270), width="stretch")
    if len(valid):
        q, date = last["q"].iloc[0], last["date"].iloc[0]
        st.caption(f"Titik putih: debit terbaru, {date:%d-%m-%Y}, {q:.2f} m³/s.")
        if pd.notna(waspada) and pd.notna(siaga):
            st.markdown(discharge_position(q, waspada, siaga))
