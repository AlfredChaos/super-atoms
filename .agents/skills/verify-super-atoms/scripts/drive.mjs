#!/usr/bin/env node
// Real-browser driver for verify-super-atoms feature journeys.
//
// Usage (normally via drive.sh after launch.sh):
//   node drive.mjs --feature publish-atomsdb --evidence-dir <dir> --run-dir <dir>
//                  --web-url http://localhost:8123 [--app-domain alfred-develop.online]
//
// Local transport stand-in: app subdomains are served over HTTPS in deployment,
// but locally the backend listens on http://127.0.0.1:<WEB_PORT>. Playwright
// context.route maps https://*.${APP_DOMAIN}/** to the local backend with the
// original Host header (the same job Ingress/DNS/TLS does in deployment). All
// HTML, /sdk.js and /api/apps/* responses still come from the real backend.
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(scriptDir, "../../../..");
const require = createRequire(import.meta.url);

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg.startsWith("--")) {
      const key = arg.slice(2);
      const value = argv[i + 1];
      if (value === undefined || value.startsWith("--")) {
        out[key] = "true";
      } else {
        out[key] = value;
        i += 1;
      }
    }
  }
  return out;
}

const args = parseArgs(process.argv.slice(2));
const feature = args.feature || "publish-atomsdb";
const evidenceDir = path.resolve(
  args["evidence-dir"] ||
    process.env.VERIFY_EVIDENCE_DIR ||
    path.join(repoRoot, "docs/implementation/evidence/s1/verify-skill"),
);
const appDomain = args["app-domain"] || process.env.APP_DOMAIN || process.env.PUBLIC_APP_DOMAIN || "alfred-develop.online";
const webPort = Number(process.env.WEB_PORT || 0);
const webUrl = (args["web-url"] || `http://localhost:${webPort}`).replace(/\/$/, "");
const runDir = args["run-dir"] || process.env.RUN_DIR || "";
const slug = args.slug || "shanye-verify";
const targetHost = webUrl.replace(/^https?:\/\//, "");
const browserHost = targetHost.split(":")[0];

fs.mkdirSync(evidenceDir, { recursive: true });

const steps = [];
const startedAt = new Date().toISOString();
let browser = null;
let page = null;

function record(id, detail, extra = {}) {
  const entry = { id, status: "passed", detail, at: new Date().toISOString(), ...extra };
  steps.push(entry);
  console.log(`[drive] PASS ${id}: ${detail}`);
}

function evidencePath(name) {
  return path.join(evidenceDir, name);
}

function writeEvidence(name, content) {
  fs.writeFileSync(evidencePath(name), content, "utf8");
}

function writeJson(name, value) {
  writeEvidence(name, `${JSON.stringify(value, null, 2)}\n`);
}

async function screenshot(pg, name) {
  await pg.screenshot({ path: evidencePath(name), fullPage: false });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function resolveChromiumPath() {
  const explicit = process.env.VERIFY_CHROMIUM_PATH || process.env.SANDBOX_CHROMIUM_PATH;
  if (explicit) {
    if (!fs.existsSync(explicit)) throw new Error(`VERIFY_CHROMIUM_PATH does not exist: ${explicit}`);
    return explicit;
  }
  const roots = [
    process.env.PLAYWRIGHT_BROWSERS_PATH,
    path.join(os.homedir(), "Library/Caches/ms-playwright"),
    path.join(os.homedir(), ".cache/ms-playwright"),
    "/ms-playwright",
  ].filter(Boolean);
  const candidates = [];
  for (const root of roots) {
    if (!fs.existsSync(root)) continue;
    const dirs = fs
      .readdirSync(root)
      .filter((name) => name.startsWith("chromium"))
      .sort((a, b) => {
        const na = Number((a.match(/(\d+)$/) || [0, 0])[1]);
        const nb = Number((b.match(/(\d+)$/) || [0, 0])[1]);
        return nb - na;
      });
    for (const dir of dirs) {
      const base = path.join(root, dir);
      const probes = [
        path.join(base, "chrome-headless-shell-mac-arm64/chrome-headless-shell"),
        path.join(base, "chrome-headless-shell-mac-x64/chrome-headless-shell"),
        path.join(base, "chrome-headless-shell-linux64/chrome-headless-shell"),
        path.join(base, "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
        path.join(base, "chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
        path.join(base, "chrome-mac/Chromium.app/Contents/MacOS/Chromium"),
        path.join(base, "chrome-linux/chrome"),
        path.join(base, "chrome-linux64/chrome"),
      ];
      for (const probe of probes) {
        if (fs.existsSync(probe)) candidates.push(probe);
      }
    }
  }
  // Headless shell first (matches headless mode and launches faster).
  candidates.sort((a, b) => Number(b.includes("headless-shell")) - Number(a.includes("headless-shell")));
  return candidates[0] || undefined;
}

function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_MODULE,
    "/Users/alfredchaos/.local/lib/node_modules/playwright",
    path.join(repoRoot, "builder_sandbox/node_modules/playwright-core"),
    "playwright",
    "playwright-core",
  ].filter(Boolean);
  const errors = [];
  for (const candidate of candidates) {
    try {
      const mod = require(candidate);
      if (mod && mod.chromium) return { module: mod, resolvedFrom: candidate };
    } catch (err) {
      errors.push(`${candidate}: ${err.message}`);
    }
  }
  throw new Error(`Playwright module not found. Tried:\n${errors.join("\n")}`);
}

function localHttpRequest({ host, method = "GET", path: reqPath = "/", headers = {}, body = null }) {
  return new Promise((resolve, reject) => {
    const reqHeaders = { host, "accept-encoding": "identity", ...headers };
    if (body !== null) reqHeaders["content-length"] = Buffer.byteLength(body);
    const req = http.request(
      { host: "127.0.0.1", port: webPort, method, path: reqPath, headers: reqHeaders },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () =>
          resolve({
            status: res.statusCode || 0,
            headers: res.headers,
            body: Buffer.concat(chunks),
          }),
        );
      },
    );
    req.on("error", reject);
    if (body !== null) req.write(body);
    req.end();
  });
}

async function installAppHostTransport(context) {
  await context.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (
      url.hostname !== appDomain &&
      !url.hostname.endsWith(`.${appDomain}`)
    ) {
      await route.continue();
      return;
    }
    const outHeaders = {};
    for (const [key, value] of Object.entries(request.headers())) {
      if (["host", "content-length", "connection", "accept-encoding"].includes(key)) continue;
      outHeaders[key] = value;
    }
    outHeaders.host = url.host;
    const postBody = request.postDataBuffer();
    let response;
    try {
      response = await localHttpRequest({
        host: url.host,
        method: request.method(),
        path: `${url.pathname}${url.search}`,
        headers: outHeaders,
        body: postBody ? postBody.toString("utf8") : null,
      });
    } catch (err) {
      await route.fulfill({
        status: 502,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "verify_transport_error", message: err.message } }),
      });
      return;
    }
    const headers = {};
    for (const [key, value] of Object.entries(response.headers)) {
      if (["transfer-encoding", "connection", "content-length", "content-encoding", "keep-alive"].includes(key)) continue;
      if (Array.isArray(value)) headers[key] = value.join("\n");
      else if (value !== undefined) headers[key] = String(value);
    }
    await route.fulfill({ status: response.status, headers, body: response.body });
  });
}

