/* All Subs — extension popup: engine status, capabilities, quick actions. */
const $ = (id) => document.getElementById(id);
const DEFAULTS = { backend: 'http://127.0.0.1:8765', token: '' };
const LOOPBACK_RE = /^http:\/\/(127\.0\.0\.1|localhost)(:\d{1,5})?$/;

let cfg = Object.assign({}, DEFAULTS);

function setDot(state) {
  const dot = $('dot');
  dot.className = 'dot' + (state ? ' ' + state : '');
}

function setStatus(text) {
  $('statusText').textContent = text;
}

function setCap(id, state, title) {
  const node = $(id);
  if (!node) return;
  node.className = 'cap ' + (state || 'off');
  if (title) node.title = title;
}

function capBool(d, keys) {
  const caps = (d && d.capabilities) || {};
  for (const key of keys) {
    if (typeof caps[key] === 'boolean') return caps[key];
    if (caps[key] && typeof caps[key] === 'object') {
      if (typeof caps[key].ok === 'boolean') return caps[key].ok;
      if (typeof caps[key].available === 'boolean') return caps[key].available;
      const bools = Object.keys(caps[key])
        .map((k) => caps[key][k])
        .filter((v) => typeof v === 'boolean');
      if (bools.length) return bools.some(Boolean);
    }
  }
  for (const key of keys) {
    if (d && typeof d[key] === 'boolean') return d[key];
  }
  return undefined;
}

function renderCaps(d) {
  if (!d) {
    setCap('capRetrieval', 'off', 'Retrieval — engine offline');
    setCap('capLocal', 'off', 'Local AI — engine offline');
    setCap('capCloud', 'off', 'Cloud — engine offline');
    return;
  }
  let retrieval = capBool(d, ['retrieval']);
  if (retrieval === undefined) retrieval = !!(d.wyzie_key || d.ytdlp || d.youtube);
  let localAI = capBool(d, ['local', 'local_ai', 'localAI']);
  if (localAI === undefined) localAI = !!(d.local || (d.whisper && d.model));
  let cloud = capBool(d, ['cloud', 'cloud_asr', 'cloudASR']);
  if (cloud === undefined) cloud = !!d.cloud_key;
  setCap('capRetrieval', retrieval ? 'ok' : 'off',
    retrieval ? 'Retrieval ready — YouTube + subtitle library' : 'Retrieval unavailable');
  setCap('capLocal', localAI ? 'ok' : 'off',
    localAI ? 'Local AI ready — whisper + translation' : 'Local AI unavailable — run ./allsubs model');
  setCap('capCloud', cloud ? 'ok' : 'off',
    cloud ? 'Cloud ready — OpenRouter key configured' : 'Cloud unavailable — add an OpenRouter key in Settings');
}

async function apiGet(path) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage(
        { type: 'allsubs:api', path, backend: cfg.backend, method: 'GET', body: null },
        (resp) => {
          try {
            if (chrome.runtime.lastError) {
              return resolve({ ok: false, status: 0, error: chrome.runtime.lastError.message });
            }
          } catch (e) { /* noop */ }
          resolve(resp || { ok: false, status: 0, error: 'no response' });
        }
      );
    } catch (e) {
      resolve({ ok: false, status: 0, error: String(e) });
    }
  });
}

function pairingLabel(d) {
  const hasToken = !!(cfg.token && String(cfg.token).trim());
  let paired = null;
  if (d) {
    if (typeof d.paired === 'boolean') paired = d.paired;
    else if (typeof d.pairing === 'boolean') paired = d.pairing;
    else if (d.auth === false || d.auth_required === false) paired = true;
    else if (d.capabilities && typeof d.capabilities.pairing === 'boolean') {
      paired = d.capabilities.pairing;
    }
  }
  if (paired === true) return 'Paired';
  if (paired === false) return 'Pairing required';
  const authRequired = !!(d && (d.auth_required === true ||
    (d.auth && typeof d.auth === 'object' && d.auth.required === true)));
  if (!hasToken && authRequired) return 'Pairing required';
  return hasToken ? 'Paired' : 'Pairing open';
}

async function refresh() {
  const resp = await apiGet('/health');
  if (resp && resp.ok) {
    const d = resp.data && typeof resp.data === 'object' ? resp.data : {};
    setDot('ok');
    $('offline').hidden = true;
    const version = d.version || '?';
    const jobs = typeof d.jobs === 'number' ? d.jobs : 0;
    setStatus(`Engine online · v${version} · ${jobs} job${jobs === 1 ? '' : 's'} · ${pairingLabel(d)}`);
    renderCaps(d);
    return;
  }
  const status = resp ? resp.status : 0;
  if (status === 401) {
    setDot('warn');
    $('offline').hidden = true;
    setStatus('Pairing required — open Settings to paste your pairing token.');
    renderCaps(null);
    return;
  }
  if (!status) {
    setDot('err');
    $('offline').hidden = false;
    setStatus('Engine offline — run ./allsubs start');
    renderCaps(null);
    return;
  }
  setDot('warn');
  $('offline').hidden = true;
  const detail = (resp.data && resp.data.error) || resp.error || ('HTTP ' + status);
  setStatus('Engine error: ' + detail);
  renderCaps(null);
}

async function sendToTab(type) {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab && tab.id) {
      await chrome.tabs.sendMessage(tab.id, { type });
      return true;
    }
  } catch (e) { /* restricted page or no content script */ }
  return false;
}

$('open').addEventListener('click', async () => {
  const ok = await sendToTab('allsubs:open');
  if (ok) window.close();
  else setStatus('Open a page with a video, then try again.');
});

$('toggleCaptions').addEventListener('click', async () => {
  const ok = await sendToTab('allsubs:toggle-captions');
  if (ok) window.close();
  else setStatus('Open a page with a video, then try again.');
});

$('settings').addEventListener('click', () => {
  try { chrome.runtime.openOptionsPage(); } catch (e) { /* noop */ }
  window.close();
});

$('dashboard').addEventListener('click', () => {
  const raw = String(cfg.backend || DEFAULTS.backend).replace(/\/+$/, '');
  const base = LOOPBACK_RE.test(raw) ? raw : DEFAULTS.backend;
  const url = base + '/jobs';
  try {
    chrome.tabs.create({ url });
  } catch (e) {
    window.open(url, '_blank');
  }
  window.close();
});

$('copy').addEventListener('click', async () => {
  const btn = $('copy');
  try {
    await navigator.clipboard.writeText('./allsubs start');
    btn.textContent = 'Copied';
    setTimeout(() => { btn.textContent = 'Copy'; }, 1600);
  } catch (e) {
    btn.textContent = 'Select & copy';
  }
});

(async () => {
  try {
    const stored = await chrome.storage.sync.get(DEFAULTS);
    cfg = Object.assign({}, DEFAULTS, stored || {});
  } catch (e) { /* noop */ }
  try {
    const manifest = chrome.runtime.getManifest();
    if (manifest && manifest.version) $('version').textContent = 'v' + manifest.version;
  } catch (e) { /* noop */ }
  refresh();
})();
