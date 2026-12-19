"""Hygiene and presentation checks for All Subs v0.5.0 launch media.

Stdlib only and fully offline: no network, Chrome, or ffmpeg required.
Binary media assertions validate `demo-clip.mp4` / `demo-clip.gif` when present
and skip cleanly in a text-only checkout (render them with the recorder first).
"""
import contextlib
import glob
import importlib.util
import io
import os
import py_compile
import re
import shutil
import tempfile
import unittest
from pathlib import Path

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
    def test_mp4_is_valid_and_sized(self):
        self.assertRegex(self.recorder_src, r"OUT_MP4\s*=\s*HERE\s*/\s*[\"']demo-clip\.mp4[\"']")
        if not os.path.isfile(MP4):
            self.skipTest(
                "demo-clip.mp4 absent in text-only checkout; "
                "run python3 docs/media/record_showcase.py to generate it"
            )
        with open(MP4, "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw[4:8], b"ftyp", "demo-clip.mp4 lacks MP4 ftyp header")
        size = os.path.getsize(MP4)
        self.assertGreaterEqual(size, 50 * 1024, "demo-clip.mp4 is too small: %d bytes" % size)
        self.assertLessEqual(size, 4 * 1024 * 1024, "demo-clip.mp4 is too large: %d bytes" % size)

    def test_gif_is_valid_and_sized(self):
        self.assertRegex(self.recorder_src, r"OUT_GIF\s*=\s*HERE\s*/\s*[\"']demo-clip\.gif[\"']")
        if not os.path.isfile(GIF):
            self.skipTest(
                "demo-clip.gif absent in text-only checkout; "
                "run python3 docs/media/record_showcase.py to generate it"
            )
        with open(GIF, "rb") as fh:
            header = fh.read(6)
        self.assertEqual(header, b"GIF89a", "demo-clip.gif lacks GIF89a header")
        size = os.path.getsize(GIF)
        self.assertGreaterEqual(size, 50 * 1024, "demo-clip.gif is too small: %d bytes" % size)
        self.assertLessEqual(size, 5 * 1024 * 1024, "demo-clip.gif is too large: %d bytes" % size)

    def test_recorder_builds_all_six_beats_and_verify_outputs(self):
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

        self.assertEqual(recorder.OUT_MP4.name, "demo-clip.mp4")
        self.assertEqual(recorder.OUT_GIF.name, "demo-clip.gif")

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

            with contextlib.redirect_stdout(io.StringIO()):
                recorder.verify_outputs(valid_mp4, valid_gif)
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(bad_mp4, valid_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(valid_mp4, bad_gif)
                with self.assertRaises(RuntimeError):
                    recorder.verify_outputs(small_mp4, valid_gif)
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
        # The showcase recorder must stay stdlib-only and reproducible.
        imports = re.findall(r"^\s*(?:import|from)\s+([A-Za-z0-9_]+)", self.recorder_src, re.M)
        allowed = {
            "__future__", "base64", "concurrent", "futures", "json", "math", "os",
            "pathlib", "re", "shutil", "socket", "struct", "subprocess", "sys",
            "tempfile", "time", "urllib", "html",
        }
        self.assertTrue(imports, "recorder has no imports?")
        for name in imports:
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
        ):
            self.assertIn(needle, text, "docs/launch.md missing %r" % needle)
        self.assertRegex(text, r"(?i)days?\s*2\s*[–-]\s*4")
        self.assertRegex(text, r"(?i)days?\s*5\s*[–-]\s*10")
        self.assertRegex(low, r"24[\s-]?h(?:our)?")
        self.assertRegex(low, r"7[\s-]?(?:d|day)")
        self.assertRegex(low, r"never coordinate votes|no vote coordination|do not coordinate votes")
        self.assertRegex(low, r"(?:never|do not|don't) assume trending")
        self.assertNotRegex(text, r"review-(?:deepseek|gemini|gpt|opus|pack|prompt|summary)")

    # ---------------------------------------------------------- secret hygiene
    def test_no_secrets_or_personal_paths_in_public_files(self):
        public = {
            "README.md": self.readme,
            "docs/launch.md": self.launch,
            "docs/media/record_showcase.py": self.recorder_src,
        }
        secret_patterns = [
            (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "API key"),
            (re.compile(r"\bwyzie-[A-Za-z0-9_-]{8,}"), "Wyzie key"),
            (re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"), "private key"),
            (re.compile(r"/Users/[A-Za-z0-9_.-]+"), "personal absolute path"),
        ]
        for rel, content in public.items():
            for pattern, label in secret_patterns:
                self.assertIsNone(
                    pattern.search(content),
                    "%s leaked %s" % (rel, label),
                )


if __name__ == "__main__":
    unittest.main()
