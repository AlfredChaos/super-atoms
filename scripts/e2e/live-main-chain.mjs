// W7 phase A: real-LLM main chain on the live deployment.
// Fresh anonymous owner -> Home prompt -> Milo streaming -> Nova/Pip activity ->
// eval_report/verified preview card -> preview tab iframe -> publish -> public
// app + atomsdb persistence -> project name/description/conversation title +
// reload persistence. Polls DOM and API, snapshots screenshots at transitions.
//   node scripts/e2e/live-main-chain.mjs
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

const PROMPT = process.env.W7_MAIN_PROMPT || "做一个极简的待办清单网页应用，可以添加、勾选完成、删除，刷新后仍然保留";
const MAX_WAIT_MS = Number(process.env.W7_MAIN_TIMEOUT_MS || 780000);
const rec = createRecorder("main-chain-checks.json");
const browser = await launchBrowser();
const { context, page, logs } = await openFreshPage(browser);

const MARKDOWN_RAW_PATTERNS = [
  { name: "bold-asterisks", re: /\*\*[^*\n]+\*\*/ },
  { name: "underscore-bold", re: /__[^_\n]+__/ },
  { name: "heading-hash", re: /(^|\n)#{1,6}\s/ },
  { name: "bullet-dash", re: /(^|\n)\s*[-*]\s+\S/ },
  { name: "backtick-fence", re: /```/ },
];

const streaming = {
  firstBotSeenAtMs: null,
  firstTextAtMs: null,
  caretSeen: false,
  distinctLengths: [],
  maxTextLength: 0,
  rawMarkdownText: null,
  rawMarkdownMarkers: null,
};
const timeline = [];
let lastDomSignature = "";
let lastActivitySignature = "";
let lastApiSignature = "";
let verifiedAt = null;
const apiTimeline = [];
const activityTransitions = [];
const cardKindTransitions = [];
const avatarStatesSeen = new Set();
let decisionCardEverVisible = false;
let decisionTextEverVisible = false;
let streamingShotTaken = false;
let midStreamShotTaken = false;
let activityShotTaken = false;
let activityDoneShotTaken = false;
const cardShotsTaken = new Set();
let periodicShotCount = 0;
let lastPeriodicAt = 0;

function markTimeline(kind, detail, ts) {
  const entry = { atMs: ts, kind, detail };
  timeline.push(entry);
  console.log(`[w7] ${kind} @${ts}ms: ${typeof detail === "string" ? detail : JSON.stringify(detail).slice(0, 160)}`);
}

async function readDomState() {
  return page.evaluate(() => {
    const norm = (s) => (s || "").replace(/\u00a0/g, " ").trim();
    const allMessages = [...document.querySelectorAll("[data-message-role]")];
    const botEls = allMessages.filter((el) => el.getAttribute("data-message-role") === "bot");
    const lastBot = botEls.at(-1) ?? null;
    const chatPane = document.querySelector('[data-testid="chat-pane"]');
    const cards = [...document.querySelectorAll("[data-card-kind]")].map((el) => {
      const r = el.getBoundingClientRect();
      const chain = [];
      let node = el.parentElement;
      while (node && node !== document.body) {
        chain.push(`${node.tagName.toLowerCase()}${node.getAttribute("data-testid") ? `[${node.getAttribute("data-testid")}]` : ""}${node.getAttribute("role") ? `(role=${node.getAttribute("role")})` : ""}`);
        node = node.parentElement;
      }
      return {
        kind: el.getAttribute("data-card-kind"),
        state: el.getAttribute("data-card-state"),
        inChat: Boolean(chatPane?.contains(el)),
        testid: el.getAttribute("data-testid"),
        cardId: el.getAttribute("data-card-id"),
        visible: r.width > 0 && r.height > 0,
        box: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
        chain: chain.slice(0, 6),
        text: norm(el.innerText).slice(0, 700),
      };
    });
    const activities = [...document.querySelectorAll('[data-testid="activity-card"]')].map((el) => {
      const steps = [...el.querySelectorAll('[data-testid="activity-step"]')].map((step) => ({
        index: step.getAttribute("data-step-index"),
        status: step.getAttribute("data-step-status"),
        text: norm(step.innerText).slice(0, 200),
      }));
      const progress = el.querySelector('[data-testid="activity-progress"]');
      return {
        agentKey: el.getAttribute("data-agent-key"),
        status: el.getAttribute("data-activity-status"),
        ticketId: el.getAttribute("data-ticket-id"),
        assignmentId: el.getAttribute("data-assignment-id"),
        header: norm(el.querySelector('[data-testid="activity-card-header"]')?.innerText),
        statusLabel: norm(el.querySelector('[data-testid="activity-status"]')?.innerText),
        stepCount: steps.length,
        steps,
        progressData: progress?.getAttribute("data-progress"),
        hasToggleAll: Boolean(el.querySelector('[data-testid="activity-toggle-all"]')),
      };
    });
    const avatars = [...document.querySelectorAll('[data-testid="bot-avatar"]')].map((el) => ({
      agent: el.getAttribute("data-agent"),
      state: el.getAttribute("data-state"),
    }));
    const botText = lastBot ? norm(lastBot.innerText) : "";
    const mdEl = lastBot?.querySelector('[data-testid="markdown"]');
    const headerName = lastBot ? norm(lastBot.querySelector("span")?.innerText) : "";
    let markdownText = mdEl ? norm(mdEl.innerText) : "";
    return {
      botCount: botEls.length,
      userCount: allMessages.filter((el) => el.getAttribute("data-message-role") === "user").length,
      lastBotId: lastBot?.getAttribute("data-testid") ?? null,
      lastBotStatus: lastBot?.getAttribute("data-message-status") ?? null,
      lastBotStreaming: lastBot?.getAttribute("data-streaming") === "true",
      lastBotText: botText,
      lastBotHeaderName: headerName,
      markdownText,
      markdownRendered: Boolean(mdEl),
      caret: Boolean(document.querySelector('[data-testid="streaming-caret"]')),
      thinking: Boolean(document.querySelector('[data-testid="message-thinking"]')),
      cards,
      activities,
      avatars,
      runningIndicator: Boolean(document.querySelector('[data-testid="running-indicator"]')),
      stoppingIndicator: Boolean(document.querySelector('[data-testid="stopping-indicator"]')),
      stopButton: Boolean(document.querySelector('[aria-label="停止当前运行"]')),
      composerDisabled: Boolean(document.querySelector('[data-testid="chat-pane"] textarea')?.disabled),
      chatText: norm(chatPane?.innerText || "").slice(0, 4000),
      bodyHasDecision: (chatPane?.innerText || "").includes("准入决策"),
      bodyHasPolicyFallback: (chatPane?.innerText || "").includes("当前策略没有匹配规则"),
      workspaceTabs: [...document.querySelectorAll('[data-testid="workspace-tabs"] [role="tab"]')].map((el) => ({
        text: norm(el.innerText),
        selected: el.getAttribute("aria-selected") === "true",
      })),
      versionTreeText: norm(document.querySelector('[data-testid="version-tree"]')?.innerText || "").slice(0, 600),
      overviewVersion: norm(document.querySelector('[data-testid="overview-current-version"]')?.innerText || ""),
      teamBots: [...document.querySelectorAll('[data-testid="bot-roster"] [data-testid^="bot-"]')].map((el) => ({
        testid: el.getAttribute("data-testid"),
        text: norm(el.innerText).slice(0, 120),
      })),
    };
  });
}

async function readApiState(projectId, conversationId) {
  const [overview, project, cards, versions, decisions, conversations] = await Promise.all([
    fetchJson(page, `/api/projects/${projectId}/overview?conversation_id=${conversationId}`),
    fetchJson(page, `/api/projects/${projectId}`),
    fetchJson(page, `/api/projects/${projectId}/cards?conversation_id=${conversationId}&limit=200`),
    fetchJson(page, `/api/projects/${projectId}/versions?limit=100`),
    fetchJson(page, `/api/projects/${projectId}/decisions?limit=20`),
    fetchJson(page, `/api/projects/${projectId}/conversations?limit=100`),
  ]);
  const ov = overview.body ?? {};
  const runSteps = ov.run_steps ?? [];
  const byAgent = {};
  for (const step of runSteps) {
    const key = step.agent_key || "unknown";
    byAgent[key] ??= { total: 0, maxStepIndex: 0, statuses: {}, titles: [] };
    byAgent[key].total += 1;
    byAgent[key].maxStepIndex = Math.max(byAgent[key].maxStepIndex, Number(step.step_index) || 0);
    const status = step.status || "unknown";
    byAgent[key].statuses[status] = (byAgent[key].statuses[status] ?? 0) + 1;
    if (byAgent[key].titles.length < 60) byAgent[key].titles.push(`${step.step_index}:${step.title}:${status}`);
  }
  const projectBody = project.body ?? {};
  const versionItems = (versions.body?.items ?? []).map((v) => ({
    id: v.id,
    number: v.number,
    status: v.status,
    eval_score: v.eval_score ?? null,
    verified_at: v.verified_at ?? null,
    summary: v.summary ?? null,
  }));
  return {
    overviewStatus: overview.status,
    projectStatus: project.status,
    cardsStatus: cards.status,
    versionsStatus: versions.status,
    decisionsStatus: decisions.status,
    conversationsStatus: conversations.status,
    overview: {
      runStepCount: runSteps.length,
      byAgent,
      lastSteps: runSteps.slice(-8),
      needsYou: (ov.needs_you ?? []).length ?? null,
      headVersion: ov.head_version ?? null,
      published: ov.published ?? null,
      recentActivity: (ov.recent_activity ?? []).slice(0, 10),
    },
    project: {
      id: projectBody.id,
      name: projectBody.name,
      description: projectBody.description ?? null,
      status: projectBody.status,
    },
    cards: (cards.body?.items ?? []).map((c) => ({ id: c.id, kind: c.kind, state: c.state, created_at: c.created_at })),
    versions: versionItems,
    decisions: {
      status: decisions.status,
      count: (decisions.body?.items ?? []).length,
      outcomes: (decisions.body?.items ?? []).map((d) => ({
        outcome: d.outcome,
        mode: d.mode,
        model: d.model,
        reason: (d.reason ?? "").slice(0, 180),
        created_at: d.created_at,
      })),
    },
    conversations: (conversations.body?.items ?? []).map((c) => ({
      id: c.id,
      title: c.title,
      updated_at: c.updated_at,
    })),
  };
}

function summarizeDom(dom) {
  return {
    botCount: dom.botCount,
    lastBotId: dom.lastBotId,
    lastBotStatus: dom.lastBotStatus,
    lastBotStreaming: dom.lastBotStreaming,
    lastBotLen: dom.lastBotText.length,
    caret: dom.caret,
    cards: dom.cards.map((c) => `${c.kind}:${c.state}`),
    activities: dom.activities.map((a) => `${a.agentKey}:${a.status}:${a.stepCount}`),
    runningIndicator: dom.runningIndicator,
    stopButton: dom.stopButton,
    overviewVersion: dom.overviewVersion,
  };
}

async function writeFailureArtifacts(name) {
  try {
    await shot(page, EVIDENCE_DIR, `${name}.png`);
    fs.writeFileSync(path.join(EVIDENCE_DIR, `${name}-body.txt`), await bodyText(page));
  } catch {}
}

try {
  // ---------- Home submit ----------
  await goto(page, "/", '[data-testid="home-page"]');
  await sleep(700);
  await shot(page, EVIDENCE_DIR, "main-01-home.png");
  await page.locator("#home-prompt").fill(PROMPT);
  const t0 = Date.now();
  await page.getByRole("button", { name: "发送需求" }).click();
  await page.waitForURL(/\/projects\/[^/]+\/workspace\?conversation=/, { timeout: 30000 });
  await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 30000 });
  const url = new URL(page.url());
  const projectId = url.pathname.split("/")[2];
  const conversationId = url.searchParams.get("conversation");
  markTimeline("submitted", { url: page.url(), projectId, conversationId }, Date.now() - t0);
  await sleep(500);
  await shot(page, EVIDENCE_DIR, "main-02-workspace-submitted.png");

  const pagesAtStart = context.pages().length;
  let lastApiAt = 0;
  let finalDom = null;
  let finalApi = null;
  let terminalReason = "timeout";
  let terminalAt = 0;
  let sawVerified = false;
  let sawFailure = false;

  while (Date.now() - t0 < MAX_WAIT_MS) {
    const elapsed = Date.now() - t0;
    let dom = null;
    try {
      dom = await readDomState();
    } catch (error) {
      markTimeline("dom-read-error", String(error?.message || error), elapsed);
      await sleep(1000);
      continue;
    }

    // Streaming samples for the first bot reply (first message in this conversation).
    if (dom.botCount > 0) {
      if (streaming.firstBotSeenAtMs === null) {
        streaming.firstBotSeenAtMs = elapsed;
        markTimeline("milo-bot-appears", { status: dom.lastBotStatus, streaming: dom.lastBotStreaming }, elapsed);
      }
      if (dom.lastBotText.length > 0 && streaming.firstTextAtMs === null) {
        streaming.firstTextAtMs = elapsed;
        markTimeline("milo-first-text", { length: dom.lastBotText.length, preview: dom.markdownText.slice(0, 80) }, elapsed);
      }
      if (dom.caret) streaming.caretSeen = true;
      if (dom.lastBotText.length !== streaming.maxTextLength) {
        streaming.maxTextLength = dom.lastBotText.length;
        if (!streaming.distinctLengths.includes(dom.lastBotText.length)) {
          streaming.distinctLengths.push(dom.lastBotText.length);
        }
      }
      if (dom.markdownText && !streaming.rawMarkdownText && dom.lastBotStatus === "completed") {
        streaming.rawMarkdownText = dom.markdownText;
        streaming.rawMarkdownMarkers = MARKDOWN_RAW_PATTERNS.filter((p) => p.re.test(dom.markdownText)).map((p) => p.name);
      }
      if (!streamingShotTaken && dom.lastBotText.length > 0 && dom.lastBotStatus === "processing") {
        streamingShotTaken = true;
        await shot(page, EVIDENCE_DIR, "main-03-milo-streaming.png").catch(() => {});
        markTimeline("shot-streaming", `len=${dom.lastBotText.length}`, elapsed);
      }
      if (!midStreamShotTaken && dom.lastBotText.length > 80 && dom.lastBotStatus === "processing") {
        midStreamShotTaken = true;
        await shot(page, EVIDENCE_DIR, "main-03b-milo-streaming-mid.png").catch(() => {});
      }
    }

    // Avatar animation states
    for (const avatar of dom.avatars) {
      if (avatar.state && !avatarStatesSeen.has(`${avatar.agent}:${avatar.state}`)) {
        avatarStatesSeen.add(`${avatar.agent}:${avatar.state}`);
      }
    }

    // Activity transitions
    const actSig = JSON.stringify(dom.activities.map((a) => ({ k: a.agentKey, s: a.status, n: a.stepCount, h: a.header, steps: a.steps.map((s) => `${s.index}:${s.status}`) })));
    if (actSig !== lastActivitySignature) {
      lastActivitySignature = actSig;
      activityTransitions.push({
        atMs: elapsed,
        signature: dom.activities.map((a) => ({
          agentKey: a.agentKey,
          status: a.status,
          stepCount: a.stepCount,
          header: a.header,
          statusLabel: a.statusLabel,
          progressData: a.progressData,
          stepStatuses: a.steps.map((s) => `${s.index}:${s.status}`),
        })),
      });
      if (!activityShotTaken && dom.activities.length > 0) {
        activityShotTaken = true;
        await shot(page, EVIDENCE_DIR, "main-04-activity-running.png").catch(() => {});
        markTimeline("shot-activity", dom.activities.map((a) => `${a.agentKey}:${a.status}:${a.stepCount}`).join(","), elapsed);
      }
      if (!activityDoneShotTaken && dom.activities.some((a) => a.status === "done" && a.stepCount > 0)) {
        activityDoneShotTaken = true;
        await shot(page, EVIDENCE_DIR, "main-04b-activity-done.png").catch(() => {});
      }
    }

    // Cards transitions
    const cardKindsSig = dom.cards.map((c) => `${c.kind}:${c.state}`).join(",");
    if (cardKindTransitions.length === 0 || cardKindTransitions.at(-1).signature !== cardKindsSig) {
      cardKindTransitions.push({
        atMs: elapsed,
        signature: cardKindsSig,
        kinds: dom.cards.map((c) => ({ kind: c.kind, state: c.state, inChat: c.inChat, text: c.text.slice(0, 160) })),
      });
      if (cardKindsSig) {
        markTimeline("cards-changed", cardKindsSig, elapsed);
      }
      const newKinds = dom.cards.filter((c) => !cardShotsTaken.has(c.kind));
      for (const card of newKinds) {
        cardShotsTaken.add(card.kind);
        await shot(page, EVIDENCE_DIR, `main-05-card-${card.kind}.png`).catch(() => {});
      }
    }
    if (dom.cards.some((c) => c.kind === "decision" && c.inChat)) decisionCardEverVisible = true;
    if (dom.bodyHasDecision) decisionTextEverVisible = true;

    // DOM signature logging
    const domSig = JSON.stringify(summarizeDom(dom));
    if (domSig !== lastDomSignature) {
      lastDomSignature = domSig;
      const compact = summarizeDom(dom);
      markTimeline("dom-state", compact, elapsed);
    }

    // Periodic screenshots
    if (elapsed - lastPeriodicAt > 75000) {
      lastPeriodicAt = elapsed;
      periodicShotCount += 1;
      await shot(page, EVIDENCE_DIR, `main-periodic-${String(periodicShotCount).padStart(2, "0")}.png`).catch(() => {});
    }

    // API polls every 5s
    if (elapsed - lastApiAt >= 5000) {
      lastApiAt = elapsed;
      try {
        const api = await readApiState(projectId, conversationId);
        const sig = JSON.stringify({
          o: api.overview.byAgent,
          c: api.cards.map((c) => `${c.kind}:${c.state}`),
          v: api.versions.map((v) => `${v.number}:${v.status}:${v.eval_score}`),
          p: [api.project.name, api.project.description],
          t: api.conversations.map((c) => c.title),
          d: api.decisions.count,
        });
        if (sig !== lastApiSignature) {
          lastApiSignature = sig;
          apiTimeline.push({
            atMs: elapsed,
            overview: api.overview,
            project: api.project,
            cards: api.cards,
            versions: api.versions,
            decisions: api.decisions,
            conversations: api.conversations,
            statuses: {
              overview: api.overviewStatus,
              cards: api.cardsStatus,
              versions: api.versionsStatus,
              decisions: api.decisionsStatus,
            },
          });
          markTimeline("api-state", {
            runSteps: api.overview.runStepCount,
            byAgent: Object.fromEntries(Object.entries(api.overview.byAgent).map(([k, v]) => [k, `${v.total}/max${v.maxStepIndex}/${JSON.stringify(v.statuses)}`])),
            versions: api.versions.map((v) => `V${v.number}:${v.status}:${v.eval_score}`),
            cards: api.cards.map((c) => c.kind),
            project: `${api.project.name} | ${(api.project.description || "").slice(0, 40)}`,
            conversations: api.conversations.map((c) => c.title),
            decisions: api.decisions.count,
          }, elapsed);
        }
        finalApi = api;

        // Terminal checks
        const verified = api.versions.some((v) => v.status === "verified");
        const failedVersion = api.versions.some((v) => v.status === "failed");
        const failedMessage = dom.lastBotStatus === "failed";
        const systemProblem = dom.cards.some((c) => c.kind === "system_problem");
        const running = dom.runningIndicator || dom.stopButton || dom.activities.some((a) => a.status === "working");
        if (verified) {
          if (!sawVerified) {
            sawVerified = true;
            verifiedAt = elapsed;
          }
          if (!running && dom.cards.some((c) => c.kind === "preview")) {
            terminalReason = "verified-and-preview-card";
            terminalAt = elapsed;
            finalDom = dom;
            break;
          }
        }
        if ((failedMessage || (systemProblem && !running)) && !sawVerified) {
          if (!sawFailure) {
            sawFailure = true;
            markTimeline("failure-detected", { failedMessage, systemProblem, running }, elapsed);
          }
          if (!running) {
            terminalReason = failedMessage ? "message-failed" : "system-problem";
            terminalAt = elapsed;
            finalDom = dom;
            break;
          }
        }
        // Give verified runs a couple of extra polls if UI hasn't caught up yet.
        if (sawVerified && verifiedAt !== null && elapsed - verifiedAt > 45000) {
          terminalReason = "verified-timeout-ui";
          finalDom = dom;
          terminalAt = elapsed;
          break;
        }
        void failedVersion;
      } catch (error) {
        markTimeline("api-poll-error", String(error?.message || error), elapsed);
      }
    }

    const interval = elapsed < 30000 ? 250 : elapsed < 90000 ? 1000 : 2000;
    await sleep(interval);
  }

  const totalElapsed = Date.now() - t0;
  if (!finalDom) finalDom = await readDomState();
  if (!finalApi) finalApi = await readApiState(projectId, conversationId);
  markTimeline("terminal", { terminalReason, terminalAt, totalElapsed }, totalElapsed);
  await shot(page, EVIDENCE_DIR, "main-06-terminal.png");

  const chatBotRaw = finalDom.chatText;
  rec.record("main-chain-result", "main chain terminal state", {
    prompt: PROMPT,
    projectId,
    conversationId,
    url: page.url(),
    terminalReason,
    totalElapsedMs: totalElapsed,
    terminalAtMs: terminalAt,
    finalLastBotStatus: finalDom.lastBotStatus,
    finalLastBotText: finalDom.lastBotText,
    finalMarkdownText: finalDom.markdownText,
    finalBotHeaderName: finalDom.lastBotHeaderName,
    streaming: {
      firstBotSeenAtMs: streaming.firstBotSeenAtMs,
      firstTextAtMs: streaming.firstTextAtMs,
      caretSeen: streaming.caretSeen,
      distinctTextLengths: streaming.distinctLengths,
      incremental: streaming.distinctLengths.length >= 2,
      rawMarkdownMarkers: streaming.rawMarkdownMarkers,
    },
    cards: finalDom.cards.map((c) => ({ kind: c.kind, state: c.state, inChat: c.inChat, testid: c.testid, text: c.text })),
    activities: finalDom.activities,
    decisionCardEverVisible,
    decisionTextEverVisible,
    bodyHasDecisionAtEnd: finalDom.bodyHasDecision,
    bodyHasPolicyFallback: finalDom.bodyHasPolicyFallback,
    runningIndicator: finalDom.runningIndicator,
    stoppingIndicator: finalDom.stoppingIndicator,
    stopButton: finalDom.stopButton,
    composerDisabled: finalDom.composerDisabled,
    workspaceTabs: finalDom.workspaceTabs,
    overviewVersionText: finalDom.overviewVersion,
    versionTreeText: finalDom.versionTreeText,
    avatarStatesSeen: [...avatarStatesSeen],
    project: finalApi.project,
    versions: finalApi.versions,
    apiRunSteps: finalApi.overview.runSteps ?? finalApi.overview.runStepCount,
    apiByAgent: finalApi.overview.byAgent,
    apiNeedsYou: finalApi.overview.needsYou,
    apiPublished: finalApi.overview.published,
    apiCards: finalApi.cards,
    apiDecisions: finalApi.decisions,
    apiConversations: finalApi.conversations,
    pagesOpenedDuringRun: context.pages().length,
    pagesAtStart,
    chatSample: chatBotRaw.slice(0, 800),
  });

  // ---------- Refresh persistence (before preview/publish) ----------
  const beforeReload = await readDomState();
  const beforeReloadApi = await readApiState(projectId, conversationId);
  await shot(page, EVIDENCE_DIR, "main-10-before-reload.png");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 30000 });
  await sleep(3000);
  const afterReload = await readDomState();
  const afterReloadApi = await readApiState(projectId, conversationId);
  await shot(page, EVIDENCE_DIR, "main-10-after-reload.png");
  const summarizeSteps = (api) =>
    Object.fromEntries(
      Object.entries(api.overview.byAgent).map(([k, v]) => [k, { total: v.total, maxStepIndex: v.maxStepIndex, statuses: v.statuses }]),
    );
  rec.record("reload-persistence", "step counts / terminal state before vs after reload", {
    before: {
      overviewText: beforeReload.overviewVersion,
      versionTreeText: beforeReload.versionTreeText,
      cards: beforeReload.cards.map((c) => `${c.kind}:${c.state}`),
      activities: beforeReload.activities.map((a) => `${a.agentKey}:${a.status}:${a.stepCount}`),
      activitySteps: beforeReload.activities.map((a) => a.steps.map((s) => `${s.index}:${s.status}:${s.text.slice(0, 40)}`)),
      activityHeaders: beforeReload.activities.map((a) => ({ agentKey: a.agentKey, status: a.status, header: a.header, visibleSteps: a.stepCount })),
      runningIndicator: beforeReload.runningIndicator,
      stopButton: beforeReload.stopButton,
      composerDisabled: beforeReload.composerDisabled,
      lastBotStatus: beforeReload.lastBotStatus,
      lastBotTextLen: beforeReload.lastBotText.length,
      botCount: beforeReload.botCount,
      runSteps: beforeReloadApi.overview.runStepCount,
      byAgent: summarizeSteps(beforeReloadApi),
      versions: beforeReloadApi.versions.map((v) => `${v.number}:${v.status}:${v.eval_score}`),
    },
    after: {
      overviewText: afterReload.overviewVersion,
      versionTreeText: afterReload.versionTreeText,
      cards: afterReload.cards.map((c) => `${c.kind}:${c.state}`),
      activities: afterReload.activities.map((a) => `${a.agentKey}:${a.status}:${a.stepCount}`),
      activitySteps: afterReload.activities.map((a) => a.steps.map((s) => `${s.index}:${s.status}:${s.text.slice(0, 40)}`)),
      activityHeaders: afterReload.activities.map((a) => ({ agentKey: a.agentKey, status: a.status, header: a.header, visibleSteps: a.stepCount })),
      runningIndicator: afterReload.runningIndicator,
      stopButton: afterReload.stopButton,
      composerDisabled: afterReload.composerDisabled,
      lastBotStatus: afterReload.lastBotStatus,
      lastBotTextLen: afterReload.lastBotText.length,
      botCount: afterReload.botCount,
      runSteps: afterReloadApi.overview.runStepCount,
      byAgent: summarizeSteps(afterReloadApi),
      versions: afterReloadApi.versions.map((v) => `${v.number}:${v.status}:${v.eval_score}`),
      bodyText: (await bodyText(page)).slice(0, 1200),
    },
    // Completed activity groups start collapsed after reload, so DOM step rows
    // are not rendered; compare the header step counts ("已处理 N 步") instead.
    stepCountShrank:
      afterReloadApi.overview.runStepCount < beforeReloadApi.overview.runStepCount ||
      afterReload.activities.reduce((n, a) => n + a.stepCount, 0) < beforeReload.activities.reduce((n, a) => n + a.stepCount, 0),
    headerStepCountsShrank: (() => {
      const parse = (list) =>
        list.map((a) => ({ agentKey: a.agentKey, steps: Number((a.header.match(/已处理\s*(\d+)\s*步/) || [0, 0])[1]) }));
      const beforeCounts = parse(beforeReload.activities);
      const afterCounts = parse(afterReload.activities);
      return beforeCounts.some((b) => {
        const a = afterCounts.find((x) => x.agentKey === b.agentKey);
        return !a || a.steps < b.steps;
      });
    })(),
    headerStepCountsBefore: beforeReload.activities.map((a) => ({ agentKey: a.agentKey, header: a.header })),
    headerStepCountsAfter: afterReload.activities.map((a) => ({ agentKey: a.agentKey, header: a.header })),
    visibleStepRowsBefore: beforeReload.activities.reduce((n, a) => n + a.stepCount, 0),
    visibleStepRowsAfter: afterReload.activities.reduce((n, a) => n + a.stepCount, 0),
    ghostRunningAfterReload: afterReload.runningIndicator || afterReload.stopButton || afterReload.activities.some((a) => a.status === "working"),
    pageTextMentionsRunning: (await bodyText(page)).includes("运行中 · 新消息会排队"),
  });

  // ---------- Project name / description / conversation title auto-generation ----------
  const nameTimeline = [];
  let nameState = null;
  for (let i = 0; i < 24; i += 1) {
    const [projectRes, convRes] = await Promise.all([
      fetchJson(page, `/api/projects/${projectId}`),
      fetchJson(page, `/api/projects/${projectId}/conversations?limit=100`),
    ]);
    const p = projectRes.body ?? {};
    const convs = convRes.body?.items ?? [];
    const snap = {
      atMs: Date.now() - t0,
      projectName: p.name,
      projectDescription: p.description ?? null,
      conversationTitles: convs.map((c) => c.title),
    };
    const sig = JSON.stringify([snap.projectName, snap.projectDescription, snap.conversationTitles]);
    if (nameTimeline.length === 0 || nameTimeline.at(-1).sig !== sig) {
      nameTimeline.push({ ...snap, sig });
      console.log(`[w7] name-state @${snap.atMs}ms: ${snap.projectName} | ${String(snap.projectDescription).slice(0, 60)} | ${snap.conversationTitles.join(",")}`);
    }
    nameState = snap;
    const generated =
      p.name && p.name !== "未命名项目" &&
      convs.length > 0 &&
      convs.every((c) => c.title && !/^(新会话\s*\d*|主聊天)$/.test(c.title));
    if (generated && i >= 3) break;
    if (i === 23) break;
    await sleep(5000);
  }
  for (const entry of nameTimeline) delete entry.sig;
  const projectDetailRes = await fetchJson(page, `/api/projects/${projectId}`);
  const convRes = await fetchJson(page, `/api/projects/${projectId}/conversations?limit=100`);
  const projectDetail = projectDetailRes.body ?? {};
  const conversations = convRes.body?.items ?? [];
  await goto(page, `/projects/${projectId}`, '[data-testid="project-detail-page"]');
  await sleep(1200);
  await shot(page, EVIDENCE_DIR, "main-11-project-detail.png");
  const projectDetailPage = {
    url: page.url(),
    backgroundText: await page.locator('[data-testid="project-background-text"]').first().innerText().catch(() => null),
    metaText: await page.locator('[data-testid="project-meta"]').first().innerText().catch(() => null),
    pageText: (await bodyText(page)).slice(0, 900),
  };
  rec.record("auto-generated-names", "project name / long description / conversation title after completion", {
    projectName: projectDetail.name,
    projectDescription: projectDetail.description ?? null,
    descriptionLength: (projectDetail.description || "").length,
    conversationTitles: conversations.map((c) => ({ id: c.id, title: c.title })),
    nameTimeline,
    projectDetailPage,
    titleGenerated:
      projectDetail.name !== "未命名项目" &&
      conversations.length > 0 &&
      conversations.every((c) => c.title && !/^(新会话\s*\d*|主聊天)$/.test(c.title)),
    descriptionGenerated: Boolean(projectDetail.description && projectDetail.description.trim().length > 20),
  });

  // ---------- Preview tab + publish + atomsdb ----------
  const verifiedVersion = finalApi.versions.find((v) => v.status === "verified") ?? null;
  const previewCard = finalDom.cards.find((c) => c.kind === "preview") ?? null;
  const previewResult = {
    verifiedVersion,
    previewCardPresent: Boolean(previewCard),
    verifiedVersionCardText: previewCard?.text ?? null,
    reached: false,
  };

  if (verifiedVersion) {
    await goto(page, `/projects/${projectId}/workspace?conversation=${conversationId}`, '[data-testid="workspace-page"]');
    await sleep(1500);
    const pagesBeforePreview = context.pages().length;
    // Open preview directly from the workspace tab (no publish required).
    const previewTabBtn = page.locator('[data-testid="workspace-tabs"] [role="tab"]').filter({ hasText: "预览" }).first();
    await previewTabBtn.click();
    await page.waitForSelector('[data-testid="preview-tab"]', { timeout: 15000 });
    let iframeSeen = false;
    try {
      await page.waitForSelector('[data-testid="preview-iframe"]', { timeout: 45000 });
      iframeSeen = true;
    } catch {
      iframeSeen = false;
    }
    await sleep(2500);
    await shot(page, EVIDENCE_DIR, "main-12-preview-tab.png");
    const iframeInfo = await page.evaluate(() => {
      const iframe = document.querySelector('[data-testid="preview-iframe"]');
      const frameWrap = document.querySelector('[data-testid="preview-frame-wrap"]');
      const badge = document.querySelector('[data-testid="version-status-badge"]');
      return {
        iframePresent: Boolean(iframe),
        iframeSrc: iframe?.getAttribute("src") ?? null,
        frameWrapPresent: Boolean(frameWrap),
        badgeText: badge?.innerText?.trim() ?? null,
        linkError: document.querySelector('[data-testid="preview-link-error"]')?.innerText?.trim() ?? null,
        loadingText: document.querySelector('[data-testid="preview-link-loading"]')?.innerText?.trim() ?? null,
        notVerifiedText: document.querySelector('[data-testid="preview-not-verified"]')?.innerText?.trim() ?? null,
        previewTabText: document.querySelector('[data-testid="preview-tab"]')?.innerText?.slice(0, 1200) ?? null,
      };
    });
    let frameBodyText = null;
    let frameControls = null;
    if (iframeSeen) {
      const frame = page.frameLocator('[data-testid="preview-iframe"]');
      await frame.locator("body").waitFor({ state: "visible", timeout: 30000 }).catch(() => {});
      await sleep(2000);
      frameBodyText = await frame.locator("body").innerText().catch(() => null);
      frameControls = await frame
        .locator("body")
        .evaluate((body) => ({
          inputs: body.querySelectorAll("input, textarea").length,
          buttons: body.querySelectorAll("button").length,
          checkboxes: body.querySelectorAll('input[type="checkbox"]').length,
          textSample: body.innerText.slice(0, 600),
        }))
        .catch(() => null);
      await shot(page, EVIDENCE_DIR, "main-12-preview-tab.png");
    }
    previewResult.reached = true;
    previewResult.iframe = iframeInfo;
    previewResult.frameBodyText = frameBodyText;
    previewResult.frameControls = frameControls;
    previewResult.pagesBefore = pagesBeforePreview;
    previewResult.pagesAfter = context.pages().length;
    previewResult.openedNewPage = context.pages().length !== pagesBeforePreview;
    rec.record("preview-tab", "preview tab embeds iframe directly from workspace tab", previewResult);

    // Publish through the PreviewTab publish panel.
    const publishPanel = page.locator('[data-testid="publish-panel"]').first();
    await publishPanel.scrollIntoViewIfNeeded();
    await sleep(500);
    const publishBtn = page.locator('[data-testid="publish-submit"]').first();
    const publishDisabled = await publishBtn.isDisabled().catch(() => null);
    const publishDisabledReason = await page
      .locator('[data-testid="publish-disabled-reason"]')
      .first()
      .innerText()
      .catch(() => null);
    let publishedUrl = null;
    let publishError = null;
    if (publishDisabled === false) {
      await publishBtn.click();
      try {
        await page.waitForSelector('[data-testid="published-link"]', { timeout: 90000 });
        publishedUrl = await page.locator('[data-testid="published-link"]').first().innerText().catch(() => null);
        if (!publishedUrl) {
          publishedUrl = await page.locator('[data-testid="published-link"]').first().getAttribute("href").catch(() => null);
        }
        const href = await page.locator('[data-testid="published-link"] a, a[data-testid="published-link"]').first().getAttribute("href").catch(() => null);
        if (href) publishedUrl = href;
      } catch {
        publishError = await page.locator('[data-testid="publish-error"]').first().innerText().catch(() => null);
      }
    }
    await shot(page, EVIDENCE_DIR, "main-13-published-panel.png");
    const publishPanelText = await publishPanel.innerText().catch(() => null);
    const publishPublishedState = await page
      .locator('[data-testid="published-state"]')
      .first()
      .innerText()
      .catch(() => null);
    rec.record("publish", "publish verified version to public URL", {
      publishDisabled,
      publishDisabledReason,
      publishedUrl,
      publishError,
      publishPublishedState,
      publishPanelText: (publishPanelText || "").slice(0, 1200),
    });

    if (publishedUrl) {
      // Open the public link in a new page within the same fresh owner context.
      const appPage = await context.newPage();
      const appLogs = { consoleErrors: [], pageErrors: [], httpErrors: [], appApiCalls: [] };
      appPage.on("console", (m) => {
        if (m.type() === "error") appLogs.consoleErrors.push(m.text());
      });
      appPage.on("pageerror", (e) => appLogs.pageErrors.push(String(e?.message || e)));
      appPage.on("response", (r) => {
        if (r.status() >= 400) appLogs.httpErrors.push({ status: r.status(), url: r.url() });
        if (r.url().includes("/api/apps") || r.url().endsWith("/sdk.js")) {
          appLogs.appApiCalls.push({ status: r.status(), method: r.request().method(), url: r.url() });
        }
      });
      const nav = await appPage.goto(publishedUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
      await sleep(2000);
      await shot(appPage, EVIDENCE_DIR, "main-14-published-app.png");
      const appBefore = await appPage.locator("body").innerText();

      // Exercise the todo app UI + persistence (write -> reload -> still there).
      const todoProbe = { added: false, toggled: false, persistedAfterReload: false, text: null, controls: null, notes: [] };
      try {
        const firstInput = appPage.locator('input[type="text"]:visible, input:not([type]):visible, textarea:visible').first();
        if (await firstInput.count()) {
          await firstInput.fill("W7 持久化验证待办");
          await firstInput.press("Enter");
          await sleep(600);
          let body = await appPage.locator("body").innerText();
          if (!body.includes("W7 持久化验证待办")) {
            const addBtn = appPage
              .getByRole("button", { name: /添加|新增|Add|\+/i })
              .first();
            if (await addBtn.count()) {
              await addBtn.click();
              await sleep(700);
              body = await appPage.locator("body").innerText();
            } else {
              todoProbe.notes.push("no add button found after Enter");
            }
          }
          todoProbe.added = body.includes("W7 持久化验证待办");
          await shot(appPage, EVIDENCE_DIR, "main-14b-published-todo-added.png");
          const checkbox = appPage.locator('input[type="checkbox"]').first();
          if (await checkbox.count()) {
            const wasChecked = await checkbox.isChecked().catch(() => false);
            await checkbox.click({ force: true }).catch(() => {});
            await sleep(500);
            const nowChecked = await checkbox.isChecked().catch(() => !wasChecked);
            todoProbe.toggled = nowChecked !== wasChecked;
          }
          await appPage.reload({ waitUntil: "domcontentloaded" });
          await sleep(1800);
          const bodyAfterReload = await appPage.locator("body").innerText();
          todoProbe.persistedAfterReload = bodyAfterReload.includes("W7 持久化验证待办");
          await shot(appPage, EVIDENCE_DIR, "main-14c-published-todo-after-reload.png");
          todoProbe.text = bodyAfterReload.slice(0, 600);
          todoProbe.controls = await appPage.evaluate(() => ({
            inputs: document.querySelectorAll("input, textarea").length,
            buttons: document.querySelectorAll("button").length,
            checkboxes: document.querySelectorAll('input[type="checkbox"]').length,
          }));
        } else {
          todoProbe.notes.push("no text input found in published app");
        }
      } catch (error) {
        todoProbe.notes.push(`todo UI probe error: ${error?.message || error}`);
      }

      // Raw atomsdb write -> reload -> read + identity probe (real SDK vs bundled shim).
      const atomsdb = { present: false };
      try {
        atomsdb.present = await appPage.evaluate(() => typeof window.atomsdb === "object" && window.atomsdb !== null);
        if (atomsdb.present) {
          atomsdb.identity = await appPage.evaluate(() => {
            const api = window.atomsdb;
            const out = { keys: Object.keys(api || {}), methods: {} };
            for (const key of ["get", "set", "remove", "list", "batch"]) {
              const fn = api?.[key];
              out.methods[key] = typeof fn === "function" ? String(fn).slice(0, 300) : null;
            }
            out.sourceLooksLocalStorage = Object.values(out.methods).some((s) => s && s.includes("localStorage"));
            out.clientId = api?.clientId ?? null;
            out.namespace = api?.namespace ?? api?.appId ?? null;
            return out;
          });
          const probeKey = `w7-probe:${Date.now()}`;
          atomsdb.probeKey = probeKey;
          atomsdb.written = await appPage.evaluate(async (key) => {
            await window.atomsdb.set(key, { from: "w7-live-e2e", at: new Date().toISOString() });
            return window.atomsdb.get(key);
          }, probeKey);
          await appPage.reload({ waitUntil: "domcontentloaded" });
          await sleep(1500);
          atomsdb.afterReload = await appPage.evaluate(async (key) => ({
            value: await window.atomsdb.get(key),
            listLength: (await window.atomsdb.list("w7-probe:")).length,
          }), probeKey);
        }
      } catch (error) {
        atomsdb.error = String(error?.message || error);
      }

      // Cross-context check: a brand-new browser context (no shared localStorage)
      // only sees the todo if persistence reached the server-side atomsdb.
      let freshContextSeesTodo = null;
      let freshContextError = null;
      try {
        const freshContext = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
        const freshPage = await freshContext.newPage();
        await freshPage.goto(publishedUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
        await sleep(2000);
        const freshBody = await freshPage.locator("body").innerText();
        freshContextSeesTodo = freshBody.includes("W7 持久化验证待办");
        await shot(freshPage, EVIDENCE_DIR, "main-14d-published-fresh-context.png");
        await freshContext.close();
      } catch (error) {
        freshContextError = String(error?.message || error);
      }

      rec.record("published-app", "public URL opened; todo UI + atomsdb persistence", {
        publishedUrl,
        status: nav?.status() ?? null,
        appBeforeText: appBefore.slice(0, 500),
        todoProbe,
        atomsdb,
        freshContextSeesTodo,
        freshContextError,
        appErrors: {
          consoleErrors: appLogs.consoleErrors,
          pageErrors: appLogs.pageErrors,
          httpErrors: appLogs.httpErrors,
          appApiCalls: appLogs.appApiCalls,
        },
      });
      await appPage.close().catch(() => {});
    } else {
      rec.record("published-app", "skipped: no published URL", {});
    }
  } else {
    rec.record("preview-tab", "not reached: no verified version", { verifiedVersion: null });
  }

  // ---------- Final naming recheck (after preview/publish time) ----------
  try {
    const [finalProjectRes, finalConvRes] = await Promise.all([
      fetchJson(page, `/api/projects/${projectId}`),
      fetchJson(page, `/api/projects/${projectId}/conversations?limit=100`),
    ]);
    const fp = finalProjectRes.body ?? {};
    rec.record("final-names", "project description/title state after preview/publish", {
      elapsedMs: Date.now() - t0,
      projectName: fp.name,
      projectDescription: fp.description ?? null,
      conversationTitles: (finalConvRes.body?.items ?? []).map((c) => c.title),
    });
  } catch (error) {
    rec.record("final-names", "recheck failed", { error: String(error?.message || error) });
  }

  // ---------- Final errors ----------
  rec.record("errors", "console/page/http errors across main chain run", {
    consoleErrorCount: logs.consoleErrors.length,
    pageErrorCount: logs.pageErrors.length,
    httpErrorCount: logs.httpErrors.length,
    requestFailureCount: logs.requestFailures.length,
    sseAbortCount: logs.sseAborts.length,
    consoleErrors: logs.consoleErrors,
    pageErrors: logs.pageErrors,
    httpErrors: logs.httpErrors,
    requestFailures: logs.requestFailures,
    sseAborts: logs.sseAborts.slice(0, 10),
  });

  rec.flush(EVIDENCE_DIR, {
    finishedAt: new Date().toISOString(),
    prompt: PROMPT,
    projectId,
    conversationId,
    terminalReason,
    totalElapsedMs: totalElapsed,
    timeline,
    apiTimeline,
    activityTransitions,
    cardKindTransitions,
    previewResult,
  });
  console.log("MAIN CHAIN DONE");
  if (terminalReason === "timeout" || terminalReason === "verified-timeout-ui") {
    process.exitCode = 2;
  }
} catch (error) {
  console.error("[w7] FAILED", error);
  await writeFailureArtifacts("main-failure");
  rec.record("failure", String(error?.stack || error));
  rec.flush(EVIDENCE_DIR, { failed: true, timeline, apiTimeline });
  process.exitCode = 1;
} finally {
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
}
