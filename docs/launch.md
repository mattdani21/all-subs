# All Subs v0.5.0 — Quiet Release & 10-Day Distribution Playbook

**Positioning:** *Why transcribe a two-hour film when the subtitles already exist? The hard part is knowing when to trust them.*

This is a disciplined distribution plan for a zero-follower builder. The goal is earned developer attention and reproducible evidence, not a spike. Treat all supplied traction figures and conversion multipliers as unverified directional evidence, not forecasts. **Never coordinate votes or ask anyone to upvote; never assume Trending or front-page placement.** Only invest in a Chrome Web Store listing or Homebrew tap if real install-friction reports show up after release.

- **Repo**: https://github.com/mattdani21/all-subs
- **Live page**: https://mattdani21.github.io/all-subs/
- **Engineering essay**: https://mattdani21.github.io/all-subs/essay.html
- **Interactive 4-Gates demo**: https://mattdani21.github.io/all-subs/demo.html
- **Release**: https://github.com/mattdani21/all-subs/releases/tag/v0.5.0

---

## Pre-Flight: Quiet Release Checklist

Ship quietly first, verify every public asset, then open distribution channels. Do not point people at a broken page or a missing release asset.

### Release gates (all must be green before tagging)

- [ ] Review all unpublished commits (currently 18) for secrets, licensing and unintended public artifacts; exclude internal review notes, caches and unused internal probe scripts from the public tree.
- [ ] `./allsubs test` passes (all existing 40 tests) and `./allsubs demo --check` passes.
- [ ] `python3 test/benchmark.py --check` is reproducible and reports **zero incorrect accepts on designated negative fixtures**; `docs/data/benchmark-results.json` records fixture provenance, config, expected outcome, observed decision, latency, alignment error and fallback cost.
- [ ] **Media pre-push verification:** before pushing `v0.5.0`, run `python3 docs/media/record_showcase.py` and `ALLSUBS_REQUIRE_MEDIA=1 python3 -B -m unittest discover -s test -p test_media_hygiene.py -v` so `docs/media/demo-clip.mp4` and `docs/media/demo-clip.gif` are verified present, valid (`ftyp` / `GIF89a` headers and size limits), and 15–25 s duration (via `ffprobe` when available) with zero skipped tests. Then check `git status --ignored` (remove transient caches such as `docs/store/__pycache__`) and review `git status` for stray files and commit hygiene before pushing. Keep text-only worker branches free of generated binaries; render and include them only in the approved release/integration step.
- [ ] Desktop and mobile presentation of `docs/index.html`, `docs/essay.html` and `docs/demo.html` works; the simulator makes zero external media or engine requests.
- [ ] **Five unfamiliar testers** reach the interactive 4-Gates demo payoff within 30 seconds without assistance (watch, do not coach; fix any friction before launch).
- [ ] **Separate publication approval** is recorded before pushing `v0.5.0`, publishing Pages or posting anywhere.

### Quiet release mechanics

- [ ] Push the approved `v0.5.0` tag and release; verify `AllSubs-0.5.0.zip`, `AllSubs-extension-0.5.0.zip` and `SHA256SUMS.txt` are downloadable and checksums verify.
- [ ] Set GitHub repository `homepageUrl` to `https://mattdani21.github.io/all-subs/`.
- [ ] Set repository topics: `subtitles`, `whisper-cpp`, `chrome-extension`, `bilingual`, `macos`, `python`.
- [ ] Upload `docs/social-card.png` as the GitHub Social Preview image (Repo → Settings → Social preview).
- [ ] Verify the live public pages load over HTTPS with no console errors: `index.html`, `essay.html`, `demo.html`, plus `docs/media/demo-clip.mp4` and `docs/media/demo-clip.gif`.
- [ ] Verify the live README renders the above-the-fold GIF, quick links and the Simulated vs. Measured vs. Real Extension table.
- [ ] Do a final clean-profile check of the interactive demo: no login, no API key, no install, no network requests, local `.srt`/`.vtt` drop works.
- [ ] Confirm no internal review notes, caches, `.env` files or personal paths are present in the public tree or release ZIPs.

---

## Ready-to-Attach Media Kit

Use native uploads where the platform supports video; link previews are fallback only.

