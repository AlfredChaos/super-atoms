import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { findChromiumExecutable } from './chromium.js';
import { PROFILE, VERIFY_DEFAULTS } from './config.js';

export class VerifyInfraError extends Error {}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.avif': 'image/avif',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.otf': 'font/otf',
  '.txt': 'text/plain; charset=utf-8',
  '.wasm': 'application/wasm',
  '.mp4': 'video/mp4',
  '.webm': 'video/webm',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
};

const LOCAL_ORIGIN_RE = /https?:\/\/(?:127\.0\.0\.1|localhost):\d+/g;
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const normalizeWebPath = (value) => String(value ?? '').trim().replace(/^(?:\.\/|\/)+/, '');
async function checkPwa({ page, context, baseUrl, pwa, remaining }) {
  const errors = [];
  const report = { ok: false, secure_context: false, manifest_linked: false, manifest_ok: false, icons_ok: false, service_worker_registered: false, offline_shell_ok: false, errors };
  const get = (url) => fetch(url, { signal: AbortSignal.timeout(Math.max(500, remaining())) });
  try {
    let manifestOk = true;
    const fail = (message) => { manifestOk = false; errors.push(message); };
    const res = await get(`${baseUrl}/${normalizeWebPath(pwa.manifest)}`);
    if (res.status !== 200) fail(`manifest HTTP ${res.status}`);
    else if (!String(res.headers.get('content-type') || '').includes('application/manifest+json')) fail('manifest content-type must be application/manifest+json');
    const manifest = manifestOk ? await res.json().catch(() => null) : null;
    if (manifestOk && !manifest) fail('manifest is not valid JSON');
    let iconsOk = Boolean(manifest && typeof manifest === 'object');
    if (iconsOk) {
      for (const key of ['name', 'short_name', 'start_url']) if (typeof manifest[key] !== 'string' || !manifest[key].trim()) fail(`manifest.${key} missing`);
      for (const [key, expected] of [['display', pwa.display], ['theme_color', pwa.theme_color], ['background_color', pwa.background_color]]) if (String(manifest[key] ?? '').toLowerCase() !== expected.toLowerCase()) fail(`manifest.${key} must be ${expected}`);
      const icons = Array.isArray(manifest.icons) ? manifest.icons : [];
      for (const icon of pwa.icons) {
        const match = icons.find((item) => item && normalizeWebPath(item.src) === normalizeWebPath(icon.src));
        if (!match || match.sizes !== icon.sizes || match.type !== 'image/png' || String(match.purpose || 'any') !== icon.purpose) { iconsOk = false; errors.push(`manifest icon ${icon.src} missing or mismatched`); continue; }
        const iconRes = await get(`${baseUrl}/${normalizeWebPath(icon.src)}`);
        const bytes = iconRes.ok ? Buffer.from(await iconRes.arrayBuffer()) : null;
        const [w, h] = icon.sizes.split('x').map(Number);
        const valid = bytes && bytes.length >= 24 && bytes.subarray(0, 8).equals(PNG_SIGNATURE) && bytes.readUInt32BE(16) === w && bytes.readUInt32BE(20) === h && String(iconRes.headers.get('content-type') || '').includes('image/png');
        if (!valid) { iconsOk = false; errors.push(`icon ${icon.src} missing or invalid PNG ${icon.sizes}`); }
      }
    }
    report.icons_ok = iconsOk;
    report.manifest_linked = await page.evaluate((expectedPath) => {
      const link = document.querySelector('link[rel="manifest"]');
      if (!link) return false;
      const href = link.getAttribute('href') || '';
      if (!href) return false;
      try {
        const resolved = new URL(href, location.href).pathname.replace(/^\/+/, '');
        return resolved === expectedPath;
      } catch {
        return false;
      }
    }, normalizeWebPath(pwa.manifest));
    if (!report.manifest_linked) errors.push(`missing <link rel="manifest" href="./${normalizeWebPath(pwa.manifest)}">`);
    report.manifest_ok = manifestOk && report.manifest_linked;
    const sw = await page.evaluate(async () => {
      const out = { secure_context: window.isSecureContext, supported: 'serviceWorker' in navigator, registered: false, active: false };
      if (!out.supported || !out.secure_context) return out;
      try {
        const reg = await Promise.race([navigator.serviceWorker.ready, new Promise((_, reject) => setTimeout(() => reject(new Error('service worker not ready')), 4000))]);
        out.registered = true; out.active = Boolean(reg.active);
      } catch (err) { out.error = String(err?.message || err); }
      return out;
    });
    report.secure_context = Boolean(sw.secure_context);
    if (!report.secure_context) errors.push('HTTPS/secure context is required for service worker');
    report.service_worker_registered = Boolean(sw.registered && sw.active);
    if (!report.service_worker_registered) errors.push(`service worker not registered/active${sw.error ? `: ${sw.error}` : ''}`);
    if (report.service_worker_registered) {
      await context.setOffline(true);
      try {
        await page.reload({ waitUntil: 'load', timeout: Math.min(8000, Math.max(500, remaining())) });
        const dom = await page.evaluate(() => ({ title: document.title || '', text: (document.body?.innerText || '').replace(/\s+/g, ' ').trim() }));
        report.offline_shell_ok = Boolean(dom.title.trim() && dom.text);
        if (!report.offline_shell_ok) errors.push('offline shell is empty after reload');
      } catch (err) { errors.push(`offline reload failed: ${sanitizeMessage(err?.message || String(err), baseUrl)}`); }
      finally { await context.setOffline(false).catch(() => {}); }
    }
  } catch (err) { errors.push(sanitizeMessage(err?.message || String(err), baseUrl)); }
  report.ok = Boolean(report.secure_context && report.manifest_ok && report.icons_ok && report.service_worker_registered && report.offline_shell_ok && errors.length === 0);
  return report;
}
// Shared by per-request verification and the test-suite cold-start warm-up.
const CHROMIUM_ARGS = [
  '--no-sandbox',
  '--disable-setuid-sandbox',
  '--disable-dev-shm-usage',
  '--disable-gpu',
  '--disable-background-networking',
  '--disable-component-update',
  '--disable-default-apps',
  '--disable-sync',
  '--metrics-recording-only',
  '--mute-audio',
  '--no-first-run',
  '--safebrowsing-disable-auto-update',
  // Defense in depth on top of page.route: never resolve external
  // hosts from DNS (S-03).
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost',
];

