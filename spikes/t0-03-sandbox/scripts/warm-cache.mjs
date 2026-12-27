#!/usr/bin/env node
// One-time online step: populate the offline npm cache for the starter template.
// After this completes, build/verify (scripts/run-spike.mjs) runs fully offline.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import { resolveConfig, SPIKE_ROOT, STARTER_DIR } from '../lib/config.js';

const config = resolveConfig();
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

async function copyDir(src, dest) {
  await fsp.mkdir(dest, { recursive: true });
  const entries = await fsp.readdir(src, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name === 'node_modules' || entry.name === 'dist' || entry.name === 'package-lock.json') continue;
    const from = path.join(src, entry.name);
    const to = path.join(dest, entry.name);
    if (entry.isDirectory()) await copyDir(from, to);
    else await fsp.copyFile(from, to);
  }
}

async function main() {
  await fsp.mkdir(cacheDir, { recursive: true });
  await fsp.mkdir(tmpRoot, { recursive: true });
  const workDir = await fsp.mkdtemp(path.join(tmpRoot, 'warm-'));
  try {
    await copyDir(STARTER_DIR, workDir);
    const args = ['install', '--ignore-scripts', '--no-audit', '--no-fund', '--no-progress', '--cache', cacheDir];
    console.log(`warming offline npm cache: npm ${args.join(' ')}`);
    const started = Date.now();
    const result = spawnSync(config.npmCommand, args, {
      cwd: workDir,
      env: { ...process.env, npm_config_update_notifier: 'false', CI: '1' },
      encoding: 'utf8',
    });
    if (result.status !== 0) {
      process.stderr.write(result.stdout || '');
      process.stderr.write(result.stderr || '');
      throw new Error(`npm install failed with exit code ${result.status}`);
    }
    const lockPath = path.join(workDir, 'package-lock.json');
    if (fs.existsSync(lockPath)) {
      await fsp.copyFile(lockPath, path.join(STARTER_DIR, 'package-lock.json'));
    }
    const lock = JSON.parse(await fsp.readFile(path.join(STARTER_DIR, 'package-lock.json'), 'utf8'));
    const top = lock.packages?.[''] || {};
    console.log(
      JSON.stringify(
        {
          ok: true,
          duration_ms: Date.now() - started,
          cache_dir: cacheDir,
          cache_bytes: dirSize(cacheDir),
          node: process.version,
          npm: spawnSync(config.npmCommand, ['--version'], { encoding: 'utf8' }).stdout.trim(),
          dependencies: top.dependencies || {},
          devDependencies: top.devDependencies || {},
        },
        null,
        2,
      ),
    );
  } finally {
    await fsp.rm(workDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
