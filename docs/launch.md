# Sharing & Launch Kit — All Subs v0.5.0

- **Repo**: https://github.com/mattdani21/all-subs
- **Live page**: https://mattdani21.github.io/all-subs/
- **Interactive browser demo**: https://mattdani21.github.io/all-subs/demo.html
- **10-second local proof**: `./allsubs demo` (and `./allsubs demo --check`, run in CI)
- **Release (v0.5.0)**: https://github.com/mattdani21/all-subs/releases/tag/v0.5.0

## Ready-to-Attach Media Assets

| Asset | File | Best used for |
|---|---|---|
| **Hero / Social Card** (`2400×1260`) | `docs/social-card.png` | Lead image for X, LinkedIn, & GitHub Social Preview (Repo → Settings → Social preview) |
| **Architecture Diagram** (`3200×1840`) | `docs/router-diagram.png` | Image 2 on LinkedIn carousel / Tweet 3 in X thread |
| **The Four Gates Card** (`2800×1800`) | `docs/media/gates-card.png` | Image 3 on LinkedIn / Tweet 4 ("A router is gates, not if-statements") |
| **Benchmarks & Cost Card** (`2800×1680`) | `docs/media/benchmarks-card.png` | Image 4 on LinkedIn / Tweet 5 (measured numbers & optimizations) |
| **Real Film Frame** (`1200×499`) | `docs/hero.png` | Tweet 2 or standalone proof-of-work screenshot over *Shadow* (2018) |
| **Clean Artwork** (`16:9`) | `docs/media/artwork-hero.jpg` | Text-free banner / Substack / blog header |
| **CWS Screenshot 1 — Bilingual Overlay** (`1280×800`) | `docs/store/screenshot-1-overlay-1280x800.png` | Chrome Web Store listing / carousel image showing the dual-cue overlay |
| **CWS Screenshot 2 — Transcript Drawer** (`1280×800`) | `docs/store/screenshot-2-transcript-1280x800.png` | Chrome Web Store listing / searchable click-to-seek transcript |
| **CWS Screenshot 3 — Settings & Engine Health** (`1280×800`) | `docs/store/screenshot-3-settings-1280x800.png` | Chrome Web Store listing / pairing, settings, privacy-first keys |
| **CWS Small Promo Tile** (`440×280`) | `docs/store/promo-small-440x280.png` | Chrome Web Store small promo tile |
| **CWS Marquee Promo Tile** (`1400×560`) | `docs/store/promo-marquee-1400x560.png` | Chrome Web Store marquee promo tile |

---

## LinkedIn — Primary Post (Recommended)

**Attach 4 images in order** (renders as a clean swipeable visual deck):
1. `docs/social-card.png`
2. `docs/router-diagram.png`
3. `docs/media/gates-card.png`
4. `docs/media/benchmarks-card.png`