// Verification stub for the platform-hosted /sdk.js (same key/value contract as
// app/static/sdk.js). Served only when dist itself has no /sdk.js, never written
// into dist: preview/publish hosts provide the real SDK.
const SDK_STUB_JS = `/* builder-sandbox verification stub for /sdk.js (platform host serves the real SDK). */
(function (global) {
  "use strict";
  var STORAGE_KEY = "atomsdb:sandbox_state";
  var CLIENT_KEY = "atomsdb:client_id";
  var clientId = null;
  var store = (function () {
    try {
      var raw = global.localStorage && global.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        var parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
      }
    } catch (err) {}
    return {};
  })();
  function saveStore() {
    try {
      if (global.localStorage) global.localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
    } catch (err) {}
  }
  function getClientId() {
    if (clientId) return clientId;
    var existing = null;
    try {
      existing = global.localStorage && global.localStorage.getItem(CLIENT_KEY);
    } catch (err) {}
    if (typeof existing === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(existing)) {
      clientId = existing;
    } else {
      clientId = "sandbox_" + Math.random().toString(36).slice(2, 12) + Math.random().toString(36).slice(2, 12);
      try {
        if (global.localStorage) global.localStorage.setItem(CLIENT_KEY, clientId);
      } catch (err) {}
    }
    return clientId;
  }
  function clone(value) {
    if (value === undefined) return null;
    return JSON.parse(JSON.stringify(value));
  }
  async function get(key) {
    var name = String(key);
    return Object.prototype.hasOwnProperty.call(store, name) ? clone(store[name]) : null;
  }
  async function set(key, value) {
    var name = String(key);
    store[name] = clone(value);
    saveStore();
    return { key: name, value: clone(store[name]) };
  }
  async function remove(key) {
    var name = String(key);
    var had = Object.prototype.hasOwnProperty.call(store, name);
    if (had) {
      delete store[name];
      saveStore();
    }
    return had;
  }
  async function list(prefix) {
    var head = prefix === undefined || prefix === null ? "" : String(prefix);
    return Object.keys(store)
      .filter(function (key) {
        return key.indexOf(head) === 0;
      })
      .sort()
      .map(function (key) {
        return { key: key, value: clone(store[key]) };
      });
  }
  async function batch(operations) {
    var ops = Array.isArray(operations) ? operations : [];
    var results = [];
    for (var i = 0; i < ops.length; i++) {
      var op = ops[i] || {};
      var kind = String(op.op || op.type || op.action || "").toLowerCase();
      if (kind === "set") results.push(await set(op.key, op.value));
      else if (kind === "remove" || kind === "delete") results.push(await remove(op.key));
      else if (kind === "get") results.push(await get(op.key));
      else results.push(null);
    }
    return { results: results };
  }
  var atomsdb = {
    get: get,
    set: set,
    remove: remove,
    list: list,
    batch: batch,
    get lastError() {
      return null;
    }
  };
  Object.defineProperty(atomsdb, "clientId", {
    value: getClientId(),
    writable: false,
    enumerable: true,
    configurable: false
  });
  if (typeof window !== "undefined") {
    window.atomsdb = atomsdb;
  } else {
    global.atomsdb = atomsdb;
  }
})(typeof window !== "undefined" ? window : globalThis);
`;

