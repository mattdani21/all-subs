"""Static guarantees for the All Subs zero-install web experience.

Runs completely offline with the Python standard library. It inspects the
published HTML in docs/ only; it does not require the local engine, the
benchmark JSON, or any media file to be present in the worktree.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ESSAY = DOCS / "essay.html"
INDEX = DOCS / "index.html"
DEMO = DOCS / "demo.html"

PAGES = (("essay.html", ESSAY), ("index.html", INDEX), ("demo.html", DEMO))

BENCHMARK_FIXTURES = (
    "zh-en-clean-retrieve",
    "wrong-cut-overrun-negative",
    "rain-silence-hallucination-negative",
    "pal-ntsc-drift-sync",
    "ja-en-retrieval-miss-asr",
)

DEMO_GATE_LINKS = (
    "demo.html#gate-wrongcut",
    "demo.html#gate-rain",
    "demo.html#gate-drift",
    "demo.html#gate-failover",
)


def read(path):
    return path.read_text(encoding="utf-8")


class CommonPageTests(unittest.TestCase):
    def test_all_three_pages_exist_and_define_dark_scheme(self):
        for name, path in PAGES:
            with self.subTest(page=name):
                self.assertTrue(path.is_file(), "%s is missing" % name)
                html = read(path)
                self.assertIn("<!doctype html>", html.lower())
                self.assertRegex(html, r'<html\s+lang="en"')
                self.assertIn('name="viewport"', html)
                self.assertIn("color-scheme: dark", html)
                self.assertIn("prefers-reduced-motion", html)
                self.assertIn("0.5.0", html)

    def test_no_personal_paths_or_hardcoded_secrets(self):
        secret_patterns = (
            r"/Users/",
            r"\bsk-[A-Za-z0-9_-]{20,}\b",
            r"\b(?:api[_-]?key|token|secret)\s*[:=]\s*[\"'][A-Za-z0-9_-]{16,}[\"']",
        )
        for name, path in PAGES:
            html = read(path)
            for pattern in secret_patterns:
                with self.subTest(page=name, pattern=pattern):
                    self.assertIsNone(
                        re.search(pattern, html, flags=re.IGNORECASE),
                        "%s matched forbidden secret/path pattern %s" % (name, pattern),
                    )

    def test_no_links_to_internal_review_notes(self):
        for name, path in PAGES:
            html = read(path)
            with self.subTest(page=name):
                self.assertEqual(
                    re.findall(r'href=["\'][^"\']*review-[^"\']*\.md[^"\']*["\']', html, flags=re.IGNORECASE),
                    [],
                    "%s links to an internal review note" % name,
                )


class EssayTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(ESSAY.is_file(), "docs/essay.html has not been written yet")
        self.html = read(ESSAY)
        self.lower = self.html.lower()

    def test_thesis_metadata_and_quick_actions(self):
        self.assertIn("Why transcribe a two-hour film when the subtitles already exist", self.html)
        self.assertIn("The hard part", self.html)
        self.assertIn("knowing when to trust", self.html)
        self.assertIn("Engineering Note", self.html)
        self.assertIn("All Subs v0.5.0", self.html)
        self.assertIn("5 min read", self.html)
        self.assertIn("demo.html#gates", self.html)
        self.assertIn("#benchmark", self.html)
        self.assertIn("https://github.com/mattdani21/all-subs", self.html)
        self.assertIn("A Router Is Gates", self.html)

    def test_essay_has_18s_captioned_video_hook_without_aria_pressed(self):
        self.assertIn('id="essay-demo-video"', self.html)
        self.assertIn('src="media/demo-clip.mp4"', self.html)
        self.assertIn('media/demo-clip.gif', self.html)
        self.assertIn('poster="hero.png"', self.html)
        self.assertIn("muted", self.html)
        self.assertIn("loop", self.html)
        self.assertIn("playsinline", self.html)
        tag = re.search(r"<button\b[^>]*id=\"essay-video-toggle\"[^>]*>", self.html)
        self.assertIsNotNone(tag, "essay Play/Pause button missing")
        assert tag is not None
        self.assertNotIn("aria-pressed", tag.group(0))
        self.assertRegex(self.lower, r"simulated|measured|real extension")

    def test_gate_one_wrong_cut_counterexample_and_deep_link(self):
        section = self.lower
        self.assertIn("providers.accept", section)
        self.assertIn("70–105%", section)
        self.assertIn("119%", section)
        self.assertIn("+22", section)
        self.assertIn("138", section)
        self.assertIn("116", section)
        self.assertIn("same-length", section)
        self.assertIn("check sync", section)
        self.assertIn("demo.html#gate-wrongcut", self.html)
        self.assertIn("trigger this failure live in the playground", section)

    def test_gate_two_rain_hallucination_gate(self):
        section = self.lower
        self.assertIn("thank you for watching", section)
        self.assertIn("中文字幕志愿者", self.html)
        self.assertIn("silencedetect", section)
        self.assertIn("≥96%", self.html)
        self.assertIn("speech-rate", section)
        self.assertIn("0.6 chars/s", section)
        self.assertIn("78% silent", section)
        self.assertIn("snap_to_onsets", self.html)
        self.assertIn("29 ms", section)
        self.assertIn("weak", section)
        self.assertIn("chorus", section)
        self.assertIn("demo.html#gate-rain", self.html)

    def test_gate_three_cloud_402_failover(self):
        section = self.lower
        self.assertIn("402", section)
        self.assertIn("failover", section)
        self.assertIn("batch=60", section)
        self.assertIn("auto-halv", section)
        self.assertRegex(section, r"[-−]40%")
        self.assertIn("deadlock", section)
        self.assertIn("local whisper", section)
        self.assertIn("explicit", section)
        self.assertIn("consent", section)
        self.assertIn("demo.html#gate-failover", self.html)

    def test_gate_four_drift_sync_and_whitespace_bug(self):
        section = self.lower
        self.assertIn("1.0427", section)
        self.assertIn("α·t + Δ", self.html)
        self.assertIn("_shingles", self.html)
        self.assertIn("hello there my friend", section)
        self.assertIn("0.0", section)
        self.assertIn("_match_pairs", self.html)
        self.assertIn("fit_alignment", self.html)
        self.assertIn("theil-sen", section)
        self.assertIn("multi-window", section)
        self.assertIn("≥8", self.html)
        self.assertIn("1.2 s", section)
        self.assertIn("/align/undo", self.html)
        self.assertIn("pal/ntsc", section)
        self.assertIn("demo.html#gate-drift", self.html)

    def test_all_demo_deep_links_present(self):
        for link in DEMO_GATE_LINKS:
            with self.subTest(link=link):
                self.assertIn(link, self.html)

    def test_benchmark_section_static_fallback_and_hydration(self):
        self.assertIn("MEASURED LOCALLY", self.html)
        self.assertIn("test/benchmark.py", self.html)
        self.assertIn("benchmark-results.json", self.html)
        self.assertRegex(
            self.html,
            r"fetch\(\s*[\"']\./data/benchmark-results\.json[\"']",
            "essay must progressively load ./data/benchmark-results.json",
        )
        for fixture in BENCHMARK_FIXTURES:
            with self.subTest(fixture=fixture):
                self.assertIn(fixture, self.html)
                self.assertRegex(
                    self.html,
                    r'<tr\b[^>]*data-fixture="%s"' % re.escape(fixture),
                    "static fallback row missing for %s" % fixture,
                )
        for heading in ("Fixture", "Gate / Category", "Expected", "Observed", "Key Measurement", "Cost"):
            self.assertIn(heading, self.html)
        # Accept either raw ampersand or escaped entity in the callout heading.
        self.assertRegex(self.html, r"Failures\s*(?:&amp;|&)\s*Known Limits")
        self.assertIn("@container", self.html)

    def test_hydration_handles_real_benchmark_schema(self):
        marker = "/* ── Benchmark hydration from sanitized ./data/benchmark-results.json ── */"
        self.assertIn(marker, self.html)
        script = self.html.split(marker, 1)[1]
        # Exact schema fields used by test/benchmark.py -> docs/data/benchmark-results.json
        self.assertIn("summary.asr_rtf", script)
        self.assertIn("hw.arch", script)
        self.assertIn("hw.cpu_count", script)
        self.assertIn("row.measurements", script)
        self.assertIn("observed_decision", script)
        self.assertIn("estimated_cost_usd", script)
        self.assertIn("function formatHardware", script)
        self.assertIn("function formatRtf", script)
        self.assertIn("function formatMeasurement", script)
        self.assertIn("function formatObserved", script)
        self.assertIn("function formatCost", script)
        # Never wipe a populated cell with an empty object/string render.
        self.assertIn("if (measurement) {", script)
        self.assertIn("if (cost) {", script)
        self.assertIn("if (observed) {", script)
        self.assertIn("if (!str) return;", script)
        self.assertNotIn("text(measurement)", script)
        for token in (
            "ms local gate",
            "ads stripped",
            "hallucinations dropped",
            "distractors ignored",
            "ms local Whisper",
            "Cloud 402 failover",
            "' dropped · '",
            "Object.entries(m)",
        ):
            with self.subTest(script_token=token):
                self.assertIn(token, script)

    def test_benchmark_static_fallback_matches_measured_results(self):
        for expected in (
            "Apple Silicon arm64 (10 cores) · 24 GB RAM · Darwin 25.6.0",
            "0.14× realtime (1,702.6 ms / 12 s clip)",
            "10.2 KB → 2.1 KB (−78.9% gzip)",
            "0.73 ms local gate · 80 cues · 10.2 KB → 2.1 KB (−78.9% gzip)",
            "119% runtime (+22 min past credits) · 2 ads stripped · 0 false accepts",
            "4 hallucinations dropped · 2 speech cues kept · 350 ms onset snap (0.0 s err)",
            "α = 1.0427 · +1.80 s · 15/15 1-to-1 (3 windows, 3 distractors ignored) · 0.0 s err",
            "1,702.6 ms local Whisper on 12 s clip · RTF 0.14× · Cloud 402 failover",
            "Apple Silicon arm64 (10-core, 24 GB RAM)",
            "M3 / 8 GB",
            '"asr_rtf": 0.1419',
            '"observed_decision": "REJECT"',
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.html)

    def test_honest_limits_and_localhost_trust_boundary(self):
        section = self.lower
        self.assertIn("localhost is not a trust boundary", section)
        self.assertIn("/pair", self.html)
        self.assertIn("bearer", section)
        self.assertIn("/api/config", self.html)
        self.assertIn("istrusted", section)
        self.assertIn("host", section)
        self.assertIn("origin", section)
        self.assertIn("content-type", section)
        self.assertIn("extension-only", section)
        self.assertIn("zero-network", section)
        self.assertIn("known limits", section)
        self.assertIn("failures", section)

    def test_three_capability_tiers_and_copyable_commands(self):
        self.assertIn("Browser Playground", self.html)
        self.assertIn("Simulated", self.html)
        self.assertIn("Measured", self.html)
        self.assertIn("Real Extension", self.html)
        self.assertIn("Extension Alone", self.html)
        self.assertIn("Engine-Free", self.html)
        self.assertIn("Extension + Local Mac Engine", self.html)
        self.assertIn("Shadow DOM", self.html)
        self.assertIn("./allsubs demo", self.html)
        self.assertIn("python3 test/benchmark.py --check", self.html)
        self.assertIn('command="--copy"', self.html)
        self.assertIn("CommandEvent", self.html)
        self.assertIn('role="status"', self.html)

    def test_modern_web_guidance_patterns(self):
        self.assertIn('hidden="until-found"', self.html)
        self.assertIn("beforematch", self.html)
        self.assertIn('role="tablist"', self.html)
        self.assertIn('role="tab"', self.html)
        self.assertIn("prefers-reduced-motion: no-preference", self.html)
        self.assertIn("beforematch", self.html)


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(INDEX.is_file(), "docs/index.html is missing")
        self.html = read(INDEX)
        self.lower = self.html.lower()

    def test_nav_and_hero_link_essay_and_demo(self):
        self.assertRegex(self.html, r'<a\b[^>]*href="essay\.html"[^>]*>\s*Essay\s*</a>')
        self.assertRegex(self.html, r'<a\b[^>]*href="demo\.html"[^>]*>')
        self.assertIn("Why transcribe a two-hour film", self.html)
        self.assertIn("Read the Engineering Essay", self.html)
        self.assertRegex(self.html, r'<a\b[^>]*href="essay\.html"[^>]*>[^<]*Read the Engineering Essay')
        self.assertIn("Try Interactive Demo", self.html)

    def test_18s_captioned_showcase_preview_with_accessible_toggle(self):
        self.assertIn('src="media/demo-clip.mp4"', self.html)
        self.assertIn("media/demo-clip.gif", self.html)
        self.assertIn("demo-clip.mp4", self.html)
        self.assertIn('poster="hero.png"', self.html)
        self.assertRegex(self.lower, r"18[- ]?second|18s")
        self.assertRegex(self.html, r"<video\b[^>]*id=\"showcase-video\"[^>]*>")
        tag = re.search(r"<button\b[^>]*id=\"showcase-toggle\"[^>]*>", self.html)
        self.assertIsNotNone(tag, "index showcase Play/Pause button missing")
        assert tag is not None
        self.assertNotIn("aria-pressed", tag.group(0))
        self.assertRegex(self.lower, r"play|pause")

    def test_engine_free_drop_and_evidence_legend(self):
        for label in ("Simulated", "Measured", "Real Extension"):
            with self.subTest(label=label):
                self.assertIn(label, self.html)
        self.assertIn("engine-free", self.lower)
        self.assertIn("works even without the local engine", self.lower)
        self.assertIn("demo.html#drop", self.html)
        self.assertIn("essay.html#benchmark", self.html)
        self.assertRegex(self.lower, r"\.srt\s*/\s*\.vtt|\.srt/.vtt")


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DEMO.is_file(), "docs/demo.html is missing")
        self.html = read(DEMO)
        self.lower = self.html.lower()

    def test_links_back_to_home_and_essay(self):
        self.assertIn('href="index.html"', self.html)
        self.assertIn('href="essay.html"', self.html)
        self.assertRegex(self.html, r'<a\b[^>]*href="essay\.html"[^>]*>\s*Essay\s*</a>')

    def test_capability_truthfulness_bar(self):
        self.assertIn("Simulated here", self.html)
        self.assertIn("Real right here", self.html)
        self.assertIn("zero-install", self.lower)
        self.assertIn("browser simulation", self.lower)
        self.assertIn("no engine", self.lower)
        self.assertIn("no credentials", self.lower)
        self.assertIn("no external media", self.lower)
        self.assertIn("Shadow DOM", self.html)
        self.assertIn("real extension", self.lower)

    def test_hash_deep_link_router(self):
        self.assertIn("hashchange", self.html)
        self.assertIn("DOMContentLoaded", self.html)
        for token in (
            "gate-wrongcut",
            "gate-rain",
            "gate-drift",
            "gate-failover",
            "wrongcut",
            "rain",
            "drift",
            "failover",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.html)
        self.assertRegex(self.html, r"#drop|['\"]drop['\"]")
        self.assertIn("runGate", self.html)
        self.assertIn("scrollIntoView", self.html)
        self.assertIn("prefers-reduced-motion", self.html)

    def test_zero_external_http_media_requests(self):
        patterns = (
            r'<img\b[^>]*\bsrc\s*=\s*["\']https?://',
            r'<video\b[^>]*\bsrc\s*=\s*["\']https?://',
            r'<source\b[^>]*\bsrc\s*=\s*["\']https?://',
            r'<script\b[^>]*\bsrc\s*=\s*["\']https?://',
            r'<link\b[^>]*\brel\s*=\s*["\']stylesheet["\'][^>]*\bhref\s*=\s*["\']https?://',
            r'<link\b[^>]*\bhref\s*=\s*["\']https?://[^>]*\brel\s*=\s*["\']stylesheet["\']',
        )
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                self.assertIsNone(re.search(pattern, self.html, flags=re.IGNORECASE))

    def test_dropzone_discoverability_and_sample_helper(self):
        self.assertRegex(self.lower, r"drop your own\s*\.srt/\.vtt")
        self.assertIn('href="#drop"', self.html)
        self.assertIn("Load sample bilingual .vtt", self.html)
        self.assertIn('id="load-sample-vtt"', self.html)

    def test_no_external_stylesheet_and_no_aria_pressed_on_play(self):
        tag = re.search(r"<button\b[^>]*id=\"play-btn\"[^>]*>", self.html)
        self.assertIsNotNone(tag)
        assert tag is not None
        self.assertNotIn("aria-pressed", tag.group(0))
        self.assertIn("prefers-reduced-motion: no-preference", self.html)


if __name__ == "__main__":
    unittest.main()
