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

function staticVerifyFailureMessage(verify) {
  const counts = {
    console_errors: verify.console_errors?.length ?? 0,
    page_errors: verify.page_errors?.length ?? 0,
    failed_requests: verify.failed_requests?.length ?? 0,
  };
  const dom = verify.dom || {};
  const parts = [];
  if (counts.console_errors > 0) {
    parts.push(`页面出现 ${counts.console_errors} 条 console 报错，请检查脚本错误并修复`);
  }
  if (counts.page_errors > 0) {
    parts.push(`页面有 ${counts.page_errors} 个运行时报错，请检查 JS 语法或未定义变量`);
  }
  if (counts.failed_requests > 0) {
    parts.push(`有 ${counts.failed_requests} 个资源请求失败，请确认所有 CSS/JS/图片都使用本地相对路径（如 ./styles.css、./app.js）且未访问外部网络`);
  }
  if (!String(dom.title || '').trim() || !String(dom.text_excerpt || '').trim()) {
    parts.push('页面标题或正文为空，请确认 index.html 的 <title> 与页面主体渲染了可见内容');
  }
  const pwa = verify.pwa;
  if (pwa && !pwa.ok) {
    const detail = Array.isArray(pwa.errors) && pwa.errors.length > 0 ? `：${pwa.errors.slice(0, 3).join('；')}` : '';
    parts.push(`PWA 检查未通过${detail}，请检查 manifest.webmanifest 字段、图标、sw.js 注册与离线缓存`);
  }
  return `页面验证失败：${parts.join('；') || '页面存在硬错误'}。修复后重试。`;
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
        profile: plan.profile,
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
              message:
                plan.profile.build.kind === 'static'
                  ? staticVerifyFailureMessage(verified.verify)
                  : 'page verification reported hard errors',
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
