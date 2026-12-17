# Chrome Web Store Listing — All Subs

> Last Updated: 2026-12-18 · Version 0.5.0

## Store Listing

**Extension Name**
All Subs

**Short Description**
Synchronized bilingual subtitles for web video: recovers existing tracks first, or captions locally with AI when none exist.

**Detailed Description**
All Subs adds synchronized, bilingual subtitles to web videos that lack captions in your language.

Instead of blindly running speech recognition on every video, All Subs checks for existing subtitles first — YouTube tracks, site-native tracks, and public subtitle libraries checked for runtime fit — and only creates captions with AI when no usable track exists.

Key features:
- Existing subtitles first: recovers YouTube, site-native, or library subtitle tracks in seconds whenever a valid track exists
- Local-first AI captions: connects to your free, open-source All Subs engine on your Mac so audio stays on your computer while only caption text is translated
- Opt-in Cloud mode with explicit consent: faster audio-to-subtitle captioning only when you choose Cloud mode and confirm the consent prompt — audio never leaves your device unless you opt in
- Play your own subtitles: drag and drop a local .srt or .vtt file onto the video to play it instantly — your file is processed locally and sent nowhere
- Searchable transcript: open a transcript drawer, search for any word or line, and click a result to jump straight to that moment in the video
- Customizable bilingual captions: choose from three visual themes, adjust caption size and position with sliders, and show original-language lines above the translation
- Timing tools: nudge subtitles by 0.5 s or 0.1 s, reset with one click, run Check sync to fix drift automatically, and undo a sync with one click to restore exact timing
- Wrong-film recovery: if an automatic match picks the wrong film, search by title or enter an IMDb ID to choose the right subtitle track
- Transparent provenance: always shows whether captions came from YouTube, the site, a subtitle library, an imported file, or AI, with a one-click "Use AI instead" override
- Refine and cancel: refine a caption track with a whole-film pass or cancel a running job at any time
- Export: download any generated or imported track as WebVTT (.vtt) or SubRip (.srt), including bilingual subtitles

How to use:
1. Install and start the free, open-source All Subs local engine on your Mac (see the project homepage for two-command setup).
2. Open Settings in the extension to pair it with your local engine (or copy the access token from the project terminal) and add your own translation or subtitle-library API keys.
3. Open a web video and press Alt+Shift+A (or click the AS button on the player) to load captions. Press Alt+Shift+C to show or hide captions at any time.
4. Optional: drag and drop a local .srt or .vtt file onto the player, or open the transcript to search and seek.

Privacy note:
All Subs has no hosted servers, no accounts, and no analytics. Your preferences are kept in your browser profile, and caption requests go only to your own local engine at 127.0.0.1:8765. The local engine is paired with your browser extension using a private access token and rejects requests from other websites. Any third-party subtitle or translation requests are made directly by your local engine using your own API keys. Audio only leaves your device if you explicitly choose Cloud mode, and offline mode works with no network access at all. Local .srt/.vtt playback sends nothing anywhere.

Support & source code (MIT license):
https://github.com/mattdani21/all-subs/issues

**Category**
Accessibility

**Single Purpose**
Displays synchronized bilingual subtitles over web video players by communicating with a user-run local caption engine.

**Primary Language**
English

## Graphics & Assets

| Asset | Dimensions | Status | Filename |
|-------|-----------|--------|----------|
| Store Icon | 128×128 PNG | ✅ Ready | `extension/icons/icon-128.png` |
| Toolbar Icons | 16/32/48 PNG | ✅ Ready | `extension/icons/icon-{16,32,48}.png` |
| Screenshot 1 — Bilingual Overlay | 1280×800 | ✅ Ready | `docs/store/screenshot-1-overlay-1280x800.png` |
| Screenshot 2 — Transcript Drawer | 1280×800 | ✅ Ready | `docs/store/screenshot-2-transcript-1280x800.png` |
| Screenshot 3 — Settings & Engine Health | 1280×800 | ✅ Ready | `docs/store/screenshot-3-settings-1280x800.png` |
| Small Promo Tile | 440×280 | ✅ Ready | `docs/store/promo-small-440x280.png` |
| Marquee Promo Tile | 1400×560 | ✅ Ready | `docs/store/promo-marquee-1400x560.png` |

### Screenshot Notes
- Screenshot 1: Video player with the dual-cue bilingual overlay rendered cleanly (theme/size/position controls visible) and the compact All Subs panel showing route provenance.
- Screenshot 2: Searchable transcript drawer with click-to-seek lines and a local `.srt`/`.vtt` import in progress.
- Screenshot 3: Settings page with local engine health indicators, pairing status, and privacy-first key storage.

## Permissions Justification