function psql(sql, tuplesOnly = false) {
  const args = [
    "-h",
    "127.0.0.1",
    "-p",
    String(process.env.PG_PORT || ""),
    "-U",
    "postgres",
    "-d",
    process.env.PG_DB || "",
    "-X",
    "-A",
    "-F",
    "|",
  ];
  if (tuplesOnly) args.push("-t");
  args.push("-c", sql);
  const result = spawnSync("psql", args, { encoding: "utf8" });
  if (result.status !== 0) {
    throw new Error(`psql failed (${result.status}): ${result.stderr || result.stdout}`);
  }
  return result.stdout;
}

function collectLogExcerpts() {
  const names = ["web.log", "worker.log", "sandbox.log", "db-setup.log", "postgres.log"];
  const parts = [];
  for (const name of names) {
    const filePath = path.join(runDir, "logs", name);
    if (fs.existsSync(filePath)) {
      const text = fs.readFileSync(filePath, "utf8");
      const lines = text.trimEnd().split("\n");
      parts.push(`===== ${filePath} (last 40 lines) =====`);
      parts.push(lines.slice(-40).join("\n"));
    }
  }
  if (parts.length > 0) writeEvidence("server-logs-tail.txt", `${parts.join("\n")}\n`);
}

async function runPublishAtomsdb(context, pw) {
  // 1. First visit: real dashboard bootstrap + SPA + home.
  page = await context.newPage();
  const response = await page.goto(`${webUrl}/`, { waitUntil: "domcontentloaded" });
  assert(response && response.status() === 200, `GET / returned ${response ? response.status() : "no response"}`);
  await page.waitForSelector('[data-testid="home-page"]', { timeout: 20000 });
  await page.waitForSelector('[data-testid="home-suggestions"]', { timeout: 15000 });
  const homeText = await page.locator('[data-testid="home-page"]').innerText();
  assert(homeText.includes("不与 Bug 鏖战，只与创意同行"), "home headline missing");
  assert(homeText.includes("由 Milo 接待"), "Milo/default-project line missing");
  const cookies = await context.cookies(webUrl);
  const ownerCookie = cookies.find((cookie) => cookie.name === "sa_owner");
  assert(ownerCookie, "sa_owner cookie was not set by the UI bootstrap");
  assert(ownerCookie.httpOnly === true, "sa_owner cookie should be HttpOnly");
  writeEvidence(
    "cookie-meta.json",
    `${JSON.stringify(
      {
        name: ownerCookie.name,
        domain: ownerCookie.domain,
        path: ownerCookie.path,
        httpOnly: ownerCookie.httpOnly,
        secure: ownerCookie.secure,
        sameSite: ownerCookie.sameSite,
        valueLength: ownerCookie.value.length,
        note: "value intentionally not written to evidence",
      },
      null,
      2,
    )}\n`,
  );
  writeEvidence("home-page.txt", `${homeText}\n`);
  await screenshot(page, "01-home-bootstrap.png");
  record("bootstrap-home", "first visit bootstrapped anonymous owner and rendered home", {
    cookieHttpOnly: ownerCookie.httpOnly,
  });

  // 2. Open the default project workspace through the nav link (real UI click).
  const projectLink = page.locator('[data-testid="nav-project-list"] a[data-project-id]').first();
  await projectLink.waitFor({ timeout: 15000 });
  const projectId = await projectLink.getAttribute("data-project-id");
  assert(projectId, "default project link missing data-project-id");
  await projectLink.click();
  await page.waitForURL(new RegExp(`/projects/${projectId}`), { timeout: 10000 });
  await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="overview-tab"]', { timeout: 15000 });
  record("open-workspace", `navigated to /projects/${projectId} via nav project list`);

  // 3. Precondition seed (explicit stand-in for Nova/Pip generation).
  const seedScript = path.join(scriptDir, "seed_precondition.py");
  const pythonBin =
    process.env.VENV_PY || path.join(repoRoot, ".venv/bin/python");
  const seedRun = spawnSync(pythonBin, [seedScript, "--project-id", projectId], {
    cwd: repoRoot,
    env: process.env,
    encoding: "utf8",
  });
  writeEvidence(
    "precondition-seed.txt",
    [
      "# PRECONDITION SEED (stand-in for Nova/Pip LLM pipeline; NOT the feature under test)",
      `$ ${pythonBin} ${seedScript} --project-id ${projectId}`,
      `exit=${seedRun.status}`,
      "--- stdout ---",
      seedRun.stdout || "",
      "--- stderr ---",
      seedRun.stderr || "",
    ].join("\n"),
  );
  assert(seedRun.status === 0, `precondition seed failed: ${seedRun.stderr || seedRun.stdout}`);
  const seeded = JSON.parse(seedRun.stdout);
  record("precondition-seed", `seeded verified V${seeded.version_number} ${seeded.version_id} + dist artifact (stand-in)`, {
    standIn: true,
    versionId: seeded.version_id,
  });

  // 4. Reload workspace -> Preview tab -> version selector shows seeded V1.
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="overview-tab"]', { timeout: 15000 });
  await page.getByRole("tab", { name: "预览" }).click();
  await page.waitForSelector('[data-testid="preview-tab"]', { timeout: 15000 });
  const versionSelector = page.locator('[data-testid="version-selector"]');
  await versionSelector.waitFor({ timeout: 15000 });
  const selectedVersionId = await versionSelector.inputValue();
  const versionOptions = await versionSelector
    .locator("option")
    .evaluateAll((options) => options.map((option) => ({ value: option.value, label: option.textContent || "" })));
  assert(
    versionOptions.some((option) => option.label.includes("V1") && option.label.includes("已验证")),
    `version selector missing V1 verified option: ${JSON.stringify(versionOptions)}`,
  );
  assert(selectedVersionId === seeded.version_id, "version selector did not default to seeded V1");
  record("preview-tab-version", `version selector lists V1 已验证 and selects ${seeded.version_id}`);

  // 5. Generate preview link in the UI and load the sandboxed iframe.
  const placeholder = page.locator('[data-testid="preview-placeholder"]');
  const iframe = page.locator('[data-testid="preview-iframe"]');
  if ((await iframe.count()) === 0) {
    await placeholder.waitFor({ timeout: 15000 });
    await page.locator('[data-testid="generate-preview-link"]').click();
    await iframe.waitFor({ timeout: 20000 });
  }
  const previewSrc = await iframe.getAttribute("src");
  const previewSandbox = await iframe.getAttribute("sandbox");
  assert(previewSrc && previewSrc.startsWith(`https://pv-`) && previewSrc.endsWith(`.${appDomain}`), `unexpected preview_url: ${previewSrc}`);
  assert(previewSandbox && previewSandbox.includes("allow-scripts") && previewSandbox.includes("allow-same-origin"), `unexpected preview sandbox: ${previewSandbox}`);
  const previewFrame = page.frameLocator('[data-testid="preview-iframe"]');
  await previewFrame.locator("h1").waitFor({ timeout: 20000 });
  const previewHeading = (await previewFrame.locator("h1").innerText()).trim();
  assert(previewHeading === "山野咖啡 · 本地验证应用", `preview iframe heading mismatch: ${previewHeading}`);
  await screenshot(page, "02-preview-iframe.png");
  writeEvidence(
    "preview-tab.txt",
    [
      `preview_url=${previewSrc}`,
      `iframe_sandbox=${previewSandbox}`,
      `preview_heading=${previewHeading}`,
      "--- preview tab text ---",
      await page.locator('[data-testid="preview-tab"]').innerText(),
    ].join("\n") + "\n",
  );
  record("preview-iframe", `preview link ${previewSrc} rendered iframe heading "${previewHeading}"`, {
    previewUrl: previewSrc,
    sandbox: previewSandbox,
  });

  // 6. Publish via real publish panel (slug + V1 selected).
  const slugInput = page.getByLabel("发布 slug");
  await slugInput.waitFor({ timeout: 10000 });
  assert((await slugInput.inputValue()) === "", "fresh project slug input should start empty");
  await slugInput.fill(slug);
  const publishVersionLabel = await page
    .locator('[data-testid="publish-version-select"] option:checked')
    .innerText();
  assert(publishVersionLabel.includes("V1"), `publish version option should be V1, got: ${publishVersionLabel}`);
  await page.locator('[data-testid="publish-submit"]').click();
  const publishedLink = page.locator('[data-testid="published-link"]');
  await publishedLink.waitFor({ timeout: 15000 });
  const publishedUrl = ((await publishedLink.getAttribute("href")) || "").trim();
  const publishedHrefText = ((await publishedLink.innerText()) || "").trim();
  const expectedPublishedUrl = `https://${slug}.${appDomain}`;
  assert(publishedUrl === expectedPublishedUrl, `published_url mismatch: ${publishedUrl} != ${expectedPublishedUrl}`);
  const publishedState = (await page.locator('[data-testid="published-state"]').innerText()).trim();
  assert(publishedState === "已发布", `published badge expected 已发布, got ${publishedState}`);
  const publishNotice = (await page.locator('[data-testid="publish-panel"] [role="status"]').innerText()).trim();
  assert(publishNotice.includes("发布成功"), `publish notice missing 发布成功: ${publishNotice}`);
  await screenshot(page, "03-published-panel.png");
  writeEvidence(
    "publish-panel.txt",
    [
      `project_id=${projectId}`,
      `version_id=${seeded.version_id}`,
      `slug=${slug}`,
      `published_url=${publishedUrl}`,
      `published_link_text=${publishedHrefText}`,
      `published_state=${publishedState}`,
      `notice=${publishNotice}`,
      "--- publish panel text ---",
      await page.locator('[data-testid="publish-panel"]').innerText(),
    ].join("\n") + "\n",
  );
  record("publish-ui", `published ${seeded.version_id} as ${slug} -> ${publishedUrl}`, {
    publishedUrl,
    slug,
  });

  // 7. HTTP-level evidence via real backend Host routing.
  const appIndex = await localHttpRequest({ host: `${slug}.${appDomain}`, path: "/" });
  const appSdk = await localHttpRequest({ host: `${slug}.${appDomain}`, path: "/sdk.js" });
  const appStateApiNoHost = await localHttpRequest({
    host: `${browserHost}`,
    path: `/api/apps/${slug}/state?client_id=verify-probe`,
  });
  assert(appIndex.status === 200, `app host GET / -> ${appIndex.status}`);
  assert(appIndex.body.toString("utf8").includes("山野咖啡 · 本地验证应用"), "app host index body mismatch");
  assert(String(appIndex.headers["cache-control"] || "").includes("no-store"), "app index must be no-store");
  assert(String(appIndex.headers["content-security-policy"] || "").includes("connect-src 'self'"), "app CSP missing connect-src 'self'");
  assert(!appIndex.headers["set-cookie"], "app host must not set cookies");
  assert(appSdk.status === 200 && appSdk.body.toString("utf8").includes("window.atomsdb"), "app host /sdk.js missing atomsdb");
  assert(appStateApiNoHost.status === 404, `dashboard Host /api/apps must be 404, got ${appStateApiNoHost.status}`);
  writeEvidence(
    "http-app-host.txt",
    [
      `GET https://${slug}.${appDomain}/ (local Host-header request) -> ${appIndex.status}`,
      `cache-control: ${appIndex.headers["cache-control"]}`,
      `content-security-policy: ${appIndex.headers["content-security-policy"]}`,
      `set-cookie present: ${Boolean(appIndex.headers["set-cookie"])}`,
      `body title present: ${appIndex.body.toString("utf8").includes("山野咖啡 · 本地验证应用")}`,
      "",
      `GET https://${slug}.${appDomain}/sdk.js -> ${appSdk.status}`,
      `content-type: ${appSdk.headers["content-type"]}`,
      `body contains window.atomsdb: ${appSdk.body.toString("utf8").includes("window.atomsdb")}`,
      "",
      `GET http://${browserHost}/api/apps/${slug}/state (dashboard Host) -> ${appStateApiNoHost.status}`,
      appStateApiNoHost.body.toString("utf8"),
    ].join("\n") + "\n",
  );
  record("host-routing-check", "app Host serves dist/sdk.js with CSP+no-store; dashboard Host rejects /api/apps with 404");

  // 8. Open published app URL in a real browser page and verify atomsdb write + reload persistence.
  const appPage = await context.newPage();
  const appResponse = await appPage.goto(publishedUrl, { waitUntil: "domcontentloaded" });
  assert(appResponse && appResponse.status() === 200, `published app page status ${appResponse ? appResponse.status() : "none"}`);
  await appPage.locator("h1").waitFor({ timeout: 15000 });
  assert((await appPage.locator("h1").innerText()).trim() === "山野咖啡 · 本地验证应用", "published app heading mismatch");
  const atomsdbInfo = await appPage.evaluate(async () => {
    const before = await window.atomsdb.list("booking:");
    return {
      hasAtomsdb: typeof window.atomsdb === "object" && window.atomsdb !== null,
      clientId: window.atomsdb && window.atomsdb.clientId,
      keysBeforeWrite: before.length,
    };
  });
  assert(atomsdbInfo.hasAtomsdb, "window.atomsdb is not defined on published app");
  assert(atomsdbInfo.keysBeforeWrite === 0, `expected empty app namespace before write, got ${atomsdbInfo.keysBeforeWrite}`);
  writeEvidence(
    "app-before-write.txt",
    [
      `url=${publishedUrl}`,
      `window.atomsdb present=${atomsdbInfo.hasAtomsdb}`,
      `atomsdb.clientId=${atomsdbInfo.clientId}`,
      `keys before write=${atomsdbInfo.keysBeforeWrite}`,
      "--- app page text ---",
      await appPage.locator("body").innerText(),
    ].join("\n") + "\n",
  );
  await screenshot(appPage, "04-published-app-empty.png");

  await appPage.getByLabel("你的名字").fill("林小满");
  await appPage.getByLabel("预约时段").fill("19:30");
  await appPage.getByRole("button", { name: "提交预约" }).click();
  await appPage.locator("#status").filter({ hasText: "预约已保存" }).waitFor({ timeout: 15000 });
  await appPage.locator("#records li").filter({ hasText: "林小满 · 19:30" }).waitFor({ timeout: 10000 });
  const afterWrite = await appPage.evaluate(async () => ({
    items: await window.atomsdb.list("booking:"),
    clientId: window.atomsdb.clientId,
  }));
  assert(afterWrite.items.length === 1, `expected 1 atomsdb item after write, got ${afterWrite.items.length}`);
  await screenshot(appPage, "05-published-app-written.png");
  writeEvidence(
    "app-after-write.txt",
    [
      `status=${(await appPage.locator("#status").innerText()).trim()}`,
      `atomsdb items=${JSON.stringify(afterWrite.items)}`,
      "--- app page text ---",
      await appPage.locator("body").innerText(),
    ].join("\n") + "\n",
  );
  record("atomsdb-write-ui", "published app UI wrote booking: key via window.atomsdb.set and rendered 林小满 · 19:30");

  await appPage.reload({ waitUntil: "domcontentloaded" });
  await appPage.locator("h1").waitFor({ timeout: 15000 });
  await appPage.locator("#records li").filter({ hasText: "林小满 · 19:30" }).waitFor({ timeout: 15000 });
  const afterReload = await appPage.evaluate(async () => ({
    items: await window.atomsdb.list("booking:"),
    clientId: window.atomsdb.clientId,
  }));
  assert(afterReload.items.length === 1, `expected 1 atomsdb item after reload, got ${afterReload.items.length}`);
  assert(afterReload.items[0].value.name === "林小满" && afterReload.items[0].value.time === "19:30", "persisted booking value mismatch");
  assert(afterReload.clientId === afterWrite.clientId, "client_id changed across reload (localStorage not preserved)");
  await screenshot(appPage, "06-published-app-after-reload.png");
  writeEvidence(
    "app-after-reload.txt",
    [
      `url=${publishedUrl}`,
      `atomsdb clientId stable=${afterReload.clientId === afterWrite.clientId}`,
      `atomsdb items after reload=${JSON.stringify(afterReload.items)}`,
      "--- app page text after reload ---",
      await appPage.locator("body").innerText(),
    ].join("\n") + "\n",
  );
  record("atomsdb-reload-persist", "reloaded published app; booking record persisted via real atomsdb API + localStorage client_id");

  // 9. DB evidence after publish.
  const dbAfterPublish = [
    `-- project --`,
    psql(`SELECT id, slug, published_version_id, published_entry_route, published_at FROM projects WHERE id='${projectId}'`),
    `-- versions --`,
    psql(`SELECT number, status, preview_slug IS NOT NULL AS has_preview, preview_enabled FROM versions WHERE project_id='${projectId}' ORDER BY number`),
    `-- artifacts --`,
    psql(`SELECT version_id, file_count, total_bytes FROM artifacts WHERE project_id='${projectId}'`),
    `-- app_state --`,
    psql(`SELECT namespace, key, value, updated_at FROM app_state WHERE namespace='${slug}' ORDER BY key`),
    `-- events --`,
    psql(`SELECT seq, type FROM project_events WHERE project_id='${projectId}' ORDER BY seq`),
  ].join("\n");
  writeEvidence("db-after-publish.txt", `${dbAfterPublish}\n`);
  assert(dbAfterPublish.includes("booking:") && dbAfterPublish.includes("林小满"), "DB app_state row for 林小满 not found");
  assert(dbAfterPublish.includes(slug), "DB app_state namespace missing");
  record("db-app-state", "DB app_state row contains the booking written through the browser");

  // 10. Unpublish via real dashboard UI (confirm dialog).
  await page.bringToFront();
  await page.locator('[data-testid="unpublish-button"]').click();
  const confirmDialog = page.getByRole("alertdialog", { name: "确认下线" });
  await confirmDialog.waitFor({ timeout: 10000 });
  await page.locator('[data-testid="confirm-unpublish"]').click();
  await page.locator('[data-testid="published-state"]').filter({ hasText: "未发布" }).waitFor({ timeout: 15000 });
  const unpublishedNotice = (await page.locator('[data-testid="publish-panel"] [role="status"]').innerText()).trim();
  assert(unpublishedNotice.includes("已下线"), `unpublish notice missing 已下线: ${unpublishedNotice}`);
  assert((await page.locator('[data-testid="published-link"]').count()) === 0, "published link still visible after unpublish");
  await screenshot(page, "07-unpublished-panel.png");
  writeEvidence(
    "unpublish-panel.txt",
    [
      `published_state=${(await page.locator('[data-testid="published-state"]').innerText()).trim()}`,
      `notice=${unpublishedNotice}`,
      `published_link_count=${await page.locator('[data-testid="published-link"]').count()}`,
      "--- publish panel text ---",
      await page.locator('[data-testid="publish-panel"]').innerText(),
    ].join("\n") + "\n",
  );
  record("unpublish-ui", "clicked 下线 + 确认下线; panel shows 未发布 and published link removed");

  // 11. Published host now 404; app data retained in DB.
  const afterUnpublish = await localHttpRequest({ host: `${slug}.${appDomain}`, path: "/" });
  assert(afterUnpublish.status === 404, `app host after unpublish expected 404, got ${afterUnpublish.status}`);
  const afterUnpublishBody = afterUnpublish.body.toString("utf8");
  assert(afterUnpublishBody.includes("app_not_found"), `404 body missing app_not_found: ${afterUnpublishBody}`);
  const app404Response = await appPage.goto(publishedUrl, { waitUntil: "domcontentloaded" });
  assert(app404Response && app404Response.status() === 404, `browser goto after unpublish expected 404, got ${app404Response ? app404Response.status() : "none"}`);
  await screenshot(appPage, "08-published-app-404.png");
  writeEvidence(
    "http-after-unpublish.txt",
    [
      `GET https://${slug}.${appDomain}/ -> ${afterUnpublish.status}`,
      afterUnpublishBody,
      `browser goto(${publishedUrl}) -> ${app404Response.status()}`,
    ].join("\n") + "\n",
  );
  const dbAfterUnpublish = [
    `-- project --`,
    psql(`SELECT id, slug, published_version_id, published_at FROM projects WHERE id='${projectId}'`),
    `-- app_state retained after unpublish --`,
    psql(`SELECT namespace, key, value FROM app_state WHERE namespace='${slug}' ORDER BY key`),
  ].join("\n");
  writeEvidence("db-after-unpublish.txt", `${dbAfterUnpublish}\n`);
  assert(dbAfterUnpublish.includes("booking:") && dbAfterUnpublish.includes("林小满"), "app_state data was not retained after unpublish");
  record("unpublish-404-and-data-retained", "published host returns 404 app_not_found; app_state row retained in DB", {
    publishedUrl,
  });

  collectLogExcerpts();
  return {
    projectId,
    versionId: seeded.version_id,
    previewUrl: previewSrc,
    publishedUrl,
    slug,
  };
}

