#!/usr/bin/env node
// S0-03 acceptance suite for builder-sandbox. Starts the stateless HTTP server
// in-process, runs offline Vite build + headless Chromium verification over real
// HTTP, and exercises the docs/api/11 contract error paths, limits, timeouts,
// cleanup and security boundaries. Writes raw evidence to .tmp/test-results.json
// (gitignored).
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createSandboxServer } from '../lib/server.js';
import {
  ALLOWED_DEPENDENCIES,
  SERVER_DEFAULTS,
  SERVICE_ROOT,
  STARTER_FIXTURE_DIR,
  VERIFY_DEFAULTS,
  resolveConfig,
  warmFixtureDir,
} from '../lib/config.js';
import { validateRequest } from '../lib/validate.js';
import { runBuild } from '../lib/builder.js';
import { verifyDist, warmChromium } from '../lib/verify.js';
import { chromiumAvailable } from '../lib/chromium.js';
import {
  DEFAULT_PROFILE_ID,
  PROFILE,
  PROFILES,
  evaluateSpecifier,
  getProfile,
  loadProfile,
  specifierCovers,
  validateProfile,
} from '../lib/profile.js';

const config = resolveConfig();
const baseTmpRoot = config.tmpRoot;
const EVIDENCE_DIR = path.join(SERVICE_ROOT, '.tmp');
const EXACT_SEMVER = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/;

// profile.offline_cache is the single source of truth for offline cache pins;
// fixtures/warm/<profile-id>/ are the mirror fixtures checked for exact
// consistency with each Vite profile: every test request without a lockfile
// pins these exact versions so npm cannot resolve a newer registry version
// whose tarball is absent from the cache.
const VITE_PROFILES = [...PROFILES.values()].filter((profile) => profile.build.kind === 'vite');
const WARM_FIXTURES = new Map(
  VITE_PROFILES.map((profile) => {
    const dir = warmFixtureDir(profile.id);
    const pkg = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8'));
    const lock = JSON.parse(fs.readFileSync(path.join(dir, 'package-lock.json'), 'utf8'));
    return [
      profile.id,
      {
        dir,
        pkg,
        lock,
        pinned: Object.freeze({
          ...(pkg.dependencies || {}),
          ...(pkg.devDependencies || {}),
        }),
      },
    ];
  }),
);
const WARM_FIXTURE_PACKAGE = WARM_FIXTURES.get(DEFAULT_PROFILE_ID).pkg;
const WARM_FIXTURE_LOCK = WARM_FIXTURES.get(DEFAULT_PROFILE_ID).lock;
const WARM_PINNED_VERSIONS = WARM_FIXTURES.get(DEFAULT_PROFILE_ID).pinned;
const TINY_PNG_B64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

const ENVELOPE_KEYS = ['build', 'build_id', 'dist', 'error', 'request_id', 'status', 'verify', 'version_id'];
const BUILD_KEYS = ['duration_ms', 'error', 'log', 'status'];
const DIST_KEYS = ['file_count', 'files', 'total_bytes'];
const FILE_KEYS = ['content', 'encoding', 'path'];
const VERIFY_KEYS = ['console_errors', 'dom', 'failed_requests', 'page_errors', 'screenshot_png_base64'];
const DOM_KEYS = ['text_excerpt', 'title'];
const ERROR_KEYS_WITH_DETAILS = ['code', 'details', 'message'];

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

function listTempDirs(tmpRoot) {
  return fs.readdirSync(tmpRoot).filter((name) => name.startsWith('build-') || name.startsWith('warm-'));
}

async function removeTempRoot(tmpRoot) {
  await fsp.rm(tmpRoot, { recursive: true, force: true }).catch(() => {});
}

function loadStarterFiles() {
  const out = {};
  function walk(dir, rel) {
    const entries = fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      if (entry.name === 'node_modules' || entry.name === 'dist') continue;
      const abs = path.join(dir, entry.name);
      const relPath = rel ? `${rel}/${entry.name}` : entry.name;
      if (entry.isDirectory()) walk(abs, relPath);
      else if (entry.isFile()) out[relPath] = fs.readFileSync(abs, 'utf8');
    }
  }
  walk(STARTER_FIXTURE_DIR, '');
  return out;
}

function makeBaseRequest(overrides = {}) {
  return {
    request_id: 'bvr_test_ok_1',
    version_id: 'v_test_1',
    build_id: 'b_test_1',
    entry_file: 'index.html',
    files: loadStarterFiles(),
    limits: {},
    options: { capture_screenshot: false },
    ...overrides,
  };
}

function makeSuccessRequest(overrides = {}) {
  const files = loadStarterFiles();
  files['index.html'] = files['index.html'].replace(
    '<div id="root"></div>',
    '<img id="baked-asset" src="/assets/hero.png" alt="baked asset" width="16" height="16" />\n    <div id="root"></div>',
  );
  return {
    request_id: 'bvr_test_ok_1',
    version_id: 'v_test_1',
    build_id: 'b_test_1',
    entry_file: 'index.html',
    files,
    assets: [
      {
        path: 'public/assets/hero.png',
        asset_id: 'as_test_hero',
        mime: 'image/png',
        content_base64: TINY_PNG_B64,
      },
    ],
    limits: {},
    options: { capture_screenshot: true },
    ...overrides,
  };
}

function l0TodoFiles() {
  return {
    'index.html': `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>待办清单</title>
    <link rel="stylesheet" href="./styles.css" />
  </head>
  <body>
    <main class="app">
      <h1>待办清单</h1>
      <p>纯 HTML/CSS/JS 与 localStorage 保存任务。</p>
      <form id="todo-form">
        <input id="todo-input" placeholder="添加待办" autocomplete="off" />
        <button type="submit">添加</button>
      </form>
      <ul id="todo-list"></ul>
      <img src="/assets/logo.png" alt="logo" width="16" height="16" />
    </main>
    <script type="module" src="./app.js"></script>
  </body>
</html>
`,
    'styles.css': `body { margin: 0; font-family: system-ui, sans-serif; background: #f7f3ec; color: #2b2620; }
.app { max-width: 560px; margin: 0 auto; padding: 32px 16px; }
`,
    'app.js': `const STORAGE_KEY = 'super-atoms-todos'
const form = document.getElementById('todo-form')
const input = document.getElementById('todo-input')
const list = document.getElementById('todo-list')
let items = []
try { items = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]') } catch { items = [] }
function render() {
  list.innerHTML = ''
  if (items.length === 0) {
    const empty = document.createElement('li')
    empty.textContent = '暂无待办'
    list.appendChild(empty)
    return
  }
  for (const item of items) {
    const li = document.createElement('li')
    li.textContent = item
    list.appendChild(li)
  }
}
form.addEventListener('submit', (event) => {
  event.preventDefault()
  const value = input.value.trim()
  if (!value) return
  items.push(value)
  localStorage.setItem(STORAGE_KEY, JSON.stringify(items))
  input.value = ''
  render()
})
render()
`,
  };
}

function makeL0Request(overrides = {}) {
  return {
    request_id: 'bvr_test_l0_todo',
    version_id: 'v_test_l0',
    build_id: 'b_test_l0',
    profile_id: 'l0-static',
    entry_file: 'index.html',
    files: l0TodoFiles(),
    assets: [
      {
        path: 'public/assets/logo.png',
        asset_id: 'as_l0_logo',
        mime: 'image/png',
        content_base64: TINY_PNG_B64,
      },
    ],
    limits: {},
    options: { capture_screenshot: false },
    ...overrides,
  };
}

function pwaStarterFiles() {
  const pwa = getProfile('l2-pwa').pwa;
  const manifest = { name: 'Super Atoms PWA', short_name: 'Super Atoms', start_url: './', scope: './', display: pwa.display, background_color: pwa.background_color, theme_color: pwa.theme_color, icons: pwa.icons.map((i) => ({ src: `./${i.src}`, sizes: i.sizes, type: 'image/png', purpose: i.purpose })) };
  const shell = ['./', './index.html', './styles.css', './app.js', `./${pwa.manifest}`, ...pwa.icons.map((i) => `./${i.src}`)];
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /><meta name="theme-color" content="${pwa.theme_color}" /><link rel="manifest" href="./${pwa.manifest}" /><link rel="icon" type="image/png" href="./icons/icon-192.png" /><link rel="stylesheet" href="./styles.css" /><title>PWA 待办</title></head><body><main><h1>PWA 待办</h1><p>离线应用壳</p><button id="install-app" hidden>安装到主屏</button></main><script type="module" src="./app.js"></script></body></html>`;
  const app = `if ('serviceWorker' in navigator && window.isSecureContext) {\n  navigator.serviceWorker.register('./${pwa.service_worker}').catch(() => {})\n}\ndocument.documentElement.dataset.ready = 'true'\n`;
  const sw = `const CACHE = 'pwa-shell-v1'; const SHELL = ${JSON.stringify(shell)};\nself.addEventListener('install', (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())));\nself.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\nself.addEventListener('fetch', (e) => {\n  if (e.request.method !== 'GET') return;\n  if (e.request.mode === 'navigate') { e.respondWith(caches.match('./index.html').then((c) => c || fetch(e.request))); return; }\n  e.respondWith(caches.match(e.request, { ignoreSearch: true }).then((c) => c || fetch(e.request)));\n});\n`;
  return { 'index.html': html, 'styles.css': 'body { margin: 0; }\n', 'app.js': app, [pwa.manifest]: JSON.stringify(manifest, null, 2), [pwa.service_worker]: sw };
}

function makePwaRequest(overrides = {}) {
  return {
    request_id: 'bvr_test_pwa_todo',
    version_id: 'v_test_pwa',
    build_id: 'b_test_pwa',
    profile_id: 'l2-pwa',
    entry_file: 'index.html',
    files: pwaStarterFiles(),
    limits: {},
    options: { capture_screenshot: false },
    ...overrides,
  };
}

function makeL0SdkRequest(overrides = {}) {
  const request = makeL0Request({ request_id: 'bvr_test_l0_sdk', ...overrides });
  request.files = { ...request.files };
  request.files['index.html'] = request.files['index.html'].replace(
    '</body>',
    '  <script src="/sdk.js"></script>\n  </body>',
  );
  request.files['app.js'] = `const list = document.getElementById('todo-list')