| Asset | File | Spec / best used for |
|---|---|---|
| **18-second Ink & Rain walkthrough (MP4)** | `docs/media/demo-clip.mp4` | 1280×720, 24 fps, H.264 + faststart, captioned. Synthetic `Ink & Rain` illustrative simulation. Native upload for Reddit, X, LinkedIn, Bilibili. |
| **18-second Ink & Rain walkthrough (GIF)** | `docs/media/demo-clip.gif` | 960×540, 10 fps, palette-optimized. Synthetic `Ink & Rain` illustrative simulation. GitHub README, V2EX, chat/forums that disallow video. |
| **Hero / Social Card** | `docs/social-card.png` | GitHub Social Preview, X/LinkedIn lead image. |
| **Architecture diagram** | `docs/router-diagram.png` | Retrieval-first route explanation; second image or article figure. |
| **Four Gates card** | `docs/media/gates-card.png` | Gate counterexamples (wrong cut, rain hallucination, drift, Cloud failover). |
| **Benchmarks & cost card** | `docs/media/benchmarks-card.png` | Measured pipeline optimizations; always pair with benchmark/essay links, not forecasts. |
| **Real film frame** | `docs/hero.png` | Optional proof-of-work screenshot over *Shadow* (2018). |
| **Clean artwork** | `docs/media/artwork-hero.jpg` | Text-free 16:9 banner for articles or video thumbnails. |
| **Chrome Web Store kit** | `docs/store/*` | `screenshot-1-overlay-1280x800.png`, `screenshot-2-transcript-1280x800.png`, `screenshot-3-settings-1280x800.png`, `promo-small-440x280.png`, `promo-marquee-1400x560.png` — only use if a store listing is live or explicitly shown as previews. |

**Disclosure line to reuse everywhere:** *Author here. I built All Subs; the browser demo and 18-second clip are illustrative simulations of the overlay and gates using the synthetic Ink & Rain fixture, while the benchmark runs the real local engine on five rights-cleared synthetic fixtures (`zh-en-clean-retrieve`, `wrong-cut-overrun-negative`, `rain-silence-hallucination-negative`, `pal-ntsc-drift-sync`, `ja-en-retrieval-miss-asr`). Source is MIT.*

---

## Day 1 — Show HN (Primary Engineering Anchor)

### URL to submit

Submit **`https://mattdani21.github.io/all-subs/essay.html`** as the primary URL.

Why not the repo root? A zero-follower builder gets one honest look. A direct raw GitHub link reads as a star request; an engineering essay with a concrete counterexample narrative, measured 5-fixture benchmark, failure write-ups and a playable 4-Gates demo gives HN something to evaluate on technical merit. Put the GitHub repo and release link in the first author comment. If the essay is unavailable for any reason, submit the repo URL and link the essay in the first comment. Do not submit both simultaneously, and do not ask anyone to upvote or comment.

### Neutral title options (pick one, no hype)

1. `Show HN: All Subs – Subtitle recovery first, local Whisper only when needed`
2. `Why transcribe a 2-hour film when subtitles exist? Four gates for trusting web subs`
3. `Show HN: Retrieval-first subtitles for web video (stdlib Python + Chrome MV3)`

Avoid superlatives, "revolutionary", "10x", traction claims or emoji. Day 1 post from your personal account during a normal weekday morning in a high-attention timezone; answer technical questions for the first few hours.

### First author comment (ready to post)

