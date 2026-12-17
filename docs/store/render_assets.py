#!/usr/bin/env python3
"""Render pixel-exact Chrome Web Store assets for All Subs v0.5.0.

Builds five self-contained HTML scenes (inline CSS + base64 hero.png) and
renders them with headless Google Chrome at exact target dimensions:

    docs/store/screenshot-1-overlay-1280x800.png    1280 x 800
    docs/store/screenshot-2-transcript-1280x800.png 1280 x 800
    docs/store/screenshot-3-settings-1280x800.png   1280 x 800
    docs/store/promo-small-440x280.png               440 x 280
    docs/store/promo-marquee-1400x560.png           1400 x 560

Every generated PNG is verified by reading its IHDR with struct.unpack(">II")
and, if headless Chrome produced an off-by-a-few-pixels viewport, normalised
to the exact target size via sips or ffmpeg.

Usage:
    python3 docs/store/render_assets.py

Stdlib only. Requires Google Chrome (override with CHROME=/path/to/chrome).
"""

from __future__ import annotations

import base64
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent          # docs/store
DOCS = ROOT.parent                              # docs
HERO = DOCS / "hero.png"

TARGETS = [
    ("screenshot-1-overlay-1280x800.png", 1280, 800),
    ("screenshot-2-transcript-1280x800.png", 1280, 800),
    ("screenshot-3-settings-1280x800.png", 1280, 800),
    ("promo-small-440x280.png", 440, 280),
    ("promo-marquee-1400x560.png", 1400, 560),
]

