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

  // /eval placeholder
  await page.goto(`${webUrl}/eval`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-testid="eval-page"]', { timeout: 15000 });
  const evalText = await page.locator('[data-testid="eval-page"]').innerText();
  assert(evalText.includes("评测"), `eval page heading missing: ${evalText}`);
  assert(evalText.includes("暂无评测运行"), `eval placeholder text mismatch: ${evalText}`);
  await screenshot(page, "01-eval-placeholder.png");
  writeEvidence("eval-page.txt", `${evalText}\n`);
  record("eval-placeholder", "/eval renders documented placeholder 暂无评测运行");

  // workspace canvas tab placeholder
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
  const canvasText = await page.locator('[data-testid="canvas-tab"]').innerText();
  assert(canvasText.includes("画布占位"), `canvas placeholder text mismatch: ${canvasText}`);
  assert(canvasText.includes("W2-F1"), `canvas placeholder should mention W2-F1: ${canvasText}`);
  const reactFlowNodes = await page.locator('[data-testid="canvas-tab"] .react-flow__node').count();
  assert(reactFlowNodes >= 2, `expected ReactFlow placeholder nodes, got ${reactFlowNodes}`);
  await screenshot(page, "02-canvas-placeholder.png");
  writeEvidence("canvas-tab.txt", `${canvasText}\n`);
  record("canvas-placeholder", `workspace 画布 tab renders documented W2-F1 placeholder with ${reactFlowNodes} ReactFlow nodes`, {
    projectId,
    reactFlowNodes,
  });

  // DB side-effect evidence for the real UI bootstrap.
  const ownerCount = Number(psql("SELECT count(*) FROM owners", true).trim() || "0");
  const projectsOut = psql("SELECT id, key, name, is_default FROM projects ORDER BY created_at").trim();
  const templateCount = Number(psql("SELECT count(*) FROM agent_definitions WHERE is_template", true).trim() || "0");
  const ownersOut = `count\n${ownerCount}`;
  const templatesOut = `count\n${templateCount}`;
  const dbEvidence = [
    `-- owners created by UI bootstrap --`,
    ownersOut,
    `-- projects owned --`,
    projectsOut,
    `-- seeded agent templates --`,
    templatesOut,
  ].join("\n");
  writeEvidence("db-evidence.txt", `${dbEvidence}\n`);
  assert(ownerCount >= 1, `expected >=1 owner row after UI bootstrap, got ${ownerCount}`);
  assert(projectsOut.includes("|SA|"), `expected default project key SA, got: ${projectsOut}`);
  assert(templateCount === 4, `expected 4 seeded agent templates, got ${templateCount}`);
  record("db-side-effect", `DB shows ${ownerCount} owner(s), default project SA and ${templateCount} seeded agent templates`);

  collectLogExcerpts();
  return { projectId, reactFlowNodes };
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
