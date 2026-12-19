"""Contract tests for the reproducible All Subs benchmark (test/benchmark.py).

Run offline (no network, no live Whisper):
    python3 -B -m unittest -v test.test_benchmark
"""
from __future__ import annotations

import contextlib
import copy
import gzip
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (ROOT, os.path.join(ROOT, "test")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import benchmark  # noqa: E402

FIXTURE_EXPECTATIONS = [
    {
        "fixture": "zh-en-clean-retrieve",
        "category": "positive",
        "language_pair": "zh -> en",
        "gate": "Route 1 · Coverage Gate (70–105%)",
        "expected_outcome": "ACCEPT",
        "observed_decision": "ACCEPT",
    },
    {
        "fixture": "wrong-cut-overrun-negative",
        "category": "negative",
        "language_pair": "en -> en",
        "gate": "Gate 1 · Duration-Plausibility Coverage Gate",
        "expected_outcome": "REJECT",
        "observed_decision": "REJECT",
    },
    {
        "fixture": "rain-silence-hallucination-negative",
        "category": "negative",
        "language_pair": "zh -> en",
        "gate": "Gate 2 · Silence & Speech-Rate Hallucination Gate",
        "expected_outcome": "REJECT_HALLUCINATIONS",
        "observed_decision": "REJECT_HALLUCINATIONS",
    },
    {
        "fixture": "pal-ntsc-drift-sync",
        "category": "drift",
        "language_pair": "en / zh",
        "gate": "Gate 4 · 1-to-1 Two-Parameter Drift Sync (t' = α·t + Δ)",
        "expected_outcome": "ALIGN_DRIFT",
        "observed_decision": "ALIGN_DRIFT",
    },
    {
        "fixture": "en-retrieval-miss-asr",
        "category": "fallback",
        "language_pair": "en -> en",
        "gate": "Gate 3 · Retrieval Miss → Local Whisper / Cloud 402 Failover",
        "expected_outcome": "FALLBACK_ASR",
        "observed_decision": "FALLBACK_ASR",
    },
]

REQUIRED_FIXTURE_KEYS = {
    "fixture", "title", "provenance", "language_pair", "category", "gate",
    "configuration", "expected_outcome", "observed_decision", "passed",
    "counterexample_note", "measurements",
}

REQUIRED_HARDWARE_KEYS = {
    "os", "arch", "cpu_count", "ram_gb", "python", "ffmpeg", "whisper_cli",
    "whisper_model_present",
}

REQUIRED_MEASUREMENT_KEYS = {
    "latency_ms", "alignment_error_s", "drift_scale", "cues_in", "cues_out",
    "false_accepts", "estimated_cost_usd",
}

ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")


def _fixture(report, name):
    for item in report["fixtures"]:
        if item["fixture"] == name:
            return item
    raise AssertionError("missing fixture %r" % name)


class BenchmarkContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = benchmark.run_benchmark(live_asr=False)

    def test_01_top_level_schema_and_provenance(self):
        report = self.report
        for key in (
            "schema_version", "allsubs_version", "generated_at", "mode",
            "hardware", "methodology", "summary", "fixtures",
            "failures_and_limits",
        ):
            self.assertIn(key, report, "top-level key missing: " + key)
        self.assertEqual(report["schema_version"], "1.0")
        self.assertEqual(report["allsubs_version"], benchmark.captions.VERSION)
        self.assertRegex(report["generated_at"], ISO_UTC_RE)
        self.assertEqual(report["mode"], "deterministic-offline")

        hw = report["hardware"]
        self.assertEqual(set(hw.keys()), REQUIRED_HARDWARE_KEYS)
        self.assertIsInstance(hw["os"], str)
        self.assertTrue(hw["os"])
        self.assertIsInstance(hw["arch"], str)
        self.assertTrue(hw["arch"])
        self.assertIsInstance(hw["cpu_count"], int)
        self.assertGreater(hw["cpu_count"], 0)
        self.assertIsInstance(hw["ram_gb"], (int, float))
        self.assertGreater(hw["ram_gb"], 0)
        self.assertIsInstance(hw["python"], str)
        self.assertIsInstance(hw["ffmpeg"], str)
        self.assertTrue(hw["ffmpeg"])
        self.assertIsInstance(hw["whisper_cli"], str)
        self.assertIsInstance(hw["whisper_model_present"], bool)

        methodology = report["methodology"]
        self.assertIsInstance(methodology, str)
        self.assertGreaterEqual(len(methodology.split()), 15)
        lowered = methodology.lower()
        self.assertIn("offline", lowered)
        self.assertTrue("whisper" in lowered or "asr" in lowered)
        self.assertIn("synthetic", lowered)
        self.assertIn("not commercial", lowered)
        self.assertIn("extrapol", lowered)
        self.assertIn("whisper_compat_shim", lowered)

        limits = report["failures_and_limits"]
        self.assertIsInstance(limits, list)
        self.assertGreaterEqual(len(limits), 4, "at least 4 candid failure/limit notes")
        for note in limits:
            self.assertIsInstance(note, str)
            self.assertGreater(len(note), 40)
        joined = " ".join(limits).lower()
        self.assertIn("drm", joined)
        self.assertIn("fullscreen", joined)
        self.assertIn("same-length", joined)
        self.assertIn("cross-language", joined)
        self.assertIn("synthetic", joined)
        self.assertIn("not commercial", joined)
        self.assertIn("extrapol", joined)
        self.assertIn("whisper_compat_shim", joined)

    def test_02_summary_invariants(self):
        summary = self.report["summary"]
        self.assertEqual(set(summary.keys()), {
            "total_fixtures", "passed", "negative_fixtures_total",
            "negative_false_accepts", "retrieve_median_ms", "asr_rtf",
        })
        self.assertEqual(summary["total_fixtures"], 5)
        self.assertEqual(summary["passed"], 5)
        self.assertEqual(summary["negative_fixtures_total"], 2)
        self.assertEqual(summary["negative_false_accepts"], 0)
        self.assertIsInstance(summary["retrieve_median_ms"], (int, float))
        self.assertGreaterEqual(summary["retrieve_median_ms"], 0.0)
        self.assertIsNone(summary["asr_rtf"],
                          "offline benchmark must not claim measured ASR RTF")
        self.assertTrue(all(f["passed"] is True for f in self.report["fixtures"]))

    def test_03_fixture_contracts_metadata(self):
        fixtures = self.report["fixtures"]
        self.assertEqual(len(fixtures), 5)
        self.assertEqual([f["fixture"] for f in fixtures],
                         [e["fixture"] for e in FIXTURE_EXPECTATIONS])
        for item, expected in zip(fixtures, FIXTURE_EXPECTATIONS):
            self.assertTrue(REQUIRED_FIXTURE_KEYS.issubset(item.keys()),
                            "missing keys in %s: %r" % (
                                item["fixture"],
                                REQUIRED_FIXTURE_KEYS - set(item.keys())))
            for key, value in expected.items():
                self.assertEqual(item[key], value, "%s.%s" % (item["fixture"], key))
            self.assertIsInstance(item["title"], str)
            self.assertTrue(item["title"].strip())
            self.assertIsInstance(item["provenance"], str)
            lowered = item["provenance"].lower()
            self.assertIn("synthetic", lowered)
            self.assertIn("rights-cleared", lowered)
            self.assertIsInstance(item["configuration"], dict)
            self.assertTrue(item["configuration"])
            self.assertIsInstance(item["passed"], bool)
            self.assertTrue(item["passed"], item["fixture"] + " did not pass")
            self.assertIsInstance(item["counterexample_note"], str)
            self.assertGreater(len(item["counterexample_note"]), 25)
            self.assertIsInstance(item["measurements"], dict)
            self.assertTrue(REQUIRED_MEASUREMENT_KEYS.issubset(
                item["measurements"].keys()),
                "%s measurements missing %r" % (
                    item["fixture"],
                    REQUIRED_MEASUREMENT_KEYS - set(item["measurements"].keys())))
            self.assertGreaterEqual(item["measurements"]["latency_ms"], 0.0)
            self.assertEqual(item["measurements"]["false_accepts"], 0)
            self.assertGreaterEqual(item["measurements"]["estimated_cost_usd"], 0.0)

    def test_04_fixture1_retrieval_positive(self):
        item = _fixture(self.report, "zh-en-clean-retrieve")
        m = item["measurements"]
        self.assertIsNone(m["alignment_error_s"])
        self.assertIsNone(m["drift_scale"])
        self.assertEqual(m["estimated_cost_usd"], 0.0)
        self.assertEqual(m["cues_in"], 80)
        self.assertEqual(m["cues_out"], 80)
        self.assertEqual(m["false_accepts"], 0)
        self.assertGreater(m["raw_bytes"], 0)
        self.assertGreater(m["gzip_bytes"], 0)
        self.assertLess(m["gzip_bytes"], m["raw_bytes"])
        self.assertGreater(m["gzip_reduction_pct"], 0.0)
        expected_pct = round((1.0 - m["gzip_bytes"] / float(m["raw_bytes"])) * 100.0, 1)
        self.assertAlmostEqual(m["gzip_reduction_pct"], expected_pct, places=1)
        self.assertEqual(item["configuration"].get("film_duration_s"), 6960)
        self.assertEqual(item["configuration"].get("cue_count"), 80)
        self.assertEqual(item["configuration"].get("track_span_s"), [60, 6600])
        self.assertEqual(item["configuration"].get("network_calls"), 0)
        self.assertEqual(item["configuration"].get("api_cost_usd"), 0.0)

    def test_05_fixture2_wrong_cut_overrun_negative(self):
        item = _fixture(self.report, "wrong-cut-overrun-negative")
        m = item["measurements"]
        self.assertEqual(m["false_accepts"], 0)
        self.assertIn("past the film", m["gate_reason"])
        self.assertGreaterEqual(m["ads_removed"], 2)
        self.assertEqual(item["configuration"].get("film_duration_s"), 6960)
        self.assertEqual(item["configuration"].get("candidate_track_end_s"), 8280)
        self.assertEqual(item["configuration"].get("ad_lines_injected"), 2)
        self.assertTrue(m.get("ad_patterns_removed"))
        self.assertEqual(m["cues_in"], 82)
        self.assertEqual(m["cues_after_ads"], 80)
        self.assertEqual(m["cues_out"], 0)
        self.assertIsNone(m["alignment_error_s"])
        self.assertIsNone(m["drift_scale"])

    def test_06_fixture3_hallucination_negative(self):
        item = _fixture(self.report, "rain-silence-hallucination-negative")
        m = item["measurements"]
        self.assertEqual(m["false_accepts"], 0)
        self.assertEqual(m["cues_in"], 6)
        self.assertEqual(m["cues_out"], 2)
        self.assertLessEqual(m["alignment_error_s"], 0.05)
        self.assertAlmostEqual(m["alignment_error_s"],
                               abs(m["snapped_start_s"] - 16.0), places=3)
        self.assertGreaterEqual(m["onset_snap_ms"], 300.0)
        self.assertLessEqual(m["onset_snap_ms"], 400.0)
        self.assertEqual(m["expected_onset_s"], 16.0)
        self.assertFalse(m["is_mostly_silent"])
        self.assertEqual(m["silence_intervals_s"], [[0.0, 16.0]])
        self.assertEqual(item["configuration"].get("audio_seconds"), 24)
        self.assertEqual(item["configuration"].get("sample_rate_hz"), 16000)
        self.assertEqual(item["configuration"].get("expected_onset_s"), 16.0)
        self.assertEqual(item["configuration"].get("candidate_segments"), 6)
        self.assertEqual(item["configuration"].get("hallucination_segments"), 4)

    def test_07_fixture4_pal_ntsc_drift_sync(self):
        item = _fixture(self.report, "pal-ntsc-drift-sync")
        m = item["measurements"]
        self.assertLessEqual(abs(m["offset_s"] - 1.80), 0.15)
        self.assertLessEqual(abs(m["drift_scale"] - 1.0427), 0.002)
        self.assertGreater(m["alignment_error_s"], 0.0)
        self.assertLessEqual(m["alignment_error_s"], 0.15)
        self.assertEqual(m["pairs_matched"], 15)
        self.assertEqual(m["cues_in"], 15)
        self.assertEqual(m["cues_out"], 15)
        self.assertEqual(m["duplicate_distractors"], 3)
        self.assertEqual(m["distractor_matches"], 0)
        self.assertEqual(m["false_accepts"], 0)
        self.assertEqual(m["undo_endpoint_http_status"], 200)
        self.assertTrue(m["undo_endpoint_ok"])
        self.assertIn(m["undo_endpoint_transport"],
                      ("loopback-http", "in-process-memory-socket"))
        self.assertTrue(m["roundtrip_restore_exact"])
        self.assertEqual(m["estimated_cost_usd"], 0.0)
        self.assertEqual(item["configuration"].get("injected_offset_s"), 1.80)
        self.assertEqual(item["configuration"].get("injected_scale"), 1.0427)
        self.assertEqual(item["configuration"].get("window_s"), 60.0)
        self.assertEqual(item["configuration"].get("sample_windows"), 3)
        self.assertEqual(item["configuration"].get("jitter_pattern_s"),
                         [0.04, -0.05, 0.03, -0.02, 0.06])
        self.assertEqual(item["configuration"].get("jitter_max_abs_s"), 0.06)

    def test_08_fixture5_offline_fallback_contract(self):
        item = _fixture(self.report, "en-retrieval-miss-asr")
        m = item["measurements"]
        conf = item["configuration"]
        self.assertEqual(item["language_pair"], "en -> en")
        self.assertIs(conf.get("live_whisper_used"), False)
        self.assertTrue(conf.get("offline_simulation"))
        self.assertEqual(m["false_accepts"], 0)
        self.assertEqual(m["cues_in"], 3)
        self.assertEqual(m["cues_out"], 2)
        self.assertIn("retrieve_latency_ms_ref", m)
        self.assertIn("asr_latency_ms", m)
        self.assertIn("asr_rtf", m)
        self.assertEqual(m["retrieve_latency_ms_ref"],
                         _fixture(self.report, "zh-en-clean-retrieve")["measurements"]["latency_ms"])
        self.assertIsNone(m["asr_latency_ms"])
        self.assertIsNone(m["asr_rtf"])
        self.assertTrue(m["cloud_402_simulated"])
        self.assertIn("402", m["cloud_402_error"])
        self.assertEqual(m["chunk_count"], 1)
        self.assertEqual(m["clip_seconds"], 12.0)
        self.assertLessEqual(m["alignment_error_s"], 0.1)
        self.assertGreater(m["onset_snap_ms"], 0.0)
        self.assertEqual(item["configuration"].get("cloud_failover"), "simulated HTTP 402 (no network)")

    def test_09_report_is_reproducible_offline(self):
        again = benchmark.run_benchmark(live_asr=False)
        self.assertEqual([f["fixture"] for f in again["fixtures"]],
                         [f["fixture"] for f in self.report["fixtures"]])
        wall_clock_keys = {
            "latency_ms", "asr_latency_ms", "pipeline_latency_ms",
            "retrieve_median_ms", "retrieve_latency_ms_ref", "generated_at",
        }
        for first, second in zip(self.report["fixtures"], again["fixtures"]):
            self.assertEqual(first["expected_outcome"], second["expected_outcome"])
            self.assertEqual(first["observed_decision"], second["observed_decision"])
            self.assertEqual(first["passed"], second["passed"])
            self.assertEqual(first["configuration"], second["configuration"])
            m1, m2 = first["measurements"], second["measurements"]
            self.assertEqual(set(m1.keys()), set(m2.keys()))
            for key in sorted(m1.keys()):
                if key in wall_clock_keys:
                    continue
                self.assertEqual(m1[key], m2[key],
                                 "%s.%s not reproducible" % (first["fixture"], key))
        fx3_a = _fixture(self.report, "rain-silence-hallucination-negative")["measurements"]
        fx3_b = _fixture(again, "rain-silence-hallucination-negative")["measurements"]
        for key in ("snapped_start_s", "onset_snap_ms", "alignment_error_s"):
            self.assertEqual(fx3_a[key], fx3_b[key])
        fx4_a = _fixture(self.report, "pal-ntsc-drift-sync")["measurements"]
        fx4_b = _fixture(again, "pal-ntsc-drift-sync")["measurements"]
        for key in ("offset_s", "drift_scale", "alignment_error_s"):
            self.assertEqual(fx4_a[key], fx4_b[key])
        self.assertEqual(again["summary"]["total_fixtures"], 5)
        self.assertEqual(again["summary"]["negative_false_accepts"], 0)

    def test_10_no_network_or_user_data_writes(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("network call attempted during benchmark")

        recorded_writes = []
        real_connect = socket.socket.connect
        real_save_cache = benchmark.captions.save_cache
        real_save_config = benchmark.captions.save_config
        real_to_disk = benchmark.server.Job.to_disk

        def assert_temp_write(path):
            expanded = os.path.abspath(path)
            real_data = os.path.abspath(os.path.join(
                os.path.expanduser("~"), ".allsubs"))
            if expanded == real_data or expanded.startswith(real_data + os.sep):
                raise AssertionError("benchmark wrote real user data: " + expanded)
            if "allsubs-bench-" not in expanded:
                raise AssertionError("write outside isolated temp state: " + expanded)
            recorded_writes.append(expanded)

        def guarded_save_cache(key, data):
            assert_temp_write(benchmark.captions.cache_path(key))
            return real_save_cache(key, data)

        def guarded_save_config(data):
            assert_temp_write(benchmark.captions.CONFIG_PATH)
            return real_save_config(data)

        def guarded_to_disk(job):
            assert_temp_write(os.path.join(
                benchmark.captions.JOBS_DIR, job.id + ".json"))
            return real_to_disk(job)

        def guarded_connect(sock, address):
            host = address[0] if isinstance(address, (tuple, list)) and address else None
            if host == "127.0.0.1":
                return real_connect(sock, address)
            raise AssertionError("external network attempt during benchmark: %r"
                                 % (address,))

        with mock.patch("urllib.request.urlopen", side_effect=forbidden), \
             mock.patch.object(socket.socket, "connect", guarded_connect), \
             mock.patch.object(benchmark.captions, "save_cache", new=guarded_save_cache), \
             mock.patch.object(benchmark.captions, "save_config", new=guarded_save_config), \
             mock.patch.object(benchmark.server.Job, "to_disk", new=guarded_to_disk):
            report = benchmark.run_benchmark(live_asr=False)
        self.assertTrue(all(f["passed"] for f in report["fixtures"]))
        self.assertEqual(report["summary"]["negative_false_accepts"], 0)
        self.assertTrue(recorded_writes, "fixture 4 undo should persist only to temp state")

    def test_11_live_asr_requested_but_unavailable_stays_honest(self):
        unavailable = {"whisper_cli": False, "model": False, "say": False, "ffmpeg": True}
        with mock.patch.object(benchmark, "_live_asr_prerequisites",
                               return_value=unavailable):
            report = benchmark.run_benchmark(live_asr=True)
        self.assertEqual(report["mode"], "deterministic-offline")
        item = _fixture(report, "en-retrieval-miss-asr")
        self.assertIs(item["configuration"]["live_whisper_used"], False)
        self.assertIs(item["configuration"]["live_asr_requested"], True)
        self.assertTrue(item["configuration"]["live_asr_unavailable_reason"])
        self.assertIsNone(item["measurements"]["asr_rtf"])
        self.assertIsNone(report["summary"]["asr_rtf"])

    def test_12_sanitized_no_personal_paths_or_secrets(self):
        blob = json.dumps(self.report, ensure_ascii=False)
        real_home = os.path.expanduser("~")
        self.assertNotIn("/Users/", blob)
        self.assertNotIn("/home/", blob)
        self.assertNotIn(real_home, blob)
        self.assertNotIn(tempfile.gettempdir(), blob)
        self.assertNotRegex(blob, r"/(?:Users|home|var|tmp|private|opt)/")
        self.assertNotRegex(blob, r"sk-[A-Za-z0-9_-]{8,}")
        self.assertNotIn("Bearer ", blob)
        self.assertNotIn("api_key", blob.lower())
        self.assertNotIn("authorization", blob.lower())
        self.assertEqual(benchmark.validate_report(self.report), [])

    def test_13_cli_json_check_and_atomic_out(self):
        env = dict(os.environ)
        with tempfile.TemporaryDirectory(prefix="allsubs-bench-cli-") as tmp:
            isolated_home = os.path.join(tmp, "home")
            os.makedirs(isolated_home, exist_ok=True)
            env["HOME"] = isolated_home
            cmd = [sys.executable, "-B", benchmark.__file__]
            proc = subprocess.run(cmd + ["--json", "--check"], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, timeout=60)
            self.assertEqual(proc.returncode, 0,
                             "stderr=%s stdout=%s" % (proc.stderr[-500:], proc.stdout[-500:]))
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed["schema_version"], "1.0")
            self.assertEqual(parsed["summary"]["passed"], 5)
            self.assertEqual(parsed["summary"]["negative_false_accepts"], 0)
            self.assertEqual(benchmark.validate_report(parsed), [])

            out_path = os.path.join(tmp, "nested", "results.json")
            proc2 = subprocess.run(cmd + ["--json", "--check", "--out", out_path],
                                   cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, timeout=60)
            self.assertEqual(proc2.returncode, 0, proc2.stderr[-500:])
            with open(out_path, encoding="utf-8") as fh:
                written = json.load(fh)
            self.assertEqual(written, json.loads(proc2.stdout))
            leftovers = [n for n in os.listdir(os.path.dirname(out_path))
                         if n.endswith(".tmp")]
            self.assertEqual(leftovers, [], "atomic write left temp files behind")
            self.assertFalse(os.path.exists(os.path.join(isolated_home, ".allsubs", "jobs"))
                             and any(os.scandir(os.path.join(isolated_home, ".allsubs", "jobs"))),
                             "benchmark wrote a job into HOME/.allsubs")

    def test_14_cli_check_fails_on_failed_fixture_or_false_accept(self):
        failing = copy.deepcopy(self.report)
        failing["fixtures"][0]["passed"] = False
        with mock.patch.object(benchmark, "run_benchmark", return_value=failing):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = benchmark.main(["--json", "--check"])
        self.assertNotEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())["schema_version"], "1.0")

        false_accept = copy.deepcopy(self.report)
        false_accept["fixtures"][1]["measurements"]["false_accepts"] = 1
        false_accept["summary"]["negative_false_accepts"] = 1
        with mock.patch.object(benchmark, "run_benchmark", return_value=false_accept):
            with contextlib.redirect_stdout(io.StringIO()):
                code2 = benchmark.main(["--check"])
        self.assertNotEqual(code2, 0)

    def test_15_validate_report_detects_schema_and_sanitization_violations(self):
        bad = copy.deepcopy(self.report)
        bad["mode"] = "measured-local-asr"
        bad["fixtures"][0]["measurements"]["false_accepts"] = 1
        bad["fixtures"][1]["provenance"] = "/Users/someone/private/track.vtt"
        bad["summary"]["negative_false_accepts"] = 1
        violations = benchmark.validate_report(bad)
        self.assertTrue(any("false_accepts" in v for v in violations), violations)
        self.assertTrue(any("Users" in v or "personal" in v.lower() or "path" in v.lower()
                            for v in violations), violations)
        self.assertTrue(any("negative" in v.lower() for v in violations), violations)

    def test_16_failed_check_leaves_existing_out_untouched(self):
        failed_fixture = copy.deepcopy(self.report)
        failed_fixture["fixtures"][0]["passed"] = False
        false_accept = copy.deepcopy(self.report)
        false_accept["fixtures"][1]["measurements"]["false_accepts"] = 1
        false_accept["summary"]["negative_false_accepts"] = 1
        with tempfile.TemporaryDirectory(prefix="allsubs-bench-out-") as tmp:
            for index, bad_report in enumerate((failed_fixture, false_accept)):
                out_path = os.path.join(tmp, "existing-%d.json" % index)
                sentinel = ('{"sentinel": %d}\n' % index).encode("utf-8")
                with open(out_path, "wb") as fh:
                    fh.write(sentinel)
                with mock.patch.object(benchmark, "run_benchmark",
                                       return_value=bad_report):
                    with contextlib.redirect_stdout(io.StringIO()), \
                         contextlib.redirect_stderr(io.StringIO()):
                        code = benchmark.main(["--check", "--out", out_path])
                self.assertNotEqual(code, 0)
                with open(out_path, "rb") as fh:
                    self.assertEqual(fh.read(), sentinel,
                                     "--out was overwritten by a failed --check run")
            missing_out = os.path.join(tmp, "never-created.json")
            with mock.patch.object(benchmark, "run_benchmark",
                                   return_value=failed_fixture):
                with contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    code = benchmark.main(["--check", "--out", missing_out])
            self.assertNotEqual(code, 0)
            self.assertFalse(os.path.exists(missing_out),
                             "--out was created despite failed --check")

    def test_17_committed_results_match_offline_contract(self):
        committed_path = os.path.join(ROOT, "docs", "data", "benchmark-results.json")
        self.assertTrue(os.path.isfile(committed_path),
                        "committed benchmark-results.json missing")
        with open(committed_path, encoding="utf-8") as fh:
            committed = json.load(fh)
        self.assertEqual(benchmark.validate_report(committed), [])
        blob = json.dumps(committed, ensure_ascii=False)
        self.assertNotIn("/Users/", blob)
        self.assertNotIn("/home/", blob)
        self.assertNotRegex(blob, r"/(?:Users|home|var|tmp|private|opt)/")
        self.assertNotRegex(blob, r"sk-[A-Za-z0-9_-]{8,}")
        self.assertNotIn("Bearer ", blob)
        self.assertNotIn("api_key", blob.lower())
        self.assertNotIn("authorization", blob.lower())
        self.assertEqual(committed["summary"]["negative_false_accepts"], 0)
        self.assertEqual(
            tuple(f["fixture"] for f in committed["fixtures"]),
            benchmark.EXPECTED_FIXTURE_NAMES)
        fresh = {f["fixture"]: f for f in self.report["fixtures"]}
        for item in committed["fixtures"]:
            name = item["fixture"]
            self.assertEqual(item["measurements"]["false_accepts"], 0)
            self.assertEqual(item["expected_outcome"], item["observed_decision"],
                             name + ": expected/observed mismatch")
            self.assertEqual(item["expected_outcome"],
                             fresh[name]["expected_outcome"], name)
            self.assertEqual(item["observed_decision"],
                             fresh[name]["observed_decision"], name)

    def test_18_fixture4_undo_works_when_sockets_are_denied(self):
        def denied_sockets(*args, **kwargs):
            raise PermissionError("sandbox denies network")

        def forbidden_connect(*args, **kwargs):
            raise AssertionError("socket used during in-process handler fallback")

        with mock.patch.object(benchmark.server, "AllSubsHTTPServer",
                               side_effect=denied_sockets), \
             mock.patch.object(socket.socket, "connect", forbidden_connect):
            report = benchmark.run_benchmark(live_asr=False)
        self.assertTrue(all(f["passed"] for f in report["fixtures"]))
        self.assertEqual(report["summary"]["negative_false_accepts"], 0)
        item = _fixture(report, "pal-ntsc-drift-sync")
        m = item["measurements"]
        self.assertEqual(m["undo_endpoint_http_status"], 200)
        self.assertTrue(m["undo_endpoint_ok"])
        self.assertEqual(m["undo_endpoint_transport"], "in-process-memory-socket")
        self.assertTrue(m["roundtrip_restore_exact"])
        self.assertEqual(m["distractor_matches"], 0)
        self.assertEqual(m["false_accepts"], 0)
        self.assertEqual(benchmark.validate_report(report), [])


if __name__ == "__main__":
    unittest.main()
