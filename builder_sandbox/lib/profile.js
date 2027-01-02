import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export const DEFAULT_PROFILE_ID = 'l1-react-vite-ts';
export const PROFILE_ID = DEFAULT_PROFILE_ID;
export const PROFILES_DIR = path.join(ROOT, 'profiles');
export const PROFILE_PATH = path.join(PROFILES_DIR, `${PROFILE_ID}.json`);

const TOP_KEYS = [
  'schema_version',
  'id',
  'display_name',
  'tier',
  'status',
  'app_shapes',
  'runtime',
  'entry',
  'build',
  'deps',
  'offline_cache',
  'acceptance',
  'limits',
  'security',
];
const BUILD_COMMON_KEYS = ['kind', 'output_dir', 'required_output'];
const BUILD_VITE_KEYS = ['kind', 'command', 'output_dir', 'required_output', 'scripts'];
const BUILD_STATIC_KEYS = BUILD_COMMON_KEYS;
const DEPS_KEYS = ['version_policy', 'allow'];
const DEP_KEYS = ['name', 'range', 'starter'];
const STARTER_KEYS = ['section', 'range'];
const ACCEPTANCE_KEYS = ['static', 'build', 'playwright'];
// Only fields actually consumed by sandbox/Pip/verify live here. Baseline
// security checks (path rules, whitelist, dangerous APIs, offline install,
// external-network/WS blocking) are fixed invariants, not profile toggles.
const STATIC_ACCEPTANCE_KEYS = [
  'required_files',
  'sdk_script_in_index',
  'atomsdb_calls_required',
];
const BUILD_ACCEPTANCE_KEYS = ['dist_limits'];
const PLAYWRIGHT_ACCEPTANCE_KEYS = [
  'fail_on_console_errors',
  'fail_on_page_errors',
  'fail_on_failed_requests',
  'require_dom_content',
];
const PWA_KEYS = ['manifest', 'service_worker', 'display', 'theme_color', 'background_color', 'icons'];
const PWA_ICON_KEYS = ['src', 'sizes', 'purpose'];
const PWA_DISPLAYS = new Set(['standalone', 'fullscreen', 'minimal-ui']);
const PWA_PURPOSES = new Set(['any', 'maskable']);
const COLOR_RE = /^#[0-9a-fA-F]{6}$/;
const LIMIT_KEYS = [
  'max_body_bytes',
  'max_files',
  'max_source_bytes',
  'max_source_file_bytes',
  'max_dist_bytes',
  'max_dist_files',
  'timeout_ms',
  'verify_timeout_ms',
  'sandbox_concurrency',
  'max_assets',
  'max_assets_bytes',
];
const SECURITY_KEYS = [
  'network',
  'non_root_uid',
  'read_only_rootfs',
  'secrets_injected',
  'tmp_size_limit',
  'cache_size_limit',
];

const TIERS = new Set(['L0', 'L1', 'L2', 'L3', 'L4']);
const BUILD_KINDS = new Set(['vite', 'static']);
const STATUSES = new Set(['implemented', 'planned']);
const RUNTIMES = new Set(['static', 'function', 'container']);
const APP_SHAPES = new Set(['spa', 'static-site', 'pwa', 'platform-actions', 'managed-backend']);
const DEP_SECTIONS = new Set(['dependencies', 'devDependencies']);
const SIZE_LIMIT_RE = /^\d+(?:Mi|Gi)$/;
const EXACT_VERSION_RE = /^(\d+)\.(\d+)\.(\d+)$/;
// Simple semver ranges only: exact, ^, ~, >=, <=, >, <, x-ranges (19.x, *).
// Prerelease tags, aliases, git/file/http URLs, dist-tags and hyphen/compound
// ranges are rejected before any cache lookup.
const SPECIFIER_RE =
  /^(\^|~|>=|<=|>|<)?\s*(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:(-[0-9A-Za-z.-]+))?$/;

export class ProfileValidationError extends Error {}