> Every AI tool I build now starts with the same question: has someone already done this work?
>
> I wanted to watch a 116-minute Chinese film on bilibili.tv that had no subtitle track. The obvious instinct was to throw Whisper + an LLM at two hours of audio. Instead, I built **All Subs** as a router that tries *not* to generate captions unless it has to:
>
> 1. **Retrieve first (2–8 s, $0)** — checks YouTube tracks, site-native tracks, and public subtitle libraries (Wikidata → IMDb → Wyzie), gated on runtime coverage.
> 2. **This Mac — default AI (~$0.02–0.04/film)** — runs `whisper.cpp` locally on Apple Silicon so audio never leaves the laptop; only compact, prefix-cached cue batches go to DeepSeek.
> 3. **Cloud — opt-in with explicit consent (~$0.30/film)** — compresses chunks to 32 kbps MP3 for a single multimodal pass (OpenRouter / Gemini Flash), with automatic failover to local Whisper when available.
> 4. **Offline — experimental (16 GB+)** — `whisper.cpp` + local Qwen3-4B. Outbound network calls are forbidden.
>
> The surprising part wasn't the models. It was the gates:
> - My first library lookup matched a heist movie's subtitles onto a 116-minute film — the last line landed 22 minutes after the credits. That's why tracks must span 70–105% of runtime.
> - Left alone on rain and score, Whisper hallucinates "Thank you for watching" across 30-second stretches. Silent chunks now skip Whisper completely, and a speech-rate gate drops music hallucinations.
> - Cut drift isn't a constant offset: PAL/NTSC runs at 1.0427×. Sync now fits both offset and scale, with one-click **Undo sync**.
>
> **v0.5.0 is live — and you can try it right now without installing anything:** the new interactive browser demo has the overlay, a searchable click-to-seek transcript, local `.srt`/`.vtt` drag-and-drop, and a **4 Gates Failure Lab**:
> https://mattdani21.github.io/all-subs/demo.html
>
> For a reproducible local proof, `./allsubs demo` runs a 10-second fixture end to end (`./allsubs demo --check` is CI-gated).
>
> I also hardened the localhost trust boundary in v0.5.0: a paired Bearer token (`./allsubs token`), strict Host/Origin/Content-Type validation, extension-only CORS (never `*`), extension-only Cloud consent, and a tested zero-network offline guarantee. Plus the subtitle UX I actually wanted: 3 themes, size/position sliders, `Alt+Shift+C`, searchable transcript seek, Title/IMDb override when the wrong film matches, Refine/Cancel, and bilingual `.vtt`/`.srt` export.
>
> Open source (MIT), zero Python dependencies beyond stdlib, macOS + Chrome MV3. Still alpha and terminal-installed (`./allsubs setup --lite` skips the 1.5 GB model if you just want retrieval/cloud), with a Homebrew formula and a complete Chrome Web Store submission kit ready.
>
> Code + v0.5.0 release ZIPs in the comments (or directly at https://github.com/mattdani21/all-subs).

*(Tip: on LinkedIn, dropping the raw link in the first comment or keeping it at the very end both work; attaching the 4 images natively gets much higher reach than a bare link preview.)*

---

## LinkedIn — Short / Punchy Variant

**Attach 1 image:** `docs/media/gates-card.png` (or `docs/social-card.png`)

> Most AI features have one button: *generate*.
>
> I open-sourced **All Subs** (Chrome extension + local macOS engine) to caption foreign films that have no subtitles — and the best speedup wasn't a faster model. It was checking whether a human already made the subtitles first.
>
> • Existing track (YouTube / library): **2–8 seconds, $0**
> • Local `whisper.cpp` + prefix-cached DeepSeek: **~$0.02–0.04 / feature film**, audio stays on your Mac
> • Opt-in Cloud multimodal: **4.9 s per 60 s clip**, explicit consent, fails over to local Whisper
>
> The hard engineering isn't calling models — it's the gates: catching a retrieved track running 22 minutes past the credits, skipping silent chunks before Whisper hallucinates over rain, and fitting offset + PAL/NTSC drift with 1-to-1 sync and Undo.
>
> **v0.5.0** adds an interactive browser demo (try it in one click, including the 4 Gates Failure Lab), a searchable click-to-seek transcript, local `.srt`/`.vtt` drag-and-drop, and a hardened localhost trust boundary (paired Bearer token, strict Host/Origin checks, zero-network offline mode). Local proof: `./allsubs demo`.
>
> MIT, stdlib Python, zero hosted backend.
> Demo: https://mattdani21.github.io/all-subs/demo.html
> GitHub: https://github.com/mattdani21/all-subs

---

## X.com — Single Launch Post

**Attach 2 images:** `docs/social-card.png` + `docs/router-diagram.png`

> Built an open-source Chrome extension + local Mac engine that puts bilingual captions on web videos with no subtitle track.
>
> The trick: it tries *not* to run AI.
>
> • Retrieve existing track: 2–8s, $0
> • Local Whisper + prefix-cached DeepSeek: ~$0.02–0.04/film (audio stays local)
> • Opt-in Cloud: 4.9s/min, explicit consent, fails over to local
> • Browser overlay: 0 FPS idle CPU
>
> v0.5.0 adds a live browser demo (overlay + searchable transcript seek + local .srt/.vtt drop + 4 Gates Failure Lab), a hardened localhost Bearer-token boundary, and 2-param PAL/NTSC sync + Undo.
>
> Try it: https://mattdani21.github.io/all-subs/demo.html
> `./allsubs demo` proves it locally in 10s.
> MIT · https://github.com/mattdani21/all-subs

---

## X.com — 6-Tweet Technical Thread

### 1/
**Attach:** `docs/social-card.png`

> Most AI apps jump straight to generation.
>
> I built **All Subs** — a Chrome extension + local Mac engine for subtitling foreign films — around the opposite rule:
>
> Check if a human already made the subtitles first. Only run a model when nothing usable exists.
>
> Just shipped v0.5.0 (MIT). Try the live browser playground (overlay, transcript seek, local .srt/.vtt drop, 4 Gates Failure Lab):
> https://mattdani21.github.io/all-subs/demo.html
>
> Quick breakdown of the router, the gates, and the hardening 🧵

### 2/
**Attach:** `docs/hero.png`

> Started because I wanted to watch *Shadow* (2018) on bilibili.tv and it had zero subtitles.
>
> Instead of waiting 15 minutes for local ASR, Route 1 resolves Title + Year → Wikidata → IMDb → Wyzie and overlays 1,072 human-authored cues in ~8 seconds (and ~0.01 s once the panel prefetches).
>
> Don't pay a model to redo work someone already did. And if a match is wrong, search by Title or IMDb and pick the right film — or drop your own .srt/.vtt.

### 3/
**Attach:** `docs/router-diagram.png`

> When no usable track exists (or you click "Use AI instead"), it runs the mode you pick — retrieval never silently cascades through every mode:
>
> • **This Mac (default)**: lazy-sliced chunks → silent-chunk skip → `whisper.cpp` (Metal) → prefix-cached DeepSeek (~$0.02–0.04/film, audio stays local)
> • **Cloud (opt-in, explicit consent)**: 32 kbps MP3 → Gemini Flash (~4.9s/60s, ~$0.30/film), no 1.5 GB model needed
> • **Offline (16 GB+)**: Whisper + local Qwen3-4B, outbound network forbidden
>
> Reproducible proof: `./allsubs demo` (10 seconds) and `./allsubs demo --check` in CI.

### 4/
**Attach:** `docs/media/gates-card.png`

> Models are the easy part. **A router is gates, not if-statements.**
>
> Four real failures that shaped the code:
> 1. First IMDb match gave a heist movie's subs running **22 min past the credits** → 70–105% coverage gate
> 2. Whisper hallucinated "Thank you for watching" over rain → silence skip + speech-rate gate
> 3. Cloud 402 mid-film → failover to local Whisper
> 4. Cut drift → 1-to-1 content sync fitting 2 parameters (`t' = scale·t + offset`, PAL/NTSC 1.0427×) + Undo sync
>
> Every gate is interactive in the browser demo's **4 Gates Failure Lab**: https://mattdani21.github.io/all-subs/demo.html

### 5/
**Attach:** `docs/media/benchmarks-card.png`

> What v0.5.0 tightened up (all measured, zero external Python deps):
>
> • −40% LLM API calls (30 → 18 batches / 1,050 cues) + DeepSeek prefix caching
> • −39% smaller cue prompts (compact JSON + non-verbal skip)
> • −91% smaller browser cue stream (121 KB → 10.6 KB gzipped)
> • 29 ms C-speed onset snapping; 0 FPS idle browser CPU
> • Hardened localhost boundary: paired Bearer token via `./allsubs token`, strict Host/Origin/Content-Type checks, extension-only CORS echo (never `*`), extension-only Cloud consent, zero-network offline guarantee
> • Subtitle UX: searchable click-to-seek transcript, local .srt/.vtt drop, 3 themes + size/position, `Alt+Shift+C`, Refine/Cancel, bilingual .vtt/.srt export
> • Ops: macOS LaunchAgent (`./allsubs service install`), Homebrew formula, atomic `.part` model download, LRU media cache, SSE progress

### 6/
*(No image — lets the GitHub / GitHub Pages link card render cleanly via `og:image`!)*

> Honest limits: macOS-first, terminal install (`./allsubs setup --lite` skips the 1.5 GB model for retrieval/cloud), no DRM (Netflix/Prime out of scope), alpha quality.
>
> Try it in your browser: https://mattdani21.github.io/all-subs/demo.html
> Live page: https://mattdani21.github.io/all-subs/
> v0.5.0 release ZIPs + source: https://github.com/mattdani21/all-subs

---

## High-Engagement Follow-Up Replies (Optional)

- **"Can I try it without installing anything?"**
  > Yes — the interactive browser demo runs the full overlay, searchable transcript seek, local `.srt`/`.vtt` drag-and-drop, and the 4 Gates Failure Lab right in the page: https://mattdani21.github.io/all-subs/demo.html
  > For the actual engine on your Mac, `./allsubs demo` gives a 10-second reproducible local proof (`./allsubs demo --check` is the CI gate).

- **"Why stdlib Python instead of Rust?"**
  > 94–97% of wall time on local ASR is already `whisper.cpp` (C++/Metal), and the rest is `ffmpeg` (C), `yt-dlp`, and network I/O. Rewriting the ~1,700-line engine in Rust moves caption latency by <1% while adding a build step. The only place Rust/Swift wins later is a signed macOS menu-bar installer + Chrome Native Messaging bridge.

- **GitHub Repo Polish Checklist (30 seconds in browser)**:
  1. Go to **GitHub → Settings → Social preview → Edit → Upload** `docs/social-card.png` (so pasting `github.com/mattdani21/all-subs` anywhere renders the custom card).
  2. Set the repo **Website** field to `https://mattdani21.github.io/all-subs/`.
  3. Recommended timing: LinkedIn Tue–Thu 08:00–09:30 SAST; X thread 15:00–17:00 SAST.
