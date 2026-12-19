"""Static guarantees for the All Subs zero-install web experience.

Runs completely offline with the Python standard library. It inspects the
published HTML in docs/ only; it does not require the local engine, the
benchmark JSON, or any media file to be present in the worktree.
"""
import json
import re
import shutil
import subprocess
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
    "en-retrieval-miss-asr",
)

DEMO_GATE_LINKS = (
    "demo.html#gate-wrongcut",
    "demo.html#gate-rain",
    "demo.html#gate-drift",
    "demo.html#gate-failover",
)


def read(path):
    return path.read_text(encoding="utf-8")


def hydrate_via_node(node, data):
    """Execute docs/essay.html's hydrate(data) in Node via stdin only.

    HTML and JSON are embedded as literals so Node never resolves or reads a
    path under /Users (which fails under Flight Deck's sandbox-exec profile).
    """
    script = (
        "const vm = require('vm');\n"
        "const essayHtml = " + json.dumps(read(ESSAY)) + ";\n"
        "const data = " + json.dumps(data) + ";\n"
        + r"""
const marker = '/* ── Benchmark hydration from sanitized ./data/benchmark-results.json ── */';
const idx = essayHtml.indexOf(marker);
if (idx < 0) throw new Error('benchmark hydration marker not found');
let block = essayHtml.slice(idx);
const endScript = block.indexOf('</script>');
if (endScript < 0) throw new Error('hydration script end not found');
block = block.slice(0, endScript);
const fetchGuard = "if (location.protocol === 'http:' || location.protocol === 'https:')";
if (!block.includes(fetchGuard)) throw new Error('hydration fetch guard not found');
block = block.replace(fetchGuard, "globalThis.__hydrate = hydrate; if (false)");

const rows = {};
for (const fixture of data.fixtures || []) {
  if (!fixture || !fixture.fixture) continue;
  rows[fixture.fixture] = { cells: {} };
}
function cellFor(row, label) {
  if (!row.cells[label]) {
    const cell = { textContent: '', querySelector() { return cell; } };
    row.cells[label] = cell;
  }
  return row.cells[label];
}
const staticEls = {};
const document = {
  getElementById(id) {
    if (!staticEls[id]) staticEls[id] = { textContent: '' };
    return staticEls[id];
  },
  querySelector(sel) {
    const m = /^tr\[data-fixture="([^"]+)"\]$/.exec(sel);
    if (!m || !rows[m[1]]) return null;
    const row = rows[m[1]];
    return {
      querySelector(cellSel) {
        const lm = /\[data-label="([^"]+)"\]/.exec(cellSel);
        return lm ? cellFor(row, lm[1]) : null;
      }
    };
  },
  querySelectorAll() { return []; }
};
const ctx = { document };
vm.createContext(ctx);
vm.runInContext(block, ctx);
if (typeof ctx.__hydrate !== 'function') throw new Error('hydrate function not available');
ctx.__hydrate(data);
const out = { static: {}, rows: {} };
for (const [k, v] of Object.entries(staticEls)) out.static[k] = v.textContent;
for (const [id, row] of Object.entries(rows)) {
  out.rows[id] = {};
  for (const [label, cell] of Object.entries(row.cells)) out.rows[id][label] = cell.textContent;
}
console.log('HYDRATE_JSON:' + JSON.stringify(out));
"""
    )
    result = subprocess.run(
        [node, "-"],
        input=script,
        text=True,
        capture_output=True,
        timeout=15,
    )
    if result.returncode != 0:
        raise AssertionError(
            "hydrate(data) Node check failed:\nSTDOUT: %s\nSTDERR: %s"
            % (result.stdout, result.stderr)
        )
    for line in reversed(result.stdout.splitlines()):
        if line.startswith("HYDRATE_JSON:"):
            return json.loads(line[len("HYDRATE_JSON:"):])
    raise AssertionError("hydrate(data) Node check produced no JSON output:\n%s" % result.stdout)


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
        self.assertIn("0.46 ms", section)
        self.assertIn("0.73 ms", section)
        self.assertNotIn("rejected in &lt;1 ms", section)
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
        self.assertIn("compute time", section)
        self.assertIn("350 ms onset shift", section)
        self.assertIn("0.0 s residual error", section)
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
        # Fixture 5 renamed in R4: en -> en, measured local TTS vs simulated 402.
        self.assertIn("en-retrieval-miss-asr", script)
        self.assertNotIn("ja-en-retrieval-miss-asr", script)
        self.assertIn("local English TTS clip", script)
        self.assertIn("Cloud 402 failover: simulated, 0 network (simulated 402)", script)
        # Wrong-cut uses explicit overrun regex / overrun_minutes and observed ads_removed only.
        self.assertIn("overrun_minutes", script)
        self.assertIn(r"runs\s+(\d+(?:\.\d+)?)\s*min\s+past", script)
        self.assertNotIn("cfg.ad_lines_injected", script)
        self.assertNotIn("m.injected_ad_count", script)
        # Drift reports measured alignment_error_s (not config/injected errors).
        self.assertIn("const err = num(m.alignment_error_s);", script)
        self.assertNotIn("aligned_vs_injected_max_error_s", script)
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

    def test_benchmark_provenance_config_methodology_and_truthful_scope(self):
        self.assertIn("en-retrieval-miss-asr", self.html)
        self.assertNotIn("ja-en-retrieval-miss-asr", self.html)
        self.assertIn("rights-cleared synthetic fixtures", self.lower)
        self.assertIn("not commercial films", self.lower)
        self.assertIn("test/benchmark.py", self.html)
        self.assertIn("retrieve_median_ms", self.lower)
        self.assertIn("not a live network retrieval vs transcription comparison", self.lower)
        self.assertIn("en -> en", self.html)
        self.assertIn("simulated 402", self.lower)
        self.assertIn("not linearly extrapolable", self.lower)
        self.assertIn("12 s local English TTS clip", self.html)
        self.assertIn("11–17 min local ASR", self.html)
        self.assertIn("~$0.02–0.04", self.html)
        self.assertGreaterEqual(self.html.count('class="fixture-meta"'), 5)

    def test_essay_matches_benchmark_results_json_when_present(self):
        # Always verify the embedded static fallback covers all five fixtures.
        for fid in BENCHMARK_FIXTURES:
            with self.subTest(fixture=fid):
                self.assertIn(fid, self.html)
                self.assertRegex(self.html, r'<tr\b[^>]*data-fixture="%s"' % re.escape(fid))
        self.assertIn("function hydrate(data)", self.html)
        node = shutil.which("node")
        synthetic = {
            "generated_at": "2026-12-19T00:00:00Z",
            "hardware": {"os": "Darwin 25.6.0", "arch": "arm64", "cpu_count": 10, "ram_gb": 24.0},
            "summary": {"asr_rtf": 0.1419},
            "fixtures": [
                {
                    "fixture": "zh-en-clean-retrieve",
                    "expected_outcome": "ACCEPT",
                    "observed_decision": "ACCEPT",
                    "measurements": {
                        "latency_ms": 0.73, "cues_out": 80, "raw_bytes": 10177,
                        "gzip_bytes": 2148, "gzip_reduction_pct": 78.9, "estimated_cost_usd": 0,
                    },
                },
                {
                    "fixture": "wrong-cut-overrun-negative",
                    "expected_outcome": "REJECT",
                    "observed_decision": "REJECT",
                    "measurements": {
                        "runtime_ratio_pct": 119, "gate_reason": "runs 22 min past the film",
                        "ads_removed": 2, "false_accepts": 0, "estimated_cost_usd": 0,
                    },
                },
                {
                    "fixture": "rain-silence-hallucination-negative",
                    "expected_outcome": "REJECT_HALLUCINATIONS",
                    "observed_decision": "REJECT_HALLUCINATIONS",
                    "measurements": {
                        "hallucinations_dropped": 4, "cues_in": 6, "cues_out": 2,
                        "onset_snap_ms": 350, "alignment_error_s": 0.0, "estimated_cost_usd": 0,
                    },
                },
                {
                    "fixture": "pal-ntsc-drift-sync",
                    "expected_outcome": "ALIGN_DRIFT",
                    "observed_decision": "ALIGN_DRIFT",
                    "measurements": {
                        "drift_scale": 1.0427, "offset_s": 1.83, "pairs_matched": 15,
                        "unique_cues_matched": 15, "windows_matched": 3,
                        "duplicate_distractors": 3, "alignment_error_s": 0.03,
                        "estimated_cost_usd": 0,
                    },
                },
                {
                    "fixture": "en-retrieval-miss-asr",
                    "expected_outcome": "FALLBACK_ASR",
                    "observed_decision": "FALLBACK_ASR",
                    "measurements": {
                        "clip_seconds": 12, "asr_latency_ms": 1702.6, "asr_rtf": 0.1419,
                        "estimated_cost_usd": 0, "cloud_402_simulated": True,
                        "cloud_402_error": "HTTP 402",
                    },
                },
            ],
        }
        synthetic_by_id = {row["fixture"]: row for row in synthetic["fixtures"]}
        if node:
            hydrated = hydrate_via_node(node, synthetic)
            for fid in BENCHMARK_FIXTURES:
                with self.subTest(hydrate_fixture=fid):
                    cells = hydrated["rows"].get(fid)
                    self.assertIsNotNone(cells, "hydrate(data) did not touch row %s" % fid)
                    assert cells is not None
                    for label in ("Expected", "Observed", "Key Measurement", "Cost"):
                        self.assertTrue(
                            cells.get(label, "").strip(),
                            "hydrate(data) produced empty %s for %s" % (label, fid),
                        )
                    self._assert_key_measurements(synthetic_by_id[fid], cells["Key Measurement"])
            for key in ("bench-hardware", "bench-rtf", "bench-gzip", "bench-timestamp"):
                with self.subTest(hydrate_field=key):
                    self.assertTrue(hydrated["static"].get(key, "").strip(), "hydrate(data) left %s empty" % key)
        else:
            self.assertIn("observed_decision", self.html)
            self.assertIn("estimated_cost_usd", self.html)

        # During merged integration the real sanitized JSON is present: verify every
        # fixture ID and key measured field hydrates cleanly against the essay.
        data_path = DOCS / "data" / "benchmark-results.json"
        if data_path.is_file():
            data = json.loads(read(data_path))
            fixtures = data.get("fixtures") if isinstance(data, dict) else None
            self.assertIsInstance(fixtures, list)
            assert isinstance(fixtures, list)
            ids = [row.get("fixture") for row in fixtures if isinstance(row, dict) and row.get("fixture")]
            self.assertEqual(len(ids), 5, "expected 5 benchmark fixtures: %r" % (ids,))
            self.assertEqual(set(ids), set(BENCHMARK_FIXTURES), "fixture IDs differ from essay rows: %r" % (ids,))
            self.assertIn("en-retrieval-miss-asr", ids)
            for fid in ids:
                with self.subTest(integration_fixture=fid):
                    self.assertIn(fid, self.html)
                    self.assertRegex(self.html, r'<tr\b[^>]*data-fixture="%s"' % re.escape(fid))
            if node:
                hydrated = hydrate_via_node(node, data)
                for row in fixtures:
                    if not isinstance(row, dict) or not row.get("fixture"):
                        continue
                    fid = row["fixture"]
                    with self.subTest(integration_measurements=fid):
                        cells = hydrated["rows"].get(fid)
                        self.assertIsNotNone(cells, "hydrate(data) did not touch row %s" % fid)
                        assert cells is not None
                        for label in ("Expected", "Observed", "Key Measurement", "Cost"):
                            self.assertTrue(
                                cells.get(label, "").strip(),
                                "hydrate(data) produced empty %s for %s" % (label, fid),
                            )
                        self.assertIn(cells["Observed"], self.html)
                        self.assertIn(cells["Expected"], self.html)
                        self._assert_key_measurements(row, cells["Key Measurement"])

    def _plain(self, value):
        v = float(value)
        if abs(v - round(v)) < 1e-9:
            return str(int(round(v)))
        return str(round(v, 4))

    def _err(self, value):
        v = float(value)
        if abs(v) < 1e-9:
            return "0.0"
        r = round(v * 1000) / 1000
        return str(int(r)) if r.is_integer() else str(r)

    def _pct(self, value):
        v = float(value)
        if abs(v - round(v)) < 1e-9:
            return str(int(round(v)))
        return str(round(v * 10) / 10)

    def _assert_key_measurements(self, row, measurement):
        fid = row.get("fixture")
        m = row.get("measurements") if isinstance(row.get("measurements"), dict) else {}
        cfg = row.get("configuration") if isinstance(row.get("configuration"), dict) else {}
        plain, err, pct = self._plain, self._err, self._pct
        if fid == "zh-en-clean-retrieve":
            if m.get("cues_out") is not None:
                self.assertIn("%s cues" % plain(m["cues_out"]), measurement)
            zipped = m.get("gzip_bytes") if m.get("gzip_bytes") is not None else m.get("gzipped_bytes")
            if m.get("raw_bytes") is not None and zipped is not None:
                self.assertIn("%.1f KB → %.1f KB" % (float(m["raw_bytes"]) / 1000, float(zipped) / 1000), measurement)
            saved = m.get("gzip_reduction_pct") if m.get("gzip_reduction_pct") is not None else m.get("saved_pct")
            if saved is not None:
                self.assertIn("%s%% gzip" % pct(saved), measurement)
        elif fid == "wrong-cut-overrun-negative":
            ratio = m.get("runtime_ratio_pct") if m.get("runtime_ratio_pct") is not None else cfg.get("runtime_ratio_pct")
            if ratio is not None:
                self.assertIn("%s%% runtime" % plain(ratio), measurement)
            mm = re.search(r"runs\s+(\d+(?:\.\d+)?)\s*min\s+past", str(m.get("gate_reason") or ""), flags=re.IGNORECASE)
            if mm:
                self.assertIn("+%s min past credits" % mm.group(1), measurement)
            if m.get("ads_removed") is not None:
                self.assertIn("%s ads stripped" % plain(m["ads_removed"]), measurement)
            if m.get("false_accepts") is not None:
                self.assertIn("%s false accepts" % plain(m["false_accepts"]), measurement)
        elif fid == "rain-silence-hallucination-negative":
            if m.get("hallucinations_dropped") is not None:
                self.assertIn("%s hallucinations dropped" % plain(m["hallucinations_dropped"]), measurement)
            if m.get("cues_out") is not None:
                kept = m["cues_out"]
                self.assertIn(
                    "%s speech cue%s kept" % (plain(kept), "" if int(round(float(kept))) == 1 else "s"),
                    measurement,
                )
            if m.get("onset_snap_ms") is not None:
                self.assertIn("%s ms onset snap" % plain(m["onset_snap_ms"]), measurement)
            if m.get("alignment_error_s") is not None:
                self.assertIn("%s s err" % err(m["alignment_error_s"]), measurement)
        elif fid == "pal-ntsc-drift-sync":
            if m.get("drift_scale") is not None:
                scale = round(float(m["drift_scale"]), 5)
                scale_s = str(int(scale)) if float(scale).is_integer() else str(scale)
                self.assertIn("α = %s" % scale_s, measurement)
            if m.get("offset_s") is not None:
                off = float(m["offset_s"])
                self.assertIn(("+%.2f s" if off >= 0 else "−%.2f s") % abs(off), measurement)
            if m.get("pairs_matched") is not None:
                pairs = m["pairs_matched"]
                unique = m.get("unique_cues_matched")
                if unique is None:
                    unique = m.get("cues_out") if m.get("cues_out") is not None else pairs
                self.assertIn("%s/%s 1-to-1" % (plain(pairs), plain(unique)), measurement)
            if m.get("windows_matched") is not None:
                windows = m["windows_matched"]
                self.assertIn(
                    "%s window%s" % (plain(windows), "" if int(round(float(windows))) == 1 else "s"),
                    measurement,
                )
            if m.get("duplicate_distractors") is not None and float(m["duplicate_distractors"]) > 0:
                dist = m["duplicate_distractors"]
                self.assertIn(
                    "%s distractor%s ignored" % (plain(dist), "" if int(round(float(dist))) == 1 else "s"),
                    measurement,
                )
            if m.get("alignment_error_s") is not None:
                self.assertIn("%s s err" % err(m["alignment_error_s"]), measurement)
        elif fid == "en-retrieval-miss-asr":
            clip = m.get("clip_seconds") if m.get("clip_seconds") is not None else cfg.get("clip_seconds")
            if clip is not None:
                self.assertIn("%s s local English TTS clip" % plain(clip), measurement)
            lat = m.get("asr_latency_ms") if m.get("asr_latency_ms") is not None else m.get("latency_ms")
            if lat is not None:
                self.assertIn("{:,.1f} ms local Whisper".format(float(lat)), measurement)
            if m.get("asr_rtf") is not None:
                self.assertIn("RTF %.2f×" % float(m["asr_rtf"]), measurement)
            if m.get("estimated_cost_usd") is not None and abs(float(m["estimated_cost_usd"])) < 0.005:
                self.assertIn("$0.00 local compute", measurement)
            if m.get("cloud_402_simulated") is True or "402" in str(m.get("cloud_402_error") or ""):
                self.assertIn("simulated 402", measurement)

    def test_benchmark_static_fallback_matches_measured_results(self):
        for expected in (
            "Apple Silicon arm64 (10 cores) · 24 GB RAM · Darwin 25.6.0",
            "0.14× realtime (1,702.6 ms / 12 s clip)",
            "10.2 KB → 2.1 KB (−78.9% gzip)",
            "0.73 ms local gate · 80 cues · 10.2 KB → 2.1 KB (−78.9% gzip)",
            "119% runtime (+22 min past credits) · 2 ads stripped · 0 false accepts",
            "4 hallucinations dropped · 2 speech cues kept · 350 ms onset snap (0.0 s err)",
            "α = 1.0427 · +1.80 s · 15/15 1-to-1 (3 windows, 3 distractors ignored) · 0.0 s err",
            "Measured: 12 s local English TTS clip · 1,702.6 ms local Whisper · RTF 0.14× · $0.00 local compute · Cloud 402 failover: simulated, 0 network (simulated 402)",
            "$0.00 local compute",
            "Apple Silicon arm64 (10-core, 24 GB RAM)",
            "M3 / 8 GB",
            '"asr_rtf": 0.1419',
            '"observed_decision": "REJECT"',
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.html)
        self.assertNotIn("1,702.6 ms local Whisper on 12 s clip · RTF 0.14× · Cloud 402 failover", self.html)

    def test_honest_limits_and_localhost_trust_boundary(self):
        section = self.lower
        self.assertIn("localhost is not a trust boundary", section)
        self.assertIn("/pair", self.html)
        self.assertIn("bearer", section)
        self.assertIn("0600", self.html)
        self.assertIn("/api/config", self.html)
        self.assertIn("istrusted", section)
        self.assertIn("host", section)
        self.assertIn("origin", section)
        self.assertIn("content-type", section)
        self.assertIn("extension-only", section)
        self.assertIn("defense in depth", section)
        self.assertIn("defend against untrusted web pages", section)
        self.assertNotIn("can neither reach your loopback engine", section)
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
        self.assertIn("Mirrors extension/overlay.js", self.html)
        self.assertNotIn("Real right here", self.html)
        self.assertNotIn("Real extension logic", self.html)
        self.assertIn("zero-install", self.lower)
        self.assertIn("browser simulation", self.lower)
        self.assertIn("no engine", self.lower)
        self.assertIn("no credentials", self.lower)
        self.assertIn("no external media", self.lower)
        self.assertIn("Shadow DOM", self.html)
        self.assertIn("re-implemented in-browser to mirror the installed extension", self.lower)
        self.assertNotIn(".pill-btn { margin-inline-start: auto; }", self.html)
        self.assertIn(".pill-btn { margin-inline-start: 0; }", self.html)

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


