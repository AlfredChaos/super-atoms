import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import zlib from 'node:zlib';

const LOG_LIMIT = 256 * 1024;
const BINARY_EXTENSIONS = new Set([
  '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.ico', '.bmp',
  '.woff', '.woff2', '.ttf', '.otf', '.eot',
  '.mp3', '.mp4', '.webm', '.ogg', '.wav', '.pdf', '.wasm', '.zip', '.gz', '.br',
]);

export function sanitizeText(text, { workDir, npmCacheDir, tmpRoot, extraPaths = [] } = {}) {
  let out = String(text ?? '');
  const replacements = [
    [npmCacheDir, '<npm-cache>'],
    [workDir, '<workdir>'],
    [tmpRoot, '<tmp>'],
    ...extraPaths.map((p) => [p, '<workdir>']),
  ];
  // Longest first so nested paths collapse to the most specific token.
  replacements.sort((a, b) => (b[0]?.length || 0) - (a[0]?.length || 0));
  for (const [from, to] of replacements) {
    if (from && from.length > 1) out = out.split(from).join(to);
  }
  return out;
}

function killProcessTree(child) {
  if (!child || child.exitCode !== null) return;
  try {
    if (process.platform !== 'win32' && child.pid) {
      process.kill(-child.pid, 'SIGKILL');
      return;
    }
  } catch {
    // fall through to child.kill
  }
  try {
    child.kill('SIGKILL');
  } catch {
    // already gone
  }
}

