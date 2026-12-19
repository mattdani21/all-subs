#!/usr/bin/env python3
"""Render the 18-second All Subs v0.5.0 product showcase (MP4 + GIF).

Six captioned 1280x720 beats (3 s each) are rendered deterministically as PNG
frames through headless Google Chrome over the DevTools protocol, then encoded
with ffmpeg (0.35 s xfade crossfades, H.264 MP4 + palette-optimized GIF).

    python3 docs/media/record_showcase.py

Stdlib only. Requires Google Chrome (or Chromium) and ffmpeg on PATH.
Set CHROME=/path/to/chrome to override Chrome discovery.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_MP4 = HERE / "demo-clip.mp4"
OUT_GIF = HERE / "demo-clip.gif"

W, H = 1280, 720
BEATS = 6
FPS = 24
FRAMES_PER_BEAT = 81          # 3.375 s at 24 fps; xfade overlaps 0.35 s
XFADE = 0.35
BEAT_STEP = 3.0
TRANSITION_OFFSETS = [BEAT_STEP * i - XFADE for i in range(1, BEATS)]
TOTAL_SECONDS = 18.0
GIF_FPS = 10
MIN_MEDIA_BYTES = 50 * 1024
MP4_MAX_BYTES = 4 * 1024 * 1024
GIF_MAX_BYTES = 3_500_000
MIN_DURATION = 15.0
MAX_DURATION = 25.0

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


def rain_svg(count: int = 44, seed: int = 5, w: int = 820, h: int = 340) -> str:
    parts = []
    for i in range(count):
        x = (i * 53 + seed * 17) % (w + 40) - 20
        y = (i * 37 + seed * 29) % h - 24
        length = 22 + (i * 13) % 26
        op = 0.14 + ((i * 7) % 10) * 0.022
        parts.append(
            f'<line x1="{x}" y1="{y}" x2="{x - length * 0.24:.1f}" '
            f'y2="{y + length}" stroke-opacity="{op:.2f}"/>'
        )
    return "".join(parts)


def ink_scene_svg(prefix: str) -> str:
    """Atmospheric ink-wash rain & lantern scene (800x440 logical, slice-fitted)."""
    rain = rain_svg(46, 5)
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
  <circle class="lantern-glow" cx="626" cy="228" r="96" fill="url(#{prefix}lantern)"/>
  <ellipse cx="626" cy="238" rx="13" ry="17" fill="#ffb454"/>
  <ellipse cx="621" cy="231" rx="5" ry="9" fill="#ffe0a8" opacity=".82"/>
  <rect x="620" y="219" width="12" height="4" fill="#1a0f06"/>
  <rect x="621" y="254" width="10" height="4" fill="#1a0f06"/>
  <g class="rainG" stroke="#cfe6ef" stroke-width="1.25" stroke-linecap="round">{rain}</g>
  <rect y="176" width="800" height="264" fill="url(#{prefix}scrim)"/>
</svg>'''


def player_controls(now: str, total: str, pct: float, cc: str = "CC · EN", fill_id: str = "") -> str:
    fill_attr = f' id="{fill_id}"' if fill_id else ""
    return f'''<div class="pctrl">
  <span class="pbtn"><svg width="9" height="9" viewBox="0 0 12 12" fill="#140e06"><path d="M2.5 1.4v9.2L10.6 6z"/></svg></span>
  <span class="ptime mono">{now} <em>/</em> {total}</span>
  <span class="ptrack"><span class="pfill"{fill_attr} style="width:{pct:.1f}%"><i class="pthumb"></i></span></span>
  <span class="pchip mono">{cc}</span>
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#a7b1c0" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4Z"/><path d="M16 8.5a5 5 0 0 1 0 7"/></svg>
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#788496" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>
</div>'''


BEAT_META = {
    1: ("01 / 06", "1 · Retrieve existing human subtitles first — 2.4 s, $0", "BEAT 01 / 06 · 2.4 s · $0"),
    2: ("02 / 06", "2 · Dual-speaker bilingual Shadow DOM overlay — 0 FPS idle CPU", "BEAT 02 / 06 · 2 active cues · 0 FPS idle"),
    3: ("03 / 06", "3 · Searchable transcript with click-to-seek & live style presets", "BEAT 03 / 06 · search · click · seek"),
    4: ("04 / 06", "4 · Four validation gates stop wrong cuts & rain hallucinations", "BEAT 04 / 06 · gate 1 reject · gate 2 drop"),
    5: ("05 / 06", "5 · 1-to-1 Check sync fixes constant offsets & PAL/NTSC drift", "BEAT 05 / 06 · 1-to-1 match · MAD 0.14 s"),
    6: ("06 / 06", "6 · Zero-engine drop: play local .srt / .vtt instantly — offline", "BEAT 06 / 06 · retrieve first · open source"),
}


def beat_1_html() -> str:
    return f'''<section class="beat" data-beat="1">
  <div class="b1-grid">
    <div class="card player">
      <div class="film b1-film">
        {ink_scene_svg("b1")}
        <div class="film-shade"></div>
        <div class="frame-chip mono">INK &amp; RAIN · ILLUSTRATIVE SIMULATION</div>
        <div class="as-badge mono">LIBRARY SUBS</div>
        <div class="as-overlay">
          <div class="as-stack">
            <div class="cue-group"><span class="as-src">我听见的是水声，不是钟声。</span><span class="as-dst">What I hear is water, not a bell.</span></div>
          </div>
        </div>
      </div>
      {player_controls("00:05", "00:36", 13.9)}
    </div>
    <aside class="card panel">
      <div class="p-head">
        <div class="p-brand">
          <span class="mark lg">{logo(18)}</span>
          <div><div class="p-name">All Subs</div><div class="mlabel">CONTROL PANEL · v0.5.0</div></div>
        </div>
        <span class="pill ok"><span class="dot"></span>Connected</span>
      </div>
      <div class="route-hero">
        <div class="hero-top"><span class="mlabel amber-text">ROUTE 1 · RETRIEVE FIRST</span><span class="pill ok"><span class="dot"></span>94.2% PASS</span></div>
        <div class="chain">Wikidata <span class="arr">→</span> IMDb <span class="arr">→</span> Wyzie</div>
        <div class="gate-line"><span>Coverage Gate</span><b>94.2% PASS</b><span class="mono">band 70–105%</span></div>
        <div class="gate-meter"><i class="gate-safe"></i><i class="gate-fill" id="b1-gate-fill"></i><i class="gate-mark" id="b1-gate-mark"></i></div>
        <div class="hero-metrics">
          <div><b>2.4 s</b><small>retrieval latency</small></div>
          <div><b>$0</b><small>model cost</small></div>
          <div><b>14</b><small>human cues overlaid</small></div>
        </div>
      </div>
      <div class="trace">
        <div class="trace-row" data-step="0"><span class="tick">✓</span><span class="t-main"><b>Wikidata lookup</b><small>cleaned title + year</small></span><span class="t-meta mono">0.3 s</span></div>
        <div class="trace-row" data-step="1"><span class="tick">✓</span><span class="t-main"><b>IMDb match</b><small>exact title + year match</small></span><span class="t-meta mono">0.2 s</span></div>
        <div class="trace-row" data-step="2"><span class="tick">✓</span><span class="t-main"><b>Wyzie fetch</b><small>zh → en human-authored track</small></span><span class="t-meta mono">0.9 s</span></div>
        <div class="trace-row" data-step="3"><span class="tick">✓</span><span class="t-main"><b>Parse + coverage gate</b><small>94.2% of runtime · 70–105% PASS</small></span><span class="t-meta ok mono">1.0 s</span></div>
      </div>
      <p class="note">Retrieval runs first. AI runs only when no usable track exists — or when you click <b>Use AI instead</b>.</p>
      <div class="panel-foot mono"><span>127.0.0.1:8765</span><span>Bearer token · loopback only</span></div>
    </aside>
  </div>
</section>'''


def beat_2_html() -> str:
    return f'''<section class="beat" data-beat="2">
  <div class="b2-grid">
    <div class="card player">
      <div class="film b2-film">
        {ink_scene_svg("b2")}
        <div class="film-shade"></div>
        <div class="frame-chip mono">Ink &amp; Rain · 00:04.8 · dual-speaker overlap</div>
        <div class="as-badge mono">LIBRARY SUBS</div>
        <div class="as-overlay">
          <div class="as-stack">
            <div class="cue-group" id="b2-cue1"><span class="as-src">你听见了吗？钟楼已经过了三更。</span><span class="as-dst">Did you hear that? The bell tower has struck the third watch.</span></div>
            <div class="cue-group" id="b2-cue2"><span class="as-src">我听见的是水声，不是钟声。</span><span class="as-dst">What I hear is water, not a bell.</span></div>
          </div>
        </div>
      </div>
      {player_controls("00:05", "00:36", 13.3)}
    </div>
    <div class="b2-rail">
      <div class="card stat-card">
        <div class="row-between"><span class="mlabel">LIVE OVERLAY · SHADOW DOM</span><span class="pill ok"><span class="dot"></span>0 network</span></div>
        <div class="fps-row"><b id="b2-fps">0 FPS</b><span>idle browser CPU<small>ResizeObserver + requestVideoFrameCallback only while playing</small></span></div>
        <div class="mini-stats">
          <div><b>2</b><small>simultaneous speakers</small></div>
          <div><b>0</b><small>merged or clipped cues</small></div>
        </div>
        <div class="chip-row"><span class="pill accent"><span class="dot"></span>LIBRARY SUBS</span><span class="pill">Shadow DOM isolated</span><span class="pill">vertical stack</span></div>
      </div>
      <div class="card speakers-card">
        <div class="mlabel">SPEAKERS IN THIS FRAME · OVERLAPPING @ 00:04.8</div>
        <div class="speaker-row">
          <span class="spk-dot a" id="b2-dot1"></span>
          <div class="spk-body">
            <div class="spk-head"><b>Speaker A</b><span class="mono">00:02.8 → 00:04.9</span></div>
            <div class="spk-src">你听见了吗？钟楼已经过了三更。</div>
            <div class="spk-dst">Did you hear that? The bell tower has struck the third watch.</div>
          </div>
        </div>
        <div class="speaker-row">
          <span class="spk-dot b" id="b2-dot2"></span>
          <div class="spk-body">
            <div class="spk-head"><b>Speaker B</b><span class="mono">00:04.4 → 00:06.2</span></div>
            <div class="spk-src">我听见的是水声，不是钟声。</div>
            <div class="spk-dst">What I hear is water, not a bell.</div>
          </div>
        </div>
        <div class="overlap-note mono"><span class="dot amber"></span>Overlap window 00:04.4 → 00:04.9 · 2 active cues rendered, 0 clipped</div>
      </div>
      <div class="card strip-card">
        <b>Two speakers. Two cue groups. One clean stack.</b>
        <span>Golden source above white translation — independent bilingual stacks, never merged, never clipped.</span>
      </div>
    </div>
  </div>
</section>'''


def beat_3_html() -> str:
    return f'''<section class="beat" data-beat="3">
  <div class="b3-grid">
    <div class="b3-left">
      <div class="card player b3-player">
        <div class="film b3-film">
          {ink_scene_svg("b3")}
          <div class="film-shade"></div>
          <div class="frame-chip mono">Ink &amp; Rain · 00:06.4 · clicked from transcript</div>
          <div class="as-badge mono">LIBRARY SUBS</div>
          <div class="as-overlay">
            <div class="as-stack">
              <div class="cue-group"><span class="as-src">灯还亮着，说明他还没有走。</span><span class="as-dst">The lantern is still lit — he hasn’t left yet.</span></div>
            </div>
          </div>
        </div>
        {player_controls("00:06", "00:36", 17.8, "CC · EN", "b3-progress")}
      </div>
      <div class="card presets-card">
        <div class="row-between"><span class="mlabel">LIVE STYLE PRESETS · OVERLAY UPDATES INSTANTLY</span><span class="pill"><span class="mono">Alt+Shift+C</span> toggle</span></div>
        <div class="preset-row">
          <span class="preset on">Frosted Pill</span>
          <span class="preset">Cinema Outline</span>
          <span class="preset">High-Contrast</span>
        </div>
        <div class="sliders">
          <div class="slider"><span>Font size <b>100%</b></span><i style="--w:42%"></i></div>
          <div class="slider"><span>Position <b>7.5%</b></span><i style="--w:24%"></i></div>
        </div>
      </div>
    </div>
    <aside class="card drawer">
      <div class="dr-head">
        <div><div class="dr-title">Searchable Transcript</div><div class="mlabel">INK &amp; RAIN · ZH → EN · 14 CUES</div></div>
        <span class="pill ok">0 network</span>
      </div>
      <div class="dr-search">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#ffd08a" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m16.5 16.5 4 4"/></svg>
        <span class="q">lantern</span>
        <span class="match-count mono">3 matches</span>
        <span class="kbd">/</span>
      </div>
      <div class="filter-row">
        <span class="filter on">All</span><span class="filter">Original</span><span class="filter">Translation</span>
        <span class="filter-note mono">click any line → seeks player</span>
      </div>
      <div class="tr-list">
        <div class="tr-row active" id="b3-row1">
          <div class="tr-time mono">00:06.4</div>
          <div class="tr-lines"><div class="tr-src">灯还亮着，说明他还没有走。</div><div class="tr-dst">The <mark>lantern</mark> is still lit — he hasn’t left yet.</div></div>
          <div class="tr-action mono">SEEK ↵</div>
        </div>
        <div class="tr-row">
          <div class="tr-time mono">00:13.0</div>
          <div class="tr-lines"><div class="tr-src">那就别说了。把灯递给我。</div><div class="tr-dst">Then say nothing. Pass me the <mark>lantern</mark>.</div></div>
          <div class="tr-action mono"></div>
        </div>
        <div class="tr-row">
          <div class="tr-time mono">00:25.0</div>
          <div class="tr-lines"><div class="tr-src">桥尽头的灯笼，一盏一盏灭了。</div><div class="tr-dst">At the end of the bridge, the <mark>lanterns</mark> are going out one by one.</div></div>
          <div class="tr-action mono"></div>
        </div>
        <div class="search-summary">
          <span class="mlabel">3 OF 14 CUES MATCH “LANTERN”</span>
          <span>Filters original + translated dialogue as you type · active cue follows the playhead</span>
        </div>
      </div>
      <div class="seek-card">
        <div class="row-between"><span class="mlabel">CLICK-TO-SEEK · INSTANT</span><span class="pill accent">active cue 00:06.4</span></div>
        <div class="scrub"><i id="b3-scrub-fill" style="width:17.8%"></i><span id="b3-scrub-mark" style="left:17.8%"></span></div>
        <div class="seek-bottom"><span>Clicked row → playhead jumped to <b>00:06.4</b></span><span class="mono">17.8% · 36 s clip</span></div>
      </div>
    </aside>
  </div>
</section>'''


def beat_4_html() -> str:
    return f'''<section class="beat" data-beat="4">
  <div class="fillcol">
    <div class="card gate-rail">
      <span class="mlabel">FOUR VALIDATION GATES · EVERY CUE PASSES BEFORE DISPLAY</span>
      <div class="rail-items">
        <span class="rail-item bad"><b>01</b> Coverage <em>REJECT</em></span>
        <span class="rail-item bad"><b>02</b> Silence &amp; Speech-Rate <em>DROP</em></span>
        <span class="rail-item warn"><b>03</b> 1-to-1 Sync &amp; Drift <em>FIT</em></span>
        <span class="rail-item ok"><b>04</b> Cloud 402 Failover <em>FALLBACK</em></span>
      </div>
    </div>
    <div class="gate-grid">
      <div class="card gate-card bad">
        <div class="gate-head"><span class="gate-tag">GATE 1 · COVERAGE</span><span class="verdict-stamp bad">REJECT</span></div>
        <div class="gate-title">Wrong-cut candidate</div>
        <div class="gate-sub">A heist film’s subtitles matched a 116-min feature — the last line lands 22 min after the credits.</div>
        <div class="gate-metric-row">
          <div><span class="big-num bad">119%</span><span class="big-comp"> &gt; 105%</span></div>
          <div class="metric-note"><b>138 min ÷ 116 min</b><span>+22 min past the credits</span></div>
        </div>
        <div class="cov-viz">
          <div class="cov-track">
            <span class="cov-safe"></span>
            <i class="cov-fill" id="b4-cov-fill"></i>
            <i class="cov-marker" id="b4-cov-marker"></i>
          </div>
          <div class="cov-labels mono"><span>0%</span><span>safe 70–105%</span><span id="b4-cov-label">119% REJECTED</span></div>
        </div>
        <div class="gate-facts"><span>Track 138 min</span><span>Film 116 min</span><span>Safe band 70–105%</span></div>
        <div class="evidence">
          <div><span class="ev-k">Candidate</span><span>Library track ends 138:00 for a 116:00 film</span></div>
          <div><span class="ev-k">Gate</span><span>138 ÷ 116 = 119.0% · ceiling 105% exceeded</span></div>
          <div><span class="ev-k">Fallback</span><span>Discard track → next library result or selected AI mode</span></div>
        </div>
        <div class="gate-verdict">Wrong-cut track discarded — <b>0 mismatched cues</b> shown. Fallback → next library result or selected AI mode.</div>
      </div>
      <div class="card gate-card bad">
        <div class="gate-head"><span class="gate-tag">GATE 2 · SILENCE &amp; SPEECH-RATE</span><span class="verdict-stamp bad">DROP</span></div>
        <div class="gate-title">Whisper rain hallucination</div>
        <div class="gate-sub">Rain and score produce phantom dialogue; silence is skipped before Whisper even runs.</div>
        <div class="hallucination">“Thank you for watching”</div>
        <div class="gate-metric-row">
          <div><span class="big-num bad">0.6</span><span class="big-comp"> chars/s</span></div>
          <div class="metric-note"><b>78% silent</b><span>threshold 1.2 chars/s · 0.6 &lt; 1.2</span></div>
        </div>
        <div class="bars-viz">
          <div class="bar-row"><span>Speech rate</span><div class="meter"><i class="fill bad" id="b4-rate-fill"></i><i class="mark" style="left:80%"></i></div><b>0.6 chars/s</b></div>
          <div class="bar-row"><span>Silence</span><div class="meter"><i class="fill gray" id="b4-silence-fill"></i><i class="zone"></i></div><b>78% silent</b></div>
        </div>
        <div class="evidence">
          <div><span class="ev-k">Candidate</span><span>00:14.5 → 00:51.2 “Thank you for watching”</span></div>
          <div><span class="ev-k">Audio probe</span><span>78% silent · rain and score only</span></div>
          <div><span class="ev-k">Threshold</span><span>0.6 chars/s &lt; 1.2 chars/s → phantom cue</span></div>
        </div>
        <div class="gate-verdict">Phantom cue dropped before overlay — quiet interval stays quiet. <b>≥96% silent chunks skip Whisper.</b></div>
      </div>
    </div>
    <div class="card bottom-gates">
      <div class="bg-item"><span class="bg-tag warn">GATE 3 · SYNC &amp; DRIFT</span><span>Strict 1-to-1 match fits offset + PAL/NTSC 1.0427× scale with one-click Undo.</span></div>
      <div class="bg-div"></div>
      <div class="bg-item"><span class="bg-tag ok">GATE 4 · CLOUD FAILOVER</span><span>Mid-film Cloud 402 → session preserved locally, resume with This Mac Whisper.</span></div>
    </div>
  </div>
</section>'''


def beat_5_html() -> str:
    return f'''<section class="beat" data-beat="5">
  <div class="b5-grid">
    <div class="card player">
      <div class="film b5-film">
        {ink_scene_svg("b5")}
        <div class="film-shade"></div>
        <div class="frame-chip mono">Ink &amp; Rain · 00:05.2 · sync check</div>
        <div class="as-badge mono">LIBRARY SUBS</div>
        <div class="sync-toast" id="b5-toast">+2.40 s lag → corrected</div>
        <div class="as-overlay">
          <div class="as-stack">
            <div class="cue-group"><span class="as-src">我听见的是水声，不是钟声。</span><span class="as-dst">What I hear is water, not a bell.</span></div>
          </div>
        </div>
      </div>
      {player_controls("00:05", "00:36", 14.4, "CC · EN")}
    </div>
    <div class="card sync-card">
      <div class="sync-head">
        <div><div class="mlabel">GATE 3 · ONE-TO-ONE SYNC &amp; DRIFT</div><div class="sync-title">Check sync: two-parameter fit</div></div>
        <span class="pill ok"><span class="dot"></span>PASS · IN SYNC</span>
      </div>
      <div class="offset-hero">
        <div class="offset-side before"><span class="mlabel">DESYNCED</span><b>+2.40 s</b><small>cut offset measured</small></div>
        <div class="offset-arrow">→</div>
        <div class="offset-side after"><span class="mlabel">CORRECTED</span><b>0.00 s</b><small>captions back in sync</small></div>
        <div class="sync-metrics">
          <div><b>11</b><small>matched lines</small></div>
          <div><b>MAD 0.14 s</b><small>median abs deviation</small></div>
          <div><b>1-to-1</b><small>strict match</small></div>
        </div>
      </div>
      <div class="sync-meter-wrap">
        <div class="sync-meter-head"><span class="mlabel">MEASURED OFFSET</span><span class="mono" id="b5-live">+2.40 s</span></div>
        <div class="sync-meter">
          <span class="sync-zone"></span>
          <span class="sync-zero"></span>
          <span class="sync-ghost" title="before"></span>
          <span class="sync-mark" id="b5-mark"></span>
        </div>
        <div class="sync-scale mono"><span>−3.00 s</span><span>0.00 s</span><span>+3.00 s</span></div>
      </div>
      <div class="equation"><code>t' = 1.0000 · t − 2.40 s  →  residual 0.00 s</code><span class="pill accent">PAL/NTSC 1.0427× drift supported</span></div>
      <div class="sync-steps">
        <div class="sync-step"><span class="tick">✓</span><span><b>3 × 30 s windows</b> sampled · strict 1-to-1 content matching</span></div>
        <div class="sync-step"><span class="tick">✓</span><span><b>Offset +2.40 s</b> across 11 lines · <b>MAD 0.14 s</b></span></div>
        <div class="sync-step"><span class="tick">✓</span><span><b>Speed drift</b> α = 1.0000 here · 1.0427× PAL/NTSC supported</span></div>
        <div class="sync-step"><span class="tick">✓</span><span><b>Correction −2.40 s</b> applied in one step · <b>1-to-1 match</b> verified</span></div>
      </div>
      <div class="sync-actions">
        <span class="btn-undo" id="b5-undo">↶ Undo sync</span>
        <span class="sync-action-note">Undo restores exact pre-sync timestamps <b>(+2.40 s)</b> · unlocked</span>
      </div>
    </div>
  </div>
</section>'''


def load_benchmark_summary(path=HERE.parent / "data" / "benchmark-results.json"):
    """Read sanitized benchmark summary counts, or None when unavailable."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        summary = data.get("summary") if isinstance(data, dict) else None
        if not isinstance(summary, dict):
            return None
        return (
            int(summary["total_fixtures"]),
            int(summary["passed"]),
            int(summary["negative_false_accepts"]),
        )
    except (OSError, ValueError, TypeError, KeyError):
        return None