async function runEvalOrCanvas(context) {
  page = await context.newPage();
  const homeResponse = await page.goto(`${webUrl}/`, { waitUntil: "domcontentloaded" });
  assert(homeResponse && homeResponse.status() === 200, `GET / returned ${homeResponse ? homeResponse.status() : "no response"}`);
  await page.waitForSelector('[data-testid="home-page"]', { timeout: 20000 });
  await page.waitForSelector('[data-testid="home-suggestions"]', { timeout: 15000 });
  const cookies = await context.cookies(webUrl);
  const ownerCookie = cookies.find((cookie) => cookie.name === "sa_owner");
  assert(ownerCookie && ownerCookie.httpOnly, "UI bootstrap did not set an HttpOnly sa_owner cookie");
  await screenshot(page, "00-home-bootstrap.png");
  record("bootstrap-home", "first visit bootstrapped anonymous owner and rendered home", {
    cookieHttpOnly: ownerCookie.httpOnly,
  });

  // /eval — Eval 2.0 page (W2-06 / W2-F4; replaced the S1 placeholder).
  await page.goto(`${webUrl}/eval`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-testid="eval-page"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="suite-list"] [data-testid="suite-card"]', { timeout: 15000 });
  const evalText = await page.locator('[data-testid="eval-page"]').innerText();
  assert(evalText.includes("评测"), `eval page heading missing: ${evalText}`);
  assert(evalText.includes("Eval 2.0"), `eval page subtitle missing Eval 2.0: ${evalText}`);
  assert(!evalText.includes("裁判审计占位"), "stale S1 eval placeholder text still rendered");
  assert((await page.locator('[data-testid="eval-mock-toggle"]').count()) === 1, "eval mock toggle missing");
  const artifactTab = page.locator('[data-testid="eval-tab-artifact"]');
  const agentTab = page.locator('[data-testid="eval-tab-agent"]');
  assert((await artifactTab.innerText()).includes("产物评测"), "artifact eval tab missing");
  assert((await agentTab.innerText()).includes("Agent 评测"), "agent eval tab missing");
  const judgeCard = page.locator('[data-testid="suite-card"][data-suite-id="judge-12"]');
  await judgeCard.waitFor({ timeout: 15000 });
  assert((await judgeCard.getAttribute("data-suite-status")) === "ready", "judge-12 suite should be ready");
  const buildCard = page.locator('[data-testid="suite-card"][data-suite-id="build-5"]');
  await buildCard.waitFor({ timeout: 15000 });
  assert((await buildCard.getAttribute("data-suite-status")) === "planned", "build-5 suite should be planned");
  assert(await page.locator('[data-testid="suite-run-build-5"]').isDisabled(), "planned build-5 run button should be disabled");
  await agentTab.click();
  const triageCard = page.locator('[data-testid="suite-card"][data-suite-id="triage-20"]');
  await triageCard.waitFor({ timeout: 15000 });
  assert((await triageCard.getAttribute("data-suite-status")) === "ready", "triage-20 suite should be ready");
  const gateStatuses = await page.locator('[data-testid="gate-status"]').allInnerTexts();
  assert(gateStatuses.length >= 1, "gate summary rows missing");
  assert(
    gateStatuses.every((text) => text.trim() === "未知"),
    `unrun gates must render 未知, got ${JSON.stringify(gateStatuses)}`,
  );
  const runsPanelText = await page.locator('[data-testid="runs-panel"]').innerText();
  assert(runsPanelText.includes("暂无评测运行"), `fresh runs panel should show 暂无评测运行: ${runsPanelText}`);
  await screenshot(page, "01-eval-page.png");
  writeEvidence("eval-page.txt", `${await page.locator('[data-testid="eval-page"]').innerText()}\n`);
  record(
    "eval-page",
    `Eval 2.0 rendered: ready suites triage-20/judge-12, planned build-5 disabled, ${gateStatuses.length} gates 未知, empty runs`,
  );

  // Workspace World Canvas tab (W2-02 / W2-F1; replaced the S1 placeholder).
  const projectLink = page.locator('[data-testid="nav-project-list"] a[data-project-id]').first();
  await projectLink.waitFor({ timeout: 15000 });
  const projectId = await projectLink.getAttribute("data-project-id");
  assert(projectId, "default project link missing data-project-id");
  await projectLink.click();
  await page.waitForURL(new RegExp(`/projects/${projectId}`), { timeout: 10000 });
  await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="overview-tab"]', { timeout: 15000 });
  await page.getByRole("tab", { name: "画布" }).click();
  await page.waitForSelector('[data-testid="canvas-tab"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="canvas-revision"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="canvas-tab"] .react-flow__node', { timeout: 15000 });
  const fitButton = page.locator('[data-testid="canvas-fit-view"]');
  if ((await fitButton.count()) > 0) {
    await fitButton.click();
    await page.waitForTimeout(400);
  }
  const canvasText = await page.locator('[data-testid="canvas-tab"]').innerText();
  assert(canvasText.includes("World Canvas"), `canvas heading missing World Canvas: ${canvasText}`);
  assert(
    !canvasText.includes("画布占位") && !canvasText.includes("W2-F1"),
    `stale S1 canvas placeholder text still rendered: ${canvasText}`,
  );
  assert(
    (await page.locator('[data-testid="canvas-asset-tools"]').innerText()).includes("生成（mock）"),
    "canvas asset tools / mock AIGC control missing",
  );
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="canvas-tab"] .react-flow__node').length >= 4,
    null,
    { timeout: 15000 },
  );
  const reactFlowNodes = await page.locator('[data-testid="canvas-tab"] .react-flow__node').count();
  const revisionText = (await page.locator('[data-testid="canvas-revision"]').innerText()).trim();
  assert(/修订 \d+/.test(revisionText), `canvas revision badge unexpected: ${revisionText}`);
  await screenshot(page, "02-canvas.png");
  writeEvidence(
    "canvas-tab.txt",
    [
      `project_id=${projectId}`,
      `canvas_revision=${revisionText}`,
      `react_flow_nodes=${reactFlowNodes}`,
      "--- canvas tab text ---",
      canvasText,
    ].join("\n") + "\n",
  );
  record("world-canvas", `workspace 画布 tab renders World Canvas (${revisionText}) with ${reactFlowNodes} projected nodes`, {
    projectId,
    reactFlowNodes,
  });

  // DB side-effect evidence for the real UI bootstrap + default-project canvas projection.
  const ownerCount = Number(psql("SELECT count(*) FROM owners", true).trim() || "0");
  const projectsOut = psql("SELECT id, key, name, is_default FROM projects ORDER BY created_at").trim();
  const templateCount = Number(psql("SELECT count(*) FROM agent_definitions WHERE is_template", true).trim() || "0");
  const botCount = Number(
    psql(`SELECT count(*) FROM canvas_items WHERE project_id='${projectId}' AND item_type='bot'`, true).trim() || "0",
  );
  const canvasItemsOut = psql(
    `SELECT item_type, count(*) FROM canvas_items WHERE project_id='${projectId}' GROUP BY item_type ORDER BY item_type`,
  ).trim();
  const dbEvidence = [
    `-- owners created by UI bootstrap --`,
    `count\n${ownerCount}`,
    `-- projects owned --`,
    projectsOut,
    `-- seeded agent templates --`,
    `count\n${templateCount}`,
    `-- default project canvas items --`,
    canvasItemsOut,
    `bot_count=${botCount}`,
  ].join("\n");
  writeEvidence("db-evidence.txt", `${dbEvidence}\n`);
  assert(ownerCount >= 1, `expected >=1 owner row after UI bootstrap, got ${ownerCount}`);
  assert(projectsOut.includes("|SA|"), `expected default project key SA, got: ${projectsOut}`);
  assert(templateCount === 4, `expected 4 seeded agent templates, got ${templateCount}`);
  assert(botCount >= 4, `expected >=4 projected bot nodes on default project canvas, got ${botCount}`);
  record(
    "db-side-effect",
    `DB shows ${ownerCount} owner(s), default project SA, ${templateCount} seeded agent templates, ${botCount} canvas bot nodes`,
  );

  collectLogExcerpts();
  return { projectId, reactFlowNodes, botCount };
}