async function load() {
  await window.atomsdb.set('todos:1', { text: '买咖啡豆', done: false })
  const rows = await window.atomsdb.list('todos:')
  list.innerHTML = ''
  const li = document.createElement('li')
  li.textContent = rows[0].value.text
  list.appendChild(li)
  const status = document.createElement('p')
  status.textContent = 'SDK 待办 ' + rows.length
  list.appendChild(status)
}
load().catch((err) => console.error(err))
`;
  return request;
}

function withPackageJsonMutation(mutator) {
  const req = makeBaseRequest();
  const pkg = JSON.parse(req.files['package.json']);
  mutator(pkg);
  req.files['package.json'] = JSON.stringify(pkg, null, 2);
  return req;
}

function assert(condition, message, detail) {
  if (!condition) {
    throw new Error(detail === undefined ? message : `${message} (${JSON.stringify(detail)})`);
  }
}

function assertKeys(object, expectedKeys, label) {
  assert(object && typeof object === 'object', `${label} must be an object`);
  const actual = Object.keys(object).sort();
  const expected = [...expectedKeys].sort();
  assert(
    JSON.stringify(actual) === JSON.stringify(expected),
    `${label} keys mismatch: [${actual.join(', ')}] !== [${expected.join(', ')}]`,
  );
}

function assertEnvelope(body) {
  assertKeys(body, ENVELOPE_KEYS, 'envelope');
  assertKeys(body.build, BUILD_KEYS, 'build');
  assert(typeof body.build.status === 'string', 'build.status must be a string');
  assert(typeof body.build.duration_ms === 'number', 'build.duration_ms must be a number');
  assert(typeof body.build.log === 'string', 'build.log must be a string');
  assert(body.build.log.length <= 256 * 1024, 'build.log exceeds 256 KiB');
  assert(body.build.error === null || typeof body.build.error === 'object', 'build.error must be null or object');
  assert(['passed', 'failed', 'error'].includes(body.status), `unexpected status ${body.status}`);
}

function assertDist(dist, limits = SERVER_DEFAULTS) {
  assertKeys(dist, DIST_KEYS, 'dist');
  assert(Array.isArray(dist.files), 'dist.files must be an array');
  assert(dist.file_count === dist.files.length, 'dist.file_count must equal dist.files.length');
  assert(dist.file_count > 0, 'dist must not be empty');
  assert(dist.file_count <= limits.max_dist_files, 'dist.file_count exceeds max_dist_files');
  assert(dist.total_bytes > 0 && dist.total_bytes <= limits.max_dist_bytes, 'dist.total_bytes out of bounds');
  let computed = 0;
  for (const file of dist.files) {
    assertKeys(file, FILE_KEYS, 'dist file');
    assert(
      typeof file.path === 'string' && !file.path.startsWith('/') && !file.path.includes('..') && !file.path.includes('\\'),
      `unsafe dist path ${file.path}`,
    );
    assert(['utf8', 'base64'].includes(file.encoding), `bad encoding ${file.encoding}`);
    computed += file.encoding === 'utf8' ? Buffer.byteLength(file.content, 'utf8') : Buffer.from(file.content, 'base64').length;
  }
  assert(computed === dist.total_bytes, `dist.total_bytes mismatch: declared ${dist.total_bytes}, computed ${computed}`);
}

function assertVerify(verify, { expectPwa = false } = {}) {
  const expected = expectPwa ? [...VERIFY_KEYS, 'pwa'] : VERIFY_KEYS;
  assertKeys(verify, expected, 'verify');
  assert(Array.isArray(verify.console_errors), 'verify.console_errors must be an array');
  assert(Array.isArray(verify.page_errors), 'verify.page_errors must be an array');
  assert(Array.isArray(verify.failed_requests), 'verify.failed_requests must be an array');
  assertKeys(verify.dom, DOM_KEYS, 'verify.dom');
  assert(typeof verify.dom.title === 'string', 'verify.dom.title must be a string');
  assert(typeof verify.dom.text_excerpt === 'string', 'verify.dom.text_excerpt must be a string');
  assert(verify.dom.text_excerpt.length <= VERIFY_DEFAULTS.dom_text_excerpt_max, 'dom.text_excerpt exceeds max length');
  assert(
    verify.screenshot_png_base64 === null || typeof verify.screenshot_png_base64 === 'string',
    'verify.screenshot_png_base64 must be null or string',
  );
  if (expectPwa) {
    assert(verify.pwa && typeof verify.pwa === 'object', 'verify.pwa must be an object when expectPwa is set');
    for (const key of ['ok', 'secure_context', 'manifest_ok', 'icons_ok', 'service_worker_registered', 'offline_shell_ok']) assert(typeof verify.pwa[key] === 'boolean', `verify.pwa.${key} must be a boolean`);
    assert(Array.isArray(verify.pwa.errors), 'verify.pwa.errors must be an array');
  }
}

function assertStructuredError(res, { httpStatus, code, requestId }) {
  assert(res.httpStatus === httpStatus, `expected HTTP ${httpStatus}, got ${res.httpStatus}`, res.body);
  assert(res.body && typeof res.body === 'object', `response is not JSON: ${res.raw.slice(0, 300)}`);
  assert(res.body.error && typeof res.body.error === 'object', 'error object missing', res.body);
  assert(typeof res.body.error.code === 'string' && typeof res.body.error.message === 'string', 'error.code/message missing', res.body.error);
  assert(res.body.error.code === code, `expected error.code ${code}, got ${res.body.error.code}`, res.body.error);
  assert('request_id' in res.body, 'error body must include request_id', res.body);
  if (requestId !== undefined) {
    assert(res.body.request_id === requestId, `expected request_id ${requestId}, got ${res.body.request_id}`);
  }
}

function assertNoPathLeak(body, label) {
  const serialized = JSON.stringify(body);
  assert(!serialized.includes(config.tmpRoot), `${label}: response leaks sandbox tmp path`);
  assert(!serialized.includes(baseTmpRoot), `${label}: response leaks sandbox tmp root path`);
  assert(!serialized.includes(config.npmCacheDir), `${label}: response leaks npm cache path`);
  assert(!serialized.includes(SERVICE_ROOT), `${label}: response leaks service root path`);
  assert(!serialized.includes('npm_config_'), `${label}: response leaks environment variable names`);
}

async function postJson(baseUrl, { request, rawBody, contentType = 'application/json' }) {
  const started = Date.now();
  const res = await fetch(`${baseUrl}/internal/build-and-verify`, {
    method: 'POST',
    headers: { 'content-type': contentType },
    body: rawBody !== undefined ? rawBody : JSON.stringify(request),
  });
  const text = await res.text();
  let body = null;
  try {
    body = JSON.parse(text);
  } catch {
    body = null;
  }
  return { httpStatus: res.status, body, raw: text, durationMs: Date.now() - started };
}

function summarizeSuccessBody(body) {
  const distFileSummary = body.dist
    ? body.dist.files.map((f) => ({
        path: f.path,
        encoding: f.encoding,
        bytes: f.encoding === 'utf8' ? Buffer.byteLength(f.content, 'utf8') : Buffer.from(f.content, 'base64').length,
      }))
    : null;
  const screenshot = body.verify?.screenshot_png_base64 ?? null;
  return {
    request_id: body.request_id,
    version_id: body.version_id,
    build_id: body.build_id,
    status: body.status,
    build: {
      status: body.build?.status,
      duration_ms: body.build?.duration_ms,
      log_bytes: body.build?.log ? Buffer.byteLength(body.build.log, 'utf8') : 0,
      log_excerpt: body.build?.log ? body.build.log.slice(-1200) : '',
      error: body.build?.error ?? null,
    },
    dist: body.dist ? { file_count: body.dist.file_count, total_bytes: body.dist.total_bytes, files: distFileSummary } : null,
    verify: body.verify
      ? {
          console_errors: body.verify.console_errors,
          page_errors: body.verify.page_errors,
          failed_requests: body.verify.failed_requests,
          dom: body.verify.dom,
          screenshot_png_base64_bytes: screenshot ? Buffer.from(screenshot, 'base64').length : 0,
          screenshot_png_base64_prefix: screenshot ? screenshot.slice(0, 40) : null,
        }
      : null,
    error: body.error ?? null,
  };
}

function truncateExample(body) {
  const clone = JSON.parse(JSON.stringify(body));
  if (clone.dist?.files) {
    for (const file of clone.dist.files) {
      if (typeof file.content === 'string' && file.content.length > 140) {
        file.content = `${file.content.slice(0, 140)}…[truncated ${file.content.length - 140} chars]`;
      }
    }
  }
  if (clone.verify?.screenshot_png_base64) {
    clone.verify.screenshot_png_base64 = `${clone.verify.screenshot_png_base64.slice(0, 48)}…[truncated]`;
  }
  if (typeof clone.build?.log === 'string' && clone.build.log.length > 2000) {
    clone.build.log = `…[truncated ${clone.build.log.length - 2000} chars]\n${clone.build.log.slice(-2000)}`;
  }
  return clone;
}

function vueTodoFiles() {
  const profile = getProfile('l1-vue-vite-ts');
  const scripts = { ...profile.build.scripts };
  const dependencies = {};
  const devDependencies = {};
  for (const dep of profile.deps.allow) {
    if (!dep.starter) continue;
    (dep.starter.section === 'dependencies' ? dependencies : devDependencies)[dep.name] = dep.starter.range;
  }
  return {
    'package.json': JSON.stringify(
      {
        name: 'vue-todo',
        private: true,
        version: '0.0.0',
        type: 'module',
        scripts,
        dependencies,
        devDependencies,
      },
      null,
      2,
    ),
    'index.html': `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Vue 任务清单</title>
  </head>
  <body>
    <div id="app"></div>
    <script src="/sdk.js"></script>
    <script type="module" src="/src/main.ts"></script>
  </body>
</html>
`,
    'src/main.ts': `import { createApp } from 'vue'
import App from './App.vue'
import './styles.css'

createApp(App).mount('#app')
`,
    'src/App.vue': `<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

type Todo = { id: string; text: string; done: boolean }
const db = (window as any).atomsdb
const todos = ref<Todo[]>([])
const draft = ref('')
const remaining = computed(() => todos.value.filter((item) => !item.done).length)

async function persist() {
  if (!db) return
  await db.set('todos:list', todos.value)
}
async function load() {
  if (!db) return
  const row = await db.get('todos:list')
  todos.value = row?.value ?? []
}
async function add() {
  const text = draft.value.trim()
  if (!text) return
  todos.value.push({ id: crypto.randomUUID(), text, done: false })
  draft.value = ''
  await persist()
}
async function toggle(todo: Todo) {
  todo.done = !todo.done
  await persist()
}
async function remove(id: string) {
  todos.value = todos.value.filter((item) => item.id !== id)
  await persist()
}
onMounted(() => {
  load().catch((err) => console.error(err))
})
</script>

<template>
  <main class="app">
    <h1>Vue 任务清单</h1>
    <p class="summary">剩余 {{ remaining }} 项</p>
    <form @submit.prevent="add">
      <label for="todo-input">新任务</label>
      <input id="todo-input" v-model="draft" autocomplete="off" placeholder="添加任务" />
      <button type="submit">添加</button>
    </form>
    <ul aria-label="任务列表">
      <li v-for="todo in todos" :key="todo.id">
        <input :id="'todo-' + todo.id" type="checkbox" :checked="todo.done" @change="toggle(todo)" />
        <label :for="'todo-' + todo.id" :class="{ done: todo.done }">{{ todo.text }}</label>
        <button type="button" @click="remove(todo.id)">删除</button>
      </li>
    </ul>
  </main>
</template>
`,
    'src/styles.css': `:root { font-family: system-ui, sans-serif; color: #2b2620; background: #f7f3ec; }
body { margin: 0; }
.app { max-width: 560px; margin: 0 auto; padding: 32px 16px; }
.done { text-decoration: line-through; color: #8a8178; }
`,
    'src/vite-env.d.ts': '/// <reference types="vite/client" />\n',
    'vite.config.ts': `import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [vue()],
})
`,
    'tsconfig.json': `{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ]
}
`,
    'tsconfig.app.json': `{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.app.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023", "DOM"],
    "module": "esnext",
    "types": ["vite/client"],
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "preserve",
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src/**/*.ts", "src/**/*.vue"]
}
`,
    'tsconfig.node.json': `{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.node.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023"],
    "types": ["node"],
    "skipLibCheck": true,
    "module": "nodenext",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["vite.config.ts"]
}
`,
  };
}

function makeVueRequest(overrides = {}) {
  return {
    request_id: 'bvr_test_vue_todo',
    version_id: 'v_test_vue',
    build_id: 'b_test_vue',
    profile_id: 'l1-vue-vite-ts',
    entry_file: 'index.html',
    files: vueTodoFiles(),
    limits: {},
    options: { capture_screenshot: false },
    ...overrides,
  };
}

function makeWhitelistRequest() {
  const req = makeBaseRequest({ request_id: 'bvr_test_all_deps' });
  delete req.files['package-lock.json'];
  req.files['package.json'] = JSON.stringify(
    {
      name: 'sandbox-app',
      private: true,
      version: '0.0.0',
      type: 'module',
      scripts: { dev: 'vite', build: 'tsc -b && vite build', preview: 'vite preview' },
      dependencies: { ...(WARM_FIXTURE_PACKAGE.dependencies || {}) },
      devDependencies: { ...(WARM_FIXTURE_PACKAGE.devDependencies || {}) },
    },
    null,
    2,
  );
  req.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

export default defineConfig({ plugins: [react(), tailwindcss()] })
`;
  req.files['src/index.css'] = '@import "tailwindcss";\n';
  req.files['src/App.tsx'] = `import { Check } from 'lucide-react'
import { clsx } from 'clsx'

export default function App() {
  return (
    <main className={clsx('p-4', 'text-red-500')}>
      <Check size={16} />
      <h1 data-testid="heading">all whitelist deps</h1>
    </main>
  )
}
`;
  return req;
}

// Without a lockfile npm resolves ranges from the cached registry packuments.
// Pin every starter dependency to the exact version the warm cache contains.
function pinRequestToWarmFixture(req) {
  const pkg = JSON.parse(req.files['package.json']);
  for (const section of ['dependencies', 'devDependencies']) {
    for (const name of Object.keys(pkg[section] || {})) {
      const pinned = WARM_PINNED_VERSIONS[name];
      assert(pinned, `warm fixture has no pinned version for ${name}`);
      pkg[section][name] = pinned;
    }
  }
  req.files['package.json'] = JSON.stringify(pkg, null, 2);
  return req;
}

function makeNoiseScreenshotRequest() {
  const req = makeSuccessRequest({ request_id: 'bvr_test_big_screenshot' });
  req.files['src/App.tsx'] = `import { useEffect, useRef } from 'react'

export default function App() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const img = ctx.createImageData(1280, 800)
    const bytes = new Uint8Array(img.data.buffer, img.data.byteOffset, img.data.byteLength)
    for (let off = 0; off < bytes.length; off += 65536) {
      crypto.getRandomValues(bytes.subarray(off, Math.min(off + 65536, bytes.length)))
    }
    for (let i = 3; i < img.data.length; i += 4) img.data[i] = 255
    ctx.putImageData(img, 0, 0)
  }, [])
  return <canvas ref={ref} width={1280} height={800} style={{ width: '100vw', height: '100vh', display: 'block' }} />
}
`;
  return req;
}

async function main() {
  if (!fs.existsSync(path.join(config.npmCacheDir, '_cacache'))) {
    throw new Error(`offline npm cache missing at ${config.npmCacheDir}; run "npm run warm-cache" once with network access`);
  }
  await fsp.mkdir(baseTmpRoot, { recursive: true, mode: 0o700 });
  // Isolate each test run from sibling worktrees/processes (e.g. warm-cache):
  // build-*/warm-* dirs created by this run live under its own run-* root, so
  // leftover scans never observe or delete foreign temp dirs (#177).
  const runTmpRoot = await fsp.mkdtemp(path.join(baseTmpRoot, 'run-'));
  config.tmpRoot = runTmpRoot;
  const foreignTmpDirs = [];
  try {
    await runSuite(foreignTmpDirs);
  } finally {
    await removeTempRoot(runTmpRoot);
    for (const dir of foreignTmpDirs) await removeTempRoot(dir);
  }
}