function serveSdkStub(req, res) {
  const body = Buffer.from(SDK_STUB_JS, "utf8");
  res.writeHead(200, {
    'content-type': MIME_TYPES['.js'],
    'content-length': body.length,
    'cache-control': 'no-store',
  });
  if (req.method === 'HEAD') {
    res.end();
    return;
  }
  res.end(body);
}

function createDistServer(distDir) {
  const root = path.resolve(distDir);
  const server = http.createServer((req, res) => {
    try {
      const url = new URL(req.url || '/', 'http://127.0.0.1');
      let pathname;
      try {
        pathname = decodeURIComponent(url.pathname);
      } catch {
        res.writeHead(400, { 'content-type': 'text/plain' });
        res.end('bad request');
        return;
      }
      if (pathname === '/') pathname = '/index.html';
      const normalized = path.posix.normalize(pathname);
      if (!normalized.startsWith('/') || normalized.includes('..')) {
        res.writeHead(403, { 'content-type': 'text/plain' });
        res.end('forbidden');
        return;
      }
      const abs = path.resolve(root, `.${normalized}`);
      if (abs !== root && !abs.startsWith(`${root}${path.sep}`)) {
        res.writeHead(403, { 'content-type': 'text/plain' });
        res.end('forbidden');
        return;
      }
      fs.stat(abs, (err, stat) => {
        if (err || !stat.isFile()) {
          if (normalized === '/sdk.js') {
            serveSdkStub(req, res);
            return;
          }
          res.writeHead(404, { 'content-type': 'text/plain' });
          res.end('not found');
          return;
        }
        const type = MIME_TYPES[path.extname(abs).toLowerCase()] || 'application/octet-stream';
        res.writeHead(200, {
          'content-type': type,
          'content-length': stat.size,
          'cache-control': 'no-store',
        });
        if (req.method === 'HEAD') {
          res.end();
          return;
        }
        fs.createReadStream(abs).pipe(res);
      });
    } catch {
      res.writeHead(500, { 'content-type': 'text/plain' });
      res.end('server error');
    }
  });
  return server;
}

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => resolve(server.address().port));
  });
}