function runProcess(command, args, { cwd, env, timeoutMs, logLimit = LOG_LIMIT, signal }) {
  return new Promise((resolve) => {
    const startedAt = Date.now();
    if (signal?.aborted) {
      resolve({ code: null, signal: null, log: '', timedOut: false, aborted: true, duration_ms: 0 });
      return;
    }
    let child;
    try {
      child = spawn(command, args, {
        cwd,
        env,
        detached: process.platform !== 'win32',
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch (error) {
      resolve({ code: null, signal: null, log: '', timedOut: false, spawnError: error, duration_ms: Date.now() - startedAt });
      return;
    }

    let log = '';
    let logTruncated = false;
    let timedOut = false;
    let aborted = false;
    let settled = false;
    const append = (chunk) => {
      if (log.length >= logLimit) {
        logTruncated = true;
        return;
      }
      const text = chunk.toString('utf8');
      if (log.length + text.length > logLimit) {
        log += text.slice(0, logLimit - log.length);
        logTruncated = true;
      } else {
        log += text;
      }
    };
    child.stdout.on('data', append);
    child.stderr.on('data', append);

    const onAbort = () => {
      aborted = true;
      killProcessTree(child);
    };
    signal?.addEventListener('abort', onAbort, { once: true });

    const timer = setTimeout(() => {
      timedOut = true;
      killProcessTree(child);
    }, Math.max(1, Math.floor(timeoutMs)));

    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      resolve({ ...result, log, logTruncated, timedOut, aborted, duration_ms: Date.now() - startedAt });
    };
    child.on('error', (error) => finish({ code: null, signal: null, spawnError: error }));
    child.on('close', (code, signal) => finish({ code, signal }));
  });
}

function buildEnv(workDir, npmCacheDir, { ignoreScripts, nodeEnv }) {
  return {
    PATH: process.env.PATH || '/usr/local/bin:/usr/bin:/bin',
    HOME: workDir,
    TMPDIR: path.join(workDir, '.tmp'),
    LANG: 'C.UTF-8',
    CI: '1',
    NO_COLOR: '1',
    FORCE_COLOR: '0',
    // NODE_ENV=production makes npm install skip devDependencies (vite/tsc), so
    // only set it for the build command.
    ...(nodeEnv ? { NODE_ENV: nodeEnv } : {}),
    npm_config_cache: npmCacheDir,
    npm_config_offline: 'true',
    npm_config_ignore_scripts: ignoreScripts ? 'true' : 'false',
    npm_config_audit: 'false',
    npm_config_fund: 'false',
    npm_config_update_notifier: 'false',
    npm_config_userconfig: path.join(workDir, '.npmrc-empty'),
  };
}

async function writePlanTree(workDir, plan) {
  await fs.mkdir(path.join(workDir, '.tmp'), { recursive: true });
  await fs.writeFile(path.join(workDir, '.npmrc-empty'), '', 'utf8');
  for (const [filePath, content] of Object.entries(plan.files)) {
    const abs = path.join(workDir, filePath);
    await fs.mkdir(path.dirname(abs), { recursive: true });
    await fs.writeFile(abs, content, 'utf8');
  }
  // Overwrite package.json with the sanitized manifest: canonical scripts only,
  // no install hooks, no overrides/workspaces, whitelisted deps only.
  await fs.writeFile(path.join(workDir, 'package.json'), `${JSON.stringify(plan.sanitizedPackageJson, null, 2)}\n`, 'utf8');
  for (const asset of plan.assets) {
    const abs = path.join(workDir, asset.path);
    await fs.mkdir(path.dirname(abs), { recursive: true });
    await fs.writeFile(abs, asset.buffer);
  }
}

function encodeDistFile(buffer, filePath) {
  const ext = path.extname(filePath).toLowerCase();
  if (BINARY_EXTENSIONS.has(ext)) return { encoding: 'base64', content: buffer.toString('base64') };
  const text = buffer.toString('utf8');
  if (!text.includes('\u0000') && Buffer.from(text, 'utf8').equals(buffer)) {
    return { encoding: 'utf8', content: text };
  }
  return { encoding: 'base64', content: buffer.toString('base64') };
}

class DistLimitError extends Error {
  constructor(field, actual, limit) {
    super(`dist ${field} exceeds limit: ${actual} > ${limit}`);
    this.field = field;
    this.actual = actual;
    this.limit = limit;
  }
}

class DistBuildError extends Error {
  constructor(message) {
    super(message);
    this.code = 'build_failed';
  }
}

async function collectDist(distDir, limits, profile) {
  const filesOnDisk = [];
  let statBytes = 0;

  async function walk(dir, rel) {
    const entries = await fs.readdir(dir, { withFileTypes: true });
    entries.sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      const abs = path.join(dir, entry.name);
      const relPath = rel ? `${rel}/${entry.name}` : entry.name;
      const stat = await fs.lstat(abs);
      if (stat.isSymbolicLink()) throw new DistBuildError(`symlink in dist is not allowed: ${relPath}`);
      if (stat.isDirectory()) {
        await walk(abs, relPath);
      } else if (stat.isFile()) {
        if (filesOnDisk.length + 1 > limits.max_dist_files) {
          throw new DistLimitError('max_dist_files', filesOnDisk.length + 1, limits.max_dist_files);
        }
        statBytes += stat.size;
        if (statBytes > limits.max_dist_bytes) {
          throw new DistLimitError('max_dist_bytes', statBytes, limits.max_dist_bytes);
        }
        filesOnDisk.push({ relPath, abs });
      } else {
        throw new DistBuildError(`unsupported file type in dist: ${relPath}`);
      }
    }
  }

  try {
    await walk(distDir, '');
  } catch (err) {
    if (err instanceof DistLimitError || err instanceof DistBuildError) throw err;
    if (err.code === 'ENOENT') throw new DistBuildError('dist directory was not produced');
    throw err;
  }
  const outputDir = profile.build.output_dir;
  const requiredOutputs = profile.build.required_output.map((item) =>
    item.startsWith(`${outputDir}/`) ? item.slice(outputDir.length + 1) : item,
  );
  for (const requiredPath of requiredOutputs) {
    if (!filesOnDisk.some((f) => f.relPath === requiredPath)) {
      throw new DistBuildError(`${outputDir}/${requiredPath} was not produced`);
    }
  }

  const files = [];
  let totalBytes = 0;
  for (const file of filesOnDisk) {
    const buffer = await fs.readFile(file.abs);
    totalBytes += buffer.length;
    if (totalBytes > limits.max_dist_bytes) {
      throw new DistLimitError('max_dist_bytes', totalBytes, limits.max_dist_bytes);
    }
    const encoded = encodeDistFile(buffer, file.relPath);
    files.push({ path: file.relPath, ...encoded });
  }
  return {
    dist: { files, file_count: files.length, total_bytes: totalBytes },
  };
}

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
function pngChunk(type, data) {
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const out = Buffer.alloc(body.length + 8);
  out.writeUInt32BE(data.length, 0);
  body.copy(out, 4);
  out.writeUInt32BE(zlib.crc32(body), body.length + 4);
  return out;
}
function renderPwaIconPng(size, background, foreground, maskable) {
  const rgb = (v) => [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16));
  const bg = rgb(background);
  const fg = rgb(foreground);
  const radius = size * (maskable ? 0.28 : 0.32);
  const center = (size - 1) / 2;
  const raw = Buffer.alloc((1 + size * 4) * size);
  for (let y = 0; y < size; y += 1) {
    const offset = y * (1 + size * 4);
    for (let x = 0; x < size; x += 1) {
      const color = (x - center) ** 2 + (y - center) ** 2 <= radius ** 2 ? fg : bg;
      raw.set([...color, 255], offset + 1 + x * 4);
    }
  }
  const ihdr = Buffer.from([0, 0, 0, 0, 0, 0, 0, 0, 8, 6, 0, 0, 0]);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  return Buffer.concat([PNG_SIGNATURE, pngChunk('IHDR', ihdr), pngChunk('IDAT', zlib.deflateSync(raw)), pngChunk('IEND', Buffer.alloc(0))]);
}
async function writePwaIcons(distRoot, pwa) {
  if (!pwa) return 0;
  let count = 0;
  for (const icon of pwa.icons) {
    const abs = path.resolve(distRoot, icon.src);
    if (!abs.startsWith(`${distRoot}${path.sep}`)) continue;
    if (await fs.access(abs).then(() => true, () => false)) continue;
    await fs.mkdir(path.dirname(abs), { recursive: true });
    const [width] = icon.sizes.split('x').map(Number);
    await fs.writeFile(abs, renderPwaIconPng(width, pwa.background_color, pwa.theme_color, icon.purpose === 'maskable'));
    count += 1;
  }
  return count;
}
function mapStaticDistPath(sourcePath) {
  const rel = sourcePath.startsWith('public/') ? sourcePath.slice('public/'.length) : sourcePath;
  if (
    !rel ||
    rel.startsWith('/') ||
    rel.includes('\\') ||
    rel.split('/').some((seg) => seg === '' || seg === '.' || seg === '..')
  ) {
    throw new DistBuildError(`静态构建失败：源文件路径 "${sourcePath}" 无法映射到安全的 dist 路径；请使用规范化相对路径。`);
  }
  return rel;
}

