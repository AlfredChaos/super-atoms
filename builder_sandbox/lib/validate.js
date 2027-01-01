import path from 'node:path';
import { serverDefaultsForProfile } from './config.js';
import {
  DEFAULT_PROFILE_ID,
  PROFILES,
  dependencyPolicies,
  evaluateSpecifier,
  getProfile,
} from './profile.js';

const L0_FORBIDDEN_EXTENSIONS = new Set([
  '.py', '.pyw', '.rb', '.php', '.go', '.rs', '.java', '.kt', '.kts', '.cs',
  '.c', '.cc', '.cpp', '.h', '.hpp', '.sh', '.bash', '.sql',
  '.ts', '.tsx', '.jsx', '.mts', '.cts', '.vue', '.svelte',
]);
const L0_FORBIDDEN_NAMES = new Set([
  'package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml',
  'requirements.txt', 'pyproject.toml', 'pipfile', 'pipfile.lock', 'poetry.lock',
  'dockerfile', 'docker-compose.yml', 'vercel.json', 'netlify.toml',
]);
const LIMIT_KEYS = [
  'max_files',
  'max_source_bytes',
  'max_dist_bytes',
  'max_dist_files',
  'timeout_ms',
  'max_assets_bytes',
  'max_assets',
];
const JS_EXTENSIONS = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.mts', '.cts', '.vue']);
const CSS_EXTENSIONS = new Set(['.css', '.scss', '.sass', '.less']);
const BASE64_STRICT = /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;
// Baked assets are binary-only: MIME must match the extension exactly, and the
// extension must be on this frozen whitelist. verify.js serves the same MIME
// per extension. HTML/SVG/JS/CSS and other executable types are rejected.
const ASSET_MIME_BY_EXT = Object.freeze({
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
  '.mp4': 'video/mp4',
  '.webm': 'video/webm',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
});
const SCRIPT_CONTENT_PREFIXES = ['<!doctype html', '<html', '<svg', '<script', '<?php', '<%', '#!'];
// Static blocklist for build-time Node escape hatches (S-01). The import scanner
// above only sees literal `import ... from` / `require('...')` specifiers;
// `process.getBuiltinModule('node:fs')` (Node >= 22.3) and friends bypass it.
// This is best-effort defense in depth: per-request processes still share one
// uid inside the Pod until builds get their own Pod/uid (see README residual).
const FORBIDDEN_SOURCE_PATTERNS = Object.freeze([
  { api: 'process.getBuiltinModule', pattern: /\b(?:getBuiltin\w*|BuiltinModule)\b/ },
  {
    api: 'process.binding',
    pattern: /\bprocess\b[^\n]{0,80}\.\s*(?:binding|_linkedBinding|dlopen|mainModule)\s*\(/,
  },
  { api: 'module.createRequire', pattern: /\bcreateRequire\b/ },
  { api: 'child_process', pattern: /\bchild_process\b/ },
  { api: 'dynamic import/require', pattern: /\b(?:import|require)\s*\(\s*(?!['"])/ },
  { api: 'node builtin specifier', pattern: /['"`]node:[a-z][a-z0-9_./-]*['"`]/i },
]);

class ValidationError extends Error {
  constructor(httpStatus, code, message, details) {
    super(message);
    this.httpStatus = httpStatus;
    this.code = code;
    this.details = details;
  }
}

function fail(httpStatus, code, message, details) {
  throw new ValidationError(httpStatus, code, message, details);
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function validateId(value, field) {
  if (typeof value !== 'string' || value.length === 0 || value.length > 128 || /[\x00-\x1f\x7f]/.test(value)) {
    fail(400, 'bad_request', `${field} must be a non-empty string (<=128 chars)`);
  }
}

function l0PathReason(p, reason) {
  const text = typeof p === 'string' ? p : String(p);
  const reasons = [];
  if (text.includes('..') || reason.includes('..')) reasons.push('禁止路径穿越（..）');
  if (text.startsWith('/') || /^[A-Za-z]:/.test(text) || reason.includes('absolute')) reasons.push('禁止绝对路径');
  if (text.includes('\\') || reason.includes('backslash')) reasons.push('禁止反斜杠，请使用正斜杠 /');
  if (text.split('/').some((seg) => seg.startsWith('.')) || reason.includes('hidden')) reasons.push('禁止隐藏或保留路径（以 . 开头）');
  if (text.startsWith('node_modules/') || reason.includes('node_modules')) reasons.push('禁止使用 node_modules/');
  if (text.startsWith('dist/') || reason.includes('dist/')) reasons.push('禁止使用 dist/');
  if (reason.includes('public/assets') || reason.includes('binary assets')) {
    reasons.push('素材路径必须位于 public/assets/ 下');
  }
  if (reason.includes('not normalized') || text.includes('//') || text.split('/').some((seg) => seg === '')) {
    reasons.push('路径未规范化（不要包含 .、..、空段或连续 /）');
  }
  if (text.endsWith('/') || reason.includes('must not end with a slash')) reasons.push('路径不能以 / 结尾');
  if (reason.includes('too long')) reasons.push('路径过长（单段不超过 255 字符，总长不超过 512 字符）');
  if (reason.includes('control characters')) reasons.push('禁止控制字符');
  if (reason.includes('must be a string')) reasons.push('路径必须是字符串');
  if (reasons.length === 0) reasons.push(reason);
  return reasons.join('、');
}

function l0FilePathMessage(p, reason) {
  return `文件路径不合法 "${p}"：${l0PathReason(p, reason)}。请使用规范化相对路径（如 index.html、styles.css、app.js），不要使用 /、..、隐藏路径、node_modules 或 dist。`;
}

function l0AssetPathMessage(p, reason) {
  return `素材路径不合法 "${String(p)}"：${l0PathReason(p, reason)}。素材必须放在 public/assets/ 下并使用规范化相对路径（如 public/assets/logo.png）。`;
}

function l0LimitMessage(field, actual, limit) {
  if (field === 'max_files') {
    return `文件数量超过上限：当前 ${actual} 个，上限 ${limit} 个；请删除不必要文件或合并 CSS/JS 资源。`;
  }
  if (field === 'max_source_bytes') {
    return `源码总大小超过上限：当前 ${actual} 字节，上限 ${limit} 字节；请精简 CSS/JS 或拆分资源。`;
  }
  if (field === 'max_assets') {
    return `素材数量超过上限：当前 ${actual} 个，上限 ${limit} 个；请减少图片/音视频等静态素材。`;
  }
  if (field === 'max_assets_bytes') {
    return `素材总大小超过上限：上限 ${limit} 字节；请压缩或减少静态素材。`;
  }
  return `请求超过限制：${field} 当前 ${actual} 超过上限 ${limit}。`;
}

function l0ForbiddenFileReason(filePath) {
  const name = path.posix.basename(filePath).toLowerCase();
  if (L0_FORBIDDEN_NAMES.has(name)) return `不支持的文件 ${name}`;
  if (name.startsWith('vite.config.') || name.startsWith('tsconfig')) return `不支持的构建配置 ${name}`;
  const ext = path.posix.extname(filePath).toLowerCase();
  if (L0_FORBIDDEN_EXTENSIONS.has(ext)) return `不支持的文件类型 ${ext}`;
  return null;
}

function resolveProfile(raw) {
  if (raw === undefined) return getProfile(DEFAULT_PROFILE_ID);
  if (typeof raw !== 'string' || raw.trim().length === 0) {
    fail(400, 'bad_request', 'profile_id must be a non-empty string', {
      supported: [...PROFILES.keys()],
    });
  }
  try {
    return getProfile(raw);
  } catch {
    fail(
      400,
      'bad_request',
      `unknown profile_id "${raw}"; supported profiles: ${[...PROFILES.keys()].join(', ')}`,
      { profile_id: raw, supported: [...PROFILES.keys()] },
    );
  }
}

export function validateRelativePath(p, { asset = false } = {}) {
  if (typeof p !== 'string') return 'path must be a string';
  if (p.length === 0) return 'path must not be empty';
  if (p.length > 512) return 'path is too long';
  if (p.includes('\\')) return 'backslash is not allowed';
  if (/[\x00-\x1f\x7f]/.test(p)) return 'control characters are not allowed';
  if (p.startsWith('/') || /^[A-Za-z]:/.test(p)) return 'absolute paths are not allowed';
  if (p.endsWith('/')) return 'path must not end with a slash';
  const segments = p.split('/');
  for (const seg of segments) {
    if (seg === '' || seg === '.' || seg === '..') return `path segment "${seg}" is not allowed`;
    if (seg.startsWith('.')) return `hidden or reserved path segment "${seg}" is not allowed`;
    if (seg.length > 255) return 'path segment is too long';
  }
  if (asset) {
    if (segments.length < 3 || segments[0] !== 'public' || segments[1] !== 'assets') {
      return 'asset paths must be under public/assets/';
    }
  } else {
    if (segments[0] === 'node_modules') return 'reserved path prefix "node_modules/"';
    if (segments[0] === 'dist') return 'reserved path prefix "dist/"';
    if (segments[0] === 'public' && segments[1] === 'assets') {
      return 'binary assets must be sent in the "assets" array, not "files"';
    }
  }
  if (path.posix.normalize(p) !== p) return 'path is not normalized';
  return null;
}

function packageNameOf(specifier) {
  if (specifier.startsWith('@')) {
    const [scope, name] = specifier.split('/');
    return name ? `${scope}/${name}` : scope;
  }
  return specifier.split('/')[0];
}

function isBareSpecifier(specifier) {
  if (specifier.startsWith('.') || specifier.startsWith('/')) return false;
  if (/^(?:https?:|data:|blob:)/i.test(specifier)) return false;
  return true;
}

function scanCssImports(content) {
  const specs = [];
  const re = /@import\s+(?:url\(\s*)?['"]([^'"]+)['"]/g;
  let m;
  while ((m = re.exec(content)) !== null) specs.push(m[1]);
  return specs;
}

function scanImports(filePath, content) {
  const ext = path.posix.extname(filePath).toLowerCase();
  const specs = [];
  let jsContent = content;
  const vueStyles = [];
  if (ext === '.vue') {
    jsContent = content.replace(/<style\b[^>]*>([\s\S]*?)<\/style>/gi, (_match, css) => {
      vueStyles.push(css);
      return ' ';
    });
  }
  if (JS_EXTENSIONS.has(ext)) {
    const patterns = [
      /\bfrom\s*['"]([^'"]+)['"]/g,
      /\bimport\s*['"]([^'"]+)['"]/g,
      /\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)/g,
      /\brequire\s*\(\s*['"]([^'"]+)['"]\s*\)/g,
    ];
    for (const re of patterns) {
      let m;
      while ((m = re.exec(jsContent)) !== null) specs.push(m[1]);
    }
  }
  if (CSS_EXTENSIONS.has(ext)) {
    specs.push(...scanCssImports(content));
  } else if (ext === '.vue') {
    // Vue SFC <style> blocks follow CSS @import rules (including url("pkg")).
    for (const css of vueStyles) specs.push(...scanCssImports(css));
  }
  return specs;
}

function describeRejected(item) {
  if (item.reason === 'version not covered by offline cache') {
    return `${item.name}@${item.requested} (cached ${item.cached_version}; use ${item.suggestion})`;
  }
  if (item.version !== undefined) return `${item.name}@${item.version} (${item.reason})`;
  return `${item.name} (${item.reason})`;
}

function validatePackageJson(content, profile) {
  const policies = dependencyPolicies(profile);
  const allowedDependencies = profile.deps.allow.map((dep) => dep.name);
  let pkg;
  try {
    pkg = JSON.parse(content);
  } catch {
    // Structural error in a request field -> 400 bad_request (docs/api/11 §4.1).
    fail(400, 'bad_request', 'package.json is not valid JSON');
  }
  if (!isPlainObject(pkg)) fail(400, 'bad_request', 'package.json must be a JSON object');

  for (const forbidden of ['workspaces', 'overrides', 'resolutions', 'bundleDependencies', 'bundledDependencies']) {
    if (forbidden in pkg) {
      fail(422, 'dependency_not_allowed', `package.json field "${forbidden}" is not allowed`, { field: forbidden });
    }
  }

  const accepted = { dependencies: {}, devDependencies: {} };
  const rejected = [];
  for (const section of ['dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies']) {
    const value = pkg[section];
    if (value === undefined) continue;
    if (!isPlainObject(value)) fail(400, 'bad_request', `package.json ${section} must be an object`);
    for (const [name, version] of Object.entries(value)) {
      const policy = policies.get(name);
      if (!policy) {
        rejected.push({ name, reason: 'not in whitelist' });
        continue;
      }
      const evaluation = typeof version === 'string' ? evaluateSpecifier(version, policy.pinned) : { ok: false, reason: 'unsupported_version_specifier' };
      if (!evaluation.ok) {
        const reason =
          evaluation.reason === 'prerelease_not_supported'
            ? 'prerelease version specifier is not supported'
            : 'unsupported version specifier';
        rejected.push({ name, reason, version: String(version) });
        continue;
      }
      if (!evaluation.covered) {
        // Accepted versions = deps whitelist ∩ offline cache pins (ADR-0021).
        // Reject before npm so offline resolution never hits ENOTCACHED.
        rejected.push({
          name,
          requested: version.trim(),
          reason: 'version not covered by offline cache',
          cached_version: policy.pinned,
          accepted_range: policy.range,
          suggestion: `${name}@${policy.pinned}`,
        });
        continue;
      }
      if (section === 'dependencies' || section === 'devDependencies') {
        // Rewrite to the exact cached pin so lockless offline installs cannot
        // resolve newer registry versions that are absent from the cache.
        accepted[section][name] = policy.pinned;
      }
    }
  }
  if (rejected.length > 0) {
    fail(
      422,
      'dependency_not_allowed',
      `package.json contains rejected dependencies: ${rejected.slice(0, 5).map(describeRejected).join(', ')}`,
      {
        rejected,
        allowed: allowedDependencies,
      },
    );
  }

  const sanitized = {
    name: 'sandbox-app',
    private: true,
    version: '0.0.0',
    type: 'module',
    scripts: { ...profile.build.scripts },
    dependencies: accepted.dependencies,
    devDependencies: accepted.devDependencies,
  };
  return sanitized;
}

function looksLikeHtmlOrScript(buffer) {
  const head = buffer
    .subarray(0, 512)
    .toString('utf8')
    .replace(/^\uFEFF/, '')
    .trimStart()
    .toLowerCase();
  return SCRIPT_CONTENT_PREFIXES.some((prefix) => head.startsWith(prefix));
}

function validateBase64(value, label) {
  if (typeof value !== 'string' || value.length === 0) {
    fail(400, 'bad_request', `${label} must be a non-empty base64 string`);
  }
  if (value.length % 4 !== 0 || !BASE64_STRICT.test(value)) {
    fail(400, 'bad_request', `${label} is not valid base64`);
  }
  const buffer = Buffer.from(value, 'base64');
  if (buffer.toString('base64') !== value) {
    fail(400, 'bad_request', `${label} is not canonical base64`);
  }
  return buffer;
}

function resolveLimits(rawLimits, profile) {
  const defaults = serverDefaultsForProfile(profile);
  if (rawLimits === undefined) return { ...defaults };
  if (!isPlainObject(rawLimits)) fail(400, 'bad_request', 'limits must be an object');
  const effective = { ...defaults };
  for (const key of LIMIT_KEYS) {
    if (rawLimits[key] === undefined) continue;
    const value = rawLimits[key];
    if (typeof value !== 'number' || !Number.isInteger(value) || value <= 0) {
      fail(400, 'bad_request', `limits.${key} must be a positive integer`);
    }
    effective[key] = Math.min(value, defaults[key]);
  }
  return effective;
}

export function validateRequest(payload) {
  try {
    if (!isPlainObject(payload)) fail(400, 'bad_request', 'request body must be a JSON object');

    validateId(payload.request_id, 'request_id');
    validateId(payload.version_id, 'version_id');
    validateId(payload.build_id, 'build_id');

    if (!isPlainObject(payload.files)) fail(400, 'bad_request', 'files must be an object mapping path to utf8 content');
    if (payload.assets !== undefined && !Array.isArray(payload.assets)) {
      fail(400, 'bad_request', 'assets must be an array');
    }
    if (payload.options !== undefined && !isPlainObject(payload.options)) {
      fail(400, 'bad_request', 'options must be an object');
    }
    const captureScreenshot = payload.options?.capture_screenshot ?? false;
    if (typeof captureScreenshot !== 'boolean') {
      fail(400, 'bad_request', 'options.capture_screenshot must be a boolean');
    }

    const profile = resolveProfile(payload.profile_id);
    const staticProfile = profile.build.kind === 'static';
    const allowedDependencies = profile.deps.allow.map((dep) => dep.name);
    const allowedDep = new Set(allowedDependencies);

    const entryFile = payload.entry_file ?? profile.entry;
    if (typeof entryFile !== 'string') fail(400, 'bad_request', 'entry_file must be a string');

    const limits = resolveLimits(payload.limits, profile);

    const filePaths = Object.keys(payload.files);
    if (filePaths.length > limits.max_files) {
      fail(413, 'limits_exceeded', staticProfile
        ? l0LimitMessage('max_files', filePaths.length, limits.max_files)
        : `too many files: ${filePaths.length} > max_files ${limits.max_files}`, {
        actual: filePaths.length,
        limit: limits.max_files,
        field: 'max_files',
      });
    }

    // Path + type validation and size accounting.
    const files = {};
    let sourceBytes = 0;
    for (const filePath of filePaths) {
      const content = payload.files[filePath];
      if (typeof content !== 'string') {
        fail(400, 'bad_request', `files["${filePath}"] must be a utf8 string`);
      }
      const pathError = validateRelativePath(filePath);
      if (pathError) {
        fail(422, 'path_invalid',
          staticProfile
            ? l0FilePathMessage(filePath, pathError)
            : `invalid file path "${filePath}": ${pathError}`,
          { path: filePath, reason: pathError });
      }
      sourceBytes += Buffer.byteLength(content, 'utf8');
      files[filePath] = content;
    }
    if (sourceBytes > limits.max_source_bytes) {
      fail(413, 'limits_exceeded', staticProfile
        ? l0LimitMessage('max_source_bytes', sourceBytes, limits.max_source_bytes)
        : `source bytes exceed limit: ${sourceBytes} > ${limits.max_source_bytes}`, {
        actual: sourceBytes,
        limit: limits.max_source_bytes,
        field: 'max_source_bytes',
      });
    }

    const missing = profile.acceptance.static.required_files.filter((required) => !(required in files));
    if (missing.length > 0) {
      let message = `missing required file(s): ${missing.join(', ')}`;
      if (staticProfile && missing.includes(profile.entry)) {
        message = `缺少根目录 ${profile.entry}：请在项目根目录添加 ${profile.entry} 作为入口页面，并使用相对路径引用本地 CSS/JS（如 ./styles.css、./app.js）。`;
      } else if (staticProfile) {
        message = `缺少必需文件：${missing.join(', ')}；请补齐后重试。`;
      }
      fail(422, 'path_invalid', message, { missing });
    }
    if (entryFile !== profile.entry) {
      fail(422, 'path_invalid', staticProfile
        ? `入口文件不合法：L0 纯静态档位只支持 entry_file "${profile.entry}"；请改为 "${profile.entry}"。`
        : `sandbox profile only supports entry_file "${profile.entry}"`, { entry_file: entryFile, supported: [profile.entry] });
    }

    if (staticProfile) {
      for (const filePath of Object.keys(files)) {
        const reason = l0ForbiddenFileReason(filePath);
        if (!reason) continue;
        if (['package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml'].includes(path.posix.basename(filePath).toLowerCase())) {
          fail(422, 'dependency_not_allowed',
            'L0 纯静态档位不支持 package.json 或 npm 依赖；请删除 package.json / package-lock.json，仅保留 index.html、CSS/JS 与静态资源（二进制素材通过 assets 提交）。',
            { rejected: [{ name: path.posix.basename(filePath), reason: 'static profile has no npm dependencies' }], allowed: [] });
        }
        fail(422, 'dependency_not_allowed',
          `L0 纯静态档位不支持服务端或构建文件 "${filePath}"（${reason}）：L0 只支持静态 HTML/CSS/JS（可配 localStorage 或 /sdk.js），后端/API 或 SSR 需要更高档位；请删除该文件。`,
          { path: filePath, reason, allowed: [] });
      }
    }

    // package.json whitelist + sanitized rewrite (Vite profiles only).
    const sanitizedPackageJson = staticProfile ? null : validatePackageJson(files['package.json'], profile);

    // Bare imports in source files must also be whitelisted.
    const disallowedImports = [];
    for (const [filePath, content] of Object.entries(files)) {
      for (const specifier of scanImports(filePath, content)) {
        if (!isBareSpecifier(specifier)) continue;
        if (specifier.startsWith('node:')) {
          disallowedImports.push({ file: filePath, specifier });
          continue;
        }
        const pkgName = packageNameOf(specifier);
        if (!allowedDep.has(pkgName)) disallowedImports.push({ file: filePath, specifier, package: pkgName });
      }
    }
    if (disallowedImports.length > 0) {
      const first = disallowedImports[0];
      fail(422, 'dependency_not_allowed', staticProfile
        ? `源文件导入不合法：L0 纯静态档位不支持 npm 包或 Node 内置模块 "${first.specifier}"（${first.file}）；请改用原生相对路径脚本（如 ./app.js）并移除外部依赖。`
        : 'source files import modules outside the sandbox whitelist', {
        disallowed: disallowedImports,
        allowed: allowedDependencies,
      });
    }

    // Build-time Node escape hatches in JS/TS sources (including vite.config.ts).
    const disallowedApis = [];
    for (const [filePath, content] of Object.entries(files)) {
      if (!JS_EXTENSIONS.has(path.posix.extname(filePath).toLowerCase())) continue;
      for (const { api, pattern } of FORBIDDEN_SOURCE_PATTERNS) {
        if (pattern.test(content)) disallowedApis.push({ file: filePath, api });
      }
    }
    if (disallowedApis.length > 0) {
      fail(422, 'dependency_not_allowed', staticProfile
        ? `源文件使用了 L0 纯静态档位不允许的 Node API（${disallowedApis.map((item) => `${item.file}:${item.api}`).join(', ')}）；请使用纯浏览器 JavaScript，不要调用 Node 运行时 API。`
        : 'source files use Node APIs that are not allowed in the sandbox', {
        disallowed_apis: disallowedApis,
      });
    }

    // Assets: binary, under public/assets/, base64.
    const assets = [];
    const seenAssetPaths = new Set();
    let assetBytes = 0;
    const rawAssets = payload.assets ?? [];
    if (rawAssets.length > limits.max_assets) {
      fail(413, 'limits_exceeded', staticProfile
        ? l0LimitMessage('max_assets', rawAssets.length, limits.max_assets)
        : `too many assets: ${rawAssets.length} > max_assets ${limits.max_assets}`, {
        actual: rawAssets.length,
        limit: limits.max_assets,
        field: 'max_assets',
      });
    }
    for (let i = 0; i < rawAssets.length; i += 1) {
      const asset = rawAssets[i];
      if (!isPlainObject(asset)) fail(400, 'bad_request', `assets[${i}] must be an object`);
      if (
        typeof asset.asset_id !== 'string' ||
        asset.asset_id.length === 0 ||
        asset.asset_id.length > 128 ||
        /[\x00-\x1f\x7f]/.test(asset.asset_id)
      ) {
        fail(400, 'bad_request', `assets[${i}].asset_id must be a non-empty string (<=128 chars)`);
      }
      if (typeof asset.mime !== 'string' || !/^[a-z0-9.+-]+\/[a-z0-9.+-]+$/i.test(asset.mime)) {
        fail(400, 'bad_request', `assets[${i}].mime must be a valid mime type`);
      }
      const pathError = validateRelativePath(asset.path, { asset: true });
      if (pathError) {
        fail(422, 'path_invalid',
          staticProfile
            ? l0AssetPathMessage(asset.path, pathError)
            : `invalid asset path "${String(asset.path)}": ${pathError}`,
          { path: asset.path, reason: pathError });
      }
      const ext = path.posix.extname(asset.path).toLowerCase();
      const expectedMime = ASSET_MIME_BY_EXT[ext];
      if (!expectedMime) {
        fail(
          400,
          'bad_request',
          staticProfile
            ? `素材 "${asset.path}" 的扩展名不受支持：仅允许二进制白名单扩展名（${Object.keys(ASSET_MIME_BY_EXT).join(', ')}）；HTML/CSS/JS 请放在 files 中。`
            : `assets[${i}].path has an extension that is not allowed for binary assets: "${ext || '(none)'}"`,
          { path: asset.path, extension: ext || null, allowed_extensions: Object.keys(ASSET_MIME_BY_EXT) },
        );
      }
      if (asset.mime.toLowerCase() !== expectedMime) {
        fail(
          400,
          'bad_request',
          staticProfile
            ? `素材 "${asset.path}" 的 MIME "${asset.mime}" 与扩展名 "${ext}" 不匹配（应为 "${expectedMime}"）；请修正 MIME 类型或文件扩展名。`
            : `assets[${i}].mime "${asset.mime}" does not match extension "${ext}" (expected "${expectedMime}")`,
          { path: asset.path, mime: asset.mime, extension: ext, expected_mime: expectedMime },
        );
      }
      if (seenAssetPaths.has(asset.path)) {
        fail(422, 'path_invalid', staticProfile
          ? `素材路径重复 "${asset.path}"；请为每个素材使用唯一路径。`
          : `duplicate path "${asset.path}"`, { path: asset.path });
      }
      seenAssetPaths.add(asset.path);
      const buffer = validateBase64(asset.content_base64, `assets[${i}].content_base64`);
      if (looksLikeHtmlOrScript(buffer)) {
        fail(400, 'bad_request', staticProfile
          ? `素材 "${asset.path}" 的内容看起来是 HTML/SVG/脚本，不允许作为二进制素材；请将文本源码放在 files 中，仅使用真正的二进制文件。`
          : `assets[${i}] content looks like HTML/SVG/script markup, which is not allowed`, {
          path: asset.path,
          mime: asset.mime,
        });
      }
      assetBytes += buffer.length;
      if (assetBytes > limits.max_assets_bytes) {
        fail(413, 'limits_exceeded', staticProfile
          ? l0LimitMessage('max_assets_bytes', assetBytes, limits.max_assets_bytes)
          : `asset bytes exceed limit: > ${limits.max_assets_bytes}`, {
          limit: limits.max_assets_bytes,
          field: 'max_assets_bytes',
        });
      }
      assets.push({ path: asset.path, asset_id: asset.asset_id, mime: asset.mime, buffer });
    }

    return {
      ok: true,
      plan: {
        request_id: payload.request_id,
        version_id: payload.version_id,
        build_id: payload.build_id,
        profile,
        profile_id: profile.id,
        entry_file: entryFile,
        files,
        assets,
        limits,
        captureScreenshot,
        sanitizedPackageJson,
        stats: { file_count: filePaths.length, source_bytes: sourceBytes, asset_count: assets.length, asset_bytes: assetBytes },
      },
    };
  } catch (err) {
    if (err instanceof ValidationError) {
      const requestId = typeof payload?.request_id === 'string' ? payload.request_id : null;
      return {
        ok: false,
        httpStatus: err.httpStatus,
        body: {
          error: {
            code: err.code,
            message: err.message,
            ...(err.details !== undefined ? { details: err.details } : {}),
          },
          request_id: requestId,
        },
      };
    }
    throw err;
  }
}
