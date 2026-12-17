/* All Subs — settings page: pairing, capability matrix, keys, consent, appearance preview. */
const $ = (id) => document.getElementById(id);
const DEFAULTS = {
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
const LOOPBACK_RE = /^http:\/\/(127\.0\.0\.1|localhost)(:\d{1,5})?$/;

const KEY_FIELDS = [
  { input: 'deepseek', field: 'deepseek_api_key', flag: 'deepseek_key', clearBtn: 'clearDeepseek' },
  { input: 'wyzie', field: 'wyzie_api_key', flag: 'wyzie_key', clearBtn: 'clearWyzie' },
  { input: 'openrouter', field: 'openrouter_api_key', flag: 'cloud_key', clearBtn: 'clearOpenrouter' }
];

let cfg = Object.assign({}, DEFAULTS);
let lastState = null;
let pendingRetry = null;

function clamp(n, lo, hi) {
  n = Number(n);
  if (!isFinite(n)) n = lo;
  return Math.max(lo, Math.min(hi, n));
}

function validateBackend() {
  const raw = ($('backend').value || '').trim().replace(/\/+$/, '');
  return LOOPBACK_RE.test(raw) ? raw : null;
}

function statusMessage(resp) {
  if (!resp) return 'No response from engine proxy.';
  const data = resp.data;
  if (data && typeof data === 'object' && data.error) return String(data.error);
  if (resp.error) return String(resp.error);
  if (typeof data === 'string' && data.trim()) return data.trim().slice(0, 400);
  return resp.status ? ('Engine returned HTTP ' + resp.status) : 'Engine unreachable.';
}

function proxyApi(path, opts) {
  opts = opts || {};
  const backend = opts.backend || validateBackend() || DEFAULTS.backend;
  const token = opts.token !== undefined ? opts.token : ($('token').value || '').trim();
  return new Promise(function (resolve) {
    try {
      chrome.runtime.sendMessage({
        type: 'allsubs:api',
        path: path,
        backend: backend,
        token: token,
        method: opts.method || 'GET',
        body: opts.body !== undefined ? opts.body : null
      }, function (resp) {
        try {
          if (chrome.runtime.lastError) {
            return resolve({
              ok: false, status: 0, error: chrome.runtime.lastError.message, data: null, text: ''
            });
          }
        } catch (e) { /* noop */ }
        resolve(resp || { ok: false, status: 0, error: 'no response from engine proxy', data: null, text: '' });
      });
    } catch (e) {
      resolve({ ok: false, status: 0, error: String(e), data: null, text: '' });
    }
  });
}

function showConnStatus(text, kind) {
  const el = $('status');
  el.textContent = text || '';
  el.className = 'status' + (kind ? ' ' + kind : '');
}

function showSaved(text, kind) {
  const el = $('saved');
  el.textContent = text || '';
  el.className = 'status' + (kind ? ' ' + kind : '');
}

function showErrorActions(showRetry, showPair) {
  $('errorActions').hidden = !(showRetry || showPair);
  $('retry').hidden = !showRetry;
  $('pairAction').hidden = !showPair;
}

function setCap(key, state, stateText, fix) {
  const pill = document.querySelector('[data-k="' + key + '"]');
  const stateEl = document.querySelector('[data-state="' + key + '"]');
  const fixEl = document.querySelector('[data-fix="' + key + '"]');
  const cls = state === 'ok' || state === 'warn' || state === 'err' ? state : 'muted';
  if (pill) pill.className = 'pill dot ' + cls;
  if (stateEl) {
    stateEl.textContent = stateText || '';
    stateEl.className = 'cap-state' + (cls === 'muted' ? '' : ' ' + cls);
  }
  if (fixEl) fixEl.textContent = fix || '';
}

function firstBool(obj, keys) {
  if (!obj) return undefined;
  for (let i = 0; i < keys.length; i++) {
    if (typeof obj[keys[i]] === 'boolean') return obj[keys[i]];
  }
  return undefined;
}

function markDisconnectedCaps() {
  setCap('engine', 'err', 'Offline', 'Start the engine with ./allsubs start');
  setCap('pairing', 'muted', 'Unknown', '');
  setCap('subtitles', 'muted', 'Unknown', '');
  setCap('local', 'muted', 'Unknown', '');
  setCap('translation', 'muted', 'Unknown', '');
  setCap('cloud', 'muted', 'Unknown', '');
  setCap('offline', 'muted', 'Unknown', '');
}

function renderCapsFromState(d) {
  d = d && typeof d === 'object' ? d : {};
  const caps = d.capabilities && typeof d.capabilities === 'object' ? d.capabilities : {};

  setCap('engine', 'ok', 'Online' + (d.version ? ' · v' + d.version : ''), '');

  // Pairing auth
  let paired = undefined;
  if (typeof d.paired === 'boolean') paired = d.paired;
  else if (typeof d.pairing === 'boolean') paired = d.pairing;
  else if (d.auth === false || d.auth_required === false) paired = true;
  else if (caps && typeof caps.pairing === 'boolean') paired = caps.pairing;
  const hasToken = !!(($('token').value || '').trim() || (cfg.token || '').trim());
  const authRequired = d.auth_required === true ||
    (d.auth && typeof d.auth === 'object' && d.auth.required === true);
  if (paired === false || (authRequired && !hasToken)) {
    setCap('pairing', 'err', 'Required', 'Open the Pairing Page and paste your token, or run ./allsubs token.');
  } else if (paired === true || hasToken) {
    setCap('pairing', 'ok', 'Paired', '');
  } else {
    setCap('pairing', 'ok', 'Open', 'Loopback requests accepted without a token.');
  }

  // Existing subtitles: YouTube + library
  let ytOk;
  let libOk;
  const retr = caps.retrieval;
  if (retr && typeof retr === 'object') {
    ytOk = firstBool(retr, ['youtube', 'ytdlp', 'youtube_subs', 'captions']);
    libOk = firstBool(retr, ['library', 'wyzie', 'subtitle_library']);
  } else if (typeof retr === 'boolean') {
    ytOk = retr;
    libOk = retr;
  }
  if (ytOk === undefined) ytOk = !!(d.ytdlp || d.youtube);
  if (libOk === undefined) libOk = !!(d.wyzie_key || d.wyzie);
  if (ytOk && libOk) {
    setCap('subtitles', 'ok', 'Ready', 'YouTube captions + Wyzie subtitle library');
  } else if (ytOk || libOk) {
    setCap('subtitles', 'warn', ytOk ? 'YouTube only' : 'Library only',
      !libOk ? 'Add a Wyzie key below for library lookup.'
        : 'Run ./allsubs setup to enable YouTube captions.');
  } else {
    setCap('subtitles', 'err', 'Unavailable', 'Run ./allsubs setup and add a Wyzie key below.');
  }

  // Local Whisper + speech model
  let whisperOk = typeof d.whisper === 'boolean' ? d.whisper : firstBool(caps, ['whisper', 'local_asr', 'asr']);
  let modelOk = typeof d.model === 'boolean' ? d.model : firstBool(caps, ['model']);
  if (whisperOk === undefined && typeof caps.local === 'boolean') whisperOk = caps.local;
  if (modelOk === undefined && typeof caps.local === 'boolean') modelOk = caps.local;
  if (whisperOk && modelOk) {
    setCap('local', 'ok', 'Ready', '');
  } else if (whisperOk || modelOk) {
    const missing = [];
    if (!whisperOk) missing.push('whisper-cli (./allsubs setup)');
    if (!modelOk) missing.push('speech model (./allsubs model)');
    setCap('local', 'warn', 'Partial', 'Missing: ' + missing.join(' and ') + '.');
  } else if (whisperOk === false || modelOk === false) {
    setCap('local', 'err', 'Missing', 'Run ./allsubs setup and ./allsubs model.');
  } else {
    setCap('local', 'warn', 'Unknown', 'Run ./allsubs model to install Whisper + speech model.');
  }

  // Translation key
  let dsOk = typeof d.deepseek_key === 'boolean' ? d.deepseek_key : firstBool(caps, ['translation', 'deepseek']);
  if (dsOk) setCap('translation', 'ok', 'Configured', '');
  else setCap('translation', 'warn', 'Missing', 'Add a DeepSeek key below (or use offline translation).');

  // Cloud key
  let cloudOk = typeof d.cloud_key === 'boolean' ? d.cloud_key : firstBool(caps, ['cloud', 'openrouter']);
  if (cloudOk) setCap('cloud', 'ok', 'Configured', '');
  else setCap('cloud', 'warn', 'Not set', 'Add an OpenRouter key below and authorize Cloud audio mode.');

  // Offline LLM
  const offlineOk = typeof d.local === 'boolean' ? d.local : firstBool(caps, ['offline', 'local_llm', 'local_ai']);
  const ramOk = !d.ram_gb || d.ram_gb >= 15;
  if (offlineOk) {
    setCap('offline', 'ok', 'Available', ramOk ? '' : 'Needs 16 GB+ RAM for GPU offload.');
  } else if (!ramOk) {
    setCap('offline', 'warn', 'Needs 16 GB+', 'This Mac reports ' + d.ram_gb + ' GB RAM; offline LLM needs 16 GB+.');
  } else {
    setCap('offline', 'warn', 'Not installed', 'Run ./allsubs local-model to install the 4B offline translator.');
  }
}

function applyClearButtons(d) {
  KEY_FIELDS.forEach(function (info) {
    const btn = $(info.clearBtn);
    if (!btn) return;
    btn.hidden = !(d && d[info.flag] === true);
  });
}

function fillForm() {
  $('backend').value = cfg.backend || DEFAULTS.backend;
  $('token').value = cfg.token || '';
  $('target').value = cfg.target || 'en';
  $('bilingual').checked = cfg.bilingual !== false;
  $('bilingualPos').value = cfg.bilingualPos === 'below' ? 'below' : 'above';
  $('deep').checked = !!cfg.deep;
  $('local').checked = !!cfg.local;
  $('cloudAuthorized').checked = cfg.cloudAuthorized === true;
  $('fontScale').value = String(Math.round(clamp(cfg.fontScale, 0.75, 1.5) * 100));
  $('bottomPct').value = String(clamp(cfg.bottomPct, 3, 25));
  $('bgStyle').value = ['pill', 'outline', 'box'].indexOf(cfg.bgStyle) >= 0 ? cfg.bgStyle : 'pill';
  updatePreview();
}

function collectPrefs() {
  const backend = validateBackend();
  if (!backend) {
    return { error: 'Backend URL must be loopback: http://127.0.0.1:<port> or http://localhost:<port>.' };
  }
  const cloudAuthorized = $('cloudAuthorized').checked;
  const storedMode = cfg.mode || 'local';
  return {
    prefs: {
      backend: backend,
      token: ($('token').value || '').trim(),
      target: $('target').value,
      bilingual: $('bilingual').checked,
      bilingualPos: $('bilingualPos').value === 'below' ? 'below' : 'above',
      deep: $('deep').checked,
      local: $('local').checked,
      mode: (storedMode === 'cloud' && !cloudAuthorized) ? 'local' : storedMode,
      cloudAuthorized: cloudAuthorized,
      fontScale: clamp(parseFloat($('fontScale').value) / 100, 0.75, 1.5),
      bottomPct: clamp(parseFloat($('bottomPct').value), 3, 25),
      bgStyle: ['pill', 'outline', 'box'].indexOf($('bgStyle').value) >= 0
        ? $('bgStyle').value : 'pill'
    }
  };
}

async function loadConfig(opts) {
  opts = opts || {};
  const backend = validateBackend();
  if (!backend) {
    markDisconnectedCaps();
    setCap('engine', 'err', 'Invalid URL', 'Use http://127.0.0.1:8765 or http://localhost:<port>.');
    showConnStatus('Backend URL must be loopback: http://127.0.0.1:<port> or http://localhost:<port>.', 'err');
    return null;
  }
  const token = ($('token').value || '').trim();
  if (!opts.silent) showConnStatus('Checking engine…', '');
  const resp = await proxyApi('/api/config', { method: 'GET', backend: backend, token: token });
  if (!resp.ok) {
    const status = resp.status || 0;
    const msg = statusMessage(resp);
    if (status === 401) {
      setCap('engine', 'warn', 'Reachable', 'Engine is up but wants a pairing token.');
      setCap('pairing', 'err', 'Token required', 'Open the Pairing Page and paste your token, or run ./allsubs token.');
      setCap('subtitles', 'muted', 'Unknown', '');
      setCap('local', 'muted', 'Unknown', '');
      setCap('translation', 'muted', 'Unknown', '');
      setCap('cloud', 'muted', 'Unknown', '');
      setCap('offline', 'muted', 'Unknown', '');
      showConnStatus(msg, 'err');
      pendingRetry = function () { loadConfig(); };
      showErrorActions(true, true);
    } else if (status === 403) {
      setCap('engine', 'warn', 'Reachable', 'Engine rejected the request.');
      setCap('pairing', 'err', 'Forbidden', 'Refresh the pairing token or open the Pairing Page.');
      showConnStatus(msg, 'err');
      pendingRetry = function () { loadConfig(); };
      showErrorActions(true, true);
    } else if (status === 0) {
      markDisconnectedCaps();
      showConnStatus('Engine offline — run ./allsubs start', 'err');
      pendingRetry = function () { loadConfig(); };
      showErrorActions(true, false);
    } else {
      markDisconnectedCaps();
      showConnStatus(msg, 'err');
      pendingRetry = function () { loadConfig(); };
      showErrorActions(true, false);
    }
    return null;
  }
  const d = resp.data && typeof resp.data === 'object' ? resp.data : {};
  lastState = d;
  renderCapsFromState(d);
  applyClearButtons(d);
  showErrorActions(false, false);
  showConnStatus('Connected' + (d.version ? ' — engine v' + d.version : '') + '.', 'ok');
  return d;
}

async function saveAll() {
  const collected = collectPrefs();
  if (collected.error) {
    showSaved(collected.error, 'err');
    showErrorActions(false, false);
    $('backend').focus();
    return;
  }
  const prefs = collected.prefs;
  const keyBody = {};
  let hasKeyEdit = false;
  KEY_FIELDS.forEach(function (info) {
    const val = ($(info.input).value || '').trim();
    if (val) {
      keyBody[info.field] = val;
      hasKeyEdit = true;
    }
  });

  try {
    await chrome.storage.sync.set(prefs);
    cfg = Object.assign({}, cfg, prefs);
  } catch (e) {
    showSaved('Could not save extension settings: ' + (e.message || e), 'err');
  }

  if (!hasKeyEdit) {
    showSaved('Settings saved.', 'ok');
    showErrorActions(false, false);
    updatePreview();
    return;
  }

  showSaved('Saving settings and keys…', '');
  const resp = await proxyApi('/api/config', {
    method: 'POST',
    backend: prefs.backend,
    token: prefs.token,
    body: keyBody
  });
  if (!resp.ok) {
    const msg = statusMessage(resp);
    // Preserve unsaved key inputs so the user can retry after fixing pairing.
    showSaved(msg, 'err');
    const status = resp.status || 0;
    if (status === 401) {
      setCap('pairing', 'err', 'Token required', 'Open the Pairing Page and paste your token, or run ./allsubs token.');
    }
    pendingRetry = saveAll;
    showErrorActions(true, status === 401 || status === 403);
    return;
  }
  const d = resp.data && typeof resp.data === 'object' ? resp.data : {};
  lastState = d;
  KEY_FIELDS.forEach(function (info) { $(info.input).value = ''; });
  applyClearButtons(d);
  renderCapsFromState(d);
  showErrorActions(false, false);
  const savedList = Array.isArray(d.saved) && d.saved.length
    ? ' Saved: ' + d.saved.join(', ').replace(/_/g, ' ')
    : '';
  showSaved('Settings saved.' + savedList, 'ok');
  showConnStatus('Connected' + (d.version ? ' — engine v' + d.version : '') + '.', 'ok');
  updatePreview();
}

async function clearKey(info) {
  const backend = validateBackend();
  if (!backend) {
    showConnStatus('Backend URL must be loopback: http://127.0.0.1:<port> or http://localhost:<port>.', 'err');
    return;
  }
  const token = ($('token').value || '').trim();
  showConnStatus('Clearing ' + info.field.replace(/_/g, ' ') + '…', '');
  const resp = await proxyApi('/api/config', {
    method: 'POST',
    backend: backend,
    token: token,
    body: (function () {
      const body = {};
      body[info.field] = '';
      return body;
    })()
  });
  if (!resp.ok) {
    const msg = statusMessage(resp);
    showConnStatus(msg, 'err');
    showSaved(msg, 'err');
    pendingRetry = function () { clearKey(info); };
    showErrorActions(true, resp.status === 401 || resp.status === 403);
    return;
  }
  const d = resp.data && typeof resp.data === 'object' ? resp.data : {};
  showErrorActions(false, false);
  const hasState = ['deepseek_key', 'wyzie_key', 'cloud_key', 'whisper', 'model'].some(function (k) {
    return typeof d[k] === 'boolean';
  });
  if (hasState) {
    lastState = d;
    renderCapsFromState(d);
    applyClearButtons(d);
  } else {
    await loadConfig({ silent: true });
  }
  showConnStatus('Cleared ' + info.field.replace(/_/g, ' ') + '.', 'ok');
  showSaved('Saved: cleared ' + info.field.replace(/_/g, ' '), 'ok');
}

function openPairPage() {
  const validated = validateBackend();
  const rawCfg = String(cfg.backend || '').replace(/\/+$/, '');
  const base = validated || (LOOPBACK_RE.test(rawCfg) ? rawCfg : DEFAULTS.backend);
  const url = base + '/pair';
  try {
    window.open(url, '_blank', 'noopener');
  } catch (e) {
    location.href = url;
  }
}

function updateRangeLabels() {
  const fs = parseInt($('fontScale').value, 10) || 100;
  $('fontVal').textContent = fs + '%';
  const bp = parseFloat($('bottomPct').value);
  $('marginVal').textContent = (isFinite(bp) ? (Math.round(bp * 10) / 10) : 7.5) + '%';
}

function updatePreview() {
  updateRangeLabels();
  const frame = $('previewFrame');
  const stack = $('previewStack');
  const srcEl = $('previewSrc');
  if (!stack) return;
  const scale = clamp(parseFloat($('fontScale').value) / 100, 0.75, 1.5);
  const bottomPct = clamp(parseFloat($('bottomPct').value), 3, 25);
  const bg = $('bgStyle').value;
  const bilingual = $('bilingual').checked;
  const pos = $('bilingualPos').value === 'below' ? 'below' : 'above';
  const w = (frame && frame.clientWidth) || 640;
  const px = Math.max(15, Math.min(64, Math.round(w * 0.027 * scale)));
  stack.style.setProperty('--pv-font', px + 'px');
  stack.style.setProperty('--pv-src-font', Math.max(12, Math.round(px * 0.72)) + 'px');
  stack.style.marginBottom = bottomPct + '%';
  stack.classList.remove('pv-pill', 'pv-outline', 'pv-box', 'pv-below', 'pv-above');
  stack.classList.add('pv-' + (['pill', 'outline', 'box'].indexOf(bg) >= 0 ? bg : 'pill'));
  stack.classList.add(pos === 'below' ? 'pv-below' : 'pv-above');
  if (srcEl) srcEl.hidden = !bilingual;
}

$('test').addEventListener('click', function () {
  pendingRetry = null;
  loadConfig();
});
$('openPair').addEventListener('click', openPairPage);
$('pairAction').addEventListener('click', openPairPage);
$('retry').addEventListener('click', function () {
  const fn = pendingRetry;
  pendingRetry = null;
  if (typeof fn === 'function') fn();
});
$('save').addEventListener('click', function () {
  pendingRetry = null;
  saveAll();
});
$('close').addEventListener('click', function () { window.close(); });

KEY_FIELDS.forEach(function (info) {
  const btn = $(info.clearBtn);
  if (btn) {
    btn.addEventListener('click', function () {
      pendingRetry = null;
      clearKey(info);
    });
  }
});

['fontScale', 'bottomPct', 'bgStyle', 'bilingual', 'bilingualPos'].forEach(function (id) {
  const el = $(id);
  if (!el) return;
  el.addEventListener('input', updatePreview);
  el.addEventListener('change', updatePreview);
});
window.addEventListener('resize', updatePreview);

(async () => {
  try {
    const stored = await chrome.storage.sync.get(DEFAULTS);
    cfg = Object.assign({}, DEFAULTS, stored || {});
  } catch (e) { /* noop */ }
  fillForm();
  await loadConfig();
})();
