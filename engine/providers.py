"""Existing-subtitle providers.

Chain: title + year -> Wikidata -> IMDb id -> Wyzie download -> sync gate.
No API key for resolution (Wikidata is open), one free key for Wyzie.
A track is accepted only when its timing plausibly covers the film; otherwise the
caller falls back to ASR.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

import captions

WYZIE_DOWNLOAD = "https://sub.wyzie.io/download"
WIKIDATA = "https://query.wikidata.org/sparql"
UA = "AllSubs/%s (local subtitle resolver)" % captions.VERSION

AD_PATTERNS = ("wyzie", "free plan", "sub.wyzie.io")
_IMDB_CACHE = {}
_IMDB_LOCK = threading.Lock()
_IMDB_TTL = 3600

_IMDB_RE = re.compile(r"^tt\d{5,10}$")


def clean_title(raw):
    """'Shadow.2018 - (CHINESE MOVE'S CINEMA HD' -> ('Shadow', 2018)."""
    text = raw or ""
    year = None
    m = re.search(r"(19|20)\d{2}", text)
    if m:
        year = int(m.group(0))
        text = text[:m.start()]
    text = re.split(r"\s+-\s+|\s*\|\s*|\s*\(", text)[0]
    text = text.replace(".", " ").replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip(" -:,")
    return text, year


def _sparql(name, year, mode, limit):
    """Build a Wikidata SPARQL query; `mode` is 'exact' (label literal) or
    'broad' (case-insensitive label match)."""
    if mode == "exact":
        label = json.dumps(name)
        sel = ("SELECT ?film ?lbl ?date ?imdb WHERE { "
               "?film wdt:P31/wdt:P279* wd:Q11424; rdfs:label %s@en; "
               "wdt:P577 ?date; wdt:P345 ?imdb. " % label)
    else:
        lc = json.dumps(name.lower())
        sel = ("SELECT ?film ?lbl ?date ?imdb WHERE { "
               "?film wdt:P31/wdt:P279* wd:Q11424; rdfs:label ?lbl; "
               "wdt:P577 ?date; wdt:P345 ?imdb. "
               "FILTER(LANG(?lbl) = \"en\") "
               "FILTER(LCASE(STR(?lbl)) = LCASE(STR(%s))) " % lc)
    year_filter = ""
    if year:
        year_filter = "FILTER(YEAR(?date) = %d)" % int(year)
    return sel + "%s} ORDER BY DESC(?date) LIMIT %d" % (year_filter, int(limit))


def _sparql_fetch(query, timeout):
    url = WIKIDATA + "?format=json&query=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except Exception:
        return None


def _candidates_from(data, fallback_title, limit):
    rows = (data or {}).get("results", {}).get("bindings") or []
    out = []
    seen = set()
    for row in rows:
        imdb = (row.get("imdb") or {}).get("value") or ""
        if not imdb or imdb in seen:
            continue
        seen.add(imdb)
        label = (row.get("lbl") or {}).get("value") or fallback_title
        date = (row.get("date") or {}).get("value") or ""
        yr = int(date[:4]) if date[:4].isdigit() else None
        out.append({"imdb": imdb, "title": label, "year": yr})
        if len(out) >= limit:
            break
    return out


def _wikidata_search(name, year, timeout, limit):
    """Exact label match first; broader case-insensitive fallback when empty."""
    for mode in ("exact", "broad"):
        data = _sparql_fetch(_sparql(name, year, mode, limit), timeout)
        candidates = _candidates_from(data, name, limit)
        if candidates:
            return candidates
    return []


def search_wikidata(title, year=None, timeout=20, limit=5):
    """Multi-candidate IMDb lookup: [{imdb, title, year}, ...], deduplicated by
    IMDb id and cached."""
    raw = (title or "").strip()
    if not raw:
        return []
    name, found_year = clean_title(raw)
    if not name:
        return []
    if year is None:
        year = found_year
    cache_key = ("search", raw.lower(), year)
    now = time.time()
    with _IMDB_LOCK:
        hit = _IMDB_CACHE.get(cache_key)
        if hit and now - hit[0] < _IMDB_TTL:
            return list(hit[1])
    candidates = _wikidata_search(name, year, timeout, limit)
    with _IMDB_LOCK:
        if len(_IMDB_CACHE) > 256:
            _IMDB_CACHE.clear()
        _IMDB_CACHE[cache_key] = (now, candidates)
    return candidates


def wikidata_imdb(title, year, timeout=20):
    """Top IMDb id for a title, or None."""
    if not title:
        return None
    cache_key = (title.lower(), year)
    now = time.time()
    with _IMDB_LOCK:
        hit = _IMDB_CACHE.get(cache_key)
        if hit and now - hit[0] < _IMDB_TTL:
            return hit[1]
    name, found_year = clean_title(title)
    if year is None:
        year = found_year
    candidates = _wikidata_search(name or title, year, timeout, 5)
    imdb = candidates[0]["imdb"] if candidates else None
    with _IMDB_LOCK:
        if len(_IMDB_CACHE) > 256:
            _IMDB_CACHE.clear()
        _IMDB_CACHE[cache_key] = (now, imdb)
    return imdb


def _key():
    captions.load_env()
    return os.environ.get("WYZIE_API_KEY")


def wyzie_download(imdb_id, language="en", timeout=30):
    key = _key()
    if not key or not imdb_id:
        return None
    params = urllib.parse.urlencode({
        "id": imdb_id, "language": language, "to": "vtt", "key": key})
    req = urllib.request.Request(WYZIE_DOWNLOAD + "?" + params,
                                 headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except Exception:
        return None


def strip_ads(cues):
    out = []
    for c in cues:
        text = (c.get("src") or "").lower()
        if any(p in text for p in AD_PATTERNS):
            continue
        out.append(c)
    return out


def accept(cues, duration):
    """Sync gate: a track must plausibly span the film, or we do not trust it."""
    if not cues or not duration:
        return False, "no duration to check against"
    if len(cues) < 50:
        return False, "only %d cues" % len(cues)
    first = min(c["start"] for c in cues)
    last = max(c["end"] for c in cues)
    if last < duration * 0.70:
        return False, "ends at %d min for a %d min film" % (last / 60, duration / 60)
    if last > duration * 1.05:
        return False, "runs %d min past the film" % ((last - duration) / 60)
    if first > duration * 0.35:
        return False, "starts %d min in" % (first / 60)
    return True, "covers %.0f-%.0f of %.0f min" % (first / 60, last / 60, duration / 60)


def find(title, duration, target="en", imdb_id=None):
    r"""Return (cues, provider, language, note) or None.

    When `imdb_id` matches ^tt\d{5,10}$ the Wikidata lookup is skipped entirely
    and Wyzie is queried with the explicit id.
    """
    name, year = clean_title(title)
    if imdb_id and _IMDB_RE.match(imdb_id):
        imdb = imdb_id
    else:
        if not name:
            return None
        imdb = wikidata_imdb(name, year)
    if not imdb:
        return None
    text = wyzie_download(imdb, target)
    if not text or not text.lstrip().startswith("WEBVTT"):
        return None
    cues = captions.parse_vtt(text)
    cues = strip_ads(cues)
    ok, note = accept(cues, duration)
    if not ok:
        return {"rejected": True, "note": note, "imdb": imdb}
    for i, c in enumerate(cues):
        c["i"] = i
    return {"cues": cues, "imdb": imdb, "lang": target, "note": note}