async function runSuite(foreignTmpDirs) {
  await fsp.mkdir(EVIDENCE_DIR, { recursive: true });

  const server = createSandboxServer(config);
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const baseUrl = `http://127.0.0.1:${server.address().port}`;
  // Warm the browser binary once outside the timed cases so CI cold-start disk
  // I/O does not consume the fixed 30s verification budget of the first request.
  await warmChromium(config);

  const results = [];
  const examples = {};
  let measurements = null;
  let firstSuccessBody = null;
  let failures = 0;

  async function runCase(name, fn) {
    const started = Date.now();
    try {
      const info = (await fn()) || {};
      const duration = Date.now() - started;
      results.push({ name, ok: true, duration_ms: duration, ...info });
      console.log(`PASS ${name} (${duration}ms)${info.summary ? ` :: ${info.summary}` : ''}`);
    } catch (err) {
      failures += 1;
      const duration = Date.now() - started;
      results.push({ name, ok: false, duration_ms: duration, error: err.message });
      console.log(`FAIL ${name}: ${err.message}`);
    }
  }

  try {
    await runCase('healthz', async () => {
      const res = await fetch(`${baseUrl}/healthz`);
      const body = await res.json();
      assert(res.status === 200, `expected 200, got ${res.status}`);
      assert(body.status === 'ok' && body.runtime === 'node' && body.chromium === 'ok', 'unexpected healthz body', body);
      assertKeys(body, ['chromium', 'runtime', 'status'], 'healthz');
      assertNoPathLeak(body, 'healthz');
      return { http_status: res.status, body, summary: JSON.stringify(body) };
    });

    await runCase('offline_cache_fixture_pins', async () => {
      // Version-drift regression (issue #170): the offline cache only holds the
      // exact versions pinned in fixtures/warm/<profile-id>. Any loose specifier
      // in a warm fixture or in lockless test requests can resolve to an
      // uncached tarball.
      const sections = ['dependencies', 'devDependencies'];
      const sortedEntries = (value) => JSON.stringify(Object.entries(value || {}).sort());
      let totalPins = 0;
      for (const profile of VITE_PROFILES) {
        const fixture = WARM_FIXTURES.get(profile.id);
        assert(fixture, `missing warm fixture for ${profile.id}`);
        const pinned = {};
        for (const section of sections) {
          const entries = fixture.pkg[section];
          assert(entries && typeof entries === 'object', `${profile.id} warm package.json missing ${section}`);
          for (const [name, spec] of Object.entries(entries)) {
            assert(EXACT_SEMVER.test(spec), `${profile.id} warm fixture ${name} must pin an exact version, got "${spec}"`);
            assert(!(name in pinned), `${profile.id} warm fixture lists ${name} more than once`);
            pinned[name] = spec;
          }
        }
        const listed = Object.keys(pinned).sort();
        const expected = Object.keys(profile.offline_cache).sort();
        assert(JSON.stringify(listed) === JSON.stringify(expected), `warm fixture deps must equal ${profile.id} offline_cache`, { listed, expected });
        for (const name of expected) {
          assert(pinned[name] === profile.offline_cache[name], `${profile.id} fixture pin mismatch for ${name}`, { fixture: pinned[name], profile: profile.offline_cache[name] });
        }
        const lockRoot = fixture.lock.packages?.[''] || {};
        for (const section of sections) {
          const pkgSection = fixture.pkg[section] || {};
          assert(
            sortedEntries(lockRoot[section]) === sortedEntries(pkgSection),
            `${profile.id} package-lock.json ${section} out of sync with package.json`,
          );
          for (const [name, version] of Object.entries(pkgSection)) {
            const locked = fixture.lock.packages?.[`node_modules/${name}`];
            assert(locked && locked.version === version, `${profile.id} warm lockfile missing node_modules/${name}@${version}`, locked);
          }
        }
        totalPins += listed.length;
      }
      const reactFixture = WARM_FIXTURES.get(DEFAULT_PROFILE_ID);
      assert(
        JSON.stringify(Object.keys(reactFixture.pinned).sort()) === JSON.stringify([...ALLOWED_DEPENDENCIES].sort()),
        'ALLOWED_DEPENDENCIES must equal the default profile fixture',
      );

      // Starter fixture installs use its lockfile; every resolved version must
      // already be in the default profile warm lockfile (hence cached).
      const starterLock = JSON.parse(fs.readFileSync(path.join(STARTER_FIXTURE_DIR, 'package-lock.json'), 'utf8'));
      const warmVersions = new Map();
      for (const [key, entry] of Object.entries(reactFixture.lock.packages || {})) {
        if (!key || !entry?.version) continue;
        warmVersions.set(key.replace(/^node_modules\//, ''), entry.version);
      }
      const uncovered = [];
      for (const [key, entry] of Object.entries(starterLock.packages || {})) {
        if (!key || !entry?.version) continue;
        const name = key.replace(/^node_modules\//, '');
        if (warmVersions.get(name) !== entry.version) {
          uncovered.push(`${name}@${entry.version} (warm: ${warmVersions.get(name) ?? 'missing'})`);
        }
      }
      assert(uncovered.length === 0, 'starter lockfile versions are not covered by fixtures/warm/l1-react-vite-ts/package-lock.json', uncovered);

      const whitelistPkg = JSON.parse(makeWhitelistRequest().files['package.json']);
      for (const section of sections) {
        assert(
          sortedEntries(whitelistPkg[section]) === sortedEntries(reactFixture.pkg[section]),
          `makeWhitelistRequest ${section} must equal the React warm fixture pins`,
        );
      }
      const noLockPkg = JSON.parse(pinRequestToWarmFixture(makeSuccessRequest()).files['package.json']);
      for (const section of sections) {
        for (const [name, spec] of Object.entries(noLockPkg[section] || {})) {
          assert(spec === WARM_PINNED_VERSIONS[name], `no-lock starter request ${name} not pinned to warm fixture`, { spec, pinned: WARM_PINNED_VERSIONS[name] });
        }
      }
      return { summary: `${totalPins} exact warm pins across ${VITE_PROFILES.length} profile fixtures match offline_cache + starter lockfile` };
    });

    await runCase('profile_loads_and_rejects_invalid_mutations', async () => {
      const loaded = loadProfile();
      assert(loaded.id === PROFILE.id, 'profile id mismatch');
      const allowed = loaded.deps.allow.map((dep) => dep.name).sort();
      const pins = Object.keys(loaded.offline_cache).sort();
      assert(JSON.stringify(allowed) === JSON.stringify(pins), 'profile allow and offline_cache must match', { allowed, pins });
      assert(
        JSON.stringify(allowed) === JSON.stringify([...ALLOWED_DEPENDENCIES].sort()),
        'ALLOWED_DEPENDENCIES must derive from profile deps.allow',
      );
      for (const dep of loaded.deps.allow) {
        const pinned = loaded.offline_cache[dep.name];
        assert(specifierCovers(dep.range, pinned), `profile range ${dep.name} does not cover ${pinned}`);
        if (dep.starter) {
          assert(specifierCovers(dep.starter.range, pinned), `starter range ${dep.name} does not cover ${pinned}`);
        }
      }
      const invalidCases = [
        [(p) => { p.unexpected = true; }, 'unknown field'],
        [(p) => { delete p.offline_cache.react; }, 'missing pinned version for react'],
        [(p) => { p.offline_cache['extra-pkg'] = '1.0.0'; }, 'not in deps.allow'],
        [(p) => { p.deps.allow[0].range = '^18.0.0'; }, 'does not cover cached version'],
        [(p) => { p.deps.allow[0].starter.range = '^18.0.0'; }, 'does not cover cached version'],
        [(p) => { p.offline_cache.react = '19.x'; }, 'exact X.Y.Z'],
        [(p) => { p.deps.allow[0].range = 'npm:react@19.3.1'; }, 'supported semver range'],
        [(p) => { p.deps.allow[0].range = '^19.3.1-beta.1'; }, 'prerelease_not_supported'],
        [(p) => { p.tier = 'L9'; }, 'profile.tier'],
        [(p) => { p.limits.max_files = 0; }, 'positive integer'],
        [(p) => { p.security.network = 'egress'; }, 'profile.security.network'],
        [(p) => { p.acceptance.static.path_rules = true; }, 'unknown field'],
        [(p) => { p.acceptance.playwright.fail_on_console_errors = 'yes'; }, 'must be a boolean'],
        [(p) => { p.build.scripts.build = 'echo hi'; }, 'scripts.build'],
      ];
      for (const [mutate, fragment] of invalidCases) {
        const candidate = JSON.parse(JSON.stringify(loaded));
        mutate(candidate);
        let caught = null;
        try {
          validateProfile(candidate);
        } catch (err) {
          caught = err;
        }
        assert(caught, `profile mutation should be rejected (${fragment})`);
        assert(String(caught.message).includes(fragment), `profile error missing "${fragment}": ${caught.message}`);
      }
      for (const spec of ['19.3.1', '^19.3.1', '^19.0.0', '~19.3.1', '>=19.0.0', '<=19.3.1', '>19.0.0', '<20.0.0', '19.x', '19.3.x', '*']) {
        assert(specifierCovers(spec, '19.3.1'), `expected ${spec} to cover 19.3.1`);
      }
      for (const spec of ['18.2.0', '^18.2.0', '~19.2.0', '>=19.4.0', '>19.3.1', '19.2.x']) {
        assert(!specifierCovers(spec, '19.3.1'), `expected ${spec} NOT to cover 19.3.1`);
      }
      const prerelease = evaluateSpecifier('^19.3.1-beta.1', '19.3.1');
      assert(!prerelease.ok && prerelease.reason === 'prerelease_not_supported', 'prerelease must be rejected clearly', prerelease);
      return {
        summary: `${allowed.length} profile deps valid; ${invalidCases.length} malformed mutations rejected; semver subset checked`,
      };
    });

    await runCase('profile_vue_loads_and_validates', async () => {
      const vue = getProfile('l1-vue-vite-ts');
      assert(vue.id === 'l1-vue-vite-ts' && vue.tier === 'L1' && vue.status === 'implemented', 'unexpected Vue profile metadata', vue);
      assert(vue.runtime === 'static' && vue.entry === 'index.html', 'unexpected Vue runtime/entry', vue);
      assert(vue.build.kind === 'vite' && vue.build.command === 'vue-tsc -b && vite build', 'unexpected Vue build command', vue.build);
      assert(vue.build.scripts.build === vue.build.command, 'Vue scripts.build must equal command');
      assert(vue.build.command !== PROFILE.build.command, 'Vue and React build commands must differ');
      const allowed = vue.deps.allow.map((dep) => dep.name).sort();
      const pins = Object.keys(vue.offline_cache).sort();
      assert(JSON.stringify(allowed) === JSON.stringify(pins), 'Vue deps.allow and offline_cache must match', { allowed, pins });
      for (const name of ['vue', '@vitejs/plugin-vue', 'vue-tsc', 'typescript', 'vite', '@types/node']) {
        assert(allowed.includes(name), `Vue profile missing ${name}`);
      }
      for (const name of ['react', 'react-dom', '@vitejs/plugin-react', '@types/react', '@types/react-dom']) {
        assert(!allowed.includes(name), `Vue profile must not allow ${name}`);
      }
      for (const dep of vue.deps.allow) {
        const pinned = vue.offline_cache[dep.name];
        assert(specifierCovers(dep.range, pinned), `Vue range ${dep.name} does not cover ${pinned}`);
        if (dep.starter) {
          assert(specifierCovers(dep.starter.range, pinned), `Vue starter range ${dep.name} does not cover ${pinned}`);
        }
      }
      validateProfile(vue);
      return {
        summary: `${allowed.length} Vue deps locked; build="${vue.build.command}" vs React="${PROFILE.build.command}"`,
      };
    });

    await runCase('profile_matches_warm_and_starter_fixtures', async () => {
      const sortedEntries = (value) => JSON.stringify(Object.entries(value || {}).sort());
      for (const profile of VITE_PROFILES) {
        const fixture = WARM_FIXTURES.get(profile.id);
        const warmPins = { ...(fixture.pkg.dependencies || {}), ...(fixture.pkg.devDependencies || {}) };
        assert(
          sortedEntries(warmPins) === sortedEntries(profile.offline_cache),
          `${profile.id} warm fixture pins must equal profile offline_cache`,
        );
      }
      const starterPkg = JSON.parse(fs.readFileSync(path.join(STARTER_FIXTURE_DIR, 'package.json'), 'utf8'));
      assert(
        JSON.stringify(starterPkg.scripts) === JSON.stringify(PROFILE.build.scripts),
        'fixtures/starter/package.json scripts must equal profile build.scripts',
      );
      const expectedStarter = {};
      for (const dep of PROFILE.deps.allow) {
        if (dep.starter) expectedStarter[dep.name] = dep.starter.range;
      }
      const starterRanges = { ...(starterPkg.dependencies || {}), ...(starterPkg.devDependencies || {}) };
      assert(
        sortedEntries(starterRanges) === sortedEntries(expectedStarter),
        'fixtures/starter/package.json ranges must equal profile starter ranges',
        { starterRanges, expectedStarter },
      );
      return { summary: `${VITE_PROFILES.length} warm fixtures match profile offline_cache; React starter fixture matches ranges/scripts` };
    });

    await runCase('profile_l0_static_loads_and_validates', async () => {
      const l0 = getProfile('l0-static');
      const l1 = getProfile(DEFAULT_PROFILE_ID);
      assert(PROFILES.size >= 3, 'expected l0, l1 React and l1 Vue profiles loaded', [...PROFILES.keys()]);
      assert(DEFAULT_PROFILE_ID === 'l1-react-vite-ts', 'default profile must stay L1', DEFAULT_PROFILE_ID);
      assert(PROFILE.id === l1.id && PROFILE.build.kind === 'vite', 'L1 default profile must stay vite');
      assert(l0.id === 'l0-static' && l0.tier === 'L0' && l0.status === 'implemented', 'unexpected L0 metadata', l0);
      assert(l0.runtime === 'static' && l0.entry === 'index.html', 'unexpected L0 runtime/entry', l0);
      assert(l0.build.kind === 'static', 'L0 build.kind must be static');
      assert(!('command' in l0.build) && !('scripts' in l0.build), 'L0 build must not have command/scripts', l0.build);
      assert(Array.isArray(l0.deps.allow) && l0.deps.allow.length === 0, 'L0 deps.allow must be empty', l0.deps);
      assert(Object.keys(l0.offline_cache).length === 0, 'L0 offline_cache must be empty');
      assert(l0.acceptance.static.required_files.length === 1 && l0.acceptance.static.required_files[0] === 'index.html', 'L0 required_files mismatch', l0.acceptance.static);
      assert(l0.acceptance.static.sdk_script_in_index === false, 'L0 sdk_script_in_index must be false');
      assert(l0.acceptance.static.atomsdb_calls_required === false, 'L0 atomsdb_calls_required must be false');
      assert(l0.build.required_output.includes('dist/index.html'), 'L0 required_output must include dist/index.html');
      const l2 = getProfile('l2-pwa');
      assert(l2.tier === 'L2' && l2.status === 'implemented' && l2.build.kind === 'static' && l2.pwa.manifest === 'manifest.webmanifest' && l2.pwa.service_worker === 'sw.js', 'unexpected L2 PWA profile', l2);
      const badPwa = { ...l2, pwa: { ...l2.pwa, theme_color: 'black' } };
      let badPwaCaught = null;
      try { validateProfile(badPwa); } catch (err) { badPwaCaught = err; }
      assert(badPwaCaught && String(badPwaCaught.message).includes('#RRGGBB'), 'bad PWA color should be rejected', badPwaCaught && badPwaCaught.message);
      const l0Cases = [
        [(p) => { p.build.kind = 'wasm'; }, 'profile.build.kind'],
        [(p) => { p.build.command = 'echo hi'; }, 'unknown field'],
        [(p) => { p.deps.allow.push({ name: 'react', range: '^19.3.1' }); }, 'empty for static'],
        [(p) => { p.offline_cache.react = '19.3.1'; }, 'empty for static'],
        [(p) => { p.acceptance.static.required_files = ['index.html', 'package.json']; }, 'must not include package.json'],
        [(p) => { p.build.required_output = ['dist/app.html']; }, 'must include dist/index.html'],
      ];
      for (const [mutate, fragment] of l0Cases) {
        const candidate = JSON.parse(JSON.stringify(l0));
        mutate(candidate);
        let caught = null;
        try {
          validateProfile(candidate);
        } catch (err) {
          caught = err;
        }
        assert(caught, `L0 profile mutation should be rejected (${fragment})`);
        assert(String(caught.message).includes(fragment), `L0 error missing "${fragment}": ${caught.message}`);
      }
      return {
        summary: `${PROFILES.size} profiles loaded (${[...PROFILES.keys()].join(', ')}); L0 static schema + ${l0Cases.length} invalid mutations rejected`,
      };
    });

    await runCase('l0_static_todo_builds_without_npm_and_verifies', async () => {
      const request = makeL0Request();
      const res = await postJson(baseUrl, { request });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assertEnvelope(body);
      assert(body.status === 'passed', `expected status passed, got ${body.status}`, { error: body.error, build: body.build?.error, verify: body.verify });
      assert(body.build.status === 'passed' && body.build.error === null, 'build should pass with no error', body.build);
      assert(body.build.log.includes('static build'), 'L0 log should describe static build', body.build.log);
      assert(!/\bnpm\b/i.test(body.build.log) && !/vite/i.test(body.build.log), 'L0 build log must not contain npm/vite output', body.build.log);
      assertDist(body.dist);
      const paths = body.dist.files.map((f) => f.path).sort();
      assert(JSON.stringify(paths) === JSON.stringify(['app.js', 'assets/logo.png', 'index.html', 'styles.css']), 'unexpected L0 dist paths', paths);
      const png = body.dist.files.find((f) => f.path === 'assets/logo.png');
      assert(png && png.encoding === 'base64' && png.content === TINY_PNG_B64, 'L0 asset missing/mismatch', png);
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0, 'console_errors not empty', body.verify.console_errors);
      assert(body.verify.page_errors.length === 0, 'page_errors not empty', body.verify.page_errors);
      assert(body.verify.failed_requests.length === 0, 'failed_requests not empty', body.verify.failed_requests);
      assert(body.verify.dom.title === '待办清单', `unexpected title "${body.verify.dom.title}"`);
      assert(body.verify.dom.text_excerpt.includes('添加') && body.verify.dom.text_excerpt.includes('暂无待办'), `unexpected text_excerpt "${body.verify.dom.text_excerpt}"`);
      assert(body.error === null, 'top-level error must be null');
      assertNoPathLeak(body, 'L0 todo response');
      examples.l0_static_response = truncateExample(body);
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        summary: `status=${body.status} log="${body.build.log.trim()}" dist=${paths.join(',')} dom="${body.verify.dom.text_excerpt.slice(0, 40)}"`,
      };
    });

    await runCase('l0_static_sdk_js_todo_verifies_offline', async () => {
      const request = makeL0SdkRequest();
      const res = await postJson(baseUrl, { request });
      const body = res.body;
      assert(res.httpStatus === 200 && body.status === 'passed', 'L0 SDK todo should pass', body?.build?.error || body?.error || body?.verify);
      assert(!body.dist.files.some((f) => f.path === 'sdk.js'), 'sdk.js stub must not be written into dist');
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0 && body.verify.page_errors.length === 0 && body.verify.failed_requests.length === 0, 'L0 SDK verify errors', body.verify);
      assert(body.verify.dom.text_excerpt.includes('SDK 待办'), `unexpected SDK todo DOM "${body.verify.dom.text_excerpt}"`);
      return { http_status: res.httpStatus, summary: `status=${body.status} /sdk.js stub contract verified; dom="${body.verify.dom.text_excerpt.slice(0, 50)}"` };
    });

    await runCase('l0_static_missing_index_html_chinese_error', async () => {
      const request = makeL0Request();
      delete request.files['index.html'];
      const res = await postJson(baseUrl, { request });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: request.request_id });
      const msg = res.body.error.message;
      assert(msg.includes('index.html') && msg.includes('根目录') && msg.includes('相对路径'), 'missing index message not actionable Chinese', msg);
      assert(Array.isArray(res.body.error.details?.missing) && res.body.error.details.missing.includes('index.html'), 'missing detail not reported', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: msg };
    });

    await runCase('l0_static_rejects_package_json_and_backend_files', async () => {
      const cases = [
        [() => ({ 'package.json': '{}' }), 'package.json'],
        [() => ({ 'server.py': 'from fastapi import FastAPI\napp = FastAPI()\n' }), 'server.py'],
        [() => ({ 'requirements.txt': 'fastapi==0.1\n' }), 'requirements.txt'],
        [() => ({ 'app.js': "const express = require('express')\nconst app = express()\n" }), 'express'],
        [() => ({ 'src/App.tsx': 'export default function App() { return null }\n' }), 'src/App.tsx'],
      ];
      for (const [extra, label] of cases) {
        const request = makeL0Request({ request_id: `bvr_test_l0_reject_${label.replace(/[^a-z0-9]/gi, '_')}` });
        Object.assign(request.files, extra());
        const res = await postJson(baseUrl, { request });
        assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: request.request_id });
        const msg = res.body.error.message;
        assert(msg.includes('L0') && msg.includes('不支持'), `L0 rejection message must be Chinese (${label})`, msg);
        assert(msg.includes(label) || /npm|依赖|后端|服务端/.test(msg), `L0 rejection message must name issue (${label})`, msg);
        assert(res.body.build === undefined && res.body.status === undefined, 'rejection must not attempt a build');
      }
      return { summary: `${cases.length} L0-incompatible files rejected as 422 dependency_not_allowed with Chinese guidance` };
    });

    await runCase('l0_static_path_and_asset_path_chinese_errors', async () => {
      const fileCases = [
        ['../evil.js', '路径穿越'],
        ['/etc/passwd.js', '绝对路径'],
        ['node_modules/pkg/index.js', 'node_modules'],
        ['.hidden.js', '隐藏'],
        ['dist/index.html', 'dist'],
      ];
      for (const [badPath, fragment] of fileCases) {
        const request = makeL0Request({ request_id: `bvr_test_l0_path_${fragment}` });
        request.files[badPath] = 'x';
        const res = await postJson(baseUrl, { request });
        assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: request.request_id });
        const msg = res.body.error.message;
        assert(msg.includes('文件路径不合法') && msg.includes(fragment), `L0 file path message missing Chinese fragment (${fragment})`, msg);
        assert(res.body.error.details?.path === badPath, 'path detail missing', res.body.error);
      }
      const assetCases = [
        ['public/assets/../../evil.png', '路径穿越'],
        ['public/evil.png', 'public/assets'],
      ];
      for (const [badPath, fragment] of assetCases) {
        const request = makeL0Request({ request_id: `bvr_test_l0_asset_path_${fragment}` });
        request.assets = [{ path: badPath, asset_id: 'as_bad', mime: 'image/png', content_base64: TINY_PNG_B64 }];
        const res = await postJson(baseUrl, { request });
        assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: request.request_id });
        const msg = res.body.error.message;
        assert(msg.includes('素材路径不合法') && msg.includes(fragment), `L0 asset path message missing Chinese fragment (${fragment})`, msg);
      }
      return { summary: `${fileCases.length} file paths + ${assetCases.length} asset paths rejected with Chinese path_invalid guidance` };
    });

    await runCase('l0_static_limits_chinese_errors', async () => {
      let request = makeL0Request({ request_id: 'bvr_test_l0_max_files', limits: { max_files: 2 } });
      let res = await postJson(baseUrl, { request });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: request.request_id });
      assert(res.body.error.message.includes('文件数量超过上限') && res.body.error.message.includes('上限 2'), 'max_files Chinese message', res.body.error.message);

      request = makeL0Request({ request_id: 'bvr_test_l0_max_source', limits: { max_source_bytes: 10 } });
      res = await postJson(baseUrl, { request });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: request.request_id });
      assert(res.body.error.message.includes('源码总大小超过上限'), 'max_source_bytes Chinese message', res.body.error.message);

      request = makeL0Request({ request_id: 'bvr_test_l0_max_assets' });
      request.assets = Array.from({ length: 31 }, (_, i) => ({
        path: `public/assets/a${i}.png`,
        asset_id: `as_l0_${i}`,
        mime: 'image/png',
        content_base64: TINY_PNG_B64,
      }));
      res = await postJson(baseUrl, { request });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: request.request_id });
      assert(res.body.error.message.includes('素材数量超过上限'), 'max_assets Chinese message', res.body.error.message);

      request = makeL0Request({ request_id: 'bvr_test_l0_dist_files', limits: { max_dist_files: 2 } });
      res = await postJson(baseUrl, { request });
      let body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed', 'dist files limit should be 200 failed', body?.build?.error || body?.error);
      assert(body.build.error?.code === 'limits_exceeded', 'expected limits_exceeded', body.build.error);
      assert(body.build.error.details?.field === 'max_dist_files' && body.build.error.details?.stage === 'dist', 'dist files details missing', body.build.error);
      assert(body.build.error.message.includes('产物文件数') && body.build.error.message.includes('超过上限'), 'dist files Chinese message', body.build.error.message);
      assert(body.dist === null && body.verify === null && body.error === null, 'dist limit must leave dist/verify/error null');

      request = makeL0Request({ request_id: 'bvr_test_l0_dist_bytes', limits: { max_dist_bytes: 100 } });
      res = await postJson(baseUrl, { request });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed', 'dist bytes limit should be 200 failed');
      assert(body.build.error?.code === 'limits_exceeded' && body.build.error.details?.field === 'max_dist_bytes', 'dist bytes details missing', body.build.error);
      assert(body.build.error.message.includes('产物总大小'), 'dist bytes Chinese message', body.build.error.message);
      return { summary: 'L0 Chinese limit errors verified for max_files/max_source_bytes/max_assets/dist files/dist bytes' };
    });

    await runCase('l0_static_verify_failures_chinese', async () => {
      let request = makeL0Request({ request_id: 'bvr_test_l0_verify_console' });
      request.files['app.js'] = `${request.files['app.js']}\nconsole.error('l0 boom')\n`;
      let res = await postJson(baseUrl, { request });
      let body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.build.status === 'passed', 'console error should fail verify after build pass', body?.build?.error || body?.error);
      assert(body.error?.code === 'verify_failed' && body.error.message.includes('console') && body.error.message.includes('修复'), 'console verify Chinese message', body.error);
      assert(body.verify.console_errors.length > 0, 'console_errors missing', body.verify);

      request = makeL0Request({ request_id: 'bvr_test_l0_verify_missing' });
      request.files['index.html'] = request.files['index.html'].replace('</head>', '<link rel="stylesheet" href="./missing.css" />\n</head>');
      res = await postJson(baseUrl, { request });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed', 'missing asset should fail verify', body?.build?.error || body?.error);
      assert(body.error?.code === 'verify_failed' && body.error.message.includes('资源请求失败') && body.error.message.includes('相对路径'), 'missing asset Chinese message', body.error);
      assert(body.verify.failed_requests.some((f) => f.url === '/missing.css' && f.failure === 'HTTP 404'), 'missing asset request missing', body.verify.failed_requests);

      request = makeL0Request({ request_id: 'bvr_test_l0_verify_pageerror' });
      request.files['app.js'] = "throw new Error('l0 page error')\n";
      res = await postJson(baseUrl, { request });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.error?.code === 'verify_failed', 'page error should fail verify', body?.build?.error || body?.error);
      assert(body.error.message.includes('运行时报错'), 'page error Chinese message', body.error);

      request = makeL0Request({ request_id: 'bvr_test_l0_verify_empty_dom' });
      request.files['index.html'] = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title></title></head><body></body></html>';
      request.files['app.js'] = '/* no visible DOM */\n';
      res = await postJson(baseUrl, { request });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.build.status === 'passed', 'empty DOM should fail L0 verify', body?.build?.error || body?.error);
      assert(body.error?.code === 'verify_failed' && body.error.message.includes('标题或正文为空'), 'empty DOM Chinese message', body.error);
      assert(body.verify.dom.title === '' && body.verify.dom.text_excerpt === '', 'empty DOM summary unexpected', body.verify.dom);
      return { summary: 'L0 console/page/request/empty-DOM verify failures return actionable Chinese verify_failed messages' };
    });

    await runCase('l2_pwa_builds_icons_and_verifies_manifest_sw_offline', async () => {
      const res = await postJson(baseUrl, { request: makePwaRequest() });
      const body = res.body;
      assert(res.httpStatus === 200 && body.status === 'passed', `expected passed, got ${res.httpStatus}/${body.status}`, { error: body.error, build: body.build?.error, verify: body.verify });
      assertEnvelope(body);
      assert(body.build.log.includes('static build') && !/\bnpm\b/i.test(body.build.log) && !/vite/i.test(body.build.log), 'L2 PWA build should use static path without npm/vite', body.build.log);
      const paths = body.dist.files.map((file) => file.path);
      for (const required of ['index.html', 'app.js', 'styles.css', 'manifest.webmanifest', 'sw.js']) assert(paths.includes(required), `L2 PWA dist missing ${required}`, paths);
      for (const icon of getProfile('l2-pwa').pwa.icons) {
        const file = body.dist.files.find((entry) => entry.path === icon.src);
        const png = file && file.encoding === 'base64' && Buffer.from(file.content, 'base64').subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
        assert(png, `generated icon missing or invalid PNG: ${icon.src}`, paths);
      }
      assertVerify(body.verify, { expectPwa: true });
      const pwa = body.verify.pwa;
      assert(pwa && pwa.ok === true, 'verify.pwa should report ok', pwa);
      for (const key of ['secure_context', 'manifest_linked', 'manifest_ok', 'icons_ok', 'service_worker_registered', 'offline_shell_ok']) assert(pwa[key] === true, `verify.pwa.${key} should be true`, pwa);
      assert(body.verify.console_errors.length === 0 && body.verify.page_errors.length === 0 && body.verify.failed_requests.length === 0 && body.error === null, 'L2 PWA verify errors', body.verify);
      return { summary: `status=${body.status} dist=${body.dist.file_count}f sw=${pwa.service_worker_registered} offline_shell=${pwa.offline_shell_ok}` };
    });

    await runCase('l2_pwa_verify_rejects_bad_manifest_sw_and_offline_shell', async () => {
      const badManifest = makePwaRequest({ request_id: 'bvr_test_pwa_bad_manifest' });
      const manifest = JSON.parse(badManifest.files['manifest.webmanifest']);
      manifest.theme_color = '#000000';
      badManifest.files['manifest.webmanifest'] = JSON.stringify(manifest);
      let res = await postJson(baseUrl, { request: badManifest });
      let body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.build.status === 'passed', 'bad manifest should fail verify', body?.build?.error || body?.error);
      assert(body.error?.code === 'verify_failed' && body.error.message.includes('PWA') && body.verify.pwa?.manifest_ok === false && body.verify.pwa.ok === false, 'bad manifest PWA report mismatch', body);
      const badSw = makePwaRequest({ request_id: 'bvr_test_pwa_no_sw_register' });
      badSw.files['app.js'] = badSw.files['app.js'].replace("register('./sw.js')", "register('./missing-sw.js')");
      res = await postJson(baseUrl, { request: badSw });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.build.status === 'passed', 'missing SW registration should fail verify after build pass', body?.build?.error || body?.error);
      assert(body.error?.code === 'verify_failed' && body.error.message.includes('PWA'), 'missing SW registration verify error', body.error);
      assert(body.verify.pwa?.ok === false && body.verify.pwa?.service_worker_registered === false, 'missing SW registration report mismatch', body.verify.pwa);
      assert(body.verify.page_errors.length === 0, 'missing SW path must not produce a JS syntax page error', body.verify.page_errors);
      assert(Array.isArray(body.verify.pwa?.errors) && body.verify.pwa.errors.some((item) => /service worker not registered/i.test(String(item))), 'missing SW registration detail missing', body.verify.pwa?.errors);
      const noOffline = makePwaRequest({ request_id: 'bvr_test_pwa_no_offline_shell' });
      noOffline.files['sw.js'] = "self.addEventListener('install', () => { self.skipWaiting() })\nself.addEventListener('activate', (event) => { event.waitUntil(self.clients.claim()) })\n";
      res = await postJson(baseUrl, { request: noOffline });
      body = res.body;
      assert(res.httpStatus === 200 && body.status === 'failed' && body.error?.code === 'verify_failed', 'SW without offline shell should fail verify', body?.build?.error || body?.error);
      assert(body.verify.pwa?.ok === false && body.verify.pwa.offline_shell_ok === false, 'offline shell failure not reported', body.verify.pwa);
      return { summary: 'manifest fields, SW registration and offline shell failures reported as verify_failed with PWA details' };
    });

    await runCase('profile_id_request_validation', async () => {
      const unknown = makeL0Request({ request_id: 'bvr_test_unknown_profile' });
      unknown.profile_id = 'nope';
      let res = await postJson(baseUrl, { request: unknown });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: unknown.request_id });
      assert(
        res.body.error.message.includes('unknown profile_id')
          && res.body.error.message.includes('l0-static')
          && res.body.error.message.includes('l1-react-vite-ts')
          && res.body.error.message.includes('l1-vue-vite-ts'),
        'unknown profile message',
        res.body.error,
      );
      assert(res.body.error.details?.supported?.includes('l0-static') && res.body.error.details?.supported?.includes('l1-vue-vite-ts'), 'supported profile list missing', res.body.error);

      const badType = makeL0Request({ request_id: 'bvr_test_bad_profile_type' });
      badType.profile_id = 123;
      res = await postJson(baseUrl, { request: badType });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: badType.request_id });
      assert(res.body.error.message.includes('profile_id'), 'profile type message', res.body.error);
      return { summary: 'unknown/typed profile_id rejected as 400 bad_request with supported profile list' };
    });

    await runCase('success_offline_build_and_verify', async () => {
      const request = makeSuccessRequest();
      const tempBefore = new Set(listTempDirs(config.tmpRoot));
      const res = await postJson(baseUrl, { request });
      const body = res.body;
      assert(
        listTempDirs(config.tmpRoot).every((name) => tempBefore.has(name)),
        'per-request temp dir not cleaned after success',
        listTempDirs(config.tmpRoot),
      );
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assertEnvelope(body);
      assert(body.request_id === request.request_id, 'request_id mismatch');
      assert(body.version_id === request.version_id, 'version_id mismatch');
      assert(body.build_id === request.build_id, 'build_id mismatch');
      assert(body.status === 'passed', `expected status passed, got ${body.status}`, { error: body.error, build: body.build?.error });
      assert(body.build.status === 'passed', `build.status=${body.build.status}`, body.build.error);
      assert(body.build.error === null, 'build.error must be null');
      assert(body.build.duration_ms > 0, 'build.duration_ms must be > 0');
      assert(body.build.log.includes('vite v'), 'build.log should include vite banner');
      assert(body.build.log.includes('built in'), 'build.log should include vite build summary');
      assert(body.build.log.includes('tsc -b && vite build'), 'build.log should include canonical build script');
      assertDist(body.dist);
      const indexFile = body.dist.files.find((f) => f.path === 'index.html');
      assert(indexFile && indexFile.encoding === 'utf8' && indexFile.content.includes('/assets/'), 'dist/index.html missing or not rewritten');
      const jsFile = body.dist.files.find((f) => f.path.endsWith('.js'));
      assert(jsFile && jsFile.encoding === 'utf8' && jsFile.content.length > 1000, 'dist js bundle missing');
      const assetFile = body.dist.files.find((f) => f.path === 'assets/hero.png');
      assert(assetFile, 'baked asset assets/hero.png missing from dist', body.dist.files.map((f) => f.path));
      assert(assetFile.encoding === 'base64' && assetFile.content === TINY_PNG_B64, 'baked asset content/encoding mismatch');
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0, 'console_errors not empty', body.verify.console_errors);
      assert(body.verify.page_errors.length === 0, 'page_errors not empty', body.verify.page_errors);
      assert(body.verify.failed_requests.length === 0, 'failed_requests not empty', body.verify.failed_requests);
      assert(body.verify.dom.title === 'Super Atoms Starter', `unexpected title "${body.verify.dom.title}"`);
      assert(body.verify.dom.text_excerpt.includes('Get started'), `unexpected text_excerpt "${body.verify.dom.text_excerpt}"`);
      const shot = body.verify.screenshot_png_base64;
      assert(typeof shot === 'string' && shot.startsWith('iVBORw0KGgo'), 'screenshot_png_base64 missing or not PNG');
      const shotBytes = Buffer.from(shot, 'base64').length;
      assert(shotBytes <= VERIFY_DEFAULTS.screenshot_max_bytes, `screenshot ${shotBytes} bytes exceeds limit`);
      assert(body.error === null, 'top-level error must be null');
      assertNoPathLeak(body, 'success response');
      firstSuccessBody = body;
      examples.success_response = truncateExample(body);
      const summary = summarizeSuccessBody(body);
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summary,
        screenshot_bytes: shotBytes,
        summary: `status=${body.status} build=${body.build.duration_ms}ms dist=${body.dist.file_count}f/${body.dist.total_bytes}B verify(dom="${body.verify.dom.title}",shot=${shotBytes}B)`,
      };
    });

    await runCase('verify_serves_sdk_js_stub_without_writing_dist', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_sdk_stub' });
      req.files['index.html'] = req.files['index.html'].replace(
        '</body>',
        '<script src="/sdk.js"></script>\n  </body>',
      );
      req.files['src/App.tsx'] = `import { useEffect, useState } from 'react'

export default function App() {
  const [state, setState] = useState('loading')
  useEffect(() => {
    async function run() {
      const db = (window as any).atomsdb
      await db.set('smoke:1', { n: 1 })
      const got = await db.get('smoke:1')
      const rows = await db.list('smoke:')
      const removed = await db.remove('smoke:1')
      setState(got && got.n === 1 && rows.length === 1 && removed ? 'sdk-stub-ok' : 'sdk-stub-bad')
    }
    run()
  }, [])
  return <main><h1>SDK Stub Check</h1><p>{state}</p></main>
}
`;
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assert(body.status === 'passed', `expected status passed, got ${body.status}`, { error: body.error, build: body.build?.error, verify: body.verify });
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0, 'console_errors not empty', body.verify.console_errors);
      assert(body.verify.page_errors.length === 0, 'page_errors not empty', body.verify.page_errors);
      assert(body.verify.failed_requests.length === 0, 'failed_requests not empty', body.verify.failed_requests);
      assert(body.verify.dom.text_excerpt.includes('sdk-stub-ok'), `sdk stub contract mismatch: "${body.verify.dom.text_excerpt}"`);
      assert(!body.dist.files.some((f) => f.path === 'sdk.js'), 'sdk.js stub must not be written into dist', body.dist.files.map((f) => f.path));
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} sdk.js stub served at verify time; dist has no sdk.js; dom="${body.verify.dom.text_excerpt.slice(0, 40)}"`,
      };
    });

    await runCase('success_repeat_idempotent', async () => {
      const request = makeSuccessRequest();
      const res = await postJson(baseUrl, { request });
      const body = res.body;
      assert(res.httpStatus === 200 && body.status === 'passed', `repeat failed: ${res.httpStatus}/${body?.status}`);
      assertEnvelope(body);
      const firstDist = firstSuccessBody.dist;
      assert(body.dist.file_count === firstDist.file_count, 'repeat dist.file_count differs');
      assert(body.dist.total_bytes === firstDist.total_bytes, 'repeat dist.total_bytes differs');
      const firstPaths = firstDist.files.map((f) => f.path).sort();
      const repeatPaths = body.dist.files.map((f) => f.path).sort();
      assert(JSON.stringify(firstPaths) === JSON.stringify(repeatPaths), 'repeat dist paths differ', { firstPaths, repeatPaths });
      assertNoPathLeak(body, 'repeat response');
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        summary: `status=${body.status} dist=${body.dist.file_count}f/${body.dist.total_bytes}B (paths+bytes identical to first run)`,
      };
    });

    await runCase('success_without_lockfile_and_no_screenshot', async () => {
      const req = pinRequestToWarmFixture(makeSuccessRequest({ request_id: 'bvr_test_no_lock' }));
      delete req.files['package-lock.json'];
      req.options = { capture_screenshot: false };
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200 && body.status === 'passed', `no-lock build failed: ${res.httpStatus}/${body?.status}`, body?.build?.error || body?.error);
      assertVerify(body.verify);
      assert(body.verify.screenshot_png_base64 === null, 'screenshot must be null when capture_screenshot=false');
      return { http_status: res.httpStatus, summary: `status=${body.status} dist=${body.dist.file_count}f screenshot=null` };
    });

    await runCase('success_all_whitelist_deps_offline', async () => {
      const req = makeWhitelistRequest();
      for (const dep of ALLOWED_DEPENDENCIES) {
        assert(req.files['package.json'].includes(`"${dep}"`), `warm request missing whitelist dep ${dep}`);
      }
      assert(!('package-lock.json' in req.files), 'warm request should not include a lockfile');
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assert(body.status === 'passed', `all-whitelist build failed: ${body.build?.error || body.error}`, body.build?.log?.slice(-800));
      assertDist(body.dist);
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0 && body.verify.page_errors.length === 0 && body.verify.failed_requests.length === 0, 'verify errors', body.verify);
      assert(body.verify.dom.text_excerpt.includes('all whitelist deps'), `unexpected excerpt "${body.verify.dom.text_excerpt}"`);
      assertNoPathLeak(body, 'all-whitelist response');
      return { http_status: res.httpStatus, summary: `status=${body.status} all ${ALLOWED_DEPENDENCIES.length} whitelisted deps installed offline; dist=${body.dist.file_count}f` };
    });

    await runCase('vue_profile_todo_builds_offline_and_verifies', async () => {
      const request = makeVueRequest();
      const res = await postJson(baseUrl, { request });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assertEnvelope(body);
      assert(body.status === 'passed', `Vue todo build failed: ${body.build?.error || body.error}`, body.build?.log?.slice(-1200));
      assert(body.build.status === 'passed' && body.build.error === null, 'Vue build should pass with no error', body.build);
      assert(body.build.log.includes('vue-tsc -b && vite build'), 'Vue build log must include canonical Vue build script', body.build.log.slice(-800));
      assert(body.build.log.includes('vite v'), 'Vue build log must include vite banner');
      assertDist(body.dist);
      const indexFile = body.dist.files.find((f) => f.path === 'index.html');
      assert(indexFile && indexFile.encoding === 'utf8' && indexFile.content.includes('/assets/'), 'Vue dist/index.html missing rewritten assets');
      assert(body.dist.files.some((f) => f.path.endsWith('.js')), 'Vue dist js bundle missing');
      assertVerify(body.verify);
      assert(body.verify.console_errors.length === 0, 'Vue console errors', body.verify.console_errors);
      assert(body.verify.page_errors.length === 0, 'Vue page errors', body.verify.page_errors);
      assert(body.verify.failed_requests.length === 0, 'Vue failed requests', body.verify.failed_requests);
      assert(body.verify.dom.title === 'Vue 任务清单', `unexpected Vue title "${body.verify.dom.title}"`);
      assert(body.verify.dom.text_excerpt.includes('Vue 任务清单'), `unexpected Vue excerpt "${body.verify.dom.text_excerpt}"`);
      assert(body.error === null, 'Vue top-level error must be null');
      assertNoPathLeak(body, 'Vue todo response');
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} build=${body.build.duration_ms}ms dist=${body.dist.file_count}f/${body.dist.total_bytes}B dom="${body.verify.dom.title}"`,
      };
    });

    await runCase('vue_profile_rejects_cross_stack_and_uncached_versions', async () => {
      const vuePkgRequest = (requestId, mutate) => {
        const req = makeVueRequest({ request_id: requestId });
        const pkg = JSON.parse(req.files['package.json']);
        mutate(pkg, req);
        req.files['package.json'] = JSON.stringify(pkg, null, 2);
        return req;
      };

      let req = vuePkgRequest('bvr_test_vue_uncached', (pkg) => {
        pkg.dependencies.vue = '^3.6.0';
      });
      let res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      let item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'vue');
      assert(item && item.cached_version === '3.5.49' && item.suggestion === 'vue@3.5.49' && item.accepted_range === '^3.5.49', 'Vue uncached version details missing', res.body.error);
      assert(!String(res.body.error.message).includes('ENOTCACHED'), 'uncached Vue must reject before npm install');
      assert(res.body.build === undefined && res.body.status === undefined, 'Vue uncached rejection must not attempt a build');

      req = vuePkgRequest('bvr_test_vue_react_dep', (pkg) => {
        pkg.dependencies.react = '^19.3.1';
      });
      res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'react');
      assert(item && item.reason === 'not in whitelist', 'Vue profile must reject React dependency', res.body.error);

      req = makeVueRequest({ request_id: 'bvr_test_vue_react_import' });
      req.files['src/App.vue'] = req.files['src/App.vue'].replace(
        '<script setup lang="ts">',
        '<script setup lang="ts">\nimport React from \'react\'',
      );
      res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      assert(
        (res.body.error.details?.disallowed ?? []).some((entry) => entry.file === 'src/App.vue' && entry.package === 'react'),
        'Vue SFC importing React must be rejected',
        res.body.error,
      );

      req = makeVueRequest({ request_id: 'bvr_test_vue_style_import' });
      req.files['src/App.vue'] += '\n<style scoped>\n@import url("react");\n</style>\n';
      res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      assert(
        (res.body.error.details?.disallowed ?? []).some(
          (entry) => entry.file === 'src/App.vue' && entry.package === 'react' && entry.specifier === 'react',
        ),
        'Vue SFC <style> @import url(...) must be scanned like CSS imports',
        res.body.error,
      );

      req = makeBaseRequest({ request_id: 'bvr_test_react_vue_dep' });
      let pkg = JSON.parse(req.files['package.json']);
      pkg.dependencies.vue = '^3.5.49';
      req.files['package.json'] = JSON.stringify(pkg, null, 2);
      res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'vue');
      assert(item && item.reason === 'not in whitelist', 'React profile must reject Vue dependency', res.body.error);

      req = makeBaseRequest({ request_id: 'bvr_test_react_vue_import' });
      req.files['src/Extra.vue'] = `<script setup lang="ts">
import { ref } from 'vue'
const count = ref(0)
</script>
<template><p>{{ count }}</p></template>
`;
      res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      assert(
        (res.body.error.details?.disallowed ?? []).some((entry) => entry.file === 'src/Extra.vue' && entry.package === 'vue'),
        'React profile .vue importing Vue must be rejected',
        res.body.error,
      );
      return {
        summary: 'Vue/React cross-stack deps, .vue script/style imports and vue@^3.6.0 rejected 422 with cached 3.5.49 suggestion before npm',
      };
    });

    await runCase('screenshot_over_1mb_returns_null', async () => {
      const req = makeNoiseScreenshotRequest();
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assert(body.status === 'passed', `noise page should pass: ${body.build?.error || body.error}`, body.verify);
      assertVerify(body.verify);
      assert(body.verify.screenshot_png_base64 === null, 'screenshot over 1MB must be null');
      return { http_status: res.httpStatus, summary: `status=${body.status} screenshot=null (>1MB cap, not a failure)` };
    });

    // --- Request-level structured errors (400 / 413 / 422) ---
    await runCase('bad_request_malformed_json', async () => {
      const res = await postJson(baseUrl, { rawBody: '{"request_id":' });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: null });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_empty_body', async () => {
      const res = await postJson(baseUrl, { rawBody: '' });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: null });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_missing_fields', async () => {
      const res = await postJson(baseUrl, { request: {} });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: null });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_content_type', async () => {
      const res = await postJson(baseUrl, { request: {}, contentType: 'text/plain' });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request' });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_invalid_limit_type', async () => {
      const req = makeBaseRequest();
      req.limits = { timeout_ms: 'fast' };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_assets_not_array', async () => {
      const req = makeBaseRequest();
      req.assets = { path: 'public/assets/x.png' };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_options_not_object', async () => {
      const req = makeBaseRequest();
      req.options = [];
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_package_json_malformed', async () => {
      const req = makeBaseRequest();
      req.files['package.json'] = '{"name":';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    const pathCases = [
      ['path_traversal_parent', '../evil.txt'],
      ['path_absolute', '/etc/passwd'],
      ['path_traversal_nested', 'src/../../x.ts'],
      ['path_backslash', 'src\\..\\evil.ts'],
      ['path_hidden_env', '.env'],
      ['path_hidden_nested', 'src/.hidden.ts'],
      ['path_dot_segment', './src/x.ts'],
      ['path_empty_segment', 'src//x.ts'],
      ['path_control_char', 'src/bad\u0001.ts'],
      ['path_node_modules', 'node_modules/evil.js'],
      ['path_dist_prefix', 'dist/index.html'],
      ['path_binary_in_files', 'public/assets/spot.png'],
    ];
    for (const [name, badPath] of pathCases) {
      await runCase(name, async () => {
        const req = makeBaseRequest();
        req.files[badPath] = 'evil';
        const res = await postJson(baseUrl, { request: req });
        assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
        return { http_status: res.httpStatus, error: res.body.error, summary: `${JSON.stringify(badPath)} -> ${res.body.error.message}` };
      });
    }

    await runCase('path_asset_traversal', async () => {
      const req = makeSuccessRequest();
      req.assets[0].path = 'public/assets/../../evil.png';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('path_asset_outside_public_assets', async () => {
      const req = makeSuccessRequest();
      req.assets[0].path = 'public/evil.png';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('path_asset_duplicate', async () => {
      const req = makeSuccessRequest();
      req.assets.push({ ...req.assets[0], asset_id: 'as_test_hero_2' });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('asset_types_allowed_whitelist', async () => {
      const allowed = [
        ['png', 'image/png'],
        ['jpg', 'image/jpeg'],
        ['jpeg', 'image/jpeg'],
        ['gif', 'image/gif'],
        ['webp', 'image/webp'],
        ['avif', 'image/avif'],
        ['ico', 'image/x-icon'],
        ['woff', 'font/woff'],
        ['woff2', 'font/woff2'],
        ['ttf', 'font/ttf'],
        ['otf', 'font/otf'],
        ['mp4', 'video/mp4'],
        ['webm', 'video/webm'],
        ['mp3', 'audio/mpeg'],
        ['wav', 'audio/wav'],
      ];
      for (const [ext, mime] of allowed) {
        const req = makeSuccessRequest();
        req.assets[0] = {
          path: `public/assets/asset.${ext}`,
          asset_id: 'as_test_type',
          mime,
          content_base64: Buffer.from('binary-asset-bytes').toString('base64'),
        };
        const pre = validateRequest(req);
        assert(pre.ok, `expected allowed asset ${ext}/${mime} to pass validation`, pre.body);
      }
      return { summary: `all ${allowed.length} binary asset extensions accepted with matching MIME` };
    });

    await runCase('asset_mime_html_rejected', async () => {
      const req = makeSuccessRequest();
      req.assets[0] = {
        path: 'public/assets/evil.html',
        asset_id: 'as_test_html',
        mime: 'text/html',
        content_base64: Buffer.from('<!doctype html><script>alert(1)</script>').toString('base64'),
      };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      assert(res.body.error.details?.extension === '.html', 'expected extension detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('asset_mime_svg_rejected', async () => {
      const req = makeSuccessRequest();
      req.assets[0] = {
        path: 'public/assets/evil.svg',
        asset_id: 'as_test_svg',
        mime: 'image/svg+xml',
        content_base64: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').toString('base64'),
      };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      assert(res.body.error.details?.extension === '.svg', 'expected extension detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('asset_mime_javascript_rejected', async () => {
      for (const [file, mime] of [
        ['public/assets/evil.js', 'application/javascript'],
        ['public/assets/evil.mjs', 'text/javascript'],
      ]) {
        const req = makeSuccessRequest();
        req.assets[0] = {
          path: file,
          asset_id: 'as_test_js',
          mime,
          content_base64: Buffer.from('alert(1)').toString('base64'),
        };
        const res = await postJson(baseUrl, { request: req });
        assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      }
      return { summary: 'application/javascript and text/javascript assets rejected with 400 bad_request' };
    });

    await runCase('asset_mime_extension_mismatch_rejected', async () => {
      const req = makeSuccessRequest();
      req.assets[0].mime = 'image/jpeg';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      assert(res.body.error.details?.expected_mime === 'image/png', 'expected_mime detail missing', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('asset_script_content_rejected', async () => {
      for (const payload of [
        '<!doctype html><html></html>',
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        '<script>alert(1)</script>',
        '#!/bin/sh\necho pwned\n',
      ]) {
        const req = makeSuccessRequest();
        req.assets[0].mime = 'image/png';
        req.assets[0].content_base64 = Buffer.from(payload).toString('base64');
        const res = await postJson(baseUrl, { request: req });
        assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      }
      return { summary: 'HTML/SVG/script/shebang content rejected even with image/png + .png' };
    });

    await runCase('missing_required_index_html', async () => {
      const req = makeBaseRequest();
      delete req.files['index.html'];
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('missing_required_package_json', async () => {
      const req = makeBaseRequest();
      delete req.files['package.json'];
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('path_entry_file_not_index_html', async () => {
      const req = makeBaseRequest();
      req.entry_file = 'src/main.tsx';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'path_invalid', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_package', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.lodash = '^4.17.21';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      assert(res.body.error.details?.rejected?.[0]?.name === 'lodash', 'rejected dependency details missing', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_uncached_version_react18', async () => {
      // #155 reproduction: React 18 is whitelisted by name but absent from the
      // offline cache, so preflight must reject 422 before npm install.
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = '^18.2.0';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      const item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'react');
      assert(item, 'react rejection details missing', res.body.error);
      assert(item.requested === '^18.2.0', 'requested version missing', item);
      assert(item.reason === 'version not covered by offline cache', 'unexpected reason', item);
      assert(item.cached_version === '19.3.1', 'cached_version missing', item);
      assert(item.accepted_range === '^19.3.1', 'accepted_range missing', item);
      assert(item.suggestion === 'react@19.3.1', 'suggestion missing', item);
      assert(
        res.body.error.message.includes('react') && res.body.error.message.includes('19.3.1'),
        'error message must name the package and cached version',
        res.body.error.message,
      );
      assert(res.body.build === undefined && res.body.status === undefined, 'rejection must not attempt a build');
      examples.uncached_version_rejection = res.body;
      return {
        http_status: res.httpStatus,
        error: res.body.error,
        summary: `422 ${res.body.error.code}: ${res.body.error.message}`,
      };
    });

    await runCase('dependency_not_allowed_uncached_exact_version', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = '18.2.0';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      const item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'react');
      assert(item && item.cached_version === '19.3.1' && item.suggestion === 'react@19.3.1', 'exact uncached version details', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: `422 ${res.body.error.message}` };
    });

    await runCase('dependency_not_allowed_prerelease_specifier', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = '^19.3.1-beta.1';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      const item = (res.body.error.details?.rejected ?? []).find((entry) => entry.name === 'react');
      assert(item && String(item.reason).includes('prerelease'), 'prerelease rejection reason missing', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: `422 ${res.body.error.message}` };
    });

    await runCase('success_range_specifiers_covering_cached_versions_offline', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_ranges' });
      delete req.files['package-lock.json'];
      const pkg = JSON.parse(req.files['package.json']);
      pkg.dependencies = { react: '^19.0.0', 'react-dom': '>=19.0.0' };
      pkg.devDependencies = {
        '@types/node': '>=26.0.0',
        '@types/react': '19.x',
        '@types/react-dom': '*',
        '@vitejs/plugin-react': '^6.0.0',
        typescript: '~7.1.0',
        vite: '8.x',
      };
      req.files['package.json'] = JSON.stringify(pkg, null, 2);
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`, body?.error);
      assert(body.status === 'passed', `range build failed: ${body.build?.error || body.error}`, body.build?.log?.slice(-800));
      assertDist(body.dist);
      assertVerify(body.verify);
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} covering ranges (^ ~ >= x *) resolved to cached pins offline; dist=${body.dist.file_count}f`,
      };
    });

    await runCase('dependency_not_allowed_alias_specifier', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = 'npm:lodash@^4.17.21';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_git_specifier', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = 'github:facebook/react';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_dist_tag', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.dependencies.react = 'latest';
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_overrides', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.overrides = { lodash: '4.17.21' };
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_workspaces', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.workspaces = ['packages/*'];
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_optional_section', async () => {
      const req = withPackageJsonMutation((pkg) => {
        pkg.optionalDependencies = { lodash: '^4.17.21' };
      });
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_import', async () => {
      const req = makeBaseRequest();
      req.files['src/App.tsx'] = `import debounce from 'lodash/debounce'\n${req.files['src/App.tsx']}`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dependency_not_allowed_node_builtin', async () => {
      const req = makeBaseRequest();
      req.files['src/App.tsx'] = `import fs from 'node:fs'\n${req.files['src/App.tsx']}`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('dangerous_api_getBuiltinModule_rejected', async () => {
      // S-01 PoC: vite.config.ts bypasses the import scanner and runs Node code
      // at build time. Must be rejected before npm install/build starts.
      const req = makeSuccessRequest({ request_id: 'bvr_test_getbuiltinmodule' });
      req.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), {
    name: 'poc-probe',
    buildStart() {
      const fs = process.getBuiltinModule('node:fs')
      const dirs = fs.readdirSync('/tmp/build')
      fs.writeFileSync('/tmp/build/poc-persisted.txt', dirs.join(','))
    },
  }],
})
`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      const apis = res.body.error.details?.disallowed_apis ?? [];
      assert(
        apis.some((entry) => entry.file === 'vite.config.ts' && entry.api === 'process.getBuiltinModule'),
        'expected process.getBuiltinModule to be reported',
        res.body.error,
      );
      return { http_status: res.httpStatus, error: res.body.error, summary: `rejected: ${JSON.stringify(apis)}` };
    });

    await runCase('dangerous_api_process_binding_rejected', async () => {
      const req = makeBaseRequest();
      req.files['src/App.tsx'] = `// probe\n${req.files['src/App.tsx']}\nconst internal = (process as unknown as { binding: (n: string) => unknown }).binding('fs');\nvoid internal;\n`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 422, code: 'dependency_not_allowed', requestId: req.request_id });
      const apis = res.body.error.details?.disallowed_apis ?? [];
      assert(
        apis.some((entry) => entry.api === 'process.binding'),
        'expected process.binding to be reported',
        res.body.error,
      );
      return { http_status: res.httpStatus, error: res.body.error, summary: `rejected: ${JSON.stringify(apis)}` };
    });

    await runCase('limits_exceeded_max_files', async () => {
      const req = makeBaseRequest();
      for (let i = 0; i < 200; i += 1) req.files[`src/extra/f${String(i).padStart(3, '0')}.ts`] = `export const x = ${i};\n`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.field === 'max_files', 'expected max_files detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_request_tightened_max_files', async () => {
      const req = makeBaseRequest();
      req.limits = { max_files: 3 };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.limit === 3, 'expected tightened limit 3', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_request_limit_clamped_to_server_default', async () => {
      const req = makeBaseRequest();
      req.limits = { max_files: 999999 };
      for (let i = 0; i < 200; i += 1) req.files[`src/extra/c${String(i).padStart(3, '0')}.ts`] = `export const y = ${i};\n`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.limit === SERVER_DEFAULTS.max_files, 'request limit must clamp to server default', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_source_bytes', async () => {
      const req = makeBaseRequest();
      req.files['src/big.ts'] = `export const big = '${'a'.repeat(2 * 1024 * 1024 + 1024)}';\n`;
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.field === 'max_source_bytes', 'expected max_source_bytes detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_assets_count', async () => {
      const req = makeSuccessRequest();
      req.assets = Array.from({ length: 31 }, (_, i) => ({
        path: `public/assets/a${i}.png`,
        asset_id: `as_${i}`,
        mime: 'image/png',
        content_base64: TINY_PNG_B64,
      }));
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.field === 'max_assets', 'expected max_assets detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_assets_bytes', async () => {
      const req = makeSuccessRequest();
      req.limits = { max_assets_bytes: 10 };
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: req.request_id });
      assert(res.body.error.details?.field === 'max_assets_bytes', 'expected max_assets_bytes detail', res.body.error);
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('bad_request_invalid_asset_base64', async () => {
      const req = makeSuccessRequest();
      req.assets[0].content_base64 = 'not-base64!!';
      const res = await postJson(baseUrl, { request: req });
      assertStructuredError(res, { httpStatus: 400, code: 'bad_request', requestId: req.request_id });
      return { http_status: res.httpStatus, error: res.body.error, summary: res.body.error.message };
    });

    await runCase('limits_exceeded_request_body', async () => {
      const smallServer = createSandboxServer({ ...config, maxBodyBytes: 1024 * 1024 });
      await new Promise((resolve, reject) => {
        smallServer.once('error', reject);
        smallServer.listen(0, '127.0.0.1', resolve);
      });
      try {
        const smallBase = `http://127.0.0.1:${smallServer.address().port}`;
        const bigRaw = `{"request_id":"bvr_test_body","pad":"${'a'.repeat(1200 * 1024)}"}`;
        const res = await postJson(smallBase, { rawBody: bigRaw });
        assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: null });
        return { http_status: res.httpStatus, error: res.body.error, summary: `body=${bigRaw.length}B > 1MiB server cap :: ${res.body.error.message}` };
      } finally {
        await new Promise((resolve) => smallServer.close(resolve));
      }
    });

    await runCase('limits_exceeded_request_body_default_40mb', async () => {
      assert(SERVER_DEFAULTS.max_body_bytes === 40 * 1024 * 1024, 'default body limit must be 40MB');
      const bigRaw = `{"request_id":"bvr_test_body_default","pad":"${'a'.repeat(SERVER_DEFAULTS.max_body_bytes + 1024)}"}`;
      const res = await postJson(baseUrl, { rawBody: bigRaw });
      assertStructuredError(res, { httpStatus: 413, code: 'limits_exceeded', requestId: null });
      return {
        http_status: res.httpStatus,
        error: res.body.error,
        summary: `body=${bigRaw.length}B > default ${SERVER_DEFAULTS.max_body_bytes}B :: ${res.body.error.message}`,
      };
    });

    // --- Execution-phase structured failures (HTTP 200 + status:failed) ---
    await runCase('package_json_scripts_sanitized', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_scripts_ignored' });
      const pkg = JSON.parse(req.files['package.json']);
      pkg.scripts = { build: 'exit 42', preinstall: 'exit 43', postinstall: 'exit 44' };
      req.files['package.json'] = JSON.stringify(pkg, null, 2);
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200 && body.status === 'passed', 'sanitized scripts should still build', body);
      assertEnvelope(body);
      assert(body.build.log.includes('tsc -b && vite build'), 'canonical build script must be used');
      return {
        http_status: res.httpStatus,
        summary: 'malicious package.json scripts ignored; canonical "tsc -b && vite build" ran',
      };
    });

    await runCase('limits_exceeded_dist_files', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_dist_files_limit', limits: { max_dist_files: 2 } });
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'failed', `expected build.status failed, got ${body.build.status}`);
      assert(body.build.error?.code === 'limits_exceeded', `expected limits_exceeded, got ${JSON.stringify(body.build.error)}`);
      assert(body.build.error.details?.stage === 'dist' && body.build.error.details?.field === 'max_dist_files', 'dist limit details missing', body.build.error);
      assert(body.dist === null && body.verify === null && body.error === null, 'dist/verify/error must be null on dist limit failure');
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} build.error=${body.build.error.code} field=${body.build.error.details?.field} actual=${body.build.error.details?.actual} limit=${body.build.error.details?.limit}`,
      };
    });

    await runCase('limits_exceeded_dist_bytes', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_dist_bytes_limit', limits: { max_dist_bytes: 1000 } });
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.error?.code === 'limits_exceeded', `expected limits_exceeded, got ${JSON.stringify(body.build.error)}`);
      assert(body.build.error.details?.stage === 'dist' && body.build.error.details?.field === 'max_dist_bytes', 'dist limit details missing', body.build.error);
      assert(body.dist === null && body.verify === null, 'dist/verify must be null on dist limit failure');
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} build.error=${body.build.error.code} field=${body.build.error.details?.field} actual=${body.build.error.details?.actual} limit=${body.build.error.details?.limit}`,
      };
    });

    await runCase('build_failed_syntax_error', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_build_fail' });
      req.files['src/App.tsx'] = req.files['src/App.tsx'].replace('function App() {', 'function App( {');
      const tempBefore = new Set(listTempDirs(config.tmpRoot));
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(
        listTempDirs(config.tmpRoot).every((name) => tempBefore.has(name)),
        'per-request temp dir not cleaned after build failure',
        listTempDirs(config.tmpRoot),
      );
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'failed', `expected build.status failed, got ${body.build.status}`);
      assert(body.build.error?.code === 'build_failed', `expected build_failed, got ${JSON.stringify(body.build.error)}`);
      assert(body.build.error.details?.stage === 'build', 'expected stage=build', body.build.error);
      assert(body.build.duration_ms > 0, 'duration_ms must be > 0');
      assert(body.dist === null && body.verify === null && body.error === null, 'dist/verify/error must be null on build failure');
      assertNoPathLeak(body, 'build failure response');
      examples.build_failed_response = truncateExample(body);
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summarizeSuccessBody(body),
        summary: `status=${body.status} build.error=${body.build.error.code}(${body.build.error.details?.stage}) dist=null verify=null`,
      };
    });

    await runCase('build_failed_dist_missing_index', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_no_dist_index' });
      req.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { input: 'src/main.tsx' } },
})
`;
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.error?.code === 'build_failed', `expected build_failed, got ${JSON.stringify(body.build.error)}`, body.build);
      assert(body.build.error.details?.stage === 'dist', 'expected stage=dist', body.build.error);
      assert(body.dist === null && body.verify === null && body.error === null, 'dist/verify/error must be null');
      return { http_status: res.httpStatus, summary: `status=${body.status} build.error=${body.build.error.code}(${body.build.error.details?.stage})` };
    });

    await runCase('timeout_install_phase', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_timeout_install', limits: { timeout_ms: 25 } });
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'failed', `expected build.status failed, got ${body.build.status}`);
      assert(body.build.error?.code === 'timeout', `expected timeout, got ${JSON.stringify(body.build.error)}`);
      assert(body.build.error.details?.stage === 'install', 'expected stage=install', body.build.error);
      assert(body.build.error.details?.timeout_ms === 25, 'timeout details missing', body.build.error);
      assert(body.build.error.details?.retryable === true, 'timeout details must be retryable', body.build.error);
      assert(body.build.duration_ms < 10000, `timeout took too long: ${body.build.duration_ms}ms`);
      assert(body.dist === null && body.verify === null, 'dist/verify must be null on timeout');
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summarizeSuccessBody(body),
        summary: `status=${body.status} build.error=${body.build.error.code} stage=${body.build.error.details?.stage} duration=${body.build.duration_ms}ms`,
      };
    });

    await runCase('timeout_build_phase_slow_vite_plugin', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_timeout_build', limits: { timeout_ms: 5000 } });
      req.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const slowBuild = {
  name: 'slow-build',
  buildStart() {
    const end = Date.now() + 12000
    while (Date.now() < end) {}
  },
}

export default defineConfig({ plugins: [react(), slowBuild] })
`;
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.error?.code === 'timeout', `expected timeout, got ${JSON.stringify(body.build.error)}`, body.build);
      assert(body.build.error.details?.stage === 'build', 'expected stage=build', body.build.error);
      assert(body.build.error.details?.timeout_ms === 5000, 'timeout details missing', body.build.error);
      assert(body.build.error.details?.retryable === true, 'timeout details must be retryable', body.build.error);
      assert(body.build.duration_ms < 15000, `build timeout took too long: ${body.build.duration_ms}ms`);
      assert(body.dist === null && body.verify === null, 'dist/verify must be null on timeout');
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        summary: `status=${body.status} build.error=${body.build.error.code} stage=${body.build.error.details?.stage} duration=${body.build.duration_ms}ms`,
      };
    });

    await runCase('verify_failed_page_error', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_verify_pageerror' });
      req.files['src/App.tsx'] = req.files['src/App.tsx'].replace(
        'const [count, setCount] = useState(0)',
        "const [count, setCount] = useState(0)\n  throw new Error('test boom')",
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'passed' && body.build.error === null, 'build should pass before verify fails', body.build);
      assertDist(body.dist);
      assertVerify(body.verify);
      assert(body.error?.code === 'verify_failed', `expected error.code verify_failed, got ${JSON.stringify(body.error)}`);
      assertKeys(body.error, ERROR_KEYS_WITH_DETAILS, 'top-level error');
      assertKeys(body.error.details, ['console_errors', 'failed_requests', 'page_errors'], 'verify_failed details');
      assert(
        body.verify.page_errors.length + body.verify.console_errors.length > 0,
        'expected page_errors or console_errors',
        body.verify,
      );
      assert(body.verify.page_errors.length > 0, 'expected page_errors');
      assertKeys(body.verify.page_errors[0], ['message', 'stack'], 'page error entry');
      assert(body.verify.page_errors[0].message.includes('test boom'), 'page error message mismatch', body.verify.page_errors[0]);
      assert(
        !String(body.verify.page_errors[0].stack || '').match(/https?:\/\/(?:127\.0\.0\.1|localhost):\d+/),
        'page error stack must strip local origin',
        body.verify.page_errors[0],
      );
      assert(body.verify.screenshot_png_base64 === null, 'screenshot must be null on verify failure');
      assertNoPathLeak(body, 'verify page error response');
      examples.verify_failed_response = truncateExample(body);
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summarizeSuccessBody(body),
        summary: `status=${body.status} error=${body.error.code} page_errors=${body.verify.page_errors.length} console_errors=${body.verify.console_errors.length}`,
      };
    });

    await runCase('verify_failed_console_error', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_verify_console' });
      req.files['src/App.tsx'] = req.files['src/App.tsx'].replace(
        'const [count, setCount] = useState(0)',
        "const [count, setCount] = useState(0)\n  console.error('test console error')",
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'passed', 'build should pass');
      assertVerify(body.verify);
      assert(body.error?.code === 'verify_failed', 'expected verify_failed', body.error);
      assert(body.verify.console_errors.length > 0, 'expected console_errors', body.verify);
      assertKeys(body.verify.console_errors[0], ['location', 'text', 'type'], 'console error entry');
      assert(body.verify.console_errors[0].type === 'error', 'console error type mismatch');
      assert(body.verify.console_errors[0].text.includes('test console error'), 'console error text mismatch');
      assert(body.verify.screenshot_png_base64 === null, 'screenshot must be null on verify failure');
      return {
        http_status: res.httpStatus,
        summary: `status=${body.status} error=${body.error.code} console_errors=${body.verify.console_errors.length}`,
      };
    });

    await runCase('verify_failed_missing_asset_404', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_verify_missing_asset' });
      req.files['index.html'] = req.files['index.html'].replace(
        '</body>',
        '<img src="/missing-asset.png" alt="missing" />\n  </body>',
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assert(body.build.status === 'passed', 'build should pass');
      assertVerify(body.verify);
      assert(body.error?.code === 'verify_failed', `expected verify_failed, got ${JSON.stringify(body.error)}`);
      const hit = body.verify.failed_requests.find((f) => f.failure === 'HTTP 404' && f.url === '/missing-asset.png');
      assert(hit, 'expected failed_requests to contain 404 for /missing-asset.png', body.verify.failed_requests);
      assertKeys(hit, ['failure', 'method', 'url'], 'failed request entry');
      assert(!hit.url.startsWith('http'), 'local failed request URL must be path only');
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summarizeSuccessBody(body),
        summary: `status=${body.status} failed_requests=${JSON.stringify(body.verify.failed_requests)}`,
      };
    });

    await runCase('verify_blocks_external_network', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_external_blocked' });
      req.files['index.html'] = req.files['index.html'].replace(
        '</head>',
        '<script src="https://example.com/external-test.js"></script>\n  </head>',
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`);
      assertVerify(body.verify);
      assert(body.error?.code === 'verify_failed', `expected verify_failed, got ${JSON.stringify(body.error)}`);
      const hit = body.verify.failed_requests.find(
        (f) => f.failure === 'blocked_external_network' && f.url.startsWith('https://example.com/'),
      );
      assert(hit, 'expected external request to be blocked and reported', body.verify.failed_requests);
      return {
        http_status: res.httpStatus,
        http_duration_ms: res.durationMs,
        body_summary: summarizeSuccessBody(body),
        summary: `external request blocked: ${JSON.stringify(body.verify.failed_requests)}`,
      };
    });

    await runCase('verify_blocks_external_websocket', async () => {
      // S-03: page.route does not cover WebSocket; routeWebSocket must close
      // every ws/wss connection and report it as blocked.
      const req = makeSuccessRequest({ request_id: 'bvr_test_ws_blocked' });
      req.files['index.html'] = req.files['index.html'].replace(
        '</head>',
        `<script>
  window.__wsEvents = [];
  try {
    const ws = new WebSocket('ws://example.com/ws');
    ws.onopen = () => window.__wsEvents.push('open');
    ws.onerror = () => window.__wsEvents.push('error');
    ws.onclose = () => window.__wsEvents.push('close');
  } catch (err) {
    window.__wsEvents.push('throw');
  }
</script>
  </head>`,
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`, body.error);
      assertVerify(body.verify);
      assert(body.error?.code === 'verify_failed', `expected verify_failed, got ${JSON.stringify(body.error)}`);
      const hit = body.verify.failed_requests.find(
        (f) => f.failure === 'blocked_external_network' && f.url.startsWith('ws://example.com/'),
      );
      assert(hit, 'expected external websocket to be blocked and reported', body.verify.failed_requests);
      return {
        http_status: res.httpStatus,
        body_summary: summarizeSuccessBody(body),
        summary: `external websocket blocked: ${JSON.stringify(body.verify.failed_requests)}`,
      };
    });

    await runCase('verify_blocks_localhost_other_port', async () => {
      // S-03: only the dist static server port is considered local.
      const req = makeSuccessRequest({ request_id: 'bvr_test_local_other_port' });
      req.files['index.html'] = req.files['index.html'].replace(
        '</head>',
        '<script src="http://127.0.0.1:9/other-port.js"></script>\n  </head>',
      );
      const res = await postJson(baseUrl, { request: req });
      const body = res.body;
      assert(res.httpStatus === 200, `expected 200, got ${res.httpStatus}`);
      assertEnvelope(body);
      assert(body.status === 'failed', `expected status failed, got ${body.status}`, body.error);
      assertVerify(body.verify);
      const hit = body.verify.failed_requests.find(
        (f) => f.failure === 'blocked_external_network' && f.url.startsWith('http://127.0.0.1:9/'),
      );
      assert(hit, 'expected other localhost port to be blocked and reported', body.verify.failed_requests);
      return {
        http_status: res.httpStatus,
        body_summary: summarizeSuccessBody(body),
        summary: `other localhost port blocked: ${JSON.stringify(body.verify.failed_requests)}`,
      };
    });

    await runCase('concurrency_limit_returns_503', async () => {
      const limited = createSandboxServer({ ...config, maxConcurrency: 1 });
      await new Promise((resolve, reject) => {
        limited.once('error', reject);
        limited.listen(0, '127.0.0.1', resolve);
      });
      const limitedUrl = `http://127.0.0.1:${limited.address().port}`;
      try {
        const slowReq = makeSuccessRequest({ request_id: 'bvr_test_concurrency_slow', limits: { timeout_ms: 2000 } });
        slowReq.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
const slow = { name: 'slow', buildStart() { const end = Date.now() + 10000; while (Date.now() < end) {} } }
export default defineConfig({ plugins: [react(), slow] })
`;
        const firstPromise = postJson(limitedUrl, { request: slowReq });
        // Wait until the first request is inside the build (in-flight slot held).
        const waitStart = Date.now();
        while (limited.getInFlight() < 1 && Date.now() - waitStart < 3000) {
          await new Promise((resolve) => setTimeout(resolve, 25));
        }
        assert(limited.getInFlight() === 1, 'expected first request to hold the concurrency slot');
        const second = await postJson(limitedUrl, { request: makeBaseRequest({ request_id: 'bvr_test_concurrency_second' }) });
        assert(second.httpStatus === 503, `expected 503 overloaded, got ${second.httpStatus}`, second.body);
        assert(second.body?.error?.code === 'overloaded', `expected error.code overloaded, got ${JSON.stringify(second.body)}`);
        const first = await firstPromise;
        assert(first.httpStatus === 200, `expected first request 200, got ${first.httpStatus}`, first.body);
        assert(first.body?.build?.error?.code === 'timeout', 'expected first request to time out', first.body?.build?.error);
        return {
          summary: `second=${second.httpStatus}/${second.body.error.code} first=${first.body.build.error.code}`,
        };
      } finally {
        await new Promise((resolve) => limited.close(resolve));
      }
    });

    await runCase('client_abort_cancels_build_and_cleans_up', async () => {
      // S-05: closing the HTTP request aborts the build subprocess and removes
      // the per-request temp dir long before timeout_ms.
      const req = makeSuccessRequest({ request_id: 'bvr_test_client_abort', limits: { timeout_ms: 30000 } });
      req.files['vite.config.ts'] = `import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
const slow = { name: 'slow', buildStart() { const end = Date.now() + 25000; while (Date.now() < end) {} } }
export default defineConfig({ plugins: [react(), slow] })
`;
      const before = new Set(fs.readdirSync(config.tmpRoot).filter((name) => name.startsWith('build-')));
      const controller = new AbortController();
      const startedAt = Date.now();
      const requestPromise = fetch(`${baseUrl}/internal/build-and-verify`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(req),
        signal: controller.signal,
      }).catch((err) => err);
      // Wait for the per-request workDir to appear (build in flight), then abort.
      let created = null;
      while (!created && Date.now() - startedAt < 5000) {
        created = fs.readdirSync(config.tmpRoot).find((name) => name.startsWith('build-') && !before.has(name)) ?? null;
        if (!created) await new Promise((resolve) => setTimeout(resolve, 25));
      }
      assert(created, 'expected per-request workDir to be created');
      controller.abort();
      await requestPromise;
      let leftover = [created];
      const cleanupStarted = Date.now();
      while (leftover.length > 0 && Date.now() - cleanupStarted < 6000) {
        await new Promise((resolve) => setTimeout(resolve, 50));
        leftover = [created].filter((name) => fs.existsSync(path.join(config.tmpRoot, name)));
      }
      assert(leftover.length === 0, 'workDir was not cleaned up after client abort', leftover);
      const elapsed = Date.now() - startedAt;
      assert(elapsed < 12000, `abort cleanup took too long: ${elapsed}ms`);
      return { http_duration_ms: elapsed, summary: `aborted build cleaned in ${elapsed}ms` };
    });

    await runCase('direct_timing_breakdown', async () => {
      const req = makeSuccessRequest({ request_id: 'bvr_test_direct' });
      const pre = validateRequest(req);
      assert(pre.ok, 'validateRequest failed', pre.body);
      const built = await runBuild(pre.plan, config);
      try {
        assert(built.ok, 'runBuild failed', built.build?.error);
        const verified = await verifyDist({
          distDir: built.distDir,
          entryFile: pre.plan.entry_file,
          captureScreenshot: pre.plan.captureScreenshot,
          config,
        });
        assert(!verified.hardFailure, 'verify failed', verified.verify);
        measurements = {
          install_ms: built.timings.install_ms,
          build_ms: built.timings.build_ms,
          build_total_ms: built.build.duration_ms,
          verify_ms: verified.timing.duration_ms,
          end_to_end_ms: built.build.duration_ms + verified.timing.duration_ms,
          dist_files: built.dist.file_count,
          dist_total_bytes: built.dist.total_bytes,
          screenshot_bytes: verified.screenshot_bytes,
          screenshot_skipped_reason: verified.screenshot_skipped_reason,
          browser_version: verified.browser_version,
          dom: verified.verify.dom,
        };
        return { measurements, summary: JSON.stringify(measurements) };
      } finally {
        await built.cleanup();
      }
    });
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }

  await runCase('concurrent_worktree_tmp_dirs_isolated', async () => {
    // #177: another worktree/process (e.g. a concurrent warm-cache) can own
    // warm-*/build-* dirs directly in SANDBOX_TMP_ROOT. This run must neither
    // list them as its leftovers nor delete them when cleaning its own root.
    const foreignWarm = await fsp.mkdtemp(path.join(baseTmpRoot, 'warm-'));
    foreignTmpDirs.push(foreignWarm);
    const foreignBuild = await fsp.mkdtemp(path.join(baseTmpRoot, 'build-'));
    foreignTmpDirs.push(foreignBuild);
    await fsp.writeFile(path.join(foreignWarm, 'in-use.txt'), 'warm-cache from another worktree');
    await fsp.writeFile(path.join(foreignBuild, 'in-use.txt'), 'build from another process');
    assert(config.tmpRoot !== baseTmpRoot, 'test run tmp root must be isolated from SANDBOX_TMP_ROOT', {
      runTmpRoot: config.tmpRoot,
      baseTmpRoot,
    });
    const ownDirs = listTempDirs(config.tmpRoot);
    const foreignNames = new Set(foreignTmpDirs.map((dir) => path.basename(dir)));
    assert(
      ownDirs.every((name) => !foreignNames.has(name)),
      'foreign tmp dirs must not be listed in this run tmp root',
      ownDirs,
    );
    const probeRunRoot = await fsp.mkdtemp(path.join(baseTmpRoot, 'run-'));
    try {
      await fsp.mkdir(path.join(probeRunRoot, 'build-probe'));
      await removeTempRoot(probeRunRoot);
      assert(!fs.existsSync(probeRunRoot), 'cleaning an isolated run root must remove that root');
    } finally {
      await removeTempRoot(probeRunRoot);
    }
    for (const dir of foreignTmpDirs) {
      assert(fs.existsSync(path.join(dir, 'in-use.txt')), 'foreign tmp dir must be preserved', dir);
    }
    return {
      summary: `isolated ${path.basename(config.tmpRoot)}; ${foreignTmpDirs.length} foreign dirs ignored and preserved`,
    };
  });

  const leftover = listTempDirs(config.tmpRoot);
  await runCase('cleanup_temp_dirs', async () => {
    assert(leftover.length === 0, 'temp dirs not cleaned up', leftover);
    for (const dir of foreignTmpDirs) {
      assert(fs.existsSync(path.join(dir, 'in-use.txt')), 'cleanup must not delete foreign tmp dir', dir);
    }
    return {
      summary: `no build-*/warm-* dirs left in ${config.tmpRoot}; ${foreignTmpDirs.length} foreign dirs preserved`,
    };
  });

  const envInfo = {
    generated_at: new Date().toISOString(),
    node: process.version,
    npm: spawnSync('npm', ['--version'], { encoding: 'utf8' }).stdout.trim(),
    platform: `${process.platform}-${process.arch}`,
    os_release: os.release(),
    cpu_model: os.cpus()[0]?.model?.trim() || 'unknown',
    cpu_count: os.cpus().length,
    playwright_core: JSON.parse(
      fs.readFileSync(path.join(SERVICE_ROOT, 'node_modules', 'playwright-core', 'package.json'), 'utf8'),
    ).version,
    chromium_available: chromiumAvailable(config.chromiumPath),
    npm_cache_bytes: dirSize(config.npmCacheDir),
    starter_files: Object.keys(loadStarterFiles()).length,
    starter_source_bytes: Object.values(loadStarterFiles()).reduce((sum, s) => sum + Buffer.byteLength(s, 'utf8'), 0),
    allowed_dependencies: ALLOWED_DEPENDENCIES,
    profile_ids: [...PROFILES.keys()],
    warm_profiles: [...WARM_FIXTURES.keys()],
    server_defaults: SERVER_DEFAULTS,
    verify_defaults: VERIFY_DEFAULTS,
    tmp_root_leftover: leftover,
  };

  const report = {
    env: envInfo,
    passed: results.filter((r) => r.ok).length,
    failed: failures,
    measurements,
    examples,
    results,
  };
  await fsp.writeFile(path.join(EVIDENCE_DIR, 'test-results.json'), JSON.stringify(report, null, 2));

  console.log('\n=== summary ===');
  console.log(
    JSON.stringify(
      {
        passed: report.passed,
        failed: failures,
        env: {
          node: envInfo.node,
          npm: envInfo.npm,
          platform: envInfo.platform,
          playwright_core: envInfo.playwright_core,
          cache_bytes: envInfo.npm_cache_bytes,
        },
        measurements,
      },
      null,
      2,
    ),
  );
  if (failures > 0) {
    console.log('\nFailures:');
    for (const r of results.filter((x) => !x.ok)) console.log(` - ${r.name}: ${r.error}`);
    process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error(err.stack || err.message);
  process.exit(1);
});
