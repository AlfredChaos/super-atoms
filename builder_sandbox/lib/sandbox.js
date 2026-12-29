import { validateRequest } from './validate.js';
import { runBuild } from './builder.js';
import { verifyDist } from './verify.js';
import { chromiumAvailable } from './chromium.js';

export function buildEnvelope(plan, { status, build, dist, verify, error }) {
  return {
    request_id: plan.request_id,
    version_id: plan.version_id,
    build_id: plan.build_id,
    status,
    build,
    dist,
    verify,
    error,
  };
}

function cancelledResult(plan) {
  return {
    httpStatus: 499,
    body: {
      error: { code: 'client_closed_request', message: 'request was cancelled by the client' },
      request_id: plan.request_id,
    },
  };
}

export async function handleBuildAndVerify(payload, config, options = {}) {
  const { signal } = options;
  const pre = validateRequest(payload);
  if (!pre.ok) return { httpStatus: pre.httpStatus, body: pre.body };
  const { plan } = pre;

  let built = null;
  try {
    if (signal?.aborted) return cancelledResult(plan);
    built = await runBuild(plan, config, { signal });
    if (signal?.aborted) return cancelledResult(plan);
    if (built.internal) {
      return {
        httpStatus: 500,
        body: {
          error: {
            code: 'internal_error',
            message: 'sandbox internal error',
          },
          request_id: plan.request_id,
        },
      };
    }
    if (!built.ok) {
      return {
        httpStatus: 200,
        body: buildEnvelope(plan, {
          status: 'failed',
          build: built.build,
          dist: null,
          verify: null,
          error: null,
        }),
      };
    }

    let verified;
    try {
      verified = await verifyDist({
        distDir: built.distDir,
        entryFile: plan.entry_file,
        captureScreenshot: plan.captureScreenshot,
        config,
        signal,
      });
      if (signal?.aborted) return cancelledResult(plan);
    } catch (err) {
      if (signal?.aborted) return cancelledResult(plan);
      // Never echo infrastructure error text (may contain browser paths) in the response.
      console.error(`[builder-sandbox] verify infrastructure error: ${err?.name || 'Error'}`);
      return {
        httpStatus: 500,
        body: {
          error: {
            code: 'internal_error',
            message: 'page verification infrastructure failed',
          },
          request_id: plan.request_id,
        },
      };
    }

    const hardFailure = verified.hardFailure;
    return {
      httpStatus: 200,
      body: buildEnvelope(plan, {
        status: hardFailure ? 'failed' : 'passed',
        build: built.build,
        dist: built.dist,
        verify: verified.verify,
        error: hardFailure
          ? {
              code: 'verify_failed',
              message: 'page verification reported hard errors',
              details: verified.counts,
            }
          : null,
      }),
    };
  } catch (err) {
    if (signal?.aborted) return cancelledResult(plan);
    console.error(`[builder-sandbox] unexpected request error: ${err?.name || 'Error'}`);
    return {
      httpStatus: 500,
      body: {
        error: {
          code: 'internal_error',
          message: 'unexpected sandbox error',
        },
        request_id: plan.request_id,
      },
    };
  } finally {
    if (built?.cleanup) await built.cleanup();
  }
}

export async function handleHealthz(config) {
  const chromiumOk = chromiumAvailable(config.chromiumPath);
  return {
    httpStatus: chromiumOk ? 200 : 503,
    body: {
      status: chromiumOk ? 'ok' : 'error',
      runtime: 'node',
      chromium: chromiumOk ? 'ok' : 'unavailable',
    },
  };
}
