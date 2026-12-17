"""All Subs local caption engine — HTTP API + job runner."""
from __future__ import annotations

import gzip
import hmac
import html
import importlib.util
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import captions
import cloud_asr
import providers

PORT = int(os.environ.get("ALLSUBS_PORT", "8765"))
MAX_WORKERS = 2
MAX_POST_BYTES = 1_048_576
VERSION = captions.VERSION

JOBS = {}
PREFETCH = {}
JOBS_LOCK = threading.Lock()
SEM = threading.Semaphore(MAX_WORKERS)
LOG_PATH = os.path.join(captions.DATA_DIR, "engine.log")

TOKEN_PATH = os.path.join(captions.DATA_DIR, "auth.token")
AUTH_TOKEN = ""


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    if sys.stdout.isatty():
        print(line, flush=True)
    try:
        with open(LOG_PATH, "a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def now():
    return time.time()


# ---------------------------------------------------------------- auth token

def load_or_create_token():
    """ALLSUBS_TOKEN env wins; else read the on-disk token; else create one (0600)."""
    env = os.environ.get("ALLSUBS_TOKEN") or ""
    if env:
        return env
    if os.path.exists(TOKEN_PATH):
        try:
            with open(TOKEN_PATH) as fh:
                tok = fh.read().strip()
            if tok:
                return tok
        except OSError:
            pass
    return rotate_token()


def rotate_token():
    """Generate a fresh pairing token, write it atomically with 0600 perms."""
    tok = secrets.token_hex(24)
    tmp = TOKEN_PATH + ".tmp"
    try:
        with open(tmp, "w") as fh:
            fh.write(tok + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, TOKEN_PATH)
        try:
            os.chmod(TOKEN_PATH, 0o600)
        except OSError:
            pass
    except OSError as exc:
        log("rotate_token: could not persist token: %s" % exc)
    global AUTH_TOKEN
    AUTH_TOKEN = tok
    return tok


def current_token():
    """Live token: ALLSUBS_TOKEN env is re-read on every request so rotating the
    env var takes effect without a restart."""
    return os.environ.get("ALLSUBS_TOKEN") or AUTH_TOKEN


AUTH_TOKEN = load_or_create_token()


def _is_authorized(handler):
    tok = current_token()
    if not tok:
        return True
    auth = handler.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        if hmac.compare_digest(auth[7:].strip(), tok):
            return True
    xt = handler.headers.get("X-AllSubs-Token") or ""
    if xt and hmac.compare_digest(xt.strip(), tok):
        return True
    return False


# ---------------------------------------------------------------- state

def _setup_state():
    captions.load_env()
    try:
        youtube_api = importlib.util.find_spec("youtube_transcript_api") is not None
    except Exception:
        youtube_api = False
    whisper = os.path.exists(captions.WHISPER_BIN)
    model = os.path.exists(captions.WHISPER_MODEL)
    deepseek_key = bool(os.environ.get("DEEPSEEK_API_KEY"))
    wyzie_key = bool(os.environ.get("WYZIE_API_KEY"))
    cloud_key = bool(os.environ.get("OPENROUTER_API_KEY"))
    local_ok = _local_available()
    return {
        "ok": True,
        "version": VERSION,
        "whisper": whisper,
        "model": model,
        "ytdlp": bool(captions.YTDLP and os.path.exists(captions.YTDLP)),
        "ffmpeg": os.path.exists(captions.FFMPEG),
        "youtube_api": youtube_api,
        "deepseek_key": deepseek_key,
        "wyzie_key": wyzie_key,
        "cloud_key": cloud_key,
        "local": local_ok,
        "cache_mb": captions.cache_size_mb(),
        "auth_required": True,
        "ram_gb": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1),
        "capabilities": {
            "retrieve_youtube": "ready" if youtube_api else "missing_pkg",
            "retrieve_library": "ready" if wyzie_key else "missing_key",
            "local_asr": "ready" if (whisper and model) else (
                "missing_binary" if not whisper else "missing_model"),
            "translate_cloud": "ready" if deepseek_key else "missing_key",
            "cloud_asr": "ready" if cloud_key else "missing_key",
            "translate_offline": "ready" if local_ok else "unavailable",
        },
    }


def _local_available():
    try:
        import local_llm
        return local_llm.available()
    except Exception:
        return False


# ---------------------------------------------------------------- jobs

class Job(object):
    def __init__(self, job_id, url, target="en", mode="fast", limit=None,
                 translator="cloud", duration_hint=None, asr="local",
                 skip_library=False, media_url=None, title_hint=None, cookies=False,
                 imdb_id=None):
        self.id = job_id
        self.url = url
        self.target = target
        self.mode = mode
        self.limit = limit
        self.translator = translator
        self.duration_hint = duration_hint
        self.asr = asr
        self.skip_library = skip_library
        self.media_url = media_url
        self.title_hint = title_hint
        self.cookies = cookies
        self.imdb_id = imdb_id
        self.title = ""
        self.duration = 0.0
        self.status = "queued"
        self.stage = "Queued"
        self.progress = 0.0
        self.source = None          # "native" | "asr" | "cloud" | ...
        self.lang = None
        self.cues = []
        self.version = 0
        self.pass2 = False
        self.synopsis = ""
        self.register = ""
        self.glossary = {}
        self.track = {}
        self.usage = captions.new_usage()
        self.error = None
        self.created = now()
        self.updated = now()
        self.lock = threading.Lock()
        self.disk_lock = threading.Lock()
        self.cancel_event = threading.Event()
        self._procs = set()
        self._pre_align_cues = None
        self.align = None
        self._cond = threading.Condition()

    def set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)
            self.updated = now()
        with self._cond:
            self._cond.notify_all()

    def add_cues(self, cues):
        with self.lock:
            base = len(self.cues)
            for n, c in enumerate(cues):
                c["i"] = base + n
                self.cues.append(c)
            self.version += 1
            self.updated = now()
        with self._cond:
            self._cond.notify_all()

    def cancel(self):
        """Cancel the job: signal every subprocess, mark cancelled, wake SSE clients."""
        with self.lock:
            self.cancel_event.set()
            self.status = "cancelled"
            self.stage = "Cancelled"
            self.updated = now()
            procs = list(self._procs)
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    p.kill()
                except Exception:
                    pass
            except Exception:
                pass
        with self._cond:
            self._cond.notify_all()
        self.to_disk()

    def snapshot(self):
        with self.lock:
            return {
                "id": self.id, "url": self.url, "title": self.title,
                "duration": self.duration, "status": self.status, "stage": self.stage,
                "progress": round(self.progress, 3), "source": self.source,
                "lang": self.lang, "count": len(self.cues), "version": self.version,
                "pass2": self.pass2, "error": self.error,
                "synopsis": self.synopsis, "mode": self.mode,
                "translator": self.translator,
                "duration_hint": self.duration_hint,
                "asr": self.asr, "track": self.track,
                "usage": dict(self.usage),
                "imdb_id": self.imdb_id,
                "align": dict(self.align) if isinstance(self.align, dict) else self.align,
            }

    def cue_payload(self, start=0, limit=1000):
        with self.lock:
            total = len(self.cues)
            chunk = self.cues[start:start + limit]
            out = [{"i": c["i"], "s": c["start"], "e": c["end"],
                    "x": c.get("src", ""), "t": c.get("dst", "")} for c in chunk]
            return {"version": self.version, "total": total,
                    "next": start + len(chunk), "cues": out,
                    "done": self.status == "done"}

    def to_disk(self):
        path = os.path.join(captions.JOBS_DIR, self.id + ".json")
        with self.disk_lock:
            data = self.snapshot()
            with self.lock:
                data["cues"] = list(self.cues)
                data["glossary"] = dict(self.glossary)
            tmp = path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)


to_vtt = captions.to_vtt
to_srt = captions.to_srt


# ---------------------------------------------------------------- translation routing