def beat_6_html(bench_summary=None) -> str:
    if bench_summary is not None:
        total, passed, neg_false_accepts = bench_summary
        bench_label = "MEASURED · LOCAL BENCHMARK"
        bench_title = (
            f"{passed}/{total} fixtures passed · "
            f"{neg_false_accepts} negative false accepts"
        )
    else:
        bench_label = "REPRODUCIBLE BENCHMARK"
        bench_title = "Reproducible fixture suite · run locally to verify"
    return f'''<section class="beat" data-beat="6">
  <div class="b6-grid">
    <div class="card drop-card">
      <div class="row-between"><span class="mlabel">ZERO-ENGINE SUBTITLE DROP</span><span class="pill ok"><span class="dot"></span>0 network</span></div>
      <div class="dropzone" id="b6-dropzone">
        <div class="drop-icon" id="b6-dropicon">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#6ee7a8" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>
        </div>
        <div class="drop-title">Drop a <b>.srt</b> or <b>.vtt</b> file</div>
        <div class="drop-sub">Parsed in-browser · renders instantly · no local server, no engine, no credentials</div>
        <div class="drop-pills"><span class="file-pill mono">.srt</span><span class="file-pill mono">.vtt</span><span class="pill ok">INSTANT OFFLINE PLAYBACK</span></div>
      </div>
      <div class="drop-list">
        <div><b>Browser playground</b><span>works with zero install</span></div>
        <div><b>Extension panel</b><span>works offline over local video</span></div>
        <div><b>Searchable seek + nudge</b><span>transcript drawer, timing ±0.1 s</span></div>
      </div>
      <div class="panel-foot mono"><span>No engine</span><span>No API key</span><span>Nothing leaves your machine</span></div>
    </div>
    <div class="card end-card">
      <div class="end-brand">
        <span class="mark xl">{logo(27)}</span>
        <div><div class="end-name">All Subs <span class="verpill">v0.5.0</span></div><div class="mlabel">RETRIEVAL-FIRST SUBTITLES · OPEN SOURCE</div></div>
      </div>
      <div class="end-tagline">Retrieve first. Generate locally with Whisper only when needed.</div>
      <div class="end-hook">Why transcribe a two-hour film when the subtitles already exist? <b>The hard part is knowing when to trust them.</b></div>
      <div class="cta-box" id="b6-cta">
        <span class="cta-kicker">Interactive 4-Gates Playground:</span>
        <div class="cta-link mono">mattdani21.github.io/all-subs/demo.html</div>
        <div class="cta-sub">Playable overlay · searchable transcript · local .srt/.vtt drop · four failure-lab gates</div>
      </div>
      <div class="end-chips"><span class="pill">MIT</span><span class="pill">Zero Python deps</span><span class="pill">0 FPS idle CPU</span><span class="pill">macOS + Chrome MV3</span></div>
      <div class="end-proof">
        <div><span class="mlabel">PLAYGROUND</span><b>4-gates failure lab</b><small class="mono">runs entirely in your tab</small></div>
        <div><span class="mlabel">SOURCE (MIT)</span><b>stdlib Python + Chrome MV3</b><small class="mono">github.com/mattdani21/all-subs</small></div>
        <div><span class="mlabel">{bench_label}</span><b>{bench_title}</b><small class="mono">python3 test/benchmark.py --check</small></div>
      </div>
      <div class="panel-foot mono"><span>MIT · stdlib Python + Chrome MV3</span><span>github.com/mattdani21/all-subs</span></div>
    </div>
  </div>
</section>'''