CHROME_CANDIDATES = [
    os.environ.get("CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    shutil.which("google-chrome") or "",
    shutil.which("google-chrome-stable") or "",
    shutil.which("chromium") or "",
    shutil.which("chromium-browser") or "",
]

LOGO_SVG = (
    '<svg width="{s}" height="{s}" viewBox="0 0 64 64" fill="none">'
    '<polygon points="26,12 26,30 42,21" fill="#9aa4b2"/>'
    '<rect x="12" y="36" width="40" height="7" rx="3.5" fill="#ffb454"/>'
    '<rect x="8" y="48" width="32" height="7" rx="3.5" fill="#f2f5fa"/>'
    '<rect x="44" y="48" width="12" height="7" rx="3.5" fill="#f2f5fa"/>'
    "</svg>"
)


def logo(size: int = 16) -> str:
    return LOGO_SVG.format(s=size)


def hero_data_uri() -> str:
    if not HERO.is_file():
        raise FileNotFoundError(f"Missing hero image: {HERO}")
    b64 = base64.b64encode(HERO.read_bytes()).decode("ascii")
    return "data:image/png;base64," + b64


# ─────────────────────────────────────────────────────────────────────────────
# Shared CSS
# ─────────────────────────────────────────────────────────────────────────────

COMMON_CSS = """
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  width: 100vw; height: 100vh; overflow: hidden;
  background:
    radial-gradient(1100px 520px at 8% -6%, rgba(255,180,84,.10), transparent 62%),
    radial-gradient(900px 500px at 96% 8%, rgba(110,231,168,.06), transparent 58%),
    #07090e;
  color: #f2f5fa;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Hiragino Sans", "Apple SD Gothic Neo", sans-serif;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
.mono, code { font-family: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace; }
.topbar {
  height: 58px; padding: 0 26px; display: flex; align-items: center; justify-content: space-between; gap: 16px;
  background: rgba(9,12,18,.9); border-bottom: 1px solid rgba(255,255,255,.08);
}
.tb-left, .tb-right { display: flex; align-items: center; gap: 9px; min-width: 0; }
.mark {
  width: 28px; height: 28px; border-radius: 8px; flex: none;
  background: linear-gradient(180deg, #1a212e, #10141c); border: 1px solid rgba(255,255,255,.14);
  display: grid; place-items: center;
}
.mark.lg { width: 42px; height: 42px; border-radius: 11px; }
.brand { font-size: 15px; font-weight: 740; letter-spacing: -.01em; color: #fff; }
.verpill {
  font: 600 10px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #6ee7a8;
  background: rgba(110,231,168,.1); border: 1px solid rgba(110,231,168,.28);
  padding: 5px 7px; border-radius: 999px; white-space: nowrap;
}
.tb-div { width: 1px; height: 18px; background: rgba(255,255,255,.14); margin: 0 3px; }
.crumb { font-size: 12.5px; color: #9aa6b8; font-weight: 520; white-space: nowrap; }
.ctxpill {
  font: 500 10.5px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #cbd5e3;
  background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.1);
  padding: 6px 9px; border-radius: 7px; white-space: nowrap;
}
.ctxpill b { color: #fff; font-weight: 600; }
.pill {
  display: inline-flex; align-items: center; gap: 5px;
  font: 600 9.5px/1 ui-monospace, "SF Mono", Menlo, monospace;
  padding: 5px 7px; border-radius: 999px; background: #131821;
  border: 1px solid rgba(255,255,255,.09); color: #a7b1c0; white-space: nowrap;
}
.pill.ok { color: #6ee7a8; border-color: rgba(110,231,168,.3); background: rgba(110,231,168,.1); }
.pill.accent { color: #ffd08a; border-color: rgba(255,180,84,.32); background: rgba(255,180,84,.1); }
.pill.blue { color: #9cc8ff; border-color: rgba(124,180,255,.3); background: rgba(124,180,255,.1); }
.dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex: none; display: inline-block; }
.mlabel {
  font: 600 9px/1.3 ui-monospace, "SF Mono", Menlo, monospace;
  letter-spacing: .11em; text-transform: uppercase; color: #788496;
}
.card {
  background: linear-gradient(180deg, rgba(255,255,255,.028), rgba(255,255,255,0) 46%), #0f1217;
  border: 1px solid rgba(255,255,255,.08); border-radius: 15px;
}
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  font: 650 10.5px/1.2 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  padding: 8px 10px; border-radius: 8px; border: 1px solid rgba(255,255,255,.16);
  background: #131821; color: #f2f5fa; white-space: nowrap;
}
.btn.accent { background: #ffb454; border-color: transparent; color: #140e06; font-weight: 720; }
.btn.tint { background: rgba(255,180,84,.1); border-color: rgba(255,180,84,.32); color: #ffd08a; }
.btn.ok { background: rgba(110,231,168,.1); border-color: rgba(110,231,168,.3); color: #6ee7a8; }
/* All Subs subtitle overlay — mirrors extension/overlay.js */
.as-overlay {
  position: absolute; inset: 0; display: flex; align-items: flex-end; justify-content: center;
  pointer-events: none; z-index: 2;
}
.as-stack {
  width: min(92%, 1100px); text-align: center; font-size: var(--ofs, 21px);
  display: flex; flex-direction: column; align-items: center; gap: .42em;
}
.cue-group { display: flex; flex-direction: column; align-items: center; gap: 4px; max-width: 100%; }
.as-src, .as-dst {
  display: inline-block; max-width: 100%; padding: .18em .5em; border-radius: .35em;
  line-height: 1.3; letter-spacing: .01em; background: rgba(8,10,14,.74); color: #fff;
  text-shadow: 0 1px 2px rgba(0,0,0,.9);
  -webkit-box-decoration-break: clone; box-decoration-break: clone;
}
.as-src {
  font-size: .72em; color: #ffd479; background: rgba(8,10,14,.58);
}
.as-dst { font-size: 1em; font-weight: 500; }
.as-badge {
  position: absolute; top: 12px; right: 12px; z-index: 3;
  font: 600 9.5px/1 ui-monospace, "SF Mono", Menlo, monospace;
  letter-spacing: .08em; text-transform: uppercase; color: #d7e0ec;
  background: rgba(8,10,14,.66); border: 1px solid rgba(255,255,255,.15);
  padding: 5px 7px; border-radius: 6px;
}
.frame-chip {
  position: absolute; top: 12px; left: 12px; z-index: 3;
  font: 600 9px/1 ui-monospace, "SF Mono", Menlo, monospace;
  letter-spacing: .06em; text-transform: uppercase; color: #e6edf6;
  background: rgba(8,10,14,.62); border: 1px solid rgba(255,255,255,.14);
  padding: 6px 8px; border-radius: 6px; white-space: nowrap;
}
"""

# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers: film SVG, player controls, topbar
# ─────────────────────────────────────────────────────────────────────────────


def rain_svg(count: int = 36, seed: int = 5, w: int = 820, h: int = 320) -> str:
    parts = []
    for i in range(count):
        x = (i * 53 + seed * 17) % (w + 40) - 20
        y = (i * 37 + seed * 29) % h - 24
        length = 22 + (i * 13) % 26
        op = 0.14 + ((i * 7) % 10) * 0.022
        parts.append(
            f'<line x1="{x}" y1="{y}" x2="{x - length * 0.24:.1f}" y2="{y + length}" stroke-opacity="{op:.2f}"/>'
        )
    return "".join(parts)


def ink_scene_svg(prefix: str = "a") -> str:
    """Atmospheric ink-wash rain & lantern scene (800x440 logical, slice-fitted)."""
    rain = rain_svg(40, 5)
    return f'''<svg class="scene-svg" viewBox="0 0 800 440" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <defs>
    <linearGradient id="{prefix}sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#04070e"/><stop offset=".48" stop-color="#0b1a23"/>
      <stop offset=".72" stop-color="#162a32"/><stop offset="1" stop-color="#060c11"/>
    </linearGradient>
    <radialGradient id="{prefix}moon" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="#bcd8e2" stop-opacity=".34"/><stop offset="1" stop-color="#bcd8e2" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{prefix}lantern" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="#ffe0a8" stop-opacity=".95"/><stop offset=".32" stop-color="#ffb454" stop-opacity=".42"/>
      <stop offset="1" stop-color="#ffb454" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="{prefix}water" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#0e1e26"/><stop offset=".45" stop-color="#081218"/><stop offset="1" stop-color="#03070b"/>
    </linearGradient>
    <linearGradient id="{prefix}scrim" x1="0" y1="0" x2="0" y2="1">
      <stop offset=".5" stop-color="#03060a" stop-opacity="0"/><stop offset="1" stop-color="#03060a" stop-opacity=".93"/>
    </linearGradient>
  </defs>
  <rect width="800" height="440" fill="url(#{prefix}sky)"/>
  <circle cx="140" cy="78" r="176" fill="url(#{prefix}moon)"/>
  <circle cx="140" cy="82" r="21" fill="#d6e8ec" opacity=".24"/>
  <path d="M0 236 L90 176 Q150 204 215 142 Q285 188 352 212 Q430 146 512 200 Q596 160 678 212 L800 176 L800 440 L0 440 Z" fill="#142632" opacity=".92"/>
  <path d="M0 300 Q120 246 250 288 Q392 226 524 290 Q660 246 800 292 L800 440 L0 440 Z" fill="#0d1921"/>
  <path d="M0 352 Q180 310 360 344 Q556 304 800 348 L800 440 L0 440 Z" fill="#081116"/>
  <rect y="336" width="800" height="104" fill="url(#{prefix}water)"/>
  <g stroke="#bfe0ea" stroke-opacity=".13" stroke-width="1.1">
    <line x1="36" y1="356" x2="150" y2="356"/><line x1="250" y1="368" x2="342" y2="368"/>
    <line x1="430" y1="358" x2="510" y2="358"/><line x1="520" y1="388" x2="648" y2="388"/>
    <line x1="84" y1="402" x2="190" y2="402"/><line x1="470" y1="414" x2="560" y2="414"/>
  </g>
  <g fill="#ffb454" opacity=".2">
    <ellipse cx="626" cy="352" rx="36" ry="3.5"/><ellipse cx="624" cy="368" rx="24" ry="3"/>
    <ellipse cx="628" cy="384" rx="16" ry="2.4"/><ellipse cx="624" cy="398" rx="10" ry="2"/>
  </g>
  <path d="M0 322 Q170 280 380 322 L380 342 Q170 302 0 344 Z" fill="#04090d"/>
  <g fill="#04090d"><rect x="46" y="301" width="4" height="15"/><rect x="122" y="291" width="4" height="15"/><rect x="200" y="287" width="4" height="15"/><rect x="278" y="292" width="4" height="15"/><rect x="346" y="307" width="4" height="15"/></g>
  <path d="M800 150 Q712 174 650 214 Q690 228 730 224 L740 264 L800 282 Z" fill="#04080c"/>
  <rect x="744" y="224" width="12" height="140" fill="#03070b"/>
  <line x1="652" y1="212" x2="626" y2="224" stroke="#02050a" stroke-width="2"/>
  <circle cx="626" cy="228" r="96" fill="url(#{prefix}lantern)"/>
  <ellipse cx="626" cy="238" rx="13" ry="17" fill="#ffb454"/>
  <ellipse cx="621" cy="231" rx="5" ry="9" fill="#ffe0a8" opacity=".82"/>
  <rect x="620" y="219" width="12" height="4" fill="#1a0f06"/>
  <rect x="621" y="254" width="10" height="4" fill="#1a0f06"/>
  <g stroke="#cfe6ef" stroke-width="1.25" stroke-linecap="round">{rain}</g>
  <rect y="176" width="800" height="264" fill="url(#{prefix}scrim)"/>
</svg>'''


def player_controls(now: str, total: str, progress_pct: float, cc_text: str = "CC · EN") -> str:
    return f'''<div class="pctrl">
  <span class="pbtn"><svg width="9" height="9" viewBox="0 0 12 12" fill="#140e06"><path d="M2.5 1.4v9.2L10.6 6z"/></svg></span>
  <span class="ptime mono">{now} <em>/</em> {total}</span>
  <span class="ptrack"><span class="pfill" style="width:{progress_pct:.1f}%"><i class="pthumb"></i></span></span>
  <span class="pchip mono">{cc_text}</span>
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#a7b1c0" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4Z"/><path d="M16 8.5a5 5 0 0 1 0 7"/></svg>
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#788496" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>
</div>'''


def topbar(crumb: str, ctx_html: str) -> str:
    return f'''<header class="topbar">
  <div class="tb-left">
    <span class="mark">{logo(17)}</span>
    <span class="brand">All Subs</span>
    <span class="verpill">v0.5.0</span>
    <span class="tb-div"></span>
    <span class="crumb">{crumb}</span>
  </div>
  <div class="tb-right">{ctx_html}</div>
</header>'''


# ─────────────────────────────────────────────────────────────────────────────
# Scene 1 — Screenshot 1: Overlay + v0.5.0 control panel (1280x800)
# ─────────────────────────────────────────────────────────────────────────────

S1_CSS = """
.s1-main { height: calc(800px - 58px); padding: 20px 26px; display: grid; grid-template-columns: minmax(0, 1fr) 344px; gap: 20px; }
.s1-left { display: flex; flex-direction: column; gap: 14px; min-width: 0; min-height: 0; }
.player-shell { padding: 10px; display: flex; flex-direction: column; gap: 8px; }
.film { position: relative; height: 474px; border-radius: 10px; overflow: hidden; background: #000; }
.film img { width: 100%; height: 100%; object-fit: cover; object-position: 50% 42%; display: block; }
.film .scrim {
  position: absolute; inset: 0; z-index: 1;
  background-image:
    linear-gradient(180deg, rgba(4,6,11,.42) 0%, rgba(4,6,11,0) 17%),
    linear-gradient(to top, rgba(8,10,14,.992) 0%, rgba(8,10,14,.975) 62%, rgba(8,10,14,.90) 76%, rgba(8,10,14,0) 100%);
  background-size: 100% 100%, 100% 42%;
  background-position: top, bottom;
  background-repeat: no-repeat;
}
.film .as-stack { margin-bottom: 7.2%; }
.s1 .as-overlay { --ofs: 23px; }
.pctrl { height: 44px; display: flex; align-items: center; gap: 10px; padding: 0 6px; }
.pbtn { width: 28px; height: 28px; border-radius: 50%; background: #ffb454; display: grid; place-items: center; flex: none; }
.ptime { font-size: 11px; color: #e8edf5; font-weight: 600; white-space: nowrap; letter-spacing: .01em; }
.ptime em { color: #647083; font-style: normal; margin: 0 2px; }
.ptrack { flex: 1; height: 4px; border-radius: 999px; background: rgba(255,255,255,.13); position: relative; }
.pfill { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); position: relative; }
.pthumb { position: absolute; right: -5px; top: 50%; width: 10px; height: 10px; border-radius: 50%; background: #ffd08a; transform: translateY(-50%); box-shadow: 0 0 0 3px rgba(255,180,84,.22); }
.pchip { font-size: 9px; font-weight: 700; color: #140e06; background: #6ee7a8; padding: 4px 6px; border-radius: 5px; letter-spacing: .03em; }
.s1-under { display: grid; grid-template-columns: 1.38fr .62fr; gap: 14px; flex: 1; min-height: 0; }
.titlecard { padding: 14px 16px 13px; display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.title-row { display: flex; align-items: center; gap: 10px; justify-content: space-between; }
.title-row h2 { margin: 0; font-size: 22px; font-weight: 750; letter-spacing: -.025em; color: #fff; line-height: 1.15; }
.title-row h2 span { color: #8b97a9; font-weight: 550; }
.meta-line { font-size: 11.5px; color: #9aa6b8; line-height: 1.45; }
.meta-line b { color: #e9eef6; font-weight: 600; }
.chip-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 2px; }
.statcard { padding: 14px 15px 12px; display: flex; flex-direction: column; gap: 9px; }
.stat-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 2px; }
.stat-row b { display: block; font: 700 17px/1.1 ui-monospace, "SF Mono", Menlo, monospace; color: #6ee7a8; letter-spacing: -.02em; }
.stat-row small { display: block; margin-top: 4px; font-size: 10px; line-height: 1.3; color: #8b97a9; }
.stat-foot { margin-top: auto; font-size: 9px; color: #788496; border-top: 1px solid rgba(255,255,255,.07); padding-top: 7px; }
.s1-panel { padding: 14px 14px 12px; display: flex; flex-direction: column; gap: 11px; height: 100%; min-height: 0; }
.p-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.p-brand { display: flex; align-items: center; gap: 9px; }
.p-brand .mark { width: 30px; height: 30px; border-radius: 9px; }
.p-name { font-size: 14px; font-weight: 730; color: #fff; line-height: 1.2; margin-bottom: 2px; }
.p-sec { border-top: 1px solid rgba(255,255,255,.07); padding-top: 10px; }
.prov {
  background: linear-gradient(100deg, rgba(255,180,84,.1), rgba(255,180,84,.02));
  border: 1px solid rgba(255,180,84,.26); border-radius: 11px; padding: 10px 11px;
  display: flex; flex-direction: column; gap: 7px;
}
.prov-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.prov-pill { display: inline-flex; align-items: center; gap: 6px; font: 700 11px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #ffd08a; }
.prov-sub { font-size: 10.5px; line-height: 1.45; color: #b8a58e; }
.route-row { display: flex; align-items: center; gap: 9px; margin-top: 7px; background: #0a0d13; border: 1px solid rgba(255,255,255,.08); border-radius: 10px; padding: 9px 10px; }
.route-n { width: 22px; height: 22px; border-radius: 50%; background: rgba(255,180,84,.14); border: 1px solid rgba(255,180,84,.42); color: #ffd08a; font: 700 10px/1 ui-monospace, Menlo, monospace; display: grid; place-items: center; flex: none; }
.route-txt { flex: 1; min-width: 0; }
.route-txt b { display: block; font-size: 11.5px; font-weight: 650; color: #fff; line-height: 1.25; }
.route-txt small { display: block; margin-top: 2px; font-size: 9.5px; line-height: 1.35; color: #8b97a9; }
.route-cost { font: 700 10px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; white-space: nowrap; }
.route-note { margin: 6px 0 0; font-size: 10px; line-height: 1.45; color: #788496; }
.sec-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 7px; }
.readout { font: 700 11px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; }
.nudge-row { display: flex; gap: 5px; }
.nudge {
  flex: 1; text-align: center; font: 600 10.5px/1 ui-monospace, Menlo, monospace;
  background: #131821; border: 1px solid rgba(255,255,255,.09); border-radius: 8px;
  color: #e8edf5; padding: 8px 3px;
}
.nudge.reset { color: #9aa6b8; }
.seg { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 3px; background: #080b10; border: 1px solid rgba(255,255,255,.08); border-radius: 9px; padding: 3px; }
.seg span { text-align: center; font-size: 10px; font-weight: 620; color: #8b97a9; padding: 7px 4px; border-radius: 6px; line-height: 1.2; }
.seg span.on { background: #19202c; color: #fff; border: 1px solid rgba(255,180,84,.48); padding: 6px 3px; }
.mini-sliders { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 9px; }
.ms span { display: flex; justify-content: space-between; font: 600 8.5px/1.2 ui-monospace, Menlo, monospace; letter-spacing: .06em; text-transform: uppercase; color: #788496; margin-bottom: 4px; }
.ms span b { color: #6ee7a8; font-weight: 700; letter-spacing: 0; }
.ms i { display: block; height: 4px; border-radius: 999px; background: linear-gradient(90deg, #6ee7a8 0 34%, rgba(255,255,255,.12) 34% 100%); }
.ms i.v { background: linear-gradient(90deg, #6ee7a8 0 21%, rgba(255,255,255,.12) 21% 100%); }
.acts { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.acts .btn { padding: 9px 6px; font-size: 10.5px; }
.acts .btn.wide { grid-column: 1 / -1; }
.p-foot { margin-top: auto; display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 8.5px; color: #6f7b8d; border-top: 1px solid rgba(255,255,255,.07); padding-top: 9px; }
.p-foot b { color: #9aa6b8; font-weight: 600; }
"""


def build_screenshot_1(hero: str) -> str:
    html_body = f'''{topbar(
        "Overlay &amp; control panel",
        '<span class="ctxpill"><b>bilibili.tv</b> · Shadow (2018)</span><span class="pill ok"><span class="dot"></span>Loopback · 127.0.0.1:8765</span>',
    )}
<main class="s1-main">
  <div class="s1-left">
    <section class="card player-shell">
      <div class="film">
        <img src="{hero}" alt="Shadow (2018) film frame">
        <div class="scrim"></div>
        <div class="frame-chip">Shadow (2018) · bilibili.tv · retrieved track</div>
        <div class="as-badge">library subs</div>
        <div class="as-overlay s1">
          <div class="as-stack">
            <div class="cue-group"><span class="as-src">我听见的是水声，不是钟声。</span><span class="as-dst">What I hear is water, not a bell.</span></div>
          </div>
        </div>
      </div>
      {player_controls("10:11", "1:56:00", 52.4)}
    </section>
    <div class="s1-under">
      <section class="card titlecard">
        <div class="mlabel">NOW PLAYING · RETRIEVED LIBRARY TRACK</div>
        <div class="title-row">
          <h2>Shadow <span>(2018)</span></h2>
          <span class="pill ok"><span class="dot"></span>library subs</span>
        </div>
        <div class="meta-line">bilibili.tv · 116-min feature · human-authored track · <b>1,072 cues</b> overlaid in <b>8.0 s</b></div>
        <div class="chip-row">
          <span class="pill ok">Coverage 94.2% · PASS</span>
          <span class="pill accent">Route 1 · 2.4 s · $0.00</span>
          <span class="pill">Audio &amp; video never leave this Mac</span>
        </div>
      </section>
      <section class="card statcard">
        <div class="mlabel">OVERLAY · SHADOW DOM</div>
        <div class="stat-row">
          <div><b>0 FPS</b><small>idle browser CPU</small></div>
          <div><b>Dual</b><small>overlapping cues</small></div>
        </div>
        <div class="stat-foot mono">Alt+Shift+C · quick caption toggle</div>
      </section>
    </div>
  </div>

  <aside class="card s1-panel" aria-label="All Subs control panel">
    <div class="p-head">
      <div class="p-brand">
        <span class="mark">{logo(17)}</span>
        <div><div class="p-name">All Subs</div><div class="mlabel">CONTROL PANEL · V0.5.0</div></div>
      </div>
      <span class="pill ok"><span class="dot"></span>Connected</span>
    </div>

    <div class="prov">
      <div class="prov-row">
        <span class="prov-pill"><span class="dot"></span>library · Wyzie</span>
        <span class="pill ok">94.2% · PASS</span>
      </div>
      <div class="prov-sub">Human-authored track · gated on 70–105% runtime coverage before a single cue is shown.</div>
    </div>

    <div class="p-sec">
      <div class="mlabel" style="margin-bottom:6px">ROUTE</div>
      <div class="route-row" style="margin-top:0">
        <span class="route-n">1</span>
        <span class="route-txt"><b>Retrieve</b><small>YouTube → native → Wikidata · IMDb → Wyzie</small></span>
        <span class="route-cost">2.4 s · $0</span>
      </div>
      <p class="route-note">Retrieval runs first. AI runs only when no usable track exists — or when you click <b style="color:#cbd5e3">Use AI instead</b>.</p>
    </div>

    <div class="p-sec">
      <div class="sec-top"><span class="mlabel">TIMING NUDGE</span><span class="readout">+0.0 s</span></div>
      <div class="nudge-row">
        <span class="nudge">−0.5s</span><span class="nudge">−0.1s</span><span class="nudge">+0.1s</span><span class="nudge">+0.5s</span><span class="nudge reset">0s</span>
      </div>
    </div>

    <div class="p-sec">
      <div class="mlabel" style="margin-bottom:6px">SUBTITLE APPEARANCE</div>
      <div class="seg"><span class="on">Frosted Pill</span><span>Cinema Outline</span><span>High-Contrast</span></div>
      <div class="mini-sliders">
        <div class="ms"><span>Font size <b>100%</b></span><i></i></div>
        <div class="ms"><span>Position <b>7.5%</b></span><i class="v"></i></div>
      </div>
    </div>

    <div class="p-sec">
      <div class="mlabel" style="margin-bottom:6px">QUICK ACTIONS</div>
      <div class="acts">
        <span class="btn tint wide">Check sync · 1-to-1 match</span>
        <span class="btn">Use AI instead</span>
        <span class="btn">Export .vtt</span>
      </div>
    </div>

    <div class="p-foot mono">
      <span><b>0600</b> Bearer token · /pair</span>
      <span>Loopback only</span>
    </div>
  </aside>
</main>'''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — Overlay</title>
<style>{COMMON_CSS}{S1_CSS}</style></head>
<body>{html_body}</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Scene 2 — Screenshot 2: Dual-speaker captions + searchable transcript (1280x800)
# ─────────────────────────────────────────────────────────────────────────────

S2_CSS = """
.s2-main { height: calc(800px - 58px); padding: 20px 26px; display: grid; grid-template-columns: minmax(0, 1fr) 400px; gap: 20px; }
.s2-left { display: flex; flex-direction: column; gap: 14px; min-width: 0; min-height: 0; }
.player-shell { padding: 10px; display: flex; flex-direction: column; gap: 8px; }
.film { position: relative; height: 430px; border-radius: 10px; overflow: hidden; background: #03060a; }
.scene-svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.film .as-stack { margin-bottom: 5.6%; }
.s2 .as-overlay { --ofs: 21px; }
.pctrl { height: 44px; display: flex; align-items: center; gap: 10px; padding: 0 6px; }
.pbtn { width: 28px; height: 28px; border-radius: 50%; background: #ffb454; display: grid; place-items: center; flex: none; }
.ptime { font-size: 11px; color: #e8edf5; font-weight: 600; white-space: nowrap; }
.ptime em { color: #647083; font-style: normal; margin: 0 2px; }
.ptrack { flex: 1; height: 4px; border-radius: 999px; background: rgba(255,255,255,.13); position: relative; }
.pfill { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); position: relative; }
.pthumb { position: absolute; right: -5px; top: 50%; width: 10px; height: 10px; border-radius: 50%; background: #ffd08a; transform: translateY(-50%); box-shadow: 0 0 0 3px rgba(255,180,84,.22); }
.pchip { font-size: 9px; font-weight: 700; color: #140e06; background: #6ee7a8; padding: 4px 6px; border-radius: 5px; letter-spacing: .03em; }
.s2-under { display: grid; grid-template-columns: 1.16fr .84fr; gap: 14px; flex: 1; min-height: 0; }
.s2-under .card { padding: 14px 16px; display: flex; flex-direction: column; gap: 7px; }
.s2-under h3 { margin: 0; font-size: 15px; font-weight: 720; color: #fff; letter-spacing: -.015em; line-height: 1.25; }
.s2-under p { margin: 0; font-size: 11px; line-height: 1.52; color: #9aa6b8; }
.s2-under .chip-row { margin-top: auto; }
.s2-drawer { height: 100%; display: flex; flex-direction: column; overflow: hidden; padding: 0; }
.dr-head { padding: 12px 16px 10px; border-bottom: 1px solid rgba(255,255,255,.07); display: flex; align-items: center; justify-content: space-between; gap: 10px; flex: none; }
.dr-title { font-size: 15px; font-weight: 720; color: #fff; line-height: 1.2; margin-bottom: 2px; }
.dr-search { margin: 10px 14px 4px; height: 36px; flex: none; display: flex; align-items: center; gap: 8px; background: #080b10; border: 1px solid rgba(255,255,255,.1); border-radius: 9px; padding: 0 10px; font-size: 11.5px; color: #788496; }
.dr-search .kbd { margin-left: auto; font: 600 9px/1 ui-monospace, Menlo, monospace; color: #8b97a9; border: 1px solid rgba(255,255,255,.14); background: #131821; border-radius: 4px; padding: 3px 5px; }
.tr-list {
  flex: 1; min-height: 0; overflow: hidden; padding: 7px 10px 0; display: flex; flex-direction: column; gap: 4px;
  -webkit-mask-image: linear-gradient(180deg, #000 0%, #000 88%, transparent 100%);
  mask-image: linear-gradient(180deg, #000 0%, #000 88%, transparent 100%);
}
.tr-row { display: grid; grid-template-columns: 46px minmax(0, 1fr); gap: 8px; padding: 7px 9px; border-radius: 9px; border: 1px solid transparent; border-left: 3px solid transparent; flex: none; }
.tr-row.active { background: rgba(255,180,84,.09); border-color: rgba(255,180,84,.22); border-left-color: #ffb454; }
.tr-time { font: 600 9px/1.6 ui-monospace, "SF Mono", Menlo, monospace; color: #788496; padding-top: 2px; white-space: nowrap; }
.tr-row.active .tr-time { color: #ffd08a; }
.tr-src { font-size: 10.5px; line-height: 1.42; color: #ffd08a; font-weight: 520; overflow-wrap: anywhere; }
.tr-dst { font-size: 11.5px; line-height: 1.42; color: #e9eef6; overflow-wrap: anywhere; }
.tr-row.active .tr-dst { color: #fff; font-weight: 540; }
.tr-lines { min-width: 0; }
.io { flex: none; border-top: 1px solid rgba(255,255,255,.08); background: rgba(8,11,16,.6); padding: 10px 14px 13px; display: flex; flex-direction: column; gap: 7px; }
.io-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.dropzone { border: 1px dashed rgba(110,231,168,.42); background: rgba(110,231,168,.055); border-radius: 10px; padding: 8px 10px; display: flex; align-items: center; gap: 9px; }
.dropzone b { display: block; font-size: 11.5px; font-weight: 650; color: #fff; line-height: 1.3; }
.dropzone small { display: block; margin-top: 1px; font-size: 10px; line-height: 1.35; color: #8b97a9; }
.dropzone .di { width: 26px; height: 26px; border-radius: 8px; background: rgba(110,231,168,.12); border: 1px solid rgba(110,231,168,.3); display: grid; place-items: center; flex: none; }
.io-btns { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
.io-btns .btn { padding: 8px 4px; font-size: 10.5px; }
"""


def _tr_row(t: str, src: str, dst: str, active: bool = False) -> str:
    cls = "tr-row active" if active else "tr-row"
    return (
        f'<div class="{cls}"><div class="tr-time">{t}</div>'
        f'<div class="tr-lines"><div class="tr-src">{src}</div><div class="tr-dst">{dst}</div></div></div>'
    )


def build_screenshot_2(hero: str) -> str:
    rows = "".join(
        [
            _tr_row("00:00.8", "夜雨落在旧桥上，像有人在远处磨墨。", "Night rain falls on the old bridge, like someone grinding ink far away."),
            _tr_row("00:02.8", "你听见了吗？钟楼已经过了三更。", "Did you hear that? The bell tower has struck the third watch.", True),
            _tr_row("00:04.4", "我听见的是水声，不是钟声。", "What I hear is water, not a bell.", True),
            _tr_row("00:06.4", "灯还亮着，说明他还没有走。", "The lantern is still lit — he hasn’t left yet."),
            _tr_row("00:08.5", "伞下的那个人，已经等了整整一夜。", "The figure beneath the umbrella has waited all night."),
            _tr_row("00:10.8", "师父说过，刀可以藏，话不能收。", "My master said: a blade can be hidden, but words cannot be taken back."),
            _tr_row("00:13.0", "那就别说了。把灯递给我。", "Then say nothing. Pass me the lantern."),
            _tr_row("00:19.0", "你看水面——墨色在往东流。", "Look at the water — the ink is drifting east."),
            _tr_row("00:21.3", "东边是渡口，渡口有人等他。", "East is the ferry crossing. Someone is waiting for him there."),
        ]
    )
    html_body = f'''{topbar(
        "Searchable transcript &amp; local files",
        '<span class="ctxpill"><b>Ink &amp; Rain</b> · 00:04.8 · dual-speaker overlap</span><span class="pill ok"><span class="dot"></span>0 FPS idle</span>',
    )}
<main class="s2-main">
  <div class="s2-left">
    <section class="card player-shell">
      <div class="film">
        {ink_scene_svg("s2")}
        <div class="frame-chip">Ink &amp; Rain · 00:04.8 · dual-speaker overlap</div>
        <div class="as-badge">library subs</div>
        <div class="as-overlay s2">
          <div class="as-stack">
            <div class="cue-group"><span class="as-src">你听见了吗？钟楼已经过了三更。</span><span class="as-dst">Did you hear that? The bell tower has struck the third watch.</span></div>
            <div class="cue-group"><span class="as-src">我听见的是水声，不是钟声。</span><span class="as-dst">What I hear is water, not a bell.</span></div>
          </div>
        </div>
      </div>
      {player_controls("00:05", "00:36", 13.3, "CC · EN")}
    </section>
    <div class="s2-under">
      <section class="card">
        <div class="mlabel">DUAL-SPEAKER OVERLAP</div>
        <h3>Two speakers. Two cue groups. One clean stack.</h3>
        <p>Overlapping cues render as independent bilingual stacks — never merged, never clipped. Each speaker keeps their own golden source line and crisp white translation.</p>
        <div class="chip-row"><span class="pill accent">2 active cues @ 00:04.8</span><span class="pill">dual-cue ceiling: 2</span></div>
      </section>
      <section class="card">
        <div class="mlabel">SEARCHABLE TRANSCRIPT</div>
        <h3>Click any line to seek.</h3>
        <p>Filter original and translated dialogue in real time; the active cue highlights live and jumps the player to that exact moment.</p>
        <div class="chip-row"><span class="pill ok">14 cues · ZH → EN</span><span class="pill">Quiet span 14.6–19.0 s</span></div>
      </section>
    </div>
  </div>

  <aside class="card s2-drawer" aria-label="Searchable transcript drawer">
    <div class="dr-head">
      <div><div class="dr-title">Transcript</div><div class="mlabel">SEARCHABLE · INK &amp; RAIN</div></div>
      <span class="pill ok">14 cues</span>
    </div>
    <div class="dr-search">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m16.5 16.5 4 4"/></svg>
      <span>Search dialogue or translation…</span>
      <span class="kbd">/</span>
    </div>
    <div class="tr-list">{rows}</div>
    <div class="io">
      <div class="io-top"><span class="mlabel">LOCAL SUBTITLES · IMPORT &amp; EXPORT</span><span class="pill ok">0 network</span></div>
      <div class="dropzone">
        <span class="di"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#6ee7a8" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15V4"/><path d="m7.5 8.5 4.5-4.5 4.5 4.5"/><path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg></span>
        <div><b>Drop a .srt or .vtt file</b><small>Parsed locally — renders instantly, even fully offline.</small></div>
      </div>
      <div class="io-btns">
        <span class="btn">Choose file</span>
        <span class="btn ok">Export .vtt</span>
        <span class="btn">Export .srt</span>
      </div>
    </div>
  </aside>
</main>'''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — Transcript</title>
<style>{COMMON_CSS}{S2_CSS}</style></head>
<body>{html_body}</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Scene 3 — Screenshot 3: Settings, capability matrix, pairing, consent, preview
# ─────────────────────────────────────────────────────────────────────────────

S3_CSS = """
.s3-main { height: calc(800px - 58px); padding: 15px 26px 17px; display: flex; flex-direction: column; gap: 11px; }
.page-head { height: 42px; flex: none; display: flex; align-items: center; justify-content: space-between; gap: 14px; }
.ph-left { display: flex; align-items: baseline; gap: 11px; }
.ph-left h1 { margin: 0; font-size: 23px; font-weight: 760; letter-spacing: -.025em; color: #fff; line-height: 1; }
.ph-left span { font-size: 11.5px; color: #8b97a9; }
.ph-right { display: flex; align-items: center; gap: 6px; }
.s3-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 398px; gap: 20px; }
.s3-col { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.s3-col .card { padding: 12px 15px 13px; }
.ch { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.ct { font-size: 13px; font-weight: 710; color: #fff; letter-spacing: -.01em; line-height: 1.2; margin-top: 3px; }
.cap-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 9px; }
.cap { display: flex; align-items: center; gap: 8px; background: #0b0e14; border: 1px solid rgba(255,255,255,.075); border-radius: 9px; padding: 7px 9px; min-width: 0; }
.cap .st { width: 7px; height: 7px; border-radius: 50%; background: #6ee7a8; flex: none; box-shadow: 0 0 0 3px rgba(110,231,168,.12); }
.cap .st.off { background: #788496; box-shadow: 0 0 0 3px rgba(255,255,255,.05); }
.cap .st.warm { background: #ffb454; box-shadow: 0 0 0 3px rgba(255,180,84,.12); }
.cap .nm { display: block; font-size: 11px; font-weight: 640; color: #f2f5fa; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cap .sub { display: block; font-size: 8.5px; line-height: 1.3; color: #788496; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cap .val { margin-left: auto; font: 600 8.5px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #6ee7a8; white-space: nowrap; flex: none; }
.cap .val.off { color: #8b97a9; }
.cap .val.warm { color: #ffd08a; }
.cap-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.token-row { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.token-box { flex: 1; height: 36px; background: #070a0e; border: 1px solid rgba(255,255,255,.1); border-radius: 9px; padding: 0 11px; display: flex; align-items: center; justify-content: space-between; gap: 8px; font: 600 11px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #e9eef6; }
.token-box span b { color: #ffd08a; font-weight: 700; }
.token-box i { font-style: normal; color: #647083; letter-spacing: .06em; }
.token-row .btn { height: 36px; padding: 0 12px; }
.pair-pills { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }
.consent {
  background: linear-gradient(100deg, rgba(255,180,84,.085), rgba(255,255,255,.012) 70%), #0f1217 !important;
  border-color: rgba(255,180,84,.3) !important;
}
.consent-row { display: flex; align-items: flex-start; gap: 10px; margin-top: 9px; }
.cbx { width: 18px; height: 18px; border-radius: 5px; border: 1.5px solid rgba(255,255,255,.32); background: #0a0d13; flex: none; margin-top: 1px; }
.consent-txt b { font-size: 11.5px; font-weight: 650; color: #fff; }
.consent-txt span { font-size: 11px; color: #c7b8a4; line-height: 1.45; }
.consent-sub { margin: 7px 0 0 28px; font-size: 10px; line-height: 1.5; color: #8b97a9; }
.defaults { display: flex; align-items: center; gap: 12px; padding: 10px 14px !important; }
.def-field { display: flex; align-items: center; gap: 6px; }
.def-field label { font: 600 8.5px/1 ui-monospace, Menlo, monospace; letter-spacing: .08em; text-transform: uppercase; color: #788496; }
.selectbox { display: inline-flex; align-items: center; gap: 8px; background: #0b0e14; border: 1px solid rgba(255,255,255,.11); border-radius: 8px; padding: 7px 9px; font-size: 11px; font-weight: 600; color: #eef2f8; }
.selectbox svg { opacity: .6; }
.defaults .spacer { flex: 1; }
.defaults .btn { padding: 8px 12px; }
.strip { margin-top: auto; display: flex; align-items: center; gap: 8px; padding: 9px 14px !important; border-color: rgba(110,231,168,.22) !important; background: linear-gradient(100deg, rgba(110,231,168,.07), rgba(255,255,255,.01)) !important; }
.strip span { font-size: 10.5px; color: #c9d5e2; line-height: 1.4; }
.strip b { color: #fff; font-weight: 640; }
.strip .pill { margin-left: auto; }
.s3-preview { padding: 14px 15px 13px; display: flex; flex-direction: column; gap: 10px; height: 100%; min-height: 0; }
.pv-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.pv-title { font-size: 14px; font-weight: 720; color: #fff; line-height: 1.2; margin-bottom: 2px; }
.pv-frame { position: relative; height: 202px; border-radius: 12px; overflow: hidden; border: 1px solid rgba(255,255,255,.12); background: #04070d; flex: none; }
.pv-frame .as-stack { margin-bottom: 7.5%; }
.pv-frame .as-overlay { --ofs: 15px; }
.pv-frame .as-badge { top: 9px; right: 9px; font-size: 8px; padding: 4px 6px; }
.pv-frame .frame-chip { top: 9px; left: 9px; font-size: 8px; padding: 5px 7px; }
.pv-sec .mlabel { margin-bottom: 6px; }
.theme-row { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
.th { border: 1px solid rgba(255,255,255,.09); background: #0a0d13; border-radius: 9px; padding: 7px 6px 6px; text-align: center; position: relative; }
.th.on { border-color: rgba(255,180,84,.58); background: linear-gradient(180deg, rgba(255,180,84,.11), rgba(255,180,84,.02)); }
.th .ts { display: inline-block; font-size: 9.5px; font-weight: 600; line-height: 1.25; padding: 3px 6px; white-space: nowrap; }
.th.frosted .ts { background: rgba(8,10,14,.82); color: #fff; border-radius: 5px; text-shadow: 0 1px 2px rgba(0,0,0,.9); }
.th.outline .ts { color: #fff; text-shadow: 0 0 3px #000, -1px -1px 0 rgba(0,0,0,.95), 1px -1px 0 rgba(0,0,0,.95), -1px 1px 0 rgba(0,0,0,.95), 1px 1px 0 rgba(0,0,0,.95); }
.th.contrast .ts { background: #000; color: #fff; border: 1.5px solid #fff; border-radius: 3px; font-weight: 750; }
.th small { display: block; margin-top: 4px; font: 600 7.5px/1.25 ui-monospace, Menlo, monospace; color: #8b97a9; letter-spacing: .02em; }
.th.on small { color: #ffd08a; }
.th .chk { position: absolute; top: 4px; right: 4px; width: 13px; height: 13px; border-radius: 50%; background: #ffb454; color: #140e06; font: 800 8px/13px ui-monospace, Menlo, monospace; text-align: center; }
.bi-seg { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 3px; background: #080b10; border: 1px solid rgba(255,255,255,.09); border-radius: 9px; padding: 3px; }
.bi-seg span { text-align: center; font-size: 10.5px; font-weight: 620; color: #8b97a9; padding: 7px 4px; border-radius: 6px; }
.bi-seg span.on { background: #19202c; color: #fff; border: 1px solid rgba(255,180,84,.5); padding: 6px 3px; }
.pslider { margin-top: 2px; }
.pslider .top { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; }
.pslider .top b { font: 700 9.5px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; }
.pslider .bar { position: relative; height: 5px; border-radius: 999px; background: rgba(255,255,255,.13); }
.pslider .bar i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; background: linear-gradient(90deg, #4fd795, #6ee7a8); }
.pslider .bar em { position: absolute; top: 50%; width: 12px; height: 12px; border-radius: 50%; background: #eafff3; border: 2px solid #6ee7a8; transform: translate(-50%, -50%); box-shadow: 0 2px 8px rgba(0,0,0,.5); }
.toggle-row { display: flex; align-items: center; gap: 8px; }
.toggle-row .lbl { font-size: 11.5px; font-weight: 580; color: #eef2f8; flex: 1; }
.toggle-row kbd { font: 600 8.5px/1 ui-monospace, Menlo, monospace; color: #a7b1c0; background: #131821; border: 1px solid rgba(255,255,255,.14); border-radius: 5px; padding: 4px 5px; }
.switch { width: 34px; height: 19px; border-radius: 999px; background: #6ee7a8; position: relative; flex: none; }
.switch i { position: absolute; top: 2px; right: 2px; width: 15px; height: 15px; border-radius: 50%; background: #0b1510; }
.pv-note { margin-top: auto; display: flex; align-items: center; gap: 6px; font-size: 9.5px; line-height: 1.45; color: #788496; border-top: 1px solid rgba(255,255,255,.07); padding-top: 9px; }
"""


def _cap(name: str, sub: str, val: str, tone: str = "") -> str:
    st_cls = "st" + (f" {tone}" if tone and tone != "ok" else "")
    val_cls = "val" + ("" if not tone or tone == "ok" else f" {tone}")
    return (
        f'<div class="cap"><span class="{st_cls}"></span>'
        f'<div class="cap-text"><div class="nm">{name}</div><div class="sub">{sub}</div></div>'
        f'<span class="{val_cls}">{val}</span></div>'
    )


def build_screenshot_3(hero: str) -> str:
    caps = "".join(
        [
            _cap("Engine runtime", "stdlib Python · 127.0.0.1:8765", "✓ Ready"),
            _cap("Whisper large-v3-turbo", "Apple Silicon Metal · local ASR", "✓ Installed"),
            _cap("ffmpeg + yt-dlp", "probe · chunk slicing · stream sniffing", "✓ Ready"),
            _cap("DeepSeek translation", "prefix-cached · keep-alive HTTPS", "✓ Key saved"),
            _cap("Wyzie library", "1,000 lookups/day free tier", "✓ Key saved"),
            _cap("OpenRouter Cloud", "opt-in · Gemini Flash · 402 failover", "○ Not set", "warm"),
            _cap("Offline Qwen3-4B", "16 GB+ RAM · llama.cpp · zero network", "○ Optional", "off"),
            _cap("Pairing token", "0600 · ~/.allsubs/auth.token", "✓ Paired"),
        ]
    )
    html_body = f'''{topbar(
        "Settings",
        '<span class="ctxpill"><b>Local engine</b> · 127.0.0.1:8765</span><span class="pill ok"><span class="dot"></span>Engine v0.5.0 connected</span>',
    )}
<main class="s3-main">
  <div class="page-head">
    <div class="ph-left"><h1>Settings</h1><span>Local engine &amp; extension preferences — keys stay on this Mac</span></div>
    <div class="ph-right"><span class="pill ok"><span class="dot"></span>Paired via /pair</span><span class="pill accent">0600 Bearer token</span></div>
  </div>

  <div class="s3-grid">
    <div class="s3-col">
      <section class="card">
        <div class="ch">
          <div><div class="mlabel">CAPABILITY MATRIX</div><div class="ct">Local engine health</div></div>
          <span class="pill ok"><span class="dot"></span>All systems ready</span>
        </div>
        <div class="cap-grid">{caps}</div>
      </section>

      <section class="card">
        <div class="ch">
          <div><div class="mlabel">PAIRING TOKEN</div><div class="ct">Hardened local trust boundary</div></div>
          <span class="pill ok"><span class="dot"></span>Paired via /pair</span>
        </div>
        <div class="token-row">
          <div class="token-box"><span><b>Authorization:</b> Bearer as_live_<i>••••••••••••</i>7c3f</span><span class="pill ok">0600</span></div>
          <span class="btn">Copy</span>
        </div>
        <div class="pair-pills">
          <span class="pill">Loopback only · never 0.0.0.0</span>
          <span class="pill ok">Host ✓</span>
          <span class="pill ok">Origin ✓</span>
          <span class="pill ok">Content-Type ✓</span>
          <span class="pill">/api/config blocked from pages</span>
        </div>
      </section>

      <section class="card consent">
        <div class="ch">
          <div><div class="mlabel">CLOUD CAPTIONING · EXPLICIT OPT-IN</div><div class="ct">Audio leaves this Mac only when you turn this on</div></div>
          <span class="pill accent">OFF BY DEFAULT</span>
        </div>
        <div class="consent-row">
          <span class="cbx"></span>
          <div class="consent-txt"><b>Enable Cloud mode</b> <span>— send 32 kbps mono MP3 chunks to OpenRouter / Gemini Flash. No 1.5 GB local model needed.</span></div>
        </div>
        <div class="consent-sub">Never enabled implicitly. Any HTTP 402 or transport error fails over automatically to local <b style="color:#cbd5e3">whisper.cpp</b>. Video is never uploaded. Offline mode enforces a strict zero-network guarantee.</div>
      </section>

      <section class="card defaults">
        <div class="def-field"><label>Captions in</label><span class="selectbox">English <svg width="9" height="9" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m2.5 4.5 3.5 3.5 3.5-3.5"/></svg></span></div>
        <div class="def-field"><label>Bilingual</label><span class="selectbox">Above <svg width="9" height="9" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m2.5 4.5 3.5 3.5 3.5-3.5"/></svg></span></div>
        <div class="spacer"></div>
        <span class="btn accent">Save settings</span>
        <span class="btn">Close</span>
      </section>

      <section class="card strip">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#6ee7a8" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 5 6v5c0 4.4 2.9 8.3 7 9.5 4.1-1.2 7-5.1 7-9.5V6l-7-3Z"/><path d="m9 12 2 2 4-4"/></svg>
        <span><b>Offline guarantee:</b> <code>whisper.cpp</code> + local Qwen3-4B — nothing leaves this machine when Offline is selected.</span>
        <span class="pill ok">16 GB+ RAM</span>
      </section>
    </div>

    <aside class="card s3-preview" aria-label="Live subtitle appearance preview">
      <div class="pv-head">
        <div><div class="mlabel">LIVE PREVIEW</div><div class="pv-title">Subtitle appearance</div></div>
        <span class="pill ok"><span class="dot"></span>Updates instantly</span>
      </div>

      <div class="pv-frame">
        {ink_scene_svg("s3")}
        <div class="frame-chip">Preview · ZH → EN</div>
        <div class="as-badge">library subs</div>
        <div class="as-overlay">
          <div class="as-stack">
            <div class="cue-group"><span class="as-src">灯还亮着，说明他还没有走。</span><span class="as-dst">The lantern is still lit — he hasn’t left yet.</span></div>
          </div>
        </div>
      </div>

      <div class="pv-sec">
        <div class="mlabel">THEME PRESET</div>
        <div class="theme-row">
          <div class="th frosted on"><span class="chk">✓</span><span class="ts">字幕 Subtitles</span><small>Frosted Pill</small></div>
          <div class="th outline"><span class="ts">字幕 Subtitles</span><small>Cinema Outline</small></div>
          <div class="th contrast"><span class="ts">字幕 Subtitles</span><small>High-Contrast Box</small></div>
        </div>
      </div>

      <div class="pv-sec">
        <div class="mlabel">BILINGUAL MODE</div>
        <div class="bi-seg"><span class="on">Above</span><span>Below</span><span>Off</span></div>
      </div>

      <div class="pv-sec">
        <div class="pslider">
          <div class="top"><span class="mlabel">FONT SIZE</span><b>100%</b></div>
          <div class="bar"><i style="width:33.3%"></i><em style="left:33.3%"></em></div>
        </div>
        <div class="pslider" style="margin-top:9px">
          <div class="top"><span class="mlabel">VERTICAL POSITION</span><b>7.5%</b></div>
          <div class="bar"><i style="width:20.5%"></i><em style="left:20.5%"></em></div>
        </div>
      </div>

      <div class="toggle-row">
        <span class="lbl">Captions visible (CC)</span>
        <kbd>Alt+Shift+C</kbd>
        <span class="switch"><i></i></span>
      </div>

      <div class="pv-note">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#6ee7a8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 5 6v5c0 4.4 2.9 8.3 7 9.5 4.1-1.2 7-5.1 7-9.5V6l-7-3Z"/></svg>
        <span>Same Shadow DOM renderer as the in-page overlay · zero idle CPU.</span>
      </div>
    </aside>
  </div>
</main>'''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — Settings</title>
<style>{COMMON_CSS}{S3_CSS}</style></head>
<body>{html_body}</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Scene 4 — Small promo tile 440x280
# ─────────────────────────────────────────────────────────────────────────────

S4_CSS = """
html, body { width: 440px; height: 280px; }
body {
  background:
    radial-gradient(300px 200px at 8% 0%, rgba(255,180,84,.24), transparent 66%),
    radial-gradient(320px 220px at 100% 100%, rgba(110,231,168,.14), transparent 62%),
    #07090e;
}
.ps { width: 440px; height: 280px; padding: 21px 24px 18px; display: flex; flex-direction: column; position: relative; overflow: hidden; }
.ps::before {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background-image: linear-gradient(rgba(255,255,255,.03) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.03) 1px, transparent 1px);
  background-size: 44px 44px;
  -webkit-mask-image: radial-gradient(320px 220px at 22% 0%, #000, transparent 85%);
  mask-image: radial-gradient(320px 220px at 22% 0%, #000, transparent 85%);
}
.ps > * { position: relative; }
.ps-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.ps-brand { display: flex; align-items: center; gap: 11px; }
.ps-name { font-size: 34px; font-weight: 800; letter-spacing: -.035em; color: #fff; line-height: 1; }
.ps-tag { margin-top: 9px; font-size: 14.5px; font-weight: 520; color: #cfd8e5; letter-spacing: -.005em; }
.ps-tag b { color: #ffd08a; font-weight: 650; }
.ps-frame {
  margin-top: 12px; height: 104px; border-radius: 13px; overflow: hidden; position: relative;
  border: 1px solid rgba(255,255,255,.13);
  background: linear-gradient(160deg, #122530 0%, #081118 48%, #04080d 100%);
  box-shadow: 0 16px 36px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.07);
}
.ps-frame svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.ps-frame .lamp {
  position: absolute; right: 44px; top: 13px; width: 82px; height: 82px; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,200,120,.75) 0%, rgba(255,180,84,.26) 34%, transparent 68%);
}
.ps-frame .lamp::after { content: ""; position: absolute; left: 33px; top: 29px; width: 12px; height: 16px; border-radius: 50%; background: #ffb454; box-shadow: 0 0 14px rgba(255,180,84,.7); }
.ps-sub { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 5px; padding-top: 6px; }
.ps-line1 {
  font-size: 15.5px; font-weight: 650; color: #fff; letter-spacing: .005em;
  background: rgba(8,10,14,.76); border-radius: 8px; padding: 5px 11px;
  text-shadow: 0 1px 3px rgba(0,0,0,.95), 0 0 14px rgba(255,180,84,.28);
  box-shadow: 0 4px 18px rgba(0,0,0,.4);
}
.ps-line1 .gold { color: #ffd479; }
.ps-line1 .sep { color: #8b97a9; margin: 0 3px; font-weight: 500; }
.ps-line2 {
  font: 600 9.5px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .06em; color: #ffd08a;
  background: rgba(8,10,14,.62); border-radius: 6px; padding: 4px 8px;
  text-shadow: 0 1px 2px rgba(0,0,0,.9);
}
.ps-foot { margin-top: auto; display: flex; align-items: center; justify-content: space-between; gap: 8px; font: 600 8.5px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .09em; color: #788496; text-transform: uppercase; }
.ps-foot .ok { color: #6ee7a8; }
"""


def build_promo_small(hero: str) -> str:
    body = f'''<div class="ps">
  <div class="ps-top">
    <div class="ps-brand"><span class="mark lg">{logo(24)}</span><span class="ps-name">All Subs</span></div>
    <span class="verpill">v0.5.0</span>
  </div>
  <div class="ps-tag">Bilingual captions for <b>web video</b>.</div>
  <div class="ps-frame">
    <svg viewBox="0 0 392 104" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <defs>
        <linearGradient id="psf" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d1e27"/><stop offset="1" stop-color="#04090e"/></linearGradient>
      </defs>
      <rect width="392" height="104" fill="url(#psf)"/>
      <path d="M0 78 Q60 44 130 68 Q200 36 270 70 Q330 48 392 72 L392 104 L0 104 Z" fill="#0a141b"/>
      <path d="M0 90 Q90 70 180 86 Q280 68 392 88 L392 104 L0 104 Z" fill="#050b10"/>
      <g stroke="#cfe6ef" stroke-width="1" stroke-linecap="round" opacity=".22">
        <line x1="40" y1="12" x2="34" y2="30"/><line x1="84" y1="6" x2="78" y2="24"/><line x1="132" y1="18" x2="126" y2="38"/>
        <line x1="210" y1="8" x2="204" y2="26"/><line x1="262" y1="16" x2="256" y2="36"/><line x1="336" y1="10" x2="330" y2="28"/>
        <line x1="368" y1="22" x2="362" y2="42"/><line x1="20" y1="32" x2="14" y2="50"/>
      </g>
    </svg>
    <div class="lamp"></div>
    <div class="ps-sub">
      <div class="ps-line1"><span class="gold">Retrieve first</span><span class="sep">·</span>Local AI fallback</div>
      <div class="ps-line2">2–8 s · $0 &nbsp;→&nbsp; Whisper + DeepSeek ~$0.02–0.04 / film</div>
    </div>
  </div>
  <div class="ps-foot"><span>Chrome MV3 · macOS engine</span><span class="ok">MIT · 0 FPS idle</span></div>
</div>'''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — Promo tile</title>
<style>{COMMON_CSS}{S4_CSS}</style></head>
<body>{body}</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Scene 5 — Marquee promo tile 1400x560
# ─────────────────────────────────────────────────────────────────────────────

S5_CSS = """
html, body { width: 1400px; height: 560px; }
.pm {
  width: 1400px; height: 560px; padding: 40px 48px; position: relative; overflow: hidden;
  display: grid; grid-template-columns: minmax(0, 1fr) 600px; gap: 40px; align-items: center;
}
.pm-left { min-width: 0; }
.pm-brandrow { display: flex; align-items: center; gap: 10px; }
.pm-brandrow .mark { width: 32px; height: 32px; border-radius: 9px; }
.pm-brand { font-size: 18px; font-weight: 760; letter-spacing: -.015em; color: #fff; }
.pm-kicker {
  margin-top: 21px; font: 600 10.5px/1.3 ui-monospace, "SF Mono", Menlo, monospace;
  letter-spacing: .13em; text-transform: uppercase; color: #ffd08a;
}
.pm-h1 {
  margin: 12px 0 13px; font-size: 52px; line-height: 1.035; font-weight: 790;
  letter-spacing: -.037em; color: #fff; max-width: 620px;
}
.pm-h1 .gold { color: #ffc47a; }
.pm-sub { margin: 0; font-size: 14.5px; line-height: 1.6; color: #a7b1c0; max-width: 545px; }
.pm-sub b { color: #eef2f8; font-weight: 620; }
.pm-pills { margin-top: 19px; display: flex; flex-direction: column; align-items: flex-start; gap: 7px; }
.hl-pill {
  display: inline-flex; align-items: center; gap: 9px; padding: 7px 13px 7px 7px; border-radius: 999px;
  background: rgba(255,255,255,.035); border: 1px solid rgba(255,255,255,.1);
  font-size: 12px; color: #a7b1c0;
}
.hl-pill .hp-ico { width: 21px; height: 21px; border-radius: 50%; display: grid; place-items: center; font: 700 9.5px/1 ui-monospace, Menlo, monospace; flex: none; }
.hl-pill b { color: #fff; font-weight: 680; }
.hl-pill.accent { border-color: rgba(255,180,84,.26); }
.hl-pill.accent .hp-ico { background: rgba(255,180,84,.15); color: #ffd08a; }
.hl-pill.accent b { color: #ffd08a; }
.hl-pill.ok { border-color: rgba(110,231,168,.24); }
.hl-pill.ok .hp-ico { background: rgba(110,231,168,.13); color: #6ee7a8; }
.hl-pill.ok b { color: #6ee7a8; }
.hl-pill.blue { border-color: rgba(124,180,255,.22); }
.hl-pill.blue .hp-ico { background: rgba(124,180,255,.13); color: #9cc8ff; }
.hl-pill.blue b { color: #9cc8ff; }
.pm-foot { margin-top: 15px; font: 500 10px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #6f7b8d; letter-spacing: .02em; }

.pm-visual { position: relative; width: 600px; height: 476px; flex: none; }
.pm-glow-a { position: absolute; left: -60px; top: -70px; width: 480px; height: 380px; background: radial-gradient(closest-side, rgba(255,180,84,.16), transparent); pointer-events: none; }
.pm-glow-b { position: absolute; right: -50px; bottom: -80px; width: 460px; height: 380px; background: radial-gradient(closest-side, rgba(110,231,168,.1), transparent); pointer-events: none; }
.pm-frame {
  position: absolute; top: 4px; left: 0; width: 600px; height: 330px; border-radius: 16px; overflow: hidden;
  background: #000; border: 1px solid rgba(255,255,255,.15);
  box-shadow: 0 34px 86px rgba(0,0,0,.62), 0 0 0 1px rgba(255,255,255,.03);
}
.pm-frame img { width: 100%; height: 100%; object-fit: cover; object-position: 50% 42%; display: block; }
.pm-frame .scrim {
  position: absolute; inset: 0; z-index: 1;
  background-image:
    linear-gradient(180deg, rgba(4,6,11,.38) 0%, rgba(4,6,11,0) 18%),
    linear-gradient(to top, rgba(8,10,14,.992) 0%, rgba(8,10,14,.975) 62%, rgba(8,10,14,.90) 76%, rgba(8,10,14,0) 100%);
  background-size: 100% 100%, 100% 44%;
  background-position: top, bottom;
  background-repeat: no-repeat;
}
.pm-frame .as-stack { margin-bottom: 10.5%; }
.pm-frame .as-overlay { --ofs: 16px; }
.pm-frame .as-badge { top: 10px; right: 10px; font-size: 8.5px; padding: 5px 7px; }
.pm-frame .frame-chip { top: 10px; left: 10px; font-size: 8px; padding: 5px 7px; }
.pm-frame .pbar { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: rgba(255,255,255,.16); z-index: 4; }
.pm-frame .pbar i { display: block; height: 100%; width: 46%; background: #ffb454; }

.pm-panel {
  position: absolute; right: 0; bottom: 0; width: 256px; height: 170px; padding: 10px 11px 9px;
  background: rgba(11,14,21,.975); border: 1px solid rgba(255,255,255,.15); border-radius: 14px;
  box-shadow: 0 26px 64px rgba(0,0,0,.7), inset 0 1px 0 rgba(255,255,255,.06);
  display: flex; flex-direction: column; gap: 6px; z-index: 5; overflow: hidden;
}
.pp-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; height: 20px; }
.pp-brand { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 730; color: #fff; }
.pp-brand .mark { width: 20px; height: 20px; border-radius: 6px; }
.pp-brand .verpill { font-size: 7.5px; padding: 4px 5px; }
.pp-live { display: inline-flex; align-items: center; gap: 4px; font: 600 8px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; }
.pp-prov { display: flex; align-items: center; justify-content: space-between; gap: 6px; background: linear-gradient(100deg, rgba(255,180,84,.11), rgba(255,180,84,.02)); border: 1px solid rgba(255,180,84,.26); border-radius: 8px; padding: 6px 7px; height: 28px; }
.pp-prov .l { display: inline-flex; align-items: center; gap: 5px; font: 700 9px/1 ui-monospace, Menlo, monospace; color: #ffd08a; white-space: nowrap; }
.pp-prov .r { font: 600 8px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; white-space: nowrap; }
.pp-timing { display: flex; flex-direction: column; gap: 4px; }
.pp-trow { display: flex; align-items: center; justify-content: space-between; }
.pp-read { font: 700 8.5px/1 ui-monospace, Menlo, monospace; color: #6ee7a8; }
.pp-nudges { display: flex; gap: 3px; }
.pp-nudges span { flex: 1; text-align: center; font: 600 7.5px/1 ui-monospace, Menlo, monospace; color: #dce3ef; background: #131821; border: 1px solid rgba(255,255,255,.09); border-radius: 5px; padding: 5px 0; }
.pp-acts { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; }
.pp-acts span { text-align: center; font: 650 8.5px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; padding: 6px 4px; border-radius: 6px; }
.pp-acts .a { background: rgba(255,180,84,.12); border: 1px solid rgba(255,180,84,.34); color: #ffd08a; }
.pp-acts .b { background: #131821; border: 1px solid rgba(255,255,255,.13); color: #dce3ef; }
.pp-foot { margin-top: auto; display: flex; justify-content: space-between; font: 500 7.5px/1 ui-monospace, Menlo, monospace; color: #6f7b8d; }
"""


def build_promo_marquee(hero: str) -> str:
    body = f'''<div class="pm">
  <div class="pm-left">
    <div class="pm-brandrow">
      <span class="mark">{logo(19)}</span>
      <span class="pm-brand">All Subs</span>
      <span class="verpill">v0.5.0</span>
      <span class="pill">MIT</span>
    </div>
    <div class="pm-kicker">Chrome MV3 extension + local macOS engine</div>
    <h1 class="pm-h1">Captions for the video <span class="gold">nobody subtitled.</span></h1>
    <p class="pm-sub">Checks existing subtitles first — <b>2–8 s, $0</b>. Runs local Whisper + prefix-cached translation only when nothing usable exists. <b>Zero idle browser CPU.</b></p>
    <div class="pm-pills">
      <span class="hl-pill accent"><span class="hp-ico">1</span><b>2–8 s · $0</b><span>Retrieve existing tracks first</span></span>
      <span class="hl-pill ok"><span class="hp-ico">2</span><b>~$0.02–0.04</b><span>Local Whisper + prefix-cached DeepSeek</span></span>
      <span class="hl-pill blue"><span class="hp-ico">3</span><b>0 FPS idle</b><span>100% authenticated loopback boundary</span></span>
    </div>
    <div class="pm-foot">github.com/mattdani21/all-subs &nbsp;·&nbsp; interactive demo in your browser</div>
  </div>

  <div class="pm-visual">
    <div class="pm-glow-a"></div>
    <div class="pm-glow-b"></div>
    <div class="pm-frame">
      <img src="{hero}" alt="Shadow (2018) film frame">
      <div class="scrim"></div>
      <div class="frame-chip">Shadow (2018) · bilibili.tv</div>
      <div class="as-badge">library subs</div>
      <div class="as-overlay">
        <div class="as-stack">
          <div class="cue-group"><span class="as-src">灯还亮着，说明他还没有走。</span><span class="as-dst">The lantern is still lit — he hasn’t left yet.</span></div>
        </div>
      </div>
      <div class="pbar"><i></i></div>
    </div>

    <div class="pm-panel">
      <div class="pp-head">
        <span class="pp-brand"><span class="mark">{logo(12)}</span>All Subs <span class="verpill">v0.5.0</span></span>
        <span class="pp-live"><span class="dot"></span>Connected</span>
      </div>
      <div class="pp-prov">
        <span class="l"><span class="dot"></span>library · Wyzie</span>
        <span class="r">94.2% · PASS</span>
      </div>
      <div class="pp-timing">
        <div class="pp-trow"><span class="mlabel" style="font-size:7.5px">TIMING NUDGE</span><span class="pp-read">+0.0 s</span></div>
        <div class="pp-nudges"><span>−0.5s</span><span>−0.1s</span><span>+0.1s</span><span>+0.5s</span><span>0s</span></div>
      </div>
      <div class="pp-acts"><span class="a">Check sync</span><span class="b">Export .vtt</span></div>
      <div class="pp-foot"><span>0600 Bearer · /pair</span><span>Loopback only</span></div>
    </div>
  </div>
</div>'''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — Marquee</title>
<style>{COMMON_CSS}{S5_CSS}</style></head>
<body>{body}</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Rendering & verification
# ─────────────────────────────────────────────────────────────────────────────


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return candidate
    raise RuntimeError(
        "Google Chrome was not found. Set CHROME=/path/to/chrome and re-run."
    )


def png_size(path: Path) -> tuple[int, int]:
    with open(path, "rb") as fh:
        head = fh.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path.name} is not a valid PNG file")
    return struct.unpack(">II", head[16:24])


