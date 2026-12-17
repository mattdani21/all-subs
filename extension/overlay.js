/* All Subs — subtitle overlay renderer (shadow DOM, zero idle CPU, no site CSS leakage).
   Pure parsing/formatting helpers are DOM-free and exported for Node unit tests. */
(function () {
  'use strict';

  // ------------------------------------------------------------ pure helpers

  function clamp(n, lo, hi) {
    n = Number(n);
    if (!isFinite(n)) n = lo;
    return Math.max(lo, Math.min(hi, n));
  }

  function pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function normalizeText(text) {
    return String(text == null ? '' : text)
      .replace(/^\uFEFF/, '')
      .replace(/\r\n?/g, '\n');
  }

  const TS_RE = /(?:(\d+):)?(\d{1,3}):(\d{2})(?:[.,](\d{1,3}))?/;

  function tsToSec(h, m, s, frac) {
    const ms = frac ? parseInt((frac + '000').slice(0, 3), 10) : 0;
    return (parseInt(h || '0', 10) || 0) * 3600 +
      (parseInt(m || '0', 10) || 0) * 60 +
      (parseInt(s || '0', 10) || 0) +
      ms / 1000;
  }

  function parseTimingLine(line) {
    if (!line || line.indexOf('-->') < 0) return null;
    const parts = line.split('-->');
    if (parts.length < 2) return null;
    const left = parts[0].trim();
    const right = parts[1].trim().split(/\s+/)[0];
    const lm = left.match(TS_RE);
    const rm = right.match(TS_RE);
    if (!lm || !rm) return null;
    const s = tsToSec(lm[1], lm[2], lm[3], lm[4]);
    let e = tsToSec(rm[1], rm[2], rm[3], rm[4]);
    if (!isFinite(s) || !isFinite(e) || e < s) return null;
    if (e === s) e = s + 0.4;
    return { s: Math.round(s * 1000) / 1000, e: Math.round(e * 1000) / 1000 };
  }

  function decodeEntities(text) {
    const named = {
      amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', lrm: '', rlm: ''
    };
    return text.replace(/&(#x[0-9a-fA-F]+|#\d+|amp|lt|gt|quot|apos|nbsp|lrm|rlm);/g,
      function (match, code) {
        if (code.charAt(0) === '#') {
          const n = code.charAt(1) === 'x' || code.charAt(1) === 'X'
            ? parseInt(code.slice(2), 16)
            : parseInt(code.slice(1), 10);
          if (isFinite(n) && n > 0 && n <= 0x10FFFF) {
            try { return String.fromCodePoint(n); } catch (e) { return match; }
          }
          return match;
        }
        const v = named[code.toLowerCase()];
        return v !== undefined ? v : match;
      });
  }

  function cleanCueText(raw) {
    let s = String(raw == null ? '' : raw);
    s = s.replace(/<\s*br\s*\/?\s*>/gi, '\n');
    s = s.replace(/<[^>]*>/g, '');
    s = s.replace(/\{\\[^}]*\}/g, '');
    s = decodeEntities(s);
    return s.split('\n')
      .map(function (line) { return line.replace(/[ \t\f\v]+/g, ' ').trim(); })
      .filter(Boolean)
      .join('\n');
  }

  function parseCues(text, isVtt) {
    let src = normalizeText(text);
    if (isVtt) src = src.replace(/^WEBVTT[^\n]*\n?/, '');
    const out = [];
    const blocks = src.split(/\n[ \t]*\n+/);
    for (let bi = 0; bi < blocks.length; bi++) {
      const block = blocks[bi];
      if (!block.trim()) continue;
      const lines = block.split('\n');
      const first = lines[0].trim();
      if (/^(NOTE|STYLE|REGION)(\s+|$)/.test(first)) continue;
      let tIdx = -1;
      for (let i = 0; i < lines.length && i < 3; i++) {
        if (lines[i].indexOf('-->') >= 0) { tIdx = i; break; }
      }
      if (tIdx < 0) {
        for (let i = 3; i < lines.length; i++) {
          if (lines[i].indexOf('-->') >= 0) { tIdx = i; break; }
        }
      }
      if (tIdx < 0) continue;
      const timing = parseTimingLine(lines[tIdx]);
      if (!timing) continue;
      const body = cleanCueText(lines.slice(tIdx + 1).join('\n'));
      if (!body) continue;
      out.push({ i: out.length, s: timing.s, e: timing.e, x: body, t: '' });
    }
    return out;
  }

  function parseSrt(text) {
    return parseCues(text, false);
  }

  function parseVtt(text) {
    return parseCues(text, true);
  }

  // Cache of prefix maximum end-times per cue array so gap frames stay O(1).
  const prefixCache = typeof WeakMap === 'function' ? new WeakMap() : null;

  function prefixMaxEnds(cues) {
    let arr = prefixCache ? prefixCache.get(cues) : null;
    if (!arr || arr.length !== cues.length) {
      arr = new Array(cues.length);
      let max = -Infinity;
      for (let i = 0; i < cues.length; i++) {
        const e = Number(cues[i].e);
        if (e > max) max = e;
        arr[i] = max;
      }
      if (prefixCache) prefixCache.set(cues, arr);
    }
    return arr;
  }

  // Binary search for the latest cue that starts at or before t, then walk back
  // to collect up to two simultaneously active cues, ordered by start time.
  function findActiveCues(cues, t) {
    if (!Array.isArray(cues) || !cues.length) return [];
    const time = Number(t);
    if (!isFinite(time)) return [];
    let lo = 0;
    let hi = cues.length - 1;
    let best = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (Number(cues[mid].s) <= time) { best = mid; lo = mid + 1; }
      else { hi = mid - 1; }
    }
    if (best < 0) return [];
    const prefix = prefixMaxEnds(cues);
    const found = [];
    for (let j = best; j >= 0 && found.length < 2; j--) {
      if (prefix[j] <= time) break;
      const c = cues[j];
      if (Number(c.s) <= time && time < Number(c.e)) found.push(c);
    }
    found.reverse();
    return found;
  }

  function formatTime(sec) {
    let total = Math.floor(Number(sec));
    if (!isFinite(total) || total < 0) total = 0;
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return h + ':' + pad2(m) + ':' + pad2(s);
    return pad2(m) + ':' + pad2(s);
  }

  function stamp(sec, sep) {
    let ms = Math.round(Math.max(0, Number(sec) || 0) * 1000);
    const h = Math.floor(ms / 3600000); ms -= h * 3600000;
    const m = Math.floor(ms / 60000); ms -= m * 60000;
    const s = Math.floor(ms / 1000); ms -= s * 1000;
    return pad2(h) + ':' + pad2(m) + ':' + pad2(s) + sep +
      (ms < 10 ? '00' : (ms < 100 ? '0' : '')) + ms;
  }

  function cueTextLines(cue, bilingual) {
    const src = String(cue && cue.x != null ? cue.x : '').trim();
    const dst = String(cue && cue.t != null ? cue.t : '').trim();
    const primary = dst || src;
    if (!primary) return [];
    if (bilingual && src && dst && src !== dst) return [src, dst];
    return [primary];
  }

  function pushCueLines(out, lines) {
    for (let i = 0; i < lines.length; i++) {
      const parts = String(lines[i]).split('\n');
      for (let j = 0; j < parts.length; j++) {
        const line = parts[j].trim();
        if (line) out.push(line.replace(/-->/g, '→'));
      }
    }
  }

  function toVtt(cues, bilingual) {
    const bi = bilingual !== false;
    const out = ['WEBVTT', ''];
    const list = Array.isArray(cues) ? cues : [];
    for (let i = 0; i < list.length; i++) {
      const c = list[i];
      const lines = cueTextLines(c, bi);
      if (!lines.length) continue;
      const s = Math.max(0, Number(c.s) || 0);
      let e = Number(c.e);
      if (!isFinite(e) || e <= s) e = s + 0.4;
      out.push(stamp(s, '.') + ' --> ' + stamp(e, '.'));
      pushCueLines(out, lines);
      out.push('');
    }
    return out.join('\n');
  }

  function toSrt(cues, bilingual) {
    const bi = bilingual !== false;
    const out = [];
    const list = Array.isArray(cues) ? cues : [];
    let n = 0;
    for (let i = 0; i < list.length; i++) {
      const c = list[i];
      const lines = cueTextLines(c, bi);
      if (!lines.length) continue;
      n += 1;
      const s = Math.max(0, Number(c.s) || 0);
      let e = Number(c.e);
      if (!isFinite(e) || e <= s) e = s + 0.4;
      out.push(String(n));
      out.push(stamp(s, ',') + ' --> ' + stamp(e, ','));
      pushCueLines(out, lines);
      out.push('');
    }
    return out.join('\n');
  }

  const _helpers = {
    findActiveCues: findActiveCues,
    parseSrt: parseSrt,
    parseVtt: parseVtt,
    formatTime: formatTime,
    toVtt: toVtt,
    toSrt: toSrt
  };

  // Node.js unit tests import overlay.js directly without a DOM.
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      _helpers: _helpers,
      findActiveCues: findActiveCues,
      parseSrt: parseSrt,
      parseVtt: parseVtt,
      formatTime: formatTime,
      toVtt: toVtt,
      toSrt: toSrt
    };
  }

  if (typeof window === 'undefined') return;
  if (window.__allSubsOverlay) return;

  // ------------------------------------------------------------ DOM overlay

  const STYLE = `
    :host { all: initial; }
    .wrap {
      position: absolute; inset: 0; display: flex; align-items: flex-end;
      justify-content: center; pointer-events: none;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      transition: opacity .16s ease;
    }
    .stack {
      width: min(92%, 1100px); margin-bottom: 7.5%; text-align: center;
      display: flex; flex-direction: column; align-items: center;
    }
    .cue {
      display: flex; flex-direction: column; align-items: center; gap: .25em;
      width: 100%;
    }
    .cue + .cue { margin-top: .4em; }
    .src, .dst {
      display: inline-block; max-width: 100%; line-height: 1.3; letter-spacing: .01em;
      box-decoration-break: clone; -webkit-box-decoration-break: clone;
      white-space: pre-wrap; color: #fff;
    }
    .dst { font-size: var(--as-font, 24px); font-weight: 500; }
    .src { font-size: var(--as-src-font, 17px); }
    .style-pill .src, .style-pill .dst {
      padding: .18em .5em; border-radius: .35em;
      background: rgba(8, 10, 14, .74); color: #fff;
      text-shadow: 0 1px 2px rgba(0,0,0,.9);
    }
    .style-pill .src { color: #ffd479; background: rgba(8,10,14,.58); }
    .style-outline .src, .style-outline .dst {
      padding: .06em .18em; background: transparent; border-radius: 0;
      text-shadow: -1px -1px 0 #000, 1px -1px 0 #000, -1px 1px 0 #000, 1px 1px 0 #000,
                   0 2px 5px rgba(0,0,0,.95), 0 0 12px rgba(0,0,0,.8);
    }
    .style-outline .dst { font-weight: 600; }
    .style-outline .src { color: #ffe08a; font-weight: 500; }
    .style-box .src, .style-box .dst {
      padding: .18em .55em; border-radius: .16em;
      background: rgba(0, 0, 0, .92); color: #fff; text-shadow: none;
    }
    .style-box .dst { font-weight: 600; }
    .style-box .src { color: #ffe08a; font-weight: 600; }
    .pos-below .cue { flex-direction: column-reverse; }
    .hidden { opacity: 0; }
    .badge {
      position: absolute; top: .6em; right: .6em; font-size: 10px; letter-spacing: .08em;
      text-transform: uppercase; color: #9aa4b2; background: rgba(8,10,14,.62);
      padding: 2px 6px; border-radius: 4px;
    }
  `;

  const DEFAULT_STYLE = {
    fontScale: 1.0,
    bottomPct: 7.5,
    bgStyle: 'pill',
    bilingualPos: 'above'
  };

  function el(tag, cls) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    return node;
  }

  function mount(video) {
    const host = el('div');
    host.setAttribute('data-allsubs-overlay', '1');
    host.style.cssText =
      'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483646;pointer-events:none;';
    const root = host.attachShadow({ mode: 'open' });
    const styleEl = el('style');
    styleEl.textContent = STYLE;
    const wrap = el('div', 'wrap hidden style-pill pos-above');
    const stack = el('div', 'stack');
    const badge = el('div', 'badge');
    badge.style.display = 'none';
    wrap.appendChild(stack);
    root.appendChild(styleEl);
    root.appendChild(wrap);
    root.appendChild(badge);

    let cues = [];
    let offset = 0;
    let bilingual = true;
    let enabled = true;
    let lastKey = '';
    let visible = false;
    let rendered = false;
    let raf = 0;
    let vfc = 0;
    let layoutRaf = 0;
    let destroyed = false;
    let styleState = Object.assign({}, DEFAULT_STYLE);
    const geom = { l: -1, t: -1, w: -1, h: -1, size: -1, scale: -1 };
    const useVfc = typeof video.requestVideoFrameCallback === 'function';

    function attachHost() {
      if (destroyed) return;
      const fs = document.fullscreenElement;
      if (fs && fs !== document.body && fs.tagName !== 'VIDEO') {
        if (host.parentNode !== fs) fs.appendChild(host);
      } else if (document.body && host.parentNode !== document.body) {
        document.body.appendChild(host);
      }
    }

    function applyFontSize(width) {
      const scale = clamp(styleState.fontScale, 0.75, 1.5);
      const px = Math.max(15, Math.min(64, Math.round(width * 0.027 * scale)));
      if (px !== geom.size || scale !== geom.scale) {
        geom.size = px;
        geom.scale = scale;
        wrap.style.setProperty('--as-font', px + 'px');
        wrap.style.setProperty('--as-src-font', Math.max(12, Math.round(px * 0.72)) + 'px');
      }
    }

    function applyStyle() {
      const bg = styleState.bgStyle === 'outline' || styleState.bgStyle === 'box'
        ? styleState.bgStyle
        : 'pill';
      wrap.classList.remove('style-pill', 'style-outline', 'style-box', 'pos-above', 'pos-below');
      wrap.classList.add('style-' + bg);
      wrap.classList.add(styleState.bilingualPos === 'below' ? 'pos-below' : 'pos-above');
      stack.style.marginBottom = clamp(styleState.bottomPct, 3, 25) + '%';
      geom.scale = -1;
      if (geom.w > 0) {
        applyFontSize(geom.w);
      } else {
        applyFontSize(600);
      }
    }

    function syncLayout() {
      layoutRaf = 0;
      if (destroyed || !video) return;
      attachHost();
      const r = video.getBoundingClientRect();
      const l = Math.round(r.left);
      const t = Math.round(r.top);
      const w = Math.round(r.width);
      const h = Math.round(r.height);
      if (l !== geom.l || t !== geom.t || w !== geom.w || h !== geom.h) {
        geom.l = l; geom.t = t; geom.w = w; geom.h = h;
        host.style.left = l + 'px';
        host.style.top = t + 'px';
        host.style.width = w + 'px';
        host.style.height = h + 'px';
      }
      if (w > 0) applyFontSize(w);
    }

    function scheduleLayout() {
      if (destroyed || layoutRaf) return;
      layoutRaf = requestAnimationFrame(syncLayout);
    }

    function clearLines() {
      lastKey = '';
      if (stack.firstChild) stack.textContent = '';
      rendered = false;
    }

    function hideLines() {
      visible = false;
      wrap.classList.add('hidden');
    }

    function cueDisplayKey(list) {
      return list.map(function (c) {
        return String(c.i) + '\u0001' + (c.x || '') + '\u0001' + (c.t || '') +
          '\u0001' + c.s + '\u0001' + c.e;
      }).join('\u0002') + '|' + (bilingual ? 'b' : 'm');
    }

    function paintAtCurrentTime() {
      if (destroyed || !enabled || !cues.length || !video) {
        clearLines();
        hideLines();
        return;
      }
      const active = findActiveCues(cues, video.currentTime - offset);
      if (!active.length) {
        clearLines();
        hideLines();
        return;
      }
      const key = cueDisplayKey(active);
      if (key !== lastKey) {
        lastKey = key;
        stack.textContent = '';
        let drew = false;
        for (let i = 0; i < active.length; i++) {
          const cue = active[i];
          const target = String(cue.t || '').trim();
          const source = String(cue.x || '').trim();
          const primary = target || source;
          if (!primary) continue;
          const block = el('div', 'cue');
          const showSrc = !!(bilingual && target && source && target !== source);
          if (showSrc) {
            const srcLine = el('div', 'src');
            srcLine.textContent = source;
            block.appendChild(srcLine);
          }
          const dstLine = el('div', 'dst');
          dstLine.textContent = primary;
          block.appendChild(dstLine);
          stack.appendChild(block);
          drew = true;
        }
        rendered = drew;
      }
      if (!rendered || !stack.firstChild) {
        hideLines();
        return;
      }
      if (!visible) {
        visible = true;
        wrap.classList.remove('hidden');
      }
    }

    function stopPlaybackLoop() {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      if (vfc && useVfc && typeof video.cancelVideoFrameCallback === 'function') {
        video.cancelVideoFrameCallback(vfc);
        vfc = 0;
      }
    }

    function tick() {
      raf = 0;
      vfc = 0;
      if (destroyed || !enabled || !cues.length || video.paused || video.ended) return;
      paintAtCurrentTime();
      scheduleTick();
    }

    function scheduleTick() {
      if (destroyed || !enabled || !cues.length || video.paused || video.ended) return;
      if (useVfc) {
        if (!vfc) vfc = video.requestVideoFrameCallback(tick);
      } else if (!raf) {
        raf = requestAnimationFrame(tick);
      }
    }

    function onPlay() { syncLayout(); paintAtCurrentTime(); scheduleTick(); }
    function onPause() { stopPlaybackLoop(); paintAtCurrentTime(); }
    function onSeekOrTime() { paintAtCurrentTime(); }
    function onFullscreen() { attachHost(); scheduleLayout(); }

    video.addEventListener('play', onPlay);
    video.addEventListener('playing', onPlay);
    video.addEventListener('pause', onPause);
    video.addEventListener('ended', onPause);
    video.addEventListener('seeked', onSeekOrTime);
    video.addEventListener('timeupdate', onSeekOrTime);
    document.addEventListener('fullscreenchange', onFullscreen);
    window.addEventListener('resize', scheduleLayout, { passive: true });
    window.addEventListener('scroll', scheduleLayout, { passive: true, capture: true });

    let ro = null;
    if (typeof ResizeObserver === 'function') {
      ro = new ResizeObserver(scheduleLayout);
      ro.observe(video);
    }

    attachHost();
    applyStyle();
    syncLayout();

    return {
      setCues(next) {
        const list = Array.isArray(next) ? next : [];
        cues = list
          .filter(function (c) {
            return c && isFinite(Number(c.s)) && isFinite(Number(c.e));
          })
          .map(function (c, idx) {
            return {
              i: c.i === undefined ? idx : c.i,
              s: Number(c.s),
              e: Number(c.e),
              x: c.x || '',
              t: c.t || ''
            };
          })
          .sort(function (a, b) {
            return (a.s - b.s) || ((Number(a.i) || 0) - (Number(b.i) || 0));
          });
        lastKey = '';
        if (!cues.length) {
          clearLines();
          hideLines();
          stopPlaybackLoop();
          syncLayout();
          return;
        }
        syncLayout();
        paintAtCurrentTime();
        if (!video.paused && !video.ended) scheduleTick();
        else stopPlaybackLoop();
      },
      setOffset(s) {
        offset = Number(s) || 0;
        paintAtCurrentTime();
      },
      setBilingual(on) {
        bilingual = !!on;
        lastKey = '';
        paintAtCurrentTime();
      },
      setStyle(next) {
        if (!next || typeof next !== 'object') return;
        const merged = Object.assign({}, styleState, next);
        styleState = {
          fontScale: clamp(merged.fontScale, 0.75, 1.5),
          bottomPct: clamp(merged.bottomPct, 3, 25),
          bgStyle: merged.bgStyle === 'outline' || merged.bgStyle === 'box'
            ? merged.bgStyle
            : 'pill',
          bilingualPos: merged.bilingualPos === 'below' ? 'below' : 'above'
        };
        applyStyle();
        syncLayout();
        paintAtCurrentTime();
      },
      setEnabled(on) {
        enabled = !!on;
        if (!enabled) {
          stopPlaybackLoop();
          hideLines();
        } else {
          paintAtCurrentTime();
          if (cues.length && !video.paused && !video.ended) scheduleTick();
        }
      },
      setBadge(text) {
        if (!text) { badge.style.display = 'none'; return; }
        badge.textContent = text;
        badge.style.display = 'block';
        scheduleLayout();
      },
      destroy() {
        destroyed = true;
        stopPlaybackLoop();
        if (layoutRaf) { cancelAnimationFrame(layoutRaf); layoutRaf = 0; }
        if (ro) ro.disconnect();
        video.removeEventListener('play', onPlay);
        video.removeEventListener('playing', onPlay);
        video.removeEventListener('pause', onPause);
        video.removeEventListener('ended', onPause);
        video.removeEventListener('seeked', onSeekOrTime);
        video.removeEventListener('timeupdate', onSeekOrTime);
        document.removeEventListener('fullscreenchange', onFullscreen);
        window.removeEventListener('resize', scheduleLayout, { passive: true });
        window.removeEventListener('scroll', scheduleLayout, { passive: true, capture: true });
        host.remove();
      }
    };
  }

  window.__allSubsOverlay = true;
  window.AllSubsOverlay = { mount: mount, _helpers: _helpers };
})();