async function auditPage(pg) {
  return pg.evaluate(() => {
    const isVisible = (el) => {
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };
    const accessibleName = (el) => {
      const aria = el.getAttribute("aria-label");
      if (aria && aria.trim()) return aria.trim();
      const labelledBy = el.getAttribute("aria-labelledby");
      if (labelledBy) {
        const text = labelledBy
          .split(/\s+/)
          .map((id) => document.getElementById(id)?.textContent || "")
          .join(" ")
          .trim();
        if (text) return text;
      }
      const title = el.getAttribute("title");
      if (title && title.trim()) return title.trim();
      if (el.tagName === "INPUT" && ["submit", "button", "reset"].includes(el.type)) {
        return (el.value || "").trim();
      }
      const text = (el.innerText || el.textContent || "").trim();
      if (text) return text;
      const img = el.querySelector("img[alt]");
      if (img && img.alt.trim()) return img.alt.trim();
      return "";
    };
    const controls = [...document.querySelectorAll("button, a[href], [role='button'], [role='tab'], summary")].filter(
      (el) => isVisible(el) && !el.hasAttribute("disabled") && el.getAttribute("aria-hidden") !== "true",
    );
    const unnamedControls = controls
      .filter((el) => !accessibleName(el))
      .map((el) => `${el.tagName.toLowerCase()}${el.getAttribute("data-testid") ? `#${el.getAttribute("data-testid")}` : ""}`);
    const fields = [...document.querySelectorAll("input, select, textarea")].filter((el) => {
      if (el.type === "hidden" || (el.tagName === "INPUT" && el.type === "hidden")) return false;
      return isVisible(el) && !el.hasAttribute("disabled");
    });
    const unlabeledFields = fields
      .filter((el) => {
        if (el.getAttribute("aria-label")?.trim()) return false;
        if (el.getAttribute("aria-labelledby")?.trim()) return false;
        if (el.getAttribute("title")?.trim()) return false;
        if (el.closest("label")) return false;
        if (el.id && document.querySelector(`label[for="${el.id}"]`)) return false;
        return true;
      })
      .map(
        (el) =>
          `${el.tagName.toLowerCase()}${el.type ? `[type=${el.type}]` : ""}${el.getAttribute("data-testid") ? `#${el.getAttribute("data-testid")}` : ""}`,
      );
    const imagesMissingAlt = [...document.querySelectorAll("img")]
      .filter((img) => !img.hasAttribute("alt") || !img.alt.trim())
      .map((img) => img.getAttribute("src") || "(no src)");
    const doc = document.documentElement;
    return {
      unnamedControls,
      unlabeledFields,
      imagesMissingAlt,
      overflow: {
        scrollWidth: doc.scrollWidth,
        innerWidth: window.innerWidth,
        documentOverflow: doc.scrollWidth > window.innerWidth + 1,
      },
    };
  });
}

async function runPages(context) {
  // Real-stack W2/W3 UI page sweep: all top-level routes at 1280x900, then
  // 390x844 narrow shell checks + real connector OAuth -> Console NeedsYou (N2).
  page = await context.newPage();
  const errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));
  page.on("response", (response) => {
    if (response.status() >= 400) errors.push(`http ${response.status()}: ${response.url()}`);
  });
  const routes = [];
  const summaries = [];
  let narrowMode = false;

  async function visit(name, urlPath, testId, shotName) {
    const before = errors.length;
    const resp = await page.goto(`${webUrl}${urlPath}`, { waitUntil: "domcontentloaded" });
    assert(resp && resp.status() < 400, `${urlPath} returned ${resp ? resp.status() : "no response"}`);
    await page.waitForSelector(`[data-testid="${testId}"]`, { timeout: 20000 });
    await page.waitForTimeout(600);
    const audit = await auditPage(page);
    const bodyText = await page.locator("body").innerText();
    assert(
      !bodyText.includes("需要更宽的窗口"),
      `${name}: stale narrow "需要更宽的窗口" placeholder still rendered`,
    );
    assert(
      !audit.overflow.documentOverflow,
      `${name}: horizontal document overflow (${audit.overflow.scrollWidth} > ${audit.overflow.innerWidth})`,
    );
    assert(audit.unnamedControls.length === 0, `${name}: unnamed controls ${JSON.stringify(audit.unnamedControls)}`);
    assert(audit.unlabeledFields.length === 0, `${name}: unlabeled fields ${JSON.stringify(audit.unlabeledFields)}`);
    assert(audit.imagesMissingAlt.length === 0, `${name}: images missing alt ${JSON.stringify(audit.imagesMissingAlt)}`);
    if (shotName) await screenshot(page, shotName);
    const newErrors = errors.slice(before);
    assert(newErrors.length === 0, `${name}: browser errors ${JSON.stringify(newErrors)}`);
    const entry = { name, urlPath, testId, ...audit, errors: newErrors };
    routes.push(entry);
    return entry;
  }

  const home = await visit("home", "/", "home-page", "01-home.png");
  await page.waitForSelector('[data-testid="home-suggestions"]', { timeout: 15000 });
  const projectLink = page.locator('[data-testid="nav-project-list"] a[data-project-id]').first();
  await projectLink.waitFor({ timeout: 15000 });
  const projectId = await projectLink.getAttribute("data-project-id");
  assert(projectId, "default project link missing data-project-id");

  await visit("projects", "/projects", "projects-page", "02-projects.png");
  await visit("workspace", `/projects/${projectId}`, "workspace-page", "03-workspace.png");
  await page.waitForSelector('[data-testid="overview-tab"]', { timeout: 15000 });
  await visit("issues", `/projects/${projectId}/issues`, "project-issues-page", "04-issues.png");

  await visit("agents", "/agents", "agents-page", "05-agents.png");
  await page.waitForSelector('[data-testid^="agent-list-item-"]', { timeout: 15000 });
  const agentKeys = await page
    .locator('[data-testid^="agent-list-item-"]')
    .evaluateAll((els) => els.map((el) => el.getAttribute("data-testid").replace("agent-list-item-", "")));
  assert(agentKeys.length === 4, `expected 4 agent cards on /agents, got ${JSON.stringify(agentKeys)}`);
  for (const key of ["milo", "nova", "pip", "scout"]) {
    assert(agentKeys.includes(key), `agents page missing ${key}: ${JSON.stringify(agentKeys)}`);
  }
  record("agents-page", `/agents lists ${agentKeys.length} configured agents (${agentKeys.join(", ")})`);

  await visit("skills", "/skills", "skills-page", "06-skills.png");
  await visit("schedules", "/schedules", "schedules-page", "07-schedules.png");

  await visit("connectors", "/connectors", "connectors-page", "08-connectors.png");
  const gmailCard = page.locator('[data-testid="toolkit-card-gmail"]');
  await gmailCard.waitFor({ timeout: 15000 });
  await page.locator('[data-testid="connect-toolkit-gmail"]').click();
  await page.waitForSelector('[data-testid="connector-auth-card"]', { timeout: 15000 });
  const authHref = (await page.locator('[data-testid="connector-auth-link"]').getAttribute("href")) || "";
  assert(
    authHref.includes("/api/connectors/oauth/mock-authorize?state="),
    `connector OAuth link unexpected: ${authHref}`,
  );
  await screenshot(page, "09-connectors-oauth.png");
  writeEvidence(
    "connectors-oauth.txt",
    [`toolkit=gmail`, `oauth_href=${authHref}`, "--- connector auth card ---", await page.locator('[data-testid="connector-auth-card"]').innerText()].join("\n") + "\n",
  );
  record("connectors-oauth", "connect-toolkit-gmail created a pending mock OAuth request with auth link via real API");

  await visit("console", "/console", "console-page", "10-console.png");
  await page.waitForSelector('[data-testid="needs-you-panel"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="needs-you-item"][data-kind="oauth"]', { timeout: 15000 });
  const oauthLink = page.locator('[data-testid="needs-you-oauth-link"]');
  await oauthLink.waitFor({ timeout: 10000 });
  const needsYouHref = (await oauthLink.getAttribute("href")) || "";
  assert(
    needsYouHref.includes("/api/connectors/oauth/mock-authorize?state="),
    `Console OAuth needs-you href unexpected: ${needsYouHref}`,
  );
  const connectorsLink = page.locator('[data-testid="needs-you-oauth-connectors"]');
  await connectorsLink.waitFor({ timeout: 10000 });
  assert((await connectorsLink.getAttribute("href")) === "/connectors", "Console OAuth connectors link missing");
  await page.locator('[data-testid="needs-you-item"][data-kind="oauth"]').scrollIntoViewIfNeeded();
  await screenshot(page, "11-console-oauth.png");
  writeEvidence(
    "console-needs-you.txt",
    [
      `oauth_href=${needsYouHref}`,
      `connectors_href=${await connectorsLink.getAttribute("href")}`,
      "--- needs-you panel ---",
      await page.locator('[data-testid="needs-you-panel"]').innerText(),
    ].join("\n") + "\n",
  );
  record("console-needs-you-oauth", "Console 待你处理 renders OAuth item with 打开授权链接 + 去连接器页面 (W2-N2)");

  await visit("eval", "/eval", "eval-page", "12-eval.png");
  await page.waitForSelector('[data-testid="suite-card"][data-suite-id="judge-12"]', { timeout: 15000 });
  assert((await page.locator('[data-testid="eval-page"]').innerText()).includes("Eval 2.0"), "eval subtitle missing");

  // Narrow 390x844: compact shell + slide-over nav; every route stays usable.
  narrowMode = true;
  await page.setViewportSize({ width: 390, height: 844 });
  await visit("narrow-home", "/", "narrow-shell", "13-narrow-home.png");

  await page.goto(`${webUrl}/projects/${projectId}`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-testid="narrow-shell"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="workspace-narrow-switch"]', { timeout: 15000 });
  await page.waitForSelector('[data-testid="narrow-tab-workspace"]', { timeout: 15000 });
  await page.locator('[data-testid="narrow-tab-workspace"]').click();
  await page.waitForSelector('[data-testid="narrow-workspace-panel"][data-state="active"]', { timeout: 15000 });
  await page.waitForTimeout(400);
  const narrowWorkspace = await auditPage(page);
  assert(!narrowWorkspace.overflow.documentOverflow, "narrow workspace overflows horizontally");
  await screenshot(page, "14-narrow-workspace.png");
  record("narrow-workspace", "390×844 workspace switches between 聊天 and 工作区 without horizontal overflow");
  routes.push({ name: "narrow-workspace", urlPath: `/projects/${projectId}`, testId: "workspace-narrow-switch", ...narrowWorkspace, errors: [] });

  await visit("narrow-agents", "/agents", "agents-page", "15-narrow-agents.png");
  await page.waitForSelector('[data-testid^="agent-list-item-"]', { timeout: 15000 });
  await visit("narrow-console", "/console", "console-page", "16-narrow-console.png");
  await page.waitForSelector('[data-testid="needs-you-panel"]', { timeout: 15000 });

  const navToggle = page.locator('[data-testid="narrow-nav-toggle"]');
  await navToggle.click();
  await page.waitForSelector('[data-testid="narrow-nav-drawer"]', { timeout: 10000 });
  const drawerLinks = await page.locator('[data-testid="narrow-nav-drawer"] a').count();
  assert(drawerLinks >= 9, `narrow nav drawer expected >=9 links, got ${drawerLinks}`);
  assert((await navToggle.getAttribute("aria-expanded")) === "true", "narrow nav toggle aria-expanded should be true");
  await screenshot(page, "17-narrow-nav-drawer.png");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => !document.querySelector('[data-testid="narrow-nav-drawer"]'), null, { timeout: 5000 });
  assert((await navToggle.getAttribute("aria-expanded")) === "false", "narrow nav toggle aria-expanded should be false after Escape");
  record("narrow-nav-drawer", `390×844 slide-over nav opens with ${drawerLinks} links and closes with Escape`);

  await visit("narrow-eval", "/eval", "eval-page", "18-narrow-eval.png");
  await page.waitForSelector('[data-testid="suite-card"][data-suite-id="judge-12"]', { timeout: 15000 });

  // DB side effects: real connector OAuth request + default-project canvas bots.
  const pendingOauth = Number(
    psql(`SELECT count(*) FROM requests WHERE project_id='${projectId}' AND kind='oauth' AND status='pending'`, true).trim() ||
      "0",
  );
  const botCount = Number(
    psql(`SELECT count(*) FROM canvas_items WHERE project_id='${projectId}' AND item_type='bot'`, true).trim() || "0",
  );
  assert(pendingOauth >= 1, `expected >=1 pending oauth request in DB, got ${pendingOauth}`);
  assert(botCount >= 4, `expected >=4 canvas bot nodes in DB, got ${botCount}`);
  const dbEvidence = [
    `project_id=${projectId}`,
    `pending_oauth_requests=${pendingOauth}`,
    `canvas_bot_nodes=${botCount}`,
    `-- pending oauth requests --`,
    psql(`SELECT kind, status, payload->>'toolkit' AS toolkit FROM requests WHERE project_id='${projectId}' ORDER BY created_at`),
  ].join("\n");
  writeEvidence("db-evidence.txt", `${dbEvidence}\n`);
  record("db-side-effect", `DB shows ${pendingOauth} pending OAuth request and ${botCount} canvas bot nodes`);

  writeJson("pages-audit.json", {
    viewport: narrowMode ? "1280x900 + 390x844" : "1280x900",
    routes,
    errors,
  });
  collectLogExcerpts();
  summaries.push(...routes.map((route) => ({ name: route.name, urlPath: route.urlPath, overflow: route.overflow.documentOverflow })));
  return { projectId, routes: routes.length, pages: summaries };
}

