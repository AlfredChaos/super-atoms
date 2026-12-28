#!/usr/bin/env node
/**
 * W3-02 UX / responsive / a11y / performance evidence collector.
 *
 * Stand-in note: runs against the built frontend served by `vite preview`
 * (http://127.0.0.1:4173) with `frontend/mock/server.mjs` as the API stand-in
 * (http://127.0.0.1:8787). This is NOT the real local stack; mock state is
 * seeded by mock/server.mjs and the 20+ canvas nodes are created through the
 * mock /api/projects/p_demo/canvas/nodes endpoint. All numbers reported in
 * result.json are measured during this run at the listed viewports.
 *
 * Usage:
 *   cd frontend && pnpm build
 *   node mock/server.mjs &                      # :8787
 *   VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm preview --port 4173 --host 127.0.0.1 &
 *   NODE_PATH=/Users/alfredchaos/.local/lib/node_modules node \
 *     ../docs/implementation/evidence/w3/ux/run_ux_evidence.cjs
 */
const fs = require("node:fs");
const path = require("node:path");
const zlib = require("node:zlib");
const { chromium } = require("playwright");

const OUT_DIR = __dirname;
const SHOTS_DIR = path.join(OUT_DIR, "screens");
const BASE_URL = process.env.BASE_URL || "http://127.0.0.1:4173";
const FRONTEND_DIST = path.resolve(OUT_DIR, "../../../../../frontend/dist");

const VIEWPORTS = [
  { id: "1440x900", width: 1440, height: 900 },
  { id: "1280x800", width: 1280, height: 800 },
  { id: "390x844", width: 390, height: 844 },
];

const ROUTES = [
  { id: "home", path: "/", testid: "home-page" },
  { id: "projects", path: "/projects", testid: "projects-page" },
  { id: "issues", path: "/projects/p_demo/issues", testid: "project-issues-page" },
  { id: "workspace", path: "/projects/p_demo", testid: "workspace-page" },
  { id: "agents", path: "/agents", testid: "agents-page" },
  { id: "skills", path: "/skills", testid: "skills-page" },
  { id: "schedules", path: "/schedules", testid: "schedules-page" },
  { id: "connectors", path: "/connectors", testid: "connectors-page" },
  { id: "console", path: "/console", testid: "console-page" },
  { id: "eval", path: "/eval", testid: "eval-page" },
];

function resolveChromium() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH;
  const candidates = [];
  try {
    const expected = chromium.executablePath();
    if (expected) candidates.push(expected);
  } catch {
    // ignore
  }
  const cache = path.join(process.env.HOME || "", "Library/Caches/ms-playwright");
  if (fs.existsSync(cache)) {
    for (const entry of fs.readdirSync(cache)) {
      if (entry.startsWith("chromium_headless_shell-")) {
        const dir = path.join(cache, entry, "chrome-headless-shell-mac-arm64", "chrome-headless-shell");
        candidates.push(dir);
      }
    }
  }
  const found = candidates.find((candidate) => candidate && fs.existsSync(candidate));
  if (!found) throw new Error("No Chromium executable found; set CHROMIUM_PATH");
  return found;
}

