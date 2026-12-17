<div align="center">

<img src="docs/social-card.png" alt="All Subs — Captions for the video nobody subtitled" width="100%">

<br><br>

[![CI](https://github.com/mattdani21/all-subs/actions/workflows/ci.yml/badge.svg)](https://github.com/mattdani21/all-subs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mattdani21/all-subs?color=ffb454&label=release)](https://github.com/mattdani21/all-subs/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-43d98b.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-macOS%20%2B%20Chrome%20MV3-232733.svg)](#quick-start-macos)
[![Zero Python Deps](https://img.shields.io/badge/engine-stdlib%20Python-232733.svg)](#layout)

**Subtitle recovery and AI captions for web video.**  
Checks usable existing subtitles first (2–8 s, free) — only transcribes and translates when nothing usable exists.

**[Try Interactive Browser Demo](https://mattdani21.github.io/all-subs/demo.html)** · **[Live Page](https://mattdani21.github.io/all-subs/)** · **[Quick Start](#quick-start-macos)** · **[10-Second Demo](#10-second-reproducible-demo)** · **[Security](#security--trust-boundary)** · **[Privacy](#what-leaves-your-machine)** · **[API](#api-local-engine)**

</div>

---

Built because a 116-minute Chinese film on bilibili.tv had no subtitle track and I wanted to watch it that night.

<p align="center">
  <img src="docs/hero.png" alt="All Subs rendering a retrieved subtitle track over Shadow (2018)" width="100%">
  <br>
  <sub>A retrieved subtitle track rendered live over <em>Shadow</em> (2018) via the Shadow DOM overlay.</sub>
</p>

## What's new in v0.5.0

- **Interactive browser demo + reproducible local proof** — try the overlay, searchable transcript, local `.srt`/`.vtt` drop, and the **4 Gates Failure Lab** at [docs/demo.html](https://mattdani21.github.io/all-subs/demo.html); verify the engine end-to-end locally in ten seconds with `./allsubs demo` (`./allsubs demo --check` runs in CI).
- **Hardened local trust boundary** — loopback-only engine with a 48-hex-character Bearer token paired via `/pair` or `./allsubs token`, strict `Host`/`Origin`/`Content-Type` validation, extension-only CORS echo (never `*`), a content-script endpoint allowlist, extension-only Cloud consent, and a tested strict zero-network offline guarantee.
- **Best-in-the-game subtitle UX** — overlapping dual-cue cinema overlay, 3 visual themes + size/position sliders + `Alt+Shift+C` toggle, searchable click-to-seek Transcript Drawer, instant drag-and-drop local `.srt`/`.vtt` import, manual Title/IMDb override search, 2-parameter PAL/NTSC drift sync + Undo Sync, post-hoc Refine & Cancel controls, and automatic SPA navigation reset.
- **Production packaging & ops** — macOS LaunchAgent via `./allsubs service install`, Homebrew formula [`packaging/allsubs.rb`](packaging/allsubs.rb), atomic `.part` model download + verification, `./allsubs caption <file>` creator CLI, LRU media cache eviction, SSE live progress stream, and a complete Chrome Web Store submission kit ([`CHROMEWEBSTORE.md`](CHROMEWEBSTORE.md) + `docs/store/`).

## Architecture — retrieve first, then the AI mode you choose

Every request checks existing subtitles first (cheapest, fastest, human-authored). If you drop a local `.srt`/`.vtt` file onto the player, it is used immediately with no network. Only when no usable track exists — or when you click **Use AI instead** — does the engine run the AI mode you explicitly selected. Retrieval never silently cascades into every AI mode below, and Cloud mode is never used without your explicit consent in the extension.

<p align="center">
  <img src="docs/router-diagram.png" alt="All Subs architecture diagram" width="100%">
</p>

| Route | When it runs | What happens | Measured time & cost |
|---|---|---|---|
| **Retrieve** | Always first (unless *Use AI instead* or a local file is dropped) | YouTube track → site-native track → Wikidata + IMDb + Wyzie library, gated on 70–105% runtime coverage | **2–8 s** (`~0.01 s` prefetched) · **$0** |
| **AI mode · This Mac** *(default AI)* | No usable track + **This Mac** selected | Local `whisper.cpp` (Apple Silicon Metal) + prefix-cached DeepSeek translation on compact cue text; audio stays local | **11–17 min** / 116 min · **~$0.02–0.04** |
| **AI mode · Cloud** *(opt-in, explicit consent)* | No usable track + **Cloud** selected in the extension | 32 kbps mono MP3 chunks → multimodal model (OpenRouter / Gemini Flash); falls back to local Whisper when available | **4.9 s / 60 s clip** · **~$0.30/film** |
| **AI mode · Offline** *(experimental opt-in)* | **This Mac** + *Translate offline* (16 GB+ RAM) | `whisper.cpp` + local Qwen3-4B via `llama.cpp`; strict zero-network guarantee | slower · **$0** · 100% offline |

Local `.srt`/`.vtt` import bypasses retrieval and AI entirely: the file is parsed and rendered directly in the browser, and nothing leaves your machine.

## Why the gates matter more than the models

<p align="center">
  <img src="docs/media/gates-card.png" alt="All Subs four engineering gates" width="100%">
</p>

The overlay badge always shows which route answered (*YouTube subs*, *official subs*, *library subs*, *cloud subs*, or *AI subs*), and **Use AI instead** lets you override any retrieved track for that video without changing your defaults. The [Interactive Browser Demo](https://mattdani21.github.io/all-subs/demo.html) includes a 4 Gates Failure Lab so you can see each failure mode and the gate that catches it.

## Speed, efficiency & cost

<p align="center">
  <img src="docs/media/benchmarks-card.png" alt="Measured performance and pipeline optimizations" width="100%">
</p>

What keeps v0.5.0 fast, lean, and cheap:

- **Prefix-cached compact translation** — deterministic film context (`FILM`, `SYNOPSIS`, `REGISTER`, sorted `GLOSSARY`) lives in the `system` prompt for DeepSeek automatic context caching; compact key→text JSON batches (`batch=60` with auto-halving recovery) cut API calls **40%** (`30 → 18` per 1,050 cues) and prompt payloads **39%**, skip non-verbal lines, reuse keep-alive HTTPS connections, and fail fast on `4xx` errors.
- **Lean audio & ASR pipeline** — lazy pipelined chunk slicing (`30s / 90s / 180s / 300s`), silent-chunk skipping before Whisper (`≥96%` silence), 2-window early-exit language detection, **29 ms** C-speed cue-window onset snapping, and automatic cleanup of temporary chunk WAVs/JSONs.
- **Zero idle browser CPU** — the overlay uses `ResizeObserver` + `requestVideoFrameCallback` *only* while playing with cues loaded (**0 FPS** when idle or paused), video discovery is event-driven via `MutationObserver`, and `/cues` streams with `gzip` (**91% smaller**: `121 KB → 10.6 KB`).
- **Operational leanness** — SSE live progress at `/api/jobs/{id}/events`, LRU eviction for cached media, atomic `.part` model download with checksum/length verification, and a compact stdlib-only engine.

## 10-second reproducible demo

The repo ships a self-contained local fixture so you can verify the system without finding a video or configuring an API key:

```bash
./allsubs demo          # 10-second reproducible local fixture walkthrough
./allsubs demo --check  # non-interactive assertions — used by CI
```

`./allsubs demo` exercises the local fixture end to end and reports each step; `--check` fails the process if any invariant regresses. Prefer no install at all? Open the [Interactive Browser Demo](https://mattdani21.github.io/all-subs/demo.html) to try the dual-cue overlay, searchable transcript, local `.srt`/`.vtt` import, and the 4 Gates Failure Lab in one page.

## Quick start (macOS)

```bash
git clone https://github.com/mattdani21/all-subs.git
cd all-subs
./allsubs setup            # installs ffmpeg, yt-dlp, whisper-cpp + 1.5 GB speech model (atomic verified download)
./allsubs start            # starts local engine on 127.0.0.1:8765
./allsubs demo             # optional: 10-second local proof
```

> **Retrieval-first / Cloud-only fast install:** run `./allsubs setup --lite` to skip the 1.5 GB Whisper download until you need local transcription (`./allsubs model` pulls and verifies it later). A Homebrew formula is also provided at [`packaging/allsubs.rb`](packaging/allsubs.rb).

Load the Chrome extension once:

1. Open `chrome://extensions` and enable **Developer mode**
2. Click **Load unpacked** and select `extension/`
3. Open a video page and click **AS** (or press `Alt+Shift+A`)
4. Pair the extension with your local engine when prompted (or run `./allsubs token` to print/copy the token) and press `Alt+Shift+C` to toggle captions at any time

Configure API keys in the extension's **Settings** page (saved locally to `~/.allsubs/config.json` with `0600` permissions) or in `.env` (see [`.env.example`](.env.example)):

- `DEEPSEEK_API_KEY` — translation on the local ASR path
- `WYZIE_API_KEY` — optional, free at `store.wyzie.io/redeem` (1,000 lookups/day) for subtitle library retrieval
- `OPENROUTER_API_KEY` — optional, enables opt-in **Cloud** mode

Run `./allsubs doctor` (or `./allsubs doctor --json` for scripts) at any time to verify binaries, model, keys, token, and engine health.

## Security & Trust Boundary

All Subs runs a local HTTP engine on your Mac and lets a browser extension talk to it. The threat model is a malicious or compromised webpage, a DNS-rebinding or cross-origin request from another origin, another device on your LAN, or secrets accidentally leaking through logs or responses.

What the boundary enforces:

- **Loopback only + Host validation** — the engine binds `127.0.0.1:8765` and rejects a foreign `Host` header with `403`.
- **Bearer-token pairing** — `./allsubs token` prints (or `--rotate` rotates) a 48-hex-character token stored locally with `0600` permissions; `/pair` serves a public loopback pairing page containing it so the extension can pair. Every `/api/*` request must send `Authorization: Bearer <token>`; a missing or wrong token gets `401`.
- **Origin allowlist, no wildcard CORS** — `Origin` is checked on every request; foreign origins get `403`, and only valid `chrome-extension://<id>` origins are echoed in `Access-Control-Allow-Origin`. `*` is never returned.
- **Strict request parsing** — `POST` bodies must be JSON (`Content-Type: application/json`; otherwise `415`), are capped at `MAX_POST_BYTES` (`413` when oversized), and malformed JSON is rejected.
- **No secret or XSS leakage** — the `/jobs` dashboard HTML-escapes job titles, and `/health` exposes only capability booleans, never API keys or the bearer token.
- **Consent and offline guarantees** — Cloud mode is an explicit extension-only opt-in (audio never leaves the machine without it); offline mode forbids outbound network calls by policy and is covered by automated tests that block sockets/HTTP clients.
- **Extension-side allowlist** — content scripts may only call an allowlisted set of local-engine endpoints, and the background proxy restricts the engine base URL to loopback.

The local engine runs with your user privileges and invokes trusted local tools (`ffmpeg`, `yt-dlp`, `whisper.cpp`). Only run it on a machine you control, and verify release ZIP checksums from `SHA256SUMS.txt` before installing. DRM streams are out of scope.

## What leaves your machine

There is no hosted All Subs backend, no account, and no analytics. What leaves your Mac depends strictly on the route used:

| Route | Sent off-device | Stays on your Mac |
|---|---|---|
| **Local `.srt`/`.vtt` import** | **Nothing** | Everything (file parsed and rendered locally) |
| **YouTube / site-native track** | Nothing (cue text to DeepSeek only if translating to another language) | Audio & video |
| **Subtitle library (Wyzie)** | Cleaned title + year to Wikidata; IMDb ID + target language to Wyzie | Audio & video |
| **This Mac (local ASR)** | Cue text only to DeepSeek (`api.deepseek.com`) | Audio, video & Whisper model |
| **Cloud mode (opt-in)** | Compressed 32 kbps mono audio chunks to OpenRouter (`openrouter.ai`), only after explicit consent in the extension | Video |
| **Offline mode (experimental)** | **Nothing** (outbound network calls are forbidden) | Everything |

## Tested compatibility

| Site / source | Retrieval | AI generation | Status / notes |
|---|---|---|---|
| **bilibili.tv** | Library (Wyzie) | Verified (116-min film) | ✅ **Verified** — primary test target |
| **YouTube** | Native & auto captions (~2 s) | Best-effort (`yt-dlp` bot checks) | ✅ **Verified** retrieval · ⚠️ **Best-effort** generation; cookies opt-in via `ALLSUBS_YOUTUBE_COOKIES=1` |
| **Direct MP4 / HLS (`.m3u8`)** | Site track / library | Supported | ⚠️ **Best-effort** — sniffs stream URL in top & iframe players |
| **Local video files** | Local `.srt`/`.vtt` drop + `test/player.html` | Via `test/player.html` | ✅ **Verified** local path (no network) |
| **Other sites** | Best-effort | Best-effort | ⚠️ **Best-effort** — not systematically tested |
| **DRM (Netflix, Prime, Disney+)** | Not supported | Not supported | ⛔ **Unsupported** — encrypted streams are out of scope |

## Controls & keyboard shortcuts

- `Alt+Shift+A` — open or close the All Subs panel
- `Alt+Shift+C` — show or hide the caption overlay without closing the panel
- **Bilingual** — show original-language captions above the translation; choose from 3 visual themes and adjust caption size and position with sliders
- **Transcript** — open the searchable transcript drawer, type to filter, and click any line to seek the video there
- **Local `.srt`/`.vtt` drop** — drag a subtitle file onto the player (or use the file picker) to play it instantly; nothing leaves your machine
- **Title / IMDb override** — when automatic matching finds the wrong film, search by title or enter an IMDb ID (`tt...`) and pick the right track
- **`−0.5s` / `+0.5s` / `−0.1s` / `+0.1s` / `0s`** — nudge or reset subtitle timing; offsets are saved per video
- **Check sync** — samples three 30 s windows with one-to-one cue matching and fits a 2-parameter offset + PAL/NTSC scale; **Undo sync** restores the exact pre-sync timestamps
- **Refine** — run the whole-film synopsis/glossary pass after captions are ready
- **Cancel** — stop a running job immediately
- **Use AI instead** — bypass a retrieved track for the current video
- **Export `.vtt` / `.srt`** — download monolingual or bilingual captions
- **SPA navigation** — changing videos in a single-page app resets the overlay, job, and timing state automatically

## CLI & release artefacts

```bash
./allsubs setup [--lite]       # install dependencies (optionally skip the 1.5 GB model)
./allsubs model                # atomic .part download + verification of whisper large-v3-turbo
./allsubs doctor [--json]      # verify python, ffmpeg, whisper-cli, yt-dlp, model, keys, engine
./allsubs token [--rotate]     # print the engine Bearer token, or rotate it (re-pair the extension)
./allsubs start|stop|restart|status|logs
./allsubs service install|uninstall|status   # macOS LaunchAgent auto-start
./allsubs demo [--check]       # 10-second reproducible fixture demo; --check is CI-gated
./allsubs caption <file>       # creator CLI: transcribe, translate, review -> .srt
./allsubs test                 # compile check + unit, HTTP security, and Node overlay tests
./allsubs clean                # remove stale temporary job workdirs and show cache size
./allsubs package              # build release ZIPs + SHA256SUMS.txt in dist/
```

Package manager and store extras: [`packaging/allsubs.rb`](packaging/allsubs.rb) (Homebrew formula) and the Chrome Web Store submission kit in [`CHROMEWEBSTORE.md`](CHROMEWEBSTORE.md) + `docs/store/`.

Every GitHub release includes three verified artefacts:

1. `AllSubs-<ver>.zip` — curated source release (engine, extension with icons, CLI, tests, license)
2. `AllSubs-extension-<ver>.zip` — standalone Chrome Web Store bundle (`extension/` at zip root)
3. `SHA256SUMS.txt` — SHA-256 checksums for verification

## API (local engine)

All `/api/*` endpoints require `Authorization: Bearer <token>` (token from `./allsubs token` or `/pair`). `POST` requests must also send `Content-Type: application/json`; bodies are size-capped, and CORS only echoes valid `chrome-extension://` origins. `/health` and `/pair` are public on loopback.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | public engine version, capabilities, binaries, model, key presence, RAM, job count |
| `GET` | `/pair` | public loopback pairing page containing the bearer token for the extension |
| `GET` | `/api/jobs` | authenticated list of job snapshots |
| `GET`/`POST` | `/api/config` | read setup state / save or clear API keys (`0600` config) |
| `POST` | `/api/jobs` | `{url, target, mode, duration, asr, translator, force, imdb_id, ...}` create or reuse a job |
| `GET` | `/api/jobs/{id}` | status, stage, progress, track provenance, token/cost usage |
| `GET` | `/api/jobs/{id}/cues?from=N` | paginated cues `{i,s,e,x,t}` (gzip-compressed) |
| `GET` | `/api/jobs/{id}/events` | Server-Sent Events live progress stream (`event: status`) |
| `POST` | `/api/jobs/{id}/import` | import local `.srt`/`.vtt` text as a done job (no network) |
| `POST` | `/api/jobs/{id}/refine` | run the whole-film synopsis/glossary pass |
| `POST` | `/api/jobs/{id}/align` | one-to-one, 2-parameter sync check (offset + scale) |
| `POST` | `/api/jobs/{id}/align/undo` | restore exact pre-sync timestamps (`409` if nothing to undo) |
| `POST` | `/api/jobs/{id}/cancel` | cancel a running job and signal its cancel event |
| `GET` | `/api/jobs/{id}.vtt` | WebVTT export (`?bilingual=1` for source + translation) |
| `GET` | `/api/jobs/{id}.srt` | SubRip export (`?bilingual=1` for source + translation) |
| `GET` | `/api/providers/search` | search title/IMDb candidates for manual override |
| `POST` | `/api/prefetch` | warm probe + library lookup while the panel opens |

## Known limits

- macOS-first (Apple Silicon Metal for `whisper.cpp`). Linux should work; Windows has no install path yet.
- Overlay cannot attach to a bare `<video>` element in fullscreen (only container fullscreen).
- Library tracks occasionally come from a different cut; use **Check sync** + **Undo sync**, `±0.1s`/`±0.5s`, local `.srt`/`.vtt` import, or **Use AI instead**.
- Cloud mode is opt-in and bills your OpenRouter account; offline mode is experimental and needs 16 GB+ RAM.
- Alpha quality: unsigned local engine, unpacked extension until Chrome Web Store review (publication kit ready in [`CHROMEWEBSTORE.md`](CHROMEWEBSTORE.md)).

## Layout

```
allsubs                  CLI: setup, model, doctor, token, start/stop, service, demo, caption, test, clean, package
packaging/allsubs.rb     Homebrew formula
engine/captions.py       probe, native/YouTube subs, audio, whisper, sync (2-param), prefix-cached LLM
engine/providers.py      Wikidata → IMDb → Wyzie resolver + coverage gate + search
engine/cloud_asr.py      opt-in multimodal cloud chunk captioning (32 kbps MP3, retries)
engine/local_llm.py      experimental offline translation via llama.cpp
engine/creator.py        creator CLI pipeline (transcribe -> translate -> review -> .srt)
engine/server.py         stdlib ThreadingHTTPServer API, auth boundary, gzip, SSE, job runner, cache
extension/               MV3 Chrome extension: dual-cue overlay, transcript, drag-drop import, options, popup
docs/demo.html           interactive browser demo + 4 Gates Failure Lab
docs/store/              Chrome Web Store screenshots and promo tiles
test/                    30+ unit, HTTP security, and Node overlay tests, local harness, Playwright e2e
```

## Licence

MIT. The film in the screenshot is *Shadow* (2018), used only to demonstrate the tool.