> Author here. All Subs started because a 116-minute Chinese film on bilibili.tv had no subtitle track, and I wanted to watch it that night. The obvious move was Whisper plus an LLM over two hours of audio. The better move was checking whether human subtitles already existed — and then figuring out when to trust them.
>
> Architecture: a Chrome MV3 extension talks only to a loopback-only local engine on `127.0.0.1:8765` (stdlib Python, no third-party Python deps). Retrieval checks YouTube tracks, site-native tracks, then Wikidata → IMDb → Wyzie, gated on 70–105% runtime coverage. Only when nothing usable exists — or when you click "Use AI instead" — does it run the AI mode you choose: local `whisper.cpp` on Apple Silicon Metal with prefix-cached translation (~11–17 min and ~$0.02–0.04 per 116-min film), opt-in Cloud chunks with explicit consent (~$0.30/film), or an experimental strict-offline mode with local Qwen3-4B. Retrieved tracks in my test took 2–8 s and $0.
>
> The hard part is the four validation gates, each learned from a real failure:
> 1. **Coverage (70–105%):** the first library match returned a heist film's subtitles for a 116-min feature; the last line landed 22 minutes after the credits (138 min / 116 min = 119% > 105%). Rejected before one cue was shown.
> 2. **Silence & speech-rate:** on rain and score, Whisper hallucinated "Thank you for watching" across 30-second stretches. Chunks ≥96% silent now skip Whisper, and segments below the speech-rate gate (1.2 chars/s on ≥10 s segments; 0.8 chars/s on ≥6 s; that phantom was 0.6 chars/s over 78% silence) are dropped.
> 3. **One-to-one sync & drift:** a wrong release isn't always a constant offset; PAL/NTSC runs at 1.0427×. "Check sync" samples three 30 s windows, fits `t' = scale·t + offset` with strict 1-to-1 line matching (11 matched lines, MAD 0.14 s in the demo), and "Undo sync" restores exact pre-sync timestamps.
> 4. **Cloud failover:** when opt-in Cloud mode hit a 402 mid-film, the session stayed local and resumed with This Mac Whisper instead of discarding completed chunks.
>
> Evidence instead of claims:
> - **5-fixture reproducible benchmark** (`python3 test/benchmark.py --check`) over five rights-cleared synthetic fixtures: `zh-en-clean-retrieve`, `wrong-cut-overrun-negative`, `rain-silence-hallucination-negative`, `pal-ntsc-drift-sync`, and `ja-en-retrieval-miss-asr`, spanning languages, timing drift, wrong candidates and retrieval failure. It records fixture provenance, config, expected outcome, observed decision, latency, alignment error, fallback cost and failures; negative fixtures have zero incorrect accepts. Results and hardware are checked in at `docs/data/benchmark-results.json`.
> - **Engineering essay** with methodology, gate counterexamples and failures (the URL above).
> - **Zero-install interactive demo** at https://mattdani21.github.io/all-subs/demo.html: a browser simulation of the overlay using the synthetic `Ink & Rain` fixture, with a dual-speaker bilingual stack, searchable click-to-seek transcript, local `.srt`/`.vtt` drop, and the 4-gates Failure Lab. No engine, no API key, no network requests. It is clearly labelled as an illustrative simulation, not live ASR.
>
> Security boundary: paired 48-hex-character Bearer token (`0600`), loopback bind, strict Host/Origin/Content-Type validation, extension-only CORS echo (never `*`), content-script endpoint allowlist, extension-only Cloud consent, and an offline mode tested to make zero outbound network calls.
>
> Honest limits: macOS-first and terminal-installed (unpacked extension until store review); tested end-to-end on one 116-min film plus small fixtures; DRM is out of scope; Cloud bills your OpenRouter account; offline mode is experimental and needs 16 GB+ RAM. The benchmark is five fixtures, evidence for the routing/gates logic, not proof that every film is solved.
>
> Code and v0.5.0 release ZIPs with SHA256SUMS: https://github.com/mattdani21/all-subs
> Happy to answer methodology or failure-mode questions; independent reproductions and critical issues are especially useful.

---

## Days 2–4 — Tailored Community Drops

Rule for every community: read and follow its self-promotion rules first, disclose authorship, contribute value in the comments, attach `docs/media/demo-clip.mp4` natively where permitted, and never ask for votes or cross-post identical text. If a subreddit disallows launch posts, skip it rather than arguing.

### r/LocalLLaMA (local AI / inference focus)

- **Title:** `All Subs: retrieval-first subtitles, local whisper.cpp + prefix-cached translation, strict offline mode`
- **Attach:** `docs/media/demo-clip.mp4` (native upload) or `docs/demo.html` link in body.
- **Angle:** optimize for not running inference first; when local ASR is needed, silent chunks ≥96% are skipped before `whisper.cpp`; compact key→text JSON batches (`batch=60`, auto-halving) plus DeepSeek system-prompt context caching cut API calls 40% (30 → 18 per 1,050 cues) and prompt payloads 39%; offline mode uses `whisper.cpp` + Qwen3-4B via `llama.cpp` and is tested to make zero outbound network calls.
- **Body:** explain the four gates briefly, link the benchmark/essay, ask for feedback on local inference quality and cache/translation batching. State the limits: macOS-first, 16 GB+ for experimental offline mode, 5-fixture benchmark.

### r/macapps (macOS utility focus)

- **Title:** `All Subs v0.5.0 – bilingual captions for web video, retrieval first, local Whisper on Apple Silicon`
- **Attach:** `docs/media/demo-clip.mp4` or `docs/media/demo-clip.gif`.
- **Angle:** native Mac experience: `whisper.cpp` on Apple Silicon Metal, zero idle browser CPU (overlay uses event-driven `ResizeObserver`/`requestVideoFrameCallback` only while playing, 0 FPS idle), macOS LaunchAgent auto-start (`./allsubs service install`), `./allsubs doctor` health check, and **engine-free `.srt`/`.vtt` drop** for local subtitle files with no server required.
- **Body:** show the 18-second clip; link `docs/demo.html` and release ZIPs. Be explicit that install is terminal-based (`./allsubs setup --lite` skips the 1.5 GB model) and the extension is unpacked; ask what macOS install friction matters most before any Homebrew/signed-app work.

### r/opensource (engineering / repo craft focus)

- **Title:** `All Subs – MIT, stdlib-only Python engine, reproducible 5-fixture benchmark for subtitle trust`
- **Attach:** `docs/media/demo-clip.mp4` or `docs/media/demo-clip.gif`; link `docs/essay.html` and `test/benchmark.py`.
- **Angle:** open engineering: MIT license, zero Python dependencies beyond stdlib, 40+ tests including HTTP security and media hygiene, localhost Bearer-token trust boundary (loopback only, strict Host/Origin/Content-Type checks, extension-only CORS echo never `*`, endpoint allowlist), deterministic `./allsubs demo --check`, and a benchmark whose output includes fixture provenance, configuration, expected vs observed decisions, failures and fallback costs.
- **Body:** invite code review of the gates, server boundary and benchmark methodology; be candid that the extension is unpacked and macOS-first. Link `docs/data/benchmark-results.json`.

### r/LearnJapanese and r/ChineseLanguage (language-learning focus, where rules permit)

- **Title:** `Bilingual subtitle overlay + searchable transcript for web video (plus instant local .srt/.vtt drop)`
- **Attach:** `docs/media/demo-clip.mp4` or `docs/media/demo-clip.gif`.
- **Angle:** learner experience: stacked golden source + white translation for **two overlapping speakers**, 3 visual themes with size/position sliders, searchable transcript with click-to-seek, timing nudge ±0.1 s/±0.5 s, and an **engine-free local `.srt`/`.vtt` drop** that works over web video with no server, API key or upload. If existing target-language subtitles are found, retrieval takes 2–8 s and $0.
- **Body:** link the zero-install playground first; mention that the playground is a simulation and the real extension handles web pages. Check each subreddit's self-promotion rules and post as a learner-friendly tool, not a growth ask.

---

## Days 5–10 — Asymmetric CJK / Cross-Ecosystem Wave

The project's origin is a CJK film on bilibili.tv, so the strongest second-wave fit is Chinese-language developer and video communities. Localize the write-up; do not paste English marketing copy.

### V2EX (`/go/share` or `/go/create`)

- **Post title:** `All Subs：先找现成字幕，找不到才本地 Whisper（开源 MIT，零 Python 依赖）`
- **Angle / write-up:**
  - 起因：在 bilibili.tv 看一部 116 分钟的华语片，没有字幕轨道；第一反应是 Whisper + LLM，后来意识到先找现成的人工字幕更快更便宜。
  - 路由：Wikidata → IMDb → Wyzie 先检索，运行时长覆盖率 70–105% 门控；命中约 2–8 秒、$0。没有可用字幕才按选择运行 macOS Metal `whisper.cpp` + 前缀缓存翻译，或显式同意的 Cloud 模式；离线模式禁止外联。
  - 四道校验（每条都来自真实失败）：错版字幕 119% > 105%（多出 22 分钟片尾）；雨声/配乐幻听 “Thank you for watching”（0.6 字/秒、78% 静音）；一对一内容同步与速度漂移（演示 11 行匹配、MAD 0.14 秒，支持 PAL/NTSC 1.0427×，包含 CJK bigram 匹配与一键 Undo）；Cloud 402 中途失败后本地会话保留并回退。
  - 安全边界：仅 `127.0.0.1:8765`、Bearer token、严格 Host/Origin/Content-Type、扩展专属 CORS、离线零外联测试。
  - 零安装体验：在线交互 4-Gates 演示（纯浏览器模拟，无引擎/无密钥/无外部媒体请求）+ 工程文章 + 5 个权利清晰样本的可复现基准。
  - 诚实局限：macOS 优先、终端安装（`./allsubs setup --lite` 可跳过 1.5 GB 模型）、扩展需手动加载、未上架 Chrome 商店、DRM 不支持、基准目前 5 个样本。
  - 链接：`https://mattdani21.github.io/all-subs/demo.html` · `https://mattdani21.github.io/all-subs/essay.html` · `https://github.com/mattdani21/all-subs`
