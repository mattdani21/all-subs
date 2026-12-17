/* All Subs — hardened MV3 service worker.
   Stateless by design: every event reads settings fresh from chrome.storage.sync.
   The engine lives on loopback only; content scripts reach it through the
   allowlisted, authenticated proxy below, never with arbitrary URLs or endpoints. */

const DEFAULT_ENGINE = 'http://127.0.0.1:8765';
const LOOPBACK_RE = /^http:\/\/(127\.0\.0\.1|localhost)(:\d{1,5})?$/;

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

const JOB_ID = '[a-zA-Z0-9]+';

// Routes a content script may call. Anything else is rejected with 403.
const CONTENT_ROUTES = [
  { method: 'GET', re: /^\/health$/, query: false },
  { method: 'POST', re: /^\/api\/prefetch$/, query: false },
  { method: 'POST', re: /^\/api\/jobs$/, query: false },
  { method: 'GET', re: new RegExp('^/api/jobs/' + JOB_ID + '$'), query: false },
  { method: 'GET', re: new RegExp('^/api/jobs/' + JOB_ID + '/cues$'), query: true },
  {
    method: 'GET',
    re: new RegExp('^/api/jobs/' + JOB_ID + '\\.(vtt|srt)$'),
    query: true,
    queryRe: /^\?bilingual=[01]$/
  },
  { method: 'POST', re: new RegExp('^/api/jobs/' + JOB_ID + '/align$'), query: false },
  { method: 'POST', re: new RegExp('^/api/jobs/' + JOB_ID + '/align/undo$'), query: false },
  { method: 'POST', re: new RegExp('^/api/jobs/' + JOB_ID + '/refine$'), query: false },
  { method: 'POST', re: new RegExp('^/api/jobs/' + JOB_ID + '/cancel$'), query: false },
  { method: 'POST', re: new RegExp('^/api/jobs/' + JOB_ID + '/import$'), query: false },
  { method: 'POST', re: /^\/api\/providers\/search$/, query: false }
];

// Extension pages (Settings) may additionally read/write engine config.
const EXTENSION_ROUTES = [
  { method: 'GET', re: /^\/api\/config$/, query: false },
  { method: 'POST', re: /^\/api\/config$/, query: false }
];

function routeAllowed(routes, method, pathname, query) {
  for (const route of routes) {
    if (route.method !== method) continue;
    if (!route.re.test(pathname)) continue;
    if (!route.query && query) continue;
    if (route.queryRe && query && !route.queryRe.test(query)) continue;
    return true;
  }
  return false;
}

chrome.runtime.onInstalled.addListener(async () => {
  try {
    const existing = await chrome.storage.sync.get(DEFAULTS);
    await chrome.storage.sync.set(existing);
  } catch (err) {
    console.error('All Subs init failed:', err);
  }
});

chrome.commands.onCommand.addListener(async (command) => {
  let type = '';
  if (command === 'toggle-panel') type = 'allsubs:toggle';
  else if (command === 'toggle-captions') type = 'allsubs:toggle-captions';
  else return;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.id) return;
    await chrome.tabs.sendMessage(tab.id, { type });
  } catch {
    // Content script may not be loaded on chrome:// or restricted pages.
  }
});

// Engine proxy: content scripts cannot fetch loopback from an HTTPS page
// (mixed content / private network blocking), so every API call comes here.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== 'allsubs:api') return false;

  (async () => {
    try {
      const stored = await chrome.storage.sync.get({
        backend: DEFAULT_ENGINE,
        token: '',
        cloudAuthorized: false
      });

      const candidate = typeof msg.backend === 'string' && msg.backend
        ? msg.backend
        : stored.backend;
      const rawBase = String(candidate || '').replace(/\/+$/, '');
      const base = LOOPBACK_RE.test(rawBase) ? rawBase : DEFAULT_ENGINE;

      const isExtPage = Boolean(
        sender && sender.url && sender.url.startsWith(chrome.runtime.getURL(''))
      );

      const method = String(msg.method || 'GET').toUpperCase();
      if (method !== 'GET' && method !== 'POST') {
        return sendResponse({ ok: false, status: 405, error: 'method not allowed' });
      }

      const rawPath = typeof msg.path === 'string' ? msg.path : '';
      if (!rawPath.startsWith('/') || rawPath.includes('#') || rawPath.includes('\\')) {
        return sendResponse({ ok: false, status: 403, error: 'endpoint not allowed' });
      }
      const qIdx = rawPath.indexOf('?');
      const pathname = qIdx >= 0 ? rawPath.slice(0, qIdx) : rawPath;
      const query = qIdx >= 0 ? rawPath.slice(qIdx) : '';

      // Engine config and API keys are for extension-owned pages only.
      if (pathname === '/api/config' && !isExtPage) {
        return sendResponse({
          ok: false,
          status: 403,
          error: 'config restricted to extension settings'
        });
      }

      let allowed = routeAllowed(CONTENT_ROUTES, method, pathname, query);
      if (!allowed && isExtPage) {
        allowed = routeAllowed(EXTENSION_ROUTES, method, pathname, query);
      }
      if (!allowed) {
        return sendResponse({ ok: false, status: 403, error: 'endpoint not allowed' });
      }

      // Cloud audio is opt-in from Settings. Content scripts cannot spend money
      // on it until the user has explicitly authorized it.
      let body = msg.body;
      if (
        !isExtPage &&
        method === 'POST' &&
        pathname === '/api/jobs' &&
        body &&
        typeof body === 'object'
      ) {
        const asr = typeof body.asr === 'string' ? body.asr.toLowerCase() : '';
        if (asr === 'cloud' && stored.cloudAuthorized !== true) {
          return sendResponse({
            ok: false,
            status: 403,
            error: 'Enable Cloud captioning authorization in Extension Settings first.'
          });
        }
        body = Object.assign({}, body);
      }

      // Content scripts never override the stored token; extension pages may
      // pass a draft token so Settings can test pairing before saving.
      const tokenSource = isExtPage && typeof msg.token === 'string'
        ? msg.token
        : stored.token;
      const token = typeof tokenSource === 'string' ? tokenSource.trim() : '';

      const headers = {};
      const init = { method, cache: 'no-store' };
      if (body !== undefined && body !== null) {
        headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(body);
      }
      if (token) headers['Authorization'] = 'Bearer ' + token;
      if (Object.keys(headers).length) init.headers = headers;

      const endpoint = new URL(rawPath, base + '/');
      if (endpoint.origin !== new URL(base).origin) {
        return sendResponse({ ok: false, status: 403, error: 'endpoint not allowed' });
      }

      const res = await fetch(endpoint.href, init);
      const text = await res.text();
      let data = text;
      try {
        data = JSON.parse(text);
      } catch {
        // Non-JSON response: WebVTT/SRT/text downloads and plain errors.
      }
      sendResponse({ ok: res.ok, status: res.status, data, text });
    } catch (err) {
      sendResponse({ ok: false, status: 0, error: String(err) });
    }
  })();

  return true; // keep the message channel open for the async response
});