// L0 pure-static build: copy validated source files + assets into dist as-is.
// No package.json, no dependency install and no build subprocess are involved.
async function writeStaticDist(workDir, plan) {
  const outputDir = plan.profile.build.output_dir;
  const distRoot = path.resolve(workDir, outputDir);
  await fs.mkdir(distRoot, { recursive: true, mode: 0o700 });
  const entries = [];
  for (const [filePath, content] of Object.entries(plan.files)) {
    entries.push({ source: filePath, rel: mapStaticDistPath(filePath), buffer: Buffer.from(content, 'utf8') });
  }
  for (const asset of plan.assets) {
    entries.push({ source: asset.path, rel: mapStaticDistPath(asset.path), buffer: asset.buffer });
  }
  const seen = new Map();
  for (const entry of entries) {
    if (seen.has(entry.rel)) {
      throw new DistBuildError(
        `静态构建失败：多个源文件映射到同一产物路径 "${entry.rel}"（${seen.get(entry.rel)} 与 ${entry.source}）；请避免根目录文件与 public/ 下同名文件冲突。`,
      );
    }
    seen.set(entry.rel, entry.source);
    const abs = path.resolve(distRoot, entry.rel);
    if (abs !== distRoot && !abs.startsWith(`${distRoot}${path.sep}`)) {
      throw new DistBuildError(`静态构建失败：产物路径 "${entry.rel}" 越界；请使用规范的相对路径。`);
    }
    await fs.mkdir(path.dirname(abs), { recursive: true });
    await fs.writeFile(abs, entry.buffer);
  }
  const generated = await writePwaIcons(distRoot, plan.profile.pwa);
  return { distRoot, fileCount: entries.length + generated };
}