- **Attach:** `docs/media/demo-clip.gif` (V2EX-friendly) or link the MP4.

### Bilibili

- **Format:** 20-second native upload using `docs/media/demo-clip.mp4` (drop it in as the 18-second clip; add an end card or pinned comment for links).
- **Title:** `先找字幕，再决定要不要本地 Whisper：开源双语字幕工具 All Subs v0.5.0`
- **Description / pinned comment:** Explain the bilibili.tv origin, showcase Chinese/English bilingual subtitles with dual-speaker overlap, searchable transcript click-to-seek, engine-free `.srt`/`.vtt` drop, and the 4-gates failure lab. Link the zero-install demo (no engine/credentials) and GitHub repo; clearly mark the demo as a browser simulation of the extension UX. Do not ask viewers to upvote/triple or coordinate engagement.

### HelloGitHub

- **Submission template:**
  - **项目名称：** All Subs
  - **一句话介绍：** 先检索现有人工字幕，找不到再用本地 Whisper 转写翻译的 Chrome 扩展 + macOS 本地引擎（MIT，零 Python 第三方依赖）。
  - **项目亮点：**
    - 检索优先：Wikidata → IMDb → Wyzie，70–105% 运行时长覆盖率门控；命中约 2–8 秒、$0。
    - 四道校验：错版字幕拦截（119% > 105%）、静音/语速过滤（≥96% 静音跳过 Whisper）、一对一同步与 PAL/NTSC 1.0427× 漂移拟合 + Undo、Cloud 402 本地回退。
    - 零安装体验：浏览器交互演示（模拟覆盖层与四道门实验，无引擎/无密钥/无外部媒体请求）与可复现 5 样本基准。
    - 安全与隐私：仅回环地址 + Bearer token + 严格 Origin/Host 校验；本地 `.srt`/`.vtt` 拖放无需引擎；离线模式零外联。
  - **链接：** 演示 `https://mattdani21.github.io/all-subs/demo.html` · 文章 `https://mattdani21.github.io/all-subs/essay.html` · 仓库 `https://github.com/mattdani21/all-subs`
  - **备注：** 附 `docs/media/demo-clip.gif`；说明 macOS 优先、扩展未上架商店、终端安装；非营销号，欢迎复现与 issue。