CSS = r"""
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; width: 1280px; height: 720px; overflow: hidden; }
body {
  background:
    radial-gradient(1100px 520px at 6% -8%, rgba(255,180,84,.10), transparent 62%),
    radial-gradient(900px 500px at 98% 4%, rgba(110,231,168,.055), transparent 58%),
    #07090e;
  color: #f2f5fa;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Hiragino Sans", "Apple SD Gothic Neo", sans-serif;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
.mono { font-family: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace; }
p { margin: 0; }
.stage { width: 1280px; height: 720px; padding: 18px 26px 14px; display: flex; flex-direction: column; gap: 12px; position: relative; }
.banner {
  height: 58px; flex: none; display: flex; align-items: center; gap: 14px;
  padding: 0 16px; border-radius: 14px;
  background: linear-gradient(90deg, rgba(255,180,84,.16), rgba(16,20,28,.9) 28%, rgba(11,14,20,.94));
  border: 1px solid rgba(255,180,84,.3);
  box-shadow: 0 14px 34px rgba(0,0,0,.32), inset 0 1px 0 rgba(255,255,255,.06);
}
.beat-chip { flex: none; font: 800 12px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .08em; color: #140e06; background: #ffb454; padding: 8px 10px; border-radius: 8px; white-space: nowrap; }
.banner-text { flex: 1; min-width: 0; font-size: 23px; font-weight: 720; letter-spacing: -.022em; color: #fff; white-space: nowrap; line-height: 1.15; }
.banner-brand { flex: none; display: flex; align-items: center; gap: 8px; font: 700 10px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .12em; color: #9aa6b8; white-space: nowrap; }
.sim-pill { flex: none; display: inline-flex; align-items: center; font: 700 8px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .08em; color: #ffd08a; background: rgba(255,180,84,.10); border: 1px solid rgba(255,180,84,.28); padding: 6px 8px; border-radius: 999px; white-space: nowrap; }
.main { flex: 1; min-height: 0; overflow: hidden; }
.beat { display: none; width: 100%; height: 100%; }
.beat.active { display: block; }
.fillcol { height: 100%; display: flex; flex-direction: column; gap: 10px; }
.card {
  overflow: hidden; position: relative;
  background: linear-gradient(180deg, rgba(255,255,255,.035), rgba(255,255,255,.008) 48%), #0f1217;
  border: 1px solid rgba(255,255,255,.085); border-radius: 16px;
  box-shadow: 0 16px 38px rgba(0,0,0,.26);
}
.mark { width: 28px; height: 28px; border-radius: 8px; flex: none; background: linear-gradient(180deg, #1a212e, #10141c); border: 1px solid rgba(255,255,255,.14); display: grid; place-items: center; }
.mark.lg { width: 34px; height: 34px; border-radius: 10px; }
.mark.xl { width: 54px; height: 54px; border-radius: 15px; }
.mlabel { font: 700 9.5px/1.3 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .11em; text-transform: uppercase; color: #7f8b9d; }
.mlabel.amber-text { color: #ffd08a; }
.pill { display: inline-flex; align-items: center; gap: 5px; font: 650 9.5px/1 ui-monospace, "SF Mono", Menlo, monospace; padding: 5px 8px; border-radius: 999px; background: #131821; border: 1px solid rgba(255,255,255,.09); color: #a7b1c0; white-space: nowrap; }
.pill.ok { color: #6ee7a8; border-color: rgba(110,231,168,.32); background: rgba(110,231,168,.1); }
.pill.accent { color: #ffd08a; border-color: rgba(255,180,84,.34); background: rgba(255,180,84,.1); }
.pill.bad { color: #ff8d8d; border-color: rgba(255,110,110,.34); background: rgba(255,110,110,.1); }
.dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex: none; display: inline-block; }
.row-between { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; }
.ok { color: #6ee7a8; }
.amber-text { color: #ffd08a; }
.tick { color: #6ee7a8; font-weight: 800; flex: none; }
.note { font-size: 10.5px; line-height: 1.5; color: #8b97a9; }
.note b { color: #d7e0ec; font-weight: 640; }
.panel-foot { margin-top: auto; display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 8.5px; color: #6f7b8d; border-top: 1px solid rgba(255,255,255,.07); padding-top: 9px; white-space: nowrap; }

/* player + cinema stage */
.player { padding: 10px; display: flex; flex-direction: column; gap: 8px; height: 100%; min-height: 0; }
.film { position: relative; flex: 1; min-height: 0; border-radius: 12px; overflow: hidden; background: #03060a; --ofs: 26px; }
.scene-svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.film-shade { position: absolute; inset: 0; z-index: 1; pointer-events: none; background: linear-gradient(180deg, rgba(4,6,11,.42) 0%, rgba(4,6,11,0) 18%, rgba(4,6,11,0) 68%, rgba(4,6,11,.36) 100%); }
.frame-chip { position: absolute; top: 12px; left: 12px; z-index: 3; font: 650 8.5px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .05em; text-transform: uppercase; color: #e6edf6; background: rgba(8,10,14,.68); border: 1px solid rgba(255,255,255,.14); padding: 6px 8px; border-radius: 6px; white-space: nowrap; }
.as-badge { position: absolute; top: 12px; right: 12px; z-index: 3; font: 700 9.5px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .09em; text-transform: uppercase; color: #d7e0ec; background: rgba(8,10,14,.7); border: 1px solid rgba(255,255,255,.16); padding: 6px 8px; border-radius: 6px; white-space: nowrap; }
.as-overlay { position: absolute; inset: 0; z-index: 2; display: flex; align-items: flex-end; justify-content: center; padding: 0 20px 22px; pointer-events: none; }
.as-stack { width: 100%; max-width: 94%; text-align: center; font-size: var(--ofs, 24px); display: flex; flex-direction: column; align-items: center; gap: 10px; }
.cue-group { display: flex; flex-direction: column; align-items: center; gap: 4px; max-width: 100%; }
.as-src, .as-dst { display: inline-block; max-width: 100%; padding: .18em .5em; border-radius: .35em; line-height: 1.3; letter-spacing: .005em; background: rgba(8,10,14,.78); text-shadow: 0 1px 2px rgba(0,0,0,.92); -webkit-box-decoration-break: clone; box-decoration-break: clone; }
.as-src { font-size: .72em; color: #ffd479; background: rgba(8,10,14,.66); font-weight: 520; }
.as-dst { font-size: 1em; font-weight: 560; color: #fff; }
.pctrl { height: 34px; flex: none; display: flex; align-items: center; gap: 9px; padding: 0 4px; }
.pbtn { width: 24px; height: 24px; border-radius: 50%; background: #ffb454; display: grid; place-items: center; flex: none; }
.ptime { font-size: 10.5px; color: #e8edf5; font-weight: 650; white-space: nowrap; }
.ptime em { color: #647083; font-style: normal; margin: 0 2px; }
.ptrack { flex: 1; height: 4px; border-radius: 999px; background: rgba(255,255,255,.13); position: relative; min-width: 30px; }
.pfill { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); position: relative; }
.pthumb { position: absolute; right: -5px; top: 50%; width: 10px; height: 10px; border-radius: 50%; background: #ffd08a; transform: translateY(-50%); box-shadow: 0 0 0 3px rgba(255,180,84,.22); }
.pchip { font-size: 8.5px; font-weight: 750; color: #140e06; background: #6ee7a8; padding: 4px 6px; border-radius: 5px; letter-spacing: .03em; white-space: nowrap; }

/* beat 1 */
.b1-grid { height: 100%; display: grid; grid-template-columns: 716px minmax(0, 1fr); gap: 16px; }
.b1-grid .film { --ofs: 28px; }
.panel { padding: 17px 18px 15px; display: flex; flex-direction: column; gap: 11px; height: 100%; min-height: 0; }
.p-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex: none; }
.p-brand { display: flex; align-items: center; gap: 9px; min-width: 0; }
.p-name { font-size: 15px; font-weight: 760; color: #fff; line-height: 1.15; margin-bottom: 2px; }
.route-hero {
  flex: none; border-radius: 13px; padding: 12px 13px 11px;
  background: linear-gradient(110deg, rgba(255,180,84,.125), rgba(255,180,84,.03) 70%), #10141b;
  border: 1px solid rgba(255,180,84,.28);
  display: flex; flex-direction: column; gap: 7px;
}
.hero-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.chain { font-size: 19px; line-height: 1.2; font-weight: 760; letter-spacing: -.015em; color: #fff; white-space: nowrap; }
.chain .arr { color: #ffb454; font-weight: 600; padding: 0 2px; }
.gate-line { display: flex; align-items: baseline; gap: 7px; font-size: 11px; color: #c7b8a4; white-space: nowrap; }
.gate-line b { color: #6ee7a8; font-weight: 750; font-size: 11.5px; }
.gate-line .mono { margin-left: auto; color: #8b97a9; font-size: 9px; }
.gate-meter { position: relative; height: 8px; border-radius: 999px; background: rgba(255,255,255,.10); overflow: visible; margin-top: 1px; }
.gate-safe { position: absolute; top: 0; bottom: 0; left: 56%; width: 28%; border-radius: 3px; background: rgba(110,231,168,.17); border-left: 1px solid rgba(110,231,168,.4); border-right: 1px solid rgba(110,231,168,.4); }
.gate-fill { position: absolute; left: 0; top: 0; bottom: 0; width: 75.36%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); box-shadow: 0 0 12px rgba(255,180,84,.35); }
.gate-mark { position: absolute; top: 50%; left: 75.36%; width: 12px; height: 12px; border-radius: 50%; background: #ffd08a; border: 2px solid #1b1208; transform: translate(-50%, -50%); box-shadow: 0 0 0 3px rgba(255,180,84,.25); }
.hero-metrics { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; margin-top: 3px; }
.hero-metrics div { background: rgba(4,7,12,.42); border: 1px solid rgba(255,255,255,.07); border-radius: 9px; padding: 7px 8px; min-width: 0; }
.hero-metrics b { display: block; font: 750 17px/1.1 ui-monospace, "SF Mono", Menlo, monospace; color: #ffd08a; letter-spacing: -.02em; white-space: nowrap; }
.hero-metrics div:nth-child(2) b { color: #6ee7a8; }
.hero-metrics div:nth-child(3) b { color: #f2f5fa; font-size: 15px; }
.hero-metrics small { display: block; margin-top: 3px; font-size: 8.5px; line-height: 1.3; color: #8b97a9; white-space: nowrap; }
.trace { flex: 1; min-height: 0; display: flex; flex-direction: column; justify-content: center; gap: 4px; }
.trace-row { display: grid; grid-template-columns: 18px minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 6px 9px; border-radius: 9px; border: 1px solid transparent; transition: none; }
.trace-row .tick { font-size: 11px; }
.t-main { min-width: 0; }
.t-main b { display: block; font-size: 11.5px; font-weight: 660; color: #f2f5fa; line-height: 1.25; }
.t-main small { display: block; margin-top: 1px; font-size: 9.5px; line-height: 1.3; color: #8b97a9; }
.t-meta { font-size: 9px; color: #7f8b9d; white-space: nowrap; }
.t-meta.ok { color: #6ee7a8; font-weight: 750; }
.trace-row.hot { background: rgba(255,180,84,.075); border-color: rgba(255,180,84,.16); }

/* beat 2 */
.b2-grid { height: 100%; display: grid; grid-template-columns: 790px minmax(0, 1fr); gap: 16px; }
.b2-grid .film { --ofs: 21px; }
.b2-rail { display: flex; flex-direction: column; gap: 12px; height: 100%; min-height: 0; }
.stat-card { padding: 15px 16px 14px; display: flex; flex-direction: column; gap: 10px; flex: none; }
.fps-row { display: flex; align-items: center; gap: 12px; background: rgba(4,7,12,.4); border: 1px solid rgba(255,255,255,.07); border-radius: 11px; padding: 10px 11px; }
.fps-row b { font: 800 29px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #6ee7a8; letter-spacing: -.04em; white-space: nowrap; }
.fps-row span { font-size: 11.5px; font-weight: 650; color: #e9eef6; line-height: 1.25; }
.fps-row small { display: block; margin-top: 3px; font-size: 8.5px; font-weight: 450; line-height: 1.35; color: #8b97a9; }
.mini-stats { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; }
.mini-stats div { background: rgba(255,255,255,.025); border: 1px solid rgba(255,255,255,.07); border-radius: 9px; padding: 8px 10px; }
.mini-stats b { display: block; font: 760 18px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #fff; }
.mini-stats small { display: block; margin-top: 3px; font-size: 8.5px; line-height: 1.3; color: #8b97a9; }
.chip-row { display: flex; flex-wrap: wrap; gap: 6px; }
.dot.amber { background: #ffb454; }
.overlap-note { display: flex; align-items: center; gap: 7px; font-size: 8px; color: #9aa6b8; background: rgba(4,7,12,.3); border: 1px solid rgba(255,255,255,.06); border-radius: 7px; padding: 7px 9px; white-space: nowrap; }
.speakers-card { padding: 14px 16px; display: flex; flex-direction: column; gap: 9px; flex: 1; min-height: 0; }
.speaker-row { display: grid; grid-template-columns: 10px minmax(0, 1fr); gap: 9px; background: rgba(4,7,12,.38); border: 1px solid rgba(255,255,255,.07); border-radius: 10px; padding: 9px 10px; }
.spk-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 4px; }
.spk-dot.a { background: #ffb454; box-shadow: 0 0 0 4px rgba(255,180,84,.14); }
.spk-dot.b { background: #9cc8ff; box-shadow: 0 0 0 4px rgba(156,200,255,.14); }
.spk-body { min-width: 0; }
.spk-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 3px; }
.spk-head b { font-size: 10.5px; font-weight: 720; color: #fff; }
.spk-head span { font-size: 8px; color: #7f8b9d; white-space: nowrap; }
.spk-src { font-size: 11px; line-height: 1.35; color: #ffd479; }
.spk-dst { font-size: 11.5px; line-height: 1.38; color: #e9eef6; }
.strip-card { flex: none; padding: 11px 14px; display: flex; flex-direction: column; gap: 3px; border-color: rgba(255,180,84,.2); background: linear-gradient(100deg, rgba(255,180,84,.08), rgba(255,255,255,.01)), #0f1217; }
.strip-card b { font-size: 12px; font-weight: 720; color: #fff; line-height: 1.25; }
.strip-card span { font-size: 9.5px; line-height: 1.4; color: #9aa6b8; }

/* beat 3 */
.b3-grid { height: 100%; display: grid; grid-template-columns: 646px minmax(0, 1fr); gap: 16px; }
.b3-left { display: flex; flex-direction: column; gap: 12px; height: 100%; min-height: 0; }
.b3-player { flex: 1; min-height: 0; }
.b3-grid .film { --ofs: 25px; }
.presets-card { flex: none; padding: 12px 14px 11px; display: flex; flex-direction: column; gap: 8px; }
.preset-row { display: flex; align-items: center; gap: 7px; }
.preset { font-size: 10.5px; font-weight: 640; color: #9aa6b8; background: #111620; border: 1px solid rgba(255,255,255,.09); border-radius: 8px; padding: 8px 10px; white-space: nowrap; }
.preset.on { color: #ffd08a; border-color: rgba(255,180,84,.46); background: rgba(255,180,84,.1); box-shadow: 0 0 16px rgba(255,180,84,.08); }
.sliders { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.slider span { display: flex; justify-content: space-between; font: 650 8.5px/1.2 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .06em; text-transform: uppercase; color: #7f8b9d; margin-bottom: 5px; }
.slider b { color: #6ee7a8; letter-spacing: 0; }
.slider i { display: block; height: 4px; border-radius: 999px; background: linear-gradient(90deg, #6ee7a8 0 var(--w, 30%), rgba(255,255,255,.12) var(--w, 30%) 100%); }
.drawer { padding: 17px 18px 15px; display: flex; flex-direction: column; gap: 10px; height: 100%; min-height: 0; }
.dr-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.dr-title { font-size: 20px; font-weight: 760; color: #fff; line-height: 1.15; margin-bottom: 3px; letter-spacing: -.02em; }
.dr-search { flex: none; height: 38px; display: flex; align-items: center; gap: 8px; background: #080b10; border: 1px solid rgba(255,180,84,.38); border-radius: 10px; padding: 0 11px; box-shadow: 0 0 0 3px rgba(255,180,84,.07); }
.dr-search .q { font-size: 13px; font-weight: 650; color: #ffd08a; letter-spacing: .01em; }
.dr-search .q::after { content: ""; display: inline-block; width: 1px; height: 15px; background: #ffb454; margin-left: 2px; vertical-align: -2px; }
.match-count { margin-left: auto; font-size: 9px; color: #8b97a9; white-space: nowrap; }
.kbd { font: 650 9px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #8b97a9; border: 1px solid rgba(255,255,255,.14); background: #131821; border-radius: 4px; padding: 3px 5px; }
.filter-row { flex: none; display: flex; align-items: center; gap: 6px; }
.filter { font-size: 9.5px; font-weight: 640; color: #8b97a9; padding: 4px 7px; border-radius: 6px; border: 1px solid rgba(255,255,255,.08); background: #111620; }
.filter.on { color: #fff; border-color: rgba(255,180,84,.35); background: rgba(255,180,84,.1); }
.filter-note { margin-left: auto; font-size: 8px; color: #6f7b8d; white-space: nowrap; }
.tr-list { flex: 1; min-height: 0; display: flex; flex-direction: column; justify-content: center; gap: 9px; padding-top: 1px; }
.tr-row { display: grid; grid-template-columns: 46px minmax(0, 1fr) 46px; gap: 9px; padding: 11px 11px; border-radius: 10px; border: 1px solid rgba(255,255,255,.065); border-left: 3px solid transparent; background: rgba(255,255,255,.018); }
.tr-row.active { background: rgba(255,180,84,.085); border-color: rgba(255,180,84,.24); border-left-color: #ffb454; }
.tr-time { font-size: 9px; line-height: 1.5; color: #788496; padding-top: 2px; white-space: nowrap; }
.tr-row.active .tr-time { color: #ffd08a; }
.tr-lines { min-width: 0; }
.tr-src { font-size: 11px; line-height: 1.42; color: #ffd08a; font-weight: 520; overflow-wrap: anywhere; }
.tr-dst { font-size: 12px; line-height: 1.4; color: #e9eef6; overflow-wrap: anywhere; }
.tr-row.active .tr-dst { color: #fff; font-weight: 540; }
mark { background: rgba(255,180,84,.26); color: #ffe3b5; border-radius: 3px; padding: 0 2px; font-weight: 700; }
.tr-action { font-size: 8px; color: #ffd08a; align-self: center; text-align: right; line-height: 1.25; white-space: nowrap; }
.search-summary { flex: none; display: flex; flex-direction: column; gap: 4px; background: rgba(4,7,12,.32); border: 1px dashed rgba(255,255,255,.1); border-radius: 9px; padding: 9px 11px; }
.search-summary span:last-child { font-size: 9.5px; line-height: 1.4; color: #9aa6b8; }
.seek-card { flex: none; border-radius: 11px; border: 1px solid rgba(110,231,168,.22); background: linear-gradient(100deg, rgba(110,231,168,.06), rgba(255,255,255,.012)), #0c1016; padding: 10px 11px 9px; display: flex; flex-direction: column; gap: 8px; }
.scrub { position: relative; height: 6px; border-radius: 999px; background: rgba(255,255,255,.11); }
.scrub i { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); }
.scrub span { position: absolute; top: 50%; width: 10px; height: 10px; border-radius: 50%; background: #ffd08a; border: 2px solid #1b1208; transform: translate(-50%, -50%); box-shadow: 0 0 0 3px rgba(255,180,84,.22); }
.seek-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 9.5px; color: #a7b1c0; line-height: 1.35; }
.seek-bottom b { color: #fff; }
.seek-bottom .mono { font-size: 8px; color: #7f8b9d; white-space: nowrap; }

/* beat 4 */
.gate-rail { flex: none; padding: 9px 14px 8px; display: flex; flex-direction: column; gap: 6px; }
.rail-items { display: flex; align-items: center; gap: 7px; }
.rail-item { flex: 1; min-width: 0; display: flex; align-items: center; gap: 6px; font-size: 9.5px; font-weight: 620; color: #cbd5e3; background: rgba(255,255,255,.025); border: 1px solid rgba(255,255,255,.07); border-radius: 7px; padding: 5px 7px; white-space: nowrap; overflow: hidden; }
.rail-item b { font: 750 8px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #7f8b9d; }
.rail-item em { margin-left: auto; font-style: normal; font: 750 7.5px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .04em; padding: 3px 4px; border-radius: 4px; }
.rail-item.bad { border-color: rgba(255,110,110,.22); background: rgba(255,110,110,.06); }
.rail-item.bad em { color: #ff9b9b; background: rgba(255,110,110,.14); }
.rail-item.warn em { color: #ffd08a; background: rgba(255,180,84,.13); }
.rail-item.ok em { color: #6ee7a8; background: rgba(110,231,168,.12); }
.gate-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.gate-card { padding: 17px 18px 15px; display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.evidence { flex: none; display: flex; flex-direction: column; gap: 5px; margin-top: 1px; }
.evidence div { display: grid; grid-template-columns: 68px minmax(0, 1fr); gap: 8px; align-items: baseline; font-size: 9.5px; line-height: 1.35; color: #a7b1c0; background: rgba(4,7,12,.28); border: 1px solid rgba(255,255,255,.055); border-radius: 7px; padding: 6px 8px; }
.ev-k { font: 700 7.5px/1.4 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .06em; text-transform: uppercase; color: #7f8b9d; white-space: nowrap; }
.gate-card.bad { border-color: rgba(255,110,110,.2); background: linear-gradient(180deg, rgba(255,110,110,.045), rgba(255,255,255,.005) 45%), #0f1217; }
.gate-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.gate-tag { font: 700 9px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .1em; color: #9aa6b8; }
.verdict-stamp { font: 800 11px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .12em; padding: 6px 9px; border-radius: 7px; border: 1px solid; white-space: nowrap; }
.verdict-stamp.bad { color: #ff9b9b; border-color: rgba(255,110,110,.48); background: rgba(255,110,110,.12); box-shadow: 0 0 18px rgba(255,90,90,.1); }
.gate-title { font-size: 22px; font-weight: 770; letter-spacing: -.025em; color: #fff; line-height: 1.1; flex: none; }
.gate-sub { font-size: 10.5px; line-height: 1.45; color: #9aa6b8; flex: none; }
.gate-metric-row { flex: none; display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; padding: 8px 10px; border-radius: 10px; background: rgba(4,7,12,.4); border: 1px solid rgba(255,255,255,.07); }
.big-num { font: 800 38px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: -.05em; white-space: nowrap; }
.big-num.bad { color: #ff8d8d; }
.big-num small { font-size: 12px; letter-spacing: 0; font-weight: 650; }
.big-comp { font: 700 15px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #cbd5e3; white-space: nowrap; }
.metric-note { text-align: right; min-width: 0; }
.metric-note b { display: block; font-size: 10.5px; color: #f2f5fa; font-weight: 680; white-space: nowrap; }
.metric-note span { display: block; margin-top: 3px; font-size: 9px; color: #8b97a9; white-space: nowrap; }
.cov-viz { flex: none; display: flex; flex-direction: column; gap: 5px; }
.cov-track { position: relative; height: 14px; border-radius: 6px; background: rgba(255,255,255,.08); }
.cov-safe { position: absolute; top: 0; bottom: 0; left: 56%; width: 28%; border-radius: 3px; background: rgba(110,231,168,.16); border-left: 1px solid rgba(110,231,168,.45); border-right: 1px solid rgba(110,231,168,.45); }
.cov-fill { position: absolute; left: 0; top: 0; bottom: 0; width: 95.2%; border-radius: 6px; background: linear-gradient(90deg, rgba(255,110,110,.32), #ff7a7a); box-shadow: 0 0 12px rgba(255,90,90,.25); }
.cov-marker { position: absolute; top: 50%; left: 95.2%; width: 10px; height: 10px; border-radius: 50%; background: #ffd0d0; border: 2px solid #2a0b0b; transform: translate(-50%, -50%); }
.cov-labels { display: flex; justify-content: space-between; font-size: 8px; color: #7f8b9d; }
.cov-labels span:nth-child(2) { color: #6ee7a8; }
.cov-labels span:last-child { color: #ff9b9b; font-weight: 700; }
.gate-facts { flex: none; display: flex; gap: 6px; flex-wrap: wrap; }
.gate-facts span { font: 600 8.5px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #a7b1c0; background: #131821; border: 1px solid rgba(255,255,255,.08); padding: 5px 7px; border-radius: 999px; white-space: nowrap; }
.gate-verdict { margin-top: auto; flex: none; font-size: 10px; line-height: 1.45; color: #cbd5e3; background: rgba(255,110,110,.075); border: 1px solid rgba(255,110,110,.18); border-radius: 9px; padding: 8px 10px; }
.gate-verdict b { color: #fff; font-weight: 680; }
.hallucination { flex: none; font-size: 25px; font-weight: 680; letter-spacing: -.02em; color: #ffe3d0; line-height: 1.15; white-space: nowrap; }
.bars-viz { flex: none; display: flex; flex-direction: column; gap: 7px; }
.bar-row { display: grid; grid-template-columns: 70px minmax(0, 1fr) 84px; align-items: center; gap: 7px; font-size: 9px; color: #8b97a9; }
.bar-row b { font: 650 8.5px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #cbd5e3; text-align: right; white-space: nowrap; }
.meter { position: relative; height: 10px; border-radius: 999px; background: rgba(255,255,255,.09); }
.meter .fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; width: 15%; }
.meter .fill.bad { background: linear-gradient(90deg, rgba(255,110,110,.45), #ff7a7a); width: 40%; }
.meter .fill.gray { background: rgba(160,180,200,.42); width: 78%; }
.meter .mark { position: absolute; top: -2px; bottom: -2px; width: 2px; background: #6ee7a8; box-shadow: 0 0 0 2px rgba(110,231,168,.16); }
.meter .zone { position: absolute; top: -2px; bottom: -2px; left: 96%; width: 4%; border-radius: 3px; background: rgba(110,231,168,.4); }
.bottom-gates { flex: none; padding: 10px 14px; display: flex; align-items: center; gap: 13px; }
.bg-item { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; }
.bg-tag { flex: none; font: 750 8px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .05em; padding: 5px 6px; border-radius: 5px; white-space: nowrap; }
.bg-tag.warn { color: #ffd08a; background: rgba(255,180,84,.12); border: 1px solid rgba(255,180,84,.26); }
.bg-tag.ok { color: #6ee7a8; background: rgba(110,231,168,.11); border: 1px solid rgba(110,231,168,.25); }
.bg-item > span:last-child { font-size: 9.5px; line-height: 1.35; color: #9aa6b8; }
.bg-div { width: 1px; height: 24px; background: rgba(255,255,255,.09); flex: none; }

/* beat 5 */
.b5-grid { height: 100%; display: grid; grid-template-columns: 500px minmax(0, 1fr); gap: 16px; }
.b5-grid .film { --ofs: 23px; }
.b5-film .as-overlay { padding-bottom: 28px; }
.sync-toast { position: absolute; top: 42px; left: 12px; z-index: 3; font: 650 9px/1.2 ui-monospace, "SF Mono", Menlo, monospace; color: #ffd08a; background: rgba(8,10,14,.74); border: 1px solid rgba(255,180,84,.3); padding: 6px 8px; border-radius: 6px; white-space: nowrap; }
.sync-card { padding: 18px 20px 16px; display: flex; flex-direction: column; gap: 12px; height: 100%; min-height: 0; }
.sync-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.sync-title { margin-top: 3px; font-size: 22px; font-weight: 770; letter-spacing: -.025em; color: #fff; line-height: 1.1; }
.offset-hero { flex: none; display: grid; grid-template-columns: 150px 24px 150px minmax(0, 1fr); gap: 10px; align-items: center; background: rgba(4,7,12,.42); border: 1px solid rgba(255,255,255,.075); border-radius: 12px; padding: 13px 14px; }
.offset-side { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.offset-side b { font: 800 31px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: -.045em; white-space: nowrap; }
.offset-side.before b { color: #ff9b9b; }
.offset-side.after b { color: #6ee7a8; }
.offset-side small { font-size: 8.5px; color: #8b97a9; line-height: 1.3; white-space: nowrap; }
.offset-arrow { font-size: 24px; color: #ffb454; text-align: center; font-weight: 500; }
.sync-metrics { display: grid; grid-template-columns: 52px 1fr 62px; gap: 7px; min-width: 0; }
.sync-metrics div { background: rgba(255,255,255,.025); border: 1px solid rgba(255,255,255,.07); border-radius: 8px; padding: 9px 8px 8px; min-width: 0; }
.sync-metrics b { display: block; font: 760 13px/1.15 ui-monospace, "SF Mono", Menlo, monospace; color: #fff; white-space: nowrap; }
.sync-metrics div:nth-child(2) b { font-size: 10.5px; color: #6ee7a8; }
.sync-metrics div:nth-child(3) b { font-size: 11px; color: #ffd08a; }
.sync-metrics small { display: block; margin-top: 3px; font-size: 7.5px; line-height: 1.25; color: #8b97a9; }
.sync-meter-wrap { flex: none; display: flex; flex-direction: column; gap: 8px; }
.sync-meter-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.sync-meter-head .mono { font-size: 12px; font-weight: 750; color: #ffd08a; }
.sync-meter { position: relative; height: 18px; border-radius: 999px; background: rgba(255,255,255,.09); }
.sync-zone { position: absolute; top: -2px; bottom: -2px; left: 46%; width: 8%; border-radius: 5px; background: rgba(110,231,168,.16); border: 1px solid rgba(110,231,168,.35); }
.sync-zero { position: absolute; top: -4px; bottom: -4px; left: 50%; width: 2px; background: rgba(110,231,168,.75); transform: translateX(-50%); }
.sync-ghost { position: absolute; top: 50%; left: 90%; width: 12px; height: 12px; border-radius: 50%; border: 2px solid #ff8d8d; background: rgba(255,110,110,.18); transform: translate(-50%, -50%); }
.sync-mark { position: absolute; top: 50%; left: 90%; width: 16px; height: 16px; border-radius: 50%; background: #ff8d8d; border: 3px solid #1b0a0a; transform: translate(-50%, -50%); box-shadow: 0 0 0 4px rgba(255,110,110,.2); }
.sync-mark.good { background: #6ee7a8; border-color: #062116; box-shadow: 0 0 0 4px rgba(110,231,168,.22); }
.sync-scale { display: flex; justify-content: space-between; font-size: 8px; color: #7f8b9d; }
.equation { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; border-radius: 10px; border: 1px solid rgba(255,180,84,.22); background: rgba(255,180,84,.055); padding: 11px 12px; }
.equation code { font: 650 12.5px/1.3 ui-monospace, "SF Mono", Menlo, monospace; color: #ffe3b5; white-space: nowrap; }
.sync-steps { flex: 1; min-height: 0; display: flex; flex-direction: column; justify-content: center; gap: 7px; }
.sync-step { display: grid; grid-template-columns: 16px minmax(0, 1fr); gap: 8px; align-items: baseline; font-size: 10.5px; line-height: 1.4; color: #a7b1c0; background: rgba(255,255,255,.02); border: 1px solid rgba(255,255,255,.06); border-radius: 8px; padding: 7px 10px; }
.sync-step b { color: #f2f5fa; font-weight: 660; }
.sync-step .tick { font-size: 10px; }
.sync-actions { flex: none; display: flex; align-items: center; gap: 10px; padding-top: 1px; }
.btn-undo { flex: none; display: inline-flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 760; color: #140e06; background: #ffb454; border: 1px solid transparent; padding: 9px 12px; border-radius: 9px; white-space: nowrap; box-shadow: 0 0 0 3px rgba(255,180,84,.12); }
.btn-undo.locked { color: #8b97a9; background: #131821; border-color: rgba(255,255,255,.1); box-shadow: none; }
.sync-action-note { font-size: 9px; line-height: 1.35; color: #8b97a9; }
.sync-action-note b { color: #cbd5e3; font-weight: 650; }

/* beat 6 */
.b6-grid { height: 100%; display: grid; grid-template-columns: 458px minmax(0, 1fr); gap: 16px; }
.drop-card { padding: 16px 17px 14px; display: flex; flex-direction: column; gap: 12px; height: 100%; min-height: 0; }
.dropzone { flex: 1; min-height: 0; border: 1.5px dashed rgba(110,231,168,.48); background: linear-gradient(180deg, rgba(110,231,168,.075), rgba(110,231,168,.025)); border-radius: 14px; padding: 20px 18px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 10px; }
.drop-icon { width: 60px; height: 60px; border-radius: 17px; background: rgba(110,231,168,.11); border: 1px solid rgba(110,231,168,.34); display: grid; place-items: center; box-shadow: 0 0 30px rgba(110,231,168,.09); }
.drop-title { font-size: 21px; font-weight: 760; color: #fff; letter-spacing: -.02em; line-height: 1.15; }
.drop-title b { color: #6ee7a8; font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: 18px; }
.drop-sub { font-size: 10.5px; line-height: 1.45; color: #9aa6b8; max-width: 330px; }
.drop-pills { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: center; }
.file-pill { font: 700 10px/1 ui-monospace, "SF Mono", Menlo, monospace; color: #6ee7a8; background: rgba(110,231,168,.11); border: 1px solid rgba(110,231,168,.32); padding: 6px 8px; border-radius: 7px; }
.drop-list { flex: none; display: flex; flex-direction: column; gap: 6px; }
.drop-list div { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; background: rgba(4,7,12,.36); border: 1px solid rgba(255,255,255,.065); border-radius: 8px; padding: 7px 9px; }
.drop-list b { font-size: 10px; font-weight: 660; color: #f2f5fa; white-space: nowrap; }
.drop-list span { font-size: 8.5px; color: #8b97a9; text-align: right; white-space: nowrap; }
.end-card { padding: 26px 30px 20px; display: flex; flex-direction: column; gap: 15px; height: 100%; min-height: 0; background: radial-gradient(520px 260px at 88% 8%, rgba(255,180,84,.11), transparent 65%), linear-gradient(180deg, rgba(255,255,255,.03), rgba(255,255,255,.005)), #0f1217; }
.end-brand { display: flex; align-items: center; gap: 13px; flex: none; }
.end-name { font-size: 30px; font-weight: 800; letter-spacing: -.035em; color: #fff; line-height: 1.05; margin-bottom: 4px; }
.verpill { display: inline-block; vertical-align: 3px; font: 700 10px/1 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: 0; color: #6ee7a8; background: rgba(110,231,168,.1); border: 1px solid rgba(110,231,168,.28); padding: 5px 7px; border-radius: 999px; margin-left: 4px; }
.end-tagline { flex: none; font-size: 30px; font-weight: 760; line-height: 1.17; letter-spacing: -.032em; color: #fff; max-width: 660px; }
.end-hook { flex: none; font-size: 12px; line-height: 1.5; color: #9aa6b8; max-width: 630px; }
.end-hook b { color: #dbe3ee; font-weight: 650; }
.cta-box { flex: none; border-radius: 14px; border: 1px solid rgba(255,180,84,.34); background: linear-gradient(105deg, rgba(255,180,84,.13), rgba(255,180,84,.025) 70%), #10141b; padding: 14px 16px; display: flex; flex-direction: column; gap: 5px; }
.cta-kicker { font: 700 9.5px/1.3 ui-monospace, "SF Mono", Menlo, monospace; letter-spacing: .09em; text-transform: uppercase; color: #ffd08a; }
.cta-link { font-size: 20px; font-weight: 740; letter-spacing: -.025em; color: #fff; line-height: 1.2; white-space: nowrap; }
.cta-sub { font-size: 9.5px; line-height: 1.4; color: #b8a58e; }
.end-chips { flex: none; display: flex; flex-wrap: wrap; gap: 6px; }
.end-proof { flex: none; display: grid; grid-template-columns: 0.9fr 0.9fr 1.2fr; gap: 8px; }
.end-proof div { background: rgba(4,7,12,.36); border: 1px solid rgba(255,255,255,.07); border-radius: 10px; padding: 9px 10px; min-width: 0; }
.end-proof b { display: block; margin-top: 4px; font-size: 10px; color: #f2f5fa; font-weight: 660; line-height: 1.25; white-space: normal; }
.end-proof small { display: block; margin-top: 3px; font-size: 7.5px; line-height: 1.3; color: #8b97a9; white-space: nowrap; }
.end-card .panel-foot { margin-top: auto; font-size: 8.5px; }

/* footer timeline */
.footer { height: 18px; flex: none; display: flex; align-items: center; gap: 12px; }
.foot-left, .foot-right { font-size: 8px; font-weight: 650; letter-spacing: .1em; color: #6f7b8d; white-space: nowrap; }
.foot-right { color: #8b97a9; }
.seg-progress { flex: 1; display: flex; gap: 5px; align-items: center; }
.seg { flex: 1; height: 4px; border-radius: 999px; background: rgba(255,255,255,.1); overflow: hidden; }
.seg i { display: block; height: 100%; width: 0%; border-radius: 999px; background: linear-gradient(90deg, #ff9f45, #ffb454); }
"""