class ShowcasePlayerTests(unittest.TestCase):
    CASES = (
        ("index.html", INDEX, "showcase-video", "showcase-fallback", "showcase-fallback-link"),
        ("essay.html", ESSAY, "essay-demo-video", "essay-showcase-fallback", "essay-video-fallback-link"),
    )

    def test_showcase_video_preload_auto_and_playback_fallback(self):
        for name, path, vid_id, gif_id, link_id in self.CASES:
            html = read(path)
            with self.subTest(page=name):
                self.assertIn('preload="auto"', html)
                self.assertNotIn('preload="metadata"', html)
                video = re.search(r'<video\b[^>]*id="%s"[^>]*>' % re.escape(vid_id), html)
                self.assertIsNotNone(video, "%s showcase video missing" % name)
                assert video is not None
                self.assertIn('preload="auto"', video.group(0))
                # Ready on metadata/canplay (Safari preload=metadata bug) + transient autoplay rejection guard.
                for ev in ("loadedmetadata", "loadeddata", "canplay", "playing"):
                    self.assertIn(ev, html)
                self.assertIn("video.play().catch((err) =>", html)
                self.assertRegex(html, r"err\.name\s*!==\s*['\"]NotAllowedError['\"]")
                self.assertIn("btn.hidden = true", html)
                self.assertIn("fallbackLink.hidden = false", html)
                link = re.search(r'<a\b[^>]*id="%s"[^>]*>.*?</a>' % re.escape(link_id), html, flags=re.S)
                self.assertIsNotNone(link, "%s fallback link missing" % name)
                assert link is not None
                self.assertIn('href="demo.html"', link.group(0))
                self.assertIn("Preview unavailable — open the interactive demo →", link.group(0))
                self.assertIn("hidden", link.group(0))
                # GIF fallback error -> static hero.png with contain/background so captions are not cropped.
                self.assertIn('id="%s"' % gif_id, html)
                self.assertRegex(html, r"addEventListener\(['\"]error['\"],\s*markGifFailed\)")
                self.assertIn("classList.add('gif-failed')", html)
                self.assertRegex(html, r"\.showcase-static\s*\{[^}]*object-fit:\s*contain;\s*background:\s*#090b10")
                # .preview-toggle sets display:inline-flex, so hidden needs an explicit display:none rule.
                self.assertRegex(html, r"\.preview-toggle\[hidden\]\s*\{[^}]*display:\s*none")
                self.assertRegex(html, r"\.preview-fallback-link\[hidden\]\s*\{[^}]*display:\s*none")


