// W7 supplemental: seed a project + 3 issues + dependencies through the live API
// in a fresh anonymous owner, then verify the Issues board and DAG render (and
// capture visual evidence). No LLM calls.
//   node scripts/e2e/live-seeded-issues.mjs
import fs from "node:fs";
import path from "node:path";

import {
  EVIDENCE_DIR,
  VISUAL_DIR,
  createRecorder,
  goto,
  launchBrowser,
  openFreshPage,
  shot,
  sleep,
} from "./lib.mjs";

const rec = createRecorder("seeded-issues-checks.json");
const browser = await launchBrowser();
const { context, page, logs } = await openFreshPage(browser);

async function api(pageRef, method, url, body, idempotencyKey) {
  return pageRef.evaluate(
    async ({ method: m, url: u, body: b, key }) => {
      const headers = { "content-type": "application/json" };
      if (key) headers["Idempotency-Key"] = key;
      const response = await fetch(u, {
        method: m,
        headers,
        credentials: "include",
        body: b === undefined ? undefined : JSON.stringify(b),
      });
      let json = null;
      try {
        json = await response.json();
      } catch {}
      return { status: response.status, body: json };
    },
    { method, url, body, key: idempotencyKey },
  );
}

try {
  await goto(page, "/", '[data-testid="home-page"]');
  await sleep(600);
  const projectRes = await api(page, "POST", "/api/projects", {
    name: "DAG 验证项目",
    description: "用于 W7 证据验证的项目：检查 Issues 看板与依赖图渲染，以及项目详情页展示。",
    priority: "P1",
    tags: ["qa", "dag"],
  }, crypto.randomUUID());
  rec.record("create-project", "POST /api/projects", { status: projectRes.status, project: projectRes.body });
  if (projectRes.status >= 400 || !projectRes.body?.id) throw new Error(`create project failed: ${JSON.stringify(projectRes)}`);
  const projectId = projectRes.body.id;

  const issuesRes = [];
  const a = await api(page, "POST", `/api/projects/${projectId}/issues`, {
    title: "设计首页视觉稿",
    description: "输出首页视觉稿与组件规范",
    priority: "high",
  });
  issuesRes.push(a);
  if (!a.body?.id) throw new Error(`create issue A failed: ${JSON.stringify(a)}`);
  const b = await api(page, "POST", `/api/projects/${projectId}/issues`, {
    title: "实现菜单页面",
    description: "按视觉稿实现菜单页面",
    priority: "medium",
    depends_on: [a.body.id],
  });
  issuesRes.push(b);
  const c = await api(page, "POST", `/api/projects/${projectId}/issues`, {
    title: "上线检查",
    description: "发布前检查",
    priority: "medium",
    depends_on: [a.body.id],
  });
  issuesRes.push(c);
  rec.record("create-issues", "POST /api/projects/{id}/issues x3 with dependencies", {
    statuses: issuesRes.map((r) => r.status),
    issues: issuesRes.map((r) => ({
      id: r.body?.id,
      identifier: r.body?.identifier ?? r.body?.key,
      title: r.body?.title,
      depends_on: r.body?.depends_on ?? r.body?.depends_on_issue_ids ?? r.body?.dependencies ?? null,
    })),
  });

  await goto(page, "/projects", '[data-testid="projects-page"]');
  await sleep(1000);
  await shot(page, VISUAL_DIR, "07-projects-seeded-1440x900.png");
  await shot(page, EVIDENCE_DIR, "ui-seeded-projects-list.png");

  await goto(page, `/projects/${projectId}`, '[data-testid="project-detail-page"]');
  await page.waitForSelector('[data-testid="issues-board"]', { timeout: 15000 });
  await sleep(700);
  await shot(page, VISUAL_DIR, "08-project-detail-seeded-1440x900.png");
  await shot(page, EVIDENCE_DIR, "ui-seeded-project-board.png");

  const dagTab = page.getByRole("tab", { name: /依赖图/ }).first();
  const dagStart = Date.now();
  await dagTab.click();
  let dagRendered = false;
  try {
    await page.waitForSelector('[data-testid="issues-dag"]', { timeout: 20000 });
    dagRendered = true;
  } catch {}
  const dagWaitMs = Date.now() - dagStart;
  await sleep(1200);
  await shot(page, EVIDENCE_DIR, "ui-seeded-project-dag.png");
  await shot(page, VISUAL_DIR, "09-project-dag-1440x900.png");
  const dagInfo = await page.evaluate(() => {
    const root = document.querySelector('[data-testid="issues-dag"]');
    const flow = document.querySelector('[data-testid="issues-dag-flow"]');
    return {
      dagPresent: Boolean(root),
      flowPresent: Boolean(flow),
      dagEmpty: Boolean(document.querySelector('[data-testid="issues-dag-empty"]')),
      layerLabels: [...document.querySelectorAll('[data-testid="dag-layer-label"]')].map((el) => el.innerText.trim()),
      nodeCount: flow?.querySelectorAll(".react-flow__node").length ?? null,
      edgeCount: flow?.querySelectorAll(".react-flow__edge").length ?? null,
      text: root?.innerText?.slice(0, 600) ?? null,
      spinnerText: document.body.innerText.includes("正在渲染依赖图"),
    };
  });
  rec.record("dag-render", "Issues DAG tab render timing and DOM", {
    dagRendered,
    dagWaitMs,
    ...dagInfo,
  });

  rec.record("errors", "console/page/http errors during seeded issues run", {
    consoleErrors: logs.consoleErrors,
    pageErrors: logs.pageErrors,
    httpErrors: logs.httpErrors,
    requestFailures: logs.requestFailures,
  });
  rec.flush(EVIDENCE_DIR, { finishedAt: new Date().toISOString(), projectId });
  console.log("SEEDED ISSUES DONE");
} catch (error) {
  console.error("[w7] FAILED", error);
  try {
    await shot(page, EVIDENCE_DIR, "seeded-failure.png");
  } catch {}
  rec.record("failure", String(error?.stack || error));
  rec.flush(EVIDENCE_DIR, { failed: true });
  process.exitCode = 1;
} finally {
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
}