JS = r"""
(() => {
  'use strict';
  const META = __BEAT_META__;
  const beats = Array.from(document.querySelectorAll('.beat'));
  const segs = Array.from(document.querySelectorAll('.seg i'));
  const bannerText = document.getElementById('banner-text');
  const beatChip = document.getElementById('beat-chip');
  const simPill = document.getElementById('sim-pill');
  const footRight = document.getElementById('foot-right');
  const DISCLOSURE = {
    '1': 'ILLUSTRATIVE SIMULATION', '2': 'ILLUSTRATIVE SIMULATION',
    '3': 'ILLUSTRATIVE SIMULATION', '4': 'ILLUSTRATIVE SIMULATION',
    '5': 'ILLUSTRATIVE SIMULATION', '6': 'PRODUCT OVERVIEW · V0.5.0'
  };
  let currentBeat = 0;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function easeOut(k) { k = clamp(k, 0, 1); return 1 - Math.pow(1 - k, 3); }
  function easeInOut(k) { k = clamp(k, 0, 1); return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; }

  window.__renderFrame = function(beat, t) {
    beat = Number(beat);
    currentBeat = beat;
    const meta = META[String(beat)];
    bannerText.textContent = meta[1];
    beatChip.textContent = meta[0];
    if (simPill) {
      simPill.style.display = '';
      simPill.textContent = DISCLOSURE[String(beat)] || 'ILLUSTRATIVE SIMULATION';
    }
    footRight.textContent = meta[2];
    beats.forEach((el) => el.classList.toggle('active', Number(el.dataset.beat) === beat));
    segs.forEach((el, idx) => {
      const n = idx + 1;
      if (n < beat) el.style.width = '100%';
      else if (n === beat) el.style.width = (clamp(t / 3.0, 0, 1) * 100).toFixed(1) + '%';
      else el.style.width = '0%';
    });
    const active = beats.find((el) => Number(el.dataset.beat) === beat);
    if (!active) return;
    // Atmosphere: rain drift + lantern glow pulse (deterministic, subtle).
    const rainShift = ((t * 10) % 16).toFixed(2);
    active.querySelectorAll('.rainG').forEach((g) => g.setAttribute('transform', 'translate(0 ' + rainShift + ')'));
    const glow = 0.86 + 0.14 * Math.sin((t / 3.0) * Math.PI * 2);
    active.querySelectorAll('.lantern-glow').forEach((el) => el.setAttribute('opacity', glow.toFixed(3)));

    if (beat === 1) {
      const k = easeOut(clamp(t / 1.35, 0, 1));
      const pct = 24 + (94.2 - 24) * k;
      const scaled = (pct / 125) * 100;
      const fill = document.getElementById('b1-gate-fill');
      const mark = document.getElementById('b1-gate-mark');
      if (fill) fill.style.width = scaled.toFixed(1) + '%';
      if (mark) mark.style.left = scaled.toFixed(1) + '%';
      const rows = active.querySelectorAll('.trace-row');
      const hot = Math.floor((t * 1.35) % 4);
      rows.forEach((r, i) => r.classList.toggle('hot', i === hot));
    } else if (beat === 2) {
      const g1 = document.getElementById('b2-cue1');
      const g2 = document.getElementById('b2-cue2');
      const d1 = document.getElementById('b2-dot1');
      const d2 = document.getElementById('b2-dot2');
      const pulseA = 0.5 + 0.5 * Math.sin(t * 4.2);
      const pulseB = 0.5 + 0.5 * Math.sin(t * 4.2 + Math.PI * 0.8);
      if (g1) g1.style.opacity = (0.9 + 0.1 * pulseA).toFixed(3);
      if (g2) g2.style.opacity = (0.9 + 0.1 * pulseB).toFixed(3);
      if (d1) d1.style.transform = 'scale(' + (0.9 + 0.35 * pulseA).toFixed(3) + ')';
      if (d2) d2.style.transform = 'scale(' + (0.9 + 0.35 * pulseB).toFixed(3) + ')';
      const fps = document.getElementById('b2-fps');
      if (fps) fps.style.textShadow = '0 0 ' + (8 + 10 * pulseA).toFixed(1) + 'px rgba(110,231,168,.22)';
    } else if (beat === 3) {
      const row = document.getElementById('b3-row1');
      const pulse = 0.5 + 0.5 * Math.sin(t * 3.6);
      if (row) row.style.boxShadow = '0 0 0 1px rgba(255,180,84,' + (0.14 + 0.22 * pulse).toFixed(3) + '), 0 0 ' + (18 + 14 * pulse).toFixed(1) + 'px rgba(255,180,84,' + (0.08 + 0.12 * pulse).toFixed(3) + ')';
      const scrubMark = document.getElementById('b3-scrub-mark');
      if (scrubMark) scrubMark.style.boxShadow = '0 0 0 ' + (3 + 5 * pulse).toFixed(1) + 'px rgba(255,180,84,' + (0.12 + 0.16 * pulse).toFixed(3) + ')';
    } else if (beat === 4) {
      const k1 = easeOut(clamp((t - 0.25) / 1.15, 0, 1));
      const pct1 = 9 + (95.2 - 9) * k1;
      const fill1 = document.getElementById('b4-cov-fill');
      const mark1 = document.getElementById('b4-cov-marker');
      if (fill1) fill1.style.width = pct1.toFixed(1) + '%';
      if (mark1) mark1.style.left = pct1.toFixed(1) + '%';
      const k2 = easeOut(clamp((t - 0.55) / 1.1, 0, 1));
      const rate = document.getElementById('b4-rate-fill');
      const silence = document.getElementById('b4-silence-fill');
      if (rate) rate.style.width = (6 + 34 * k2).toFixed(1) + '%';
      if (silence) silence.style.width = (12 + 66 * k2).toFixed(1) + '%';
    } else if (beat === 5) {
      const k = easeInOut(clamp((t - 0.7) / 0.95, 0, 1));
      const left = 90 - 40 * k;
      const mark = document.getElementById('b5-mark');
      const live = document.getElementById('b5-live');
      const undo = document.getElementById('b5-undo');
      const toast = document.getElementById('b5-toast');
      if (mark) {
        mark.style.left = left.toFixed(2) + '%';
        mark.classList.toggle('good', k > 0.985);
      }
      if (live) {
        const off = 2.4 * (1 - k);
        live.textContent = off <= 0.004 ? '0.00 s ✓' : '+' + off.toFixed(2) + ' s';
        live.style.color = off <= 0.004 ? '#6ee7a8' : '#ff9b9b';
      }
      if (undo) undo.classList.toggle('locked', k <= 0.985);
      if (toast) toast.textContent = k <= 0.985 ? '+2.40 s lag → syncing…' : '+2.40 s lag → corrected · 0.00 s';
    } else if (beat === 6) {
      const bob = Math.sin((t / 3.0) * Math.PI * 2) * 5;
      const icon = document.getElementById('b6-dropicon');
      if (icon) icon.style.transform = 'translateY(' + (-2 + bob).toFixed(2) + 'px)';
      const dz = document.getElementById('b6-dropzone');
      if (dz) dz.style.borderColor = 'rgba(110,231,168,' + (0.42 + 0.18 * (0.5 + 0.5 * Math.sin(t * 3.0))).toFixed(3) + ')';
      const cta = document.getElementById('b6-cta');
      if (cta) cta.style.boxShadow = '0 0 ' + (16 + 12 * (0.5 + 0.5 * Math.sin(t * 3.0))).toFixed(1) + 'px rgba(255,180,84,.10)';
    }
  };

  window.__validate = function(beat, t) {
    beat = Number(beat);
    if (typeof t !== 'undefined') window.__renderFrame(beat, t);
    const violations = [];
    const active = beats.find((el) => Number(el.dataset.beat) === beat);
    if (!active) return JSON.stringify({ ok: false, violations: ['missing beat ' + beat] });
    const stage = document.getElementById('stage').getBoundingClientRect();
    if (Math.round(stage.width) !== 1280 || Math.round(stage.height) !== 720) {
      violations.push('stage size ' + stage.width + 'x' + stage.height);
    }
    // Every bilingual stack must be vertically stacked.
    document.querySelectorAll('.as-stack, .cue-group').forEach((el) => {
      const dir = getComputedStyle(el).flexDirection;
      if (dir !== 'column') violations.push('non-column cue stack: ' + el.className + ' = ' + dir);
    });
    const bText = document.getElementById('banner-text');
    if (bText.scrollWidth > bText.clientWidth + 1) {
      violations.push('banner overflow: ' + bText.scrollWidth + ' > ' + bText.clientWidth);
    }
    // Collect visible text line boxes via Range (one entry per rendered line).
    const boxes = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null, false);
    let node;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue || !node.nodeValue.trim()) continue;
      const el = node.parentElement;
      if (!el) continue;
      const style = getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) < 0.01) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const rects = Array.from(range.getClientRects());
      rects.forEach((r) => {
        if (r.width < 1 || r.height < 1) return;
        const entry = { el: el, text: node.nodeValue.trim().slice(0, 40), r: r };
        if (r.left < -0.75 || r.top < -0.75 || r.right > 1280.75 || r.bottom > 720.75) {
          violations.push('text outside stage: "' + entry.text + '" (' + r.left.toFixed(1) + ',' + r.top.toFixed(1) + '–' + r.right.toFixed(1) + ',' + r.bottom.toFixed(1) + ')');
        }
        // Any clipping ancestor (overflow hidden) must fully contain the line box.
        let anc = el;
        while (anc && anc !== document.body) {
          const cs = getComputedStyle(anc);
          if (cs.overflow === 'hidden' || cs.overflowX === 'hidden' || cs.overflowY === 'hidden') {
            const ar = anc.getBoundingClientRect();
            if (r.left < ar.left - 1 || r.top < ar.top - 1 || r.right > ar.right + 1 || r.bottom > ar.bottom + 1) {
              violations.push('text clipped by .' + String(anc.className || anc.tagName).split(' ')[0] + ': "' + entry.text + '"');
              break;
            }
          }
          anc = anc.parentElement;
        }
        boxes.push(entry);
      });
    }
    // Pairwise text-line overlap check (ignore tiny rounding overlaps).
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i], b = boxes[j];
        if (a.el === b.el) continue;
        if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
        const ix = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
        const iy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        if (ix > 2.5 && iy > 2.5) {
          violations.push('text overlap: "' + a.text + '" vs "' + b.text + '" (' + ix.toFixed(1) + 'x' + iy.toFixed(1) + ')');
        }
      }
    }
    // Deduplicate messages for readability.
    const seen = new Set();
    const unique = violations.filter((v) => { if (seen.has(v)) return false; seen.add(v); return true; });
    return JSON.stringify({ ok: unique.length === 0, beat: beat, text_lines: boxes.length, violations: unique });
  };
})();
"""


