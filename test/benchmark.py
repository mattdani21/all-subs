"""Reproducible, offline-safe benchmark for the All Subs caption pipeline.

Creates five rights-cleared synthetic fixtures inside temporary directories and
exercises the REAL engine functions in engine/captions.py, engine/providers.py,
engine/cloud_asr.py and engine/server.py. No external network calls, paid APIs,
credentials or real user data are touched. Live local Whisper is opt-in with
``--live-asr`` and is always labelled separately from offline simulations.
"""
from __future__ import annotations

import argparse
import array
import atexit
import contextlib
import datetime
import gzip
import http.client
import io
import json
import math
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

SCHEMA_VERSION = "1.0"

ENGINE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine")
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

REAL_HOME = os.path.expanduser("~")
REAL_WHISPER_MODEL = os.path.join(
    REAL_HOME, ".whisper-models", "ggml-large-v3-turbo.bin")

# Import the engine with a throwaway HOME (and dummy auth token) so captions'
# import-time os.makedirs(~/.allsubs) and server's token bootstrap stay inside
# our own temp tree and never touch the real user profile.
_IMPORT_TMP = tempfile.mkdtemp(prefix="allsubs-bench-engine-")


def _cleanup_import_tmp():
    shutil.rmtree(_IMPORT_TMP, ignore_errors=True)


atexit.register(_cleanup_import_tmp)

_ORIG_HOME = os.environ.get("HOME")
_ORIG_TOKEN = os.environ.get("ALLSUBS_TOKEN")
os.environ["HOME"] = _IMPORT_TMP
os.environ["ALLSUBS_TOKEN"] = "bench-isolated-token"
try:
    import captions  # noqa: E402
    import providers  # noqa: E402
    import cloud_asr  # noqa: E402
    import server  # noqa: E402
finally:
    if _ORIG_HOME is None:
        os.environ.pop("HOME", None)
    else:
        os.environ["HOME"] = _ORIG_HOME
    if _ORIG_TOKEN is None:
        os.environ.pop("ALLSUBS_TOKEN", None)
    else:
        os.environ["ALLSUBS_TOKEN"] = _ORIG_TOKEN

# captions computed WHISPER_MODEL under the isolated import HOME; point it back
# at the real model location for opt-in live ASR (no file is read until used).
captions.WHISPER_MODEL = REAL_WHISPER_MODEL

EXPECTED_FIXTURE_NAMES = (
    "zh-en-clean-retrieve",
    "wrong-cut-overrun-negative",
    "rain-silence-hallucination-negative",
    "pal-ntsc-drift-sync",
    "en-retrieval-miss-asr",
)

NEGATIVE_FIXTURE_NAMES = (
    "wrong-cut-overrun-negative",
    "rain-silence-hallucination-negative",
)

REQUIRED_FIXTURE_KEYS = (
    "fixture", "title", "provenance", "language_pair", "category", "gate",
    "configuration", "expected_outcome", "observed_decision", "passed",
    "counterexample_note", "measurements",
)

REQUIRED_HARDWARE_KEYS = (
    "os", "arch", "cpu_count", "ram_gb", "python", "ffmpeg", "whisper_cli",
    "whisper_model_present",
)

REQUIRED_MEASUREMENT_KEYS = (
    "latency_ms", "alignment_error_s", "drift_scale", "cues_in", "cues_out",
    "false_accepts", "estimated_cost_usd",
)

ISO_UTC_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"


# ---------------------------------------------------------------- utilities

def _now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def _isolated_engine_state(root):
    """Point every engine state path at `root` for the duration of the run."""
    jobs = os.path.join(root, "jobs")
    cache = os.path.join(root, "cache")
    os.makedirs(jobs, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    attrs = (
        (captions, "DATA_DIR", root),
        (captions, "JOBS_DIR", jobs),
        (captions, "CACHE_DIR", cache),
        (captions, "CONFIG_PATH", os.path.join(root, "config.json")),
        (server, "LOG_PATH", os.path.join(root, "engine.log")),
        (server, "TOKEN_PATH", os.path.join(root, "auth.token")),
        (server, "AUTH_TOKEN", "bench-isolated-token"),
    )
    saved = [(obj, name, getattr(obj, name)) for obj, name, _v in attrs]
    for obj, name, value in attrs:
        setattr(obj, name, value)
    try:
        yield root
    finally:
        for obj, name, value in saved:
            setattr(obj, name, value)


def _sanitize_text(text, extra_paths=()):
    s = str(text)
    for prefix in (REAL_HOME, _IMPORT_TMP) + tuple(extra_paths):
        if prefix and prefix != os.sep:
            s = s.replace(prefix, "~")
    s = re.sub(r"/Users/[^\s\"'\),;:]+", "~", s)
    s = re.sub(r"/home/[^\s\"'\),;:]+", "~", s)
    s = re.sub(r"/(?:private/)?var/folders/[^\s\"'\),;:]+", "<tmp>", s)
    s = re.sub(r"/(?:private/)?tmp/[^\s\"'\),;:]+", "<tmp>", s)
    s = re.sub(r"/opt/[^\s\"'\),;:]+", "<bin>", s)
    s = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "<redacted>", s)
    return s