class NodeRuntimeTests(unittest.TestCase):
    def node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        return node

    def test_all_inline_scripts_pass_node_syntax_check(self):
        node = self.node()
        for name, path in PAGES:
            html = read(path)
            blocks = re.findall(r"<script(?P<attrs>[^>]*)>(?P<code>.*?)</script>", html, flags=re.S | re.I)
            self.assertTrue(blocks, "%s has no inline scripts to check" % name)
            for index, (attrs, code) in enumerate(blocks, 1):
                if not code.strip():
                    continue
                # Pipe source via stdin so Node's loader never resolves a path under /Users.
                result = subprocess.run(
                    [node, "--check"],
                    input=code,
                    text=True,
                    capture_output=True,
                    timeout=15,
                )
                with self.subTest(page=name, script=index):
                    self.assertEqual(
                        result.returncode,
                        0,
                        "node --check failed for %s inline script %d:\n%s" % (name, index, result.stderr),
                    )

    def test_node_runtime_smoke_demo_sample_and_essay_measurements(self):
        node = self.node()
        script = (
            "const vm = require('vm');\n"
            "const demoHtml = " + json.dumps(read(DEMO)) + ";\n"
            "const essayHtml = " + json.dumps(read(ESSAY)) + ";\n"
            + r"""
const vttMatch = demoHtml.match(/const SAMPLE_VTT = `([\s\S]*?)`;/);
if (!vttMatch) throw new Error('SAMPLE_VTT not found in demo.html');
const parserStart = demoHtml.indexOf('function cleanCueText(lines)');
const parserEnd = demoHtml.indexOf('function decodeBuffer(buf)');
if (parserStart < 0 || parserEnd <= parserStart) throw new Error('demo subtitle parser functions not found');
const parserSrc = demoHtml.slice(parserStart, parserEnd);
const demoCtx = {};
vm.createContext(demoCtx);
vm.runInContext(parserSrc + '\nthis.__parseSubtitleText = parseSubtitleText;', demoCtx);
const parsed = demoCtx.__parseSubtitleText(vttMatch[1]);
if (!parsed || !Array.isArray(parsed.cues)) throw new Error('parseSubtitleText returned no cues');
if (parsed.cues.length !== 8) throw new Error('SAMPLE_VTT parsed ' + parsed.cues.length + ' cues, expected 8');
const first = parsed.cues[0];
if (first.s !== 0.8 || first.e !== 2.8) throw new Error('first cue timing wrong: ' + JSON.stringify(first));
if (!first.x.includes('夜雨落在旧桥上') || !first.x.includes('Night rain falls')) throw new Error('first cue is not bilingual');
const last = parsed.cues[7];
if (last.s !== 17.6 || last.e !== 20) throw new Error('last cue timing wrong: ' + JSON.stringify(last));

const marker = '/* ── Benchmark hydration from sanitized ./data/benchmark-results.json ── */';
const idx = essayHtml.indexOf(marker);
if (idx < 0) throw new Error('benchmark hydration marker not found');
let block = essayHtml.slice(idx);
const endScript = block.indexOf('</script>');
if (endScript < 0) throw new Error('hydration script end not found');
block = block.slice(0, endScript);
const fetchGuard = "if (location.protocol === 'http:' || location.protocol === 'https:')";
if (!block.includes(fetchGuard)) throw new Error('hydration fetch guard not found');
block = block.replace(
  fetchGuard,
  "globalThis.__hydrateExports = { formatMeasurement, formatObserved, formatCost, formatHardware, formatRtf, formatGzip }; if (false)"
);
const essayCtx = { document: { getElementById: () => null, querySelector: () => null, querySelectorAll: () => [] } };
vm.createContext(essayCtx);
vm.runInContext(block, essayCtx);
const ex = essayCtx.__hydrateExports;
if (!ex || typeof ex.formatMeasurement !== 'function') throw new Error('formatMeasurement not available');

const wrong = ex.formatMeasurement({
  fixture: 'wrong-cut-overrun-negative',
  configuration: { runtime_ratio_pct: 119, ad_lines_injected: 99 },
  measurements: { runtime_ratio_pct: 119, gate_reason: 'runs 22 min past the film', ads_removed: 2, false_accepts: 0 }
});
if (wrong !== '119% runtime (+22 min past credits) · 2 ads stripped · 0 false accepts') {
  throw new Error('wrong-cut formatting mismatch: ' + wrong);
}
const wrongNoAds = ex.formatMeasurement({
  fixture: 'wrong-cut-overrun-negative',
  configuration: { runtime_ratio_pct: 119, ad_lines_injected: 7 },
  measurements: { runtime_ratio_pct: 119, gate_reason: 'candidate is 145 min long', false_accepts: 0 }
});
if (wrongNoAds.includes('ads stripped') || wrongNoAds.includes('7 ads')) {
  throw new Error('wrong-cut used config ad_lines_injected as observed result: ' + wrongNoAds);
}
if (wrongNoAds.includes('min past credits')) {
  throw new Error('wrong-cut blind min regex matched unrelated duration: ' + wrongNoAds);
}
const wrongOverrun = ex.formatMeasurement({
  fixture: 'wrong-cut-overrun-negative',
  configuration: { runtime_ratio_pct: 119 },
  measurements: { runtime_ratio_pct: 119, overrun_minutes: 22, ads_removed: 2, false_accepts: 0 }
});
if (!wrongOverrun.includes('+22 min past credits')) {
  throw new Error('wrong-cut overrun_minutes not used: ' + wrongOverrun);
}

const miss = ex.formatMeasurement({
  fixture: 'en-retrieval-miss-asr',
  configuration: { clip_seconds: 12 },
  measurements: {
    clip_seconds: 12, asr_latency_ms: 1702.6, asr_rtf: 0.1419,
    estimated_cost_usd: 0, cloud_402_simulated: true, cloud_402_error: 'HTTP 402'
  }
});
for (const needle of [
  '12 s local English TTS clip',
  '1,702.6 ms local Whisper',
  'RTF 0.14×',
  '$0.00 local compute',
  'Cloud 402 failover: simulated, 0 network (simulated 402)'
]) {
  if (!miss.includes(needle)) throw new Error('en-retrieval-miss-asr missing "' + needle + '": ' + miss);
}
const missEmpty = ex.formatMeasurement({ fixture: 'en-retrieval-miss-asr', measurements: {} });
if (missEmpty !== '') throw new Error('empty measurements should return empty string: ' + JSON.stringify(missEmpty));
const emptyObserved = ex.formatObserved({ fixture: 'en-retrieval-miss-asr', measurements: {} });
if (emptyObserved !== '') throw new Error('empty observed should return empty string: ' + JSON.stringify(emptyObserved));

const drift = ex.formatMeasurement({
  fixture: 'pal-ntsc-drift-sync',
  measurements: {
    drift_scale: 1.0427, offset_s: 1.8, pairs_matched: 15, unique_cues_matched: 15,
    windows_matched: 3, duplicate_distractors: 3, alignment_error_s: 0.14,
    offset_error_s: 99, aligned_vs_injected_max_error_s: 88
  }
});
for (const needle of ['α = 1.0427', '+1.80 s', '15/15 1-to-1', '3 windows', '3 distractors ignored', '0.14 s err']) {
  if (!drift.includes(needle)) throw new Error('drift formatting missing "' + needle + '": ' + drift);
}
if (drift.includes('99') || drift.includes('88')) {
  throw new Error('drift used config/injected error instead of measured alignment_error_s: ' + drift);
}
console.log('NODE_RUNTIME_OK');
"""
        )
        result = subprocess.run(
            [node, "-"],
            input=script,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(
            result.returncode,
            0,
            "Node runtime smoke check failed:\nSTDOUT: %s\nSTDERR: %s" % (result.stdout, result.stderr),
        )
        self.assertIn("NODE_RUNTIME_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
