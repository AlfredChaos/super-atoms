import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

function isExecutable(filePath) {
  try {
    fs.accessSync(filePath, fs.constants.X_OK);
    return fs.statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function playwrightCacheRoots() {
  const roots = [];
  if (process.env.PLAYWRIGHT_BROWSERS_PATH) roots.push(process.env.PLAYWRIGHT_BROWSERS_PATH);
  const home = os.homedir();
  if (process.platform === 'darwin') roots.push(path.join(home, 'Library', 'Caches', 'ms-playwright'));
  else roots.push(path.join(home, '.cache', 'ms-playwright'));
  // Image default when PLAYWRIGHT_BROWSERS_PATH is not exported.
  roots.push('/ms-playwright');
  return roots;
}

function findInPlaywrightCache() {
  const bundles = [];
  for (const root of playwrightCacheRoots()) {
    let entries = [];
    try {
      entries = fs.readdirSync(root, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      const match = /^(chromium|chromium_headless_shell)-(\d+)$/.exec(entry.name);
      if (!match) continue;
      bundles.push({ kind: match[1], revision: Number(match[2]), dir: path.join(root, entry.name) });
    }
  }
  // Prefer the newest cached revision; full Chromium wins over headless shell on ties.
  bundles.sort((a, b) => b.revision - a.revision || (a.kind === 'chromium' ? -1 : 1));
  for (const bundle of bundles) {
    const { dir, kind } = bundle;
    const candidates =
      kind === 'chromium'
        ? [
            path.join(dir, 'chrome-mac-arm64', 'Google Chrome for Testing.app', 'Contents', 'MacOS', 'Google Chrome for Testing'),
            path.join(dir, 'chrome-mac-x64', 'Google Chrome for Testing.app', 'Contents', 'MacOS', 'Google Chrome for Testing'),
            path.join(dir, 'chrome-mac', 'Chromium.app', 'Contents', 'MacOS', 'Chromium'),
            path.join(dir, 'chrome-linux', 'chrome'),
            path.join(dir, 'chrome-linux64', 'chrome'),
          ]
        : [
            path.join(dir, 'chrome-headless-shell-mac-arm64', 'chrome-headless-shell'),
            path.join(dir, 'chrome-headless-shell-mac-x64', 'chrome-headless-shell'),
            path.join(dir, 'chrome-headless-shell-linux64', 'chrome-headless-shell'),
          ];
    for (const candidate of candidates) {
      if (isExecutable(candidate)) return candidate;
    }
  }
  return null;
}

export function findChromiumExecutable(explicitPath) {
  if (explicitPath) {
    if (isExecutable(explicitPath)) return explicitPath;
    throw new Error('configured Chromium executable not found');
  }
  const fromCache = findInPlaywrightCache();
  if (fromCache) return fromCache;
  const systemCandidates = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium-headless-shell',
  ];
  for (const candidate of systemCandidates) {
    if (isExecutable(candidate)) return candidate;
  }
  return null;
}

export function chromiumAvailable(explicitPath) {
  try {
    return findChromiumExecutable(explicitPath) !== null;
  } catch {
    return false;
  }
}