def _translate_cues_for_job(job, cues, context=None, workers=4, lt=None):
    """Route translation through the job's translator.

    A `local` job NEVER reaches the DeepSeek cloud: it uses local_llm's
    LocalTranslator (pass one in via `lt` to amortise server startup across
    batches) or raises when no local llama-server/model is available.
    """
    ctx = dict(context or {})
    if job.translator == "local":
        owned = False
        if lt is None:
            try:
                from local_llm import LocalTranslator
                lt = LocalTranslator()
                lt.__enter__()
                owned = True
            except Exception as exc:
                raise RuntimeError(
                    "Offline translation requested but local llama-server/model "
                    "is unavailable") from exc
        try:
            return captions.translate_cues(cues, job.target, ctx, llm=lt.chat_json,
                                           workers=workers)
        finally:
            if owned:
                lt.__exit__(None, None, None)
    return captions.translate_cues(cues, job.target, ctx, workers=workers,
                                   usage=job.usage)


# ---------------------------------------------------------------- pipeline

def run_job(job):
    with SEM:
        try:
            _run_job(job)
        except Exception as exc:  # keep the daemon alive, surface the error
            if job.cancel_event.is_set():
                job.set(status="cancelled", stage="Cancelled")
            else:
                log("job %s failed: %s\n%s" % (job.id, exc, traceback.format_exc()))
                job.set(status="error", stage="Failed", error=str(exc)[:500])
            job.to_disk()