async function runStaticBuild(plan, { signal, startedAt, workDir, cleanup }) {
  const { limits, profile } = plan;
  if (signal?.aborted) {
    return failure({
      code: 'cancelled',
      message: 'build cancelled: client disconnected',
      details: { stage: 'build' },
      duration_ms: Date.now() - startedAt,
      log: '',
      install_ms: 0,
      build_ms: 0,
      cleanup,
    });
  }
  const buildStarted = Date.now();
  let written;
  try {
    written = await writeStaticDist(workDir, plan);
  } catch (err) {
    const message = err instanceof DistBuildError
      ? err.message
      : '静态构建失败：无法生成 dist 静态文件。';
    return failure({
      code: 'build_failed',
      message,
      details: { stage: 'dist', profile_id: profile.id },
      duration_ms: Date.now() - startedAt,
      log: '',
      install_ms: 0,
      build_ms: Date.now() - buildStarted,
      cleanup,
    });
  }
  const buildMs = Date.now() - buildStarted;
  const log = `static build: copied ${written.fileCount} files to ${profile.build.output_dir}\n`;
  if (signal?.aborted) {
    return failure({
      code: 'cancelled',
      message: 'build cancelled: client disconnected',
      details: { stage: 'build' },
      duration_ms: Date.now() - startedAt,
      log,
      install_ms: 0,
      build_ms: buildMs,
      cleanup,
    });
  }
  if (Date.now() - startedAt > limits.timeout_ms) {
    return failure({
      code: 'timeout',
      message: `静态构建超过 timeout_ms=${limits.timeout_ms}`,
      details: { stage: 'build', timeout_ms: limits.timeout_ms },
      duration_ms: Date.now() - startedAt,
      log,
      install_ms: 0,
      build_ms: buildMs,
      cleanup,
    });
  }
  await fs.chmod(written.distRoot, 0o700).catch(() => {});
  let collected;
  try {
    collected = await collectDist(written.distRoot, limits, profile);
  } catch (err) {
    if (err instanceof DistLimitError) {
      const label = err.field === 'max_dist_files' ? '产物文件数' : '产物总大小';
      return failure({
        code: 'limits_exceeded',
        message: `静态构建产物超过限制：${label} ${err.actual} 超过上限 ${err.limit}；请减少文件数量或压缩静态资源后重试。`,
        details: { field: err.field, actual: err.actual, limit: err.limit, stage: 'dist' },
        duration_ms: Date.now() - startedAt,
        log,
        install_ms: 0,
        build_ms: buildMs,
        cleanup,
      });
    }
    if (err instanceof DistBuildError) {
      const missingOutput = /^(.+) was not produced$/.exec(err.message);
      const message = missingOutput
        ? `静态构建失败：产物 ${missingOutput[1]} 未生成；请确认根目录存在 ${profile.entry}。`
        : err.message;
      return failure({
        code: 'build_failed',
        message,
        details: { stage: 'dist' },
        duration_ms: Date.now() - startedAt,
        log,
        install_ms: 0,
        build_ms: buildMs,
        cleanup,
      });
    }
    if (signal?.aborted) {
      return failure({
        code: 'cancelled',
        message: 'build cancelled: client disconnected',
        details: { stage: 'dist' },
        duration_ms: Date.now() - startedAt,
        log,
        install_ms: 0,
        build_ms: buildMs,
        cleanup,
      });
    }
    return failure({
      code: 'internal_error',
      message: 'failed to collect build output',
      details: { stage: 'dist' },
      duration_ms: Date.now() - startedAt,
      log,
      install_ms: 0,
      build_ms: buildMs,
      cleanup,
    });
  }
  return {
    ok: true,
    build: {
      status: 'passed',
      duration_ms: Date.now() - startedAt,
      log,
      error: null,
    },
    dist: collected.dist,
    distDir: written.distRoot,
    workDir,
    timings: { install_ms: 0, build_ms: buildMs },
    cleanup,
  };
}

