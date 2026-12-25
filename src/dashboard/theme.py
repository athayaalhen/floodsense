"""Identitas visual: CSS dan header gelombang. Hanya CSS/SVG, tanpa JavaScript dan tanpa rerun.

Gaya hanya menyasar kelas .st-key-* (dari st.container(key=...)) dan kelas buatan sendiri (fs-*).
"""
from urllib.parse import quote

import streamlit as st


def _wave(colour: str, opacity: float, y: int) -> str:
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='600' height='80' viewBox='0 0 600 80'>"
           f"<path fill='{colour}' fill-opacity='{opacity}' d='M0 {y}C100 {y - 24} 200 {y - 24} 300 {y}"
           f"S500 {y + 24} 600 {y}V80H0Z'/></svg>")
    return f'url("data:image/svg+xml,{quote(svg)}")'


CSS = f"""<style>
.fs-hero{{position:relative;overflow:hidden;border-radius:22px;border:1px solid #22c3dd40;
  background:linear-gradient(135deg,#0B3154,#071B33 60%,#0d4a78);padding:24px 28px 76px}}
.fs-brand{{position:relative;z-index:2;display:flex;align-items:center;gap:18px}}
.fs-brand h1{{margin:0;padding:0;font-size:2.1rem;color:#EAF4FA;letter-spacing:.02em}}
.fs-brand p{{margin:2px 0 0;color:#A5E8F2}}
.fs-drop{{position:relative;width:54px;height:54px;border-radius:50%;display:grid;place-items:center;
  font-size:28px;background:#22c3dd22;border:1px solid #22c3dd66}}
.fs-drop::before,.fs-drop::after{{content:"";position:absolute;inset:-1px;border-radius:50%;
  border:1px solid #22C3DD;opacity:0;animation:fs-ripple 4s ease-out infinite}}
.fs-drop::after{{animation-delay:2s}}
.fs-wave{{position:absolute;left:0;bottom:0;height:80px;width:calc(100% + 600px);
  background-repeat:repeat-x;animation:fs-flow 18s linear infinite;pointer-events:none}}
.fs-w1{{background-image:{_wave('#0B3154', .9, 34)}}}
.fs-w2{{background-image:{_wave('#1264A3', .55, 46)};animation-duration:13s;animation-direction:reverse}}
.fs-w3{{background-image:{_wave('#22C3DD', .28, 58)};animation-duration:24s}}
.fs-bubble{{position:absolute;bottom:40px;width:6px;height:6px;border-radius:50%;background:#A5E8F2;
  opacity:0;animation:fs-rise 9s ease-in infinite}}

[class*="st-key-glass"]{{background:rgba(11,49,84,.55);border-color:#22c3dd40;
  -webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}}
[class*="st-key-glass_card"]{{transition:transform .25s,box-shadow .25s,border-color .25s}}
[class*="st-key-glass_card"]:hover{{transform:translateY(-3px);border-color:#22C3DD;box-shadow:0 8px 24px #22c3dd2e}}
.st-key-nav a{{border-radius:10px;transition:background-color .25s,transform .25s}}
.st-key-nav a:hover{{transform:translateX(3px)}}

.fs-dot{{display:inline-block;width:10px;height:10px;border-radius:50%;background:currentColor;color:#8fa3b8}}
.fs-green{{color:#3ddc84}}.fs-yellow{{color:#ffd23f}}.fs-red{{color:#ff5a5f}}.fs-blue{{color:#22C3DD}}
.fs-green,.fs-yellow,.fs-red,.fs-blue{{box-shadow:0 0 10px 2px currentColor;animation:fs-glow 3s ease-in-out infinite}}

@keyframes fs-flow{{from{{transform:translateX(0)}}to{{transform:translateX(-600px)}}}}
@keyframes fs-ripple{{0%{{transform:scale(1);opacity:.6}}100%{{transform:scale(1.7);opacity:0}}}}
@keyframes fs-rise{{0%{{transform:translateY(0);opacity:0}}30%{{opacity:.35}}100%{{transform:translateY(-110px);opacity:0}}}}
@keyframes fs-glow{{50%{{box-shadow:0 0 3px 0 currentColor}}}}
@media (prefers-reduced-motion:reduce){{
  .fs-wave,.fs-bubble,.fs-drop::before,.fs-drop::after,.fs-dot{{animation:none!important}}
  [class*="st-key-glass_card"],.st-key-nav a{{transition:none;transform:none!important}}
}}
</style>"""


def apply_style():
    st.html(CSS)


def header():
    bubbles = "".join(f'<span class="fs-bubble" style="left:{left}%;animation-delay:{delay}s"></span>'
                      for left, delay in ((12, 0), (34, 3), (55, 6), (73, 1.5), (90, 4.5)))
    st.html('<div class="fs-hero"><div class="fs-brand"><div class="fs-drop" aria-hidden="true">💧</div>'
            '<div><h1>FloodSense</h1><p>Sistem Pemantauan dan Peringatan Dini Banjir</p></div></div>'
            '<div aria-hidden="true"><div class="fs-wave fs-w1"></div><div class="fs-wave fs-w2"></div>'
            f'<div class="fs-wave fs-w3"></div>{bubbles}</div></div>')


def dot(colour: str):
    """Indikator bercahaya. colour: green, yellow, red, blue, atau gray."""
    st.html(f'<span class="fs-dot fs-{colour}" aria-hidden="true"></span>')
