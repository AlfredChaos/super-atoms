import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { findChromiumExecutable } from './chromium.js';
import { VERIFY_DEFAULTS } from './config.js';

export class VerifyInfraError extends Error {}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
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
  return new Promise((resolve) => server.close(() => resolve()));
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
  return stack
    .split('\n')
    .slice(0, 6)
    .map((line) => {
      if (baseUrl && line.includes(baseUrl)) return line.split(baseUrl).join('');
      return line.replace(/https?:\/\/(?:127\.0\.0\.1|localhost):\d+/g, '');
    })
    .join('\n');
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
 * which proves the verification needs no external network.
 */
export async function verifyDist({ distDir, entryFile, captureScreenshot, config }) {
  const server = createDistServer(distDir);
  let port;
  try {
    port = await listen(server);
  } catch (err) {
    throw new VerifyInfraError(`failed to start local static server: ${err.message}`);
  }

  const baseUrl = `http://127.0.0.1:${port}`;
  const verifyStarted = Date.now();
  const consoleErrors = [];
  const pageErrors = [];
  const failedRequests = [];
  const seenFailed = new Set();
  const blockedExternal = new Set();
  let browser = null;
  let browserVersion = null;
  let screenshotBytes = 0;
  let screenshotSkippedReason = null;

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
    if (!executablePath) throw new VerifyInfraError('Chromium executable not found (set SANDBOX_CHROMIUM_PATH)');

    try {
      browser = await chromium.launch({
        executablePath,
        headless: true,
        args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--disable-background-networking'],
      });
      browserVersion = browser.version();
    } catch (err) {
      throw new VerifyInfraError(`Chromium launch failed: ${err.message}`);
    }

    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      deviceScaleFactor: 1,
      serviceWorkers: 'block',
    });
    const page = await context.newPage();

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
        message: err.message || String(err),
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
      if (url.hostname === '127.0.0.1' || url.hostname === 'localhost') {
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

    const target = `${baseUrl}/${entryFile}`;
    try {
      await page.goto(target, { waitUntil: 'load', timeout: VERIFY_DEFAULTS.timeout_ms });
    } catch (err) {
      pageErrors.push({ message: `navigation failed: ${err.message}`, stack: null });
    }

    if (pageErrors.length === 0) {
      await page
        .waitForFunction(
          () => {
            const root = document.querySelector('#root');
            return Boolean(root && root.childElementCount > 0);
          },
          undefined,
          { timeout: 3000 },
        )
        .catch(() => {});
      await page.waitForTimeout(VERIFY_DEFAULTS.settle_ms);
    }

    let dom = { title: '', text_excerpt: '' };
    try {
      dom = await page.evaluate((maxChars) => ({
        title: document.title || '',
        text_excerpt: (document.body?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, maxChars),
      }), VERIFY_DEFAULTS.dom_text_excerpt_max);
    } catch {
      // navigation failed; keep empty DOM summary
    }

    const hardFailure = consoleErrors.length > 0 || pageErrors.length > 0 || failedRequests.length > 0;

    let screenshotPngBase64 = null;
    if (captureScreenshot && !hardFailure) {
      try {
        const png = await page.screenshot({ type: 'png', fullPage: false });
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

    return {
      verify: {
        console_errors: consoleErrors,
        page_errors: pageErrors,
        failed_requests: failedRequests,
        dom,
        screenshot_png_base64: screenshotPngBase64,
      },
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
      chromium_executable: executablePath,
    };
  } finally {
    if (browser) await browser.close().catch(() => {});
    await closeServer(server).catch(() => {});
  }
}