def _run_job(job):
    job.set(status="probing", stage="Reading page")
    log("job %s: probing %s" % (job.id, job.url))

    if job.title_hint:
        job.set(title=job.title_hint)

    # YouTube usually already has captions: use them instead of downloading audio
    if captions.youtube_id(job.url) and not job.skip_library:
        job.set(status="searching", stage="Reading YouTube captions", progress=0.1)
        yt = captions.youtube_cues(job.url, job.target)
        if yt:
            cues = captions.split_display([dict(c) for c in yt["cues"]])
            if (yt.get("lang") or "").startswith(job.target):
                for c in cues:
                    c["dst"] = c["src"]
            else:
                translated = _translate_cues_for_job(job, cues, {"title": job.title})
                for c in cues:
                    c["dst"] = translated.get(c["i"], c["src"])
            if job.cancel_event.is_set():
                return
            job.add_cues(cues)
            job.set(status="done", stage="Captions ready (YouTube)", progress=1.0,
                    source="youtube", lang=yt.get("lang"), duration=job.duration_hint or 0,
                    track={"kind": "youtube", "lang": yt.get("lang"),
                           "note": "YouTube caption track"})
            job.to_disk()
            _cache(job)
            log("job %s: youtube captions, %d cues" % (job.id, len(cues)))
            return

    pre = PREFETCH.get(job.id)
    if pre and time.time() - pre["at"] < 900:
        job.set(title=pre.get("title") or "", duration=pre.get("duration") or 0)
        if pre.get("found") and pre["found"].get("cues") and not job.skip_library:
            cues = pre["found"]["cues"]
            if job.target and (pre["found"].get("lang") or "").startswith(job.target):
                for c in cues:
                    c["dst"] = c["src"]
            else:
                translated = _translate_cues_for_job(job, cues, {"title": job.title})
                for c in cues:
                    c["dst"] = translated.get(c["i"], c["src"])
            if job.cancel_event.is_set():
                return
            job.add_cues(cues)
            job.set(status="done", stage="Captions ready (library)", progress=1.0,
                    source="wyzie", lang=pre["found"].get("lang"),
                    duration=pre.get("duration") or 0,
                    track={"kind": "library", "provider": "Wyzie",
                           "lang": pre["found"].get("lang"),
                           "imdb": pre["found"].get("imdb"),
                           "note": pre["found"].get("note") or ""})
            job.to_disk()
            _cache(job)
            log("job %s: prefetched library track (%d cues)" % (job.id, len(cues)))
            return
        meta = {"title": pre.get("title") or "", "duration": pre.get("duration") or 0,
                "subtitles": {}, "automatic_captions": {}}
        log("job %s: using prefetched metadata" % job.id)
    else:
        try:
            meta = captions.probe(job.url, cookies=job.cookies)
        except Exception as exc:
            if not job.media_url:
                raise
            log("job %s: page probe failed (%s); using stream URL" % (job.id, exc))
            meta = {"title": job.title_hint or "", "duration": 0, "subtitles": {},
                    "automatic_captions": {}}
    if job.cancel_event.is_set():
        return
    job.set(title=meta["title"] or job.title_hint or "",
            duration=meta["duration"] or job.duration_hint or 0)
    log("job %s: %s (%ss) native subs=%s" % (
        job.id, meta["title"], meta["duration"], list(meta["subtitles"].keys())))

    # 1. existing, safe captions win (unless user explicitly requested AI)
    native = None if job.skip_library else captions.pick_native_subs(meta, job.target)
    if native:
        code, _kind = native
        job.set(status="fetching", stage="Found %s subtitles" % code, progress=0.3)
        workdir = os.path.join(captions.JOBS_DIR, job.id + "_work")
        os.makedirs(workdir, exist_ok=True)
        try:
            text = captions.download_native_subs(job.url, code, os.path.join(workdir, "sub"))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        cues = captions.parse_vtt(text) if text.lstrip().startswith("WEBVTT") else captions.parse_srt(text)
        cues = captions.split_display([dict(c) for c in cues])
        if not cues:
            log("job %s: native track %s parsed empty; falling through" % (job.id, code))
        else:
            if code.lower().startswith(job.target.lower()):
                for c in cues:
                    c["dst"] = c["src"]
            else:
                # found a usable track, but not in the viewer's language: translate it
                translated = _translate_cues_for_job(job, cues, {"title": job.title})
                for c in cues:
                    c["dst"] = translated.get(c["i"], c["src"])
            if job.cancel_event.is_set():
                return
            job.add_cues(cues)
            job.set(status="done", stage="Captions ready (%s)" % code, progress=1.0,
                    source="native", lang=code,
                    track={"kind": "native", "lang": code,
                           "note": "the site's own subtitle track"})
            job.to_disk()
            _cache(job)
            return

    # 2. search public subtitle libraries before doing any ASR
    dur_for_lib = job.duration_hint or job.duration
    if (dur_for_lib and dur_for_lib > 300 and not job.skip_library
            and job.translator != "local"):
        job.set(status="searching", stage="Searching subtitle libraries", progress=0.08)
        try:
            found = providers.find(job.title, dur_for_lib, job.target,
                                   imdb_id=job.imdb_id)
        except Exception as exc:
            found = None
            log("job %s: provider error: %s" % (job.id, exc))
        if found and found.get("rejected"):
            log("job %s: provider rejected track %s (%s)" % (
                job.id, found.get("imdb"), found.get("note")))
        elif found and found.get("cues"):
            cues = found["cues"]
            if job.target and (found.get("lang") or "").startswith(job.target):
                for c in cues:
                    c["dst"] = c["src"]
            else:
                translated = _translate_cues_for_job(job, cues, {"title": job.title})
                for c in cues:
                    c["dst"] = translated.get(c["i"], c["src"])
            if job.cancel_event.is_set():
                return
            job.add_cues(cues)
            job.set(status="done", stage="Captions ready (library)", progress=1.0,
                    source="wyzie", lang=found.get("lang"), duration=dur_for_lib,
                    track={"kind": "library", "provider": "Wyzie",
                           "lang": found.get("lang"), "imdb": found.get("imdb"),
                           "note": found.get("note") or ""})
            job.to_disk()
            _cache(job)
            log("job %s: used library track %s (%s)" % (
                job.id, found.get("imdb"), found.get("note")))
            return

    # 3. no usable track -> transcribe, starting with the opening minutes
    job.set(status="audio", stage="Fetching audio", progress=0.05)
    workdir = os.path.join(captions.JOBS_DIR, job.id + "_work")
    os.makedirs(workdir, exist_ok=True)
    try:
        _run_asr_pipeline(job, workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _register_proc(job, p):
    with job.lock:
        job._procs.add(p)


def _run_asr_pipeline(job, workdir):
    full = {}
    worker_err = [None]

    def proc_hook(p):
        _register_proc(job, p)

    def fetch_full():
        try:
            full["path"] = captions.download_audio(
                job.media_url or job.url, workdir, job.id, cookies=job.cookies,
                cancel_event=job.cancel_event, proc_hook=proc_hook)
        except captions.CancelledError as exc:
            full["error"] = exc
        except Exception as exc:  # reported after the opening is captioned
            full["error"] = exc

    dl = threading.Thread(target=fetch_full, daemon=True)
    dl.start()

    # Cloud mode skips local whisper language detection so it starts faster and works
    # even without the 1.5 GB local speech model installed.
    if job.asr == "cloud" and cloud_asr.available():
        if job.cancel_event.is_set():
            return
        dl.join()
        audio = full.get("path")
        if not audio:
            if isinstance(full.get("error"), captions.CancelledError):
                raise full["error"]
            raise RuntimeError("audio download failed: %s" % full.get("error"))
        total = captions.duration_of(audio)
        if job.limit:
            total = min(total, float(job.limit))
        job.set(duration=total, source="cloud")
        plan = captions.plan_chunks(total, limit=job.limit, schedule=[60, 120, 180, 300])
        try:
            _cloud_pass(job, audio, workdir, plan)
            if not job.cues:
                raise RuntimeError("cloud pass returned zero cues")
            if job.cancel_event.is_set():
                return
            job.set(status="done", stage="Captions ready (cloud)", progress=1.0,
                    source="cloud",
                    track={"kind": "cloud", "lang": job.lang or "auto",
                           "note": "multimodal model, audio sent per chunk"})
            job.to_disk()
            _cache(job)
            log("job %s: done (cloud), %d cues" % (job.id, len(job.cues)))
            return
        except captions.CancelledError:
            raise
        except Exception as exc:
            log("job %s: cloud pass failed (%s); falling back to local" % (job.id, exc))
            with job.lock:
                job.cues = []
                job.version += 1

    prefix = None
    if job.asr != "cloud":
        try:
            prefix = captions.download_audio_range(
                job.media_url or job.url, workdir, 120, cookies=job.cookies,
                cancel_event=job.cancel_event, proc_hook=proc_hook)
        except captions.CancelledError:
            raise
        except Exception as exc:
            log("job %s: section fetch failed (%s); using the full download" % (job.id, exc))

    if prefix:
        total = float(job.duration_hint or job.duration or 0) or 120.0
        if job.limit:
            total = min(total, float(job.limit))
        code, conf = captions.detect_language(prefix, min(total, 120.0),
                                              window_span=min(total, 120.0),
                                              cancel_event=job.cancel_event,
                                              proc_hook=proc_hook)
        if not code or conf < 0.85:
            log("job %s: opening language uncertain (%s p=%.2f); waiting for full audio" % (
                job.id, code, conf))
            prefix = None

    if prefix:
        lang = code
        prefix_dur = captions.duration_of(prefix)
        plan = captions.plan_chunks(prefix_dur, limit=job.limit, schedule=[30, 90])
        job.set(lang=lang, duration=total, status="asr",
                stage="Transcribing the opening", progress=0.1, source="asr",
                track={"kind": "asr", "lang": lang,
                       "note": "whisper large-v3-turbo on this Mac"})
        log("job %s: opening ready (%ss), language %s" % (
            job.id, plan[0][2] if plan else 0, lang))
        src_for_initial = prefix
    else:
        dl.join()
        audio = full.get("path")
        if not audio:
            if isinstance(full.get("error"), captions.CancelledError):
                raise full["error"]
            raise RuntimeError("audio download failed: %s" % full.get("error"))
        total = captions.duration_of(audio)
        if job.limit:
            total = min(total, float(job.limit))
        lang, _conf = captions.detect_language(audio, total,
                                               cancel_event=job.cancel_event,
                                               proc_hook=proc_hook)
        lang = lang or "auto"
        plan = captions.plan_chunks(total, limit=job.limit, schedule=[30, 90, 180, 300])
        job.set(lang=lang, duration=total, status="asr",
                stage="Transcribing 0/%d" % len(plan), progress=0.1, source="asr",
                track={"kind": "asr", "lang": lang,
                       "note": "whisper large-v3-turbo on this Mac"})
        log("job %s: %d chunks, %.0fs audio" % (job.id, len(plan), total))
        src_for_initial = audio

    timings = {"asr": 0.0, "translate": 0.0, "deep": 0.0}
    pending = queue.Queue(maxsize=3)
    last_src = [""]

    def translate_worker():
        """Translate finished chunks while the next chunk is being transcribed.

        Every queued item ends with pending.task_done() (finally), and any error
        is parked in worker_err[0] + signals the job's cancel_event so the
        producer loop can never block on a dead worker.
        """
        while True:
            try:
                cues = pending.get()
            except Exception as exc:
                worker_err[0] = exc
                return
            try:
                if cues is None:
                    return
                t0 = time.time()
                if job.target and lang and lang.startswith(job.target):
                    for c in cues:
                        c["dst"] = c["src"]
                elif job.translator == "local":
                    # deferred: _translate_local owns the llama-server lifecycle
                    for c in cues:
                        c["dst"] = ""
                else:
                    translated = _translate_cues_for_job(
                        job, cues,
                        {"title": job.title, "glossary": job.glossary,
                         "previous": last_src[0]})
                    for c in cues:
                        c["dst"] = translated.get(c["i"], "")
                if cues:
                    last_src[0] = " / ".join(c["src"] for c in cues[-2:])
                if job.cancel_event.is_set():
                    return
                job.add_cues(cues)
                timings["translate"] += time.time() - t0
                job.set(stage="Transcribing · %d cues" % len(job.cues))
                job.to_disk()
            except Exception as exc:
                worker_err[0] = exc
                job.cancel_event.set()
                return
            finally:
                pending.task_done()

    def _put(cues):
        """Put with a timeout loop so a dead worker or cancel can never block us."""
        while True:
            if job.cancel_event.is_set() or worker_err[0]:
                return False
            try:
                pending.put(cues, timeout=0.5)
                return True
            except queue.Full:
                continue

    def process_plan(media_src, chunk_plan):
        """Slice each chunk lazily (overlapping next-chunk cut with whisper) and clean up."""
        if not chunk_plan:
            return
        with ThreadPoolExecutor(max_workers=1) as cutter:
            next_fut = cutter.submit(
                captions.cut_chunk, media_src, workdir, *chunk_plan[0],
                cancel_event=job.cancel_event, proc_hook=proc_hook)
            for pos, (chunk_idx, offset, length) in enumerate(chunk_plan):
                if job.cancel_event.is_set() or worker_err[0]:
                    return
                path = next_fut.result()
                if pos + 1 < len(chunk_plan):
                    next_fut = cutter.submit(
                        captions.cut_chunk, media_src, workdir, *chunk_plan[pos + 1],
                        cancel_event=job.cancel_event, proc_hook=proc_hook)
                base = os.path.join(workdir, "c%03d" % (chunk_idx + 1))
                try:
                    t0 = time.time()
                    silences = captions.silence_intervals(
                        path, cancel_event=job.cancel_event, proc_hook=proc_hook)
                    if captions.is_mostly_silent(silences, length):
                        cues = []
                    else:
                        cues, _detected = captions.transcribe_chunk(
                            path, base, lang, cancel_event=job.cancel_event,
                            proc_hook=proc_hook)
                        cues = captions.filter_segments(cues, silences, lang)
                        cues = captions.split_display(cues)
                        # Snap BEFORE adding chunk offset so timestamps match the chunk WAV!
                        cues = captions.snap_to_onsets(cues, path)
                        for c in cues:
                            c["start"] = round(c["start"] + offset, 3)
                            c["end"] = round(c["end"] + offset, 3)
                    timings["asr"] += time.time() - t0
                    if cues:
                        if not _put(cues):
                            return
                    if not job.cancel_event.is_set():
                        job.set(stage="Transcribing %d cues" % (len(job.cues) + len(cues)),
                                progress=min(0.1 + 0.8 * (offset + length) / max(total, 1), 0.9))
                finally:
                    for p in (path, base + ".json"):
                        try:
                            if os.path.exists(p):
                                os.remove(p)
                        except OSError:
                            pass

    worker = threading.Thread(target=translate_worker, daemon=True)
    worker.start()
    try:
        process_plan(src_for_initial, plan)
        if prefix:
            dl.join()
            audio = full.get("path")
            if not audio:
                log("job %s: full download failed: %s" % (job.id, full.get("error")))
            else:
                if not total or total <= 120.0:
                    total = captions.duration_of(audio)
                    if job.limit:
                        total = min(total, float(job.limit))
                    job.set(duration=total)
                rest = captions.plan_chunks(total, limit=job.limit,
                                            start_at=120.0, first_index=100,
                                            schedule=[180, 300])
                if rest and not job.cancel_event.is_set() and not worker_err[0]:
                    log("job %s: continuing with %d chunks from 120s" % (job.id, len(rest)))
                    process_plan(audio, rest)
    finally:
        # Stop the worker cleanly even on error paths: drain unconsumed queue
        # items when the worker died or the job was cancelled, then send the
        # sentinel (waiting out a slow-but-healthy worker) and join bounded.
        if job.cancel_event.is_set() or worker_err[0]:
            try:
                while True:
                    pending.get_nowait()
                    pending.task_done()
            except queue.Empty:
                pass
        while True:
            if job.cancel_event.is_set() or worker_err[0]:
                try:
                    while True:
                        pending.get_nowait()
                        pending.task_done()
                except queue.Empty:
                    pass
                break
            try:
                pending.put(None, timeout=1.0)
                break
            except queue.Full:
                continue
        deadline = time.time() + 180
        while pending.unfinished_tasks and time.time() < deadline:
            time.sleep(0.2)
        worker.join(timeout=30)

    if worker_err[0]:
        # A worker error (e.g. AuthError) sets cancel_event to stop the producer;
        # it must still surface here so run_job marks the job as failed instead
        # of silently returning as if cancelled.
        raise worker_err[0]
    if job.cancel_event.is_set():
        return

    if not job.cues:
        raise RuntimeError("no speech detected in the audio")

    if job.translator == "local" and not (lang or "").startswith(job.target):
        _translate_local(job)
        job.set(status="done", stage="Captions ready", progress=1.0)
        job.to_disk()
        _cache(job)
        log("job %s: done (local), %d cues" % (job.id, len(job.cues)))
        return

    # 4. whole-film pass: the LLM reads everything, then re-translates in parallel
    if job.mode == "deep" and not (lang or "").startswith(job.target):
        timings["deep"] = _deep_pass(job)

    job.set(status="done", stage="Captions ready", progress=1.0)
    job.to_disk()
    _cache(job)
    u = job.usage
    hit_pct = (100.0 * u["cache_hit_tokens"] / u["prompt_tokens"]) if u.get("prompt_tokens") else 0.0
    log("job %s: done, %d cues (asr %.0fs, translate %.0fs, deep %.0fs, %d calls, cache %.0f%%, ~$%.4f)" % (
        job.id, len(job.cues), timings["asr"], timings["translate"], timings["deep"],
        u.get("calls", 0), hit_pct, u.get("estimated_usd", 0.0)))


def _cloud_pass(job, audio, workdir, plan):
    """One multimodal call per chunk, several chunks at once, cleaning chunks as they finish."""
    t0 = time.time()
    done = [0]
    cost = [0.0]

    def proc_hook(p):
        _register_proc(job, p)

    def work(item):
        if job.cancel_event.is_set():
            raise captions.CancelledError("cancelled")
        chunk_idx, offset, length = item
        path = captions.cut_chunk(audio, workdir, chunk_idx, offset, length,
                                  cancel_event=job.cancel_event, proc_hook=proc_hook)
        try:
            cues, usage = cloud_asr.transcribe_chunk(path, job.lang or "auto", job.target)
            cues = captions.snap_to_onsets(cues, path)
            for c in cues:
                c["start"] = round(c["start"] + offset, 3)
                c["end"] = round(c["end"] + offset, 3)
            return cues, usage
        finally:
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass

    job.set(status="asr", stage="Cloud captioning 0/%d" % len(plan), progress=0.1)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for cues, usage in pool.map(work, plan):
            if job.cancel_event.is_set():
                raise captions.CancelledError("cancelled")
            if cues:
                job.add_cues(cues)
            done[0] += 1
            try:
                cost[0] += float(usage.get("cost") or 0)
            except (TypeError, ValueError):
                pass
            job.set(stage="Cloud captioning %d/%d" % (done[0], len(plan)),
                    progress=0.1 + 0.85 * done[0] / max(len(plan), 1))
            job.to_disk()
    job.usage["estimated_usd"] = round(job.usage.get("estimated_usd", 0.0) + cost[0], 5)
    log("job %s: cloud pass %.0fs, %d cues, $%.3f" % (
        job.id, time.time() - t0, len(job.cues), cost[0]))


def _translate_local(job):
    """Offline translation pass: whisper is finished, so the small model owns RAM."""
    from local_llm import LocalTranslator
    step = 20
    try:
        lt = LocalTranslator()
        lt.__enter__()
    except Exception as exc:
        raise RuntimeError(
            "Offline translation requested but local llama-server/model is unavailable") from exc
    try:
        total = len(job.cues)
        job.set(status="translate", stage="Translating on this Mac", progress=0.82)
        for start in range(0, total, step):
            if job.cancel_event.is_set():
                return
            with job.lock:
                batch = list(job.cues[start:start + step])
            if not batch:
                break
            res = _translate_cues_for_job(
                job, batch, {"title": job.title, "glossary": job.glossary}, lt=lt)
            with job.lock:
                for c in batch:
                    c["dst"] = res.get(c["i"]) or c.get("dst") or c["src"]
                job.version += 1
            done = min(start + step, total)
            job.set(stage="Translating %d/%d (local)" % (done, total),
                    progress=0.82 + 0.16 * done / max(total, 1))
            job.to_disk()
        if job.mode == "deep":
            try:
                job.set(status="deep", stage="Reading the whole film (local)",
                        progress=0.96)
                info = captions.analyze_film(job.cues, job.target, llm=lt.chat_json)
                job.set(synopsis=info["synopsis"], glossary=info["glossary"])
                with job.lock:
                    snapshot = list(job.cues)
                for start in range(0, len(snapshot), step):
                    batch = snapshot[start:start + step]
                    res = _translate_cues_for_job(
                        job, batch,
                        {"title": job.title, "synopsis": job.synopsis,
                         "glossary": job.glossary}, lt=lt)
                    with job.lock:
                        for c in batch:
                            if res.get(c["i"]):
                                c["dst"] = res[c["i"]]
                        job.version += 1
                    job.set(stage="Refining %d/%d (local)" % (
                        min(start + step, len(snapshot)), len(snapshot)))
                job.pass2 = True
                job.to_disk()
            except Exception as exc:
                log("job %s: local deep pass failed: %s" % (job.id, exc))
    finally:
        lt.__exit__(None, None, None)


def _deep_pass(job, lt=None):
    """Whole-film context + parallel retranslation with prefix caching. Returns elapsed seconds.

    `lt` (a live LocalTranslator) forces the local model so offline jobs never
    touch the cloud.
    """
    all_src = [c["src"] for c in job.cues]
    t0 = time.time()
    try:
        job.set(status="deep", stage="Reading the whole film", progress=0.92)
        if lt is not None:
            info = captions.analyze_film(all_src, job.target, llm=lt.chat_json)
        else:
            info = captions.analyze_film(all_src, job.target, usage=job.usage)
        job.set(synopsis=info["synopsis"], glossary=info["glossary"],
                register=info.get("register") or "")
        with job.lock:
            snapshot = list(job.cues)
        step = 60
        batches = []
        for i in range(0, len(snapshot), step):
            prev = " / ".join(c["src"] for c in snapshot[max(0, i - 2):i])
            batches.append((snapshot[i:i + step], prev))
        result = {}
        done = [0]
        lock = threading.Lock()
        base_ctx = {
            "title": job.title,
            "synopsis": job.synopsis,
            "register": job.register,
            "glossary": job.glossary,
        }

        def refine(item):
            batch, prev = item
            ctx = dict(base_ctx, previous=prev)
            if lt is not None:
                res = captions.translate_cues(batch, job.target, ctx, batch=step,
                                              llm=lt.chat_json)
            else:
                res = captions.translate_cues(batch, job.target, ctx, batch=step,
                                              usage=job.usage)
            with lock:
                result.update(res)
                done[0] += len(batch)
                job.set(stage="Refining translation %d/%d" % (
                    done[0], len(snapshot)),
                    progress=0.92 + 0.07 * done[0] / max(len(snapshot), 1))
            return True

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(refine, batches))
        with job.lock:
            for c in job.cues:
                if result.get(c["i"]):
                    c["dst"] = result[c["i"]]
            job.version += 1
            job.pass2 = True
        job.to_disk()
    except Exception as exc:
        log("job %s: deep pass failed: %s" % (job.id, exc))
    elapsed = time.time() - t0
    log("job %s: deep pass %.0fs" % (job.id, elapsed))
    return elapsed