---

## 24-Hour & 7-Day Scorecard

Record the numbers at **24 hours** and **7 days** after the Day 1 Show HN post. Use GitHub Traffic → Referrers, GitHub Pages analytics/access logs if available, and issue/PR search. Do not invent conversions or extrapolate forecasts from tiny samples.

| Signal | 24 h | 7 d | Where to read it / notes |
|---|---:|---:|---|
| Referrals by source | | | GitHub Traffic → Referrers; distinguish HN, Reddit, V2EX, Bilibili, HelloGitHub, direct |
| Essay page visits | | | GitHub Pages / server logs for `essay.html` |
| Demo page visits + interactive engagement | | | GitHub Pages / privacy-friendly page counter; note whether `.srt`/`.vtt` drop and gate lab were used |
| Independent benchmark reproductions | | | Issues/PRs/mentions reporting `python3 test/benchmark.py --check` output |
| GitHub issues opened | | | Count technical bugs vs questions vs install friction |
| GitHub pull requests opened | | | Count code/docs/benchmark contributions |
| GitHub stars | | | Directional only; never a goal by itself |
| Install-friction reports | | | Setup failures, unpacked-extension confusion, platform requests |

### Discipline rules after launch

- **Never coordinate votes** or ask friends/communities to upvote, boost or comment. Reply to technical questions; ignore bait.
- **Never assume Trending** or front-page placement. Treat any spike as a bonus, not a plan; if a post does not land, fix the explanation or evidence rather than reposting repeatedly.
- **Distinguish simulation from measurement** in every reply: `docs/demo.html` is a browser simulator; `test/benchmark.py` measures the real local engine on five rights-cleared fixtures; the extension is the installable product.
- **Invest in install infrastructure only on evidence:** Chrome Web Store approval and a Homebrew tap are not launch blockers. Reconsider them only if multiple independent users report the same install friction, and keep those decisions separate from the quiet v0.5.0 release.
- **Keep failures public:** add benchmark failures, wrong accepts (target: zero on negative fixtures) and reproduction notes to the essay/results rather than hiding them; credibility is the metric.
