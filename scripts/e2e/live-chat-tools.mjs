// W7 phase B (casual chat streaming/markdown) + phase C (Milo real tool calls).
// Fresh anonymous owner, 1440x900. Keeps LLM usage to 3 chat turns + 1 tool turn.
//   node scripts/e2e/live-chat-tools.mjs
import fs from "node:fs";
import path from "node:path";

import {
  BASE,
  EVIDENCE_DIR,
  bodyText,
  createRecorder,
  fetchJson,
  goto,
  launchBrowser,
  openFreshPage,
  shot,
  sleep,
} from "./lib.mjs";

const rec = createRecorder("chat-tools-checks.json");
const browser = await launchBrowser();
const { context, page, logs } = await openFreshPage(browser);

const MARKDOWN_RAW_PATTERNS = [
  { name: "bold-asterisks", re: /\*\*[^*\n]+\*\*/ },
  { name: "underscore-bold", re: /__[^_\n]+__/ },
  { name: "heading-hash", re: /(^|\n)#{1,6}\s/ },
  { name: "bullet-dash", re: /(^|\n)\s*[-*]\s+\S/ },
  { name: "backtick-fence", re: /```/ },
];

async function chatSnapshot() {
  return page.evaluate(() => {
    const messages = [...document.querySelectorAll("[data-message-role]")].map((el) => ({
      id: (el.getAttribute("data-testid") || "").replace(/^message-/, ""),
      role: el.getAttribute("data-message-role"),
      status: el.getAttribute("data-message-status"),
      streaming: el.getAttribute("data-streaming") === "true",
      text: el.innerText.replace(/\u00a0/g, " ").trim(),
    }));
    const bot = messages.filter((m) => m.role === "bot").at(-1) ?? null;
    const caret = Boolean(document.querySelector('[data-testid="streaming-caret"]'));
    const cards = [...document.querySelectorAll("[data-card-kind]")].map((el) => ({
      kind: el.getAttribute("data-card-kind"),
      text: el.innerText.slice(0, 200),
    }));
    return {
      bot,
      caret,
      botCount: messages.filter((m) => m.role === "bot").length,
      userCount: messages.filter((m) => m.role === "user").length,
      cards,
      decisionTextVisible:
        document.body.innerText.includes("准入决策") || document.body.innerText.includes("Milo 决策卡片"),
      noPolicyRuleText: document.body.innerText.includes("当前策略没有匹配规则"),
      runningIndicator: Boolean(document.querySelector('[data-testid="running-indicator"]')),
      stopButton: Boolean(document.querySelector('[aria-label="停止当前运行"]')),
    };
  });
}

async function sendAndObserve(text, { timeoutMs = 120000, sampleMs = 120 } = {}) {
  const before = await chatSnapshot();
  const beforeIds = new Set(
    await page.evaluate(() => [...document.querySelectorAll("[data-message-role]")].map((el) => el.getAttribute("data-testid"))),
  );
  const textarea = page.locator('textarea[placeholder="继续和 Milo 说…"]').first();
  await textarea.waitFor({ timeout: 15000 });
  await textarea.fill(text);
  const sendButton = page.locator('[data-testid="chat-pane"] [aria-label="发送消息"]').first();
  await sendButton.waitFor({ timeout: 10000 });
  const t0 = Date.now();
  await sendButton.click();

  const samples = [];
  let firstTextAt = null;
  let firstBotSeenAt = null;
  let caretSeen = false;
  let lastBotText = "";
  let distinctLengths = [];
  let final = null;
  let userMessageSeenAt = null;

  while (Date.now() - t0 < timeoutMs) {
    const snap = await page.evaluate(() => {
      const all = [...document.querySelectorAll("[data-message-role]")];
      const botEls = all.filter((el) => el.getAttribute("data-message-role") === "bot");
      const lastBot = botEls.at(-1);
      const userEls = all.filter((el) => el.getAttribute("data-message-role") === "user");
      const lastUser = userEls.at(-1);
      return {
        total: all.length,
        botCount: botEls.length,
        lastBotId: lastBot?.getAttribute("data-testid") ?? null,
        lastBotStatus: lastBot?.getAttribute("data-message-status") ?? null,
        lastBotStreaming: lastBot?.getAttribute("data-streaming") === "true",
        lastBotText: lastBot ? lastBot.innerText.replace(/\u00a0/g, " ").trim() : "",
        lastBotHasMarkdown: Boolean(lastBot?.querySelector('[data-testid="markdown"]')),
        caret: Boolean(document.querySelector('[data-testid="streaming-caret"]')),
        lastUserId: lastUser?.getAttribute("data-testid") ?? null,
        thinking: Boolean(document.querySelector('[data-testid="message-thinking"]')),
      };
    });
    const now = Date.now();
    if (!userMessageSeenAt && snap.lastUserId && !beforeIds.has(snap.lastUserId)) {
      userMessageSeenAt = now - t0;
      samples.push({ at: now - t0, event: "user-message-rendered" });
    }
    const isNewBot = snap.lastBotId && !beforeIds.has(snap.lastBotId) && snap.botCount > before.botCount;
    if (isNewBot) {
      if (!firstBotSeenAt) {
        firstBotSeenAt = now - t0;
        samples.push({ at: now - t0, event: "bot-message-first-appears", status: snap.lastBotStatus, streaming: snap.lastBotStreaming });
      }
      if (snap.lastBotText.length > 0 && firstTextAt === null) {
        firstTextAt = now - t0;
        samples.push({ at: now - t0, event: "first-nonempty-text", length: snap.lastBotText.length });
      }
      if (snap.caret && !caretSeen) {
        caretSeen = true;
        samples.push({ at: now - t0, event: "streaming-caret-seen" });
      }
      if (snap.lastBotText !== lastBotText) {
        lastBotText = snap.lastBotText;
        if (!distinctLengths.includes(lastBotText.length)) {
          distinctLengths.push(lastBotText.length);
          samples.push({ at: now - t0, event: "text-length", length: lastBotText.length });
        }
      }
      if (snap.lastBotStatus === "completed" && !snap.lastBotStreaming && snap.lastBotText.length > 0) {
        final = snap;
        break;
      }
      if (snap.lastBotStatus === "failed") {
        final = snap;
        break;
      }
      void snap.total;
    }
    await sleep(sampleMs);
  }

  if (!final) {
    const snap = await chatSnapshot();
    final = {
      lastBotId: snap.bot?.id ?? null,
      lastBotStatus: snap.bot?.status ?? null,
      lastBotStreaming: snap.bot?.streaming ?? null,
      lastBotText: snap.bot?.text ?? "",
      timedOut: true,
    };
  }

  const finalText = await page.evaluate((botId) => {
    const el = botId ? document.querySelector(`[data-testid="${botId}"]`) : null;
    if (!el) return null;
    const md = el.querySelector('[data-testid="markdown"]');
    const body = el.innerText.replace(/\u00a0/g, " ").trim();
    // Strip the author/status header lines (name, role, time) by taking markdown text when present.
    const mdText = md ? md.innerText.replace(/\u00a0/g, " ").trim() : body;
    return { bodyText: body, markdownText: mdText, renderedMarkdownCount: el.querySelectorAll('[data-testid="markdown"]').length };
  }, final.lastBotId);

  const cardKindsInChat = await page.evaluate(() =>
    [...document.querySelectorAll('[data-testid="chat-pane"] [data-card-kind]')].map((el) => el.getAttribute("data-card-kind")),
  );
  const chatText = await page.locator('[data-testid="chat-pane"]').innerText();
  const renderedMarkdown = finalText?.markdownText ?? final.lastBotText ?? "";
  const rawMarkers = MARKDOWN_RAW_PATTERNS.filter((p) => p.re.test(renderedMarkdown)).map((p) => p.name);
  const result = {
    prompt: text,
    elapsedMs: Date.now() - t0,
    userMessageSeenAtMs: userMessageSeenAt,
    firstBotSeenAtMs: firstBotSeenAt,
    firstTextAtMs: firstTextAt,
    caretSeen,
    distinctTextLengths: distinctLengths,
    streamingIncremental: distinctLengths.length >= 2,
    botCountBefore: before.botCount,
    botCountAfter: await page.locator('[data-testid="chat-pane"] [data-message-role="bot"]').count(),
    finalStatus: final.lastBotStatus,
    finalStreaming: final.lastBotStreaming,
    timedOut: Boolean(final.timedOut),
    finalBotId: final.lastBotId,
    finalText: finalText?.markdownText ?? final.lastBotText,
    rawMarkdownMarkers: rawMarkers,
    cardKindsInChat,
    decisionTextVisible: chatText.includes("准入决策"),
    noPolicyRuleText: chatText.includes("当前策略没有匹配规则"),
    samples: samples.slice(0, 80),
  };
  rec.record("chat-turn", `sent: ${text.slice(0, 40)}`, result);
  return result;
}

try {
  await goto(page, "/", '[data-testid="home-page"]');
  await sleep(600);
  const session = await fetchJson(page, "/api/session");
  const projectId = session.body?.default_project_id ?? null;
  rec.record("owner", "fresh anonymous owner", { projectId });

  await goto(page, `/projects/${projectId}/workspace`, '[data-testid="workspace-page"]');
  await page.waitForSelector('[data-testid="chat-pane"]', { timeout: 15000 });
  await sleep(900);
  await shot(page, EVIDENCE_DIR, "chat-00-workspace-start.png");

  // ---------- B: casual conversation ----------
  const hello = await sendAndObserve("你好");
  await sleep(400);
  await shot(page, EVIDENCE_DIR, "chat-01-hello.png");

  const weather = await sendAndObserve("今天天气怎么样", { timeoutMs: 90000 });
  await sleep(400);
  await shot(page, EVIDENCE_DIR, "chat-02-weather.png");

  const joke = await sendAndObserve("给我讲个笑话", { timeoutMs: 90000 });
  await sleep(400);
  await shot(page, EVIDENCE_DIR, "chat-03-joke.png");

  // conversation title / project meta after chat
  const conversations = await fetchJson(page, `/api/projects/${projectId}/conversations?limit=100`);
  rec.record("chat-conversations", "conversations after casual chat", {
    items: (conversations.body?.items ?? conversations.body ?? []).map((c) => ({
      id: c.id,
      title: c.title,
      updated_at: c.updated_at,
      created_at: c.created_at,
    })),
  });

  // ---------- C: Milo tool calls ----------
  const projectsBefore = await fetchJson(page, "/api/projects?limit=100");
  const idsBefore = new Set((projectsBefore.body?.items ?? []).map((p) => p.id));
  rec.record("tool-projects-before", "projects before tool prompt", {
    count: (projectsBefore.body?.items ?? []).length,
    names: (projectsBefore.body?.items ?? []).map((p) => p.name),
  });

  const apiMark = logs.apiCalls.length;
  const toolPrompt =
    "请调用工具完成两件事：1) 创建一个项目，名称为「咖啡店官网改版」，简介为「为社区咖啡店改版的官网，突出菜单与到店信息」；2) 在该项目下创建 3 个 issues：设计首页视觉稿、实现菜单页面、上线检查，并让后两个 issue 依赖前一个。";
  const toolTurn = await sendAndObserve(toolPrompt, { timeoutMs: 180000, sampleMs: 250 });
  await sleep(1500);
  await shot(page, EVIDENCE_DIR, "tool-01-chat-reply.png");

  const toolCards = await page.evaluate(() =>
    [...document.querySelectorAll("[data-card-kind]")].map((el) => ({
      kind: el.getAttribute("data-card-kind"),
      text: el.innerText.slice(0, 400),
    })),
  );
  const mutationCalls = logs.apiCalls
    .slice(apiMark)
    .filter((c) => c.method !== "GET")
    .map((c) => ({ method: c.method, url: c.url.replace(BASE, ""), status: c.status }));

  const projectsAfter = await fetchJson(page, "/api/projects?limit=100");
  const newProject = (projectsAfter.body?.items ?? []).find((p) => !idsBefore.has(p.id)) ?? null;
  let newProjectDetail = null;
  let issues = [];
  let dag = null;
  if (newProject) {
    newProjectDetail = (await fetchJson(page, `/api/projects/${newProject.id}`)).body;
    const issuesRes = await fetchJson(page, `/api/projects/${newProject.id}/issues?limit=200`);
    issues = issuesRes.body?.items ?? issuesRes.body ?? [];
    dag = (await fetchJson(page, `/api/projects/${newProject.id}/issues?view=dag&limit=200`)).body;
  }
  rec.record("tool-result", "Milo tool prompt turn + project/issue state", {
    toolTurnSummary: {
      elapsedMs: toolTurn.elapsedMs,
      finalStatus: toolTurn.finalStatus,
      finalText: toolTurn.finalText,
      streamingIncremental: toolTurn.streamingIncremental,
      rawMarkdownMarkers: toolTurn.rawMarkdownMarkers,
    },
    toolCardsInChat: toolCards,
    mutationCalls,
    newProject: newProject
      ? { id: newProject.id, name: newProject.name, description: newProject.description, key: newProject.key }
      : null,
    newProjectDetail: newProjectDetail
      ? { name: newProjectDetail.name, description: newProjectDetail.description, status: newProjectDetail.status }
      : null,
    issues: issues.map((i) => ({
      id: i.id,
      identifier: i.identifier ?? i.key ?? null,
      title: i.title,
      status: i.status,
      depends_on: i.depends_on_issue_ids ?? i.depends_on ?? i.dependencies ?? null,
    })),
    dagSummary: dag ? { nodes: dag.nodes?.length ?? null, edges: dag.edges?.length ?? null, keys: Object.keys(dag) } : null,
  });

  // Visit projects list + new project detail (board + DAG) for visual evidence.
  await goto(page, "/projects", '[data-testid="projects-page"]');
  await sleep(800);
  await shot(page, EVIDENCE_DIR, "tool-02-projects-list.png");
  if (newProject) {
    await goto(page, `/projects/${newProject.id}`, '[data-testid="project-detail-page"]');
    await sleep(1000);
    await shot(page, EVIDENCE_DIR, "tool-03-project-detail.png");
    const detailText = await bodyText(page);
    const dagTab = page.getByRole("tab", { name: /依赖图/ }).first();
    let dagOpened = false;
    if (await dagTab.count()) {
      await dagTab.click();
      await sleep(900);
      dagOpened = (await page.locator('[data-testid="issues-dag"]').count()) > 0;
      await shot(page, EVIDENCE_DIR, "tool-04-issues-dag.png");
      await page.getByRole("tab", { name: /看板/ }).first().click().catch(() => {});
      await sleep(600);
      await shot(page, EVIDENCE_DIR, "tool-05-issues-board.png");
    }
    rec.record("tool-project-page", "project detail page for tool-created project", {
      dagOpened,
      boardCount: await page.locator('[data-testid="issues-board"]').count(),
      backgroundText: await page.locator('[data-testid="project-background-text"]').first().innerText().catch(() => null),
      textSample: detailText.slice(0, 600),
    });
  }

  const errors = {
    consoleErrors: logs.consoleErrors,
    pageErrors: logs.pageErrors,
    httpErrors: logs.httpErrors,
    requestFailures: logs.requestFailures,
    sseAborts: logs.sseAborts.length,
  };
  rec.record("errors", "console/page/http errors during chat+tools", {
    consoleErrorCount: logs.consoleErrors.length,
    pageErrorCount: logs.pageErrors.length,
    httpErrorCount: logs.httpErrors.length,
    requestFailureCount: logs.requestFailures.length,
    consoleErrors: logs.consoleErrors,
    pageErrors: logs.pageErrors,
    httpErrors: logs.httpErrors,
    requestFailures: logs.requestFailures,
  });

  rec.flush(EVIDENCE_DIR, {
    finishedAt: new Date().toISOString(),
    projectId,
    conversationTitle: (conversations.body?.items ?? [])[0]?.title ?? null,
    newProjectId: newProject?.id ?? null,
  });
  console.log("CHAT+TOOLS DONE");
} catch (error) {
  console.error("[w7] FAILED", error);
  try {
    await shot(page, EVIDENCE_DIR, "chat-failure.png");
    fs.writeFileSync(path.join(EVIDENCE_DIR, "chat-failure-body.txt"), await bodyText(page));
  } catch {}
  rec.record("failure", String(error?.stack || error));
  rec.flush(EVIDENCE_DIR, { failed: true });
  process.exitCode = 1;
} finally {
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
}