def _job_audio(job):
    """Local audio for a job: cached media first, else fetch audio-only."""
    media = os.path.join(captions.CACHE_DIR, "media")
    for ext in ("m4a", "mp4", "webm", "opus", "mkv", "mp3"):
        path = os.path.join(media, job.id + "." + ext)
        if os.path.exists(path) and os.path.getsize(path) > 100000:
            return path
    workdir = os.path.join(captions.JOBS_DIR, job.id + "_work")
    os.makedirs(workdir, exist_ok=True)
    return captions.download_audio(job.media_url or job.url, workdir, job.id,
                                   cookies=job.cookies,
                                   cancel_event=job.cancel_event,
                                   proc_hook=lambda p: _register_proc(job, p))


def _cache(job):
    snap = job.snapshot()
    with job.lock:
        snap["cues"] = job.cues
        snap["glossary"] = job.glossary
    captions.save_cache(job.id, snap)


def get_or_create(url, target, mode, limit, translator="cloud", duration_hint=None,
                  asr="local", skip_library=False, media_url=None, title_hint=None,
                  cookies=False, force=False, imdb_id=None, import_only=False):
    """One cache entry per output-affecting option set (schema v2).

    import_only=True registers a queued job that never probes or runs the
    pipeline; the caller populates it via POST /api/jobs/{id}/import.
    """
    key_parts = [target, mode, "lim%s" % int(limit) if limit else "full",
                 translator, asr, "ai" if force else "auto", imdb_id or "",
                 "imp" if import_only else "norm", "v2"]
    key = captions.url_key(url, "|".join(key_parts))
    with JOBS_LOCK:
        if import_only:
            job = JOBS.get(key)
            if job and job.status == "queued" and not job.cues:
                return job, False
            job = Job(key, url, target, mode, limit, translator, duration_hint, asr,
                      skip_library, media_url, title_hint, cookies, imdb_id)
            job.stage = "Awaiting subtitle import"
            JOBS[key] = job
            return job, True
        job = JOBS.get(key)
        if job and job.status not in ("error", "cancelled"):
            return job, False
        cached = captions.load_cache(key)
        if cached and cached.get("cues") and cached.get("status") == "done":
            job = Job(key, url, target, mode, limit, translator, duration_hint, asr,
                      skip_library, media_url, title_hint, cookies, imdb_id)
            job.title = cached.get("title") or ""
            job.duration = cached.get("duration") or 0
            job.source = cached.get("source")
            job.lang = cached.get("lang")
            job.cues = cached["cues"]
            job.glossary = cached.get("glossary") or {}
            job.synopsis = cached.get("synopsis") or ""
            job.track = cached.get("track") or {}
            if isinstance(cached.get("usage"), dict):
                job.usage = dict(cached["usage"])
            job.pass2 = bool(cached.get("pass2"))
            job.status = "done"
            job.stage = "Captions ready (cached)"
            job.progress = 1.0
            JOBS[key] = job
            log("job %s: served from cache" % key)
            return job, False
        job = Job(key, url, target, mode, limit, translator, duration_hint, asr,
                  skip_library, media_url, title_hint, cookies, imdb_id)
        JOBS[key] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job, True


