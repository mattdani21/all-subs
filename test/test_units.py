"""Unit & integration tests for All Subs v0.5.0 engine, security boundary, and artefacts."""
import array
import contextlib
import gzip
import http.client
import inspect
import json
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import urllib.request
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import captions  # noqa: E402
import providers  # noqa: E402
import server  # noqa: E402


# ---------------------------------------------------------------- test helpers

@contextlib.contextmanager
def isolated_env():
    """Point config/jobs/cache/log at a throwaway directory and restore everything."""
    tmp = tempfile.mkdtemp(prefix="allsubs-test-")
    jobs_dir = os.path.join(tmp, "jobs")
    cache_dir = os.path.join(tmp, "cache")
    os.makedirs(jobs_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)
    saved = {
        "config_path": captions.CONFIG_PATH,
        "jobs_dir": captions.JOBS_DIR,
        "cache_dir": captions.CACHE_DIR,
        "log_path": server.LOG_PATH,
        "env": {k: os.environ.get(k) for k in
                ("DEEPSEEK_API_KEY", "WYZIE_API_KEY", "OPENROUTER_API_KEY")},
        "mtimes": dict(getattr(captions, "_ENV_MTIMES", {})),
        "jobs": dict(server.JOBS),
    }
    captions.CONFIG_PATH = os.path.join(tmp, "config.json")
    captions.JOBS_DIR = jobs_dir
    captions.CACHE_DIR = cache_dir
    server.LOG_PATH = os.path.join(tmp, "engine.log")
    if hasattr(captions, "_ENV_MTIMES"):
        captions._ENV_MTIMES.clear()
    try:
        yield tmp
    finally:
        captions.CONFIG_PATH = saved["config_path"]
        captions.JOBS_DIR = saved["jobs_dir"]
        captions.CACHE_DIR = saved["cache_dir"]
        server.LOG_PATH = saved["log_path"]
        if hasattr(captions, "_ENV_MTIMES"):
            captions._ENV_MTIMES.clear()
            captions._ENV_MTIMES.update(saved["mtimes"])
        for key, value in saved["env"].items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        server.JOBS.clear()
        server.JOBS.update(saved["jobs"])
        shutil.rmtree(tmp, ignore_errors=True)


@contextlib.contextmanager
def running_server():
    httpd = server.AllSubsHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever,
                              kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def http_call(port, method, path, body=None, headers=None, timeout=5):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=dict(headers or {}))
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
    finally:
        conn.close()


def auth_headers(extra=None):
    headers = {
        "Authorization": "Bearer " + server.AUTH_TOKEN,
        "Content-Type": "application/json",
    }
    if extra:
        headers.update(extra)
    return headers


def get_authed(port, path, extra=None):
    return http_call(port, "GET", path, headers=auth_headers(extra))


def post_json(port, path, payload=None, extra=None, ctype="application/json",
              authed=True):
    headers = {}
    if authed:
        headers["Authorization"] = "Bearer " + server.AUTH_TOKEN
    if ctype is not None:
        headers["Content-Type"] = ctype
    if extra:
        headers.update(extra)
    if payload is None:
        body = b""
    elif isinstance(payload, bytes):
        body = payload
    else:
        body = json.dumps(payload).encode("utf-8")
    return http_call(port, "POST", path, body=body, headers=headers)


def add_job(job_id, cues=None, title="Test Film", source="wyzie",
            status="done", **job_kwargs):
    job = server.Job(job_id, "https://example.com/video", "en", **job_kwargs)
    job.title = title
    job.status = status
    job.stage = "Captions ready" if status == "done" else status
    job.source = source
    job.lang = "zh"
    if cues:
        job.add_cues(cues)
    server.JOBS[job_id] = job
    return job


def fetch_sse(port, path, headers, timeout=3):
    """Read an SSE response until the first JSON status payload or EOF/timeout."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    chunks = []
    status = None
    ctype = ""
    try:
        conn.request("GET", path, headers=dict(headers))
        resp = conn.getresponse()
        status = resp.status
        ctype = resp.getheader("Content-Type") or ""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                chunk = resp.read1(4096)
            except (socket.timeout, TimeoutError, OSError):
                break
            except Exception:
                break
            if not chunk:
                break
            chunks.append(chunk.decode("utf-8", "replace"))
            body = "".join(chunks)
            if "event: status" in body:
                for line in body.splitlines():
                    if line.startswith("data:"):
                        try:
                            json.loads(line[5:].strip())
                            return status, ctype, body
                        except Exception:
                            pass
        return status, ctype, "".join(chunks)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def invoke_translate_helper(fn, job, cues, fake_llm):
    """Call server._translate_cues_for_job across reasonable signatures."""
    sig = inspect.signature(fn)
    args = []
    kwargs = {}
    assigned = 0
    for param in sig.parameters.values():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL,
                          inspect.Parameter.VAR_KEYWORD):
            continue
        name = param.name.lower()
        if "job" in name:
            value = job
        elif ("cue" in name or "line" in name or "item" in name
              or "segment" in name):
            value = cues
        elif "target" in name or name == "lang" or "language" in name:
            value = job.target
        elif "ctx" in name or "context" in name:
            value = {"title": job.title,
                     "glossary": getattr(job, "glossary", {})}
        elif "llm" in name or "translator" in name:
            value = fake_llm
        else:
            if param.default is not inspect.Parameter.empty:
                continue
            value = job if assigned == 0 else (cues if assigned == 1 else {})
        assigned += 1
        if param.kind == inspect.Parameter.POSITIONAL_ONLY:
            args.append(value)
        else:
            kwargs[param.name] = value
    return fn(*args, **kwargs)


# ---------------------------------------------------------------- unit tests

def test_pick_native_subs():
    meta = {"subtitles": {"zh-Hans": [], "en": []}}
    assert captions.pick_native_subs(meta, "en")[0] == "en"
    assert captions.pick_native_subs(meta, "zh")[0] == "zh-Hans"
    assert captions.pick_native_subs({"subtitles": {}}, "en") is None
    assert captions.pick_native_subs({"subtitles": {"fr": []}}, "en") is None


def test_parse_srt():
    srt = """1
