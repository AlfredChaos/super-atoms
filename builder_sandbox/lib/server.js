import http from 'node:http';
import { pathToFileURL } from 'node:url';
import { resolveConfig } from './config.js';
import { handleBuildAndVerify, handleHealthz } from './sandbox.js';

function sendJson(res, httpStatus, body, extraHeaders = {}) {
  if (res.writableEnded || res.destroyed) return;
  const payload = JSON.stringify(body);
  res.writeHead(httpStatus, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(payload),
    'cache-control': 'no-store',
    ...extraHeaders,
  });
  res.end(payload);
}

function readJsonBody(req, maxBytes) {
  return new Promise((resolve) => {
    let settled = false;
    let size = 0;
    let exceeded = false;
    const chunks = [];

    const finish = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };
    const tooLarge = () => ({
      ok: false,
      httpStatus: 413,
      error: { code: 'limits_exceeded', message: `request body exceeds ${maxBytes} bytes` },
    });

    const contentLength = Number(req.headers['content-length']);
    if (Number.isFinite(contentLength) && contentLength > maxBytes) {
      req.resume();
      finish(tooLarge());
      return;
    }

    req.on('data', (chunk) => {
      if (settled) return;
      size += chunk.length;
      if (size > maxBytes) {
        exceeded = true;
        chunks.length = 0;
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (settled) return;
      if (exceeded) {
        finish(tooLarge());
        return;
      }
      const raw = Buffer.concat(chunks).toString('utf8');
      if (!raw.trim()) {
        finish({ ok: false, httpStatus: 400, error: { code: 'bad_request', message: 'request body is empty' } });
        return;
      }
      try {
        const parsed = JSON.parse(raw);
        if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
          finish({ ok: false, httpStatus: 400, error: { code: 'bad_request', message: 'request body must be a JSON object' } });
          return;
        }
        finish({ ok: true, body: parsed });
      } catch {
        finish({ ok: false, httpStatus: 400, error: { code: 'bad_request', message: 'request body is not valid JSON' } });
      }
    });
    req.on('error', () => {
      finish({ ok: false, httpStatus: 400, error: { code: 'bad_request', message: 'failed to read request body' } });
    });
    req.on('aborted', () => {
      finish({ ok: false, httpStatus: 400, error: { code: 'bad_request', message: 'request aborted' } });
    });
  });
}

export function createSandboxServer(overrides = {}) {
  const config = resolveConfig(overrides);
  let inFlight = 0;

  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url || '/', 'http://127.0.0.1');

      if (req.method === 'GET' && url.pathname === '/healthz') {
        const result = await handleHealthz(config);
        sendJson(res, result.httpStatus, result.body);
        return;
      }

      if (req.method === 'POST' && url.pathname === '/internal/build-and-verify') {
        const contentType = String(req.headers['content-type'] || '').toLowerCase();
        if (!contentType.startsWith('application/json')) {
          sendJson(res, 400, {
            error: { code: 'bad_request', message: 'content-type must be application/json' },
            request_id: null,
          });
          return;
        }

        if (inFlight >= config.maxConcurrency) {
          sendJson(
            res,
            503,
            {
              error: {
                code: 'overloaded',
                message: `sandbox is busy (max_concurrency=${config.maxConcurrency}); retry later`,
              },
              request_id: null,
            },
            { 'retry-after': '2' },
          );
          return;
        }

        inFlight += 1;
        try {
          const parsed = await readJsonBody(req, config.maxBodyBytes);
          if (!parsed.ok) {
            sendJson(res, parsed.httpStatus, { error: parsed.error, request_id: null });
            return;
          }

          const controller = new AbortController();
          const onClose = () => {
            if (!res.writableEnded) controller.abort();
          };
          res.on('close', onClose);
          try {
            const result = await handleBuildAndVerify(parsed.body, config, { signal: controller.signal });
            sendJson(res, result.httpStatus, result.body);
          } finally {
            res.removeListener('close', onClose);
          }
        } finally {
          inFlight -= 1;
        }
        return;
      }

      sendJson(res, 404, {
        error: { code: 'not_found', message: 'route not found' },
        request_id: null,
      });
    } catch {
      sendJson(res, 500, {
        error: { code: 'internal_error', message: 'sandbox request failed unexpectedly' },
        request_id: null,
      });
    }
  });
  server.requestTimeout = 180000;
  server.headersTimeout = 65000;
  server.maxConcurrency = config.maxConcurrency;
  server.getInFlight = () => inFlight;
  return server;
}

function start() {
  const config = resolveConfig();
  const server = createSandboxServer(config);
  server.listen(config.port, config.host, () => {
    const address = server.address();
    const port = typeof address === 'object' && address ? address.port : config.port;
    console.log(`builder-sandbox listening on ${config.host}:${port}`);
  });

  let shuttingDown = false;
  const shutdown = (signal) => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`builder-sandbox received ${signal}, shutting down`);
    const force = setTimeout(() => {
      server.closeAllConnections?.();
      process.exit(1);
    }, 25000);
    force.unref();
    server.close(() => {
      clearTimeout(force);
      process.exit(0);
    });
    server.closeIdleConnections?.();
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  start();
}