def normalise_png(path: Path, width: int, height: int) -> None:
    """Force exact dimensions if headless Chrome produced a slightly different viewport."""
    got = png_size(path)
    if got == (width, height):
        return
    sips = shutil.which("sips")
    if sips:
        proc = subprocess.run(
            [sips, "-z", str(height), str(width), str(path)],
            capture_output=True, text=True,
        )
        if proc.returncode == 0 and path.is_file() and png_size(path) == (width, height):
            return
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        tmp = path.with_name(path.stem + ".norm.png")
        proc = subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", str(path),
             "-vf", f"scale={width}:{height}:flags=lanczos", "-frames:v", "1", str(tmp)],
            capture_output=True, text=True,
        )
        if proc.returncode == 0 and tmp.is_file():
            tmp.replace(path)
            if png_size(path) == (width, height):
                return
    raise RuntimeError(f"Could not normalise {path.name}: got {got}, want {(width, height)}")


def render_scene(html: str, filename: str, width: int, height: int, chrome: str) -> tuple[int, int]:
    out = (ROOT / filename).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="allsubs-store-") as tmp:
        tmpdir = Path(tmp)
        page = tmpdir / "scene.html"
        page.write_text(html, encoding="utf-8")
        profile = tmpdir / "profile"
        cmd = [
            chrome,
            "--headless=new",
            f"--screenshot={out}",
            f"--window-size={width},{height}",
            "--force-device-scale-factor=1",
            "--hide-scrollbars",
            "--force-color-profile=srgb",
            "--disable-extensions",
            "--disable-background-networking",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={profile}",
            "--allow-file-access-from-files",
            page.as_uri(),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Chrome timed out rendering {filename}") from exc
        if not out.is_file():
            raise RuntimeError(
                f"Chrome did not write {filename} (exit {proc.returncode}): {proc.stderr[-600:]}"
            )
    if png_size(out) != (width, height):
        before = png_size(out)
        normalise_png(out, width, height)
        print(f"  normalised {filename}: {before[0]}x{before[1]} -> {width}x{height}", flush=True)
    got = png_size(out)
    if got != (width, height):
        raise RuntimeError(f"{filename}: got {got}, want {(width, height)}")
    return got


def main() -> int:
    chrome = find_chrome()
    hero = hero_data_uri()
    builders = {
        "screenshot-1-overlay-1280x800.png": build_screenshot_1,
        "screenshot-2-transcript-1280x800.png": build_screenshot_2,
        "screenshot-3-settings-1280x800.png": build_screenshot_3,
        "promo-small-440x280.png": build_promo_small,
        "promo-marquee-1400x560.png": build_promo_marquee,
    }
    print(f"Rendering 5 Chrome Web Store assets with {chrome}", flush=True)
    for filename, width, height in TARGETS:
        html = builders[filename](hero)
        render_scene(html, filename, width, height, chrome)
        w, h = png_size(ROOT / filename)
        print(f"  verified {filename}  {w}x{h}", flush=True)
    print("All 5 CWS store assets verified at exact dimensions!", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - CLI surface
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
