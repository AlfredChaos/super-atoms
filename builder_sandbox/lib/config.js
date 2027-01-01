import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PROFILE, PROFILE_PATH, PROFILES } from './profile.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export const SERVICE_ROOT = ROOT;
export const STARTER_FIXTURE_DIR = path.join(ROOT, 'fixtures', 'starter');
export const WARM_FIXTURE_DIR = path.join(ROOT, 'fixtures', 'warm');
export { PROFILE, PROFILE_PATH, PROFILES };

export function warmFixtureDir(profileId) {
  return path.join(WARM_FIXTURE_DIR, profileId);
}

export function expectedWarmManifest() {
  const manifest = {};
  for (const profile of PROFILES.values()) {
    if (profile.build.kind !== 'vite') continue;
    manifest[profile.id] = { ...profile.offline_cache };
  }
  return manifest;
}

// Profile-driven sandbox contract (ADR-0021). Request limits are clamped with
// Math.min(request, server defaults); everything below derives from the single
// profile file so whitelist/cache/limits/acceptance cannot drift.
export function serverDefaultsForProfile(profile) {
  return Object.freeze({
    max_body_bytes: profile.limits.max_body_bytes,
    max_files: profile.limits.max_files,
    max_source_bytes: profile.limits.max_source_bytes,
    max_dist_bytes: profile.limits.max_dist_bytes,
    max_dist_files: profile.limits.max_dist_files,
    timeout_ms: profile.limits.timeout_ms,
    max_assets_bytes: profile.limits.max_assets_bytes,
    max_assets: profile.limits.max_assets,
  });
}

export const SERVER_DEFAULTS = serverDefaultsForProfile(PROFILE);

// Only these package names may appear in package.json dependencies or bare
// source imports.
export const ALLOWED_DEPENDENCIES = Object.freeze(PROFILE.deps.allow.map((dep) => dep.name));

// The sandbox never executes package.json scripts as authored; it rewrites
// package.json to this canonical script set before running `npm run build`.
export const CANONICAL_SCRIPTS = Object.freeze({ ...PROFILE.build.scripts });

export const ENTRY_FILE = PROFILE.entry;
export const REQUIRED_FILES = Object.freeze([...PROFILE.acceptance.static.required_files]);
export const BUILD_OUTPUT_DIR = PROFILE.build.output_dir;
export const REQUIRED_OUTPUT = Object.freeze([...PROFILE.build.required_output]);

export const VERIFY_DEFAULTS = Object.freeze({
  timeout_ms: PROFILE.limits.verify_timeout_ms,
  screenshot_max_bytes: 1024 * 1024,
  dom_text_excerpt_max: 500,
  settle_ms: 500,
  root_wait_ms: 3000,
});

export function resolveConfig(overrides = {}) {
  return {
    npmCacheDir: process.env.SANDBOX_NPM_CACHE || path.join(ROOT, '.cache', 'npm-cache'),
    chromiumPath: process.env.SANDBOX_CHROMIUM_PATH || process.env.CHROMIUM_EXECUTABLE_PATH || null,
    tmpRoot: process.env.SANDBOX_TMP_ROOT || '/tmp/build',
    host: process.env.SANDBOX_HOST || '0.0.0.0',
    port: positiveInt(process.env.PORT, 8080),
    maxBodyBytes: positiveInt(process.env.SANDBOX_MAX_BODY_BYTES, SERVER_DEFAULTS.max_body_bytes),
    maxConcurrency: positiveInt(process.env.SANDBOX_MAX_CONCURRENCY, PROFILE.limits.sandbox_concurrency),
    npmCommand: process.env.SANDBOX_NPM_BIN || 'npm',
    ...overrides,
  };
}

function positiveInt(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : fallback;
}