def build_html(bench_summary=None) -> str:
    meta_json = json.dumps({str(k): v for k, v in BEAT_META.items()}, ensure_ascii=False)
    js = JS.replace("__BEAT_META__", meta_json)
    body = "".join([
        beat_1_html(), beat_2_html(), beat_3_html(),
        beat_4_html(), beat_5_html(), beat_6_html(bench_summary),
    ])
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>All Subs — 18s Showcase</title>
<style>{CSS}</style></head>
<body>
<div class="stage" id="stage">
  <div class="banner">
    <span class="beat-chip" id="beat-chip">01 / 06</span>
    <div class="banner-text" id="banner-text">1 · Retrieve existing human subtitles first — 2.4 s, $0</div>
    <span class="sim-pill" id="sim-pill">ILLUSTRATIVE SIMULATION</span>
    <div class="banner-brand"><span class="mark">{logo(15)}</span><span>ALL SUBS</span></div>
  </div>
  <main class="main" id="main">
    {body}
  </main>
  <footer class="footer">
    <span class="foot-left mono">RETRIEVE FIRST · GENERATE LOCALLY ONLY WHEN NEEDED</span>
    <span class="seg-progress"><span class="seg"><i></i></span><span class="seg"><i></i></span><span class="seg"><i></i></span><span class="seg"><i></i></span><span class="seg"><i></i></span><span class="seg"><i></i></span></span>
    <span class="foot-right mono" id="foot-right">BEAT 01 / 06 · 2.4 s · $0</span>
  </footer>