function fail(message) {
  throw new ProfileValidationError(message);
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function expectObject(value, label) {
  if (!isPlainObject(value)) fail(`${label} must be an object`);
  return value;
}

function expectExactKeys(object, expected, label) {
  const actual = Object.keys(object);
  const unknown = actual.filter((key) => !expected.includes(key));
  const missing = expected.filter((key) => !actual.includes(key));
  if (unknown.length > 0) fail(`${label} has unknown field(s): ${unknown.join(', ')}`);
  if (missing.length > 0) fail(`${label} is missing required field(s): ${missing.join(', ')}`);
}

function expectString(value, label) {
  if (typeof value !== 'string' || value.trim().length === 0) fail(`${label} must be a non-empty string`);
  return value;
}

function expectBoolean(value, label) {
  if (typeof value !== 'boolean') fail(`${label} must be a boolean`);
  return value;
}

function expectPositiveInt(value, label) {
  if (!Number.isInteger(value) || value <= 0) fail(`${label} must be a positive integer`);
  return value;
}

function expectStringList(value, label, { nonEmpty = false } = {}) {
  if (!Array.isArray(value) || value.some((item) => typeof item !== 'string' || item.length === 0)) {
    fail(`${label} must be an array of non-empty strings`);
  }
  if (nonEmpty && value.length === 0) fail(`${label} must not be empty`);
  return value;
}

export function parseExactVersion(value) {
  if (typeof value !== 'string') return null;
  const match = EXACT_VERSION_RE.exec(value.trim());
  if (!match) return null;
  return { major: Number(match[1]), minor: Number(match[2]), patch: Number(match[3]) };
}

function isWildcard(part) {
  return part === undefined || part === null || part === 'x' || part === 'X' || part === '*';
}

export function analyzeSpecifier(spec) {
  if (typeof spec !== 'string') return { ok: false, reason: 'unsupported_version_specifier' };
  const trimmed = spec.trim();
  const match = SPECIFIER_RE.exec(trimmed);
  if (!match) return { ok: false, reason: 'unsupported_version_specifier' };
  if (match[5]) return { ok: false, reason: 'prerelease_not_supported' };
  const parts = [match[2], match[3], match[4]].map((part) => (isWildcard(part) ? null : Number(part)));
  let seenWildcard = false;
  for (const part of parts) {
    if (part === null) {
      seenWildcard = true;
    } else if (seenWildcard) {
      return { ok: false, reason: 'unsupported_version_specifier' };
    }
  }
  return { ok: true, trimmed, operator: match[1] || '', parts };
}

function compareVersions(a, b) {
  if (a.major !== b.major) return a.major < b.major ? -1 : 1;
  if (a.minor !== b.minor) return a.minor < b.minor ? -1 : 1;
  if (a.patch !== b.patch) return a.patch < b.patch ? -1 : 1;
  return 0;
}

function coversParsed(parsed, version) {
  const { operator, parts } = parsed;
  const [major, minor, patch] = parts;
  const hasMajor = major !== null;
  const hasMinor = hasMajor && minor !== null;
  const hasPatch = hasMinor && patch !== null;
  const lower = { major: major ?? 0, minor: minor ?? 0, patch: patch ?? 0 };
  if (!operator) {
    if (!hasMajor) return true;
    if (!hasMinor) return version.major === lower.major;
    if (!hasPatch) return version.major === lower.major && version.minor === lower.minor;
    return compareVersions(version, lower) === 0;
  }
  switch (operator) {
    case '^':
      if (lower.major > 0) return compareVersions(version, lower) >= 0 && version.major === lower.major;
      if (hasMinor && lower.minor > 0) {
        return compareVersions(version, lower) >= 0 && version.major === 0 && version.minor === lower.minor;
      }
      if (hasMinor) {
        if (!hasPatch) return compareVersions(version, lower) >= 0 && version.major === 0 && version.minor === 0;
        return (
          compareVersions(version, lower) >= 0 &&
          version.major === 0 &&
          version.minor === 0 &&
          version.patch === lower.patch
        );
      }
      return compareVersions(version, lower) >= 0 && version.major === 0;
    case '~':
      if (compareVersions(version, lower) < 0) return false;
      if (!hasMajor) return true;
      if (hasMinor) return version.major === lower.major && version.minor === lower.minor;
      return version.major === lower.major;
    case '>=':
      return compareVersions(version, lower) >= 0;
    case '>':
      if (hasPatch) return compareVersions(version, lower) > 0;
      if (hasMinor) return compareVersions(version, { major: lower.major, minor: lower.minor + 1, patch: 0 }) >= 0;
      return compareVersions(version, { major: lower.major + 1, minor: 0, patch: 0 }) >= 0;
    case '<=':
      if (hasPatch) return compareVersions(version, lower) <= 0;
      if (hasMinor) return compareVersions(version, { major: lower.major, minor: lower.minor + 1, patch: 0 }) < 0;
      return compareVersions(version, { major: lower.major + 1, minor: 0, patch: 0 }) < 0;
    case '<':
      return compareVersions(version, lower) < 0;
    default:
      return false;
  }
}

export function evaluateSpecifier(spec, version) {
  const parsed = analyzeSpecifier(spec);
  if (!parsed.ok) return parsed;
  const parsedVersion = typeof version === 'string' ? parseExactVersion(version) : version;
  if (!parsedVersion) return { ok: false, reason: 'invalid_version' };
  return { ok: true, covered: coversParsed(parsed, parsedVersion) };
}

export function specifierCovers(spec, version) {
  const result = evaluateSpecifier(spec, version);
  return result.ok && result.covered;
}

function validateRangeSpecifier(spec, label) {
  const parsed = analyzeSpecifier(spec);
  if (!parsed.ok) fail(`${label} must be a supported semver range (${parsed.reason})`);
  return parsed;
}

function expectRelativePath(value, label, suffix) {
  const out = expectString(value, label);
  if (out.includes('..') || out.startsWith('/') || out.includes('\\') || out.startsWith('.') || !out.endsWith(suffix)) fail(`${label} must be a normalized relative ${suffix} path`);
  return out;
}
function validatePwa(profile, { shapes, requiredFiles, outputDir, requiredOutput }) {
  if (profile.runtime !== 'static') fail('profile.pwa requires runtime static');
  if (!shapes.includes('pwa')) fail('profile.app_shapes must include pwa when profile.pwa is set');
  const pwa = expectObject(profile.pwa, 'profile.pwa');
  expectExactKeys(pwa, PWA_KEYS, 'profile.pwa');
  const manifest = expectRelativePath(pwa.manifest, 'profile.pwa.manifest', '.webmanifest');
  const serviceWorker = expectRelativePath(pwa.service_worker, 'profile.pwa.service_worker', '.js');
  if (!PWA_DISPLAYS.has(pwa.display)) fail(`profile.pwa.display must be one of ${[...PWA_DISPLAYS].join(', ')}`);
  for (const key of ['theme_color', 'background_color']) {
    if (typeof pwa[key] !== 'string' || !COLOR_RE.test(pwa[key])) fail(`profile.pwa.${key} must be a #RRGGBB color`);
  }
  if (!Array.isArray(pwa.icons) || pwa.icons.length === 0) fail('profile.pwa.icons must be a non-empty array');
  const sizes = new Set();
  let maskable = false;
  for (const [index, rawIcon] of pwa.icons.entries()) {
    const label = `profile.pwa.icons[${index}]`;
    const icon = expectObject(rawIcon, label);
    expectExactKeys(icon, PWA_ICON_KEYS, label);
    expectRelativePath(icon.src, `${label}.src`, '.png');
    expectString(icon.sizes, `${label}.sizes`);
    if (!PWA_PURPOSES.has(icon.purpose)) fail(`${label}.purpose must be any or maskable`);
    sizes.add(icon.sizes);
    if (icon.purpose === 'maskable') maskable = true;
  }
  if (!sizes.has('192x192') || !sizes.has('512x512') || !maskable) fail('profile.pwa.icons must include 192x192, 512x512 and a maskable icon');
  for (const file of [manifest, serviceWorker]) {
    if (!requiredFiles.includes(file)) fail(`profile.acceptance.static.required_files must include ${file} for pwa`);
    if (!requiredOutput.includes(`${outputDir}/${file}`)) fail(`profile.build.required_output must include ${outputDir}/${file} for pwa`);
  }
}
function validateProfileObject(profile) {
  expectObject(profile, 'profile');
  expectExactKeys(profile, 'pwa' in profile ? [...TOP_KEYS, 'pwa'] : TOP_KEYS, 'profile');
  if (profile.schema_version !== 1) fail('profile.schema_version must be 1');
  if (!/^[a-z0-9][a-z0-9-]*$/.test(expectString(profile.id, 'profile.id'))) {
    fail('profile.id must be lowercase letters, digits and hyphens');
  }
  expectString(profile.display_name, 'profile.display_name');
  if (!TIERS.has(profile.tier)) fail(`profile.tier must be one of ${[...TIERS].join(', ')}`);
  if (!STATUSES.has(profile.status)) fail('profile.status must be implemented or planned');
  const shapes = expectStringList(profile.app_shapes, 'profile.app_shapes', { nonEmpty: true });
  const badShape = shapes.find((shape) => !APP_SHAPES.has(shape));
  if (badShape) fail(`profile.app_shapes contains unknown shape: ${badShape}`);
  if (!RUNTIMES.has(profile.runtime)) fail('profile.runtime must be static, function or container');
  const entry = expectString(profile.entry, 'profile.entry');
  if (entry.includes('..') || entry.startsWith('/') || entry.includes('\\')) {
    fail('profile.entry must be a normalized relative path');
  }

  const build = expectObject(profile.build, 'profile.build');
  if (!BUILD_KINDS.has(build.kind)) fail('profile.build.kind must be vite or static');
  const staticBuild = build.kind === 'static';
  expectExactKeys(build, staticBuild ? BUILD_STATIC_KEYS : BUILD_VITE_KEYS, 'profile.build');
  const outputDir = expectString(build.output_dir, 'profile.build.output_dir');
  if (outputDir.includes('/') || outputDir.includes('\\') || outputDir.startsWith('.')) {
    fail('profile.build.output_dir must be a single relative directory name');
  }
  const requiredOutput = expectStringList(build.required_output, 'profile.build.required_output', {
    nonEmpty: true,
  });
  for (const item of requiredOutput) {
    if (!item.startsWith(`${outputDir}/`) || item.includes('..') || item.startsWith('/')) {
      fail(`profile.build.required_output entry must be inside ${outputDir}/: ${item}`);
    }
  }
  if (!requiredOutput.includes(`${outputDir}/${entry}`)) {
    fail(`profile.build.required_output must include ${outputDir}/${entry}`);
  }
  if (!staticBuild) {
    const command = expectString(build.command, 'profile.build.command');
    const scripts = expectObject(build.scripts, 'profile.build.scripts');
    if (Object.keys(scripts).length === 0) fail('profile.build.scripts must not be empty');
    for (const [name, value] of Object.entries(scripts)) expectString(value, `profile.build.scripts.${name}`);
    if (scripts.build !== command) fail('profile.build.scripts.build must equal profile.build.command');
  }

  const deps = expectObject(profile.deps, 'profile.deps');
  expectExactKeys(deps, DEPS_KEYS, 'profile.deps');
  if (deps.version_policy !== 'semver-only') fail('profile.deps.version_policy must be semver-only');
  if (!Array.isArray(deps.allow)) fail('profile.deps.allow must be an array');
  if (staticBuild && deps.allow.length > 0) fail('profile.deps.allow must be empty for static profiles');
  if (!staticBuild && deps.allow.length === 0) {
    fail('profile.deps.allow must be a non-empty array');
  }

  const offlineCache = expectObject(profile.offline_cache, 'profile.offline_cache');
  if (staticBuild && Object.keys(offlineCache).length > 0) {
    fail('profile.offline_cache must be empty for static profiles');
  }
  for (const [name, version] of Object.entries(offlineCache)) {
    if (typeof version !== 'string' || !parseExactVersion(version)) {
      fail(`profile.offline_cache.${name} must be an exact X.Y.Z version`);
    }
  }

  const allowNames = new Set();
  for (const [index, rawDep] of deps.allow.entries()) {
    const label = `profile.deps.allow[${index}]`;
    const dep = expectObject(rawDep, label);
    const allowedKeys = dep.starter === undefined ? DEP_KEYS.slice(0, 2) : DEP_KEYS;
    expectExactKeys(dep, allowedKeys, label);
    const name = expectString(dep.name, `${label}.name`);
    if (allowNames.has(name)) fail(`profile.deps.allow lists ${name} more than once`);
    allowNames.add(name);
    const range = expectString(dep.range, `${label}.range`);
    validateRangeSpecifier(range, `${label}.range`);
    const pinned = offlineCache[name];
    if (pinned === undefined) fail(`profile.offline_cache is missing pinned version for ${name}`);
    if (!specifierCovers(range, pinned)) {
      fail(`${label}.range "${range}" does not cover cached version ${name}@${pinned}`);
    }
    if (dep.starter !== undefined) {
      const starter = expectObject(dep.starter, `${label}.starter`);
      expectExactKeys(starter, STARTER_KEYS, `${label}.starter`);
      if (!DEP_SECTIONS.has(starter.section)) {
        fail(`${label}.starter.section must be dependencies or devDependencies`);
      }
      const starterRange = expectString(starter.range, `${label}.starter.range`);
      validateRangeSpecifier(starterRange, `${label}.starter.range`);
      if (!specifierCovers(starterRange, pinned)) {
        fail(`${label}.starter.range "${starterRange}" does not cover cached version ${name}@${pinned}`);
      }
    }
  }
  for (const name of Object.keys(offlineCache)) {
    if (!allowNames.has(name)) fail(`profile.offline_cache contains ${name} which is not in deps.allow`);
  }

  const acceptance = expectObject(profile.acceptance, 'profile.acceptance');
  expectExactKeys(acceptance, ACCEPTANCE_KEYS, 'profile.acceptance');
  const staticChecks = expectObject(acceptance.static, 'profile.acceptance.static');
  expectExactKeys(staticChecks, STATIC_ACCEPTANCE_KEYS, 'profile.acceptance.static');
  const requiredFiles = expectStringList(staticChecks.required_files, 'profile.acceptance.static.required_files', {
    nonEmpty: true,
  });
  if (staticBuild) {
    if (requiredFiles.includes('package.json')) {
      fail('profile.acceptance.static.required_files must not include package.json for static profiles');
    }
  } else if (!requiredFiles.includes('package.json')) {
    fail('profile.acceptance.static.required_files must include package.json');
  }
  if (!requiredFiles.includes(entry)) fail(`profile.acceptance.static.required_files must include ${entry}`);
  for (const key of STATIC_ACCEPTANCE_KEYS) {
    if (key !== 'required_files') expectBoolean(staticChecks[key], `profile.acceptance.static.${key}`);
  }
  const buildAcceptance = expectObject(acceptance.build, 'profile.acceptance.build');
  expectExactKeys(buildAcceptance, BUILD_ACCEPTANCE_KEYS, 'profile.acceptance.build');
  expectBoolean(buildAcceptance.dist_limits, 'profile.acceptance.build.dist_limits');
  const playwright = expectObject(acceptance.playwright, 'profile.acceptance.playwright');
  expectExactKeys(playwright, PLAYWRIGHT_ACCEPTANCE_KEYS, 'profile.acceptance.playwright');
  for (const key of PLAYWRIGHT_ACCEPTANCE_KEYS) {
    expectBoolean(playwright[key], `profile.acceptance.playwright.${key}`);
  }

  const limits = expectObject(profile.limits, 'profile.limits');
  expectExactKeys(limits, LIMIT_KEYS, 'profile.limits');
  for (const key of LIMIT_KEYS) expectPositiveInt(limits[key], `profile.limits.${key}`);
  if (limits.max_source_file_bytes > limits.max_source_bytes) {
    fail('profile.limits.max_source_file_bytes must not exceed profile.limits.max_source_bytes');
  }

  const security = expectObject(profile.security, 'profile.security');
  expectExactKeys(security, SECURITY_KEYS, 'profile.security');
  if (security.network !== 'none') fail('profile.security.network must be none');
  expectPositiveInt(security.non_root_uid, 'profile.security.non_root_uid');
  if (security.read_only_rootfs !== true) fail('profile.security.read_only_rootfs must be true');
  if (security.secrets_injected !== false) fail('profile.security.secrets_injected must be false');
  for (const key of ['tmp_size_limit', 'cache_size_limit']) {
    if (typeof security[key] !== 'string' || !SIZE_LIMIT_RE.test(security[key])) {
      fail(`profile.security.${key} must be a size like 2Gi or 512Mi`);
    }
  }
  if ('pwa' in profile) validatePwa(profile, { shapes, requiredFiles, outputDir, requiredOutput });
  return profile;
}

export function validateProfile(profile) {
  return validateProfileObject(profile);
}

export function loadProfile(filePath = PROFILE_PATH) {
  let raw;
  try {
    raw = fs.readFileSync(filePath, 'utf8');
  } catch (err) {
    throw new ProfileValidationError(`cannot read profile ${filePath}: ${err.message}`);
  }
  let data;
  try {
    data = JSON.parse(raw);
  } catch (err) {
    throw new ProfileValidationError(`profile ${filePath} is not valid JSON: ${err.message}`);
  }
  return validateProfileObject(data);
}

export function listProfileFiles(profilesDir = PROFILES_DIR) {
  return fs
    .readdirSync(profilesDir)
    .filter((name) => name.endsWith('.json'))
    .sort();
}

export function loadProfiles(profilesDir = PROFILES_DIR) {
  const loaded = new Map();
  for (const file of listProfileFiles(profilesDir)) {
    const profile = loadProfile(path.join(profilesDir, file));
    const expectedId = path.basename(file, '.json');
    if (profile.id !== expectedId) {
      throw new ProfileValidationError(`profile id ${profile.id} does not match filename ${file}`);
    }
    if (loaded.has(profile.id)) throw new ProfileValidationError(`duplicate profile id: ${profile.id}`);
    loaded.set(profile.id, Object.freeze(profile));
  }
  if (loaded.size === 0) throw new ProfileValidationError(`no profiles found in ${profilesDir}`);
  return loaded;
}

export const PROFILES = loadProfiles();

export function getProfile(profileId = DEFAULT_PROFILE_ID) {
  const profile = PROFILES.get(profileId);
  if (!profile) {
    throw new ProfileValidationError(
      `unknown profile id "${profileId}"; available: ${[...PROFILES.keys()].join(', ')}`,
    );
  }
  return profile;
}

export const PROFILE = getProfile(DEFAULT_PROFILE_ID);

export function dependencyPolicies(profile = PROFILE) {
  return new Map(
    profile.deps.allow.map((dep) => [
      dep.name,
      Object.freeze({ ...dep, pinned: profile.offline_cache[dep.name] }),
    ]),
  );
}

export const DEPENDENCY_POLICIES = dependencyPolicies(PROFILE);

export function starterDependencies(profile = PROFILE) {
  const dependencies = {};
  const devDependencies = {};
  for (const dep of profile.deps.allow) {
    if (!dep.starter) continue;
    const target = dep.starter.section === 'dependencies' ? dependencies : devDependencies;
    target[dep.name] = dep.starter.range;
  }
  return { dependencies, devDependencies };
}