async function main() {
  if (!webPort) throw new Error("WEB_PORT is not set; run via drive.sh after launch.sh");
  const { module: pw, resolvedFrom } = loadPlaywright();
  const headless = process.env.VERIFY_HEADED !== "1";
  const executablePath = resolveChromiumPath();
  browser = await pw.chromium.launch({ headless, ...(executablePath ? { executablePath } : {}) });
  const browserVersion = browser.version();
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    locale: "zh-CN",
  });
  await installAppHostTransport(context);

  let detail = {};
  if (feature === "publish-atomsdb") {
    detail = await runPublishAtomsdb(context, pw);
  } else if (feature === "eval-or-canvas") {
    detail = await runEvalOrCanvas(context);
  } else if (feature === "pages") {
    detail = await runPages(context);
  } else if (feature === "home-generate-preview") {
    throw new Error(
      "home-generate-preview requires a real or loopback-stand-in LLM Provider (System Provider configured via SYSTEM_LLM_BASE_URL). " +
        "This run uses a placeholder key only (no paid external LLM calls); follow features/home-generate-preview.md.",
    );
  } else if (feature === "iterate-versions") {
    throw new Error(
      "iterate-versions needs new versions/iteration (real or loopback-stand-in LLM Provider, same as home-generate-preview); " +
        "the S1-09 backend restore API exists, but S1-07 has no UI restore control (see features/iterate-versions.md Gotchas).",
    );
  } else if (feature === "hitl-approval-question") {
    throw new Error(
      "hitl-approval-question requires a paused Ticket/Request created by the agent runtime (LLM/tool approval); " +
        "seed or drive that flow separately (see features/hitl-approval-question.md).",
    );
  } else {
    throw new Error(`unknown feature: ${feature}`);
  }

  await context.close();
  await browser.close();
  browser = null;

  const result = {
    feature,
    status: "passed",
    passed: true,
    started_at: startedAt,
    finished_at: new Date().toISOString(),
    web_url: webUrl,
    app_domain: appDomain,
    browser: {
      version: browserVersion,
      headless,
      executable_path: executablePath || "playwright-managed default",
      playwright_module: resolvedFrom,
      viewport: "1280x900",
    },
    transport_stand_in:
      `Playwright context.route maps https://*.${appDomain} to the local uvicorn server with the original Host header (local stand-in for Ingress/DNS/TLS).`,
    steps,
    detail,
  };
  writeJson("result.json", result);
  console.log(`[drive] feature ${feature} passed; evidence in ${evidenceDir}`);
}

try {
  await main();
} catch (err) {
  const message = err && err.stack ? err.stack : String(err);
  console.error(`[drive] FAILED: ${message}`);
  try {
    if (page && !page.isClosed()) {
      await screenshot(page, "failure.png");
      writeEvidence("failure-page.txt", await page.locator("body").innerText());
    }
  } catch {
    // best effort
  }
  try {
    writeEvidence("failure.txt", `${message}\n`);
    writeJson("result.json", {
      feature,
      status: "failed",
      passed: false,
      started_at: startedAt,
      finished_at: new Date().toISOString(),
      feature_args: args,
      steps,
      error: message,
    });
  } catch {
    // best effort
  }
  if (browser) {
    try {
      await browser.close();
    } catch {
      // ignore
    }
  }
  process.exit(1);
}