def load_existing_jobs():
    if not os.path.isdir(captions.JOBS_DIR):
        return
    for name in os.listdir(captions.JOBS_DIR):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(captions.JOBS_DIR, name)) as fh:
                data = json.load(fh)
            job = Job(data["id"], data.get("url", ""), data.get("target", "en"),
                      data.get("mode", "fast"), None, data.get("translator", "cloud"))
            for k in ("title", "duration", "status", "stage", "progress", "source",
                      "lang", "version", "pass2", "synopsis", "glossary", "track",
                      "usage", "align", "imdb_id"):
                if k in data and data[k] is not None:
                    setattr(job, k, data[k])
            job.cues = data.get("cues") or []
            if job.status != "done":
                job.status = "error"
                job.stage = "Interrupted (engine restarted)"
                job.error = "Engine restarted mid-job. Start it again."
            JOBS[job.id] = job
        except (OSError, ValueError, KeyError):
            continue


# ---------------------------------------------------------------- HTTP helpers

_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1", "")
_ORIGIN_EXT = re.compile(r"^chrome-extension://[a-z]{32}$")
_ORIGIN_HTTP = re.compile(r"^http://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?$")


def _normalize_host(host):
    """Lowercase, strip ':port' (leaving IPv6 brackets intact)."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        end = host.find("]")
        if end > 0:
            return host[:end + 1]
        return host
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host


def _origin_allowed(origin):
    origin = (origin or "").strip()
    if not origin:
        return True
    if _ORIGIN_EXT.match(origin):
        return True
    return bool(_ORIGIN_HTTP.match(origin))


class AllSubsHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


_ROUTE_LABELS = {
    "youtube": "YouTube", "native": "Native", "wyzie": "Library",
    "asr": "Local ASR", "cloud": "Cloud ASR", "imported": "Imported",
}

_CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#0b0d12;color:#d6dae2}
.wrap{max-width:1000px;margin:0 auto;padding:34px 22px 64px}
h1{font-size:22px;margin:0 0 2px;color:#fff;letter-spacing:-.01em}
h1 .ver{font-weight:400;font-size:13px;color:#8b93a3;margin-left:8px}
.sub{color:#8b93a3;margin:0 0 22px;font-size:13px}
a{color:#6ea8fe;text-decoration:none}
a:hover{text-decoration:underline}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 26px}
.badge{background:#131926;border:1px solid #222c40;border-radius:9px;padding:8px 13px;font-size:12px;color:#9aa3b5}
.badge b{display:block;color:#e8ebf2;font-size:13px;font-weight:600;margin-top:2px}
.ok{color:#3ddc84}.warn{color:#f2c14e}.bad{color:#ff6b6b}.dim{color:#8b93a3}
h2{font-size:15px;color:#e8ebf2;margin:26px 0 10px}
table{width:100%;border-collapse:collapse;background:#10141d;border:1px solid #222c40;border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid #1a2130;font-size:13px;vertical-align:top}
th{color:#8b93a3;font-weight:600;background:#131926;font-size:11px;text-transform:uppercase;letter-spacing:.05em}
tr:last-child td{border-bottom:none}
td.mono,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.pill{display:inline-block;padding:1px 9px;border-radius:10px;font-size:11px;font-weight:600;border:1px solid #2b364c;color:#9aa3b5;white-space:nowrap}
.pill.ok{background:rgba(61,220,132,.1);border-color:rgba(61,220,132,.35);color:#3ddc84}
.pill.bad{background:rgba(255,107,107,.1);border-color:rgba(255,107,107,.35);color:#ff6b6b}
.pill.warn{background:rgba(242,193,78,.1);border-color:rgba(242,193,78,.35);color:#f2c14e}
.pill.run{background:rgba(110,168,254,.1);border-color:rgba(110,168,254,.35);color:#6ea8fe}
.empty{color:#6c7588;font-size:13px}
.tokebox{background:#10141d;border:1px dashed #2e3a55;border-radius:12px;padding:20px;margin:20px 0}
.token{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:16px;letter-spacing:.06em;color:#7ee2a8;word-break:break-all;user-select:all}
button{background:#2563eb;border:0;color:#fff;border-radius:8px;padding:9px 18px;font-size:13px;font-weight:600;cursor:pointer;margin-right:8px}
button:hover{background:#1d4ed8}
button.ghost{background:#1b2333;border:1px solid #2b364c}
button.ghost:hover{background:#232e45}
code{background:#131926;border:1px solid #222c40;padding:2px 6px;border-radius:5px;font-size:12px}
ol,ul{padding-left:20px}
li{margin:6px 0;color:#b9c0cf}
.status-line{font-size:12px;color:#8b93a3;margin-top:10px}
"""