function closeServer(server) {
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(() => {
      server.closeAllConnections?.();
      finish();
    }, 2000);
    server.close(finish);
    server.closeIdleConnections?.();
  });
}

function withTimeout(promise, ms, label) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`${label} timed out after ${Math.max(1, Math.floor(ms))}ms`)), Math.max(1, Math.floor(ms)));
    }),
  ]).finally(() => clearTimeout(timer));
}

function sanitizeLocation(location) {
  if (!location) return '';
  let pathname = location.url || '';
  try {
    const url = new URL(location.url);
    pathname = url.pathname + url.search;
  } catch {
    // keep raw value
  }
  const line = location.lineNumber ?? 0;
  const column = location.columnNumber ?? 0;
  return `${pathname}:${line}:${column}`;
}

function sanitizeStack(stack, baseUrl) {
  return String(stack)
    .split('\n')
    .slice(0, 6)
    .map((line) => {
      if (baseUrl && line.includes(baseUrl)) return line.split(baseUrl).join('');
      return line.replace(LOCAL_ORIGIN_RE, '');
    })
    .join('\n');
}

function sanitizeMessage(message, baseUrl) {
  let out = String(message ?? '');
  if (baseUrl) out = out.split(baseUrl).join('');
  return out.replace(LOCAL_ORIGIN_RE, '');
}

function sanitizeUrl(rawUrl) {
  try {
    const url = new URL(rawUrl);
    if (url.hostname === '127.0.0.1' || url.hostname === 'localhost') return url.pathname + url.search;
    return url.href;
  } catch {
    return rawUrl;
  }
}

/**
 * Serve the built dist over a local static server, open it in headless Chromium,
 * and collect console errors, page errors, failed requests, DOM summary and an
 * optional screenshot. Non-local requests are aborted and reported as failures,
 * which proves the verification needs no external network. The whole
 * verification is bounded by VERIFY_DEFAULTS.timeout_ms (fixed 30s budget).
 */