00:00:01,000 --> 00:00:02,500
Hello <i>there</i>

2
00:00:03,000 --> 00:00:04,000
World
"""
    cues = captions.parse_srt(srt)
    assert len(cues) == 2
    assert cues[0]["src"] == "Hello there"
    assert cues[0]["start"] == 1.0 and cues[0]["end"] == 2.5


def test_parse_vtt_mmss_bom_and_settings():
    vtt = (
        "\ufeffWEBVTT - Demo\n\n"
        "NOTE this is a note\nsecond note line\n\n"
        "STYLE\n::cue { color: red; }\n\n"
        "00:01.000 --> 00:03.500 align:start position:10%\n"
        "Hello <i>there</i>\n\n"
        "00:00:04.000 --> 00:00:06.000\n"
        "World\n"
    )
    cues = captions.parse_vtt(vtt)
    assert len(cues) == 2, "expected 2 VTT cues, got %d: %r" % (len(cues), cues)
    assert abs(cues[0]["start"] - 1.0) < 1e-6
    assert abs(cues[0]["end"] - 3.5) < 1e-6
    assert cues[0]["src"] == "Hello there"
    assert abs(cues[1]["start"] - 4.0) < 1e-6
    assert abs(cues[1]["end"] - 6.0) < 1e-6
    assert cues[1]["src"] == "World"


def test_split_display_cjk():
    cues = captions.split_display([
        {"start": 0.0, "end": 6.0, "src": "这是一句很长很长的台词，需要被切分成两条字幕显示。另一句也在这里。"}
    ])
    assert len(cues) >= 2
    assert cues[0]["start"] == 0.0
    assert cues[-1]["end"] == 6.0
    assert all(c["end"] > c["start"] for c in cues)


def test_split_display_short_untouched():
    cues = captions.split_display([{"start": 0, "end": 2, "src": "Short line"}])
    assert len(cues) == 1


def test_filter_drops_repeats_and_artifacts():
    segs = [
        {"start": 0, "end": 30, "src": "中文字幕志愿者", "conf": 0.99},
        {"start": 30, "end": 60, "src": "中文字幕志愿者", "conf": 0.99},
        {"start": 60, "end": 90, "src": "中文字幕志愿者", "conf": 0.99},
        {"start": 100, "end": 103, "src": "小爱等你呢", "conf": 0.95},
    ]
    out = captions.filter_segments(segs, [], "zh")
    assert [c["src"] for c in out] == ["小爱等你呢"]


def test_filter_drops_low_confidence():
    segs = [{"start": 0, "end": 2, "src": "maybe", "conf": 0.2}]
    assert captions.filter_segments(segs, [], "en") == []


def test_filter_drops_silence_backed():
    segs = [{"start": 0, "end": 20, "src": "Thank you.", "conf": 0.95}]
    assert captions.filter_segments(segs, [(0.0, 19.0)], "en") == []


def test_to_vtt_and_to_srt_bilingual():
    cues = [
        {"start": 1.5, "end": 3.0, "src": "源文", "dst": "Target text"},
        {"start": 4.0, "end": 5.0, "src": "Only source"},
        {"start": 6.0, "end": 7.0, "src": "Same", "dst": "Same"},
    ]
    vtt = captions.to_vtt(cues).replace("\r\n", "\n")
    assert "00:00:01.500 --> 00:00:03.000" in vtt
    assert "Target text" in vtt
    assert "Only source" in vtt
    vtt_b = captions.to_vtt(cues, bilingual=True).replace("\r\n", "\n")
    assert "00:00:01.500 --> 00:00:03.000" in vtt_b
    assert "源文\nTarget text" in vtt_b, "VTT bilingual source+target missing"
    assert "Same\nSame" not in vtt_b, "identical src/dst should not duplicate"
    assert "Only source" in vtt_b

    srt = captions.to_srt(cues).replace("\r\n", "\n")
    assert "1\n00:00:01,500 --> 00:00:03,000" in srt, "SRT sequence/comma timestamp missing"
    assert "2\n00:00:04,000 --> 00:00:05,000" in srt
    assert "3\n00:00:06,000 --> 00:00:07,000" in srt
    assert "Target text" in srt
    srt_b = captions.to_srt(cues, bilingual=True).replace("\r\n", "\n")
    assert "1\n00:00:01,500 --> 00:00:03,000\n源文\nTarget text" in srt_b
    assert "2\n00:00:04,000 --> 00:00:05,000\nOnly source" in srt_b
    assert "3\n00:00:06,000 --> 00:00:07,000\nSame" in srt_b
    assert "Same\nSame" not in srt_b


def test_is_mostly_silent():
    assert captions.is_mostly_silent([(0.0, 295.0)], 300.0) is True
    assert captions.is_mostly_silent([(0.0, 100.0)], 300.0) is False
    assert captions.is_mostly_silent([], 300.0) is False


def test_plan_chunks_schedule_with_first_index():
    plan = captions.plan_chunks(500.0, chunk_seconds=300, start_at=120.0,
                                first_index=100, schedule=[180, 300])
    assert plan == [(100, 120.0, 180.0), (101, 300.0, 200.0)]


def test_latin_and_cjk_shingles_similarity():
    latin_sim = captions.text_sim("hello there my friend", "hello there my friend today")
    assert latin_sim > 0.8, "Latin word shingles should match despite extra word: %.3f" % latin_sim
    words = captions._shingles("hello there my friend")
    assert "hello" in words and "friend" in words, "Latin shingles must tokenize words: %r" % (words,)
    cjk_sim = captions.text_sim("等待信号行动", "等待信号出发")
    assert cjk_sim > 0.4, "CJK bigram similarity regressed: %.3f" % cjk_sim


def test_match_offset_one_to_one_and_wide_window():
    cues = [
        {"start": 100.0, "end": 102.0, "src": "Wait for the signal"},
        {"start": 110.0, "end": 112.0, "src": "Open the north gate now"},
        {"start": 120.0, "end": 122.0, "src": "Bring the commander here"},
    ]
    observations = [
        (114.0, "Wait for the signal"),
        (115.0, "Wait for the signal"),  # duplicate observation must not reuse cue 0
        (124.2, "Open the north gate now"),
        (134.1, "Bring the commander here"),
    ]
    diffs, count = captions._match_offset(observations, cues, window=30.0)
    assert count == 3, "expected strict one-to-one count=3, got %d" % count
    diffs.sort()
    assert abs(diffs[1] - 14.1) < 0.2


def test_fit_alignment_constant_and_pal_ntsc_drift():
    pairs = [(float(t), float(t) + 14.1) for t in range(10, 600, 50)]
    offset, scale, mad = captions.fit_alignment(pairs)
    assert abs(offset - 14.1) < 0.2, "constant offset expected ~14.1, got %r" % (offset,)
    assert abs(scale - 1.0) < 0.003, "constant shift scale expected 1.0, got %r" % (scale,)
    assert mad < 0.2, "constant shift MAD too large: %r" % (mad,)

    drift = [(float(t), float(t) * 1.0427 + 2.5) for t in range(100, 1000, 100)]
    offset2, scale2, mad2 = captions.fit_alignment(drift)
    assert abs(offset2 - 2.5) < 0.2, "drift offset expected ~2.5, got %r" % (offset2,)
    assert abs(scale2 - 1.0427) < 0.003, "PAL/NTSC scale expected ~1.0427, got %r" % (scale2,)
    assert mad2 < 0.2, "drift MAD too large: %r" % (mad2,)


def test_snap_to_onsets_fast_and_accurate():
    rate = 16000
    samples = array.array("h", [0] * (rate * 2))
    for i in range(int(0.60 * rate), int(1.50 * rate)):
        samples[i] = 12000 if (i % 16) < 8 else -12000
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(rate)
            fh.writeframes(samples.tobytes())
        cues = [{"start": 0.25, "end": 1.40, "src": "Hello"}]
        out = captions.snap_to_onsets(cues, path)
        assert 0.56 <= out[0]["start"] <= 0.64, "expected snap near 0.60s, got %s" % out[0]["start"]
    finally:
        os.remove(path)


def test_translate_cues_compact_prefix_cache_and_nonverbal():
    seen = []

    def fake_llm(system, user, max_tokens=4096):
        seen.append((system, user))
        raw = user.split("LINES:\n", 1)[1]
        mapping = json.loads(raw)
        assert isinstance(mapping, dict), "expected compact key->text JSON object"
        return {"t": {k: "EN:" + v for k, v in mapping.items()}}

    cues = [
        {"i": 0, "src": "♪"},
        {"i": 1, "src": "你好"},
        {"i": 2, "src": "世界"},
        {"i": 3, "src": "再见"},
        {"i": 4, "src": "谢谢"},
    ]
    ctx = {"title": "Shadow", "synopsis": "A decoy replaces a general.",
           "register": "formal period drama", "glossary": {"子虞": "Ziyu", "境州": "Jingzhou"}}
    out = captions.translate_cues(cues, "en", ctx, batch=2, llm=fake_llm, workers=2)
    assert out[0] == "♪"
    assert out[1] == "EN:你好" and out[4] == "EN:谢谢"
    assert len(seen) == 2
    assert seen[0][0] == seen[1][0]
    assert "FILM: Shadow" in seen[0][0]
    assert "REGISTER: formal period drama" in seen[0][0]
    assert "GLOSSARY:" in seen[0][0]
    assert "PREV (context only):" in seen[1][1]


def test_translate_cues_auto_halves_on_truncation():
    calls = []

    def flaky_llm(system, user, max_tokens=4096):
        mapping = json.loads(user.split("LINES:\n", 1)[1])
        calls.append(len(mapping))
        if len(mapping) > 10:
            raise ValueError("truncated json")
        return {"t": {k: "OK:" + v for k, v in mapping.items()}}

    cues = [{"i": i, "src": "Line %d" % i} for i in range(16)]
    out = captions.translate_cues(cues, "en", {}, batch=16, llm=flaky_llm)
    assert len(out) == 16
    assert calls[0] == 16 and 8 in calls


def test_providers_clean_title_and_accept_gate():
    assert providers.clean_title("Shadow.2018 - (CHINESE MOVIE HD)") == ("Shadow", 2018)
    ok, _ = providers.accept(
        [{"start": float(i * 100), "end": float(i * 100 + 2)} for i in range(1, 60)], 6200)
    assert ok is True
    bad, note = providers.accept(
        [{"start": float(i * 100), "end": float(i * 100 + 2)} for i in range(1, 80)], 6000)
    assert bad is False and "past the film" in note


def _vtt_timestamp(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d.%03d" % (h, m, s, ms)


def test_providers_imdb_id_override_skips_wikidata():
    lines = ["WEBVTT", ""]
    for i in range(60):
        start = 10.0 + i * 9.5
        lines.append("%s --> %s" % (_vtt_timestamp(start), _vtt_timestamp(start + 2.0)))
        lines.append("Line %d" % i)
        lines.append("")
    vtt_text = "\n".join(lines)

    wikidata_calls = []
    wyzie_calls = []

    def fail_wikidata(*args, **kwargs):
        wikidata_calls.append((args, kwargs))
        raise AssertionError("wikidata lookup must be skipped when imdb_id is given")

    def fake_wyzie(imdb_id, language="en", timeout=30, *args, **kwargs):
        wyzie_calls.append((imdb_id, language))
        return vtt_text

    orig_wikidata = providers.wikidata_imdb
    orig_wyzie = providers.wyzie_download
    had_search = hasattr(providers, "search_wikidata")
    orig_search = getattr(providers, "search_wikidata", None)
    assert callable(orig_search), "providers.search_wikidata must exist"
    providers.wikidata_imdb = fail_wikidata
    if had_search:
        providers.search_wikidata = fail_wikidata
    providers.wyzie_download = fake_wyzie
    try:
        result = providers.find("Shadow", 600.0, target="en", imdb_id="tt1234567")
    finally:
        providers.wikidata_imdb = orig_wikidata
        if had_search:
            providers.search_wikidata = orig_search
        providers.wyzie_download = orig_wyzie

    assert wikidata_calls == [], "imdb_id override must not call Wikidata: %r" % (wikidata_calls,)
    assert wyzie_calls and wyzie_calls[0][0] == "tt1234567", "Wyzie not queried with given IMDb id"
    assert result is not None, "expected a library result for valid IMDb override"
    assert result.get("imdb") == "tt1234567"
    assert len(result.get("cues") or []) == 60


def test_media_cache_lru_eviction():
    with isolated_env():
        media_dir = os.path.join(captions.CACHE_DIR, "media")
        os.makedirs(media_dir, exist_ok=True)
        now = time.time()
        one_mb = 1024 * 1024
        files = [
            ("a_oldest.m4a", now - 300),
            ("b_middle.m4a", now - 200),
            ("c_newest.m4a", now - 10),
        ]
        for name, mtime in files:
            path = os.path.join(media_dir, name)
            with open(path, "wb") as fh:
                fh.write(b"x" * one_mb)
            os.utime(path, (mtime, mtime))

        assert hasattr(captions, "evict_media_cache"), (
            "captions.evict_media_cache must exist for LRU media cache eviction")
        captions.evict_media_cache(max_mb=2.5)

        remaining = sorted(os.listdir(media_dir))
        assert "a_oldest.m4a" not in remaining, (
            "oldest media file should be evicted; remaining=%r" % (remaining,))
        assert "b_middle.m4a" in remaining and "c_newest.m4a" in remaining, (
            "newer media files should be kept; remaining=%r" % (remaining,))
        total = sum(os.path.getsize(os.path.join(media_dir, name))
                    for name in remaining if os.path.isfile(os.path.join(media_dir, name)))
        assert total <= int(2.5 * one_mb), (
            "cache still exceeds limit after eviction: %d bytes / %r" % (total, remaining))


def test_server_security_boundary_host_origin_auth_and_ctype():
    assert re.fullmatch(r"[0-9a-fA-F]{48}", server.AUTH_TOKEN or ""), (
        "server.AUTH_TOKEN must be 48 hex chars")
    assert re.fullmatch(r"[0-9a-fA-F]{48}", server.load_or_create_token() or "")

    with isolated_env(), running_server() as port:
        sentinel = "sk-sentinel-secret-key-do-not-leak-9f3a"
        os.environ["DEEPSEEK_API_KEY"] = sentinel
        job_id = "testjob999"
        add_job(job_id, title="<script>alert(1)</script>",
                cues=[{"start": 0.0, "end": 1.0, "src": "源", "dst": "target"}])

        # 1. /health is public and advertises capabilities without secrets.
        status, headers, raw = http_call(port, "GET", "/health")
        body_text = raw.decode("utf-8", "replace")
        assert status == 200, "public /health expected 200, got %d" % status
        health = json.loads(raw.decode())
        assert health.get("ok") is True
        assert health.get("version") == "0.5.0"
        assert health.get("auth_required") is True
        assert isinstance(health.get("capabilities"), dict)
        assert "jobs" in health
        assert sentinel not in body_text, "/health leaked DEEPSEEK_API_KEY"
        assert server.AUTH_TOKEN not in body_text, "/health leaked bearer token"

        # 2. /pair is public on loopback and serves the pairing token in HTML.
        status, headers, raw = http_call(port, "GET", "/pair")
        pair_body = raw.decode("utf-8", "replace")
        assert status == 200, "/pair expected 200, got %d" % status
        assert "text/html" in headers.get("content-type", "").lower()
        assert server.AUTH_TOKEN in pair_body, "/pair must contain AUTH_TOKEN"

        # 3. /jobs escapes titles (no XSS) and leaks no API key.
        status, headers, raw = get_authed(port, "/jobs")
        jobs_body = raw.decode("utf-8", "replace")
        assert status == 200
        assert "<script>alert(1)</script>" not in jobs_body
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in jobs_body
        assert sentinel not in jobs_body, "/jobs leaked DEEPSEEK_API_KEY"

        # 4. Foreign Host -> 403.
        status, headers, raw = get_authed(port, "/api/jobs",
                                          {"Host": "evil.example:8765"})
        assert status == 403, "foreign Host expected 403, got %d" % status
        assert headers.get("access-control-allow-origin") != "*"

        # 5. Foreign Origin -> 403.
        status, headers, raw = get_authed(port, "/api/jobs",
                                          {"Origin": "https://evil.example"})
        assert status == 403, "foreign Origin expected 403, got %d" % status
        assert headers.get("access-control-allow-origin") != "*"

        # 6. Valid extension Origin is echoed exactly (never "*").
        ext_origin = "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        status, headers, raw = get_authed(port, "/api/jobs", {"Origin": ext_origin})
        assert status == 200, "valid extension Origin expected 200, got %d" % status
        assert headers.get("access-control-allow-origin") == ext_origin
        assert headers.get("access-control-allow-origin") != "*"

        # 7. Missing/wrong/unsupported Bearer auth -> 401 on protected endpoints.
        wrong_token = "0" * 48 if server.AUTH_TOKEN != "0" * 48 else "1" * 48
        protected = [
            ("GET", "/api/jobs"),
            ("GET", "/api/config"),
            ("GET", "/api/jobs/%s/cues" % job_id),
            ("GET", "/api/providers/search?title=Shadow"),
        ]
        for method, path in protected:
            status, _, _ = http_call(port, method, path)
            assert status == 401, "missing auth on %s expected 401, got %d" % (path, status)
            status, _, _ = http_call(port, method, path,
                                     headers={"Authorization": "Bearer " + wrong_token,
                                              "Content-Type": "application/json"})
            assert status == 401, "wrong Bearer on %s expected 401, got %d" % (path, status)
            status, _, _ = http_call(port, method, path,
                                     headers={"Authorization": "Bearer short-bad",
                                              "Content-Type": "application/json"})
            assert status == 401, "short Bearer on %s expected 401, got %d" % (path, status)
            status, _, _ = http_call(port, method, path,
                                     headers={"Authorization": "Basic dXNlcjpwYXNz",
                                              "Content-Type": "application/json"})
            assert status == 401, "non-Bearer auth on %s expected 401, got %d" % (path, status)

        # 8. Non-JSON Content-Type on authenticated POST -> 415.
        body = json.dumps({"url": "https://example.com/ctype-never"}).encode()
        status, _, _ = http_call(
            port, "POST", "/api/jobs", body=body,
            headers={"Authorization": "Bearer " + server.AUTH_TOKEN,
                     "Content-Type": "text/plain"})
        assert status == 415, "text/plain POST expected 415, got %d" % status

        # 9. Oversized POST -> 413.
        status, _, _ = http_call(
            port, "POST", "/api/jobs", body=b"{}",
            headers={"Authorization": "Bearer " + server.AUTH_TOKEN,
                     "Content-Type": "application/json",
                     "Content-Length": str(server.MAX_POST_BYTES + 10)})
        assert status == 413, "oversized POST expected 413, got %d" % status

        # 10. OPTIONS preflight -> 204 with echoed extension origin.
        status, headers, _ = http_call(
            port, "OPTIONS", "/api/jobs",
            headers={"Origin": ext_origin,
                     "Access-Control-Request-Method": "POST",
                     "Access-Control-Request-Headers": "authorization, content-type"})
        assert status == 204, "OPTIONS expected 204, got %d" % status
        assert headers.get("access-control-allow-origin") == ext_origin
        assert headers.get("access-control-allow-origin") != "*"


def test_server_authenticated_cues_gzip_vtt_srt_and_sse():
    with isolated_env(), running_server() as port:
        cues = [{"start": 1.0 + i, "end": 2.0 + i,
                 "src": "源%d" % i, "dst": "dst %d" % i} for i in range(100)]
        job_id = "authjob1"
        add_job(job_id, cues=cues)

        # GET /api/jobs -> 200 {"jobs": [...]}
        status, _, raw = get_authed(port, "/api/jobs")
        assert status == 200
        data = json.loads(raw.decode())
        assert isinstance(data.get("jobs"), list)
        assert any(isinstance(j, dict) and j.get("id") == job_id for j in data["jobs"])

        # Gzipped paginated cues.
        status, headers, raw = get_authed(
            port, "/api/jobs/%s/cues?from=0" % job_id, {"Accept-Encoding": "gzip"})
        assert status == 200, "cues expected 200, got %d" % status
        assert (headers.get("content-encoding") or "").lower() == "gzip"
        payload = json.loads(gzip.decompress(raw).decode())
        assert payload.get("total") == 100 and len(payload.get("cues", [])) == 100
        first = payload["cues"][0]
        assert first.get("x") == "源0" and first.get("t") == "dst 0"

        # Invalid pagination -> 400 (not 500).
        status, _, _ = get_authed(port, "/api/jobs/%s/cues?from=nope" % job_id)
        assert status == 400, "invalid pagination expected 400, got %d" % status

        # Bilingual VTT and SRT exports.
        status, _, raw = get_authed(port, "/api/jobs/%s.vtt?bilingual=1" % job_id)
        assert status == 200
        vtt_body = raw.decode("utf-8", "replace").replace("\r\n", "\n")
        assert "WEBVTT" in vtt_body
        assert "00:00:01.000 --> 00:00:02.000" in vtt_body
        assert re.search(r"源0\s*\n\s*dst 0", vtt_body), "VTT bilingual lines missing/out of order"

        status, _, raw = get_authed(port, "/api/jobs/%s.srt?bilingual=1" % job_id)
        assert status == 200
        srt_body = raw.decode("utf-8", "replace").replace("\r\n", "\n")
        assert "1\n00:00:01,000 --> 00:00:02,000\n源0\ndst 0" in srt_body, (
            "SRT bilingual block/timestamp missing")

        # SSE live status stream on a completed job.
        status, ctype, sse_body = fetch_sse(
            port, "/api/jobs/%s/events" % job_id,
            auth_headers({"Accept": "text/event-stream"}))
        assert status == 200, "events expected 200, got %d" % status
        assert "text/event-stream" in ctype.lower(), "events content-type: %r" % (ctype,)
        assert "event: status" in sse_body, "SSE missing event: status: %r" % (sse_body[:300],)
        payloads = []
        for line in sse_body.splitlines():
            if line.startswith("data:"):
                try:
                    payloads.append(json.loads(line[5:].strip()))
                except Exception:
                    pass
        assert any(isinstance(item, dict) for item in payloads), (
            "SSE event missing JSON payload: %r" % (sse_body[:300],))


def test_server_import_srt_vtt_and_empty_rejection():
    with isolated_env(), running_server() as port:
        vtt_job = add_job("importjob1", status="queued", source=None)
        srt_job = add_job("importjob2", status="queued", source=None)

        vtt_text = "WEBVTT\n\n00:01.000 --> 00:03.000\nImported line\n"
        status, _, raw = post_json(
            port, "/api/jobs/importjob1/import",
            {"text": vtt_text, "format": "vtt", "filename": "test.vtt", "translate": False})
        assert status == 200, "VTT import expected 200, got %d: %r" % (status, raw[:200])
        data = json.loads(raw.decode())
        assert data.get("status") == "done"
        assert data.get("source") == "imported"
        assert data.get("count") == 1
        assert len(vtt_job.cues) == 1
        assert vtt_job.cues[0].get("src") == "Imported line"
        assert abs(vtt_job.cues[0]["start"] - 1.0) < 1e-3
        assert abs(vtt_job.cues[0]["end"] - 3.0) < 1e-3

        srt_text = "1\n00:00:01,000 --> 00:00:03,000\nSRT imported line\n"
        status, _, raw = post_json(
            port, "/api/jobs/importjob2/import",
            {"text": srt_text, "format": "srt", "filename": "test.srt", "translate": False})
        assert status == 200, "SRT import expected 200, got %d: %r" % (status, raw[:200])
        data2 = json.loads(raw.decode())
        assert data2.get("status") == "done"
        assert data2.get("source") == "imported"
        assert data2.get("count") == 1
        assert srt_job.cues[0].get("src") == "SRT imported line"

        status, _, _ = post_json(
            port, "/api/jobs/importjob1/import",
            {"text": "", "format": "vtt", "filename": "empty.vtt", "translate": False})
        assert status == 400, "empty import expected 400, got %d" % status
        status, _, _ = post_json(
            port, "/api/jobs/importjob1/import",
            {"text": "not a subtitle file at all", "format": "vtt",
             "filename": "bad.vtt", "translate": False})
        assert status == 400, "invalid import expected 400, got %d" % status


def test_server_align_undo_and_conflict():
    with isolated_env(), running_server() as port:
        job_id = "undojob1"
        job = add_job(job_id, cues=[
            {"start": 10.0, "end": 12.0, "src": "first", "dst": "FIRST"},
            {"start": 20.0, "end": 22.5, "src": "second", "dst": "SECOND"},
        ])
        job._pre_align_cues = None

        status, _, _ = post_json(port, "/api/jobs/%s/align/undo" % job_id, {})
        assert status == 409, "undo with no saved cues expected 409, got %d" % status

        original = [(c["start"], c["end"]) for c in job.cues]
        job._pre_align_cues = [dict(c) for c in job.cues]
        with job.lock:
            for cue in job.cues:
                cue["start"] = round(cue["start"] + 5.0, 3)
                cue["end"] = round(cue["end"] + 5.0, 3)
            job.version += 1

        status, _, raw = post_json(port, "/api/jobs/%s/align/undo" % job_id, {})
        assert status == 200, "undo expected 200, got %d: %r" % (status, raw[:200])
        data = json.loads(raw.decode())
        assert data.get("ok") is True
        assert data.get("restored") is True
        with job.lock:
            restored = [(c["start"], c["end"]) for c in job.cues]
        assert restored == original, "undo did not restore exact timestamps: %r != %r" % (
            restored, original)


def test_server_cancel_sets_event_and_status():
    with isolated_env(), running_server() as port:
        job_id = "canceljob1"
        job = add_job(job_id, status="asr", source=None)
        job.status = "asr"
        job.stage = "Transcribing"
        assert hasattr(job, "cancel_event"), "Job must expose cancel_event"
        assert not job.cancel_event.is_set()

        status, _, raw = post_json(port, "/api/jobs/%s/cancel" % job_id, {})
        assert status == 200, "cancel expected 200, got %d" % status
        data = json.loads(raw.decode())
        assert data.get("ok") is True
        assert job.status == "cancelled"
        assert job.cancel_event.is_set() is True


def test_cache_key_isolates_mode_limit_force_and_imdb():
    with isolated_env():
        orig_run_job = server.run_job
        server.run_job = lambda job: None
        try:
            base_url = "https://example.com/key-isolation-%d" % time.time_ns()

            def create(**kwargs):
                job, _created = server.get_or_create(
                    base_url, "en",
                    mode=kwargs.pop("mode", "fast"),
                    limit=kwargs.pop("limit", None),
                    **kwargs)
                return job.id

            same_a = create(mode="fast", limit=None)
            same_b = create(mode="fast", limit=None)
            assert same_a == same_b, "identical request should reuse the same job key"

            assert create(mode="fast", limit=60) != create(mode="fast", limit=None), (
                "limit must be part of the cache key")
            assert create(mode="fast", limit=None) != create(mode="deep", limit=None), (
                "mode must be part of the cache key")
            assert create(mode="fast", limit=None, force=False) != \
                create(mode="fast", limit=None, force=True), (
                    "force must be part of the cache key")
            assert create(mode="fast", limit=None, imdb_id="tt1111111") != \
                create(mode="fast", limit=None, imdb_id="tt2222222"), (
                    "imdb_id override must be part of the cache key")
        finally:
            server.run_job = orig_run_job


def test_worker_exception_does_not_deadlock_pipeline():
    with isolated_env():
        originals = {}
        patches = {}

        def patch(name, fn):
            originals[name] = getattr(captions, name)
            patches[name] = fn
            setattr(captions, name, fn)

        def fail_range(*args, **kwargs):
            raise RuntimeError("section fetch unavailable")

        def fake_download_audio(url, workdir, key=None, cookies=False, *args, **kwargs):
            path = os.path.join(workdir, "fake_audio.wav")
            with open(path, "wb") as fh:
                fh.write(b"RIFF")
            return path

        def fake_cut_chunk(src, workdir, idx, start, length, *args, **kwargs):
            path = os.path.join(workdir, "fake_chunk_%03d.wav" % idx)
            with open(path, "wb") as fh:
                fh.write(b"RIFF")
            return path

        def fake_transcribe(path, base, language="auto", *args, **kwargs):
            return ([{"start": 0.0, "end": 1.5, "src": "测试字幕", "conf": 0.99}], "zh")

        def fake_translate(*args, **kwargs):
            raise captions.AuthError("bad key")

        patch("download_audio_range", fail_range)
        patch("download_audio", fake_download_audio)
        patch("duration_of", lambda *a, **kw: 900.0)
        patch("detect_language", lambda *a, **kw: ("zh", 0.99))
        patch("cut_chunk", fake_cut_chunk)
        patch("silence_intervals", lambda wav, *a, **kw: [])
        patch("transcribe_chunk", fake_transcribe)
        patch("snap_to_onsets", lambda cues, wav, *a, **kw: cues)
        patch("translate_cues", fake_translate)

        try:
            job = server.Job("deadlockjob1", "https://example.com/video", "en",
                             translator="cloud", duration_hint=900)
            job.title = "Deadlock Test"
            workdir = os.path.join(captions.JOBS_DIR, job.id + "_work")
            os.makedirs(workdir, exist_ok=True)
            result = {}

            def run():
                try:
                    server._run_asr_pipeline(job, workdir)
                    result["ok"] = True
                except BaseException as exc:
                    result["exc"] = exc

            worker = threading.Thread(target=run, daemon=True)
            started = time.time()
            worker.start()
            worker.join(5.0)
            elapsed = time.time() - started
            assert not worker.is_alive(), (
                "_run_asr_pipeline deadlocked (>%.1fs) after translate_cues raised AuthError" % elapsed)
            assert elapsed < 5.0, "pipeline took %.2fs" % elapsed
            exc = result.get("exc")
            assert isinstance(exc, captions.AuthError), (
                "expected AuthError to propagate, got %r (result=%r)" % (exc, result))
        finally:
            for name, fn in originals.items():
                setattr(captions, name, fn)


def test_offline_mode_forbids_outbound_network():
    with isolated_env():
        calls = []

        def forbid(*args, **kwargs):
            calls.append(("urlopen", args, kwargs))
            raise AssertionError("outbound network forbidden")

        class ForbiddenHTTPSConnection(http.client.HTTPSConnection):
            def __init__(self, *args, **kwargs):
                calls.append(("HTTPSConnection", args, kwargs))
                raise AssertionError("outbound network forbidden")

        class FakeLocalTranslator:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def chat_json(self, system, user, max_tokens=4096, temperature=0.2):
                if "LINES:\n" in user:
                    raw = user.split("LINES:\n", 1)[1]
                    try:
                        lines = json.loads(raw)
                    except ValueError:
                        lines = {}
                    return {"t": {k: "LOCAL:" + str(v) for k, v in lines.items()}}
                return {"synopsis": "", "glossary": {}, "register": ""}

        import local_llm

        orig_urlopen = urllib.request.urlopen
        orig_https = http.client.HTTPSConnection
        orig_local = {name: getattr(local_llm, name, None)
                      for name in ("LocalTranslator", "available", "model_path")}
        had_server_lt = hasattr(server, "LocalTranslator")
        orig_server_lt = getattr(server, "LocalTranslator", None)

        job = server.Job("offlinejob1", "https://example.com/video", "en",
                         translator="local")
        job.title = "Offline Test"
        job.target = "en"
        job.lang = "zh"
        job.status = "asr"
        job.add_cues([{"start": 0.0, "end": 2.0, "src": "你好", "dst": ""}])
        cues = [dict(c) for c in job.cues]
        fake = FakeLocalTranslator()

        try:
            urllib.request.urlopen = forbid
            http.client.HTTPSConnection = ForbiddenHTTPSConnection
            local_llm.LocalTranslator = FakeLocalTranslator
            local_llm.available = lambda: True
            local_llm.model_path = lambda: "/tmp/fake-local-model.gguf"
            if had_server_lt:
                server.LocalTranslator = FakeLocalTranslator

            try:
                invoke_translate_helper(
                    server._translate_cues_for_job, job, cues, fake.chat_json)
            except AssertionError:
                raise
            except Exception as exc:
                message = str(exc).lower()
                assert "network" not in message and "deepseek" not in message, (
                    "local/offline mode fell through to cloud path: %r" % (exc,))
        finally:
            urllib.request.urlopen = orig_urlopen
            http.client.HTTPSConnection = orig_https
            for name, value in orig_local.items():
                if value is not None:
                    setattr(local_llm, name, value)
                elif hasattr(local_llm, name):
                    delattr(local_llm, name)
            if had_server_lt:
                server.LocalTranslator = orig_server_lt

        assert calls == [], "offline local mode attempted outbound network: %r" % (calls,)


def test_server_config_post_with_temp_path():
    real_cfg = os.path.join(os.path.expanduser("~"), ".allsubs", "config.json")
    real_before = None
    if os.path.exists(real_cfg):
        with open(real_cfg, "rb") as fh:
            real_before = (os.path.getmtime(real_cfg), fh.read())

    with isolated_env(), running_server() as port:
        assert captions.CONFIG_PATH != real_cfg, "CONFIG_PATH must be isolated to temp dir"
        status, _, raw = post_json(port, "/api/config", {
            "deepseek_api_key": "sk-test-deepseek-1234",
            "wyzie_api_key": "wyzie-test-key-1234",
        })
        assert status == 200, "config save expected 200, got %d: %r" % (status, raw[:200])
        assert os.path.isfile(captions.CONFIG_PATH), "config was not written to temp path"
        with open(captions.CONFIG_PATH) as fh:
            saved_cfg = json.load(fh)
        assert saved_cfg.get("deepseek_api_key") == "sk-test-deepseek-1234"
        assert saved_cfg.get("wyzie_api_key") == "wyzie-test-key-1234"

        status, _, raw = post_json(port, "/api/config", {"clear": True})
        assert status == 200, "config clear expected 200, got %d: %r" % (status, raw[:200])

    real_after = None
    if os.path.exists(real_cfg):
        with open(real_cfg, "rb") as fh:
            real_after = (os.path.getmtime(real_cfg), fh.read())
    assert real_after == real_before, "test touched the real ~/.allsubs/config.json!"


def test_extension_manifest_and_icons():
    manifest_path = os.path.join(ROOT, "extension", "manifest.json")
    with open(manifest_path) as fh:
        manifest = json.load(fh)
    assert manifest["manifest_version"] == 3
    assert manifest["version"] == "0.5.0"
    assert manifest["version"] == captions.VERSION == server.VERSION
    assert isinstance(manifest.get("description"), str)
    assert 0 < len(manifest["description"]) <= 132
    icons = manifest.get("icons") or {}
    assert set(icons.keys()) >= {"16", "32", "48", "128"}
    for size_str, rel in icons.items():
        path = os.path.join(ROOT, "extension", rel)
        assert os.path.isfile(path), "missing icon " + path
        with open(path, "rb") as fh:
            head = fh.read(24)
        assert head[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", head[16:24])
        assert (width, height) == (int(size_str), int(size_str))
    commands = manifest.get("commands") or {}
    assert "toggle-panel" in commands, "manifest missing toggle-panel command"
    assert "toggle-captions" in commands, "manifest missing toggle-captions command"


def test_cws_store_assets_if_present():
    store_dir = os.path.join(ROOT, "docs", "store")
    if not os.path.isdir(store_dir):
        return
    expected = {
        "screenshot-1-overlay-1280x800.png": (1280, 800),
        "screenshot-2-transcript-1280x800.png": (1280, 800),
        "screenshot-3-settings-1280x800.png": (1280, 800),
        "promo-small-440x280.png": (440, 280),
        "promo-marquee-1400x560.png": (1400, 560),
    }
    for filename, dims in expected.items():
        path = os.path.join(store_dir, filename)
        assert os.path.isfile(path), "missing CWS store asset " + filename
        with open(path, "rb") as fh:
            head = fh.read(24)
        assert head[:8] == b"\x89PNG\r\n\x1a\n"
        width, height = struct.unpack(">II", head[16:24])
        assert (width, height) == dims, "%s: got %dx%d, want %dx%d" % (
            filename, width, height, dims[0], dims[1])


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok   ", name)
            except AssertionError as exc:
                failures += 1
                print("FAIL ", name, exc)
            except Exception as exc:
                failures += 1
                print("ERR  ", name, repr(exc))
    sys.exit(1 if failures else 0)