def _page(title, body):
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>%s</title><style>%s</style></head><body>%s</body></html>"
            % (html.escape(title), _CSS, body))


def _badge(label, value, cls):
    return "<span class='badge'>%s<b class='%s'>%s</b></span>" % (
        html.escape(label), cls, html.escape(str(value)))


def _job_rows_html():
    jobs = sorted(JOBS.values(), key=lambda x: -x.created)
    if not jobs:
        return "<p class='empty'>No jobs yet — create one via the extension or POST /api/jobs.</p>"
    out = []
    for j in jobs:
        snap = j.snapshot()
        status = str(snap.get("status") or "?")
        cls = {"done": "ok", "error": "bad", "cancelled": "warn"}.get(status, "run")
        route = _ROUTE_LABELS.get(snap.get("source") or "", snap.get("source") or "—")
        title = (snap.get("title") or snap.get("url") or "")[:70]
        usage = snap.get("usage") or {}
        try:
            cost = float(usage.get("estimated_usd") or 0)
        except (TypeError, ValueError):
            cost = 0.0
        try:
            pct = int(round(float(snap.get("progress") or 0) * 100))
        except (TypeError, ValueError):
            pct = 0
        out.append(
            "<tr><td class='mono'>%s</td><td>%s</td>"
            "<td><span class='pill run'>%s</span></td>"
            "<td><span class='pill %s'>%s</span></td>"
            "<td>%d%%</td><td>%d</td><td>$%.4f</td><td>%s</td></tr>" % (
                html.escape(str(snap.get("id") or "")),
                html.escape(str(title)),
                html.escape(str(route)),
                cls, html.escape(status), pct,
                int(snap.get("count") or 0), cost,
                html.escape(str(snap.get("stage") or ""))))
    return "".join(out)


def _dashboard_page():
    state = _setup_state()
    caps = state.get("capabilities") or {}

    def cap(label, key):
        v = caps.get(key, "unknown")
        return _badge(label, v, "ok" if v == "ready" else "warn")

    badges = "".join([
        cap("YouTube captions", "retrieve_youtube"),
        cap("Subtitle library", "retrieve_library"),
        cap("Local ASR", "local_asr"),
        cap("Cloud ASR", "cloud_asr"),
        cap("Cloud translate", "translate_cloud"),
        cap("Offline translate", "translate_offline"),
        _badge("Media cache",
               "%.0f MB" % float(state.get("cache_mb") or 0), "dim"),
        _badge("RAM", "%.1f GB" % float(state.get("ram_gb") or 0), "dim"),
    ])
    header = ("<h1>All Subs <span class='ver'>engine v%s</span></h1>"
              "<p class='sub'>Local caption engine · %s · "
              "<a href='/pair'>Pair with the extension</a></p>" % (
                  html.escape(VERSION), html.escape(time.strftime("%Y-%m-%d %H:%M:%S"))))
    table = ("<h2>Jobs</h2><table><tr><th>ID</th><th>Title</th><th>Route</th>"
             "<th>Status</th><th>Progress</th><th>Cues</th><th>Est. cost</th>"
             "<th>Stage</th></tr>%s</table>" % _job_rows_html())
    return _page("All Subs engine", "<div class='wrap'>%s<div class='cards'>%s</div>%s</div>" % (
        header, badges, table))


def _pair_page():
    tok = current_token() or ""
    state = _setup_state()
    caps = state.get("capabilities") or {}
    cap_list = "".join("<li>%s: <b class='%s'>%s</b></li>" % (
        html.escape(k.replace("_", " ").capitalize()),
        "ok" if v == "ready" else "warn",
        html.escape(str(v))) for k, v in sorted(caps.items()))
    body = (
        "<div class='wrap'>"
        "<h1>All Subs <span class='ver'>pairing</span></h1>"
        "<p class='sub'>Connect the Chrome extension to this engine on this Mac.</p>"
        "<div class='tokebox'><p class='dim' style='margin:0 0 8px'>Paste this token into "
        "<b>Extension Settings &rarr; Engine token</b>:</p>"
        "<div class='token' id='tok'>%s</div>"
        "<div style='margin-top:14px'><button id='copybtn' onclick='copyTok()'>Copy token</button>"
        "<a href='/health'><button class='ghost'>Health check</button></a></div>"
        "<p class='status-line' id='status'>Checking engine&hellip;</p></div>"
        "<h2>Engine status</h2><ul>%s</ul>"
        "<h2>How to pair</h2>"
        "<ol><li>Open the All Subs extension and go to Settings.</li>"
        "<li>Paste the token above into the engine token field.</li>"
        "<li>Open any video page &mdash; captions load from this engine.</li></ol>"
        "<p class='status-line'>The engine only accepts requests from 127.0.0.1 and "
        "chrome-extension pages; every API call needs this token.</p>"
        "<script>"
        "function copyTok(){var t=document.getElementById('tok').textContent;"
        "if(navigator.clipboard&&navigator.clipboard.writeText){"
        "navigator.clipboard.writeText(t).then(function(){flash('Copied!')},function(){selCopy()});}"
        "else{selCopy()}}"
        "function selCopy(){var r=document.createRange();r.selectNodeContents(document.getElementById('tok'));"
        "var s=getSelection();s.removeAllRanges();s.addRange(r);"
        "flash(document.execCommand('copy')?'Copied!':'Select the token and copy manually');s.removeAllRanges();}"
        "function flash(m){var b=document.getElementById('copybtn');b.textContent=m;"
        "setTimeout(function(){b.textContent='Copy token'},2500);}"
        "fetch('/health').then(function(r){return r.json()}).then(function(d){"
        "document.getElementById('status').textContent="
        "'Engine v'+d.version+' running. Local ASR: '+d.capabilities.local_asr"
        +"'. Cloud translate: '+d.capabilities.translate_cloud+'. Cache: '+d.cache_mb+' MB.';})"
        ".catch(function(){document.getElementById('status').textContent='Engine is not responding on /health';});"
        "</script>"
        "</div>") % (html.escape(tok), cap_list)
    return _page("All Subs — pairing", body)


def _parse_sub_text(text, fmt):
    """Parse imported subtitle text as vtt, srt, or auto-detect."""
    t = text.lstrip("\ufeff")
    if fmt == "vtt":
        return captions.parse_vtt(t)
    if fmt == "srt":
        return captions.parse_srt(t)
    return captions.parse_vtt(t) if re.search(r"(?im)^WEBVTT", t) else captions.parse_srt(t)


