#!/usr/bin/env node
// Make `npm test` the single command in a clean worktree (issue #124): install
// the one runtime dependency and prepare the offline npm cache only when they
// are absent or stale. The test run itself stays offline; an existing cache is
// reused untouched and SANDBOX_NPM_CACHE_SEED can seed it from a local cache offline.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { SERVICE_ROOT, expectedWarmManifest, resolveConfig } from '../lib/config.js';

const config = resolveConfig();

// An outer `npm test` exports npm_config_* (e.g. allow-scripts), which breaks
// project-scoped child installs; spawn npm with a clean environment instead.
function cleanEnv() {
  const env = { ...process.env };
  for (const key of Object.keys(env)) {
    if (key.startsWith('npm_config_') || key.startsWith('npm_package_') || key.startsWith('npm_lifecycle_')) {
      delete env[key];
    }
  }
  return env;
}

function ensureDependencies() {
  const marker = path.join(SERVICE_ROOT, 'node_modules', 'playwright-core', 'package.json');
  if (fs.existsSync(marker)) return;
  console.log('builder_sandbox: node_modules missing, running npm ci');
  const result = spawnSync(
    config.npmCommand,
    ['ci', '--ignore-scripts', '--no-audit', '--no-fund', '--no-progress'],
    { cwd: SERVICE_ROOT, env: cleanEnv(), stdio: 'inherit' },
  );
  if (result.status !== 0 || !fs.existsSync(marker)) {
    throw new Error('failed to install builder_sandbox dependencies (npm ci)');
  }
}

function cacheIsComplete(cacheDir) {
  if (!fs.existsSync(path.join(cacheDir, '_cacache'))) return false;
  try {
    const actual = JSON.parse(fs.readFileSync(path.join(cacheDir, '.warm-manifest.json'), 'utf8'));
    return JSON.stringify(actual) === JSON.stringify(expectedWarmManifest());
  } catch {
    return false;
  }
}

function runWarmCache() {
  const result = spawnSync(process.execPath, [path.join(SERVICE_ROOT, 'scripts', 'warm-cache.mjs')], {
    cwd: SERVICE_ROOT,
    env: cleanEnv(),
    stdio: 'inherit',
  });
  if (result.status !== 0 || !cacheIsComplete(config.npmCacheDir)) {
    throw new Error(`failed to prepare offline npm cache at ${config.npmCacheDir}`);
  }
}

function ensureOfflineCache() {
  const cacheDir = config.npmCacheDir;
  if (cacheIsComplete(cacheDir)) return;
  const seed = process.env.SANDBOX_NPM_CACHE_SEED;
  if (seed && fs.existsSync(path.join(seed, '_cacache'))) {
    console.log(`builder_sandbox: seeding offline npm cache from ${seed}`);
    fs.mkdirSync(path.dirname(cacheDir), { recursive: true });
    fs.cpSync(seed, cacheDir, { recursive: true });
    if (cacheIsComplete(cacheDir)) return;
  }
  console.log(`builder_sandbox: offline npm cache missing or stale at ${cacheDir}, running warm-cache`);
  runWarmCache();
}

try {
  ensureDependencies();
  ensureOfflineCache();
} catch (err) {
  console.error(err.message);
  process.exit(1);
}