def _sanitize_report(value):
    if isinstance(value, dict):
        return {k: _sanitize_report(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_report(v) for v in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


def _gzip_bytes(raw):
    try:
        return gzip.compress(raw, compresslevel=9, mtime=0)
    except TypeError:  # pragma: no cover - older Python without mtime kwarg
        return gzip.compress(raw, compresslevel=9)


def _read_sysctl_memsize():
    for cmd in (["/usr/sbin/sysctl", "-n", "hw.memsize"],
                ["sysctl", "-n", "hw.memsize"]):
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, timeout=10)
            if proc.returncode == 0:
                return int(proc.stdout.strip())
        except Exception:
            continue
    return 0


def _ram_gb():
    try:
        if platform.system() == "Darwin":
            size = _read_sysctl_memsize()
            if size > 0:
                return round(size / float(1024 ** 3), 1)
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            return round(pages * page_size / float(1024 ** 3), 1)
    except Exception:
        pass
    return 0.0


def _ffmpeg_version():
    try:
        proc = subprocess.run([captions.FFMPEG, "-version"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, timeout=15)
        blob = (proc.stdout or "") + (proc.stderr or "")
        m = re.search(r"ffmpeg version (\S+)", blob)
        if m:
            return "ffmpeg " + m.group(1)
    except Exception:
        pass
    return "unavailable"


def _whisper_cli_present():
    path = captions.WHISPER_BIN
    return bool(path and os.path.isfile(path) and os.access(path, os.X_OK))


def _live_asr_prerequisites():
    """Booleans only; no paths are ever emitted into the report."""
    return {
        "whisper_cli": _whisper_cli_present(),
        "model": bool(os.path.isfile(REAL_WHISPER_MODEL)
                      and os.path.getsize(REAL_WHISPER_MODEL) > 0),
        "say": bool(shutil.which("say")),
        "ffmpeg": bool(captions.FFMPEG and os.path.isfile(captions.FFMPEG)),
    }


def _hardware_info():
    ffmpeg_ok = bool(captions.FFMPEG and os.path.isfile(captions.FFMPEG))
    return {
        "os": "%s %s" % (platform.system(), platform.release()),
        "arch": platform.machine() or "unknown",
        "cpu_count": int(os.cpu_count() or 1),
        "ram_gb": _ram_gb(),
        "python": platform.python_version(),
        "ffmpeg": _ffmpeg_version() if ffmpeg_ok else "unavailable",
        "whisper_cli": "present" if _whisper_cli_present() else "missing",
        "whisper_model_present": bool(
            os.path.isfile(REAL_WHISPER_MODEL)
            and os.path.getsize(REAL_WHISPER_MODEL) > 0),
    }


def _write_wav(path, rate, samples):
    with wave.open(path, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(samples.tobytes())


def _near_silence(seconds, rate, floor_amp=2):
    n = int(round(seconds * rate))
    pattern = array.array("h", [floor_amp, -floor_amp, 0, 0])
    if n <= 0:
        return array.array("h")
    return (pattern * (n // len(pattern) + 1))[:n]


def _tone(seconds, rate, amp=12000, half_period=16):
    n = int(round(seconds * rate))
    pattern = array.array("h", [amp] * half_period + [-amp] * half_period)
    if n <= 0:
        return array.array("h")
    return (pattern * (n // len(pattern) + 1))[:n]


def _silence_json(silences):
    out = []
    for start, end in silences:
        out.append([round(float(start), 3),
                    None if end >= 1e8 else round(float(end), 3)])
    return out


def _count_false_accepts(cues, silences, hallucination_srcs=()):
    """Count cues that should not have survived: known hallucinations or
    mostly-silence-backed output."""
    bad = 0
    srcs = set(hallucination_srcs)
    for cue in cues:
        text = (cue.get("src") or "").strip()
        dur = max(cue["end"] - cue["start"], 0.1)
        silent = sum(captions.overlap(cue["start"], cue["end"], a, b)
                     for a, b in silences)
        if text in srcs or (silents_ratio(silent, dur) > 0.6):
            bad += 1
    return bad


def silents_ratio(silent, dur):
    return silent / dur if dur > 0 else 0.0


# ---------------------------------------------------------------- fixtures

def _fixture1_clean_retrieve(workdir):
    film_seconds = 6960.0
    cue_count = 80
    zh_lines = [
        "我们得在天亮前赶到河边。",
        "你听见外面的脚步声了吗？",
        "这件事不能告诉任何人。",
        "船已经靠岸了，大家快上船。",
        "等等，我想起他的名字了。",
        "雨停之前我们必须离开这里。",
        "这封信是从北边的港口寄来的。",
        "他说的每一句话都值得怀疑。",
        "灯光熄灭以后街上空无一人。",
        "把钥匙放在门口的石阶下面。",
    ]
    en_lines = [
        "We have to reach the river before dawn.",
        "Did you hear the footsteps outside?",
        "This cannot be told to anyone else.",
        "The boat has docked, everyone get on.",
        "Wait, I remember his name now.",
        "We must leave here before the rain stops.",
        "This letter came from the northern harbor.",
        "Every word he said deserves suspicion.",
        "After the lights went out the street was empty.",
        "Leave the key under the stone step by the door.",
    ]
    vtt_lines = ["WEBVTT", ""]
    for i in range(cue_count):
        if i == cue_count - 1:
            start = 6596.0
        else:
            start = round(60.0 + i * ((6600.0 - 60.0 - 4.0) / (cue_count - 1)), 3)
        end = round(start + 4.0, 3)
        body = zh_lines[i % len(zh_lines)] + " " + en_lines[
            (i + i // len(zh_lines)) % len(en_lines)]
        vtt_lines.append("%s --> %s" % (
            captions.vtt_timestamp(start), captions.vtt_timestamp(end)))
        vtt_lines.append(body)
        vtt_lines.append("")
    vtt_text = "\n".join(vtt_lines)
    vtt_path = os.path.join(workdir, "clean-bilingual-80.vtt")
    with open(vtt_path, "w", encoding="utf-8") as fh:
        fh.write(vtt_text)

    def run_once():
        parsed = captions.parse_vtt(vtt_text)
        stripped = providers.strip_ads(parsed)
        ok, note = providers.accept(stripped, film_seconds)
        display = captions.split_display([dict(c) for c in stripped])
        raw = json.dumps(display, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
        gz = _gzip_bytes(raw)
        return parsed, stripped, ok, note, display, raw, gz

    timings = []
    result = None
    for _ in range(7):
        t0 = time.perf_counter()
        result = run_once()
        timings.append((time.perf_counter() - t0) * 1000.0)
    timings.sort()
    latency_ms = round(timings[len(timings) // 2], 3)
    parsed, stripped, ok, note, display, raw, gz = result
    raw_bytes = len(raw)
    gzip_bytes = len(gz)
    reduction = round((1.0 - gzip_bytes / float(raw_bytes)) * 100.0, 1)
    accepted = bool(ok) and len(stripped) == cue_count and len(display) == cue_count
    passed = (accepted and raw_bytes > gzip_bytes > 0
              and reduction > 0 and latency_ms >= 0)
    return {
        "fixture": "zh-en-clean-retrieve",
        "title": "Clean 80-cue bilingual native track retrieved and gated",
        "provenance": ("rights-cleared synthetic 80-cue Mandarin/English WebVTT "
                       "track generated deterministically in-process; no "
                       "copyrighted media or network access"),
        "language_pair": "zh -> en",
        "category": "positive",
        "gate": "Route 1 · Coverage Gate (70–105%)",
        "configuration": {
            "track_span_s": [60, 6600],
            "film_duration_s": 6960,
            "cue_count": cue_count,
            "retrieval_route": "native/library WebVTT -> parse_vtt -> strip_ads -> accept -> split_display",
            "serialization": "compact UTF-8 JSON cue stream + gzip level 9 (mtime=0)",
            "latency_runs": 7,
            "network_calls": 0,
            "api_cost_usd": 0.0,
        },
        "expected_outcome": "ACCEPT",
        "observed_decision": "ACCEPT" if ok else "REJECT",
        "passed": passed,
        "counterexample_note": (
            "Baseline: a rights-cleared Mandarin/English WebVTT covering 60–6600 s "
            "of a 6960 s film passes the 70–105%% coverage gate with zero alignment "
            "work and zero API spend; the 80-cue JSON stream shrinks from %d to %d "
            "gzip bytes." % (raw_bytes, gzip_bytes)),
        "measurements": {
            "latency_ms": latency_ms,
            "alignment_error_s": None,
            "drift_scale": None,
            "cues_in": len(parsed),
            "cues_out": len(display),
            "false_accepts": 0 if accepted else 1,
            "estimated_cost_usd": 0.0,
            "raw_bytes": raw_bytes,
            "gzip_bytes": gzip_bytes,
            "gzip_reduction_pct": reduction,
            "gate_reason": note,
            "retrieval_route": "native",
        },
    }


def _fixture2_wrong_cut_overrun(workdir):
    film_seconds = 6960.0
    candidate_end = 8280.0
    ad_lines = [
        (12.0, 14.0, "Wyzie free plan subtitles"),
        (8260.0, 8262.0, "Downloaded from sub.wyzie.io"),
    ]
    cues_in_vtt = []
    for i in range(80):
        if i == 79:
            start = 8278.0
        else:
            start = round(30.0 + i * ((8278.0 - 30.0) / 79.0), 3)
        end = round(start + 2.0, 3)
        cues_in_vtt.append((start, end, "Wrong-cut line %02d at a different edit" % i))
    for start, end, text in ad_lines:
        cues_in_vtt.append((start, end, text))
    cues_in_vtt.sort(key=lambda item: item[0])
    vtt_lines = ["WEBVTT", ""]
    for start, end, text in cues_in_vtt:
        vtt_lines.append("%s --> %s" % (
            captions.vtt_timestamp(start), captions.vtt_timestamp(end)))
        vtt_lines.append(text)
        vtt_lines.append("")
    vtt_text = "\n".join(vtt_lines)
    vtt_path = os.path.join(workdir, "wrong-cut-138min.vtt")
    with open(vtt_path, "w", encoding="utf-8") as fh:
        fh.write(vtt_text)

    t0 = time.perf_counter()
    parsed = captions.parse_vtt(vtt_text)
    stripped = providers.strip_ads(parsed)
    ok, note = providers.accept(stripped, film_seconds)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    removed = len(parsed) - len(stripped)
    rejected = (ok is False) and ("past the film" in note)
    false_accepts = 0 if ok is False else 1
    passed = rejected and false_accepts == 0 and removed >= 2
    return {
        "fixture": "wrong-cut-overrun-negative",
        "title": "Wrong-cut 138-min track rejected by duration-plausibility gate",
        "provenance": ("rights-cleared synthetic 138-min wrong-cut WebVTT generated "
                       "deterministically in-process with two Wyzie ad lines; no "
                       "copyrighted media or network access"),
        "language_pair": "en -> en",
        "category": "negative",
        "gate": "Gate 1 · Duration-Plausibility Coverage Gate",
        "configuration": {
            "film_duration_s": 6960,
            "candidate_track_end_s": 8280,
            "candidate_runtime_s": 8280,
            "runtime_ratio_pct": 119,
            "cue_count": 80,
            "ad_lines_injected": 2,
            "gate_function": "providers.accept(cues, 6960)",
            "network_calls": 0,
            "api_cost_usd": 0.0,
        },
        "expected_outcome": "REJECT",
        "observed_decision": "REJECT" if ok is False else "ACCEPT",
        "passed": passed,
        "counterexample_note": (
            "Concrete Gate 1 counterexample: a 138-minute wrong-cut track (119% of "
            "the 116-minute film) has its Wyzie ad lines stripped, yet still runs "
            "22 min past the film, so accept() rejects it before any cue is trusted "
            "or sent to translation."),
        "measurements": {
            "latency_ms": latency_ms,
            "alignment_error_s": None,
            "drift_scale": None,
            "cues_in": len(parsed),
            "cues_out": 0 if ok is False else len(stripped),
            "false_accepts": false_accepts,
            "estimated_cost_usd": 0.0,
            "gate_reason": note,
            "ads_removed": removed,
            "cues_after_ads": len(stripped),
            "ad_patterns_removed": ["wyzie", "free plan", "sub.wyzie.io"],
            "injected_ad_count": len(ad_lines),
        },
    }


def _fixture3_silence_hallucinations(workdir):
    rate = 16000
    seconds = 24.0
    expected_onset = 16.0
    samples = array.array("h")
    samples.extend(_near_silence(16.0, rate))
    samples.extend(_tone(6.0, rate))
    samples.extend(_near_silence(2.0, rate))
    wav_path = os.path.join(workdir, "rain-silence-24s.wav")
    _write_wav(wav_path, rate, samples)

    hallucinations = [
        {"start": 0.5, "end": 3.5, "src": "Thank you for watching", "conf": 0.95},
        {"start": 17.0, "end": 18.5, "src": "中文字幕志愿者", "conf": 0.92},
        {"start": 16.4, "end": 17.6, "src": "maybe someone is there", "conf": 0.22},
        {"start": 1.0, "end": 15.0, "src": "see you", "conf": 0.93},
    ]
    genuine = [
        {"start": 15.65, "end": 18.80, "src": "我们得在天亮前赶到河边", "conf": 0.93},
        {"start": 19.00, "end": 21.80, "src": "船已经靠岸了，大家快上船", "conf": 0.91},
    ]
    candidate_segments = hallucinations + genuine
    hallucination_srcs = [h["src"] for h in hallucinations]

    t0 = time.perf_counter()
    silences = captions.silence_intervals(wav_path)
    mostly_silent = captions.is_mostly_silent(silences, seconds)
    filtered = captions.filter_segments(candidate_segments, silences, lang="zh")
    snapped = captions.snap_to_onsets([dict(c) for c in filtered], wav_path)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    surviving_hallucinations = sum(
        1 for c in filtered if c.get("src") in set(hallucination_srcs))
    false_accepts = surviving_hallucinations
    snapped_start = round(float(snapped[0]["start"]), 3) if snapped else None
    alignment_error = (round(abs(snapped_start - expected_onset), 3)
                       if snapped_start is not None else None)
    onset_snap_ms = (round((snapped_start - 15.65) * 1000.0, 1)
                     if snapped_start is not None else None)
    passed = (false_accepts == 0 and len(snapped) == 2
              and alignment_error is not None and alignment_error <= 0.05
              and not mostly_silent)
    return {
        "fixture": "rain-silence-hallucination-negative",
        "title": "Silence, confidence, speech-rate and artifact gates reject four hallucinations",
        "provenance": ("rights-cleared synthetic 24 s 16 kHz mono WAV (stdlib wave) "
                       "with six deterministic candidate ASR segments; no "
                       "copyrighted media or network access"),
        "language_pair": "zh -> en",
        "category": "negative",
        "gate": "Gate 2 · Silence & Speech-Rate Hallucination Gate",
        "configuration": {
            "audio_seconds": 24,
            "sample_rate_hz": 16000,
            "expected_onset_s": 16.0,
            "candidate_segments": 6,
            "hallucination_segments": 4,
            "genuine_segments": 2,
            "silence_db": -45,
            "silence_min_dur_s": 4.0,
            "filter_language": "zh",
            "network_calls": 0,
            "api_cost_usd": 0.0,
        },
        "expected_outcome": "REJECT_HALLUCINATIONS",
        "observed_decision": ("REJECT_HALLUCINATIONS"
                              if false_accepts == 0 and len(snapped) == 2
                              else "HALLUCINATION_LEAK"),
        "passed": passed,
        "counterexample_note": (
            "Concrete Gate 2 counterexamples: \"Thank you for watching\" sits over "
            "16 s of silence; \"see you\" lasts 14 s at 0.5 chars/s; a 0.22-confidence "
            "line fails the confidence floor; and \"中文字幕志愿者\" hits the artifact "
            "list for Chinese. Only the two genuine speech cues survive and the "
            "0.35 s lead-in snaps to the 16.00 s tone onset."),
        "measurements": {
            "latency_ms": latency_ms,
            "alignment_error_s": alignment_error,
            "drift_scale": None,
            "cues_in": len(candidate_segments),
            "cues_out": len(snapped),
            "false_accepts": false_accepts,
            "estimated_cost_usd": 0.0,
            "silence_intervals_s": _silence_json(silences),
            "is_mostly_silent": bool(mostly_silent),
            "expected_onset_s": expected_onset,
            "snapped_start_s": snapped_start,
            "onset_snap_ms": onset_snap_ms,
            "surviving_srcs": [c["src"] for c in snapped],
            "hallucinations_dropped": len(hallucinations) - surviving_hallucinations,
        },
    }


class _KeepOpenBytesIO(io.BytesIO):
    """BytesIO whose close() is a no-op so handler cleanup leaves output readable."""

    def close(self):
        pass


class _MemorySocket:
    """Minimal socket stand-in for in-process BaseHTTPRequestHandler dispatch.

    Used only when a socket-denied offline sandbox blocks AllSubsHTTPServer.
    """

    def __init__(self, raw_request):
        self._in = io.BytesIO(raw_request)
        self._out = _KeepOpenBytesIO()

    def makefile(self, mode, *args, **kwargs):
        return self._in if "r" in mode else self._out

    def sendall(self, data):
        self._out.write(data)

    def close(self):
        pass


def _parse_raw_http_response(raw):
    head, _sep, body = raw.partition(b"\r\n\r\n")
    first_line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    match = re.match(r"^HTTP/[\d.]+\s+(\d+)", first_line)
    status = int(match.group(1)) if match else None
    payload = None
    if body:
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            payload = {"raw": body.decode("utf-8", "replace")[:200]}
    return status, payload


def _exercise_align_undo_endpoint(job, expected_original, workdir):
    """POST /api/jobs/{id}/align/undo against an ephemeral loopback server (or,
    when sockets are denied in an offline sandbox, the same raw HTTP/1.1 request
    through the real server.Handler in-process) with isolated temp HOME/token."""
    prev_job = server.JOBS.get(job.id)
    server.JOBS[job.id] = job
    httpd = None
    thread = None
    status = None
    payload = None
    error = None
    transport = None
    orig_home = os.environ.get("HOME")
    orig_token = os.environ.get("ALLSUBS_TOKEN")
    try:
        os.environ["HOME"] = workdir
        ephemeral_auth = secrets.token_hex(16)
        os.environ["ALLSUBS_TOKEN"] = ephemeral_auth
        server.AUTH_TOKEN = ephemeral_auth
        try:
            httpd = server.AllSubsHTTPServer(("127.0.0.1", 0), server.Handler)
        except (PermissionError, OSError):
            httpd = None
        if httpd is not None:
            transport = "loopback-http"
            port = httpd.server_address[1]
            thread = threading.Thread(
                target=httpd.serve_forever, kwargs={"poll_interval": 0.05},
                daemon=True)
            thread.start()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                body = b"{}"
                headers = {
                    "Authorization": "Bearer " + ephemeral_auth,
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                    "Host": "127.0.0.1:%d" % port,
                }
                conn.request("POST", "/api/jobs/%s/align/undo" % job.id,
                             body=body, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                try:
                    payload = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    payload = {"raw": raw.decode("utf-8", "replace")[:200]}
            finally:
                conn.close()
        else:
            transport = "in-process-memory-socket"
            raw_req = (
                "POST /api/jobs/%s/align/undo HTTP/1.1\r\n"
                "Host: 127.0.0.1:8765\r\n"
                "Authorization: Bearer %s\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: 2\r\n"
                "\r\n"
                "{}" % (job.id, ephemeral_auth)
            ).encode("utf-8")
            sock = _MemorySocket(raw_req)
            server.Handler(sock, ("127.0.0.1", 0), None)
            status, payload = _parse_raw_http_response(sock._out.getvalue())
    except Exception as exc:
        error = _sanitize_text(str(exc), (workdir,))
    finally:
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=2)
        if prev_job is None:
            server.JOBS.pop(job.id, None)
        else:
            server.JOBS[job.id] = prev_job
        if orig_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = orig_home
        if orig_token is None:
            os.environ.pop("ALLSUBS_TOKEN", None)
        else:
            os.environ["ALLSUBS_TOKEN"] = orig_token
    restored = [(c["start"], c["end"]) for c in job.cues]
    ok = (status == 200 and isinstance(payload, dict)
          and payload.get("ok") is True and payload.get("restored") is True
          and restored == expected_original
          and job._pre_align_cues is None)
    return {"ok": bool(ok), "status": status, "error": error,
            "payload": payload, "transport": transport}


def _fixture4_drift_sync(workdir):
    injected_offset = 1.80
    injected_scale = 1.0427
    window = 60.0
    jitter_pattern = [0.04, -0.05, 0.03, -0.02, 0.06]
    window_ts = [
        [120.0, 140.0, 160.0, 180.0, 200.0],
        [500.0, 520.0, 540.0, 560.0, 580.0],
        [900.0, 920.0, 940.0, 950.0, 960.0],
    ]
    en_lines = [
        "Wait for the signal at the northern gate",
        "The lantern burns beside the quiet river",
        "Bring the commander through the eastern courtyard",
        "Nobody speaks while the drums are sounding",
        "Count every soldier standing on the wall",
        "The messenger arrived before the morning bell",
        "Hide the map beneath the stone staircase",
        "Three horses wait beyond the wooden bridge",
        "The rain erased footprints along the road",
        "Open the heavy door without making noise",
        "Watch the tower until the candle dies",
        "The silver key belongs to the old keeper",
        "Cross the shallow water before daylight",
        "Remember the password whispered in the market",
        "The ferry leaves exactly at midnight",
    ]
    zh_lines = [
        "在北门等着信号", "灯笼在安静的河边亮着", "带指挥官穿过东院",
        "鼓声响起时谁都不要说话", "数清城墙上的每一名士兵", "信使在晨钟前赶到",
        "把地图藏在石阶下面", "三匹马在木桥那头等着", "雨水抹去了路上的脚印",
        "轻轻打开那扇沉重的门", "守着塔楼直到蜡烛熄灭", "银钥匙属于那位老看守",
        "天亮前蹚过浅水", "记住集市上低声说的暗号", "渡船午夜准时离岸",
    ]
    cues = []
    observations = []
    idx = 0
    for win_idx, times in enumerate(window_ts):
        for t in times:
            text = en_lines[idx]
            cues.append({"start": float(t), "end": float(t + 3.0),
                         "src": text, "dst": zh_lines[idx]})
            jitter = jitter_pattern[idx % len(jitter_pattern)]
            obs_t = round(t * injected_scale + injected_offset + jitter, 3)
            observations.append((obs_t, text, win_idx))
            idx += 1
    # Three repeated-phrase distractor observations of cue 0's line, all placed
    # farther from cue 0 than its genuine observation so strict one-to-one
    # matching cannot double-count them.
    real_obs0 = observations[0][0]
    distractor_times = set()
    for delta in (0.8, 1.6, 2.4):
        distractor_time = round(real_obs0 + delta, 3)
        distractor_times.add(distractor_time)
        observations.append((distractor_time, en_lines[0], 0))

    t0 = time.perf_counter()
    pairs = captions._match_pairs(observations, cues, window=window, min_sim=0.5)
    fit_input = [(c, o) for c, o, _w in pairs]
    offset, scale, mad = captions.fit_alignment(fit_input)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    unique_cues = len({c for c, _o in fit_input})
    windows_matched = len({w for _c, _o, w in pairs if w is not None})
    matched_distractors = sum(
        1 for _c, obs_t, _w in pairs
        if any(abs(obs_t - dt) < 1e-6 for dt in distractor_times))
    false_accepts = matched_distractors

    # Reversible restore through the REAL HTTP /align/undo endpoint.
    job = server.Job("benchalign1", "https://example.invalid/synthetic")
    job.add_cues([{"start": c["start"], "end": c["end"],
                   "src": c["src"], "dst": c["dst"]} for c in cues])
    original = [(c["start"], c["end"]) for c in job.cues]
    job._pre_align_cues = [(c["start"], c["end"]) for c in job.cues]
    with job.lock:
        for cue in job.cues:
            cue["start"] = max(0.0, cue["start"] * scale + offset)
            cue["end"] = max(0.0, cue["end"] * scale + offset)
        job.version += 1
    aligned = [(c["start"], c["end"]) for c in job.cues]
    undo = _exercise_align_undo_endpoint(job, original, workdir)
    restored_ok = bool(undo["ok"])
    aligned_vs_injected = 0.0
    aligned_vs_observed = 0.0
    for i, cue in enumerate(cues):
        expected_obs = cue["start"] * injected_scale + injected_offset
        aligned_vs_injected = max(aligned_vs_injected,
                                  abs(aligned[i][0] - expected_obs))
        aligned_vs_observed = max(aligned_vs_observed,
                                  abs(aligned[i][0] - observations[i][0]))

    passed = (len(pairs) == 15 and unique_cues == 15
              and windows_matched == 3
              and abs(offset - injected_offset) <= 0.15
              and abs(scale - injected_scale) <= 0.002
              and 0.0 < mad <= 0.15
              and false_accepts == 0 and restored_ok
              and len(observations) - len(pairs) == 3)
    return {
        "fixture": "pal-ntsc-drift-sync",
        "title": "PAL/NTSC 1.0427x drift + 1.80 s offset recovered one-to-one with jitter",
        "provenance": ("rights-cleared synthetic 15-cue English/Chinese alignment "
                       "fixture generated deterministically in-process; no "
                       "copyrighted media or network access"),
        "language_pair": "en / zh",
        "category": "drift",
        "gate": "Gate 4 · 1-to-1 Two-Parameter Drift Sync (t' = α·t + Δ)",
        "configuration": {
            "injected_offset_s": injected_offset,
            "injected_scale": injected_scale,
            "jitter_pattern_s": jitter_pattern,
            "jitter_max_abs_s": max(abs(v) for v in jitter_pattern),
            "window_s": window,
            "sample_windows": len(window_ts),
            "cue_count": 15,
            "duplicate_distractors": 3,
            "matching": "captions._match_pairs greedy one-to-one on Latin word shingles",
            "fit": "captions.fit_alignment Theil-Sen median slope + median offset",
            "undo": ("real HTTP POST /api/jobs/{id}/align/undo via ephemeral "
                     "127.0.0.1 server or in-process server.Handler memory-socket "
                     "fallback when sockets are denied; isolated temp token/HOME"),
            "network_calls": 0,
            "loopback_http_calls": 1,
            "api_cost_usd": 0.0,
        },
        "expected_outcome": "ALIGN_DRIFT",
        "observed_decision": "ALIGN_DRIFT" if passed else "ALIGN_ABSTAIN",
        "passed": passed,
        "counterexample_note": (
            "Concrete Gate 4 counterexample: a PAL/NTSC 1.0427x speed drift plus "
            "+1.80 s offset with bounded ±0.08 s observation jitter is recovered "
            "from 15 one-to-one recognisable cue matches across three sample "
            "windows while 3 repeated-phrase distractors are ignored; the real "
            "HTTP /align/undo endpoint restores exact pre-sync timestamps."),
        "measurements": {
            "latency_ms": latency_ms,
            "alignment_error_s": mad,
            "drift_scale": scale,
            "offset_s": offset,
            "cues_in": len(cues),
            "cues_out": len(pairs),
            "false_accepts": false_accepts,
            "estimated_cost_usd": 0.0,
            "pairs_matched": len(pairs),
            "unique_cues_matched": unique_cues,
            "windows_matched": windows_matched,
            "duplicate_distractors": len(observations) - len(pairs),
            "distractor_matches": matched_distractors,
            "observed_observations": len(observations),
            "offset_error_s": round(abs(offset - injected_offset), 3),
            "scale_error": round(abs(scale - injected_scale), 5),
            "undo_endpoint_http_status": undo["status"],
            "undo_endpoint_ok": bool(undo["ok"]),
            "undo_endpoint_error": undo["error"],
            "undo_endpoint_transport": undo["transport"],
            "roundtrip_restore_exact": bool(restored_ok),
            "aligned_vs_injected_max_error_s": round(aligned_vs_injected, 3),
            "aligned_vs_observed_max_error_s": round(aligned_vs_observed, 3),
        },
    }


def _ensure_dyld_shim(lib_path, shim_dir):
    """If a locally installed whisper-cli was linked against an older dylib
    SONAME that is now provided under a new major version, create a symlink
    with the expected name inside `shim_dir` (no system files are changed)."""
    directory = os.path.dirname(lib_path)
    basename = os.path.basename(lib_path)
    m = re.match(r"^(.*)\.(\d+)\.dylib$", basename)
    candidates = []
    if m and os.path.isdir(directory):
        stem = m.group(1)
        for name in (stem + ".1.dylib", stem + ".dylib"):
            candidate = os.path.join(directory, name)
            if os.path.exists(candidate):
                candidates.append(os.path.realpath(candidate))
        if not candidates:
            for name in sorted(os.listdir(directory)):
                if (name.startswith(stem + ".") and name.endswith(".dylib")
                        and name != basename):
                    candidates.append(os.path.realpath(os.path.join(directory, name)))
    if not candidates:
        return False
    os.makedirs(shim_dir, exist_ok=True)
    target = os.path.join(shim_dir, basename)
    if not os.path.lexists(target):
        try:
            os.symlink(candidates[0], target)
        except OSError:
            return False
    return True


def _transcribe_local_with_shim(wav_path, base, workdir):
    """Run the real local whisper-cli; if its dylib linkage is broken because
    the local ggml package moved SONAMEs, retry once/twice with a temp symlink
    shim in DYLD_LIBRARY_PATH. Returns (segs, lang, elapsed_ms, error, shim)."""
    shim_dir = os.path.join(workdir, "whisper-lib-shim")
    orig_dyld = os.environ.get("DYLD_LIBRARY_PATH")
    shim_used = False
    error = None
    segs = []
    detected_lang = None
    known_dirs = set()
    elapsed_ms = None
    try:
        for attempt in range(4):
            t0 = time.perf_counter()
            try:
                segs, detected_lang = captions.transcribe_chunk(
                    wav_path, base, language="en")
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                error = None
                break
            except Exception as exc:
                raw = str(exc)
                before = set(os.listdir(shim_dir)) if os.path.isdir(shim_dir) else set()
                missing = re.findall(r"Library not loaded:\s*(\S+)", raw)
                for lib_path in missing:
                    if _ensure_dyld_shim(lib_path, shim_dir):
                        known_dirs.add(os.path.dirname(lib_path))
                # captions.run keeps only the last 800 chars of stderr, which
                # can truncate "Library not loaded:" but leaves dyld's tried
                # paths (absolute or shim-relative). Shim every matching lib.
                for lib_path in re.findall(
                        r"(/[^'\s\"()]+?\.\d+\.dylib)", raw):
                    if _ensure_dyld_shim(lib_path, shim_dir):
                        known_dirs.add(os.path.dirname(lib_path))
                if known_dirs and ".dylib" in raw:
                    names = set(re.findall(
                        r"([A-Za-z0-9_.+-]+\.\d+\.dylib)", raw))
                    for directory in known_dirs:
                        for name in names:
                            _ensure_dyld_shim(os.path.join(directory, name), shim_dir)
                after = set(os.listdir(shim_dir)) if os.path.isdir(shim_dir) else set()
                created = bool(after - before)
                if created and attempt < 3:
                    shim_used = True
                    env_path = shim_dir
                    if orig_dyld:
                        env_path = shim_dir + os.pathsep + orig_dyld
                    os.environ["DYLD_LIBRARY_PATH"] = env_path
                    error = _sanitize_text(raw, (workdir,))
                    continue
                error = _sanitize_text(raw, (workdir,))
                segs, detected_lang = [], None
                break
    finally:
        if orig_dyld is None:
            os.environ.pop("DYLD_LIBRARY_PATH", None)
        else:
            os.environ["DYLD_LIBRARY_PATH"] = orig_dyld
    if error is None:
        return segs, detected_lang, elapsed_ms, None, shim_used
    return [], None, None, error, shim_used


def _simulate_cloud_402(wav_path):
    """Exercise the real cloud_asr 402 failover branch with no network."""
    orig_key = cloud_asr._key
    orig_post = captions._post_keepalive

    def fake_post(host, path, body, headers, timeout=180):
        return 402, {}, b'{"error":{"message":"Insufficient credits","code":402}}'

    error = ""
    try:
        cloud_asr._key = lambda: "benchmark-simulated-key"
        captions._post_keepalive = fake_post
        try:
            cloud_asr.transcribe_chunk(wav_path, "en", "en", timeout=30, retries=1)
        except RuntimeError as exc:
            error = _sanitize_text(str(exc), (os.path.dirname(wav_path),))
    except Exception as exc:  # pragma: no cover - defensive
        error = _sanitize_text("cloud 402 simulation failed: %s" % exc,
                               (os.path.dirname(wav_path),))
    finally:
        cloud_asr._key = orig_key
        captions._post_keepalive = orig_post
    return error


def _fixture5_fallback_asr(workdir, retrieve_latency_ms, live_asr_requested,
                           prereqs):
    prereq_keys = ("whisper_cli", "model", "say", "ffmpeg")
    live_available = all(bool(prereqs.get(k)) for k in prereq_keys)
    live_used = bool(live_asr_requested and live_available)
    unavailable_reason = None
    if live_asr_requested and not live_available:
        missing = [k for k in prereq_keys if not prereqs.get(k)]
        unavailable_reason = ", ".join("%s missing" % k for k in missing)

    rate = 16000
    clip_seconds = 12.0
    speech_text = ("The harbor bell struck three times before the ferry "
                   "crossed the river in the rain.")
    wav_path = os.path.join(workdir, "fallback-12s.wav")
    if live_used:
        aiff_path = os.path.join(workdir, "fallback-say.aiff")
        try:
            say_bin = shutil.which("say") or "say"
            proc = subprocess.run([say_bin, "-o", aiff_path, speech_text],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, timeout=60)
            if proc.returncode != 0:
                raise RuntimeError("say failed: %s" % (proc.stderr or "")[-200:])
            captions.run([
                captions.FFMPEG, "-y", "-v", "error", "-i", aiff_path,
                "-af", "adelay=500:all=1,apad", "-t", "12",
                "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav_path,
            ], timeout=120)
        except Exception as exc:
            live_used = False
            unavailable_reason = _sanitize_text(
                "live synthesis failed: %s" % exc, (workdir,))
    if not live_used:
        samples = array.array("h")
        samples.extend(_near_silence(0.6, rate))
        samples.extend(_tone(2.8, rate))
        samples.extend(_near_silence(0.4, rate))
        samples.extend(_tone(3.0, rate))
        samples.extend(_near_silence(5.0, rate))
        _write_wav(wav_path, rate, samples)

    if live_used:
        segs, detected_lang, asr_latency_ms, live_error, shim_used = \
            _transcribe_local_with_shim(
                wav_path, os.path.join(workdir, "whisper-clip"), workdir)
        clip_seconds = round(captions.duration_of(wav_path) or 12.0, 3)
        t1 = time.perf_counter()
        silences = captions.silence_intervals(wav_path)
        mostly_silent = captions.is_mostly_silent(silences, clip_seconds)
        cloud_error = _simulate_cloud_402(wav_path)
        candidate_count = len(segs)
        filtered = captions.filter_segments(segs, silences, lang="en")
        display = captions.split_display([dict(c) for c in filtered])
        snapped = captions.snap_to_onsets(display, wav_path)
        pipeline_latency_ms = round((time.perf_counter() - t1) * 1000.0, 1)
        false_accepts = _count_false_accepts(snapped, silences)
        asr_rtf = None
        if asr_latency_ms is not None and clip_seconds > 0:
            asr_rtf = round((asr_latency_ms / 1000.0) / clip_seconds, 4)
        transcript_excerpt = _sanitize_text(
            " ".join(c.get("src", "") for c in snapped)[:200])
        lowered_text = transcript_excerpt.lower()
        keyword_hits = sum(1 for word in
                           ("harbor", "bell", "three", "ferry", "river", "rain")
                           if word in lowered_text)
        live_ok = live_error is None
        passed = (live_ok and len(snapped) >= 1
                  and false_accepts == 0 and (asr_latency_ms or 0) > 0
                  and clip_seconds > 0 and "402" in cloud_error)
        config = {
            "clip_seconds": 12.0,
            "sample_rate_hz": 16000,
            "audio_source": "macOS say + ffmpeg 16 kHz mono WAV (12 s, 0.5 s lead-in)",
            "live_whisper_used": bool(live_ok),
            "live_asr_requested": bool(live_asr_requested),
            "live_asr_unavailable_reason": None,
            "offline_simulation": False,
            "whisper_model_basename": "ggml-large-v3-turbo.bin",
            "whisper_compat_shim": bool(shim_used),
            "cloud_failover": "simulated HTTP 402 (no network)",
            "network_calls": 0,
            "api_cost_usd": 0.0,
        }
        provenance = ("rights-cleared synthetic 12 s spoken English WAV synthesized "
                      "locally with macOS say + ffmpeg; transcription executed by "
                      "real local whisper-cli with no network access")
        measurements = {
            "latency_ms": asr_latency_ms if asr_latency_ms is not None else 0.0,
            "alignment_error_s": None,
            "drift_scale": None,
            "cues_in": candidate_count,
            "cues_out": len(snapped),
            "false_accepts": false_accepts,
            "estimated_cost_usd": 0.0,
            "live_whisper_used": bool(live_ok),
            "clip_seconds": clip_seconds,
            "asr_latency_ms": asr_latency_ms,
            "asr_rtf": asr_rtf,
            "retrieve_latency_ms_ref": retrieve_latency_ms,
            "pipeline_latency_ms": pipeline_latency_ms,
            "raw_segments": len(segs),
            "detected_lang": detected_lang,
            "transcript_excerpt": transcript_excerpt,
            "keyword_hits": keyword_hits,
            "silence_intervals_s": _silence_json(silences),
            "is_mostly_silent": bool(mostly_silent),
            "chunk_count": len(captions.plan_chunks(clip_seconds)),
            "cloud_402_simulated": True,
            "cloud_402_error": cloud_error,
            "whisper_compat_shim": bool(shim_used),
            "live_asr_error": live_error,
        }
        if live_error is not None:
            measurements["alignment_error_s"] = None
        return {
            "fixture": "en-retrieval-miss-asr",
            "title": "Retrieval miss: Cloud 402 failover to measured local Whisper",
            "provenance": provenance,
            "language_pair": "en -> en",
            "category": "fallback",
            "gate": "Gate 3 · Retrieval Miss → Local Whisper / Cloud 402 Failover",
            "configuration": config,
            "expected_outcome": "FALLBACK_ASR",
            "observed_decision": "FALLBACK_ASR" if passed else "ASR_FAILED",
            "passed": passed,
            "counterexample_note": (
                "Concrete Gate 3 counterexample: no existing English subtitle track "
                "is retrievable, and the cloud-ASR rung returns HTTP 402 "
                "(simulated, no network); the engine falls back to local Whisper "
                "on a 12 s spoken clip and reports measured latency and RTF."),
            "measurements": measurements,
        }

    # Offline deterministic path: full chunk-plan, silence check, real 402
    # failover branch (HTTP mocked), filter, split and onset snap over a
    # synthetic 12 s WAV. No ASR timing is claimed.
    t0 = time.perf_counter()
    plan = captions.plan_chunks(clip_seconds)
    silences = captions.silence_intervals(wav_path)
    mostly_silent = captions.is_mostly_silent(silences, clip_seconds)
    cloud_error = _simulate_cloud_402(wav_path)
    candidate_segments = [
        {"start": 0.55, "end": 3.35,
         "src": "The harbor bell struck three times before dawn", "conf": 0.95},
        {"start": 4.05, "end": 6.95,
         "src": "The ferry crossed the river in the rain", "conf": 0.92},
        {"start": 8.00, "end": 10.00,
         "src": "Thank you for watching", "conf": 0.90},
    ]
    filtered = captions.filter_segments(candidate_segments, silences, lang="en")
    display = captions.split_display([dict(c) for c in filtered])
    snapped = captions.snap_to_onsets(display, wav_path)
    pipeline_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    hallucination_srcs = ("Thank you for watching",)
    false_accepts = _count_false_accepts(snapped, silences, hallucination_srcs)
    expected_onset = 0.60
    snapped_start = round(float(snapped[0]["start"]), 3) if snapped else None
    alignment_error = (round(abs(snapped_start - expected_onset), 3)
                       if snapped_start is not None else None)
    onset_snap_ms = (round((snapped_start - 0.55) * 1000.0, 1)
                     if snapped_start is not None else None)
    cloud_ok = bool(cloud_error) and "402" in cloud_error
    plan_ok = plan == [(0, 0.0, clip_seconds)]
    passed = (plan_ok and bool(silences) and not mostly_silent and cloud_ok
              and len(snapped) == 2 and false_accepts == 0
              and alignment_error is not None and alignment_error <= 0.1)
    return {
        "fixture": "en-retrieval-miss-asr",
        "title": "Retrieval miss: offline-simulated 402 failover and local fallback pipeline",
        "provenance": ("rights-cleared synthetic 12 s 16 kHz mono WAV and three "
                       "deterministic candidate segments generated in-process; "
                       "cloud HTTP 402 failover simulated with no network"),
        "language_pair": "en -> en",
        "category": "fallback",
        "gate": "Gate 3 · Retrieval Miss → Local Whisper / Cloud 402 Failover",
        "configuration": {
            "clip_seconds": 12.0,
            "sample_rate_hz": 16000,
            "audio_source": "synthetic deterministic tones + near-silence (offline simulation)",
            "live_whisper_used": False,
            "live_asr_requested": bool(live_asr_requested),
            "live_asr_unavailable_reason": unavailable_reason,
            "offline_simulation": True,
            "cloud_failover": "simulated HTTP 402 (no network)",
            "network_calls": 0,
            "api_cost_usd": 0.0,
        },
        "expected_outcome": "FALLBACK_ASR",
        "observed_decision": (
            "FALLBACK_ASR" if passed else "FALLBACK_PIPELINE_FAILED"),
        "passed": passed,
        "counterexample_note": (
            "Concrete Gate 3 counterexample: with no retrievable subtitle track, "
            "the cloud ASR rung returns HTTP 402 (simulated against the real "
            "cloud_asr branch, no network) and the local fallback plans one 12 s "
            "chunk, drops the silence-backed hallucination, keeps both speech "
            "cues and snaps the first onset. Live Whisper timing is not claimed "
            "in offline mode; rerun with --live-asr for measured RTF."),
        "measurements": {
            "latency_ms": pipeline_latency_ms,
            "alignment_error_s": alignment_error,
            "drift_scale": None,
            "cues_in": len(candidate_segments),
            "cues_out": len(snapped),
            "false_accepts": false_accepts,
            "estimated_cost_usd": 0.0,
            "live_whisper_used": False,
            "clip_seconds": clip_seconds,
            "asr_latency_ms": None,
            "asr_rtf": None,
            "retrieve_latency_ms_ref": retrieve_latency_ms,
            "pipeline_latency_ms": pipeline_latency_ms,
            "chunk_count": len(plan),
            "chunk_plan": [[idx, start, length] for idx, start, length in plan],
            "silence_intervals_s": _silence_json(silences),
            "is_mostly_silent": bool(mostly_silent),
            "expected_onset_s": expected_onset,
            "snapped_start_s": snapped_start,
            "onset_snap_ms": onset_snap_ms,
            "surviving_srcs": [c["src"] for c in snapped],
            "cloud_402_simulated": True,
            "cloud_402_error": cloud_error,
        },
    }


# ---------------------------------------------------------------- report

def _build_report(tmpdir, live_asr):
    work = os.path.join(tmpdir, "fixtures")
    os.makedirs(work, exist_ok=True)
    prereqs = _live_asr_prerequisites()

    def subdir(name):
        path = os.path.join(work, name)
        os.makedirs(path, exist_ok=True)
        return path

    fx1 = _fixture1_clean_retrieve(subdir("zh-en-clean-retrieve"))
    fx2 = _fixture2_wrong_cut_overrun(subdir("wrong-cut-overrun-negative"))
    fx3 = _fixture3_silence_hallucinations(
        subdir("rain-silence-hallucination-negative"))
    fx4 = _fixture4_drift_sync(subdir("pal-ntsc-drift-sync"))
    fx5 = _fixture5_fallback_asr(
        subdir("en-retrieval-miss-asr"),
        fx1["measurements"]["latency_ms"], bool(live_asr), prereqs)
    fixtures = [fx1, fx2, fx3, fx4, fx5]

    negative_false_accepts = sum(
        int(f["measurements"]["false_accepts"] or 0)
        for f in fixtures if f["category"] == "negative")
    passed = sum(1 for f in fixtures if f["passed"])
    live_used = bool(fx5["configuration"].get("live_whisper_used"))
    asr_rtf = fx5["measurements"].get("asr_rtf") if live_used else None
    report = {
        "schema_version": SCHEMA_VERSION,
        "allsubs_version": captions.VERSION,
        "generated_at": _now_utc(),
        "mode": "measured-local-asr" if live_used else "deterministic-offline",
        "hardware": _hardware_info(),
        "methodology": (
            "All five fixtures are rights-cleared synthetic fixtures (not "
            "commercial feature films) generated deterministically in an isolated "
            "temporary directory; no copyrighted media, credentials, external "
            "network requests or paid APIs are used. Default offline mode "
            "executes the real engine functions for WebVTT parsing, ad "
            "stripping, coverage and silence/confidence gates, one-to-one "
            "alignment and the real /align/undo endpoint, and is reproducible "
            "deterministically; with --live-asr, fixture 5 synthesizes a 12 s "
            "spoken English clip via macOS say + ffmpeg and runs real local "
            "whisper.cpp, which depends on the installed whisper-cli + model and "
            "records whether a local whisper_compat_shim was used on this "
            "machine. retrieve_median_ms is an in-memory parse + coverage-gate "
            "measurement with zero network, and the single 12 s clip asr_rtf "
            "includes local model load, so neither is directly comparable or "
            "linearly extrapolable to a 2-hour network-bound film; hardware and "
            "versions are measured on this machine and all paths are sanitized "
            "from the JSON."),
        "summary": {
            "total_fixtures": len(fixtures),
            "passed": passed,
            "negative_fixtures_total": sum(
                1 for f in fixtures if f["category"] == "negative"),
            "negative_false_accepts": negative_false_accepts,
            "retrieve_median_ms": fx1["measurements"]["latency_ms"],
            "asr_rtf": asr_rtf,
        },
        "fixtures": fixtures,
        "failures_and_limits": [
            ("Same-length wrong-film tracks pass the coverage gate: a 116-minute "
             "subtitle track from a different film matches the runtime, so timing "
             "checks cannot prove film identity. Use the library/IMDb binding plus "
             "Check sync transcript review."),
            ("Cross-language Check sync intentionally abstains: alignment matches "
             "recognised speech against cue text, so translated subtitles in "
             "another language produce too few one-to-one pairs and the engine "
             "leaves timings untouched instead of guessing."),
            ("DRM-protected streaming media (Netflix, Prime Video, Disney+) is out "
             "of scope: the engine does not decrypt protected streams or caption "
             "feeds."),
            ("The browser overlay cannot attach to a bare <video> element in native "
             "fullscreen (container fullscreen only), so some player pages still "
             "need their own subtitle track."),
            ("All five fixtures are rights-cleared synthetic fixtures, not "
             "commercial feature films. The in-memory retrieve_median_ms (parse "
             "+ coverage gate, zero network) and the single 12 s clip asr_rtf "
             "(includes local model load) are not directly comparable or "
             "linearly extrapolable to a 2-hour network-bound film. Default "
             "offline results are reproducible; --live-asr depends on local "
             "whisper-cli + model and records whisper_compat_shim when a local "
             "dylib compatibility symlink was needed on this machine."),
        ],
    }
    return _sanitize_report(report)


def run_benchmark(live_asr=False):
    """Run all five fixtures in fresh temp directories and return the report."""
    with tempfile.TemporaryDirectory(prefix="allsubs-bench-") as tmpdir:
        with _isolated_engine_state(os.path.join(tmpdir, "state")):
            return _build_report(tmpdir, bool(live_asr))


def write_report(report, out_path):
    """Atomically write sanitized JSON to `out_path` (creating parents)."""
    out_path = os.path.abspath(out_path)
    parent = os.path.dirname(out_path)
    os.makedirs(parent, exist_ok=True)
    tmp_path = out_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(_sanitize_report(report), fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, out_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def validate_report(report):
    """Return a list of schema, invariant and sanitization violations."""
    violations = []
    if not isinstance(report, dict):
        return ["report must be a JSON object"]
    for key in ("schema_version", "allsubs_version", "generated_at", "mode",
                "hardware", "methodology", "summary", "fixtures",
                "failures_and_limits"):
        if key not in report:
            violations.append("missing top-level key: " + key)
    if report.get("schema_version") != SCHEMA_VERSION:
        violations.append("schema_version must be %r" % SCHEMA_VERSION)
    if report.get("allsubs_version") != captions.VERSION:
        violations.append("allsubs_version must match captions.VERSION")
    if not isinstance(report.get("generated_at"), str) or not re.match(
            ISO_UTC_RE, report["generated_at"]):
        violations.append("generated_at must be an ISO-8601 UTC timestamp")
    mode = report.get("mode")
    if mode not in ("deterministic-offline", "measured-local-asr"):
        violations.append("mode must be deterministic-offline or measured-local-asr")

    hw = report.get("hardware")
    if not isinstance(hw, dict) or set(hw.keys()) != set(REQUIRED_HARDWARE_KEYS):
        violations.append("hardware keys must be exactly %r" % (
            sorted(REQUIRED_HARDWARE_KEYS),))

    methodology = report.get("methodology")
    if not isinstance(methodology, str) or not methodology.strip():
        violations.append("methodology must be a non-empty string")

    fixtures = report.get("fixtures")
    passed_count = 0
    negative_count = 0
    negative_false_accepts = 0
    fixture5_live = None
    if not isinstance(fixtures, list) or len(fixtures) != 5:
        violations.append("fixtures must be a list of 5 entries")
        fixtures = fixtures if isinstance(fixtures, list) else []
    else:
        names = [f.get("fixture") if isinstance(f, dict) else None
                 for f in fixtures]
        if tuple(names) != EXPECTED_FIXTURE_NAMES:
            violations.append("fixture names/order do not match contract: %r" % (
                names,))
    for item in fixtures:
        if not isinstance(item, dict):
            violations.append("fixture entry is not an object")
            continue
        name = item.get("fixture")
        for key in REQUIRED_FIXTURE_KEYS:
            if key not in item:
                violations.append("%s: missing fixture key %s" % (name, key))
        if item.get("passed") is True:
            passed_count += 1
        else:
            violations.append("%s: passed is not true" % name)
        measurements = item.get("measurements")
        if isinstance(measurements, dict):
            for key in REQUIRED_MEASUREMENT_KEYS:
                if key not in measurements:
                    violations.append("%s: missing measurement %s" % (name, key))
            fa = measurements.get("false_accepts")
            if fa != 0:
                violations.append("%s: false_accepts=%r (must be 0)" % (name, fa))
        else:
            violations.append("%s: measurements must be an object" % name)
        if item.get("category") == "negative":
            negative_count += 1
            if isinstance(measurements, dict):
                negative_false_accepts += int(
                    measurements.get("false_accepts") or 0)
        if name == "en-retrieval-miss-asr":
            conf = item.get("configuration")
            if isinstance(conf, dict):
                fixture5_live = conf.get("live_whisper_used")

    summary = report.get("summary")
    if not isinstance(summary, dict):
        violations.append("summary must be an object")
    else:
        if summary.get("total_fixtures") != len(fixtures):
            violations.append("summary.total_fixtures mismatch")
        if summary.get("passed") != passed_count:
            violations.append("summary.passed mismatch")
        if summary.get("negative_fixtures_total") != negative_count:
            violations.append("summary.negative_fixtures_total mismatch")
        if summary.get("negative_false_accepts") != negative_false_accepts:
            violations.append("summary.negative_false_accepts mismatch")
        if summary.get("negative_false_accepts") != 0:
            violations.append("negative fixtures have false accepts")
        if mode == "deterministic-offline" and summary.get("asr_rtf") is not None:
            violations.append("offline report must not report measured asr_rtf")
        if mode == "measured-local-asr":
            if summary.get("asr_rtf") is None:
                violations.append("measured-local-asr report needs numeric asr_rtf")
            if fixture5_live is not True:
                violations.append("measured-local-asr requires fixture 5 live_whisper_used=true")
    if mode == "deterministic-offline" and fixture5_live is True:
        violations.append("fixture 5 claims live Whisper in offline mode")

    limits = report.get("failures_and_limits")
    if (not isinstance(limits, list) or len(limits) < 4
            or not all(isinstance(x, str) and x.strip() for x in limits)):
        violations.append("failures_and_limits must contain at least 4 non-empty strings")

    blob = json.dumps(report, ensure_ascii=False)
    patterns = (
        (r"/Users/", "personal path under /Users/"),
        (r"/home/", "personal path under /home/"),
        (r"/(?:private/)?var/folders/", "temporary absolute path"),
        (r"/(?:private/)?tmp/", "temporary absolute path"),
        (r"/opt/", "homebrew absolute path"),
        (r"sk-[A-Za-z0-9_-]{8,}", "API-key-shaped secret"),
        (r"Bearer\s+[A-Za-z0-9._-]{8,}", "Bearer token"),
    )
    for pattern, label in patterns:
        if re.search(pattern, blob):
            violations.append("sanitization: personal path or secret found: %s" % label)
    if REAL_HOME and REAL_HOME != os.sep and REAL_HOME in blob:
        violations.append("sanitization: real home directory leaked")
    return violations


def _print_summary(report, out_path=None):
    print("All Subs benchmark v%s · %s · mode=%s" % (
        report["allsubs_version"], report["generated_at"], report["mode"]))
    print("Hardware: %s %s · %s cores · %s GB RAM · python %s · %s · whisper-cli %s · model %s" % (
        report["hardware"]["os"], report["hardware"]["arch"],
        report["hardware"]["cpu_count"], report["hardware"]["ram_gb"],
        report["hardware"]["python"], report["hardware"]["ffmpeg"],
        report["hardware"]["whisper_cli"],
        "present" if report["hardware"]["whisper_model_present"] else "missing"))
    for item in report["fixtures"]:
        m = item["measurements"]
        print("  [%s] %-37s %-22s passed=%s latency=%sms false_accepts=%s" % (
            "PASS" if item["passed"] else "FAIL", item["fixture"],
            item["observed_decision"], item["passed"], m.get("latency_ms"),
            m.get("false_accepts")))
    summary = report["summary"]
    print("Summary: %d/%d fixtures passed · negative false_accepts=%d · "
          "retrieve_median_ms=%s · asr_rtf=%s" % (
              summary["passed"], summary["total_fixtures"],
              summary["negative_false_accepts"],
              summary["retrieve_median_ms"], summary["asr_rtf"]))
    if out_path:
        print("JSON written: " + os.path.abspath(out_path))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the reproducible All Subs synthetic benchmark.")
    parser.add_argument("--out", help="write sanitized JSON atomically to this path")
    parser.add_argument("--live-asr", action="store_true", dest="live_asr",
                        help="run real local whisper-cli on fixture 5 when installed")
    parser.add_argument("--check", action="store_true",
                        help="exit non-zero on any failed fixture, negative false accept or violation")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="print the benchmark JSON to stdout")
    args = parser.parse_args(argv)

    report = run_benchmark(live_asr=args.live_asr)
    violations = validate_report(report)
    failed_check = bool(args.check and violations)
    wrote_out = False
    if args.out and not failed_check:
        write_report(report, args.out)
        wrote_out = True
    if args.as_json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        _print_summary(report, args.out if wrote_out else None)
    if failed_check:
        for violation in violations:
            sys.stderr.write("benchmark check: %s\n" % violation)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