class Handler(BaseHTTPRequestHandler):
    server_version = "AllSubs/" + VERSION

    def log_message(self, fmt, *args):
        pass

    def _precheck(self):
        """Host + Origin validation. Returns False after sending the rejection."""
        host = _normalize_host(self.headers.get("Host") or "")
        if host not in _ALLOWED_HOSTS:
            self._send(403, {"error": "forbidden host"})
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin and not _origin_allowed(origin):
            self._send(403, {"error": "forbidden origin"})
            return False
        return True

    def _cors_headers(self):
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            # Never "*": echo the validated Origin back.
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, X-AllSubs-Token")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")

    def _vary_header(self, use_gzip):
        parts = []
        if (self.headers.get("Origin") or "").strip():
            parts.append("Origin")
        if use_gzip:
            parts.append("Accept-Encoding")
        if parts:
            self.send_header("Vary", ", ".join(parts))

    def _send(self, code, payload, ctype="application/json"):
        if isinstance(payload, bytes):
            body = payload
        elif isinstance(payload, (dict, list)):
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        else:
            body = str(payload).encode()
        use_gzip = (len(body) >= 1024 and code == 200
                    and "gzip" in (self.headers.get("Accept-Encoding") or "").lower())
        if use_gzip:
            body = gzip.compress(body, compresslevel=5)
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("json") else ""))
        self.send_header("Content-Length", str(len(body)))
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
        self._cors_headers()
        self._vary_header(use_gzip)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _sse(self, job):
        """Server-Sent Events stream of job.status snapshots."""
        self.protocol_version = "HTTP/1.1"
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self._cors_headers()
        self._vary_header(False)
        self.end_headers()
        sent_updated = None
        try:
            while True:
                with job.lock:
                    updated = job.updated
                if sent_updated is None or updated != sent_updated:
                    snap = job.snapshot()
                    data = json.dumps(snap, ensure_ascii=False,
                                      separators=(",", ":")).encode()
                    self.wfile.write(b"event: status\ndata: " + data + b"\n\n")
                    self.wfile.flush()
                    sent_updated = updated
                    if snap.get("status") in ("done", "error", "cancelled"):
                        break
                with job._cond:
                    job._cond.wait(timeout=15)
                with job.lock:
                    now_updated = job.updated
                if now_updated == sent_updated:  # timeout keepalive
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_OPTIONS(self):
        if not self._precheck():
            return
        self._send(204, b"", "text/plain")

    def do_GET(self):
        if not self._precheck():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/") and not _is_authorized(self):
            return self._send(401, {"error": "unauthorized", "auth_required": True})

        if path == "/health":
            payload = _setup_state()
            payload["jobs"] = len(JOBS)
            return self._send(200, payload)

        if path == "/pair":
            return self._send(200, _pair_page(), "text/html")

        if path in ("/", "/jobs"):
            return self._send(200, _dashboard_page(), "text/html")

        if path == "/api/config":
            return self._send(200, _setup_state())

        if path == "/api/jobs":
            return self._send(200, {"jobs": [j.snapshot() for j in sorted(
                JOBS.values(), key=lambda x: -x.created)]})

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, {"error": "no such job"})
            return self._send(200, job.snapshot())

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/cues$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, {"error": "no such job"})
            try:
                start = max(0, int(qs.get("from", ["0"])[0]))
                limit = min(5000, max(1, int(qs.get("limit", ["1000"])[0])))
            except ValueError:
                return self._send(400, {"error": "invalid pagination parameters"})
            payload = job.cue_payload(start, limit)
            payload["title"] = job.title
            payload["target"] = job.target
            payload["lang"] = job.lang
            payload["source"] = job.source
            payload["status"] = job.status
            payload["stage"] = job.stage
            return self._send(200, payload)

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/events$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, {"error": "no such job"})
            return self._sse(job)

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)\.vtt$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, "no such job", "text/plain")
            bilingual = (qs.get("bilingual", ["0"])[0] or "").lower() in ("1", "true", "yes")
            with job.lock:
                data = to_vtt(job.cues, bilingual=bilingual)
            return self._send(200, data, "text/vtt")

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)\.srt$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, "no such job", "text/plain")
            bilingual = (qs.get("bilingual", ["0"])[0] or "").lower() in ("1", "true", "yes")
            with job.lock:
                data = to_srt(job.cues, bilingual=bilingual)
            return self._send(200, data, "application/x-subrip")

        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._precheck():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send(400, {"error": "invalid content-length"})
        if length < 0 or length > MAX_POST_BYTES:
            return self._send(413, {"error": "request body too large"})

        if path.startswith("/api/") and not _is_authorized(self):
            return self._send(401, {"error": "unauthorized", "auth_required": True})

        if path.startswith("/api/") and length > 0:
            ctype = (self.headers.get("Content-Type") or "").strip().lower()
            if not ctype.startswith("application/json"):
                return self._send(415, {"error": "Content-Type must be application/json"})

        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode() or "{}")
            if not isinstance(body, dict):
                raise ValueError("object expected")
        except ValueError:
            return self._send(400, {"error": "bad json"})

        if path == "/api/prefetch":
            # Strict offline policy: never touch the network for local jobs.
            if (body.get("translator") or "cloud") == "local":
                return self._send(200, {"ok": True, "skipped": "local"})
            url = (body.get("url") or "").strip()
            target = body.get("target") or "en"
            try:
                duration = float(body.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            imdb_id = (body.get("imdb_id") or "").strip() or None
            if imdb_id and not re.match(r"^tt\d{5,10}$", imdb_id):
                imdb_id = None
            if not url:
                return self._send(400, {"error": "url required"})
            # YouTube uses youtube-transcript-api directly (~2s); skip slow yt-dlp prefetch.
            if captions.youtube_id(url):
                return self._send(200, {"ok": True, "skipped": "youtube"})
            now_ts = time.time()
            for k in [k for k, v in list(PREFETCH.items()) if now_ts - v.get("at", 0) >= 900]:
                PREFETCH.pop(k, None)
            key = captions.url_key(url, target)
            if key in PREFETCH and now_ts - PREFETCH[key]["at"] < 900:
                return self._send(200, {"ok": True, "cached": True})

            def warm():
                try:
                    meta = captions.probe(url)
                    found = None
                    dur = duration or float(meta.get("duration") or 0)
                    if dur > 300:
                        found = providers.find(meta["title"], dur, target,
                                               imdb_id=imdb_id)
                        if found and found.get("rejected"):
                            found = None
                    PREFETCH[key] = {"at": time.time(), "title": meta["title"],
                                     "duration": dur, "found": found}
                    log("prefetch %s: %s" % (key, "library track" if found else "no track"))
                except Exception as exc:
                    log("prefetch %s failed: %s" % (key, exc))

            threading.Thread(target=warm, daemon=True).start()
            return self._send(200, {"ok": True, "started": True})

        if path == "/api/config":
            cfg = captions.load_config()
            changed = []
            removed = []
            for field in ("deepseek_api_key", "wyzie_api_key", "openrouter_api_key"):
                value = (body.get(field) or "").strip()
                if value:
                    cfg[field] = value
                    changed.append(field)
            clear = body.get("clear")
            if clear is True:
                clear_fields = ["deepseek_api_key", "wyzie_api_key", "openrouter_api_key"]
            elif isinstance(clear, list):
                clear_fields = clear
            elif clear is None or clear is False:
                clear_fields = []
            else:
                return self._send(400, {"error": "clear must be a boolean or list of field names"})
            for field in clear_fields:
                if not isinstance(field, str):
                    continue
                env_name = {"deepseek_api_key": "DEEPSEEK_API_KEY",
                            "wyzie_api_key": "WYZIE_API_KEY",
                            "openrouter_api_key": "OPENROUTER_API_KEY"}.get(field)
                if env_name:
                    cfg.pop(field, None)
                    removed.append(field)
            if changed or removed:
                captions.save_config(cfg)
                captions.load_env(force=True)
                for env_name, cfg_name in (("DEEPSEEK_API_KEY", "deepseek_api_key"),
                                           ("WYZIE_API_KEY", "wyzie_api_key"),
                                           ("OPENROUTER_API_KEY", "openrouter_api_key")):
                    if cfg.get(cfg_name):
                        os.environ[env_name] = cfg[cfg_name]
                for field in removed:  # re-remove after the env reload
                    env_name = {"deepseek_api_key": "DEEPSEEK_API_KEY",
                                "wyzie_api_key": "WYZIE_API_KEY",
                                "openrouter_api_key": "OPENROUTER_API_KEY"}.get(field)
                    if env_name:
                        os.environ.pop(env_name, None)
            state = _setup_state()
            state["saved"] = changed
            state["cleared"] = removed
            return self._send(200, state)

        if path == "/api/providers/search":
            raw = (body.get("title") or "").strip()
            yr = body.get("year")
            if yr is not None:
                try:
                    yr = int(yr)
                except (TypeError, ValueError):
                    yr = None
            name, found_year = providers.clean_title(raw)
            if yr is None:
                yr = found_year
            candidates = providers.search_wikidata(name, year=yr) if name else []
            return self._send(200, {"query": raw, "cleaned_title": name,
                                    "year": yr, "candidates": candidates})

        if path == "/api/jobs":
            url = (body.get("url") or "").strip()
            if not url:
                return self._send(400, {"error": "url required"})
            target = body.get("target") or "en"
            mode = body.get("mode") or "fast"
            limit = body.get("limit")
            translator = body.get("translator") or "cloud"
            duration_hint = body.get("duration") or None
            asr = body.get("asr") or "local"
            skip_library = bool(body.get("skip_library"))
            media_url = (body.get("media_url") or "").strip() or None
            title_hint = (body.get("title") or "").strip() or None
            cookies = bool(body.get("cookies")) and os.environ.get("ALLSUBS_YOUTUBE_COOKIES") == "1"
            force = bool(body.get("force"))
            imdb_id = (body.get("imdb_id") or "").strip() or None
            if imdb_id and not re.match(r"^tt\d{5,10}$", imdb_id):
                imdb_id = None
            import_only = bool(body.get("import_only"))
            job, created = get_or_create(url, target, mode, limit, translator,
                                         float(duration_hint) if duration_hint else None,
                                         asr, skip_library, media_url, title_hint,
                                         cookies, force, imdb_id, import_only)
            log("%s %sjob %s for %s (%s)" % ("created" if created else "reused",
                                             "import-only " if import_only else "",
                                             job.id, url[:80], target))
            return self._send(200, dict(job.snapshot(), created=created))

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/refine$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job or not job.cues:
                return self._send(404, {"error": "no such job"})
            job.set(status="deep", stage="Reading the whole film", progress=0.9)

            def run():
                lt = None
                if job.translator == "local":
                    try:
                        from local_llm import LocalTranslator
                        lt = LocalTranslator()
                        lt.__enter__()
                    except Exception as exc:
                        job.set(status="error", stage="Failed", error=str(exc)[:300])
                        job.to_disk()
                        return
                try:
                    _deep_pass(job, lt=lt)
                finally:
                    if lt is not None:
                        lt.__exit__(None, None, None)
                job.set(status="done", stage="Captions ready", progress=1.0)
                _cache(job)

            threading.Thread(target=run, daemon=True).start()
            return self._send(200, job.snapshot())

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/align$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job or not job.cues:
                return self._send(404, {"error": "no such job"})
            t0 = time.time()
            try:
                audio = _job_audio(job)
                total = job.duration or captions.duration_of(audio)
                result = captions.align_by_content(audio, list(job.cues), total)
            except Exception as exc:
                log("job %s: sync check failed: %s" % (job.id, exc))
                return self._send(500, {"error": str(exc)[:300]})
            offset = result.get("offset")
            scale = result.get("scale", 1.0)
            mad = result.get("mad")
            matches = result.get("matches", 0)
            windows_matched = result.get("windows_matched", 0)
            langs = result.get("langs", [])
            applied = False
            windows_needed = 1 if total < 120 else 2
            if (offset is not None and matches >= 8
                    and windows_matched >= windows_needed
                    and (mad or 0) <= 1.2
                    and (abs(offset) >= 0.4 or abs(scale - 1.0) >= 0.004)):
                with job.lock:
                    job._pre_align_cues = [(c["start"], c["end"]) for c in job.cues]
                    for c in job.cues:
                        c["start"] = max(0.0, c["start"] * scale + offset)
                        c["end"] = max(0.0, c["end"] * scale + offset)
                    job.version += 1
                applied = True
            can_undo = bool(job._pre_align_cues and applied)
            job.set(align={"offset": offset, "scale": scale, "matches": matches,
                           "windows_matched": windows_matched, "mad": mad,
                           "langs": langs, "applied": applied, "can_undo": can_undo})
            job.to_disk()
            _cache(job)
            log("job %s: sync check offset=%s scale=%s matches=%d mad=%s applied=%s (%.0fs)" % (
                job.id, offset, scale, matches, mad, applied, time.time() - t0))
            return self._send(200, {"ok": True, "offset": offset, "scale": scale,
                                    "matches": matches,
                                    "windows_matched": windows_matched,
                                    "mad": mad, "langs": langs, "applied": applied,
                                    "can_undo": can_undo, "version": job.version,
                                    "secs": round(time.time() - t0, 1)})

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/align/undo$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, {"error": "no such job"})
            with job.lock:
                saved = list(job._pre_align_cues) if job._pre_align_cues else None
            if not saved or len(saved) != len(job.cues):
                return self._send(409, {"error": "nothing to undo"})
            with job.lock:
                for c, saved_item in zip(job.cues, saved):
                    if isinstance(saved_item, dict):
                        c["start"] = saved_item["start"]
                        c["end"] = saved_item["end"]
                    else:
                        c["start"], c["end"] = saved_item
                job._pre_align_cues = None
                job.version += 1
            job.set(align=dict(job.align or {}, undone=True))
            job.to_disk()
            _cache(job)
            return self._send(200, {"ok": True, "restored": True,
                                    "version": job.version})

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/import$", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self._send(404, {"error": "no such job"})
            text = (body.get("text") or "").strip()
            fmt = body.get("format") or "auto"
            filename = (body.get("filename") or "").strip()
            translate = bool(body.get("translate"))
            if not text:
                return self._send(400, {"error": "text required"})
            cues = _parse_sub_text(text, fmt)
            if not cues:
                return self._send(400, {"error": "no valid subtitle cues found"})
            cues = captions.split_display([dict(c) for c in cues])
            if translate:
                tmap = _translate_cues_for_job(job, cues, {"title": job.title})
                for c in cues:
                    c["dst"] = tmap.get(c["i"], c["src"])
            else:
                for c in cues:
                    c["dst"] = c["src"]
            with job.lock:
                for n, c in enumerate(cues):
                    c["i"] = n
                job.cues = cues
                job.version += 1
            job.set(status="done", stage="Captions ready (imported)", progress=1.0,
                    source="imported",
                    track={"kind": "imported", "lang": job.target,
                           "note": filename or "imported file"})
            job.to_disk()
            _cache(job)
            return self._send(200, job.snapshot())

        m = re.match(r"^/api/jobs/([a-zA-Z0-9]+)/cancel$", path)
        if m:
            job = JOBS.get(m.group(1))
            if job:
                job.cancel()
            return self._send(200, {"ok": True})

        return self._send(404, {"error": "not found"})


def main():
    load_existing_jobs()
    load_env_done = captions.load_env()  # noqa: F841
    server = AllSubsHTTPServer(("127.0.0.1", PORT), Handler)
    log("All Subs engine %s on http://127.0.0.1:%d — %d cached jobs, token %s" % (
        VERSION, PORT, len(JOBS), TOKEN_PATH))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
