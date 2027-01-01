#!/usr/bin/env node
// Online build-time step: populate the offline npm cache with every package on
// the frozen whitelist (plus transitive deps) so the sandbox can later run
// `npm install --offline --ignore-scripts` without network access.
// Two passes are required per Vite profile: a locked install caches the pinned
// tarballs, and a lockless install caches the registry packuments so requests
// without a lockfile can resolve caret/tilde ranges offline.
// Repeatable: re-running refreshes the cache and rewrites fixtures/warm/<profile-id>/package-lock.json.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import { PROFILES, expectedWarmManifest, warmFixtureDir, resolveConfig } from '../lib/config.js';

const config = resolveConfig();
const EXACT_VERSION = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/;
const VITE_PROFILES = [...PROFILES.values()].filter((profile) => profile.build.kind === 'vite');

// The offline cache can only serve the exact versions warmed here. Loose
// ranges resolve to newer registry versions whose tarballs are absent
// (issue #170); every whitelisted package must be an exact pin matching the
// single-source profile offline_cache.
function validateWarmFixture(profile, pkg) {
  const label = `fixtures/warm/${profile.id}/package.json`;
  const pinned = {};
  for (const section of ['dependencies', 'devDependencies']) {
    for (const [name, spec] of Object.entries(pkg[section] || {})) {
      if (!EXACT_VERSION.test(spec)) {
        throw new Error(`${label} ${section}.${name} must be an exact version, got "${spec}"`);
      }
      if (name in pinned) throw new Error(`${label} lists ${name} more than once`);
      pinned[name] = spec;
    }
  }
  const expected = Object.keys(profile.offline_cache).sort();
  const listed = Object.keys(pinned).sort();
  const missing = expected.filter((name) => !(name in pinned));
  const extra = listed.filter((name) => !(name in profile.offline_cache));
  if (missing.length > 0 || extra.length > 0) {
    throw new Error(
      `${label} must cover ${profile.id} offline_cache exactly (missing: ${missing.join(', ') || 'none'}; extra: ${extra.join(', ') || 'none'})`,
    );
  }
  const drifted = expected.filter((name) => pinned[name] !== profile.offline_cache[name]);
  if (drifted.length > 0) {
    throw new Error(
      `${label} pins must equal ${profile.id} offline_cache (${drifted
        .map((name) => `${name}: fixture ${pinned[name]} != profile ${profile.offline_cache[name]}`)
        .join('; ')})`,
    );
  }
}
const cacheDir = config.npmCacheDir;
const tmpRoot = config.tmpRoot;

function dirSize(dir) {
  let total = 0;
  const stack = [dir];
  while (stack.length > 0) {
    const current = stack.pop();
    let entries = [];
    try {
      entries = fs.readdirSync(current, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const entry of entries) {
      const abs = path.join(current, entry.name);
      if (entry.isDirectory()) stack.push(abs);
      else if (entry.isFile()) total += fs.statSync(abs).size;
    }
  }
  return total;
}

function npmEnv(workDir) {
  // Minimal environment: never inherit the caller's npm_config_* (e.g. an
  // outer `npm run` exports allow-scripts/userconfig that breaks installs).
  return {
    PATH: process.env.PATH || '/usr/local/bin:/usr/bin:/bin',
    HOME: workDir,
    TMPDIR: workDir,
    LANG: 'C.UTF-8',
    CI: '1',
    NO_COLOR: '1',
    npm_config_cache: cacheDir,
    npm_config_update_notifier: 'false',
    npm_config_userconfig: path.join(workDir, '.npmrc-empty'),
    npm_config_audit: 'false',
    npm_config_fund: 'false',
  };
}

function runNpm(args, cwd, env) {
  console.log(`warming offline npm cache: npm ${args.join(' ')}`);
  const result = spawnSync(config.npmCommand, args, {
    cwd,
    env,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  if (result.status !== 0) {
    process.stderr.write(result.stdout || '');
    process.stderr.write(result.stderr || '');
    throw new Error(`npm ${args[0]} failed with exit code ${result.status}`);
  }
}

async function warmProfile(profile) {
  const fixtureDir = warmFixtureDir(profile.id);
  const fixturePkgPath = path.join(fixtureDir, 'package.json');
  validateWarmFixture(profile, JSON.parse(await fsp.readFile(fixturePkgPath, 'utf8')));
  const profileStarted = Date.now();
  const workDir = await fsp.mkdtemp(path.join(tmpRoot, 'warm-'));
  try {
    await fsp.writeFile(path.join(workDir, '.npmrc-empty'), '', 'utf8');
    await fsp.copyFile(fixturePkgPath, path.join(workDir, 'package.json'));
    const fixtureLock = path.join(fixtureDir, 'package-lock.json');
    if (fs.existsSync(fixtureLock)) {
      await fsp.copyFile(fixtureLock, path.join(workDir, 'package-lock.json'));
    }
    const env = npmEnv(workDir);

    // Pass 1 (locked): cache tarballs for the pinned dependency graph and keep
    // the fixture lockfile in sync with the fixture package.json.
    runNpm(
      ['install', '--ignore-scripts', '--no-audit', '--no-fund', '--no-progress', '--cache', cacheDir],
      workDir,
      env,
    );
    const lockPath = path.join(workDir, 'package-lock.json');
    if (fs.existsSync(lockPath)) {
      await fsp.copyFile(lockPath, fixtureLock);
    }

    // Pass 2 (lockless): resolve the same package.json without a lockfile so
    // npm caches registry packuments (metadata) plus the tarballs that
    // caret/tilde specifiers resolve to. `--package-lock=false` keeps the
    // fixture lockfile unaffected.
    const metaDir = path.join(workDir, 'meta');
    await fsp.mkdir(metaDir);
    await fsp.copyFile(fixturePkgPath, path.join(metaDir, 'package.json'));
    runNpm(
      [
        'install',
        '--ignore-scripts',
        '--no-audit',
        '--no-fund',
        '--no-progress',
        '--package-lock=false',
        '--cache',
        cacheDir,
      ],
      metaDir,
      env,
    );

    const lock = JSON.parse(await fsp.readFile(fixtureLock, 'utf8'));
    const top = lock.packages?.[''] || {};
    return {
      profile_id: profile.id,
      duration_ms: Date.now() - profileStarted,
      dependencies: top.dependencies || {},
      devDependencies: top.devDependencies || {},
    };
  } finally {
    await fsp.rm(workDir, { recursive: true, force: true });
  }
}

async function main() {
  for (const profile of VITE_PROFILES) {
    const fixturePkgPath = path.join(warmFixtureDir(profile.id), 'package.json');
    validateWarmFixture(profile, JSON.parse(await fsp.readFile(fixturePkgPath, 'utf8')));
  }
  await fsp.mkdir(cacheDir, { recursive: true });
  await fsp.mkdir(tmpRoot, { recursive: true, mode: 0o700 });
  const started = Date.now();
  const profiles = [];
  for (const profile of VITE_PROFILES) profiles.push(await warmProfile(profile));
  await fsp.writeFile(
    path.join(cacheDir, '.warm-manifest.json'),
    `${JSON.stringify(expectedWarmManifest(), null, 2)}\n`,
    'utf8',
  );
  const npmVersion = spawnSync(config.npmCommand, ['--version'], { encoding: 'utf8' }).stdout.trim();
  console.log(
    JSON.stringify(
      {
        ok: true,
        duration_ms: Date.now() - started,
        cache_dir: cacheDir,
        cache_bytes: dirSize(cacheDir),
        node: process.version,
        npm: npmVersion,
        profiles,
      },
      null,
      2,
    ),
  );
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
