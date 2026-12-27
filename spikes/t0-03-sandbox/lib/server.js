import http from 'node:http';
import { pathToFileURL } from 'node:url';
import { resolveConfig } from './config.js';
import { handleBuildAndVerify, handleHealthz } from './sandbox.js';

function sendJson(res, httpStatus, body) {
  if (res.writableEnded) return;
  const payload = JSON.stringify(body);
  res.writeHead(httpStatus, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(payload),
    'cache-control': 'no-store',
  });
  res.end(payload);
}

function readJsonBody(req, maxBytes) {
  return new Promise((resolve) => {
    let settled = false;
    let size = 0;
    const chunks = [];

    const finish = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    req.on('data', (chunk) => {
      if (settled) return;
      size += chunk.length;
      if (size > maxBytes) {
        finish({
          ok: false,
          httpStatus: 413,
          error: { code: 'limits_exceeded', message: `request body exceeds ${maxBytes} bytes` },
        });
        req.resume();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (settled) return;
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

  return http.createServer(async (req, res) => {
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

        const parsed = await readJsonBody(req, config.maxBodyBytes);
        if (!parsed.ok) {
          sendJson(res, parsed.httpStatus, { error: parsed.error, request_id: null });
          return;
        }

        const result = await handleBuildAndVerify(parsed.body, config);
        sendJson(res, result.httpStatus, result.body);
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
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT || 8080);
  const server = createSandboxServer();
  server.listen(port, '127.0.0.1', () => {
    const address = server.address();
    console.log(`builder-sandbox spike listening on http://127.0.0.1:${address.port}`);
  });
}
