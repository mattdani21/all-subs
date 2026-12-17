/* All Subs — in-page controller: finds the video, talks to the local engine,
   and feeds cues to the overlay renderer. */
(function () {
  if (window.__allSubsContent) return;
  window.__allSubsContent = true;
  window.addEventListener('error', function (e) {
    try {
      document.documentElement.setAttribute(
        'data-allsubs-error', (e.message || 'error') + ' @' + (e.lineno || 0));
    } catch (err) { /* noop */ }
  });

  const SYNC_DEFAULTS = {
    backend: 'http://127.0.0.1:8765',
    token: '',
    target: 'en',
    bilingual: true,
    bilingualPos: 'above',
    deep: false,
    local: false,
    mode: 'local',
    cloudAuthorized: false,
    fontScale: 1.0,
    bottomPct: 7.5,
    bgStyle: 'pill'
  };
  const CONTENT_SAVE_KEYS = [
    'target', 'bilingual', 'bilingualPos', 'deep', 'local', 'mode',
    'fontScale', 'bottomPct', 'bgStyle'
  ];
  const LANGS = [
    ['en', 'English'], ['zh', 'Chinese (Simplified)'], ['ko', 'Korean'], ['ja', 'Japanese'],
    ['es', 'Spanish'], ['fr', 'French'], ['de', 'German'], ['pt', 'Portuguese'],
    ['ru', 'Russian'], ['ar', 'Arabic'], ['hi', 'Hindi'], ['id', 'Indonesian']
  ];
  const PAIRING_ERROR =
    'Engine pairing required — open Settings to paste your pairing token.';
  const CLOUD_AUTH_HINT =
    'Authorize Cloud mode in Settings first (audio leaves this Mac).';

  const cfg = Object.assign({ offset: 0 }, SYNC_DEFAULTS);

  const S = {
    video: null,
    overlay: null,
    host: null,
    root: null,
    panel: null,
    launch: null,
    job: null,
    jobStatus: '',
    jobTitle: '',
    fileName: '',
    localFile: false,
    cues: [],
    total: 0,
    version: -1,
    pass2: false,
    source: '',
    lang: '',
    track: null,
    usage: null,
    polling: null,
    panelOpen: false,
    busy: false,
    alignBusy: false,
    lastError: '',
    gen: 0,
    mediaKey: '',
    canUndoAlign: false,
    captionsVisible: true,
    styleOpen: false,
    transcriptOpen: false,
    transcriptQuery: '',
    searchOpen: false,
    searchInputValue: '',
    searchResults: [],
    searchBusy: false,
    searchError: '',
    cloudHint: false,
    tKeyMap: null,
    activeTNodes: null
  };

  try {
    chrome.storage.sync.get(SYNC_DEFAULTS, function (v) {
      Object.assign(cfg, v || {});
      paintConfig();
      applyOverlayStyle();
      applyOverlayBilingual();
    });
    chrome.storage.onChanged.addListener(function (changes, area) {
      if (area && area !== 'sync') return;
      let touched = false;
      let styleTouched = false;
      let bilingualTouched = false;
      Object.keys(changes).forEach(function (k) {
        if (!Object.prototype.hasOwnProperty.call(SYNC_DEFAULTS, k)) return;
        cfg[k] = changes[k].newValue;
        touched = true;
        if (k === 'fontScale' || k === 'bottomPct' || k === 'bgStyle' || k === 'bilingualPos') {
          styleTouched = true;
        }
        if (k === 'bilingual') bilingualTouched = true;
        if (k === 'cloudAuthorized' && changes[k].newValue === true) S.cloudHint = false;
      });
      if (styleTouched) applyOverlayStyle();
      if (bilingualTouched) applyOverlayBilingual();
      if (touched) {
        paintConfig();
        if (S.transcriptOpen) renderTranscript();
      }
    });
  } catch (e) { /* test page without chrome APIs */ }

  const CSS = `
    :host { all: initial; }
    * { box-sizing: border-box; }
    .launcher {
      position: absolute; right: 14px; bottom: 74px; width: 40px; height: 40px;
      border-radius: 12px; border: 1px solid rgba(255,255,255,.16);
      background: rgba(12,14,18,.82); color: #fff; font: 600 12px/1 -apple-system, system-ui, sans-serif;
      letter-spacing: .06em; cursor: pointer; display: flex; align-items: center; justify-content: center;
      backdrop-filter: blur(10px); box-shadow: 0 6px 24px rgba(0,0,0,.45);
      transition: transform .15s ease, background .15s ease;
      pointer-events: auto;
    }
    .launcher:hover { transform: translateY(-1px); background: rgba(28,32,40,.92); }
    .launcher.live { border-color: rgba(120,220,160,.55); color: #9df0c0; }
    .panel {
      position: absolute; right: 14px; bottom: 122px; width: 340px;
      max-height: min(72vh, 660px); display: flex; flex-direction: column;
      background: rgba(12,14,18,.96); color: #e8ecf2; border: 1px solid rgba(255,255,255,.12);
      border-radius: 14px; box-shadow: 0 18px 60px rgba(0,0,0,.6);
      font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      backdrop-filter: blur(14px); overflow: hidden; pointer-events: auto;
    }
    .panel[hidden] { display: none; }
    .panel.dragover { outline: 2px dashed #43d98b; outline-offset: -3px; }
    .head { display: flex; align-items: center; gap: 8px; padding: 12px 14px 10px; flex: none; }
    .mark { width: 22px; height: 22px; border-radius: 6px; background: #fff; color: #0b0d10;
      font: 800 10px/22px -apple-system, sans-serif; text-align: center; letter-spacing: .02em; }
    .name { font-weight: 650; font-size: 13.5px; letter-spacing: .01em; }
    .spacer { flex: 1; }
    .dot { width: 7px; height: 7px; border-radius: 50%; background: #6b7280; flex: none; }
    .dot.ok { background: #43d98b; box-shadow: 0 0 8px rgba(67,217,139,.6); }
    .dot.err { background: #f87171; }
    .cc { background: #171b21; color: #9aa4b2; border: 1px solid rgba(255,255,255,.1);
      border-radius: 6px; padding: 3px 6px; font: 700 10px -apple-system, sans-serif;
      letter-spacing: .05em; cursor: pointer; }
    .cc:hover { color: #fff; }
    .cc.on { color: #9df0c0; border-color: rgba(67,217,139,.5); }
    .x { background: none; border: 0; color: #8b94a3; font-size: 18px; cursor: pointer; padding: 0 2px; line-height: 1; }
    .x:hover { color: #fff; }
    .body { padding: 2px 14px 14px; overflow-y: auto; min-height: 0; }
    .title { color: #fff; font-weight: 600; font-size: 13px; margin: 2px 0 2px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .status { color: #9aa4b2; font-size: 12px; min-height: 17px; margin-bottom: 10px; }
    .status.err { color: #fca5a5; }
    .notice { display: flex; gap: 8px; align-items: center; justify-content: space-between;
      background: rgba(248,113,113,.12); border: 1px solid rgba(248,113,113,.35);
      color: #fecaca; border-radius: 8px; padding: 7px 9px; font-size: 12px; margin: 4px 0 8px; }
    .notice[hidden] { display: none; }
    .seg { display: flex; gap: 4px; background: #151a21; border: 1px solid rgba(255,255,255,.1);
           border-radius: 9px; padding: 3px; margin: 4px 0 6px; }
    .segbtn { flex: 1; background: none; border: 0; color: #9aa4b2; font: 600 12px -apple-system, sans-serif;
              padding: 6px 4px; border-radius: 7px; cursor: pointer; }
    .segbtn.on { background: #e8ecf2; color: #0b0d10; }
    .seg.small { margin: 0; padding: 2px; flex: 1; }
    .seg.small .segbtn { font-size: 11px; padding: 4px 2px; }
    .seghint { color: #6b7280; font-size: 11px; margin-bottom: 8px; min-height: 14px;
      display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
    .row { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
    .row.tight { margin: 0; }
    label { color: #9aa4b2; font-size: 12px; }
    select, input[type="text"], input[type="search"] {
      background: #1a1e25; color: #e8ecf2; border: 1px solid rgba(255,255,255,.12);
      border-radius: 8px; padding: 6px 8px; font: 12px -apple-system, sans-serif; outline: none;
      min-width: 0;
    }
    select { flex: 1; }
    input:focus, select:focus { border-color: rgba(67,217,139,.55); }
    input[type="range"] { accent-color: #43d98b; flex: 1; min-width: 0; }
    .check { display: flex; align-items: center; gap: 7px; color: #cbd3df; font-size: 12px; cursor: pointer; }
    .check input { accent-color: #43d98b; }
    .go {
      width: 100%; margin-top: 10px; padding: 9px 10px; border-radius: 9px; border: 0;
      background: #e8ecf2; color: #0b0d10; font: 650 12.5px -apple-system, sans-serif;
      cursor: pointer; letter-spacing: .01em;
    }
    .go:hover { background: #fff; }
    .go:disabled { opacity: .5; cursor: default; }
    .go.cancel { background: #f87171; color: #1b0b0b; }
    .bar { height: 3px; border-radius: 2px; background: rgba(255,255,255,.08); overflow: hidden; margin: 10px 0 2px; }
    .bar > i { display: block; height: 100%; width: 0; background: #43d98b; transition: width .4s ease; }
    .meta { color: #6b7280; font-size: 11px; margin-top: 8px; word-break: break-word; }
    .tools, .timing { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }
    .mini {
      background: #171b21; color: #cbd3df; border: 1px solid rgba(255,255,255,.1);
      border-radius: 7px; padding: 4px 8px; font: 11px -apple-system, sans-serif; cursor: pointer;
    }
    .mini:hover { background: #1f242c; }
    .mini:disabled { opacity: .45; cursor: default; }
    .mini.on { border-color: rgba(67,217,139,.5); color: #9df0c0; }
    .mini[hidden] { display: none; }
    .searchbox { margin-top: 8px; }
    .searchbox[hidden] { display: none; }
    .search-results { display: flex; flex-direction: column; gap: 4px; margin-top: 6px;
      max-height: 140px; overflow-y: auto; }
    .cand { text-align: left; background: #171b21; color: #cbd3df; border: 1px solid rgba(255,255,255,.1);
      border-radius: 7px; padding: 6px 8px; font: 12px -apple-system, sans-serif; cursor: pointer;
      display: flex; justify-content: space-between; gap: 8px; }
    .cand:hover { background: #1f242c; }
    .cand:disabled { opacity: .5; cursor: default; }
    .cand-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .cand-year { color: #6b7280; flex: none; }
    .strip-toggles { display: flex; gap: 5px; align-items: center; margin-top: 8px; }
    .count { margin-left: auto; color: #6b7280; font-size: 11px; }
    .style-strip { margin-top: 8px; padding: 8px 9px; background: rgba(255,255,255,.03);
      border: 1px solid rgba(255,255,255,.08); border-radius: 9px; }
    .style-strip[hidden] { display: none; }
    .srow { display: flex; align-items: center; gap: 8px; margin: 6px 0; }
    .slabel { color: #9aa4b2; font-size: 11px; width: 82px; flex: none; }
    .slabel em { font-style: normal; color: #e8ecf2; }
    .transcript { margin-top: 8px; }
    .transcript[hidden] { display: none; }
    .tbar { display: flex; gap: 6px; align-items: center; }
    .tbar input { flex: 1; }
    .tcount { color: #6b7280; font-size: 11px; white-space: nowrap; }
    .tlist { margin-top: 6px; max-height: 190px; overflow-y: auto;
      border: 1px solid rgba(255,255,255,.08); border-radius: 8px; background: #0e1116; }
    .tcue { display: flex; gap: 8px; width: 100%; text-align: left; background: none; border: 0;
      border-bottom: 1px solid rgba(255,255,255,.06); padding: 7px 8px; color: #e8ecf2;
      cursor: pointer; font: 12px/1.35 -apple-system, sans-serif; align-items: flex-start; }
    .tcue:last-child { border-bottom: 0; }
    .tcue:hover { background: #151a21; }
    .tcue.on { background: rgba(67,217,139,.13); box-shadow: inset 2px 0 0 #43d98b; }
    .tcue .ts { flex: none; color: #6b7280; font-variant-numeric: tabular-nums;
      font-size: 11px; padding-top: 1px; min-width: 36px; }
    .ttext { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
    .ttext .tt { color: #e8ecf2; }
    .ttext .tx { color: #9aa4b2; font-size: 11px; }
    .tempty { color: #6b7280; font-size: 12px; padding: 10px; text-align: center; }
    .foot { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-top: 10px; }
    a { color: #9fb4d0; }
  `;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function mk(tag, cls, text, name) {
    const node = el(tag, cls, text);
    if (name) node.setAttribute('data-el', name);
    return node;
  }

  function btn(cls, text, name, title) {
    const node = mk('button', cls, text, name);
    node.type = 'button';
    if (title) node.title = title;
    return node;
  }

  function clamp(n, lo, hi) {
    n = Number(n);
    if (!isFinite(n)) n = lo;
    return Math.max(lo, Math.min(hi, n));
  }

  function q(name) {
    return S.root ? S.root.querySelector('[data-el="' + name + '"]') : null;
  }

  function requireTrusted(e) {
    try {
      if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.id) {
        if (e && e.isTrusted === false) return false;
      }
    } catch (err) { /* noop */ }
    return true;
  }

  function makeApiError(message, status, payload) {
    const err = new Error(message || 'Request failed');
    err.status = status || 0;
    if (payload) err.payload = payload;
    return err;
  }

  // All engine traffic goes through the background worker when running as an
  // extension: an HTTPS page cannot fetch http://127.0.0.1 directly.
  function api(path, opts) {
    opts = opts || {};
    return new Promise(function (resolve, reject) {
      let routed = false;
      try {
        if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.sendMessage) {
          routed = true;
          chrome.runtime.sendMessage({
            type: 'allsubs:api',
            path: path,
            backend: cfg.backend,
            method: opts.method || 'GET',
            body: opts.body || null
          }, function (resp) {
            try {
              if (chrome.runtime.lastError) {
                return reject(makeApiError(chrome.runtime.lastError.message, 0));
              }
            } catch (err) { /* noop */ }
            if (!resp) return reject(makeApiError('no response from engine proxy', 0));
            if (!resp.ok) {
              const payload = resp.data && typeof resp.data === 'object' ? resp.data : null;
              const message = (payload && payload.error) || resp.error ||
                (typeof resp.data === 'string' && resp.data ? resp.data : 'engine ' + resp.status);
              return reject(makeApiError(message, resp.status || 0, resp));
            }
            resolve(resp.data);
          });
        }
      } catch (e) { routed = false; }
      if (routed) return;
      const init = { cache: 'no-store', method: opts.method || 'GET' };
      if (opts.body) {
        init.headers = { 'Content-Type': 'application/json' };
        init.body = JSON.stringify(opts.body);
      }
      fetch(cfg.backend + path, init)
        .then(function (r) {
          return r.text().then(function (text) {
            let data = text;
            try { data = JSON.parse(text); } catch (e) { /* plain text */ }
            if (!r.ok) {
              const msg = (data && data.error) ||
                (typeof data === 'string' && data ? data : 'engine ' + r.status);
              throw makeApiError(msg, r.status, { data: data, text: text, status: r.status });
            }
            return data;
          });
        })
        .then(resolve)
        .catch(reject);
    });
  }

  function openOptions() {
    try {
      if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.openOptionsPage) {
        chrome.runtime.openOptionsPage();
        return;
      }
      if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.getURL) {
        window.open(chrome.runtime.getURL('options.html'), '_blank');
      }
    } catch (e) { /* noop */ }
  }

  function youtubeId() {
    try {
      const u = new URL(location.href);
      const host = u.hostname.replace(/^www\.|^m\./, '');
      if (host === 'youtube.com' || host === 'youtube-nocookie.com') {
        if (u.pathname.startsWith('/shorts/')) return u.pathname.split('/')[2] || '';
        if (u.pathname.startsWith('/embed/')) return u.pathname.split('/')[2] || '';
        return u.searchParams.get('v') || '';
      }
      if (host === 'youtu.be') return u.pathname.slice(1).split('/')[0] || '';
    } catch (e) { /* noop */ }
    return '';
  }

  function videoOffsetKey() {
    const v = youtubeId();
    return location.origin + location.pathname + (v ? '?v=' + v : '');
  }

  function computeMediaKey(video) {
    const v = youtubeId();
    const src = video && video.currentSrc ? video.currentSrc : '';
    return location.origin + location.pathname + (v ? '?v=' + v : '') + '|' + src;
  }

  function currentMediaKey() {
    return computeMediaKey(S.video);
  }

  // ------------------------------------------------------------ UI

  function buildUI() {
    if (S.host) return;
    const host = el('div');
    host.setAttribute('data-allsubs-ui', '1');
    host.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;';
    const root = host.attachShadow({ mode: 'open' });
    const style = el('style');
    style.textContent = CSS;

    const launch = btn('launcher', 'AS', null, 'All Subs — AI captions (Alt+Shift+A)');
    launch.addEventListener('click', function (e) {
      e.stopPropagation();
      togglePanel();
    });

    const panel = mk('div', 'panel', null, null);
    panel.hidden = true;

    // Header
    const head = el('div', 'head');
    const mark = el('div', 'mark', 'AS');
    const name = el('div', 'name', 'All Subs');
    const spacer = el('div', 'spacer');
    const dot = mk('div', 'dot', null, 'dot');
    dot.title = 'engine';
    const ccBtn = btn('cc on', 'CC', 'cc', 'Show or hide captions (Alt+Shift+C)');
    ccBtn.setAttribute('aria-pressed', 'true');
    const closeBtn = btn('x', '×', 'close', 'Close');
    head.append(mark, name, spacer, dot, ccBtn, closeBtn);

    const body = el('div', 'body');
    const titleEl = mk('div', 'title', 'No video selected', 'title');
    const statusEl = mk('div', 'status', 'Ready.', 'status');
    statusEl.setAttribute('role', 'status');

    const notice = mk('div', 'notice', null, 'notice');
    notice.hidden = true;
    const noticeText = mk('span', '', '', 'notice-text');
    const noticeSettings = btn('mini', 'Open Settings', 'notice-settings');
    notice.append(noticeText, noticeSettings);

    const seg = mk('div', 'seg', null, 'seg');
    const modeLocal = btn('segbtn on', 'This Mac');
    modeLocal.setAttribute('data-mode', 'local');
    const modeCloud = btn('segbtn', 'Cloud');
    modeCloud.setAttribute('data-mode', 'cloud');
    seg.append(modeLocal, modeCloud);

    const seghint = el('div', 'seghint');
    const seghintText = mk('span', '', 'Transcribes with whisper on this Mac. Nothing leaves it.', 'seghint-text');
    const openSettingsHint = btn('mini', 'Open Settings', 'open-settings-hint');
    openSettingsHint.hidden = true;
    seghint.append(seghintText, openSettingsHint);

    const langRow = el('div', 'row');
    const langLabel = el('label', '', 'Captions in');
    const langSel = mk('select', '', null, 'lang');
    langSel.id = 'allsubs-lang-' + Math.random().toString(36).slice(2, 8);
    langLabel.setAttribute('for', langSel.id);
    LANGS.forEach(function (pair) {
      const o = document.createElement('option');
      o.value = pair[0];
      o.textContent = pair[1];
      langSel.appendChild(o);
    });
    langRow.append(langLabel, langSel);

    const deepRow = el('div', 'row');
    const deepLabel = el('label', 'check');
    const deepBox = mk('input', '', null, 'deep');
    deepBox.type = 'checkbox';
    deepLabel.append(deepBox, el('span', '', ' Deep read (the model watches the whole film first)'));
    deepRow.appendChild(deepLabel);

    const localRow = el('div', 'row');
    const localLabel = el('label', 'check');
    const localBox = mk('input', '', null, 'local');
    localBox.type = 'checkbox';
    localLabel.append(localBox, el('span', '', ' Translate offline on this Mac (4B model, slower)'));
    localRow.appendChild(localLabel);

    const goBtn = btn('go', 'Caption this video', 'go');
    const bar = el('div', 'bar');
    const barFill = mk('i', '', '', 'bar');
    bar.appendChild(barFill);
    const metaEl = mk('div', 'meta', '', 'meta');

    // Recovery & power controls
    const tools = el('div', 'tools');
    const useAiBtn = btn('mini', 'Use AI instead', 'useAi');
    useAiBtn.hidden = true;
    const refineBtn = btn('mini', 'Refine', 'refine', 'Whole-film synopsis + glossary pass');
    refineBtn.hidden = true;
    const wrongFilmBtn = btn('mini', 'Wrong film?', 'wrongFilm');
    wrongFilmBtn.setAttribute('aria-expanded', 'false');
    const loadFileBtn = btn('mini', 'Load .srt/.vtt', 'loadFile', 'Import a local subtitle file');
    const fileInput = mk('input', '', null, 'fileInput');
    fileInput.type = 'file';
    fileInput.accept = '.srt,.vtt,text/vtt,application/x-subrip';
    fileInput.hidden = true;
    tools.append(useAiBtn, refineBtn, wrongFilmBtn, loadFileBtn, fileInput);

    const searchBox = mk('div', 'searchbox', null, 'searchBox');
    searchBox.hidden = true;
    const srow = el('div', 'row tight');
    const searchInput = mk('input', '', null, 'searchInput');
    searchInput.type = 'text';
    searchInput.placeholder = 'title / year / tt...';
    searchInput.autocomplete = 'off';
    const searchGo = btn('mini', 'Search', 'searchGo');
    srow.append(searchInput, searchGo);
    const searchResults = mk('div', 'search-results', null, 'searchResults');
    searchBox.append(srow, searchResults);

    // Timing bar
    const timing = el('div', 'timing');
    const minus5 = btn('mini', '−0.5s', 'minus5');
    const minus = btn('mini', '−0.1s', 'minus');
    const plus = btn('mini', '+0.1s', 'plus');
    const plus5 = btn('mini', '+0.5s', 'plus5');
    const resetOffsetBtn = btn('mini', '0s', 'resetOffset');
    resetOffsetBtn.hidden = true;
    const syncBtn = btn('mini', 'Check sync', 'sync');
    const undoSyncBtn = btn('mini', 'Undo sync', 'undoSync');
    undoSyncBtn.hidden = true;
    timing.append(minus5, minus, plus, plus5, resetOffsetBtn, syncBtn, undoSyncBtn);

    // Collapsible strips
    const stripToggles = el('div', 'strip-toggles');
    const styleToggle = btn('mini', 'Style', 'styleToggle');
    styleToggle.setAttribute('aria-expanded', 'false');
    const transcriptToggle = btn('mini', 'Transcript', 'transcriptToggle');
    transcriptToggle.setAttribute('aria-expanded', 'false');
    transcriptToggle.hidden = true;
    const cueCount = mk('span', 'count', '', 'cueCount');
    stripToggles.append(styleToggle, transcriptToggle, cueCount);

    const styleStrip = mk('div', 'style-strip', null, 'styleStrip');
    styleStrip.hidden = true;

    function styleRow(labelText) {
      const row = el('div', 'srow');
      const lab = el('span', 'slabel', labelText);
      row.appendChild(lab);
      return row;
    }

    const bgRow = styleRow('Background');
    const bgSeg = el('div', 'seg small');
    [['pill', 'Pill'], ['outline', 'Outline'], ['box', 'Box']].forEach(function (pair) {
      const b = btn('segbtn', pair[1]);
      b.setAttribute('data-bg', pair[0]);
      bgSeg.appendChild(b);
    });
    bgRow.appendChild(bgSeg);
    styleStrip.appendChild(bgRow);

    const sizeRow = styleRow('Size');
    const sizeSeg = el('div', 'seg small');
    [['0.85', 'S'], ['1', 'M'], ['1.2', 'L'], ['1.4', 'XL']].forEach(function (pair) {
      const b = btn('segbtn', pair[1]);
      b.setAttribute('data-size', pair[0]);
      sizeSeg.appendChild(b);
    });
    sizeRow.appendChild(sizeSeg);
    styleStrip.appendChild(sizeRow);

    const posRow = styleRow('');
    const posLabel = el('span', 'slabel', 'Position ');
    const posVal = mk('em', '', '7.5%', 'posVal');
    posLabel.appendChild(posVal);
    posRow.appendChild(posLabel);
    const posRange = mk('input', '', null, 'posRange');
    posRange.type = 'range';
    posRange.min = '3';
    posRange.max = '25';
    posRange.step = '0.5';
    posRow.appendChild(posRange);
    styleStrip.appendChild(posRow);

    const biRow = styleRow('Bilingual');
    const biBtn = btn('mini on', 'Bilingual', 'bilingual');
    biBtn.setAttribute('aria-pressed', 'true');
    const biPosSeg = el('div', 'seg small');
    [['above', 'Above'], ['below', 'Below']].forEach(function (pair) {
      const b = btn('segbtn', pair[1]);
      b.setAttribute('data-pos', pair[0]);
      biPosSeg.appendChild(b);
    });
    biRow.append(biBtn, biPosSeg);
    styleStrip.appendChild(biRow);

    // Interactive transcript drawer
    const transcript = mk('div', 'transcript', null, 'transcript');
    transcript.hidden = true;
    const tbar = el('div', 'tbar');
    const tSearch = mk('input', '', null, 'tSearch');
    tSearch.type = 'search';
    tSearch.placeholder = 'Search transcript…';
    tSearch.autocomplete = 'off';
    const tCount = mk('span', 'tcount', '', 'tCount');
    tbar.append(tSearch, tCount);
    const tList = mk('div', 'tlist', null, 'tList');
    transcript.append(tbar, tList);

    const foot = el('div', 'foot');
    const exportVttBtn = btn('mini', 'Export .vtt', 'exportVtt');
    exportVttBtn.disabled = true;
    const exportSrtBtn = btn('mini', 'Export .srt', 'exportSrt');
    exportSrtBtn.disabled = true;
    const settingsBtn = btn('mini', 'Settings', 'settings');
    foot.append(exportVttBtn, exportSrtBtn, settingsBtn);

    body.append(
      titleEl, statusEl, notice, seg, seghint, langRow, deepRow, localRow,
      goBtn, bar, metaEl, tools, searchBox, timing, stripToggles, styleStrip,
      transcript, foot
    );
    panel.append(head, body);

    root.appendChild(style);
    root.appendChild(launch);
    root.appendChild(panel);
    document.documentElement.appendChild(host);

    S.host = host;
    S.root = root;
    S.panel = panel;
    S.launch = launch;

    // Events
    closeBtn.addEventListener('click', function () { togglePanel(false); });
    ccBtn.addEventListener('click', function () { toggleCaptions(); });
    noticeSettings.addEventListener('click', openOptions);
    openSettingsHint.addEventListener('click', openOptions);
    settingsBtn.addEventListener('click', openOptions);

    langSel.addEventListener('change', function () {
      cfg.target = langSel.value;
      saveCfg();
      paintConfig();
    });
    deepBox.addEventListener('change', function () {
      cfg.deep = deepBox.checked;
      saveCfg();
    });
    localBox.addEventListener('change', function () {
      cfg.local = localBox.checked;
      saveCfg();
    });

    goBtn.addEventListener('click', function (e) {
      if (!requireTrusted(e)) return;
      if (isJobActive()) cancelJob(e);
      else startJob(false, null, e);
    });

    seg.querySelectorAll('.segbtn[data-mode]').forEach(function (b) {
      b.addEventListener('click', function (e) {
        if (!requireTrusted(e)) return;
        const mode = b.getAttribute('data-mode');
        if (mode === 'cloud' && !cfg.cloudAuthorized) {
          S.cloudHint = true;
          paintConfig();
          setStatus(CLOUD_AUTH_HINT, true);
          showNotice(CLOUD_AUTH_HINT);
          return;
        }
        S.cloudHint = false;
        cfg.mode = mode;
        saveCfg();
        paintConfig();
        hideNotice();
        checkHealth();
      });
    });

    useAiBtn.addEventListener('click', function (e) {
      if (!requireTrusted(e)) return;
      if (S.busy) return;
      stopPolling();
      S.job = null;
      S.jobStatus = '';
      S.jobTitle = '';
      S.cues = [];
      S.total = 0;
      S.version = -1;
      S.pass2 = false;
      S.canUndoAlign = false;
      S.localFile = false;
      S.fileName = '';
      S.track = null;
      S.usage = null;
      S.source = '';
      S.lang = '';
      if (S.overlay) {
        S.overlay.setCues([]);
        S.overlay.setBadge('');
      }
      renderTranscript();
      paintConfig();
      startJob(true, null, e);
    });

    refineBtn.addEventListener('click', function (e) { refineJob(e); });
    wrongFilmBtn.addEventListener('click', function () {
      S.searchOpen = !S.searchOpen;
      paintConfig();
      if (S.searchOpen) setTimeout(function () { try { searchInput.focus(); } catch (err) {} }, 0);
    });
    loadFileBtn.addEventListener('click', function () { fileInput.click(); });
    fileInput.addEventListener('change', function () {
      const file = fileInput.files && fileInput.files[0];
      if (file) importFile(file);
      fileInput.value = '';
    });

    searchGo.addEventListener('click', function (e) { runSearch(e); });
    searchInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        runSearch(e);
      }
    });
    searchInput.addEventListener('input', function () {
      S.searchInputValue = searchInput.value;
    });

    minus5.addEventListener('click', function () { adjustOffset(-0.5); });
    minus.addEventListener('click', function () { adjustOffset(-0.1); });
    plus.addEventListener('click', function () { adjustOffset(0.1); });
    plus5.addEventListener('click', function () { adjustOffset(0.5); });
    resetOffsetBtn.addEventListener('click', function () { resetOffset(); });
    syncBtn.addEventListener('click', function (e) { checkSync(e); });
    undoSyncBtn.addEventListener('click', function (e) { undoAlign(e); });

    styleToggle.addEventListener('click', function () {
      S.styleOpen = !S.styleOpen;
      paintConfig();
    });
    transcriptToggle.addEventListener('click', function () {
      S.transcriptOpen = !S.transcriptOpen;
      paintConfig();
      if (S.transcriptOpen) renderTranscript();
      updateTranscriptHighlight();
    });

    styleStrip.querySelectorAll('[data-bg]').forEach(function (b) {
      b.addEventListener('click', function () {
        cfg.bgStyle = b.getAttribute('data-bg');
        applyOverlayStyle();
        paintConfig();
        saveCfg();
      });
    });
    styleStrip.querySelectorAll('[data-size]').forEach(function (b) {
      b.addEventListener('click', function () {
        cfg.fontScale = parseFloat(b.getAttribute('data-size'));
        applyOverlayStyle();
        paintConfig();
        saveCfg();
      });
    });
    posRange.addEventListener('input', function () {
      const v = parseFloat(posRange.value);
      cfg.bottomPct = isFinite(v) ? v : 7.5;
      applyOverlayStyle();
      paintConfig();
      saveCfgSoon();
    });
    posRange.addEventListener('change', function () {
      saveCfg();
    });
    biBtn.addEventListener('click', function () {
      cfg.bilingual = !cfg.bilingual;
      applyOverlayBilingual();
      paintConfig();
      saveCfg();
    });
    biPosSeg.querySelectorAll('[data-pos]').forEach(function (b) {
      b.addEventListener('click', function () {
        cfg.bilingualPos = b.getAttribute('data-pos');
        applyOverlayStyle();
        paintConfig();
        saveCfg();
      });
    });

    tSearch.addEventListener('input', function () {
      S.transcriptQuery = tSearch.value;
      renderTranscript();
    });

    exportVttBtn.addEventListener('click', function () { exportCues('vtt'); });
    exportSrtBtn.addEventListener('click', function () { exportCues('srt'); });

    // Drag-and-drop subtitle upload onto the panel.
    panel.addEventListener('dragenter', function (e) {
      e.preventDefault();
      panel.classList.add('dragover');
    });
    panel.addEventListener('dragover', function (e) {
      e.preventDefault();
      try { if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'; } catch (err) {}
      panel.classList.add('dragover');
    });
    panel.addEventListener('dragleave', function (e) {
      if (e.target === panel || !panel.contains(e.relatedTarget)) {
        panel.classList.remove('dragover');
      }
    });
    panel.addEventListener('drop', function (e) {
      e.preventDefault();
      e.stopPropagation();
      panel.classList.remove('dragover');
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) importFile(file);
    });

    paintConfig();
    checkHealth();
  }

  let cfgSaveTimer = 0;

  function saveCfg() {
    if (cfgSaveTimer) { clearTimeout(cfgSaveTimer); cfgSaveTimer = 0; }
    try {
      const out = {};
      CONTENT_SAVE_KEYS.forEach(function (k) {
        if (cfg[k] !== undefined) out[k] = cfg[k];
      });
      chrome.storage.sync.set(out);
    } catch (e) { /* noop */ }
  }

  function saveCfgSoon() {
    if (cfgSaveTimer) clearTimeout(cfgSaveTimer);
    cfgSaveTimer = setTimeout(saveCfg, 180);
  }

  function applyOverlayStyle() {
    if (!S.overlay) return;
    S.overlay.setStyle({
      fontScale: clamp(cfg.fontScale, 0.75, 1.5),
      bottomPct: clamp(cfg.bottomPct, 3, 25),
      bgStyle: cfg.bgStyle,
      bilingualPos: cfg.bilingualPos
    });
  }

  function applyOverlayBilingual() {
    if (S.overlay) S.overlay.setBilingual(!!cfg.bilingual);
  }

  function setStatus(text, isErr) {
    if (!S.root) return;
    const node = q('status');
    if (!node) return;
    node.textContent = text || '';
    node.classList.toggle('err', !!isErr);
  }

  function setProgress(p) {
    if (!S.root) return;
    const node = q('bar');
    if (!node) return;
    node.style.width = Math.round(clamp(p, 0, 1) * 100) + '%';
  }

  function setEngine(ok) {
    if (!S.root) return;
    const dot = q('dot');
    if (!dot) return;
    dot.classList.toggle('ok', ok === true);
    dot.classList.toggle('err', ok === false);
    dot.title = ok ? 'Local engine connected' : 'Local engine offline';
  }

  function showNotice(text) {
    if (!S.root) return;
    const n = q('notice');
    const t = q('notice-text');
    if (t) t.textContent = text || '';
    if (n) n.hidden = false;
  }

  function hideNotice() {
    if (!S.root) return;
    const n = q('notice');
    if (n) n.hidden = true;
  }

  function onApiError(err, prefix) {
    const status = err && err.status;
    if (status === 401) {
      setStatus(PAIRING_ERROR, true);
      showNotice(PAIRING_ERROR);
      return;
    }
    const msg = err && err.message ? err.message : 'Request failed';
    setStatus((prefix ? prefix + ': ' : '') + msg, true);
    if (/settings|authori[sz]|pairing|token/i.test(msg)) showNotice(msg);
    else hideNotice();
  }

  function provenanceLabel(track) {
    if (!track) return '';
    const kind = track.kind || '';
    let provider = track.provider || '';
    if (provider && typeof provider === 'string') {
      provider = provider.charAt(0).toUpperCase() + provider.slice(1);
    }
    if (kind === 'library') return 'library' + (provider ? ' · ' + provider : '');
    if (kind === 'native') return 'official';
    if (kind === 'youtube') return 'YouTube';
    if (kind === 'cloud') return 'Cloud AI';
    if (kind === 'asr') return 'AI';
    if (kind === 'imported') return 'imported';
    return '';
  }

  function provenanceFromSource(source) {
    if (source === 'native') return 'official';
    if (source === 'youtube') return 'YouTube';
    if (source === 'cloud') return 'Cloud AI';
    if (source === 'asr') return 'AI';
    if (source === 'wyzie') return 'library';
    if (source === 'imported') return 'imported';
    return '';
  }

  function metaText() {
    const parts = [];
    if (S.jobTitle) parts.push(S.jobTitle);
    if (S.localFile) {
      parts.push('imported');
      if (S.fileName) parts.push(S.fileName);
    } else {
      const label = provenanceLabel(S.track) || provenanceFromSource(S.source);
      if (label) parts.push(label);
    }
    const lang = (S.track && S.track.lang) || S.lang || '';
    if (lang) parts.push('lang ' + lang);
    if (S.track && S.track.note && !S.localFile) parts.push(S.track.note);
    if (S.cues.length) parts.push(S.cues.length + ' cues');
    else if (S.total) parts.push(S.total + ' cues');
    const usd = S.usage ? Number(S.usage.estimated_usd) : 0;
    if (usd >= 0.0005) parts.push('~$' + usd.toFixed(3));
    if (S.pass2) parts.push('whole-film pass done');
    return parts.filter(Boolean).join(' · ');
  }

  function updateTitle() {
    const node = q('title');
    if (!node) return;
    node.textContent = S.video ? (document.title || 'This page') : 'No video found';
  }

  function isJobActive() {
    if (!S.job) return false;
    return ['done', 'error', 'cancelled'].indexOf(S.jobStatus) === -1;
  }

  function isSameLanguage() {
    const target = String(cfg.target || 'en').toLowerCase().split('-')[0];
    const src = String(S.lang || (S.track && S.track.lang) || '').toLowerCase().split('-')[0];
    if (!src || src === 'auto') return false;
    return src === target;
  }

  function paintConfig() {
    if (!S.root) return;
    updateTitle();
    const langSel = q('lang');
    if (langSel && langSel.value !== cfg.target) langSel.value = cfg.target;
    const deepBox = q('deep');
    if (deepBox) deepBox.checked = !!cfg.deep;
    const localBox = q('local');
    if (localBox) localBox.checked = !!cfg.local;

    const activeMode = (cfg.mode === 'cloud' && cfg.cloudAuthorized) ? 'cloud' : 'local';
    S.root.querySelectorAll('.segbtn[data-mode]').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-mode') === activeMode);
    });

    const cloudBlocked = !!S.cloudHint || (cfg.mode === 'cloud' && !cfg.cloudAuthorized);
    const hintText = q('seghint-text');
    if (hintText) {
      hintText.textContent = cloudBlocked
        ? CLOUD_AUTH_HINT
        : (cfg.mode === 'cloud'
          ? 'One multimodal call per chunk. Fastest; audio leaves this Mac (~$0.30/film).'
          : 'Transcribes with whisper on this Mac. Audio stays local; cue text translated.');
    }
    const openSettingsHint = q('open-settings-hint');
    if (openSettingsHint) openSettingsHint.hidden = !cloudBlocked;

    const ccBtn = q('cc');
    if (ccBtn) {
      ccBtn.classList.toggle('on', !!S.captionsVisible);
      ccBtn.setAttribute('aria-pressed', S.captionsVisible ? 'true' : 'false');
    }

    const goBtn = q('go');
    if (goBtn) {
      const active = isJobActive();
      goBtn.textContent = active ? 'Cancel job' : 'Caption this video';
      goBtn.disabled = S.busy && !active;
      goBtn.classList.toggle('cancel', active);
    }

    const styleToggle = q('styleToggle');
    if (styleToggle) styleToggle.setAttribute('aria-expanded', S.styleOpen ? 'true' : 'false');
    const styleStrip = q('styleStrip');
    if (styleStrip) styleStrip.hidden = !S.styleOpen;
    styleToggle && styleToggle.classList.toggle('on', S.styleOpen);

    const bg = cfg.bgStyle === 'outline' || cfg.bgStyle === 'box' ? cfg.bgStyle : 'pill';
    S.root.querySelectorAll('[data-bg]').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-bg') === bg);
    });
    const scale = clamp(cfg.fontScale, 0.75, 1.5);
    S.root.querySelectorAll('[data-size]').forEach(function (b) {
      b.classList.toggle('on', Math.abs(parseFloat(b.getAttribute('data-size')) - scale) < 0.06);
    });
    const bottomPct = clamp(cfg.bottomPct, 3, 25);
    const posRange = q('posRange');
    if (posRange && String(posRange.value) !== String(bottomPct)) posRange.value = String(bottomPct);
    const posVal = q('posVal');
    if (posVal) posVal.textContent = (Math.round(bottomPct * 10) / 10) + '%';

    const biBtn = q('bilingual');
    if (biBtn) {
      biBtn.classList.toggle('on', !!cfg.bilingual);
      biBtn.setAttribute('aria-pressed', cfg.bilingual ? 'true' : 'false');
    }
    const pos = cfg.bilingualPos === 'below' ? 'below' : 'above';
    S.root.querySelectorAll('[data-pos]').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-pos') === pos);
    });

    const resetOffsetBtn = q('resetOffset');
    if (resetOffsetBtn) {
      resetOffsetBtn.hidden = !(cfg.offset && Math.abs(cfg.offset) >= 0.05);
    }
    const undoSyncBtn = q('undoSync');
    if (undoSyncBtn) undoSyncBtn.hidden = !S.canUndoAlign;
    const syncBtn = q('sync');
    if (syncBtn) syncBtn.disabled = !S.job || S.localFile || S.alignBusy;

    const useAiBtn = q('useAi');
    if (useAiBtn) {
      const kind = S.track && S.track.kind;
      const retrieved = !!(kind && kind !== 'asr' && kind !== 'cloud' && kind !== 'imported' && S.cues.length);
      useAiBtn.hidden = !retrieved;
    }
    const refineBtn = q('refine');
    if (refineBtn) {
      const canRefine = !!(S.job && S.jobStatus === 'done' && !S.pass2 && !S.localFile && !isSameLanguage());
      refineBtn.hidden = !canRefine;
    }

    const wrongFilmBtn = q('wrongFilm');
    if (wrongFilmBtn) wrongFilmBtn.setAttribute('aria-expanded', S.searchOpen ? 'true' : 'false');
    const searchBox = q('searchBox');
    if (searchBox) searchBox.hidden = !S.searchOpen;

    const transcriptToggle = q('transcriptToggle');
    if (transcriptToggle) {
      transcriptToggle.hidden = !S.cues.length;
      transcriptToggle.setAttribute('aria-expanded', S.transcriptOpen ? 'true' : 'false');
      transcriptToggle.classList.toggle('on', S.transcriptOpen);
    }
    const transcript = q('transcript');
    if (transcript) transcript.hidden = !(S.transcriptOpen && S.cues.length);
    const cueCount = q('cueCount');
    if (cueCount) cueCount.textContent = S.cues.length ? (S.cues.length + (S.cues.length === 1 ? ' cue' : ' cues')) : '';

    const exportVttBtn = q('exportVtt');
    if (exportVttBtn) exportVttBtn.disabled = !S.cues.length;
    const exportSrtBtn = q('exportSrt');
    if (exportSrtBtn) exportSrtBtn.disabled = !S.cues.length;

    const metaEl = q('meta');
    if (metaEl) metaEl.textContent = metaText();
  }

  async function checkHealth() {
    const myGen = S.gen;
    try {
      const d = await api('/health');
      if (myGen !== S.gen) return false;
      setEngine(!!d.ok);
      hideNotice();
      const caps = d.capabilities && typeof d.capabilities === 'object' ? d.capabilities : {};
      const localAvailable = typeof d.local === 'boolean'
        ? d.local
        : (typeof caps.local === 'boolean' ? caps.local : true);
      const hasModel = typeof d.model === 'boolean'
        ? d.model
        : !!(caps.local === true || caps.local_asr === true || caps.whisper === true);
      const hasTranslationKey = typeof d.deepseek_key === 'boolean'
        ? d.deepseek_key
        : !!caps.translation;
      const hasCloudKey = typeof d.cloud_key === 'boolean' ? d.cloud_key : !!caps.cloud;
      const localBox = q('local');
      if (localBox) {
        const tooSmall = d.ram_gb && d.ram_gb < 15;
        localBox.disabled = localAvailable === false || tooSmall;
        if (localBox.parentElement) {
          localBox.parentElement.title = localAvailable === false
            ? 'No local model — run ./allsubs local-model'
            : (tooSmall ? 'Offline mode needs 16 GB+ for GPU offload' : '');
        }
      }
      if (cfg.mode === 'cloud' && !cfg.cloudAuthorized) {
        setStatus(CLOUD_AUTH_HINT, true);
      } else if (cfg.mode === 'cloud' && hasCloudKey === false) {
        setStatus('Cloud mode needs an OpenRouter key — open Settings.', true);
      } else if (cfg.mode !== 'cloud' && !hasModel) {
        setStatus('Speech model missing (retrieval still works) — run ./allsubs model', true);
      } else if (cfg.mode !== 'cloud' && !cfg.local && hasTranslationKey === false) {
        setStatus('No translation key — open Settings to add one.', true);
      } else if (!S.job) {
        setStatus('Engine online — ready when you are.');
      }
      return !!d.ok;
    } catch (e) {
      if (myGen !== S.gen) return false;
      if (e && e.status === 401) {
        setEngine(false);
        onApiError(e);
        return false;
      }
      setEngine(false);
      if (!S.job) setStatus('Local engine offline — run ./allsubs start', true);
      return false;
    }
  }

  function togglePanel(force) {
    buildUI();
    S.panelOpen = force === undefined ? !S.panelOpen : !!force;
    if (S.panel) S.panel.hidden = !S.panelOpen;
    if (S.panelOpen) {
      updateTitle();
      paintConfig();
      checkHealth();
      if (S.video && S.video.duration) {
        api('/api/prefetch', {
          method: 'POST',
          body: {
            url: location.href,
            target: cfg.target,
            duration: Math.round(S.video.duration)
          }
        }).catch(function () {});
      }
    }
  }

  function toggleCaptions(force) {
    S.captionsVisible = force === undefined ? !S.captionsVisible : !!force;
    if (S.overlay) S.overlay.setEnabled(S.captionsVisible);
    paintConfig();
  }

  // ------------------------------------------------------------ offsets

  function loadOffset() {
    const myGen = S.gen;
    const key = videoOffsetKey();
    try {
      chrome.storage.local.get({ offsets: {} }, function (v) {
        if (myGen !== S.gen || key !== videoOffsetKey()) return;
        const offsets = (v && v.offsets) || {};
        let saved = offsets[key];
        if (typeof saved !== 'number') saved = offsets[location.hostname];
        if (typeof saved !== 'number' || !isFinite(saved)) saved = 0;
        cfg.offset = saved;
        if (S.overlay) S.overlay.setOffset(saved);
        paintConfig();
        updateTranscriptHighlight();
      });
    } catch (e) { /* noop */ }
  }

  function persistOffset(val) {
    const key = videoOffsetKey();
    try {
      chrome.storage.local.get({ offsets: {} }, function (v) {
        const offsets = Object.assign({}, (v && v.offsets) || {});
        offsets[key] = val;
        try { chrome.storage.local.set({ offsets: offsets }); } catch (e) { /* noop */ }
      });
    } catch (e) { /* noop */ }
  }

  function adjustOffset(delta) {
    cfg.offset = Math.round(((cfg.offset || 0) + delta) * 10) / 10;
    if (S.overlay) S.overlay.setOffset(cfg.offset);
    paintConfig();
    setStatus('Shifted subtitles ' + (cfg.offset > 0 ? '+' : '') + cfg.offset.toFixed(1) + 's');
    persistOffset(cfg.offset);
    updateTranscriptHighlight();
  }

  function resetOffset() {
    cfg.offset = 0;
    if (S.overlay) S.overlay.setOffset(0);
    paintConfig();
    setStatus('Subtitle timing reset to 0.0s');
    persistOffset(0);
    updateTranscriptHighlight();
  }

  // ------------------------------------------------------------ transcript

  function cueKey(c) {
    return String(c.i) + '|' + Number(c.s);
  }

  function seekToCue(c) {
    if (!S.video) return;
    const target = Math.max(0, c.s + (cfg.offset || 0));
    try { S.video.currentTime = target; } catch (e) { /* noop */ }
    updateTranscriptHighlight();
  }

  function ensureTranscriptVisible(node) {
    const list = q('tList');
    if (!list || !node) return;
    const top = node.offsetTop;
    const bottom = top + node.offsetHeight;
    if (top < list.scrollTop) list.scrollTop = Math.max(0, top - 4);
    else if (bottom > list.scrollTop + list.clientHeight) {
      list.scrollTop = Math.max(0, bottom - list.clientHeight + 4);
    }
  }

  function renderTranscript() {
    if (!S.root) return;
    const list = q('tList');
    if (!list) return;
    const countEl = q('tCount');
    S.tKeyMap = new Map();
    S.activeTNodes = [];
    list.textContent = '';
    if (!S.cues.length) {
      if (countEl) countEl.textContent = '';
      return;
    }
    const query = (S.transcriptQuery || '').trim().toLowerCase();
    const helpers = window.AllSubsOverlay && window.AllSubsOverlay._helpers;
    let shown = 0;
    const frag = document.createDocumentFragment();
    for (let i = 0; i < S.cues.length; i++) {
      const c = S.cues[i];
      const src = String(c.x || '');
      const dst = String(c.t || '');
      if (query && src.toLowerCase().indexOf(query) < 0 && dst.toLowerCase().indexOf(query) < 0) {
        continue;
      }
      shown += 1;
      const item = el('button', 'tcue');
      item.type = 'button';
      const key = cueKey(c);
      item.setAttribute('data-key', key);
      const ts = el('span', 'ts', helpers ? helpers.formatTime(c.s) : Math.floor(c.s) + 's');
      const textWrap = el('span', 'ttext');
      if (dst && src && dst !== src) {
        textWrap.appendChild(el('span', 'tx', src));
        textWrap.appendChild(el('span', 'tt', dst));
      } else if (dst) {
        textWrap.appendChild(el('span', 'tt', dst));
      } else if (src) {
        textWrap.appendChild(el('span', 'tt', src));
      }
      item.append(ts, textWrap);
      item.addEventListener('click', function () { seekToCue(c); });
      if (S.tKeyMap) S.tKeyMap.set(key, item);
      frag.appendChild(item);
    }
    if (!shown) {
      const msg = query
        ? 'No lines match “' + S.transcriptQuery.trim() + '”.'
        : 'No cues yet.';
      frag.appendChild(el('div', 'tempty', msg));
    }
    list.appendChild(frag);
    if (countEl) {
      countEl.textContent = query
        ? (shown + ' / ' + S.cues.length)
        : (S.cues.length + (S.cues.length === 1 ? ' cue' : ' cues'));
    }
    updateTranscriptHighlight();
  }

  function updateTranscriptHighlight() {
    if (!S.root || !S.transcriptOpen || !S.video || !S.cues.length) return;
    if (S.activeTNodes && S.activeTNodes.length) {
      for (let i = 0; i < S.activeTNodes.length; i++) {
        S.activeTNodes[i].classList.remove('on');
      }
    }
    S.activeTNodes = [];
    if (!S.tKeyMap) return;
    const helpers = window.AllSubsOverlay && window.AllSubsOverlay._helpers;
    if (!helpers) return;
    const t = S.video.currentTime - (cfg.offset || 0);
    const active = helpers.findActiveCues(S.cues, t);
    for (let i = 0; i < active.length; i++) {
      const node = S.tKeyMap.get(cueKey(active[i]));
      if (node) {
        node.classList.add('on');
        S.activeTNodes.push(node);
      }
    }
    if (S.activeTNodes.length) ensureTranscriptVisible(S.activeTNodes[0]);
  }

  // ------------------------------------------------------------ export

  function exportBaseName() {
    let base = S.jobTitle ||
      (S.localFile && S.fileName ? S.fileName.replace(/\.(srt|vtt)$/i, '') : '') ||
      document.title || location.hostname || 'all-subs';
    base = String(base).replace(/\.[a-z0-9]{2,5}$/i, '')
      .replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 70);
    return base || 'all-subs';
  }

  function exportCues(format) {
    if (!S.cues.length) return;
    const helpers = window.AllSubsOverlay && window.AllSubsOverlay._helpers;
    if (!helpers) return;
    const fmt = format === 'srt' ? 'srt' : 'vtt';
    let text = '';
    try {
      text = fmt === 'srt'
        ? helpers.toSrt(S.cues, !!cfg.bilingual)
        : helpers.toVtt(S.cues, !!cfg.bilingual);
    } catch (e) {
      setStatus('Export failed: ' + (e.message || e), true);
      return;
    }
    const blob = new Blob([text], {
      type: fmt === 'srt' ? 'application/x-subrip;charset=utf-8' : 'text/vtt;charset=utf-8'
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = exportBaseName() + '.' + fmt;
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { try { URL.revokeObjectURL(url); } catch (e) {} }, 4000);
  }

  // ------------------------------------------------------------ local import

  function readFileText(file) {
    return new Promise(function (resolve, reject) {
      try {
        const reader = new FileReader();
        reader.onload = function () { resolve(String(reader.result || '')); };
        reader.onerror = function () { reject(reader.error || new Error('read failed')); };
        reader.readAsText(file);
      } catch (e) { reject(e); }
    });
  }

  function parseSubtitleText(filename, text) {
    const helpers = window.AllSubsOverlay && window.AllSubsOverlay._helpers;
    if (!helpers) return [];
    const body = String(text || '');
    const name = String(filename || '');
    if (/\.vtt$/i.test(name) || /^(?:\uFEFF)?\s*WEBVTT/i.test(body)) {
      const vtt = helpers.parseVtt(body);
      if (vtt.length || /\.vtt$/i.test(name)) return vtt;
    }
    const srt = helpers.parseSrt(body);
    if (srt.length) return srt;
    return helpers.parseVtt(body);
  }

  function applyLocalImport(cues, name) {
    S.gen += 1;
    stopPolling();
    S.job = null;
    S.localFile = true;
    S.fileName = name || 'local subtitle';
    S.jobStatus = 'done';
    S.jobTitle = '';
    S.cues = cues.slice();
    S.total = S.cues.length;
    S.version = 0;
    S.pass2 = false;
    S.canUndoAlign = false;
    S.source = 'imported';
    S.lang = '';
    S.track = { kind: 'imported', note: S.fileName, lang: '' };
    S.usage = null;
    S.alignBusy = false;
    S.busy = false;
    S.searchBusy = false;
    S.searchResults = [];
    S.searchError = '';
    S.transcriptQuery = '';
    const tSearch = q('tSearch');
    if (tSearch) tSearch.value = '';
    if (S.overlay) {
      S.overlay.setBadge('local file');
      S.overlay.setCues(S.cues);
      S.overlay.setOffset(cfg.offset || 0);
      S.overlay.setEnabled(S.captionsVisible);
    }
    if (S.launch) S.launch.classList.add('live');
    setStatus('Loaded ' + S.cues.length + ' cues from ' + S.fileName);
    setProgress(1);
    hideNotice();
    paintConfig();
    renderTranscript();
    updateTranscriptHighlight();
  }

  function importText(text, name) {
    const cues = parseSubtitleText(name || '', text);
    if (!cues.length) {
      setStatus('No cues found in that subtitle file.', true);
      return false;
    }
    applyLocalImport(cues, name || 'local subtitle');
    return true;
  }

  async function importFile(file) {
    if (!file) return;
    const lower = String(file.name || '').toLowerCase();
    if (!/\.(srt|vtt)$/.test(lower) &&
        !(file.type && /vtt|subrip/i.test(file.type))) {
      setStatus('Choose an .srt or .vtt subtitle file.', true);
      return;
    }
    const myGen = S.gen;
    let text = '';
    try {
      text = typeof file.text === 'function'
        ? await file.text()
        : await readFileText(file);
    } catch (e) {
      if (myGen !== S.gen) return;
      setStatus('Could not read ' + (file.name || 'that file') + ': ' + (e.message || e), true);
      return;
    }
    if (myGen !== S.gen) return;
    const cues = parseSubtitleText(file.name || '', text);
    if (!cues.length) {
      setStatus('No cues found in ' + (file.name || 'that file') + '.', true);
      return;
    }
    applyLocalImport(cues, file.name || 'local subtitle');
  }

  // ------------------------------------------------------------ manual search

  function renderSearchResults(errorText) {
    if (!S.root) return;
    const box = q('searchResults');
    if (!box) return;
    box.textContent = '';
    if (S.searchBusy) {
      box.appendChild(el('div', 'tempty', 'Searching providers…'));
      return;
    }
    if (errorText) {
      box.appendChild(el('div', 'tempty', errorText));
      return;
    }
    if (!S.searchResults.length) return;
    S.searchResults.forEach(function (cand) {
      if (!cand || typeof cand !== 'object') return;
      const imdb = cand.imdb_id || cand.imdb || cand.imdbId ||
        (typeof cand.id === 'string' && /^tt\d+$/i.test(cand.id) ? cand.id : '');
      const title = cand.title || cand.name || cand.label || cand.original_title || imdb || 'Untitled';
      const year = cand.year || cand.release_year || cand.releaseYear || '';
      const extra = cand.kind || cand.type || cand.note || '';
      const sub = [year, extra].filter(Boolean).join(' · ');
      const b = el('button', 'cand');
      b.type = 'button';
      b.appendChild(el('span', 'cand-title', String(title)));
      if (sub) b.appendChild(el('span', 'cand-year', String(sub)));
      b.title = imdb ? (title + ' — ' + imdb) : String(title);
      if (!imdb) b.disabled = true;
      b.addEventListener('click', function (ev) {
        startJob(false, { imdb_id: String(imdb), title: String(title) }, ev);
      });
      box.appendChild(b);
    });
  }

  async function runSearch(e) {
    if (e && e.type === 'keydown' && e.key !== 'Enter') return;
    const input = q('searchInput');
    const query = input ? input.value.trim() : '';
    if (!query) {
      S.searchResults = [];
      S.searchBusy = false;
      renderSearchResults();
      setStatus('Type a film title, year, or tt… id.', true);
      return;
    }
    const myGen = S.gen;
    S.searchBusy = true;
    S.searchResults = [];
    renderSearchResults();
    setStatus('Searching providers…');
    try {
      const d = await api('/api/providers/search', {
        method: 'POST',
        body: {
          query: query,
          title: query,
          target: cfg.target,
          duration: Math.round((S.video && S.video.duration) || 0),
          url: location.href
        }
      });
      if (myGen !== S.gen) return;
      S.searchBusy = false;
      let list = [];
      if (Array.isArray(d)) list = d;
      else if (d && typeof d === 'object') {
        list = d.results || d.matches || d.candidates || d.items || [];
      }
      if (!Array.isArray(list)) list = [];
      S.searchResults = list.filter(function (x) { return x && typeof x === 'object'; });
      if (S.searchResults.length) {
        setStatus('Found ' + S.searchResults.length + ' match' +
          (S.searchResults.length === 1 ? '' : 'es') + ' — pick one.');
        hideNotice();
        renderSearchResults();
      } else {
        const none = 'No matches for “' + query + '”. Try a title, year, or tt… id.';
        setStatus(none, true);
        renderSearchResults(none);
      }
      paintConfig();
    } catch (err) {
      if (myGen !== S.gen) return;
      S.searchBusy = false;
      S.searchResults = [];
      const msg = err && err.message ? err.message : 'Search failed';
      if (err && err.status === 401) {
        onApiError(err);
        renderSearchResults(PAIRING_ERROR);
      } else {
        setStatus('Search failed: ' + msg, true);
        renderSearchResults('Search failed: ' + msg);
        if (/settings|authori[sz]|token/i.test(msg)) showNotice(msg);
      }
      paintConfig();
    }
  }

  // ------------------------------------------------------------ job flow

  function mediaCandidate() {
    const v = S.video;
    const src = v && (v.currentSrc || v.src || '');
    if (src && /^https?:/i.test(src)) return src;
    try {
      const urls = performance.getEntriesByType('resource')
        .map(function (entry) { return entry.name; })
        .filter(function (u) { return /\.m3u8(\?|$)|\/manifest|\.mp4(\?|$)/i.test(u); });
      if (urls.length) return urls[urls.length - 1];
    } catch (e) { /* no resource timing */ }
    return null;
  }

  async function startJob(forceAi, override, e) {
    if (!requireTrusted(e)) return;
    if (S.busy) return;
    buildUI();
    if (!S.video) {
      setStatus('No video found on this page.', true);
      return;
    }
    if (cfg.mode === 'cloud' && !cfg.cloudAuthorized) {
      S.cloudHint = true;
      paintConfig();
      setStatus(CLOUD_AUTH_HINT, true);
      showNotice(CLOUD_AUTH_HINT);
      return;
    }
    const myGen = S.gen;
    S.busy = true;
    const goBtn = q('go');
    if (goBtn) goBtn.disabled = true;
    setStatus('Talking to the local engine…');
    setProgress(0.02);
    hideNotice();
    const body = {
      url: location.href,
      target: cfg.target,
      mode: cfg.deep ? 'deep' : 'fast',
      translator: cfg.local ? 'local' : 'cloud',
      asr: cfg.mode === 'cloud' ? 'cloud' : 'local',
      duration: Math.round((S.video && S.video.duration) || 0),
      media_url: mediaCandidate(),
      title: (document.title || '').slice(0, 200),
      cookies: false,
      force: !!forceAi
    };
    if (override && override.imdb_id) {
      body.imdb_id = String(override.imdb_id);
    }
    try {
      const job = await api('/api/jobs', { method: 'POST', body: body });
      if (myGen !== S.gen) return;
      S.localFile = false;
      S.fileName = '';
      S.job = job && job.id ? job.id : null;
      S.jobStatus = (job && job.status) || '';
      S.jobTitle = (job && job.title) || '';
      S.pass2 = !!(job && job.pass2);
      S.canUndoAlign = false;
      S.cues = [];
      S.total = 0;
      S.version = -1;
      S.track = (job && job.track) || null;
      S.usage = (job && job.usage) || null;
      S.source = (job && job.source) || '';
      S.lang = (job && job.lang) || '';
      if (S.overlay) {
        S.overlay.setCues([]);
        S.overlay.setBadge('');
      }
      setStatus(job && job.created ? 'Starting…' : 'Resuming existing job…');
      if (S.launch) S.launch.classList.add('live');
      paintConfig();
      renderTranscript();
      startPolling();
      togglePanel(false);
    } catch (err) {
      if (myGen !== S.gen) return;
      S.busy = false;
      const status = err && err.status;
      if (status === 401 || status === 403) {
        onApiError(err);
      } else {
        setEngine(false);
        setStatus('Engine offline — run ./allsubs start', true);
      }
      paintConfig();
    }
  }

  async function cancelJob(e) {
    if (!requireTrusted(e)) return;
    if (!S.job) return;
    const myGen = S.gen;
    const jobId = S.job;
    const goBtn = q('go');
    if (goBtn) goBtn.disabled = true;
    try {
      await api('/api/jobs/' + encodeURIComponent(jobId) + '/cancel', { method: 'POST' });
      if (myGen !== S.gen || S.job !== jobId) return;
      S.jobStatus = 'cancelled';
      S.busy = false;
      stopPolling();
      setStatus('Job cancelled.');
      if (S.overlay) S.overlay.setBadge('');
      if (S.launch) S.launch.classList.remove('live');
      paintConfig();
    } catch (err) {
      if (myGen !== S.gen || S.job !== jobId) return;
      onApiError(err, 'Cancel failed');
      paintConfig();
    }
  }

  function startPolling() {
    if (S.polling) clearInterval(S.polling);
    refresh(true);
    S.polling = setInterval(function () { refresh(false); }, 2500);
  }

  function stopPolling() {
    if (S.polling) clearInterval(S.polling);
    S.polling = null;
    S.busy = false;
    paintConfig();
  }

  function badgeFor(d) {
    if (S.localFile) return 'local file';
    if (!d || !d.source) return '';
    if (d.source === 'native') return 'official subs';
    if (d.source === 'wyzie') return 'library subs';
    if (d.source === 'cloud') return 'cloud subs';
    if (d.source === 'youtube') return 'YouTube subs';
    if (d.source === 'imported') return 'imported';
    return 'AI subs';
  }

  async function refresh(force) {
    if (!S.job) return;
    const myGen = S.gen;
    const jobId = S.job;
    try {
      const d = await api('/api/jobs/' + encodeURIComponent(jobId));
      if (myGen !== S.gen || S.job !== jobId) return;
      setEngine(true);
      hideNotice();
      S.jobStatus = d.status || '';
      S.pass2 = !!d.pass2;
      S.track = d.track || S.track || null;
      S.usage = d.usage || S.usage || null;
      S.source = d.source || S.source || '';
      S.lang = d.lang || S.lang || '';
      S.jobTitle = d.title || S.jobTitle || '';
      if (typeof d.count === 'number') S.total = d.count;
      if (d.align && d.align.applied) S.canUndoAlign = true;
      if (S.overlay) S.overlay.setBadge(badgeFor(d));
      setStatus((d.stage || d.status || '') + (d.error ? ' — ' + d.error : ''), d.status === 'error');
      setProgress(d.progress || 0);
      await pullCues(d, force, myGen, jobId);
      if (myGen !== S.gen || S.job !== jobId) return;
      paintConfig();
      if (d.status === 'done' || d.status === 'error' || d.status === 'cancelled') {
        stopPolling();
      }
      if (d.status === 'done' && S.launch) S.launch.classList.add('live');
    } catch (err) {
      if (myGen !== S.gen || S.job !== jobId) return;
      if (err && err.status === 401) {
        onApiError(err);
        stopPolling();
        return;
      }
      setEngine(false);
      setStatus('Lost the local engine — is it still running?', true);
      stopPolling();
    }
  }

  async function pullCues(status, force, myGen, jobId) {
    if (myGen === undefined) myGen = S.gen;
    const jid = jobId || S.job;
    if (!status || !status.count) {
      if (status && force && !status.count && S.cues.length) {
        S.cues = [];
        S.total = 0;
        if (S.overlay) S.overlay.setCues([]);
        renderTranscript();
        paintConfig();
      }
      return;
    }
    const versionChanged = typeof status.version === 'number' && status.version !== S.version;
    const needFull = !!force || status.pass2 !== S.pass2 ||
      status.count < S.cues.length ||
      (versionChanged && status.count <= S.cues.length);
    if (!needFull && status.count <= S.cues.length) return;
    let from = needFull ? 0 : S.cues.length;
    let guard = 0;
    const collected = needFull ? [] : S.cues.slice();
    while (guard++ < 40) {
      let d;
      try {
        d = await api('/api/jobs/' + encodeURIComponent(jid) + '/cues?from=' + from);
      } catch (err) {
        if (err && err.status === 401) onApiError(err);
        break;
      }
      if (myGen !== S.gen || S.job !== jid) return;
      const chunk = d && Array.isArray(d.cues) ? d.cues : [];
      Array.prototype.push.apply(collected, chunk);
      if (!chunk.length) break;
      if (typeof d.next !== 'number' || d.next <= from) break;
      if (typeof d.total === 'number' && d.next >= d.total) break;
      from = d.next;
    }
    if (myGen !== S.gen || S.job !== jid) return;
    S.cues = collected;
    S.pass2 = !!status.pass2;
    if (typeof status.version === 'number') S.version = status.version;
    S.total = collected.length;
    if (S.overlay) S.overlay.setCues(collected);
    if (S.transcriptOpen) renderTranscript();
    paintConfig();
    updateTranscriptHighlight();
  }

  async function checkSync(e) {
    if (!requireTrusted(e)) return;
    if (!S.job || S.localFile || S.alignBusy) return;
    const myGen = S.gen;
    const jobId = S.job;
    S.alignBusy = true;
    paintConfig();
    setStatus('Listening to three samples…');
    try {
      const j = await api('/api/jobs/' + encodeURIComponent(jobId) + '/align', { method: 'POST' });
      if (myGen !== S.gen || S.job !== jobId) return;
      S.alignBusy = false;
      if (!j || j.error) {
        paintConfig();
        setStatus('Sync check: ' + ((j && j.error) || 'failed'), true);
        return;
      }
      if (j.offset === null || j.offset === undefined) {
        paintConfig();
        setStatus('Sync check: only ' + (j.matches || 0) +
          ' lines matched — can\'t verify (language mismatch?)', true);
        return;
      }
      const sign = j.offset > 0 ? '+' : '';
      const syncNote = j.applied
        ? 'Moved subtitles ' + sign + j.offset + 's (' + j.matches + ' lines)'
        : 'Sync looks right (' + sign + j.offset + 's, ' + j.matches + ' lines)';
      setStatus(syncNote);
      hideNotice();
      if (j.applied) {
        S.canUndoAlign = true;
        S.version = -1;
        paintConfig();
        await refresh(true);
        if (myGen !== S.gen || S.job !== jobId) return;
        setStatus(syncNote);
        paintConfig();
      } else {
        paintConfig();
      }
    } catch (err) {
      if (myGen !== S.gen || S.job !== jobId) return;
      S.alignBusy = false;
      onApiError(err, 'Sync check failed');
      paintConfig();
    }
  }

  async function undoAlign(e) {
    if (!requireTrusted(e)) return;
    if (!S.job || S.localFile || !S.canUndoAlign) return;
    const myGen = S.gen;
    const jobId = S.job;
    S.alignBusy = true;
    paintConfig();
    setStatus('Undoing sync shift…');
    try {
      await api('/api/jobs/' + encodeURIComponent(jobId) + '/align/undo', { method: 'POST' });
      if (myGen !== S.gen || S.job !== jobId) return;
      S.alignBusy = false;
      S.canUndoAlign = false;
      S.version = -1;
      hideNotice();
      const undoNote = 'Sync undone — restored original timing.';
      setStatus(undoNote);
      paintConfig();
      await refresh(true);
      if (myGen !== S.gen || S.job !== jobId) return;
      setStatus(undoNote);
      paintConfig();
    } catch (err) {
      if (myGen !== S.gen || S.job !== jobId) return;
      S.alignBusy = false;
      onApiError(err, 'Undo sync failed');
      paintConfig();
    }
  }

  async function refineJob(e) {
    if (!requireTrusted(e)) return;
    if (!S.job || S.localFile) return;
    const myGen = S.gen;
    const jobId = S.job;
    try {
      await api('/api/jobs/' + encodeURIComponent(jobId) + '/refine', { method: 'POST' });
      if (myGen !== S.gen || S.job !== jobId) return;
      S.pass2 = false;
      S.jobStatus = 'deep';
      hideNotice();
      setStatus('Refining with whole-film context…');
      paintConfig();
      startPolling();
    } catch (err) {
      if (myGen !== S.gen || S.job !== jobId) return;
      onApiError(err, 'Refine failed');
      paintConfig();
    }
  }

  // ------------------------------------------------------------ media lifecycle

  function area(v) {
    const r = v.getBoundingClientRect();
    const style = getComputedStyle(v);
    if (style.display === 'none' || style.visibility === 'hidden' || r.width < 240) return 0;
    return r.width * r.height;
  }

  function pickVideo() {
    const vids = Array.prototype.slice.call(document.querySelectorAll('video'));
    const usable = vids.filter(function (v) { return v.readyState > 0 || v.currentSrc; });
    usable.sort(function (a, b) { return area(b) - area(a); });
    return usable[0] || null;
  }

  let videoRO = null;
  let hostPosRaf = 0;

  function positionHost() {
    hostPosRaf = 0;
    if (!S.host) return;
    const v = S.video;
    if (!v || !document.contains(v) || area(v) === 0) {
      S.host.style.display = 'none';
      return;
    }
    S.host.style.display = 'block';
    const r = v.getBoundingClientRect();
    S.host.style.left = Math.round(r.left) + 'px';
    S.host.style.top = Math.round(r.top) + 'px';
    S.host.style.width = Math.round(r.width) + 'px';
    S.host.style.height = Math.round(r.height) + 'px';
  }

  function schedulePositionHost() {
    if (hostPosRaf || !S.host) return;
    hostPosRaf = requestAnimationFrame(positionHost);
  }

  function onVideoTime() {
    updateTranscriptHighlight();
  }

  function onMediaEvent() {
    checkMediaChange();
    scheduleScan();
  }

  function checkMediaChange() {
    const key = currentMediaKey();
    if (key === S.mediaKey) return false;
    S.mediaKey = key;
    resetMediaState();
    return true;
  }

  function resetMediaState() {
    S.gen += 1;
    if (S.polling) { clearInterval(S.polling); S.polling = null; }
    S.busy = false;
    S.job = null;
    S.cues = [];
    S.total = 0;
    S.version = -1;
    S.pass2 = false;
    S.canUndoAlign = false;
    S.localFile = false;
    S.fileName = '';
    S.track = null;
    S.usage = null;
    S.jobStatus = '';
    S.jobTitle = '';
    S.source = '';
    S.lang = '';
    S.alignBusy = false;
    S.searchBusy = false;
    S.searchResults = [];
    S.searchError = '';
    S.searchOpen = false;
    S.transcriptOpen = false;
    S.transcriptQuery = '';
    S.cloudHint = false;
    if (S.overlay) {
      S.overlay.setCues([]);
      S.overlay.setBadge('');
    }
    if (S.launch) S.launch.classList.remove('live');
    cfg.offset = 0;
    if (S.overlay) S.overlay.setOffset(0);
    loadOffset();
    if (S.root) {
      const tSearch = q('tSearch');
      if (tSearch) tSearch.value = '';
      const searchInput = q('searchInput');
      if (searchInput) searchInput.value = '';
      const searchResults = q('searchResults');
      if (searchResults) searchResults.textContent = '';
      setStatus('Ready.');
      setProgress(0);
      hideNotice();
      paintConfig();
      renderTranscript();
      updateTranscriptHighlight();
    }
  }

  function attachVideo(v) {
    if (!v || v === S.video) return;
    const old = S.video;
    if (old) {
      old.removeEventListener('loadstart', onMediaEvent);
      old.removeEventListener('emptied', onMediaEvent);
      old.removeEventListener('timeupdate', onVideoTime);
      old.removeEventListener('seeked', onVideoTime);
    }
    S.video = v;
    if (videoRO) { videoRO.disconnect(); videoRO = null; }
    if (S.overlay) S.overlay.destroy();
    S.overlay = window.AllSubsOverlay.mount(v);
    S.overlay.setStyle({
      fontScale: clamp(cfg.fontScale, 0.75, 1.5),
      bottomPct: clamp(cfg.bottomPct, 3, 25),
      bgStyle: cfg.bgStyle,
      bilingualPos: cfg.bilingualPos
    });
    S.overlay.setBilingual(!!cfg.bilingual);
    S.overlay.setOffset(cfg.offset || 0);
    S.overlay.setEnabled(S.captionsVisible);
    v.addEventListener('loadstart', onMediaEvent);
    v.addEventListener('emptied', onMediaEvent);
    v.addEventListener('timeupdate', onVideoTime);
    v.addEventListener('seeked', onVideoTime);
    if (typeof ResizeObserver === 'function') {
      videoRO = new ResizeObserver(schedulePositionHost);
      videoRO.observe(v);
    }
    schedulePositionHost();
    S.mediaKey = computeMediaKey(v);
    resetMediaState();
  }

  // ------------------------------------------------------------ boot

  let scanTimer = 0;

  function scanVideos() {
    scanTimer = 0;
    const next = pickVideo();
    if (next) {
      if (next !== S.video) attachVideo(next);
      else checkMediaChange();
      buildUI();
      schedulePositionHost();
    } else {
      if (S.video && !document.contains(S.video)) checkMediaChange();
      if (S.host && (!S.video || !document.contains(S.video) || area(S.video) === 0)) {
        S.host.style.display = 'none';
      }
    }
  }

  function scheduleScan() {
    if (scanTimer) return;
    scanTimer = setTimeout(scanVideos, 350);
  }

  function onUrlChange() {
    checkMediaChange();
    scheduleScan();
  }

  function boot() {
    scanVideos();
    if (typeof MutationObserver === 'function' && document.documentElement) {
      const mo = new MutationObserver(function (mutations) {
        for (let i = 0; i < mutations.length; i++) {
          if (mutations[i].addedNodes.length || mutations[i].removedNodes.length) {
            scheduleScan();
            return;
          }
        }
      });
      mo.observe(document.documentElement, { childList: true, subtree: true });
    }
    document.addEventListener('loadedmetadata', scheduleScan, true);
    document.addEventListener('fullscreenchange', schedulePositionHost);
    window.addEventListener('resize', schedulePositionHost, { passive: true });
    window.addEventListener('scroll', schedulePositionHost, { passive: true, capture: true });
    window.addEventListener('popstate', onUrlChange);
    window.addEventListener('hashchange', onUrlChange);
    window.addEventListener('yt-navigate-finish', onUrlChange);
    document.addEventListener('yt-navigate-finish', onUrlChange);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  try {
    chrome.runtime.onMessage.addListener(function (msg) {
      if (!msg) return false;
      if (msg.type === 'allsubs:toggle') togglePanel();
      if (msg.type === 'allsubs:open') togglePanel(true);
      if (msg.type === 'allsubs:toggle-captions') toggleCaptions();
      return false;
    });
  } catch (e) { /* test page */ }

  function isTestHarness() {
    try {
      if (location.protocol === 'file:') return true;
      const h = location.hostname;
      return h === '127.0.0.1' || h === 'localhost' || h === '::1' || h === '[::1]';
    } catch (e) { return false; }
  }

  // Only local test harnesses get a debug handle; regular websites never do.
  if (isTestHarness()) {
    window.__allSubs = {
      state: S,
      startJob: startJob,
      togglePanel: togglePanel,
      refresh: refresh,
      currentMediaKey: currentMediaKey,
      checkMediaChange: checkMediaChange,
      adjustOffset: adjustOffset,
      resetOffset: resetOffset,
      toggleCaptions: toggleCaptions,
      importText: importText,
      importFile: importFile,
      exportCues: exportCues
    };
  }
})();