</div>
<script>{js}</script>
</body></html>'''


# ─────────────────────────────────────────────────────────────────────────────
# Minimal stdlib WebSocket + Chrome DevTools Protocol client
# ─────────────────────────────────────────────────────────────────────────────


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class WebSocket:
    def __init__(self, url: str):
        parsed = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((parsed.hostname, parsed.port), timeout=45)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {parsed.path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed")
            buf += chunk
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("WebSocket handshake failed: %r" % head[:160])

    def _read(self, n: int) -> bytes:
        out = b""
        if self.buf:
            take = min(n, len(self.buf))
            out, self.buf = self.buf[:take], self.buf[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise RuntimeError("WebSocket closed")
            out += chunk
        return out

    def send(self, data, opcode: int = 1) -> None:
        payload = data.encode("utf-8") if isinstance(data, str) else data
        mask = os.urandom(4)
        n = len(payload)
        frame = bytearray([0x80 | opcode])
        if n < 126:
            frame.append(0x80 | n)
        elif n < 65536:
            frame.append(0x80 | 126)
            frame += struct.pack(">H", n)
        else:
            frame.append(0x80 | 127)
            frame += struct.pack(">Q", n)
        frame += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(frame) + masked)

    def recv(self) -> str:
        chunks = []
        while True:
            b1, b2 = self._read(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if masked else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 9:
                self.send(payload, opcode=10)
                continue
            if opcode == 8:
                raise RuntimeError("WebSocket closed by browser")
            chunks.append(payload)
            if fin:
                return b"".join(chunks).decode("utf-8", "replace")


class ChromeSession:
    def __init__(self, chrome: str, profile_dir: str, url: str):
        self.port = free_port()
        self.ws = None
        self.next_id = 0
        self.proc = subprocess.Popen(
            [
                chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                "--force-device-scale-factor=1", f"--window-size={W},{H}",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                "--disable-background-networking", "--disable-component-update",
                "--disable-sync", "--mute-audio", "--disable-popup-blocking",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = self._page_target()
            self.ws = WebSocket(ws_url)
            self.call("Page.enable")
            self.call("Runtime.enable")
            self.call("Emulation.setDeviceMetricsOverride", {
                "width": W, "height": H, "deviceScaleFactor": 1, "mobile": False,
            })
            self.goto(url)
        except Exception:
            self.close()
            raise

    def _page_target(self) -> str:
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}/json/list", timeout=2
                ) as resp:
                    targets = json.load(resp)
                for target in targets:
                    if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                        return target["webSocketDebuggerUrl"]
            except Exception:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError("Chrome exited before exposing a page target")
            time.sleep(0.15)
        raise RuntimeError("Timed out waiting for headless Chrome")

    def call(self, method: str, params: dict | None = None) -> dict:
        if self.ws is None:
            raise RuntimeError("Chrome WebSocket is not connected")
        self.next_id += 1
        mid = self.next_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == mid:
                if "error" in message:
                    raise RuntimeError(f"CDP {method} failed: {message['error']}")
                return message.get("result", {})

    def goto(self, url: str) -> None:
        target_name = os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(url).path))
        self.call("Page.navigate", {"url": url})
        deadline = time.time() + 25
        state_expr = (
            "(() => ({href: location.href, ready: document.readyState, "
            "beats: document.querySelectorAll('.beat').length}))()"
        )
        while time.time() < deadline:
            try:
                state = self.evaluate(state_expr)
            except Exception:
                state = None
            if isinstance(state, dict):
                href = state.get("href") or ""
                href_path = urllib.parse.unquote(urllib.parse.urlparse(href).path)
                if (
                    href.startswith("file://")
                    and target_name
                    and os.path.basename(href_path) == target_name
                    and state.get("ready") == "complete"
                    and state.get("beats") == BEATS
                ):
                    return
            time.sleep(0.05)
        raise RuntimeError(f"Timed out loading showcase HTML from {url}")

    def evaluate(self, expression: str):
        result = self.call("Runtime.evaluate", {
            "expression": expression, "returnByValue": True, "awaitPromise": True,
        })
        if "exceptionDetails" in result:
            raise RuntimeError("JS exception: %s" % result["exceptionDetails"])
        return result["result"].get("value")

    def screenshot(self, path: Path) -> None:
        result = self.call("Page.captureScreenshot", {
            "format": "png", "fromSurface": True, "captureBeyondViewport": False,
        })
        raw = base64.b64decode(result["data"])
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("Chrome returned a non-PNG screenshot")
        width, height = struct.unpack(">II", raw[16:24])
        if (width, height) != (W, H):
            raise RuntimeError(f"screenshot is {width}x{height}, expected {W}x{H}")
        path.write_bytes(raw)

    def close(self) -> None:
        ws = getattr(self, "ws", None)
        if ws is not None:
            try:
                self.call("Browser.close")
            except Exception:
                pass
            try:
                ws.sock.close()
            except Exception:
                pass
        proc = getattr(self, "proc", None)
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                if proc.poll() is None:
                    proc.wait(timeout=2)
            except Exception:
                pass


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError("Google Chrome / Chromium not found; set CHROME=/path/to/chrome")


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"{name} not found on PATH")
    return path


def render_frames(html_path: Path, frames_dir: Path, chrome: str) -> None:
    frames_dir.mkdir(parents=True, exist_ok=True)
    profile = frames_dir.parent / "chrome-profile"
    session = None
    last_error = None
    try:
        for attempt in range(1, 4):
            shutil.rmtree(profile, ignore_errors=True)
            try:
                session = ChromeSession(chrome, str(profile), html_path.as_uri())
                break
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    time.sleep(0.25 * attempt)
        if session is None:
            raise RuntimeError(
                f"Failed to start headless Chrome after 3 attempts: {last_error}"
            )
        for beat in range(1, BEATS + 1):
            # Layout validation at start, middle and end of each beat.
            for probe_t in (0.0, 1.5, 3.0):
                report = json.loads(session.evaluate(
                    f"window.__renderFrame({beat}, {probe_t}); window.__validate({beat})"
                ))
                if not report.get("ok"):
                    raise RuntimeError(
                        f"Layout validation failed on beat {beat} at t={probe_t}:\n  "
                        + "\n  ".join(report.get("violations", []))
                    )
            print(f"  beat {beat}/{BEATS}: layout clean ({report.get('text_lines')} text lines)")
            for i in range(FRAMES_PER_BEAT):
                t = i / FPS
                session.evaluate(f"window.__renderFrame({beat}, {t})")
                session.screenshot(frames_dir / f"b{beat}_{i:03d}.png")
            print(f"  beat {beat}/{BEATS}: {FRAMES_PER_BEAT} frames rendered")
    finally:
        if session is not None:
            session.close()


def encode_video(ffmpeg: str, frames_dir: Path, out_mp4: Path) -> None:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for beat in range(1, BEATS + 1):
        cmd += ["-framerate", str(FPS), "-i", str(frames_dir / f"b{beat}_%03d.png")]
    chains = []
    labels = []
    for idx in range(BEATS):
        label = f"v{idx}"
        chains.append(f"[{idx}:v]settb=AVTB,fps={FPS},format=yuv420p,setpts=PTS-STARTPTS[{label}]")
        labels.append(f"[{label}]")
    prev = labels[0]
    for idx, offset in enumerate(TRANSITION_OFFSETS, start=1):
        out_label = f"x{idx}"
        chains.append(
            f"{prev}{labels[idx]}xfade=transition=fade:duration={XFADE}:offset={offset}[{out_label}]"
        )
        prev = f"[{out_label}]"
    chains.append(f"{prev}trim=duration={TOTAL_SECONDS},setpts=PTS-STARTPTS[vout]")
    cmd += [
        "-filter_complex", ";".join(chains),
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-t", str(TOTAL_SECONDS),
        "-movflags", "+faststart", "-an", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)


def encode_gif(ffmpeg: str, mp4: Path, out_gif: Path) -> None:
    # Try the richest compact palette first; drop colours only if needed to stay <= GIF_MAX_BYTES.
    last_colors = None
    for colors in (48, 40, 32, 24):
        last_colors = colors
        graph = (
            f"[0:v]fps={GIF_FPS},scale=960:540:flags=lanczos,split[s0][s1];"
            f"[s0]palettegen=max_colors={colors}:stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle"
        )
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(mp4), "-filter_complex", graph,
            "-loop", "0", str(out_gif),
        ]
        subprocess.run(cmd, check=True)
        if out_gif.stat().st_size <= GIF_MAX_BYTES:
            return
    raise RuntimeError(
        f"demo-clip.gif exceeds {GIF_MAX_BYTES} bytes even at {last_colors} colours"
    )


def probe_media_duration(path: Path) -> float | None:
    """Return container duration in seconds via ffprobe, or None if unavailable."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe, "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return float(lines[-1])
    except ValueError:
        return None


def verify_duration(seconds: float) -> None:
    if not (MIN_DURATION <= seconds <= MAX_DURATION):
        raise RuntimeError(
            f"media duration {seconds:.3f} s out of range "
            f"({MIN_DURATION:.0f}-{MAX_DURATION:.0f} s)"
        )


def verify_outputs(mp4: Path, gif: Path, duration: float | None = None) -> None:
    mp4_size = mp4.stat().st_size
    gif_size = gif.stat().st_size
    if not (MIN_MEDIA_BYTES <= mp4_size <= MP4_MAX_BYTES):
        raise RuntimeError(f"demo-clip.mp4 size out of range: {mp4_size} bytes")
    if not (MIN_MEDIA_BYTES <= gif_size <= GIF_MAX_BYTES):
        raise RuntimeError(f"demo-clip.gif size out of range: {gif_size} bytes")
    if mp4.read_bytes()[4:8] != b"ftyp":
        raise RuntimeError("demo-clip.mp4 lacks an MP4 ftyp header")
    if gif.read_bytes()[:6] != b"GIF89a":
        raise RuntimeError("demo-clip.gif lacks a GIF89a header")
    if duration is not None:
        verify_duration(duration)
    else:
        for media in (mp4, gif):
            probed = probe_media_duration(media)
            if probed is not None:
                verify_duration(probed)
    print(f"  demo-clip.mp4: {mp4_size / 1024:.1f} KB")
    print(f"  demo-clip.gif: {gif_size / 1024:.1f} KB")


def main() -> int:
    keep = "--keep-frames" in sys.argv
    chrome = find_chrome()
    ffmpeg = require_tool("ffmpeg")
    work = Path(tempfile.mkdtemp(prefix="allsubs-showcase-"))
    try:
        html_path = work / "showcase.html"
        html_path.write_text(build_html(load_benchmark_summary()), encoding="utf-8")
        frames_dir = work / "frames"
        print("Rendering 18 s showcase (6 beats × 3 s, 1280×720, 24 fps)…")
        render_frames(html_path, frames_dir, chrome)
        print("Encoding MP4 (H.264, yuv420p, +faststart, 0.35 s xfades)…")
        encode_video(ffmpeg, frames_dir, OUT_MP4)
        print("Encoding GIF (960×540, 10 fps, palette-optimized)…")
        encode_gif(ffmpeg, OUT_MP4, OUT_GIF)
        verify_outputs(OUT_MP4, OUT_GIF)
        print(f"Wrote {OUT_MP4}")
        print(f"Wrote {OUT_GIF}")
        if keep:
            print(f"Kept frames in {work}")
            return 0
    finally:
        if keep:
            # Still remove the Chrome profile, keep HTML/frames for inspection.
            shutil.rmtree(work / "chrome-profile", ignore_errors=True)
        else:
            shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