export async function verifyDist({ distDir, entryFile, captureScreenshot, config, signal, profile = PROFILE }) {
  if (signal?.aborted) throw new VerifyInfraError('verification cancelled');
  const server = createDistServer(distDir);
  let port;
  try {
    port = await listen(server);
  } catch (err) {
    throw new VerifyInfraError(`failed to start local static server: ${err.message}`);
  }

  const baseUrl = `http://127.0.0.1:${port}`;
  const verifyStarted = Date.now();
  const verifyBudgetMs = Number(profile.limits?.verify_timeout_ms ?? VERIFY_DEFAULTS.timeout_ms);
  const deadline = verifyStarted + verifyBudgetMs;
  const remaining = () => Math.max(1, deadline - Date.now());
  const consoleErrors = [];
  const pageErrors = [];
  const failedRequests = [];
  const seenFailed = new Set();
  const blockedExternal = new Set();
  let browser = null;
  let browserVersion = null;
  let screenshotBytes = 0;
  let screenshotSkippedReason = null;
  let onAbort = null;

  const pushFailedRequest = (entry) => {
    const key = `${entry.method}|${entry.url}|${entry.failure}`;
    if (seenFailed.has(key)) return;
    seenFailed.add(key);
    failedRequests.push(entry);
  };

  try {
    let executablePath;
    try {
      executablePath = findChromiumExecutable(config.chromiumPath);
    } catch (err) {
      throw new VerifyInfraError(err.message);
    }
    if (!executablePath) throw new VerifyInfraError('Chromium executable not found');

    try {
      browser = await withTimeout(
        chromium.launch({
          executablePath,
          headless: true,
          timeout: remaining(),
          args: CHROMIUM_ARGS,
        }),
        remaining(),
        'Chromium launch',
      );
      browserVersion = browser.version();
    } catch (err) {
      throw new VerifyInfraError(`Chromium launch failed: ${err.message}`);
    }

    onAbort = () => {
      void browser?.close().catch(() => {});
    };
    signal?.addEventListener('abort', onAbort, { once: true });
    if (signal?.aborted) throw new VerifyInfraError('verification cancelled');

    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      deviceScaleFactor: 1,
      serviceWorkers: profile.pwa ? 'allow' : 'block',
    });
    // WebSocket is not covered by page.route. Never forward any ws upgrade:
    // the dist static server has no WebSocket endpoints, so all ws/wss
    // connections are closed and reported as blocked (S-03).
    await context.routeWebSocket('**', async (ws) => {
      const rawUrl = ws.url();
      blockedExternal.add(rawUrl);
      pushFailedRequest({ url: sanitizeUrl(rawUrl), method: 'GET', failure: 'blocked_external_network' });
      await ws.close().catch(() => {});
    });
    const page = await context.newPage();
    page.setDefaultTimeout(verifyBudgetMs);

    page.on('console', (msg) => {
      if (msg.type() !== 'error') return;
      consoleErrors.push({
        type: 'error',
        text: msg.text(),
        location: sanitizeLocation(msg.location()),
      });
    });
    page.on('pageerror', (err) => {
      pageErrors.push({
        message: sanitizeMessage(err.message || String(err), baseUrl),
        stack: err.stack ? sanitizeStack(err.stack, baseUrl) : null,
      });
    });
    await page.route('**/*', async (route) => {
      const request = route.request();
      const rawUrl = request.url();
      let url;
      try {
        url = new URL(rawUrl);
      } catch {
        await route.abort('blockedbyclient');
        return;
      }
      // Only the verification static server itself is local; other ports on
      // 127.0.0.1/localhost are treated as external (S-03).
      const localHost = url.hostname === '127.0.0.1' || url.hostname === 'localhost';
      if (localHost && (url.port || '80') === String(port)) {
        await route.continue();
        return;
      }
      blockedExternal.add(rawUrl);
      pushFailedRequest({ url: url.href, method: request.method(), failure: 'blocked_external_network' });
      await route.abort('blockedbyclient');
    });
    page.on('requestfailed', (request) => {
      const rawUrl = request.url();
      if (blockedExternal.has(rawUrl)) return;
      pushFailedRequest({
        url: sanitizeUrl(rawUrl),
        method: request.method(),
        failure: request.failure()?.errorText || 'request_failed',
      });
    });
    page.on('response', (response) => {
      if (response.status() < 400) return;
      pushFailedRequest({
        url: sanitizeUrl(response.url()),
        method: response.request().method(),
        failure: `HTTP ${response.status()}`,
      });
    });

    if (signal?.aborted) throw new VerifyInfraError('verification cancelled');
    const target = `${baseUrl}/${entryFile}`;
    try {
      await page.goto(target, { waitUntil: 'load', timeout: remaining() });
    } catch (err) {
      if (signal?.aborted) throw new VerifyInfraError('verification cancelled');
      pageErrors.push({ message: sanitizeMessage(`navigation failed: ${err.message}`, baseUrl), stack: null });
    }
    if (signal?.aborted) throw new VerifyInfraError('verification cancelled');

    if (pageErrors.length === 0 && deadline > Date.now()) {
      const waitForContent =
        profile.build.kind === 'static'
          ? () => Boolean((document.body?.innerText || '').trim().length > 0)
          : () => {
              const root = document.querySelector('#root, #app');
              return Boolean(root && root.childElementCount > 0);
            };
      const waitBudget =
        profile.build.kind === 'static'
          ? Math.min(500, remaining())
          : Math.min(VERIFY_DEFAULTS.root_wait_ms, remaining());
      await page.waitForFunction(waitForContent, undefined, { timeout: waitBudget }).catch(() => {});
      const settle = Math.min(VERIFY_DEFAULTS.settle_ms, Math.max(0, remaining() - 1));
      if (settle > 0) await page.waitForTimeout(settle);
    }

    let dom = { title: '', text_excerpt: '' };
    if (deadline > Date.now()) {
      try {
        dom = await withTimeout(
          page.evaluate((maxChars) => ({
            title: document.title || '',
            text_excerpt: (document.body?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, maxChars),
          }), VERIFY_DEFAULTS.dom_text_excerpt_max),
          remaining(),
          'DOM evaluation',
        );
      } catch {
        // navigation failed or budget exhausted; keep empty DOM summary
      }
    }

    let pwaReport = null;
    if (profile.pwa) {
      pwaReport = await checkPwa({ page, context, baseUrl, pwa: profile.pwa, remaining });
    }

    const playwrightAcceptance = profile.acceptance.playwright;
    // L0 static sites are verified end-to-end here, so an empty DOM is a hard
    // failure with an actionable message. L1 keeps its existing sandbox contract
    // (empty DOM is caught by Pip hard rules) for backward compatibility.
    const enforceDomContent =
      Boolean(playwrightAcceptance.require_dom_content) && profile.build.kind === 'static';
    const domContentOk = Boolean(dom.title.trim()) && Boolean(dom.text_excerpt.trim());
    const hardFailure =
      (playwrightAcceptance.fail_on_console_errors && consoleErrors.length > 0) ||
      (playwrightAcceptance.fail_on_page_errors && pageErrors.length > 0) ||
      (playwrightAcceptance.fail_on_failed_requests && failedRequests.length > 0) ||
      (enforceDomContent && !domContentOk) ||
      (pwaReport !== null && !pwaReport.ok);

    let screenshotPngBase64 = null;
    if (captureScreenshot && !hardFailure) {
      if (deadline <= Date.now()) {
        screenshotSkippedReason = 'verification budget exhausted before screenshot';
      } else {
        try {
          const png = await withTimeout(page.screenshot({ type: 'png', fullPage: false, timeout: remaining() }), remaining(), 'screenshot');
          screenshotBytes = png.length;
          if (png.length <= VERIFY_DEFAULTS.screenshot_max_bytes) {
            screenshotPngBase64 = png.toString('base64');
          } else {
            screenshotSkippedReason = `screenshot ${png.length} bytes exceeds ${VERIFY_DEFAULTS.screenshot_max_bytes}`;
          }
        } catch (err) {
          screenshotSkippedReason = `screenshot failed: ${err.message}`;
        }
      }
    }

    const verify = {
      console_errors: consoleErrors,
      page_errors: pageErrors,
      failed_requests: failedRequests,
      dom,
      screenshot_png_base64: screenshotPngBase64,
    };
    if (pwaReport) verify.pwa = pwaReport;
    return {
      verify,
      hardFailure,
      counts: {
        console_errors: consoleErrors.length,
        page_errors: pageErrors.length,
        failed_requests: failedRequests.length,
      },
      timing: { duration_ms: Date.now() - verifyStarted },
      browser_version: browserVersion,
      screenshot_bytes: screenshotBytes,
      screenshot_skipped_reason: screenshotSkippedReason,
    };
  } finally {
    if (onAbort) signal?.removeEventListener('abort', onAbort);
    if (browser) {
      await withTimeout(browser.close(), 5000, 'browser close').catch(() => {});
    }
    await closeServer(server).catch(() => {});
  }
}

/**
 * Launch and close Chromium once outside any timed request. Cold-starting the
 * browser binary on a fresh CI runner can take 15s+ and would otherwise eat the
 * fixed 30s per-request verification budget of the first test request.
 */
export async function warmChromium(config) {
  const executablePath = findChromiumExecutable(config.chromiumPath);
  if (!executablePath) return false;
  const browser = await chromium.launch({
    executablePath,
    headless: true,
    timeout: VERIFY_DEFAULTS.timeout_ms * 2,
    args: CHROMIUM_ARGS,
  });
  await browser.close().catch(() => {});
  return true;
}