| Permission | Type | Justification |
|------------|------|---------------|
| `storage` | permissions | Stores user subtitle preferences (target language, bilingual toggle, theme, size/position, mode choice, per-site timing offsets, and consent state) so settings persist across browsing sessions. |
| `activeTab` | permissions | Allows the toolbar popup and keyboard shortcuts (`Alt+Shift+A` to toggle the panel, `Alt+Shift+C` to toggle captions) to act on the currently active video tab when triggered by the user. |
| `http://127.0.0.1:8765/*` | host_permissions | Communicates with the user's locally running All Subs caption engine on loopback port 8765 to pair, request subtitle jobs, poll progress, import local files, and fetch cues from HTTPS video pages. |
| `http://localhost:8765/*` | host_permissions | Same local loopback engine communication when the user configures `localhost` instead of `127.0.0.1`. |
| `<all_urls>` (content script) | content_scripts | Detects HTML5 `<video>` players across diverse video hosts and embedded players so the user can display synchronized subtitles or drop a local `.srt`/`.vtt` file on any non-DRM video page they visit. |

## Privacy & Data Use

### Data Collection

**Does the extension collect user data?** Yes (preferences are stored in your browser profile; the current video page URL/title/stream URL is sent to the user's own local engine on `127.0.0.1:8765` only when the user opens the panel or clicks "Caption this video"; local `.srt`/`.vtt` files you drop are processed only in the browser and never sent off-device).

**Route-specific data flow (matches https://mattdani21.github.io/all-subs/#privacy 1:1):**

| Route | Leaves your Mac | Stays on your Mac | Third parties |
|-------|-----------------|-------------------|---------------|
| YouTube / site-native | Nothing — cue text to DeepSeek only if translating to another language | Audio & video | DeepSeek (cue text only, when translating) |
| Library (Wyzie) | Cleaned title + year to Wikidata; IMDb ID + target language to Wyzie | Audio & video | Wikidata, Wyzie |
| This Mac (AI) | Cue text only to DeepSeek (`api.deepseek.com`) | Audio, video & Whisper model | DeepSeek (text only) |
| Cloud (opt-in) | 32 kbps mono audio chunks to OpenRouter (`openrouter.ai`), only after explicit consent in the extension | Video | OpenRouter |
| Offline (exp.) | Nothing (outbound network calls forbidden) | Everything | None |
| Local `.srt` / `.vtt` import | Nothing — parsed entirely in your browser | File contents, timing & preferences | None |

| Data Type | Collected? | Transmitted Off-Device? | Purpose | Shared with Third Parties? |
|-----------|-----------|------------------------|---------|---------------------------|
| Personally identifiable info | No | No | — | No |
| Health info | No | No | — | No |
| Financial info | No | No | — | No |
| Authentication info | No | No | — | No |
| Personal communications | No | No | — | No |
| Location | No | No | — | No |
| Web history | No | No | — | No |
| User activity | Yes (preferences only) | Yes (via browser profile sync) | Persist caption language, bilingual display, theme, sizing/position, and mode preferences | No |
| Website content | Yes (active video page URL, title, and stream URL when user initiates captioning) | No (sent only to user's local `127.0.0.1` engine) | Fetch or generate synchronized subtitles for the active video | No |
| Local subtitle files (`.srt`/`.vtt`) | No (processed only in your browser) | No | Display subtitles you choose to drop onto the player | No |

### Data Use Certification
- [x] Data is NOT sold to third parties
- [x] Data is NOT used for purposes unrelated to the extension's core functionality
- [x] Data is NOT used for creditworthiness or lending purposes

## Privacy Policy

**Privacy Policy URL**
https://mattdani21.github.io/all-subs/#privacy (or `https://github.com/mattdani21/all-subs#what-leaves-your-machine`)

## Distribution

**Visibility**: Public
**Regions**: All regions

## Developer Info

**Publisher Name**: Matt (`mattdani21`)
**Contact Email**: *(fill in developer dashboard contact email before submission)*
**Support URL**: https://github.com/mattdani21/all-subs/issues
**Homepage URL**: https://github.com/mattdani21/all-subs

## Version History

| Version | Date | Changes | Status |
|---------|------|---------|--------|
| 0.5.0 | 2026-12-18 | Added searchable click-to-seek transcript, drag-and-drop `.srt`/`.vtt` playback, three caption themes with size/position sliders, timing nudges and automatic sync with one-click undo, wrong-film title/IMDb search, `.srt` export, Refine/Cancel controls, `Alt+Shift+C` caption toggle, secure local engine pairing, and explicit consent before Cloud mode. | Draft |
| 0.4.0 | 2026-11-25 | Added crisp PNG extension icons (16/32/48/128), zero-idle-CPU overlay rendering, event-driven video discovery, per-site offset reset, OpenRouter key configuration in Settings, and standalone CWS ZIP build (`./allsubs package`). | Draft |
| 0.3.1 | 2026-11-16 | Added subtitle provenance display and "Use AI instead" override. | Unpacked only |
| 0.3.0 | 2026-11-15 | Added Check sync, per-site offsets, Cloud mode toggle, and YouTube native captions. | Unpacked only |
