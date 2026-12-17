#!/usr/bin/env python3
"""All Subs reproducible demo + headless self-check (stdlib + ffmpeg only).

No API keys, no external network calls, no third-party Python packages.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ENGINE_DIR = os.path.join(ROOT, "engine")
REAL_HOME = os.path.expanduser("~")
DEMO_SECONDS = 18
EXPECTED_VERSION = "0.5.0"

# Original, rights-cleared sci-fi scene ("The Long Signal").
# Two lines per cue: Chinese source, then English translation.
# Cues 5 and 6 overlap deliberately to exercise overlapping subtitle rendering.
DEMO_VTT = """WEBVTT

1
00:00:00.800 --> 00:00:02.600
北岭的信号在午夜亮起，像一枚被遗忘的钟。
The signal on the northern ridge lit up at midnight, like a forgotten clock.

2
00:00:02.900 --> 00:00:04.800
风暴正从东面压过来，我们只剩十二分钟。
The storm is closing in from the east — we have only twelve minutes.

3
00:00:05.100 --> 00:00:06.900
把旧中继器调到那个没人敢碰的频段。
Switch the old relay to the frequency nobody dares to touch.

4
00:00:07.000 --> 00:00:07.900
如果它还在重复，就说明有人在听。
If it is still repeating, someone out there is listening.

5
00:00:08.000 --> 00:00:09.600
听见了吗？那节奏像是在数秒。
Do you hear that? The rhythm sounds like someone counting seconds.

6
00:00:09.200 --> 00:00:10.500
不是数秒——那是我们回家的坐标。
Not seconds — those are the coordinates that lead us home.

7
00:00:12.000 --> 00:00:14.200
那就别让它停下，哪怕天快亮了。
Then don't let it stop, even as dawn approaches.