/**
 * Execute the build phase for a validated plan. Always returns a cleanup hook
 * so the caller can remove the per-request temp directory in a finally block.
 */
export async function runBuild(plan, config, options = {}) {
  const { limits } = plan;
  const { signal } = options;
  const tmpRoot = config.tmpRoot;
  await fs.mkdir(tmpRoot, { recursive: true, mode: 0o700 });
  // Same-uid processes can still traverse 0700 dirs; this only blocks other
  // uids and keeps the per-request tree narrow (S-01, see README residual).
  await fs.chmod(tmpRoot, 0o700).catch(() => {});
  const workDir = await fs.mkdtemp(path.join(tmpRoot, 'build-'));
  await fs.chmod(workDir, 0o700).catch(() => {});
  const startedAt = Date.now();
  const cleanup = async () => {
    await fs.rm(workDir, { recursive: true, force: true }).catch(() => {});
  };
  const pathTokens = { workDir, npmCacheDir: config.npmCacheDir, tmpRoot };

  try {
    if (plan.profile.build.kind === 'static') {
      return await runStaticBuild(plan, { signal, startedAt, workDir, cleanup });
    }
    await writePlanTree(workDir, plan);

    const deadline = startedAt + limits.timeout_ms;
    const installStarted = Date.now();
    const install = await runProcess(
      config.npmCommand,
      ['install', '--offline', '--ignore-scripts', '--no-audit', '--no-fund', '--no-progress', '--cache', config.npmCacheDir],
      {
        cwd: workDir,
        env: buildEnv(workDir, config.npmCacheDir, { ignoreScripts: true }),
        timeoutMs: Math.max(1, deadline - Date.now()),
        signal,
      },
    );
    const installMs = Date.now() - installStarted;

    const installLog = truncateLog(sanitizeText(install.log, pathTokens));
    if (signal?.aborted || install.aborted) {
      return failure({
        code: 'cancelled',
        message: 'build cancelled: client disconnected',
        details: { stage: 'install' },
        duration_ms: Date.now() - startedAt,
        log: installLog,
        install_ms: installMs,
        build_ms: 0,
        cleanup,
      });
    }
    if (install.timedOut) {
      return failure({
        code: 'timeout',
        message: `npm install exceeded timeout_ms=${limits.timeout_ms}`,
        details: { stage: 'install', timeout_ms: limits.timeout_ms },
        duration_ms: Date.now() - startedAt,
        log: installLog,
        install_ms: installMs,
        build_ms: 0,
        cleanup,
      });
    }
    if (install.spawnError || install.code !== 0) {
      return failure({
        code: 'build_failed',
        message: `npm install --offline failed${install.code !== null ? ` (exit ${install.code})` : ''}`,
        details: { stage: 'install', exit_code: install.code, signal: install.signal },
        duration_ms: Date.now() - startedAt,
        log: installLog,
        install_ms: installMs,
        build_ms: 0,
        cleanup,
      });
    }

    const remaining = deadline - Date.now();
    if (remaining <= 0) {
      return failure({
        code: 'timeout',
        message: `build exceeded timeout_ms=${limits.timeout_ms}`,
        details: { stage: 'build', timeout_ms: limits.timeout_ms },
        duration_ms: Date.now() - startedAt,
        log: installLog,
        install_ms: installMs,
        build_ms: 0,
        cleanup,
      });
    }

    const buildStarted = Date.now();
    const build = await runProcess(
      config.npmCommand,
      ['run', 'build'],
      {
        cwd: workDir,
        env: buildEnv(workDir, config.npmCacheDir, { ignoreScripts: false, nodeEnv: 'production' }),
        timeoutMs: remaining,
        signal,
      },
    );
    const buildMs = Date.now() - buildStarted;
    const rawCombined = `${installLog}${installLog && !installLog.endsWith('\n') ? '\n' : ''}${build.log || ''}`;
    const combinedLog = truncateLog(sanitizeText(rawCombined, pathTokens));

    if (signal?.aborted || build.aborted) {
      return failure({
        code: 'cancelled',
        message: 'build cancelled: client disconnected',
        details: { stage: 'build' },
        duration_ms: Date.now() - startedAt,
        log: combinedLog,
        install_ms: installMs,
        build_ms: buildMs,
        cleanup,
      });
    }
    if (build.timedOut) {
      return failure({
        code: 'timeout',
        message: `npm run build exceeded timeout_ms=${limits.timeout_ms}`,
        details: { stage: 'build', timeout_ms: limits.timeout_ms },
        duration_ms: Date.now() - startedAt,
        log: combinedLog,
        install_ms: installMs,
        build_ms: buildMs,
        cleanup,
      });
    }
    if (build.spawnError || build.code !== 0) {
      return failure({
        code: 'build_failed',
        message: `npm run build failed${build.code !== null ? ` (exit ${build.code})` : ''}`,
        details: { stage: 'build', exit_code: build.code, signal: build.signal },
        duration_ms: Date.now() - startedAt,
        log: combinedLog,
        install_ms: installMs,
        build_ms: buildMs,
        cleanup,
      });
    }

    const distDir = path.join(workDir, plan.profile.build.output_dir);
    await fs.chmod(distDir, 0o700).catch(() => {});
    let collected;
    try {
      collected = await collectDist(distDir, limits, plan.profile);
    } catch (err) {
      if (err instanceof DistLimitError) {
        return {
          ok: false,
          build: {
            status: 'failed',
            duration_ms: Date.now() - startedAt,
            log: combinedLog,
            error: {
              code: 'limits_exceeded',
              message: err.message,
              details: { field: err.field, actual: err.actual, limit: err.limit, stage: 'dist' },
            },
          },
          timings: { install_ms: installMs, build_ms: buildMs },
          cleanup,
        };
      }
      if (err instanceof DistBuildError) {
        return failure({
          code: 'build_failed',
          message: err.message,
          details: { stage: 'dist' },
          duration_ms: Date.now() - startedAt,
          log: combinedLog,
          install_ms: installMs,
          build_ms: buildMs,
          cleanup,
        });
      }
      if (signal?.aborted) {
        return failure({
          code: 'cancelled',
          message: 'build cancelled: client disconnected',
          details: { stage: 'dist' },
          duration_ms: Date.now() - startedAt,
          log: combinedLog,
          install_ms: installMs,
          build_ms: buildMs,
          cleanup,
        });
      }
      return failure({
        code: 'internal_error',
        message: 'failed to collect build output',
        details: { stage: 'dist' },
        duration_ms: Date.now() - startedAt,
        log: combinedLog,
        install_ms: installMs,
        build_ms: buildMs,
        cleanup,
      });
    }

    return {
      ok: true,
      build: {
        status: 'passed',
        duration_ms: Date.now() - startedAt,
        log: combinedLog,
        error: null,
      },
      dist: collected.dist,
      distDir,
      workDir,
      timings: { install_ms: installMs, build_ms: buildMs },
      cleanup,
    };
  } catch (err) {
    await cleanup();
    return {
      ok: false,
      internal: true,
      error: { code: 'internal_error', message: 'sandbox build failed unexpectedly' },
    };
  }
}

function truncateLog(log) {
  return log.length > LOG_LIMIT ? log.slice(0, LOG_LIMIT) : log;
}

function failure({ code, message, details, duration_ms, log, install_ms, build_ms, cleanup }) {
  const internal = code === 'internal_error';
  // Build timeouts are retryable (worker normalizes this too, contract parity).
  const errorDetails =
    code === 'timeout' ? { ...(details || {}), retryable: true } : details;
  return {
    ok: false,
    ...(internal ? { internal: true } : {}),
    build: {
      status: internal ? 'error' : 'failed',
      duration_ms,
      log,
      error: { code, message, details: errorDetails },
    },
    timings: { install_ms, build_ms },
    cleanup,
  };
}
