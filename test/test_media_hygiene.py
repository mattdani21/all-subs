"""Hygiene and presentation checks for All Subs v0.5.0 launch media.

Stdlib only and fully offline: no network, Chrome, or ffmpeg required.
Binary media validation runs strictly when `demo-clip.mp4` / `demo-clip.gif` are
present or when ALLSUBS_REQUIRE_MEDIA=1; contract checks always run.
"""
import ast
import contextlib
import glob
import importlib.util
import inspect
import io
import json
import os
import py_compile
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
MEDIA = os.path.join(DOCS, "media")

MP4 = os.path.join(MEDIA, "demo-clip.mp4")
GIF = os.path.join(MEDIA, "demo-clip.gif")
RECORDER = os.path.join(MEDIA, "record_showcase.py")
README = os.path.join(ROOT, "README.md")
LAUNCH = os.path.join(DOCS, "launch.md")

REVIEW_FILES = [
    "docs/REVIEW-BRIEF.md",
    "docs/review-deepseek.md",
    "docs/review-gemini.md",
    "docs/review-gpt.md",
    "docs/review-gpt61.md",
    "docs/review-opus.md",
    "docs/review-opus55.md",
    "docs/review-pack.md",
    "docs/review-prompt-lite.md",
    "docs/review-prompt.md",
    "docs/review-summary.md",
    "test/review_probe.py",
]


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def load_recorder():
    spec = importlib.util.spec_from_file_location("allsubs_record_showcase", RECORDER)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load recorder module: %s" % RECORDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MediaHygieneTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read_text(README)
        cls.launch = read_text(LAUNCH)
        cls.recorder_src = read_text(RECORDER)

    # ---------------------------------------------------------- repo hygiene
    def test_internal_review_files_removed(self):
        for rel in REVIEW_FILES:
            self.assertFalse(
                os.path.exists(os.path.join(ROOT, rel)),
                "internal review artefact still present: %s" % rel,
            )
        leftovers = (
            glob.glob(os.path.join(DOCS, "review-*.md"))
            + glob.glob(os.path.join(DOCS, "REVIEW-*.md"))
        )
        self.assertEqual(leftovers, [], "internal review notes remain in docs/: %r" % leftovers)

    # ------------------------------------------------------------- demo media
    def test_recorder_output_contracts_and_binaries(self):
        recorder = load_recorder()
        html = recorder.build_html()

        # All six captioned beats, each with the expected section marker.
        for beat in range(1, 7):
            self.assertIn("%02d / 06" % beat, html)
            self.assertIn('<section class="beat" data-beat="%d">' % beat, html)
        self.assertEqual(
            len(re.findall(r'<section class="beat" data-beat="[1-6]">', html)), 6
        )
        self.assertIn("flex-direction: column", html)
        self.assertGreaterEqual(html.count('class="as-stack"'), 3)
        self.assertGreaterEqual(html.count('class="cue-group"'), 3)
        self.assertIn("1.2 chars/s", html)
        self.assertNotIn("4.0 chars/s", html)
        self.assertIn("median abs deviation", html)
        self.assertIn("mattdani21.github.io/all-subs/demo.html", html)

        # Truthfulness and timeline consistency checks from cold review.
        self.assertIn("ILLUSTRATIVE SIMULATION", html)
        self.assertIn("INK &amp; RAIN · ILLUSTRATIVE SIMULATION", html)
        self.assertNotIn("tt6864046", html)
        self.assertIn("Parse + coverage gate", html)
        self.assertIn("1.0 s", html)
        self.assertIn("00:05.2", html)
        self.assertNotIn("00:07.4", html)
        self.assertIn("left: 56%; width: 28%", html)
        self.assertNotIn("left: 70%; width: 35%", html)

        # Output path and size-limit contract.
        self.assertEqual(recorder.OUT_MP4.name, "demo-clip.mp4")
        self.assertEqual(recorder.OUT_GIF.name, "demo-clip.gif")
        self.assertEqual(recorder.GIF_MAX_BYTES, 3_500_000)
        self.assertEqual(recorder.MIN_DURATION, 15.0)
        self.assertEqual(recorder.MAX_DURATION, 25.0)
        self.assertIn("GIF_MAX_BYTES", inspect.getsource(recorder.encode_gif))
        self.assertIn("GIF_MAX_BYTES", inspect.getsource(recorder.verify_outputs))
        self.assertIn("last_colors", inspect.getsource(recorder.encode_gif))

        tmp = tempfile.mkdtemp(prefix="allsubs-media-verify-")
        try:
            payload = b"\x00" * (120 * 1024)
            valid_mp4 = Path(tmp) / "valid.mp4"
            valid_mp4.write_bytes(b"\x00\x00\x00\x20ftypisom" + payload)
            valid_gif = Path(tmp) / "valid.gif"
            valid_gif.write_bytes(b"GIF89a" + payload)

            bad_mp4 = Path(tmp) / "bad.mp4"
            bad_mp4.write_bytes(b"\x00\x00\x00\x20junkisom" + payload)
            bad_gif = Path(tmp) / "bad.gif"
            bad_gif.write_bytes(b"GIF87a" + payload)
            small_mp4 = Path(tmp) / "small.mp4"
            small_mp4.write_bytes(b"\x00\x00\x00\x20ftypisom")
            oversize_gif = Path(tmp) / "oversize.gif"
            oversize_gif.write_bytes(b"GIF89a" + b"\x00" * recorder.GIF_MAX_BYTES)

            with contextlib.redirect_stdout(io.StringIO()):
                recorder.verify_outputs(valid_mp4, valid_gif, duration=18.0)
                recorder.verify_outputs(valid_mp4, valid_gif, duration=15.0)
                recorder.verify_outputs(valid_mp4, valid_gif, duration=25.0)
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(bad_mp4, valid_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(valid_mp4, bad_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(small_mp4, valid_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(valid_mp4, oversize_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(valid_mp4, valid_gif, duration=14.9)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(valid_mp4, valid_gif, duration=25.1)

            # GIF encoder must use GIF_MAX_BYTES and report the actual last palette.
            out_gif = Path(tmp) / "fake.gif"

            def fake_run(cmd, check=True):
                Path(cmd[-1]).write_bytes(
                    b"GIF89a" + b"\x00" * (recorder.GIF_MAX_BYTES + 1)
                )

            with mock.patch.object(recorder.subprocess, "run", side_effect=fake_run):
                with self.assertRaisesRegex(RuntimeError, r"even at 24 colours"):
                    recorder.encode_gif("ffmpeg", valid_mp4, out_gif)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        # Real binaries are validated strictly when present or explicitly required.
        require_media = os.environ.get("ALLSUBS_REQUIRE_MEDIA") == "1"
        if require_media or os.path.isfile(MP4) or os.path.isfile(GIF):
            self.assertTrue(
                os.path.isfile(MP4),
                "ALLSUBS_REQUIRE_MEDIA=1 needs docs/media/demo-clip.mp4; "
                "run python3 docs/media/record_showcase.py",
            )
            self.assertTrue(
                os.path.isfile(GIF),
                "ALLSUBS_REQUIRE_MEDIA=1 needs docs/media/demo-clip.gif; "
                "run python3 docs/media/record_showcase.py",
            )
            mp4_path, gif_path = Path(MP4), Path(GIF)
            mp4_size, gif_size = mp4_path.stat().st_size, gif_path.stat().st_size
            self.assertGreaterEqual(mp4_size, recorder.MIN_MEDIA_BYTES)
            self.assertLessEqual(mp4_size, recorder.MP4_MAX_BYTES)
            self.assertGreaterEqual(gif_size, recorder.MIN_MEDIA_BYTES)
            self.assertLessEqual(gif_size, recorder.GIF_MAX_BYTES)
            with open(MP4, "rb") as fh:
                self.assertEqual(fh.read(8)[4:8], b"ftyp", "demo-clip.mp4 lacks MP4 ftyp header")
            with open(GIF, "rb") as fh:
                self.assertEqual(fh.read(6), b"GIF89a", "demo-clip.gif lacks GIF89a header")
            with contextlib.redirect_stdout(io.StringIO()):
                recorder.verify_outputs(mp4_path, gif_path)
            if shutil.which("ffprobe"):
                for media in (mp4_path, gif_path):
                    duration = recorder.probe_media_duration(media)
                    self.assertIsNotNone(
                        duration, "ffprobe could not read duration for %s" % media
                    )
                    self.assertGreaterEqual(duration, 15.0)
                    self.assertLessEqual(duration, 25.0)

    def test_beat_6_benchmark_and_disclosure_hydration(self):
        recorder = load_recorder()
        neutral = recorder.build_html(bench_summary=None)
        self.assertIn("Reproducible fixture suite · run locally to verify", neutral)
        self.assertIn("REPRODUCIBLE BENCHMARK", neutral)
        self.assertNotIn("zero false accepts", neutral)
        self.assertNotIn("5 fixtures", neutral)
        self.assertNotIn("MEASURED · LOCAL BENCHMARK", neutral)
        self.assertNotIn("essay.html", neutral)

        # Disclosure pill must stay visible on all six beats (no display:none path).
        self.assertIn("ILLUSTRATIVE SIMULATION", neutral)
        self.assertIn("PRODUCT OVERVIEW · V0.5.0", neutral)
        self.assertIn("simPill.style.display = ''", neutral)
        self.assertNotIn("beat <= 5", neutral)
        self.assertNotIn("simPill.style.display = 'none'", neutral)
        disclosure = re.search(r"const DISCLOSURE = \{(.*?)\};", neutral, re.S)
        if disclosure is None:
            self.fail("showcase HTML is missing the DISCLOSURE map")
        self.assertEqual(len(re.findall(r"'[1-6]':", disclosure.group(1))), 6)

        measured = recorder.build_html(bench_summary=(5, 5, 0))
        self.assertIn("MEASURED · LOCAL BENCHMARK", measured)
        self.assertIn("5/5 fixtures passed · 0 negative false accepts", measured)
        self.assertNotIn("Reproducible fixture suite · run locally to verify", measured)

        tmp = tempfile.mkdtemp(prefix="allsubs-bench-summary-")
        try:
            bench_path = Path(tmp) / "benchmark-results.json"
            self.assertIsNone(recorder.load_benchmark_summary(bench_path))
            bench_path.write_text(
                json.dumps({
                    "summary": {
                        "total_fixtures": 5,
                        "passed": 5,
                        "negative_false_accepts": 0,
                    }
                }),
                encoding="utf-8",
            )
            self.assertEqual(recorder.load_benchmark_summary(bench_path), (5, 5, 0))
            bench_path.write_text("{not valid json", encoding="utf-8")
            self.assertIsNone(recorder.load_benchmark_summary(bench_path))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_recorder_compiles(self):
        self.assertTrue(os.path.isfile(RECORDER), "missing docs/media/record_showcase.py")
        tmp = tempfile.mkdtemp(prefix="allsubs-media-")
        try:
            py_compile.compile(
                RECORDER,
                cfile=os.path.join(tmp, "record_showcase.pyc"),
                doraise=True,
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_recorder_requires_no_external_deps(self):
        # Parse the AST so prose inside HTML/JS strings can never look like imports.
        tree = ast.parse(self.recorder_src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
        allowed = {
            "__future__", "base64", "json", "os", "pathlib", "shutil", "socket",
            "struct", "subprocess", "sys", "tempfile", "time", "urllib",
        }
        self.assertTrue(imported, "recorder has no imports?")
        for name in sorted(imported):
            self.assertIn(name, allowed, "unexpected recorder dependency: %s" % name)
        self.assertIn("xfade", self.recorder_src)
        self.assertIn("palettegen", self.recorder_src)
        self.assertIn("flex-direction: column", self.recorder_src)

    def test_recorder_matches_gate_math_and_mad_definition(self):
        # Speech-rate gate in engine/captions.py: dur >= 10 and cps < 1.2
        # (plus dur >= 6 and cps < 0.8); 4.0 chars/s is not a real threshold.
        self.assertIn("median abs deviation", self.recorder_src)
        self.assertNotIn("mean abs deviation", self.recorder_src)
        self.assertNotIn("4.0 chars/s", self.recorder_src)
        self.assertNotIn("0.6 < 4.0", self.recorder_src)
        self.assertIn("threshold 1.2 chars/s", self.recorder_src)
        self.assertIn("1.2 chars/s", self.recorder_src)
        self.assertIn("00:14.5 → 00:51.2", self.recorder_src)
        self.assertAlmostEqual(22 / (51.2 - 14.5), 0.6, places=2)

    # ------------------------------------------------------------------ README
    def test_readme_positioning_above_the_fold(self):
        hook = "Why transcribe a two-hour film when the subtitles already exist"
        self.assertIn(hook, self.readme)
        lines = self.readme.splitlines()[:40]
        self.assertTrue(
            any("docs/media/demo-clip.gif" in line for line in lines),
            "demo-clip.gif must be embedded within the first 40 lines of README.md",
        )
        for target in ("essay.html", "demo.html", "test/benchmark.py"):
            self.assertIn(target, self.readme, "README.md must link to %s" % target)
        self.assertIn("benchmark", self.readme.lower())
        self.assertIn(".srt", self.readme)
        self.assertIn(".vtt", self.readme)
        self.assertRegex(
            self.readme.lower(),
            r"engine[- ]free|no local server required|without (?:the |an |a )?engine",
            "README must make engine-free .srt/.vtt drop discoverable",
        )
        for label in ("Simulated", "Measured", "Real"):
            self.assertIn(label, self.readme, "README clarity table missing %s distinction" % label)
        self.assertNotRegex(self.readme, r"review-(?:deepseek|gemini|gpt|opus|pack|prompt|summary)")
        self.assertNotIn("REVIEW-BRIEF", self.readme)
        self.assertNotIn("4.0 chars/s", self.readme)
        self.assertIn("Ink & Rain", self.readme)

    # ------------------------------------------------------------------ LAUNCH
    def test_launch_playbook_is_sequenced_and_disciplined(self):
        text = self.launch
        low = text.lower()
        for needle in (
            "Show HN",
            "Day 1",
            "r/LocalLLaMA",
            "r/macapps",
            "r/LearnJapanese",
            "r/ChineseLanguage",
            "V2EX",
            "Bilibili",
            "HelloGitHub",
            "demo-clip.mp4",
            "demo-clip.gif",
            "homepageUrl",
            "social-card.png",
            "python3 docs/media/record_showcase.py",
            "ALLSUBS_REQUIRE_MEDIA=1 python3 -B -m unittest discover -s test -p test_media_hygiene.py -v",
            "git status --ignored",
            "docs/store/__pycache__",
        ):
            self.assertIn(needle, text, "docs/launch.md missing %r" % needle)
        self.assertRegex(text, r"(?i)days?\s*2\s*[–-]\s*4")
        self.assertRegex(text, r"(?i)days?\s*5\s*[–-]\s*10")
        self.assertRegex(low, r"24[\s-]?h(?:our)?")
        self.assertRegex(low, r"7[\s-]?(?:d|day)")
        self.assertRegex(low, r"never coordinate votes|no vote coordination|do not coordinate votes")
        self.assertRegex(low, r"(?:never|do not|don't) assume trending")
        self.assertNotRegex(text, r"review-(?:deepseek|gemini|gpt|opus|pack|prompt|summary)")
        self.assertNotIn("4.0 chars/s", text)
        self.assertIn("Ink & Rain", text)

    # ---------------------------------------------------------- secret hygiene
    def test_no_secrets_or_personal_paths_in_public_files(self):
        public = {
            "README.md": self.readme,
            "docs/launch.md": self.launch,
            "docs/media/record_showcase.py": self.recorder_src,
        }
        private_key_re = re.compile("-----" + "BEGIN (?:[A-Z ]+ )?PRIVATE KEY" + "-----")
        secret_patterns = [
            (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "API key"),
            (re.compile(r"\bwyzie-[A-Za-z0-9_-]{8,}"), "Wyzie key"),
            (private_key_re, "private key"),
            (re.compile(r"/Users/[A-Za-z0-9_.-]+"), "personal absolute path"),
        ]
        dead_link_patterns = [
            (re.compile(r"review-[A-Za-z0-9_-]+\.md", re.I), "deleted review note"),
            (re.compile(r"REVIEW-BRIEF\.md", re.I), "deleted review brief"),
            (re.compile(r"review_probe\.py", re.I), "deleted review probe"),
        ]
        for rel, content in public.items():
            for pattern, label in secret_patterns:
                self.assertIsNone(
                    pattern.search(content),
                    "%s leaked %s" % (rel, label),
                )
            for pattern, label in dead_link_patterns:
                self.assertIsNone(
                    pattern.search(content),
                    "%s links to %s" % (rel, label),
                )


if __name__ == "__main__":
    unittest.main()