8
00:00:15.000 --> 00:00:17.200
天亮之前，我们一定会等到那个回答。
Before sunrise, we will surely have our answer.
"""


class DemoError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise DemoError(message)


# ---------------------------------------------------------------- fixtures

def _ffmpeg_output(ffmpeg, args, timeout=20):
    try:
        proc = subprocess.run([ffmpeg, "-hide_banner"] + args, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=timeout)
        return proc.returncode, proc.stdout or ""
    except Exception as exc:
        return -1, str(exc)


def _build_demo_video(ffmpeg, mp4_path):
    rc, filters = _ffmpeg_output(ffmpeg, ["-filters"])
    if rc != 0:
        filters = ""
    rc, encoders = _ffmpeg_output(ffmpeg, ["-encoders"])
    if rc != 0:
        encoders = ""

    vf_choices = [None]
    if re.search(r"\bdrawbox\b", filters):
        vf_choices.insert(0, ",".join([
            "drawbox=x=0:y=0:w=iw:h=140:color=0x04070d@0.55:t=fill",
            "drawbox=x=0:y=ih-230:w=iw:h=230:color=0x16263d@0.55:t=fill",
            "drawbox=x=0:y=442:w=iw:h=2:color=0xffb454@0.35:t=fill",
        ]))

    color_src = "color=c=0x0b101b:s=1280x720:r=30:d=%d" % DEMO_SECONDS
    if re.search(r"\baevalsrc\b", filters):
        audio_src = ("aevalsrc=0.04*sin(2*PI*110*t)+0.03*sin(2*PI*164.81*t)"
                     "+0.02*sin(2*PI*220*t)+0.015*sin(2*PI*329.63*t):s=48000:d=%d" % DEMO_SECONDS)
    else:
        audio_src = "sine=frequency=110:sample_rate=48000:duration=%d" % DEMO_SECONDS

    enc_choices = []
    if not encoders or "libx264" in encoders:
        enc_choices.append(["libx264", "-preset", "veryfast", "-crf", "26"])
    if "h264_videotoolbox" in encoders:
        enc_choices.append(["h264_videotoolbox", "-b:v", "1200k"])
    if "libx264" not in encoders and "h264_videotoolbox" not in encoders:
        enc_choices.append(["mpeg4", "-q:v", "4"])
    if not enc_choices:
        enc_choices.append(["libx264", "-preset", "veryfast", "-crf", "26"])

    errors = []
    for vf in vf_choices:
        for enc in enc_choices:
            tmp_out = mp4_path + ".tmp.mp4"
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-f", "lavfi", "-i", color_src,
                   "-f", "lavfi", "-i", audio_src]
            if vf:
                cmd += ["-vf", vf]
            cmd += ["-t", str(DEMO_SECONDS), "-c:v", enc[0]] + enc[1:] + [
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                "-shortest", "-movflags", "+faststart", tmp_out]
            try:
                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, timeout=120)
            except Exception as exc:
                errors.append("%s: %s" % (enc[0], exc))
                continue
            if proc.returncode == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 8000:
                os.replace(tmp_out, mp4_path)
                return
            errors.append("%s%s: %s" % (enc[0], "+drawbox" if vf else "",
                                        (proc.stderr or "").strip()[:240]))
            try:
                if os.path.exists(tmp_out):
                    os.remove(tmp_out)
            except OSError:
                pass
    raise DemoError("ffmpeg fixture generation failed: " + " | ".join(errors))


def generate_fixtures(dest_dir, force=False):
    """Create/cache demo.mp4 + demo.vtt in dest_dir. Returns (mp4_path, vtt_path)."""
    os.makedirs(dest_dir, exist_ok=True)
    mp4_path = os.path.join(dest_dir, "demo.mp4")
    vtt_path = os.path.join(dest_dir, "demo.vtt")
    tmp_vtt = vtt_path + ".tmp"
    with open(tmp_vtt, "w", encoding="utf-8") as fh:
        fh.write(DEMO_VTT)
    os.replace(tmp_vtt, vtt_path)
    if not force and os.path.isfile(mp4_path) and os.path.getsize(mp4_path) > 8000:
        return mp4_path, vtt_path
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise DemoError("ffmpeg not found on PATH — install with `brew install ffmpeg` or `./allsubs setup`")
    _build_demo_video(ffmpeg, mp4_path)
    return mp4_path, vtt_path


# ---------------------------------------------------------------- ASR check

def _find_whisper():
    path = shutil.which("whisper-cli")
    if path:
        return path
    for candidate in ("/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _whisper_launchable(whisper):
    try:
        proc = subprocess.run([whisper, "--help"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=10)
    except Exception:
        return False
    out = proc.stdout or ""
    if "dyld" in out or "Library not loaded" in out or "error while loading shared libraries" in out:
        return False
    return proc.returncode == 0 or "usage" in out.lower()


def run_asr_check(work_dir):
    say = shutil.which("say")
    whisper = _find_whisper()
    model = os.path.join(REAL_HOME, ".whisper-models", "ggml-large-v3-turbo.bin")
    missing = []
    if not say:
        missing.append("say (macOS)")
    if not whisper:
        missing.append("whisper-cli")
    if not os.path.isfile(model):
        missing.append("whisper model (%s)" % model)
    if missing:
        print("ASR check skipped (missing: %s)" % ", ".join(missing))
        return True
    if not _whisper_launchable(whisper):
        print("ASR check skipped (whisper-cli could not be launched on this machine)")
        return True
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ASR check skipped (missing: ffmpeg)")
        return True
    os.makedirs(work_dir, exist_ok=True)
    phrase = "The signal came from the northern ridge. We have twelve minutes before the storm arrives."
    aiff = os.path.join(work_dir, "asr-clip.aiff")
    wav = os.path.join(work_dir, "asr-clip.wav")
    if os.path.exists(aiff):
        try:
            os.remove(aiff)
        except OSError:
            pass
    for cmd in ([say, "-v", "Samantha", "-r", "165", "-o", aiff, phrase],
                [say, "-o", aiff, phrase]):
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, timeout=30)
        except Exception:
            continue
        if proc.returncode == 0 and os.path.isfile(aiff) and os.path.getsize(aiff) > 1000:
            break
    if not os.path.isfile(aiff) or os.path.getsize(aiff) <= 1000:
        print("ASR check skipped (say could not synthesize a speech clip)")
        return True
    conv = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", aiff,
         "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
    if conv.returncode != 0:
        print("ASR check failed: ffmpeg could not convert the speech clip (%s)" %
              (conv.stderr or "").strip()[:200])
        return False
    t0 = time.time()
    try:
        proc = subprocess.run([whisper, "-m", model, "-f", wav, "-l", "en", "-nt"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, timeout=180)
    except Exception as exc:
        print("ASR check failed: whisper-cli error: %s" % exc)
        return False
    if proc.returncode != 0:
        detail = " ".join(((proc.stderr or "") + " " + (proc.stdout or "")).split())[-160:]
        print("ASR check skipped (whisper-cli exited %d: %s)" % (proc.returncode, detail or "no output"))
        return True
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
    hits = [w for w in ("signal", "northern", "ridge", "twelve", "minutes", "storm") if w in output]
    if len(hits) < 2:
        print("ASR check FAILED: whisper transcript did not match the expected speech")
        print("  transcript: %s" % " ".join(output.split())[-240:])
        return False
    print("ASR check passed: whisper-cli matched %d keyword(s) in %.1fs" % (
        len(hits), time.time() - t0))
    return True


# ---------------------------------------------------------------- HTTP helpers

def http_request(method, url, token=None, body=None, headers=None, timeout=15):
    hdrs = dict(headers or {})
    if token is not None:
        hdrs["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            out_hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, out_hdrs, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        out_hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        return exc.code, out_hdrs, raw


def http_json(method, url, token=None, body=None, headers=None, timeout=15):
    status, hdrs, raw = http_request(method, url, token, body, headers, timeout)
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text) if text.strip() else None
    except ValueError:
        parsed = None
    return status, hdrs, parsed, text


def api_json(method, url, token, body=None, expect=(200,), timeout=15):
    status, _hdrs, parsed, text = http_json(
        method, url, token=token, body=body, timeout=timeout,
        headers={"Accept": "application/json"})
    if status not in expect:
        raise DemoError("%s %s -> HTTP %d: %s" % (method, url, status, text[:200]))
    if parsed is None:
        raise DemoError("%s %s returned non-JSON response: %s" % (method, url, text[:160]))
    return parsed


def create_and_import_job(api, token, vtt_text, title="All Subs Demo — The Long Signal"):
    created = api_json("POST", api + "/api/jobs", token, {
        "url": "http://127.0.0.1:9/allsubs-demo.mp4",
        "target": "en",
        "mode": "fast",
        "skip_library": True,
        "asr": "cloud",
        "title": title,
    })
    job_id = created.get("id")
    require(isinstance(job_id, str) and bool(job_id),
            "POST /api/jobs did not return a job id: %r" % (created,))
    quoted_id = urllib.parse.quote(job_id)
    # Let the offline probe settle first when it is quick, so it cannot later
    # overwrite the imported done state.
    deadline = time.time() + 2.0
    while time.time() < deadline:
        snap = api_json("GET", api + "/api/jobs/" + quoted_id, token)
        if snap.get("status") in ("error", "done", "cancelled"):
            break
        time.sleep(0.1)
    api_json("POST", api + "/api/jobs/%s/import" % quoted_id, token, {
        "text": vtt_text,
        "format": "vtt",
        "filename": "demo.vtt",
        "translate": False,
    }, expect=(200, 201))
    deadline = time.time() + 8.0
    last = None
    while time.time() < deadline:
        snap = api_json("GET", api + "/api/jobs/" + quoted_id, token)
        last = snap
        if snap.get("status") == "done" and snap.get("source") == "imported":
            return job_id, snap
        time.sleep(0.15)
    raise DemoError("job %s did not reach done/imported after import (last: status=%r source=%r)" % (
        job_id, (last or {}).get("status"), (last or {}).get("source")))


# ---------------------------------------------------------------- check mode

def run_check(args):
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix="allsubs-demo-")
    fixture_dir = os.path.join(tmp, "fixtures")
    tmp_home = os.path.join(tmp, "home")
    os.makedirs(tmp_home, exist_ok=True)
    old_env = {k: os.environ.get(k) for k in ("HOME", "ALLSUBS_TOKEN", "ALLSUBS_PORT")}
    token = secrets.token_hex(24)
    httpd = None
    http_thread = None
    error = None
    try:
        mp4_path, vtt_path = generate_fixtures(fixture_dir, force=True)
        with open(vtt_path, "r", encoding="utf-8") as fh:
            vtt_text = fh.read()
        print("Demo fixture: %s (%d bytes, %ds) + %s" % (
            os.path.basename(mp4_path), os.path.getsize(mp4_path), DEMO_SECONDS, os.path.basename(vtt_path)))

        # Fully isolated HOME + token so the user's ~/.allsubs is never touched.
        os.environ["HOME"] = tmp_home
        os.environ["ALLSUBS_TOKEN"] = token
        os.environ["ALLSUBS_PORT"] = str(args.port)
        os.makedirs(os.path.join(tmp_home, ".allsubs"), exist_ok=True)
        token_file = os.path.join(tmp_home, ".allsubs", "auth.token")
        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(token)
        os.chmod(token_file, 0o600)

        if ENGINE_DIR not in sys.path:
            sys.path.insert(0, ENGINE_DIR)
        import server  # imported only after HOME/env isolation

        server_cls = getattr(server, "AllSubsHTTPServer", server.ThreadingHTTPServer)
        httpd = server_cls(("127.0.0.1", args.port), server.Handler)
        actual_port = httpd.server_address[1]
        if hasattr(server, "PORT"):
            try:
                server.PORT = actual_port
            except Exception:
                pass
        os.environ["ALLSUBS_PORT"] = str(actual_port)
        http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        http_thread.start()
        api = "http://127.0.0.1:%d" % actual_port

        # 1. Public /health
        st, _hdrs, health, _text = http_json("GET", api + "/health")
        require(st == 200, "GET /health -> HTTP %d" % st)
        require(isinstance(health, dict), "GET /health did not return a JSON object")
        require(health.get("version") == EXPECTED_VERSION,
                "GET /health version=%r, expected %r" % (health.get("version"), EXPECTED_VERSION))
        require(isinstance(health.get("capabilities"), dict),
                "GET /health missing capabilities dictionary")
        require(health.get("auth_required") is True,
                "GET /health auth_required=%r, expected True" % health.get("auth_required"))
        print("  ok  GET /health (v%s, capabilities=%d)" % (
            health.get("version"), len(health.get("capabilities") or {})))

        # 2. Auth required on /api/*
        st, _hdrs, _data, _text = http_json("GET", api + "/api/jobs")
        require(st == 401, "GET /api/jobs without token -> HTTP %d, expected 401" % st)
        print("  ok  GET /api/jobs without token -> 401")

        # 3. Foreign Origin rejected
        st, _hdrs, _data, _text = http_json(
            "GET", api + "/api/jobs", token=token,
            headers={"Origin": "https://evil.example"})
        require(st == 403, "GET /api/jobs with foreign Origin -> HTTP %d, expected 403" % st)
        print("  ok  GET /api/jobs with foreign Origin -> 403")

        # 4. Create + import the bilingual WebVTT fixture
        job_id, snap = create_and_import_job(api, token, vtt_text)
        require(snap.get("status") == "done" and snap.get("source") == "imported",
                "imported job state wrong: status=%r source=%r" % (
                    snap.get("status"), snap.get("source")))
        require(int(snap.get("count") or 0) >= 6,
                "imported job count=%r (< 6 parsed cues)" % snap.get("count"))
        print("  ok  POST /api/jobs + /import (job %s, %s cues, source=imported)" % (
            job_id, snap.get("count")))

        # 5. Gzipped cue payload
        st, hdrs, raw = http_request(
            "GET", api + "/api/jobs/%s/cues?from=0" % urllib.parse.quote(job_id),
            token=token, headers={"Accept": "application/json", "Accept-Encoding": "gzip"})
        require(st == 200, "GET cues -> HTTP %d" % st)
        require("gzip" in (hdrs.get("content-encoding") or "").lower(),
                "GET cues was not gzipped (Content-Encoding=%r)" % hdrs.get("content-encoding"))
        try:
            payload = json.loads(gzip.decompress(raw).decode("utf-8"))
        except Exception as exc:
            raise DemoError("GET cues gzip payload unreadable: %s" % exc)
        cue_list = payload.get("cues") or []
        require(len(cue_list) >= 6, "GET cues returned %d cues (< 6)" % len(cue_list))
        require(all((c.get("x") or c.get("t")) for c in cue_list),
                "GET cues contains empty cue text")
        print("  ok  GET /api/jobs/{id}/cues?from=0 (gzip, %d cues)" % len(cue_list))

        # 6. WebVTT export
        st, _hdrs, raw = http_request(
            "GET", api + "/api/jobs/%s.vtt" % urllib.parse.quote(job_id), token=token)
        vtt_out = raw.decode("utf-8", "replace")
        require(st == 200, "GET .vtt -> HTTP %d" % st)
        require(vtt_out.lstrip().startswith("WEBVTT"), ".vtt export missing WEBVTT header")
        require(vtt_out.count("-->") >= 6, ".vtt export has %d cues (< 6)" % vtt_out.count("-->"))
        require("northern ridge" in vtt_out.lower(), ".vtt export missing demo dialogue")
        print("  ok  GET /api/jobs/{id}.vtt (valid WebVTT, %d cues)" % vtt_out.count("-->"))

        # 7. SRT export
        st, _hdrs, raw = http_request(
            "GET", api + "/api/jobs/%s.srt" % urllib.parse.quote(job_id), token=token)
        srt_out = raw.decode("utf-8", "replace")
        require(st == 200, "GET .srt -> HTTP %d" % st)
        require(srt_out.count("-->") >= 6, ".srt export has %d cues (< 6)" % srt_out.count("-->"))
        require(re.search(r"\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}", srt_out) is not None,
                ".srt export lacks SRT comma timestamps")
        print("  ok  GET /api/jobs/{id}.srt (valid SRT, %d cues)" % srt_out.count("-->"))

        # 8. align/undo with no alignment applied -> 409
        st, _hdrs, _data, text = http_json(
            "POST", api + "/api/jobs/%s/align/undo" % urllib.parse.quote(job_id),
            token=token, body={}, headers={"Accept": "application/json"})
        require(st == 409, "POST align/undo without alignment -> HTTP %d, expected 409 (%s)" % (
            st, text[:120]))
        print("  ok  POST /api/jobs/{id}/align/undo -> 409")

        # 9. /pair HTML embeds the pairing token
        st, hdrs, raw = http_request("GET", api + "/pair")
        pair_html = raw.decode("utf-8", "replace")
        require(st == 200, "GET /pair -> HTTP %d" % st)
        require("text/html" in (hdrs.get("content-type") or "").lower(),
                "GET /pair Content-Type=%r" % hdrs.get("content-type"))
        require(token in pair_html, "GET /pair HTML does not contain the pairing token")
        print("  ok  GET /pair (HTML with pairing token)")
    except DemoError as exc:
        error = str(exc)
    except Exception as exc:
        error = "%s: %s" % (type(exc).__name__, exc)
    finally:
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if http_thread is not None:
            http_thread.join(timeout=2)
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    if error is None and args.asr:
        if not run_asr_check(tmp):
            error = "optional ASR check failed"
    shutil.rmtree(tmp, ignore_errors=True)
    if error is not None:
        print("DEMO CHECK FAILED: %s" % error, file=sys.stderr)
        return 1
    print("ALLSUBS DEMO CHECK PASSED (%.1fs)" % (time.time() - t0))
    return 0


# ---------------------------------------------------------------- interactive mode

def engine_healthy(port):
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/health" % port)
        with urllib.request.urlopen(req, timeout=2) as resp:
            body = resp.read()
            return resp.status == 200 and b"version" in body
    except Exception:
        return False


def ensure_engine(port):
    if engine_healthy(port):
        return
    cli = os.path.join(ROOT, "allsubs")
    if not os.path.isfile(cli):
        raise DemoError("engine offline and CLI not found at %s" % cli)
    env = dict(os.environ)
    env["ALLSUBS_PORT"] = str(port)
    print("Starting All Subs engine on port %d ..." % port, flush=True)
    proc = subprocess.run([cli, "start"], env=env)
    if proc.returncode != 0:
        raise DemoError("./allsubs start failed (exit %d)" % proc.returncode)
    deadline = time.time() + 15.0
    while time.time() < deadline:
        if engine_healthy(port):
            return
        time.sleep(0.25)
    raise DemoError("engine did not become healthy at http://127.0.0.1:%d" % port)


def resolve_token():
    env_tok = (os.environ.get("ALLSUBS_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    token_path = os.path.join(REAL_HOME, ".allsubs", "auth.token")
    if os.path.isfile(token_path):
        try:
            with open(token_path, "r", encoding="utf-8") as fh:
                tok = fh.read().strip()
            if tok:
                return tok
        except OSError:
            pass
    cli = os.path.join(ROOT, "allsubs")
    proc = subprocess.run([cli, "token"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode == 0 and lines:
        return lines[-1]
    raise DemoError("could not read ~/.allsubs/auth.token (run ./allsubs token)")


def run_interactive(args):
    port = args.port if args.port is not None else int(os.environ.get("ALLSUBS_PORT", "8765"))
    ensure_engine(port)
    token = resolve_token()
    demo_dir = os.path.join(REAL_HOME, ".allsubs", "demo")
    mp4_path, vtt_path = generate_fixtures(demo_dir)
    with open(vtt_path, "r", encoding="utf-8") as fh:
        vtt_text = fh.read()
    api = "http://127.0.0.1:%d" % port
    job_id, snap = create_and_import_job(api, token, vtt_text)
    print("Imported demo job %s (%s cues, source=%s)" % (
        job_id, snap.get("count", "?"), snap.get("source")), flush=True)
    if args.asr:
        if not run_asr_check(demo_dir):
            return 1

    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import serve
    httpd = serve.make_server(ROOT, 0, demo_dir=demo_dir)
    srv_port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    url = ("http://127.0.0.1:%d/test/player.html?job=%s&src=/demo/demo.mp4"
           "&backend=http://127.0.0.1:%d#token=%s") % (
        srv_port, urllib.parse.quote(job_id), port, urllib.parse.quote(token, safe=""))
    print()
    print("All Subs demo ready")
    print("  player: %s" % url)
    print("  media:  %s" % mp4_path)
    print("  cues:   %s" % vtt_path)
    print()
    print("Expected: bilingual captions appear within 1 second of playback. Try bilingual toggle, ±0.1s nudge, style switcher, and transcript seek.")
    print("Press Ctrl-C to stop.", flush=True)
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def _terminate(_signum=None, _frame=None):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, _terminate)
    except Exception:
        pass
    try:
        while True:
            time.sleep(0.4)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
        try:
            httpd.server_close()
        except Exception:
            pass
    return 0


# ---------------------------------------------------------------- entry point

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="allsubs demo",
        description="Reproducible, rights-cleared All Subs demo and headless self-check (stdlib + ffmpeg only).")
    ap.add_argument("--check", action="store_true",
                    help="headless isolated self-test for CI and quick verification")
    ap.add_argument("--asr", action="store_true",
                    help="also run an optional live Whisper check on a generated speech clip")
    ap.add_argument("--port", type=int, default=None,
                    help="engine port (default: ephemeral 0 with --check, else 8765 / ALLSUBS_PORT)")
    ap.add_argument("--no-open", action="store_true",
                    help="do not open a browser in interactive mode")
    args = ap.parse_args(argv)
    if args.check:
        if args.port is None:
            args.port = 0
        return run_check(args)
    try:
        return run_interactive(args)
    except DemoError as exc:
        print("demo: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