/** In-page a11y / overflow audit. */
function auditInPage() {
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
    if (el.type === "hidden" || el.tagName === "INPUT" && el.type === "hidden") return false;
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
    .map((el) => `${el.tagName.toLowerCase()}${el.type ? `[type=${el.type}]` : ""}${el.getAttribute("data-testid") ? `#${el.getAttribute("data-testid")}` : ""}`);

  const images = [...document.querySelectorAll("img")];
  const imagesMissingAlt = images
    .filter((img) => !img.hasAttribute("alt") || !img.alt.trim())
    .map((img) => img.getAttribute("src") || "(no src)");

  const doc = document.documentElement;
  const body = document.body;
  return {
    unnamedControls,
    unlabeledFields,
    imagesTotal: images.length,
    imagesMissingAlt,
    overflow: {
      scrollWidth: doc.scrollWidth,
      bodyScrollWidth: body ? body.scrollWidth : 0,
      innerWidth: window.innerWidth,
      documentOverflow: doc.scrollWidth > window.innerWidth + 1,
    },
  };
}

async function getBuildBudget() {
  const assetsDir = path.join(FRONTEND_DIST, "assets");
  if (!fs.existsSync(assetsDir)) return null;
  const files = fs
    .readdirSync(assetsDir)
    .filter((name) => name.endsWith(".js"))
    .map((name) => {
      const raw = fs.readFileSync(path.join(assetsDir, name));
      return { name, rawBytes: raw.length, gzipBytes: zlib.gzipSync(raw).length };
    })
    .sort((a, b) => b.rawBytes - a.rawBytes);
  const entry = files.find((file) => /^index-.*\.js$/.test(file.name));
  return {
    entry,
    budget: { entryRawMaxBytes: 500000, entryGzipMaxBytes: 150000 },
    entryWithinBudget: Boolean(
      entry && entry.rawBytes <= 500000 && entry.gzipBytes <= 150000,
    ),
    largestChunks: files.slice(0, 10),
    chunksOver500kB: files.filter((file) => file.rawBytes > 500000).map((file) => file.name),
    filesTabChunks: files
      .filter((file) => /^(FilesTab|CodeViewer|DiffPanel|editor-setup|dist)-/.test(file.name))
      .slice(0, 12),
  };
}

async function seedCanvasNodes(page) {
  return page.evaluate(async () => {
    const projectId = "p_demo";
    const snapRes = await fetch(`/api/projects/${projectId}/canvas`);
    const snap = await snapRes.json();
    let revision = snap.revision;
    const stamp = Date.now();
    for (let index = 0; index < 20; index += 1) {
      const response = await fetch(`/api/projects/${projectId}/canvas/nodes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          base_revision: revision,
          item_type: "card",
          ref_id: `card_bulk_${stamp}_${index}`,
          x: 820 + (index % 5) * 190,
          y: 40 + Math.floor(index / 5) * 130,
          width: 176,
          height: 96,
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(`node seed failed: ${JSON.stringify(body)}`);
      revision = body.revision;
    }
    return { revision, added: 20 };
  });
}

async function main() {
  fs.mkdirSync(SHOTS_DIR, { recursive: true });
  const browser = await chromium.launch({ executablePath: resolveChromium() });
  const result = {
    generated_at: new Date().toISOString(),
    base_url: BASE_URL,
    stand_in:
      "mock: built frontend (vite preview) + frontend/mock/server.mjs API stand-in; not the real backend stack",
    browser: browser.version(),
    viewports: VIEWPORTS.map((viewport) => `${viewport.width}x${viewport.height}`),
    routes: [],
    workspace: {},
    narrow_nav: null,
    reduced_motion: null,
    error_retry: null,
    console_oauth: {},
    build: null,
  };
  const allErrors = [];
  let pageErrorBucket = [];

  const attachErrorListeners = (page, label) => {
    page.on("console", (message) => {
      if (message.type() === "error") {
        pageErrorBucket.push(`${label} console: ${message.text()}`);
      }
    });
    page.on("pageerror", (error) => {
      pageErrorBucket.push(`${label} pageerror: ${error.message}`);
    });
    page.on("response", (response) => {
      if (response.status() >= 400) {
        pageErrorBucket.push(`${label} http ${response.status()}: ${response.url()}`);
      }
    });
  };

  for (const viewport of VIEWPORTS) {
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
    });
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    attachErrorListeners(page, viewport.id);

    for (const route of ROUTES) {
      pageErrorBucket = [];
      await page.goto(`${BASE_URL}${route.path}`, { waitUntil: "domcontentloaded" });
      await page.waitForSelector(`[data-testid="${route.testid}"]`, { timeout: 12000 });
      await page.waitForTimeout(700);
      const audit = await page.evaluate(auditInPage);
      const screenshot = path.join(SHOTS_DIR, `${viewport.id}-${route.id}.png`);
      await page.screenshot({ path: screenshot });
      const entry = {
        viewport: viewport.id,
        route: route.path,
        name: route.id,
        screenshot: path.relative(OUT_DIR, screenshot),
        ...audit,
        console_errors: [...pageErrorBucket],
      };
      if (route.id === "console") {
        const oauth = page.getByTestId("needs-you-oauth-link");
        const oauthVisible = (await oauth.count()) > 0;
        let oauthScreenshot = null;
        if (oauthVisible) {
          await oauth.first().scrollIntoViewIfNeeded();
          await page.waitForTimeout(150);
          oauthScreenshot = path.join(SHOTS_DIR, `${viewport.id}-console-oauth.png`);
          await page.screenshot({ path: oauthScreenshot });
        }
        result.console_oauth[viewport.id] = {
          visible: oauthVisible,
          href: oauthVisible ? await oauth.first().getAttribute("href") : null,
          connectorsLink: (await page.getByTestId("needs-you-oauth-connectors").count()) > 0,
          screenshot: oauthScreenshot ? path.relative(OUT_DIR, oauthScreenshot) : null,
          console_errors: [...pageErrorBucket],
        };
      }
      result.routes.push(entry);
      allErrors.push(...pageErrorBucket);
    }

    // Workspace tabs: files (lazy CodeMirror + language chunks), diff, canvas 20+ nodes.
    pageErrorBucket = [];
    await page.goto(`${BASE_URL}/projects/p_demo`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="workspace-page"]');
    await page.waitForTimeout(300);
    const beforeResources = await page.evaluate(() =>
      performance.getEntriesByType("resource").map((entry) => entry.name.split("/").pop()),
    );
    if (viewport.id === "390x844") {
      await page.getByTestId("narrow-tab-workspace").click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(SHOTS_DIR, "390x844-workspace-workspace-tab.png") });
    }
    await page.getByRole("tab", { name: "文件" }).click();
    await page.waitForSelector('[data-testid="file-viewer"]', { timeout: 12000 });
    await page.waitForSelector(".cm-editor", { timeout: 12000 });
    await page.waitForTimeout(500);
    const filesScreenshot = path.join(SHOTS_DIR, `${viewport.id}-workspace-files.png`);
    await page.screenshot({ path: filesScreenshot });
    const afterResources = await page.evaluate(() =>
      performance.getEntriesByType("resource").map((entry) => entry.name.split("/").pop()),
    );
    const filesAudit = await page.evaluate(auditInPage);
    result.workspace[`${viewport.id}:files`] = {
      screenshot: path.relative(OUT_DIR, filesScreenshot),
      lazyChunksLoadedAfterOpen: afterResources.filter(
        (name) =>
          !beforeResources.includes(name) &&
          /^(FilesTab|CodeViewer|editor-setup|dist)-/.test(name),
      ),
      codeEditorRendered: (await page.locator(".cm-editor").count()) > 0,
      ...filesAudit,
      console_errors: [...pageErrorBucket],
    };
    allErrors.push(...pageErrorBucket);

    if (viewport.id === "1440x900") {
      pageErrorBucket = [];
      await page.getByTestId("files-mode-diff").click();
      await page.waitForSelector('[data-testid="diff-panel"]', { timeout: 12000 });
      await page.waitForSelector('[data-testid="diff-merge-view"] .cm-mergeView', { timeout: 12000 });
      await page.waitForTimeout(500);
      const diffScreenshot = path.join(SHOTS_DIR, `${viewport.id}-workspace-diff.png`);
      await page.screenshot({ path: diffScreenshot });
      result.workspace[`${viewport.id}:diff`] = {
        screenshot: path.relative(OUT_DIR, diffScreenshot),
        diffMergeRendered: (await page.locator('[data-testid="diff-merge-view"] .cm-mergeView').count()) > 0,
        console_errors: [...pageErrorBucket],
      };
      allErrors.push(...pageErrorBucket);
    }

    // Canvas with 20+ nodes (seed via mock API once per viewport; mock keeps nodes).
    pageErrorBucket = [];
    const seeded = await seedCanvasNodes(page);
    const narrowCanvas = viewport.id === "390x844";
    const canvasStart = Date.now();
    await page.getByRole("tab", { name: "画布" }).click();
    if (narrowCanvas) {
      await page.waitForFunction(
        () => document.querySelectorAll('[data-testid="canvas-tab"] [data-testid="canvas-list-item"]').length >= 20,
        null,
        { timeout: 15000 },
      );
    } else {
      // React Flow 12 renders only viewport-visible nodes; fitView brings all
      // 20+ seeded nodes into the viewport so the DOM count reflects them.
      await page.waitForSelector('[data-testid="canvas-tab"] .react-flow__node', { timeout: 15000 });
      await page.getByRole("button", { name: /适应视图/ }).click();
      await page.waitForFunction(
        () => document.querySelectorAll('[data-testid="canvas-tab"] .react-flow__node').length >= 20,
        null,
        { timeout: 15000 },
      );
    }
    const canvasRenderMs = Date.now() - canvasStart;
    await page.waitForTimeout(400);
    const canvasMetrics = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="canvas-tab"]');
      const nodes = root ? root.querySelectorAll(".react-flow__node") : [];
      const listItems = root ? root.querySelectorAll('[data-testid="canvas-list-item"]') : [];
      const imgs = root ? [...root.querySelectorAll("img")] : [];
      return {
        nodeCount: nodes.length + listItems.length,
        flowNodeCount: nodes.length,
        listItemCount: listItems.length,
        iframesInCanvas: root ? root.querySelectorAll("iframe").length : -1,
        videosInCanvas: root ? root.querySelectorAll("video").length : -1,
        imagesInCanvas: imgs.length,
        lazyImagesInCanvas: imgs.filter((img) => img.getAttribute("loading") === "lazy").length,
        imagesWithAlt: imgs.filter((img) => img.alt && img.alt.trim()).length,
      };
    });
    const canvasScreenshot = path.join(SHOTS_DIR, `${viewport.id}-workspace-canvas.png`);
    await page.screenshot({ path: canvasScreenshot });
    const canvasAudit = await page.evaluate(auditInPage);
    result.workspace[`${viewport.id}:canvas`] = {
      screenshot: path.relative(OUT_DIR, canvasScreenshot),
      seededNodesAdded: seeded.added,
      clickTo20NodesRenderedMs: canvasRenderMs,
      ...canvasMetrics,
      ...canvasAudit,
      console_errors: [...pageErrorBucket],
    };
    allErrors.push(...pageErrorBucket);

    await page.close();

    // Narrow nav + keyboard flow at 390x844.
    if (viewport.id === "390x844") {
      pageErrorBucket = [];
      const navPage = await context.newPage();
      navPage.setDefaultTimeout(15000);
      attachErrorListeners(navPage, "narrow-nav");
      await navPage.goto(`${BASE_URL}/console`, { waitUntil: "domcontentloaded" });
      await navPage.waitForSelector('[data-testid="console-page"]');
      const toggle = navPage.getByTestId("narrow-nav-toggle");
      await toggle.focus();
      await navPage.keyboard.press("Enter");
      await navPage.waitForSelector('[data-testid="narrow-nav-drawer"]');
      const openState = await navPage.evaluate(() => ({
        expanded: document.querySelector('[data-testid="narrow-nav-toggle"]')?.getAttribute("aria-expanded"),
        focusInsideDrawerAfterOpen: Boolean(document.querySelector('[data-testid="narrow-nav-drawer"]')?.contains(document.activeElement)),
        navLinks: document.querySelectorAll('[data-testid="narrow-nav-drawer"] a').length,
      }));
      const drawerShot = path.join(SHOTS_DIR, "390x844-console-nav-drawer.png");
      await navPage.screenshot({ path: drawerShot });
      await navPage.keyboard.press("Tab");
      await navPage.keyboard.press("Tab");
      const afterTabs = await navPage.evaluate(() => {
        const drawer = document.querySelector('[data-testid="narrow-nav-drawer"]');
        return {
          focusInsideDrawer: Boolean(drawer && drawer.contains(document.activeElement)),
          activeTag: document.activeElement?.tagName,
          activeLabel: (document.activeElement?.textContent || "").trim().slice(0, 40),
        };
      });
      await navPage.keyboard.press("Escape");
      await navPage.waitForTimeout(150);
      const closed = (await navPage.locator('[data-testid="narrow-nav-drawer"]').count()) === 0;
      result.narrow_nav = {
        screenshot: path.relative(OUT_DIR, drawerShot),
        openedWithEnter: true,
        ...openState,
        afterTwoTabs: afterTabs,
        escapeClosed: closed,
        console_errors: [...pageErrorBucket],
      };
      allErrors.push(...pageErrorBucket);
      await navPage.close();
    }

    await context.close();
  }

  // Reduced-motion check.
  {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    pageErrorBucket = [];
    attachErrorListeners(page, "reduced-motion");
    await page.goto(`${BASE_URL}/projects/p_demo`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="overview-tab"]', { timeout: 12000 });
    await page.waitForTimeout(400);
    const reduced = await page.evaluate(() => {
      const navLink = document.querySelector('[data-testid="app-shell"] a');
      const style = navLink ? window.getComputedStyle(navLink) : null;
      return {
        mediaMatches: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
        avatarsStill: document.querySelectorAll('[data-testid="bot-avatar"][data-still="true"]').length,
        avatarsMoving: document.querySelectorAll('[data-testid="bot-avatar"][data-still="false"]').length,
        sampleTransitionDuration: style ? style.transitionDuration : null,
      };
    });
    result.reduced_motion = { ...reduced, console_errors: [...pageErrorBucket] };
    allErrors.push(...pageErrorBucket);
    await context.close();
  }

  // Error state + retry flow (agents page, first API call returns 500).
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    let failAgents = true;
    await page.route("**/api/projects/p_demo/agents", async (route) => {
      if (failAgents) {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "internal_error", message: "Mock failure for retry evidence" }, request_id: "req_retry" }),
        });
      } else {
        await route.continue();
      }
    });
    await page.goto(`${BASE_URL}/agents`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="agents-page"]');
    await page.getByText("无法加载智能体列表").waitFor({ timeout: 12000 });
    await page.waitForTimeout(200);
    const errorVisible = await page.getByText("无法加载智能体列表").count();
    const retryButton = page.getByRole("button", { name: "重试" });
    const retryVisible = (await retryButton.count()) > 0;
    const errorShot = path.join(SHOTS_DIR, "1440x900-agents-error-retry.png");
    await page.screenshot({ path: errorShot });
    failAgents = false;
    if (retryVisible) await retryButton.first().click();
    await page.waitForSelector('[data-testid="agent-list-item-milo"]', { timeout: 12000 });
    const agentsLoaded = await page.locator('[data-testid^="agent-list-item-"]').count();
    result.error_retry = {
      screenshot: path.relative(OUT_DIR, errorShot),
      errorStateVisible: errorVisible > 0,
      retryButtonVisible: retryVisible,
      agentsAfterRetry: agentsLoaded,
    };
    await context.close();
  }

  result.build = await getBuildBudget();
  result.summary = {
    routes_checked: result.routes.length,
    routes_with_overflow: result.routes.filter((route) => route.overflow.documentOverflow).length,
    routes_with_console_or_http_errors: result.routes.filter(
      (route) => route.console_errors.length > 0,
    ).length,
    unnamed_controls_total: result.routes.reduce(
      (sum, route) => sum + route.unnamedControls.length,
      0,
    ),
    unlabeled_fields_total: result.routes.reduce(
      (sum, route) => sum + route.unlabeledFields.length,
      0,
    ),
    images_missing_alt_total: result.routes.reduce(
      (sum, route) => sum + route.imagesMissingAlt.length,
      0,
    ),
    workspace_a11y_totals: {
      unnamedControls: Object.values(result.workspace).reduce(
        (sum, entry) => sum + (entry.unnamedControls?.length ?? 0),
        0,
      ),
      unlabeledFields: Object.values(result.workspace).reduce(
        (sum, entry) => sum + (entry.unlabeledFields?.length ?? 0),
        0,
      ),
      imagesMissingAlt: Object.values(result.workspace).reduce(
        (sum, entry) => sum + (entry.imagesMissingAlt?.length ?? 0),
        0,
      ),
    },
    workspace_checks_with_errors: Object.entries(result.workspace)
      .filter(([, entry]) => entry.console_errors.length > 0)
      .map(([key]) => key),
    all_page_errors: allErrors,
  };

  fs.writeFileSync(path.join(OUT_DIR, "result.json"), `${JSON.stringify(result, null, 2)}\n`);
  console.log(
    JSON.stringify(
      {
        routes_checked: result.summary.routes_checked,
        overflow_routes: result.summary.routes_with_overflow,
        route_errors: result.summary.routes_with_console_or_http_errors,
        all_page_errors: allErrors.length,
        unnamed_controls: result.summary.unnamed_controls_total,
        unlabeled_fields: result.summary.unlabeled_fields_total,
        images_missing_alt: result.summary.images_missing_alt_total,
        workspace: Object.fromEntries(
          Object.entries(result.workspace).map(([key, value]) => [
            key,
            {
              errors: value.console_errors.length,
              ...(key.endsWith(":canvas")
                ? {
                    nodes: value.nodeCount,
                    ms: value.clickTo20NodesRenderedMs,
                    iframes: value.iframesInCanvas,
                    videos: value.videosInCanvas,
                    lazyImages: value.lazyImagesInCanvas,
                  }
                : {}),
              ...(key.endsWith(":files")
                ? {
                    lazyChunks: value.lazyChunksLoadedAfterOpen,
                    codeEditorRendered: value.codeEditorRendered,
                  }
                : {}),
            },
          ]),
        ),
        narrow_nav: result.narrow_nav,
        reduced_motion: result.reduced_motion,
        error_retry: result.error_retry,
        console_oauth: result.console_oauth,
        build: result.build
          ? {
              entry: result.build.entry,
              entryWithinBudget: result.build.entryWithinBudget,
              chunksOver500kB: result.build.chunksOver500kB,
            }
          : null,
      },
      null,
      2,
    ),
  );
  await browser.close();
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
