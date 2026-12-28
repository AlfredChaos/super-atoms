// Shared helpers for W7 live E2E scripts (real browser against deployed site).
// Uses the globally installed Playwright + cached Chromium; never hardcodes the
// live host in evidence — override with LIVE_BASE_URL.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const here = path.dirname(fileURLToPath(import.meta.url));

export const ROOT = path.resolve(here, "../..");
export const BASE = (process.env.LIVE_BASE_URL || "https://super-atoms.alfred-develop.online").replace(/\/+$/, "");
export const EVIDENCE_DIR = path.resolve(
  process.env.W7_EVIDENCE_DIR || path.join(ROOT, "docs/implementation/evidence/w7/live-e2e"),
);
export const VISUAL_DIR = path.resolve(
  process.env.W7_VISUAL_DIR || path.join(ROOT, "docs/implementation/evidence/w7/visual"),
);

export function loadPlaywright() {
  try {
    return require("playwright");
  } catch {
    const globalPath = path.join(os.homedir(), ".local/lib/node_modules/playwright");
    return require(globalPath);
  }
}

export const pw = loadPlaywright();

export function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

export function findChromium() {
  const explicit = process.env.W7_CHROMIUM_PATH || process.env.VERIFY_CHROMIUM_PATH;
  if (explicit && fs.existsSync(explicit)) return explicit;
  const roots = [
    process.env.PLAYWRIGHT_BROWSERS_PATH,
    path.join(os.homedir(), "Library/Caches/ms-playwright"),
    path.join(os.homedir(), ".cache/ms-playwright"),
  ].filter(Boolean);
  const candidates = [];
  for (const root of roots) {
    if (!fs.existsSync(root)) continue;
    for (const name of fs.readdirSync(root)) {
      if (!name.startsWith("chromium_headless_shell-")) continue;
      const base = path.join(root, name);
      for (const rel of [
        "chrome-headless-shell-mac-arm64/chrome-headless-shell",
        "chrome-headless-shell-mac-x64/chrome-headless-shell",
        "chrome-headless-shell-linux64/chrome-headless-shell",
      ]) {
        const full = path.join(base, rel);
        if (fs.existsSync(full)) {
          const n = Number((name.match(/(\d+)$/) || [0, 0])[1]);
          candidates.push({ n, full });
        }
      }
    }
  }
  candidates.sort((a, b) => b.n - a.n);
  return candidates[0]?.full;
}

export async function launchBrowser() {
  const executablePath = findChromium();
  return pw.chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
}

export function createRecorder(fileName) {
  const entries = [];
  const record = (name, detail, extra = {}) => {
    const entry = { name, detail, at: new Date().toISOString(), ...extra };
    entries.push(entry);
    console.log(`[w7] ${name}: ${detail}`);
    return entry;
  };
  const flush = (outDir = EVIDENCE_DIR, extra = {}) => {
    ensureDir(outDir);
    fs.writeFileSync(path.join(outDir, fileName), `${JSON.stringify({ base: BASE, entries, ...extra }, null, 2)}\n`);
  };
  return { entries, record, flush };
}

/**
 * Opens a fresh anonymous-owner browser context at 1440x900 and attaches
 * console / pageerror / HTTP>=400 / requestfailed collectors (SSE aborts are
 * recorded separately because navigating or reloading closes them on purpose).
 */
export async function openFreshPage(browser, { storageState } = {}) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    locale: "zh-CN",
    ...(storageState ? { storageState } : {}),
  });
  const page = await context.newPage();
  const logs = {
    consoleErrors: [],
    pageErrors: [],
    httpErrors: [],
    requestFailures: [],
    sseAborts: [],
    apiCalls: [],
  };
  page.on("console", (message) => {
    if (message.type() === "error") logs.consoleErrors.push({ text: message.text(), url: page.url() });
  });
  page.on("pageerror", (error) => logs.pageErrors.push({ text: String(error?.message || error), url: page.url() }));
  page.on("response", (response) => {
    const url = response.url();
    if (response.status() >= 400 && !url.startsWith("data:")) {
      logs.httpErrors.push({ status: response.status(), url, method: response.request().method() });
    }
    if (url.includes("/api/")) {
      logs.apiCalls.push({ status: response.status(), url, method: response.request().method(), at: Date.now() });
    }
  });
  page.on("requestfailed", (request) => {
    const failure = request.failure()?.errorText || "unknown";
    const entry = { url: request.url(), method: request.method(), failure };
    if (failure.includes("ERR_ABORTED") && request.url().includes("/events")) {
      logs.sseAborts.push(entry);
    } else {
      logs.requestFailures.push(entry);
    }
  });
  return { context, page, logs };
}

export async function shot(page, dir, name) {
  ensureDir(dir);
  const file = path.join(dir, name);
  await page.screenshot({ path: file, fullPage: false });
  return file;
}

export async function goto(page, url, selector, timeout = 30000) {
  await page.goto(`${BASE}${url}`, { waitUntil: "domcontentloaded", timeout });
  if (selector) await page.waitForSelector(selector, { timeout });
}

export async function bodyText(page) {
  return (await page.locator("body").innerText()).replace(/\u00a0/g, " ");
}

export async function fetchJson(page, url) {
  return page.evaluate(async (target) => {
    const response = await fetch(target, { credentials: "include" });
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    return { status: response.status, body };
  }, url);
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
