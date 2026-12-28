#!/usr/bin/env node
/**
 * Local mock backend for S1-07 frontend development / browser evidence.
 * Implements the frozen docs/api endpoints the workbench needs (session, home,
 * projects, conversations/messages/STOP, cards/requests, versions/preview,
 * publish/unpublish, project SSE) plus a tiny atomsdb-compatible `/sdk.js` and
 * preview/published app pages. State is in-memory; restart resets it.
 *
 * Usage:
 *   node mock/server.mjs                 # http://127.0.0.1:8787
 *   VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm dev
 *
 * Not a production server: no real LLM/build pipeline, no owner isolation
 * beyond the mock cookie, and preview/published URLs are path-based stand-ins
 * for the pv-* / <slug> subdomains (different origins via 127.0.0.1 vs localhost).
 */
import http from "node:http";
import crypto from "node:crypto";

const PORT = Number(process.env.MOCK_PORT ?? 8787);
const HOST = process.env.MOCK_HOST ?? "0.0.0.0";
const PREVIEW_ORIGIN = process.env.MOCK_PREVIEW_ORIGIN ?? `http://127.0.0.1:${PORT}`;
const PUBLISH_ORIGIN = process.env.MOCK_PUBLISH_ORIGIN ?? `http://localhost:${PORT}`;
const OWNER_TOKEN = "mock-owner-token";
const COOKIE = `sa_owner=${OWNER_TOKEN}; HttpOnly; Path=/; SameSite=Lax`;

const LIMITS = {
  message_chars: 16000,
  conversation_queue: 20,
  message_attachments: 4,
  quota_enforcement: "placeholder",
};
const FEATURES = { demo_tools: false, aigc: "mock", custom_agents: false };
const SUGGESTIONS = [
  { id: "booking-site", title: "做一个咖啡店预约页", prompt: "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单" },
  { id: "todo-app", title: "做一个可添加和勾选待办的网页", prompt: "帮我做一个待办清单网页，数据刷新后还在" },
  { id: "landing-page", title: "做一个活动报名落地页", prompt: "帮我做一个周末市集活动报名页，包含报名表单" },
];
const RESERVED_SLUGS = new Set([
  "www", "app", "api", "admin", "super-atoms", "auth", "docs", "help", "status",
  "assets", "static", "cdn", "mail", "preview", "pv",
]);
const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$/;

const now = () => new Date().toISOString();
const uid = (prefix) => `${prefix}_${crypto.randomBytes(6).toString("hex")}`;
const randHex = (bytes) => crypto.randomBytes(bytes).toString("hex");

const state = {
  projects: new Map(),
  conversations: new Map(), // conversationId -> conversation
  messages: new Map(), // conversationId -> Message[]
  cards: new Map(), // conversationId -> Card[]
  requests: new Map(), // requestId -> Request
  versions: new Map(), // projectId -> VersionDetail[]
  publishes: new Map(), // projectId -> publish state (without computed fields)
  botStates: new Map(), // projectId -> { agentKey: status }
  runSteps: new Map(), // projectId -> { key: step }
  events: new Map(), // projectId -> ProjectEventEnvelope[]
  seq: new Map(), // projectId -> number
  sseClients: new Map(), // projectId -> Set<{res, conversationId?}>
  runs: new Map(), // conversationId -> run
  appState: new Map(), // namespace -> Map(clientId -> Map(key -> {value, updated_at}))
  activity: new Map(), // projectId -> [{seq,type,created_at,summary}]
  issues: new Map(), // issueId -> issue record
};

function defaultProject() {
  return {
    id: "p_demo",
    key: "SA",
    name: "未命名项目",
    description: "",
    status: "in_progress",
    priority: "P1",
    tags: [],
    is_default: true,
    default_branch: "main",
    slug: null,
    head_version_id: null,
    published_version_id: null,
    published_entry_route: null,
    published_at: null,
    created_at: now(),
    updated_at: now(),
    last_activity_at: now(),
  };
}

const project = defaultProject();
state.projects.set(project.id, project);
state.events.set(project.id, []);
state.seq.set(project.id, 0);
state.versions.set(project.id, []);
state.publishes.set(project.id, {
  project_id: project.id,
  slug: null,
  published_version_id: null,
  published_url: null,
  published_entry_route: null,
  published_at: null,
});
state.botStates.set(project.id, { milo: "idle", nova: "idle", pip: "idle", scout: "idle" });
state.runSteps.set(project.id, {});
state.activity.set(project.id, []);

const PROJECT_AGENTS = [
  { id: "a_milo", key: "milo", name: "Milo", role: "管家 / 接待、调度、汇总", avatar: "open-bot-avatar:milo" },
  { id: "a_nova", key: "nova", name: "Nova", role: "编码", avatar: "open-bot-avatar:nova" },
  { id: "a_pip", key: "pip", name: "Pip", role: "质检 / 验收与部署", avatar: "open-bot-avatar:pip" },
  { id: "a_scout", key: "scout", name: "Scout", role: "调研", avatar: "open-bot-avatar:scout" },
];

function projectAgents(projectId) {
  return PROJECT_AGENTS.map((agent) => ({ ...agent, project_id: projectId }));
}

function defaultProjectRecord() {
  return (
    [...state.projects.values()].find((proj) => proj.is_default) ??
    state.projects.get("p_demo") ??
    [...state.projects.values()][0]
  );
}

function seedIssue(input) {
  const created = input.created_at ?? now();
  const issue = {
    id: input.id,
    project_id: input.project_id,
    number: input.number,
    key: input.key,
    title: input.title,
    description: input.description ?? "",
    status: input.status ?? "todo",
    priority: input.priority ?? "medium",
    assignee_type: input.assignee_type ?? "none",
    assignee_agent_id: input.assignee_agent_id ?? null,
    labels: input.labels ?? [],
    estimate: input.estimate ?? null,
    branch: input.branch ?? null,
    acceptance_checklist: input.acceptance_checklist ?? [],
    source_ticket_id: null,
    depends_on: input.depends_on ?? [],
    tickets: input.tickets ?? [],
    created_at: created,
    updated_at: input.updated_at ?? created,
    completed_at: input.completed_at ?? null,
  };
  state.issues.set(issue.id, issue);
  return issue;
}

const SEED_T0 = "2026-12-28T04:00:00Z";
seedIssue({
  id: "i_demo_1",
  project_id: "p_demo",
  number: 1,
  key: "SA-1",
  title: "初始化项目与页面骨架",
  description: "创建 Vite 模板、基础路由与样式变量。",
  status: "done",
  priority: "medium",
  assignee_type: "agent",
  assignee_agent_id: "a_nova",
  labels: ["基础"],
  estimate: 2,
  branch: "feat/init",
  acceptance_checklist: [{ id: "c1", text: "本地构建通过", done: true }],
  created_at: SEED_T0,
  updated_at: "2026-12-28T04:05:00Z",
  completed_at: "2026-12-28T04:05:00Z",
});
seedIssue({
  id: "i_demo_2",
  project_id: "p_demo",
  number: 2,
  key: "SA-2",
  title: "到店预约表单与校验",
  description: "增加表单字段、校验与提交反馈。",
  status: "in_progress",
  priority: "high",
  assignee_type: "agent",
  assignee_agent_id: "a_nova",
  labels: ["前端", "表单"],
  estimate: 3,
  branch: "feat/booking-form",
  acceptance_checklist: [
    { id: "c1", text: "必填项缺失时提示错误", done: false },
    { id: "c2", text: "提交成功后显示确认", done: false },
  ],
  depends_on: ["i_demo_1"],
  tickets: [{ id: "t_demo_booking", stage: "working", outcome: null, source_type: "issue", created_at: "2026-12-28T04:10:00Z" }],
  created_at: "2026-12-28T04:08:00Z",
  updated_at: "2026-12-28T04:12:00Z",
});
seedIssue({
  id: "i_demo_3",
  project_id: "p_demo",
  number: 3,
  key: "SA-3",
  title: "菜单页视觉调整",
  description: "调整菜单卡片间距与响应式排版。",
  status: "todo",
  priority: "medium",
  assignee_type: "owner",
  labels: ["视觉"],
  depends_on: ["i_demo_2"],
  acceptance_checklist: [{ id: "c1", text: "窄屏下菜单单列展示", done: false }],
  created_at: "2026-12-28T04:14:00Z",
  updated_at: "2026-12-28T04:14:00Z",
});
seedIssue({
  id: "i_demo_4",
  project_id: "p_demo",
  number: 4,
  key: "SA-4",
  title: "上线前验收检查",
  description: "检查构建、可访问性与发布链接。",
  status: "todo",
  priority: "low",
  assignee_type: "agent",
  assignee_agent_id: "a_pip",
  labels: ["验收"],
  estimate: 2,
  depends_on: ["i_demo_1", "i_demo_2"],
  created_at: "2026-12-28T04:16:00Z",
  updated_at: "2026-12-28T04:16:00Z",
});

/* ------------------------------------------------------------------ */
/* HTTP helpers                                                        */
/* ------------------------------------------------------------------ */

function sendJson(res, status, body, headers = {}) {
  const text = JSON.stringify(body);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...headers,
  });
  res.end(text);
}

function sendError(res, status, code, message, details) {
  const requestId = uid("req");
  sendJson(
    res,
    status,
    { error: { code, message, ...(details !== undefined ? { details } : {}) }, request_id: requestId },
    { "X-Request-Id": requestId },
  );
}

function sendHtml(res, status, html) {
  res.writeHead(status, {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store",
  });
  res.end(html);
}

async function readJson(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 1024 * 1024) throw new Error("payload too large");
    chunks.push(chunk);
  }
  if (chunks.length === 0) return {};
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    return {};
  }
}

function parseCookies(header) {
  const out = {};
  for (const part of String(header ?? "").split(";")) {
    const index = part.indexOf("=");
    if (index === -1) continue;
    out[part.slice(0, index).trim()] = decodeURIComponent(part.slice(index + 1).trim());
  }
  return out;
}

function authed(req) {
  return parseCookies(req.headers.cookie).sa_owner === OWNER_TOKEN;
}

function parseBodyId(value) {
  return decodeURIComponent(value);
}

/* ------------------------------------------------------------------ */
/* Domain helpers                                                      */
/* ------------------------------------------------------------------ */

function projectConversations(projectId) {
  return [...state.conversations.values()]
    .filter((conversation) => conversation.project_id === projectId)
    .sort((a, b) => (b.last_message_at ?? "").localeCompare(a.last_message_at ?? "") || b.created_at.localeCompare(a.created_at));
}

function conversationMessages(cid) {
  return state.messages.get(cid) ?? [];
}

function conversationCards(cid) {
  return state.cards.get(cid) ?? [];
}

function createConversation(projectId, title = "主聊天") {
  const conversation = {
    id: uid("c"),
    project_id: projectId,
    title,
    thread_key: null,
    status: "active",
    current_branch: state.projects.get(projectId)?.default_branch ?? "main",
    current_version_id: state.projects.get(projectId)?.head_version_id ?? null,
    team: [
      { agent_id: "a_milo", key: "milo", name: "Milo", role: "管家 / 接待、调度、汇总", schedulable: true },
      { agent_id: "a_nova", key: "nova", name: "Nova", role: "编码", schedulable: true },
      { agent_id: "a_pip", key: "pip", name: "Pip", role: "质检 / 验收与部署", schedulable: true },
      { agent_id: "a_scout", key: "scout", name: "Scout", role: "调研", schedulable: true },
    ],
    queued_count: 0,
    last_message_at: now(),
    created_at: now(),
    updated_at: now(),
  };
  conversation.thread_key = conversation.id;
  state.conversations.set(conversation.id, conversation);
  state.messages.set(conversation.id, []);
  state.cards.set(conversation.id, []);
  return conversation;
}

function projectOfConversation(cid) {
  return state.conversations.get(cid)?.project_id ?? null;
}

function setBot(projectId, agentKey, status, extra = {}) {
  const bots = state.botStates.get(projectId) ?? {};
  bots[agentKey] = status;
  state.botStates.set(projectId, bots);
  emit(projectId, "bot.status", { agent_key: agentKey, status, ...extra });
}

function emit(projectId, type, data, context = {}) {
  const seq = (state.seq.get(projectId) ?? 0) + 1;
  state.seq.set(projectId, seq);
  const envelope = {
    seq,
    type,
    project_id: projectId,
    conversation_id: context.conversation_id ?? data?.conversation_id ?? null,
    ticket_id: context.ticket_id ?? data?.ticket_id ?? null,
    issue_id: context.issue_id ?? data?.issue_id ?? null,
    created_at: now(),
    data,
  };
  const events = state.events.get(projectId) ?? [];
  events.push(envelope);
  state.events.set(projectId, events);
  const clients = state.sseClients.get(projectId);
  if (clients) {
    const frame = `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify(envelope)}\n\n`;
    for (const client of clients) client.res.write(frame);
  }
  if (type !== "bot.status" && type !== "run.step" && type !== "message.updated") {
    const list = state.activity.get(projectId) ?? [];
    list.unshift({ seq, type, created_at: envelope.created_at, summary: activitySummary(type, data) });
    state.activity.set(projectId, list.slice(0, 20));
  }
  return envelope;
}

function activitySummary(type, data) {
  switch (type) {
    case "decision.created":
      return "Milo 完成准入决策";
    case "version.created":
      return `版本 V${data.version?.number ?? "?"} 创建`;
    case "version.updated":
      return `版本 V${data.version?.number ?? "?"} ${data.version?.status ?? "更新"}`;
    case "card.created":
      return `新卡片：${data.card?.kind ?? "card"}`;
    case "request.created":
      return `需要你处理：${data.request?.kind ?? "request"}`;
    case "publish.updated":
      return data.published_url ? `已发布：${data.published_url}` : "已下线";
    case "message.created":
      return "新消息";
    case "ticket.created":
      return "创建执行工单";
    case "ticket.updated":
      return `工单状态：${data.ticket?.stage ?? ""}`;
    case "issue.created":
      return `创建 Issue ${data.issue?.key ?? ""}`;
    case "issue.updated":
      return `更新 Issue ${data.issue?.key ?? ""}`;
    case "issue.dispatched":
      return "派发 Issue";
    default:
      return type;
  }
}

function nextQueueOrder(cid) {
  const messages = conversationMessages(cid);
  return messages.reduce((max, message) => Math.max(max, message.queue_order ?? 0), 0) + 1;
}

function createMessage(cid, role, content, extra = {}) {
  const message = {
    id: uid("m"),
    project_id: projectOfConversation(cid),
    conversation_id: cid,
    role,
    agent_key: null,
    status: "completed",
    queue_order: nextQueueOrder(cid),
    reply_to_message_id: null,
    content,
    attachments: [],
    card_id: null,
    error: null,
    created_at: now(),
    updated_at: now(),
    ...extra,
  };
  const list = state.messages.get(cid) ?? [];
  list.push(message);
  state.messages.set(cid, list);
  const conversation = state.conversations.get(cid);
  if (conversation) {
    conversation.last_message_at = message.created_at;
    conversation.updated_at = message.created_at;
    conversation.queued_count = list.filter(
      (item) => item.role === "user" && (item.status === "queued" || item.status === "processing"),
    ).length;
  }
  emit(message.project_id, "message.created", { message }, { conversation_id: cid });
  return message;
}

function updateMessage(cid, messageId, patch, emitEvent = true) {
  const list = state.messages.get(cid) ?? [];
  const index = list.findIndex((message) => message.id === messageId);
  if (index === -1) return null;
  list[index] = { ...list[index], ...patch, updated_at: now() };
  const conversation = state.conversations.get(cid);
  if (conversation) {
    conversation.queued_count = list.filter(
      (item) => item.role === "user" && (item.status === "queued" || item.status === "processing"),
    ).length;
  }
  if (emitEvent) {
    emit(list[index].project_id, "message.updated", { message: list[index] }, { conversation_id: cid });
  }
  return list[index];
}

function createCard(cid, kind, payload, extra = {}) {
  const projectId = projectOfConversation(cid);
  const card = {
    id: uid("card"),
    project_id: projectId,
    conversation_id: cid,
    ticket_id: extra.ticket_id ?? null,
    request_id: extra.request_id ?? null,
    kind,
    state: extra.state ?? "pending",
    payload,
    created_at: now(),
    completed_at: null,
    ...extra,
  };
  const list = state.cards.get(cid) ?? [];
  list.push(card);
  state.cards.set(cid, list);
  emit(projectId, "card.created", { card }, { conversation_id: cid, ticket_id: card.ticket_id });
  return card;
}

function updateCard(card, patch) {
  Object.assign(card, patch);
  if (["answered", "completed", "dismissed", "expired", "cancelled"].includes(card.state) && !card.completed_at) {
    card.completed_at = now();
  }
  emit(card.project_id, "card.updated", { card }, { conversation_id: card.conversation_id, ticket_id: card.ticket_id });
  return card;
}

function requestView(request) {
  const { action: _action, value: _value, ...rest } = request;
  return rest;
}

function publishView(projectId) {
  const base = state.publishes.get(projectId);
  const versions = state.versions.get(projectId) ?? [];
  const latestVerified = versions.filter((version) => version.status === "verified").sort((a, b) => b.number - a.number)[0] ?? null;
  const publishedId = base.published_version_id ?? null;
  const updateAvailable =
    (publishedId === null && latestVerified !== null) ||
    (publishedId !== null && publishedId !== latestVerified?.id);
  const proj = state.projects.get(projectId);
  return {
    project_id: projectId,
    slug: base.slug ?? proj?.slug ?? null,
    published_version_id: publishedId,
    published_url: base.published_url ?? null,
    published_entry_route: base.published_entry_route ?? null,
    published_at: base.published_at ?? null,
    head_version_id: proj?.head_version_id ?? null,
    latest_verified_version_id: latestVerified?.id ?? null,
    update_available: updateAvailable,
  };
}

function overviewView(projectId, conversationId) {
  const proj = state.projects.get(projectId);
  const versions = state.versions.get(projectId) ?? [];
  const head = proj.head_version_id ? versions.find((version) => version.id === proj.head_version_id) ?? null : null;
  const published = publishView(projectId);
  const conversation = conversationId ? state.conversations.get(conversationId) : null;
  const bots = state.botStates.get(projectId) ?? {};
  const team = [
    { id: "a_milo", key: "milo", name: "Milo", role: "管家 / 接待、调度、汇总", schedulable: true },
    { id: "a_nova", key: "nova", name: "Nova", role: "编码", schedulable: true },
    { id: "a_pip", key: "pip", name: "Pip", role: "质检 / 验收与部署", schedulable: true },
    { id: "a_scout", key: "scout", name: "Scout", role: "调研", schedulable: true },
  ].map((member) => ({ ...member, status: bots[member.key] ?? "idle" }));
  const needsYou = [...state.requests.values()]
    .filter(
      (request) =>
        request.status === "pending" &&
        projectOfConversation(request.conversation_id) === projectId,
    )
    .map((request) => {
      const card = conversationCards(request.conversation_id).find((item) => item.id === request.card_id);
      return {
        request_id: request.id,
        card_id: request.card_id,
        kind: request.kind,
        title: card?.payload?.title ?? request.kind,
        conversation_id: request.conversation_id,
        ticket_id: request.ticket_id,
        created_at: request.created_at,
      };
    });
  const nodes = versions.map((version) => ({
    id: version.id,
    number: version.number,
    status: version.status,
    branch: version.branch,
    parent_version_id: version.parent_version_id,
    summary: version.summary,
    created_at: version.created_at,
  }));
  const edges = versions
    .filter((version) => version.parent_version_id)
    .map((version) => ({ from: version.parent_version_id, to: version.id, edge_type: "parent" }));
  return {
    project: {
      id: proj.id,
      name: proj.name,
      status: proj.status,
      priority: proj.priority,
      slug: proj.slug,
    },
    head_version: head
      ? {
          id: head.id,
          number: head.number,
          status: head.status,
          branch: head.branch,
          summary: head.summary,
          eval_score: head.eval_score,
        }
      : null,
    published: {
      version_id: published.published_version_id,
      url: published.published_url,
      published_at: published.published_at,
    },
    current: conversation
      ? {
          branch: conversation.current_branch,
          version_id: conversation.current_version_id,
          conversation_id: conversation.id,
        }
      : {
          branch: proj.default_branch,
          version_id: proj.head_version_id,
          conversation_id: null,
        },
    team,
    version_tree: { nodes, edges },
    issue_progress: issueProgress(projectId),
    needs_you: needsYou,
    recent_activity: state.activity.get(projectId) ?? [],
  };
}

function issueProgress(projectId) {
  const progress = { total: 0, done: 0, todo: 0, in_progress: 0, in_review: 0 };
  for (const issue of state.issues.values()) {
    if (issue.project_id !== projectId) continue;
    progress.total += 1;
    if (issue.status in progress) progress[issue.status] += 1;
  }
  return progress;
}

function issueDependents(issueId) {
  return [...state.issues.values()]
    .filter((issue) => issue.depends_on.includes(issueId))
    .sort((a, b) => a.number - b.number)
    .map((issue) => issue.id);
}

function activeIssueTickets(issue) {
  return (issue.tickets ?? []).filter((ticket) =>
    ["queued", "working", "awaiting_answer", "awaiting_review"].includes(ticket.stage),
  );
}

function issueView(issue) {
  const dependsOn = issue.depends_on.filter((id) => state.issues.has(id));
  const blockedBy = dependsOn.filter((id) => state.issues.get(id)?.status !== "done");
  const agent = PROJECT_AGENTS.find((item) => item.id === issue.assignee_agent_id) ?? null;
  const activeTicket = activeIssueTickets(issue).slice(-1)[0] ?? null;
  return {
    id: issue.id,
    project_id: issue.project_id,
    number: issue.number,
    key: issue.key,
    title: issue.title,
    description: issue.description ?? "",
    status: issue.status,
    priority: issue.priority,
    assignee_type: issue.assignee_type,
    assignee_agent_id: issue.assignee_agent_id,
    assignee_agent_key: agent?.key ?? null,
    labels: [...(issue.labels ?? [])],
    estimate: issue.estimate,
    branch: issue.branch,
    acceptance_checklist: (issue.acceptance_checklist ?? []).map((item, index) => ({
      id: item.id ?? `c${index + 1}`,
      text: item.text,
      done: Boolean(item.done),
    })),
    source_ticket_id: issue.source_ticket_id ?? null,
    depends_on: dependsOn,
    dependents: issueDependents(issue.id),
    blocked: blockedBy.length > 0,
    blocked_by: blockedBy,
    active_ticket_id: activeTicket?.id ?? null,
    created_at: issue.created_at,
    updated_at: issue.updated_at,
    completed_at: issue.completed_at,
  };
}

function issueDetailView(issue) {
  const base = issueView(issue);
  return {
    ...base,
    tickets: issue.tickets ?? [],
    dependencies: base.depends_on.map((id) => {
      const dep = state.issues.get(id);
      return { id: dep.id, key: dep.key, title: dep.title, status: dep.status };
    }),
  };
}

function issueEventSummary(issue) {
  const view = issueView(issue);
  return {
    id: view.id,
    project_id: view.project_id,
    number: view.number,
    key: view.key,
    title: view.title,
    status: view.status,
    priority: view.priority,
    assignee_type: view.assignee_type,
    assignee_agent_id: view.assignee_agent_id,
    assignee_agent_key: view.assignee_agent_key,
    labels: view.labels,
    estimate: view.estimate,
    branch: view.branch,
    source_ticket_id: view.source_ticket_id,
    depends_on: view.depends_on,
    dependents: view.dependents,
    blocked: view.blocked,
    blocked_by: view.blocked_by,
    active_ticket_id: view.active_ticket_id,
  };
}

function emitIssueUpdated(projectId, issue, changedFields) {
  emit(
    projectId,
    "issue.updated",
    {
      issue: issueEventSummary(issue),
      ...(changedFields ? { changed_fields: changedFields } : {}),
      summary: `更新 Issue ${issue.key}`,
    },
    { issue_id: issue.id },
  );
}

function emitIssueDependencies(projectId, issue) {
  const view = issueView(issue);
  emit(
    projectId,
    "issue.dependencies.updated",
    {
      issue_id: view.id,
      depends_on: view.depends_on,
      dependents: view.dependents,
      blocked: view.blocked,
      blocked_by: view.blocked_by,
      summary: `更新 Issue ${issue.key} 依赖`,
    },
    { issue_id: issue.id },
  );
}

function notifyIssueDependents(projectId, depIssue) {
  for (const dependentId of issueDependents(depIssue.id)) {
    const dependent = state.issues.get(dependentId);
    if (!dependent) continue;
    emitIssueDependencies(projectId, dependent);
  }
}

function dagLayers(items) {
  const idSet = new Set(items.map((item) => item.id));
  const depsInSet = new Map(
    items.map((item) => [item.id, item.depends_on.filter((dep) => idSet.has(dep))]),
  );
  let remaining = items.map((item) => item.id);
  const placed = new Set();
  const layers = [];
  while (remaining.length > 0) {
    const ready = remaining.filter((id) => depsInSet.get(id).every((dep) => placed.has(dep)));
    if (ready.length === 0) {
      layers.push(remaining);
      break;
    }
    layers.push(ready);
    ready.forEach((id) => placed.add(id));
    remaining = remaining.filter((id) => !placed.has(id));
  }
  return layers;
}

function wouldCreateIssueCycle(projectId, issueId, dependsOnId) {
  const stack = [dependsOnId];
  const seen = new Set();
  while (stack.length > 0) {
    const current = stack.pop();
    if (current === issueId) return true;
    if (seen.has(current)) continue;
    seen.add(current);
    const depIssue = state.issues.get(current);
    if (!depIssue || depIssue.project_id !== projectId) continue;
    for (const next of depIssue.depends_on) stack.push(next);
  }
  return false;
}

function normalizeChecklist(raw) {
  if (raw === undefined || raw === null) return [];
  if (!Array.isArray(raw) || raw.length > 50) return null;
  const seen = new Set();
  const items = [];
  for (let index = 0; index < raw.length; index += 1) {
    const entry = raw[index];
    if (!entry || typeof entry.text !== "string") return null;
    const text = entry.text.trim();
    if (!text || text.length > 500) return null;
    let id = typeof entry.id === "string" && entry.id.trim() ? entry.id.trim().slice(0, 64) : `c${index + 1}`;
    while (seen.has(id)) id = `${id}_${index + 1}`;
    seen.add(id);
    items.push({ id, text, done: Boolean(entry.done) });
  }
  return items;
}

function projectView(proj) {
  const versions = state.versions.get(proj.id) ?? [];
  const published = publishView(proj.id);
  return {
    ...proj,
    slug: proj.slug,
    published_url: published.published_url,
    issue_progress: issueProgress(proj.id),
    published_version_id: published.published_version_id,
    published_entry_route: published.published_entry_route,
    published_at: published.published_at,
    last_activity_at: proj.updated_at,
    head_version_id: proj.head_version_id ?? versions.find((v) => v.status === "verified")?.id ?? null,
  };
}

/* ------------------------------------------------------------------ */
/* Simulated Milo → Nova → Pip → Version → Approval pipeline           */
/* ------------------------------------------------------------------ */

function scheduleStep(projectId, conversationId, ticketId, agentKey, stepIndex, title, detail, delay) {
  const run = state.runs.get(conversationId);
  const key = `${ticketId}:${run?.assignmentId ?? "assignment"}:${stepIndex}`;
  const timer = setTimeout(() => {
    const current = state.runs.get(conversationId);
    if (!current || current.cancelled || current.ticketId !== ticketId) return;
    const steps = state.runSteps.get(projectId) ?? {};
    steps[key] = {
      key,
      ticket_id: ticketId,
      conversation_id: conversationId,
      assignment_id: current.assignmentId,
      agent_key: agentKey,
      step_index: stepIndex,
      title,
      status: "working",
      detail,
      started_at: Date.now(),
      updated_at: Date.now(),
      finished_at: null,
    };
    state.runSteps.set(projectId, steps);
    emit(
      projectId,
      "run.step",
      { ticket_id: ticketId, assignment_id: current.assignmentId, agent_key: agentKey, step_index: stepIndex, title, status: "working", detail },
      { conversation_id: conversationId, ticket_id: ticketId },
    );
  }, delay);
  run?.timers.push(timer);
}

function finishStep(projectId, conversationId, ticketId, agentKey, stepIndex, title, detail, delay) {
  const run = state.runs.get(conversationId);
  const key = `${ticketId}:${run?.assignmentId ?? "assignment"}:${stepIndex}`;
  const timer = setTimeout(() => {
    const current = state.runs.get(conversationId);
    if (!current || current.cancelled || current.ticketId !== ticketId) return;
    const steps = state.runSteps.get(projectId) ?? {};
    const previous = steps[key];
    steps[key] = {
      ...(previous ?? {
        key,
        ticket_id: ticketId,
        conversation_id: conversationId,
        assignment_id: current.assignmentId,
        agent_key: agentKey,
        step_index: stepIndex,
        title,
        detail,
        started_at: Date.now() - 900,
      }),
      status: "done",
      updated_at: Date.now(),
      finished_at: Date.now(),
    };
    state.runSteps.set(projectId, steps);
    emit(
      projectId,
      "run.step",
      { ticket_id: ticketId, assignment_id: current.assignmentId, agent_key: agentKey, step_index: stepIndex, title, status: "done", detail },
      { conversation_id: conversationId, ticket_id: ticketId },
    );
  }, delay);
  run?.timers.push(timer);
}

function addTimer(run, delay, fn) {
  if (!run || run.cancelled) return;
  const timer = setTimeout(() => {
    if (run.cancelled) return;
    try {
      fn();
    } catch (error) {
      console.error("[mock] pipeline error:", error);
    }
  }, delay);
  run.timers.push(timer);
}

function ticketEvent(projectId, cid, ticketId, stage, outcome = null) {
  emit(
    projectId,
    "ticket.updated",
    { ticket: { id: ticketId, stage, outcome, issue_id: null } },
    { conversation_id: cid, ticket_id: ticketId },
  );
}

function maybeStartPipeline(cid) {
  if (state.runs.has(cid)) return;
  const messages = conversationMessages(cid);
  const next = messages
    .filter((message) => message.role === "user" && message.status === "queued")
    .sort((a, b) => (a.queue_order ?? 0) - (b.queue_order ?? 0))[0];
  if (!next) return;
  startPipeline(cid, next);
}

function startPipeline(cid, userMessage) {
  const projectId = projectOfConversation(cid);
  const proj = state.projects.get(projectId);
  const ticketId = uid("t");
  const run = {
    conversationId: cid,
    projectId,
    ticketId,
    assignmentId: uid("a"),
    userMessageId: userMessage.id,
    timers: [],
    cancelled: false,
    waitingRequestId: null,
    versionId: null,
    prompt: userMessage.content,
  };
  state.runs.set(cid, run);

  updateMessage(cid, userMessage.id, { status: "processing" });

  addTimer(run, 250, () => {
    setBot(projectId, "milo", "thinking", { ticket_id: ticketId });
    const decisionId = uid("d");
    emit(
      projectId,
      "decision.created",
      { decision: { id: decisionId, outcome: "accept", mode: "auto", reason: "用户显式提出交付请求，创建工单交给 Nova 执行。", confidence: 0.96 } },
      { conversation_id: cid, ticket_id: ticketId },
    );
    createCard(
      cid,
      "decision",
      {
        decision_id: decisionId,
        outcome: "accept",
        reason: "用户显式提出交付请求，创建工单并交给 Nova / Pip 执行。",
        matched_rule: "explicit_delivery",
        suggestions: [{ label: "补充页面", prompt: "再增加一个菜单详情区块" }],
      },
      { state: "completed", ticket_id: ticketId },
    );
  });

  addTimer(run, 550, () => {
    createMessage(cid, "bot", "收到，已拆解为交付工单，Nova 开始实现，Pip 随后验收。", {
      agent_key: "milo",
      reply_to_message_id: userMessage.id,
      queue_order: nextQueueOrder(cid),
    });
    setBot(projectId, "milo", "done", { ticket_id: ticketId });
    emit(projectId, "ticket.created", { ticket: { id: ticketId, stage: "queued", outcome: null, issue_id: null } }, { conversation_id: cid, ticket_id: ticketId });
    ticketEvent(projectId, cid, ticketId, "working");
    setBot(projectId, "nova", "thinking", { ticket_id: ticketId });
  });

  scheduleStep(projectId, cid, ticketId, "nova", 0, "读取需求与基线版本", "解析交付范围与现有版本", 750);
  finishStep(projectId, cid, ticketId, "nova", 0, "读取需求与基线版本", "解析交付范围与现有版本", 1150);
  scheduleStep(projectId, cid, ticketId, "nova", 1, "写入页面与预约表单", "src/App.tsx · src/components/BookingForm.tsx", 1200);
  finishStep(projectId, cid, ticketId, "nova", 1, "写入页面与预约表单", "src/App.tsx · src/components/BookingForm.tsx", 1700);
  scheduleStep(projectId, cid, ticketId, "nova", 2, "构建产物并自检", "vite build · 页面验证 1440×900 / 390×844", 1750);
  finishStep(projectId, cid, ticketId, "nova", 2, "构建产物并自检", "vite build · 页面验证 1440×900 / 390×844", 2150);

  addTimer(run, 2200, () => {
    setBot(projectId, "nova", "done", { ticket_id: ticketId });
    setBot(projectId, "pip", "thinking", { ticket_id: ticketId });
    ticketEvent(projectId, cid, ticketId, "awaiting_review");
  });

  // Version + preview + eval report
  addTimer(run, 2500, () => {
    const versions = state.versions.get(projectId) ?? [];
    const number = versions.reduce((max, version) => Math.max(max, version.number), 0) + 1;
    const previous = versions.filter((version) => version.status === "verified").sort((a, b) => b.number - a.number)[0] ?? null;
    const versionId = uid("v");
    const previewSlug = randHex(8);
    const summary = number === 1 ? "初始化山野咖啡官网与到店预约表单" : `迭代更新：${trimPrompt(run.prompt)}`;
    const version = {
      id: versionId,
      project_id: projectId,
      number,
      status: "verified",
      branch: proj.default_branch ?? "main",
      parent_version_id: previous?.id ?? null,
      restored_from_version_id: null,
      source_type: "chat",
      source_id: userMessage.id,
      ticket_id: ticketId,
      summary,
      entry_file: "index.html",
      pages: [{ path: "/", title: "首页" }],
      eval_score: "5/5",
      preview_slug: `pv-${previewSlug}`,
      preview_url: `${PREVIEW_ORIGIN}/preview/pv-${previewSlug}/`,
      preview_enabled: true,
      created_at: now(),
      verified_at: now(),
      file_count: 6,
      total_bytes: 24810,
      build: { id: uid("b"), status: "passed", duration_ms: 18400, error: null },
      eval_detail: {
        verdict: "pass",
        hard_checks: { console_errors: 0, page_errors: 0, failed_requests: 0 },
        checks: [
          { item: "首页可访问且无 console error", result: "pass", evidence: "GET / 200；console_errors=0；page_errors=0" },
          { item: "预约表单校验与提交反馈", result: "pass", evidence: "空字段提示错误；提交后显示「已收到，我们会在 24 小时内回电」" },
          { item: "atomsdb 持久化写入", result: "pass", evidence: "提交后调用 window.atomsdb.set('booking:last', …)，刷新仍在" },
          { item: "移动端布局", result: "uncertain", evidence: "390×844 截图为 mock 页面验证，真实产物以 Pip 报告为准" },
        ],
      },
    };
    versions.push(version);
    state.versions.set(projectId, versions);
    proj.head_version_id = versionId;
    proj.updated_at = now();
    run.versionId = versionId;
    emit(projectId, "version.created", { version }, { conversation_id: cid, ticket_id: ticketId });
    emit(projectId, "version.updated", { version }, { conversation_id: cid, ticket_id: ticketId });
    emit(
      projectId,
      "preview.updated",
      { version_id: versionId, preview_slug: version.preview_slug, preview_url: version.preview_url, preview_enabled: true },
      { conversation_id: cid, ticket_id: ticketId },
    );
    createCard(
      cid,
      "eval_report",
      {
        version_id: versionId,
        verdict: "pass",
        hard_checks: { console_errors: 0, page_errors: 0, failed_requests: 0 },
        checks: version.eval_detail.checks,
        evidence: ["构建日志 build-5 通过", "Playwright 验证：首页加载、预约提交、刷新后数据仍在", "atomsdb 接入检查通过"],
      },
      { state: "completed", ticket_id: ticketId },
    );
  });

  addTimer(run, 2750, () => {
    const versions = state.versions.get(projectId) ?? [];
    const version = versions.find((item) => item.id === run.versionId);
    if (!version) return;
    createCard(
      cid,
      "preview",
      {
        version_id: version.id,
        preview_url: version.preview_url,
        summary: version.summary,
        eval_score: version.eval_score,
      },
      { state: "pending", ticket_id: ticketId },
    );
    if (version.number === 1) {
      setBot(projectId, "pip", "working", { ticket_id: ticketId });
    }
  });

  // Approval request pauses the pipeline until owner responds.
  addTimer(run, 3000, () => {
    const requestId = uid("r");
    const card = createCard(
      cid,
      "approval",
      {
        title: "把预约表单接入项目数据",
        blast_radius: "影响范围：新增 bookings 集合；访客提交后写入一条记录，并显示「已收到，我们会在 24 小时内回电」。",
        actions: [
          { id: "approve", label: "批准", style: "primary" },
          { id: "always_allow", label: "总是允许" },
          { id: "deny", label: "拒绝", style: "danger" },
        ],
        evidence: ["来自工单「到店预约表单」", "写入范围仅限本项目 atomsdb 命名空间"],
      },
      { state: "pending", ticket_id: ticketId, request_id: requestId },
    );
    const request = {
      id: requestId,
      project_id: projectId,
      ticket_id: ticketId,
      card_id: card.id,
      conversation_id: cid,
      kind: "approval",
      status: "pending",
      payload: card.payload,
      created_at: now(),
      answered_at: null,
      expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
      action: null,
      value: null,
    };
    state.requests.set(requestId, request);
    run.waitingRequestId = requestId;
    emit(projectId, "request.created", { request: requestView(request) }, { conversation_id: cid, ticket_id: ticketId });
    setBot(projectId, "nova", "waiting", { ticket_id: ticketId });
    setBot(projectId, "pip", "waiting", { ticket_id: ticketId });
    ticketEvent(projectId, cid, ticketId, "awaiting_answer");
  });
}

function trimPrompt(prompt) {
  const clean = String(prompt ?? "").trim().replace(/\s+/g, " ");
  return clean.length > 40 ? `${clean.slice(0, 40)}…` : clean || "继续迭代";
}

function resumeAfterAnswer(request, action) {
  const cid = request.conversation_id;
  const projectId = request.project_id;
  const run = state.runs.get(cid);
  if (!run || run.cancelled || run.ticketId !== request.ticket_id) return;
  run.waitingRequestId = null;
  const ticketId = run.ticketId;

  addTimer(run, 250, () => {
    setBot(projectId, "nova", "working", { ticket_id: ticketId });
    setBot(projectId, "pip", "working", { ticket_id: ticketId });
    ticketEvent(projectId, cid, ticketId, "working");
  });

  scheduleStep(projectId, cid, ticketId, "nova", 3, "接入 atomsdb 预约数据层", "bookings 集合：写入、读取与刷新持久化", 450);
  finishStep(projectId, cid, ticketId, "nova", 3, "接入 atomsdb 预约数据层", "bookings 集合：写入、读取与刷新持久化", 1050);

  addTimer(run, 1350, () => {
    const denied = action === "deny";
    createMessage(
      cid,
      "bot",
      denied
        ? "已按你的选择拒绝接入数据层，当前版本保持不变；可以继续告诉我要调整的地方。"
        : action === "always_allow"
          ? "已批准并记住该选择（总是允许）；预约表单已接入数据层，刷新后数据仍会保留。"
          : "已批准；预约表单已接入数据层并通过验收，刷新后数据仍会保留。",
      { agent_key: "nova", reply_to_message_id: run.userMessageId, queue_order: nextQueueOrder(cid) },
    );
    updateMessage(cid, run.userMessageId, { status: "completed" });
    ticketEvent(projectId, cid, ticketId, "done", "delivered");
    setBot(projectId, "nova", "done", { ticket_id: ticketId });
    setBot(projectId, "pip", "done", { ticket_id: ticketId });
    setBot(projectId, "milo", "done", { ticket_id: ticketId });
    createCard(
      cid,
      "suggestion_chips",
      {
        suggestions: [
          { label: "把主色换成陶土橙", prompt: "把主色换成陶土橙，并更新按钮文案" },
          { label: "加一个英文版", prompt: "给官网增加英文版页面" },
          "检查移动端布局",
        ],
      },
      { state: "pending", ticket_id: ticketId },
    );
    finishRun(run);
  });
}

function finishRun(run) {
  if (!run || run.cancelled) return;
  for (const timer of run.timers) clearTimeout(timer);
  run.timers = [];
  state.runs.delete(run.conversationId);
  maybeStartPipeline(run.conversationId);
}

function cancelRun(run, cancelQueued) {
  run.cancelled = true;
  for (const timer of run.timers) clearTimeout(timer);
  run.timers = [];
  state.runs.delete(run.conversationId);
  const cid = run.conversationId;
  const projectId = run.projectId;
  const cancelledIds = [];
  const messages = conversationMessages(cid);
  for (const message of messages) {
    if (message.role !== "user") continue;
    if (message.status === "processing" || (cancelQueued && message.status === "queued")) {
      updateMessage(cid, message.id, { status: "cancelled" });
      cancelledIds.push(message.id);
    }
  }
  for (const request of state.requests.values()) {
    if (request.conversation_id === cid && request.status === "pending") {
      request.status = "cancelled";
      request.answered_at = now();
      emit(projectId, "request.updated", { request: requestView(request) }, { conversation_id: cid, ticket_id: request.ticket_id });
      const card = conversationCards(cid).find((item) => item.id === request.card_id);
      if (card && card.state === "pending") updateCard(card, { state: "cancelled" });
    }
  }
  ticketEvent(projectId, cid, run.ticketId, "done", "stopped");
  setBot(projectId, "milo", "idle", { ticket_id: run.ticketId });
  setBot(projectId, "nova", "idle", { ticket_id: run.ticketId });
  setBot(projectId, "pip", "idle", { ticket_id: run.ticketId });
  createMessage(cid, "system", "已停止当前运行，已生成内容与版本保留，未完成的步骤不会继续。", { queue_order: nextQueueOrder(cid) });
  return cancelledIds;
}

/* ------------------------------------------------------------------ */
/* Request handlers                                                    */
/* ------------------------------------------------------------------ */

async function handleApi(req, res, url) {
  const { pathname } = url;
  const method = req.method ?? "GET";

  if (method === "GET" && pathname === "/health/live") {
    return sendJson(res, 200, { status: "alive", service: "super-atoms" });
  }

  // Public app state API (atomsdb mock) — no owner cookie, namespace from path.
  if (pathname.startsWith("/api/apps/")) {
    return handleAppState(req, res, url);
  }

  if (method === "POST" && pathname === "/api/session/bootstrap") {
    if (!defaultProjectRecord()?.is_default) {
      const fallback = state.projects.get("p_demo") ?? defaultProjectRecord();
      if (fallback) fallback.is_default = true;
    }
    const proj = defaultProjectRecord();
    return sendJson(
      res,
      200,
      {
        owner_created: false,
        authenticated: true,
        default_project: { id: proj.id, key: proj.key, name: proj.name, is_default: true, default_branch: proj.default_branch, status: proj.status, priority: proj.priority },
        projects: [...state.projects.values()].map((item) => ({ id: item.id, key: item.key, name: item.name, is_default: item.is_default })),
        system_provider_ok: true,
        features: FEATURES,
        limits: LIMITS,
      },
      { "Set-Cookie": COOKIE },
    );
  }

  if (!authed(req)) {
    return sendError(res, 401, "unauthenticated", "missing or invalid sa_owner cookie");
  }

  /* Session + home */
  if (method === "GET" && pathname === "/api/session") {
    return sendJson(res, 200, {
      authenticated: true,
      default_project_id: defaultProjectRecord()?.id ?? "p_demo",
      project_count: state.projects.size,
      system_provider_ok: true,
      features: FEATURES,
      limits: LIMITS,
    });
  }

  if (method === "GET" && pathname === "/api/home") {
    const projects = [...state.projects.values()].map((proj) => ({
      ...projectView(proj),
    }));
    const recentConversations = [...state.conversations.values()]
      .sort((a, b) => (b.last_message_at ?? "").localeCompare(a.last_message_at ?? ""))
      .slice(0, 5)
      .map((conversation) => ({
        id: conversation.id,
        project_id: conversation.project_id,
        title: conversation.title,
        last_message_at: conversation.last_message_at,
      }));
    const proj = defaultProjectRecord();
    const needsYou = overviewView(proj?.id ?? "p_demo", null).needs_you.length;
    return sendJson(res, 200, {
      default_project: proj
        ? { id: proj.id, key: proj.key, name: proj.name, is_default: true }
        : null,
      projects,
      needs_you_count: needsYou,
      recent_conversations: recentConversations,
      suggestions: SUGGESTIONS,
    });
  }

  if (method === "POST" && pathname === "/api/home/messages") {
    const body = await readJson(req);
    const content = typeof body.content === "string" ? body.content.trim() : "";
    if (!content) return sendError(res, 400, "empty_message", "content is required");
    if (content.length > LIMITS.message_chars) return sendError(res, 422, "message_too_long", "message too long");
    const projectId = "p_demo";
    let conversationId = typeof body.conversation_id === "string" ? body.conversation_id : null;
    if (conversationId && !state.conversations.has(conversationId)) {
      return sendError(res, 404, "conversation_not_found", "conversation not found");
    }
    if (!conversationId) {
      const existing = projectConversations(projectId).find((conversation) => conversation.title === "主聊天");
      conversationId = existing?.id ?? createConversation(projectId, "主聊天").id;
    }
    const queued = conversationMessages(conversationId).filter(
      (message) => message.role === "user" && (message.status === "queued" || message.status === "processing"),
    ).length;
    if (queued >= LIMITS.conversation_queue) {
      return sendError(res, 409, "message_queue_full", "conversation queue is full");
    }
    const message = createMessage(conversationId, "user", content, {
      status: "queued",
      attachments: [],
      queue_order: nextQueueOrder(conversationId),
    });
    setTimeout(() => maybeStartPipeline(conversationId), 50);
    return sendJson(res, 202, { project_id: projectId, conversation_id: conversationId, message });
  }

  /* Projects */
  if (method === "GET" && pathname === "/api/projects") {
    return sendJson(res, 200, {
      items: [...state.projects.values()].map(projectView),
      next_cursor: null,
    });
  }

  if (method === "POST" && pathname === "/api/projects") {
    const body = await readJson(req);
    const name = typeof body.name === "string" && body.name.trim() ? body.name.trim().slice(0, 120) : `未命名项目 ${state.projects.size + 1}`;
    const id = uid("p");
    const keyIndex = state.projects.size + 1;
    const proj = {
      ...defaultProject(),
      id,
      key: `P${keyIndex}`,
      name,
      description: typeof body.description === "string" ? body.description.slice(0, 2000) : "",
      priority: ["P0", "P1", "P2", "P3"].includes(body.priority) ? body.priority : "P1",
      tags: Array.isArray(body.tags) ? body.tags.slice(0, 20) : [],
      is_default: false,
    };
    state.projects.set(id, proj);
    state.events.set(id, []);
    state.seq.set(id, 0);
    state.versions.set(id, []);
    state.publishes.set(id, { project_id: id, slug: null, published_version_id: null, published_url: null, published_entry_route: null, published_at: null });
    state.botStates.set(id, { milo: "idle", nova: "idle", pip: "idle", scout: "idle" });
    state.runSteps.set(id, {});
    state.activity.set(id, []);
    return sendJson(res, 201, projectView(proj));
  }

  let match = pathname.match(/^\/api\/projects\/([^/]+)$/);
  if (match && method === "GET") {
    const proj = state.projects.get(parseBodyId(match[1]));
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    return sendJson(res, 200, projectView(proj));
  }
  if (match && method === "PATCH") {
    const proj = state.projects.get(parseBodyId(match[1]));
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    const body = await readJson(req);
    if (typeof body.slug === "string" && body.slug !== proj.slug) {
      if (proj.published_at) return sendError(res, 409, "slug_locked", "slug is locked after first publish");
      if (!SLUG_RE.test(body.slug)) return sendError(res, 422, "invalid_slug", "invalid slug");
      if (RESERVED_SLUGS.has(body.slug) || body.slug.startsWith("pv-")) return sendError(res, 422, "slug_reserved", "slug reserved");
      if ([...state.projects.values()].some((item) => item.id !== proj.id && item.slug === body.slug)) {
        return sendError(res, 409, "slug_taken", "slug taken");
      }
      proj.slug = body.slug;
    }
    if (typeof body.name === "string") proj.name = body.name.slice(0, 120);
    if (typeof body.description === "string") proj.description = body.description.slice(0, 2000);
    if (typeof body.status === "string") proj.status = body.status;
    if (typeof body.priority === "string") proj.priority = body.priority;
    proj.updated_at = now();
    emit(proj.id, "project.updated", { project_id: proj.id, name: proj.name, status: proj.status, priority: proj.priority, slug: proj.slug, head_version_id: proj.head_version_id, published_version_id: proj.published_version_id });
    return sendJson(res, 200, projectView(proj));
  }

  match = pathname.match(/^\/api\/projects\/([^/]+)\/overview$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    return sendJson(res, 200, overviewView(projectId, url.searchParams.get("conversation_id")));
  }

  match = pathname.match(/^\/api\/projects\/([^/]+)\/set-default$/);
  if (match && method === "POST") {
    const projectId = parseBodyId(match[1]);
    const proj = state.projects.get(projectId);
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    for (const item of state.projects.values()) item.is_default = item.id === proj.id;
    proj.updated_at = now();
    emit(proj.id, "project.updated", {
      project_id: proj.id,
      name: proj.name,
      status: proj.status,
      priority: proj.priority,
      slug: proj.slug,
      head_version_id: proj.head_version_id,
      published_version_id: proj.published_version_id,
    });
    return sendJson(res, 200, projectView(proj));
  }

  match = pathname.match(/^\/api\/projects\/([^/]+)\/agents$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    return sendJson(res, 200, { items: projectAgents(projectId) });
  }

  /* Issues (mock stand-in for docs/api/02 §4) */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/issues$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    const proj = state.projects.get(projectId);
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    const view = url.searchParams.get("view") ?? "board";
    if (!["board", "dag"].includes(view)) {
      return sendError(res, 422, "validation_error", "view must be board or dag");
    }
    const statusFilter = url.searchParams.get("status");
    const priorityFilter = url.searchParams.get("priority");
    const assigneeFilter = url.searchParams.get("assignee_type");
    const labelFilter = url.searchParams.get("label");
    let issues = [...state.issues.values()]
      .filter((issue) => issue.project_id === projectId)
      .filter((issue) => !statusFilter || issue.status === statusFilter)
      .filter((issue) => !priorityFilter || issue.priority === priorityFilter)
      .filter((issue) => !assigneeFilter || issue.assignee_type === assigneeFilter)
      .filter((issue) => !labelFilter || issue.labels.includes(labelFilter))
      .sort((a, b) => a.number - b.number);
    if (view === "dag") {
      const items = issues.map(issueView);
      const idSet = new Set(items.map((item) => item.id));
      return sendJson(res, 200, {
        items,
        layers: dagLayers(issues),
        edges: items.flatMap((item) =>
          item.depends_on
            .filter((dep) => idSet.has(dep))
            .map((dep) => ({ issue_id: item.id, depends_on_issue_id: dep })),
        ),
        next_cursor: null,
      });
    }
    return sendJson(res, 200, { items: issues.map(issueView), next_cursor: null });
  }
  if (match && method === "POST") {
    const projectId = parseBodyId(match[1]);
    const proj = state.projects.get(projectId);
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    const body = await readJson(req);
    const title = typeof body.title === "string" ? body.title.trim() : "";
    if (!title || title.length > 200) {
      return sendError(res, 422, "validation_error", "title must be 1-200 characters", { field: "title" });
    }
    const priority = body.priority === undefined || body.priority === null ? "medium" : body.priority;
    if (!["low", "medium", "high"].includes(priority)) {
      return sendError(res, 422, "validation_error", "invalid priority", { field: "priority" });
    }
    const assigneeType = body.assignee_type === undefined || body.assignee_type === null ? "none" : body.assignee_type;
    if (!["none", "owner", "agent"].includes(assigneeType)) {
      return sendError(res, 422, "validation_error", "invalid assignee_type", { field: "assignee_type" });
    }
    let assigneeAgentId = null;
    if (assigneeType === "agent") {
      if (!PROJECT_AGENTS.some((agent) => agent.id === body.assignee_agent_id)) {
        return sendError(res, 422, "invalid_assignee", "assignee must be a project agent");
      }
      assigneeAgentId = body.assignee_agent_id;
    }
    const description = typeof body.description === "string" ? body.description : "";
    if (description.length > 20000) {
      return sendError(res, 422, "validation_error", "description is too long", { field: "description" });
    }
    const labels = [];
    if (body.labels !== undefined && body.labels !== null) {
      if (!Array.isArray(body.labels) || body.labels.length > 20) {
        return sendError(res, 422, "validation_error", "invalid labels", { field: "labels" });
      }
      for (const raw of body.labels) {
        const label = typeof raw === "string" ? raw.trim() : "";
        if (!label || label.length > 32) {
          return sendError(res, 422, "validation_error", "invalid label", { field: "labels" });
        }
        if (!labels.includes(label)) labels.push(label);
      }
    }
    let estimate = body.estimate === undefined ? null : body.estimate;
    if (estimate !== null) {
      if (!Number.isInteger(estimate) || estimate < 0 || estimate > 1000) {
        return sendError(res, 422, "validation_error", "estimate must be 0-1000", { field: "estimate" });
      }
    }
    let branch = null;
    if (body.branch !== undefined && body.branch !== null) {
      if (typeof body.branch !== "string") {
        return sendError(res, 422, "validation_error", "branch must be a string", { field: "branch" });
      }
      const trimmed = body.branch.trim();
      if (trimmed && !/^[a-z0-9][a-z0-9._/-]{0,63}$/.test(trimmed)) {
        return sendError(res, 422, "validation_error", "branch format is invalid", { field: "branch" });
      }
      branch = trimmed || null;
    }
    const checklist = normalizeChecklist(body.acceptance_checklist);
    if (checklist === null) {
      return sendError(res, 422, "validation_error", "invalid acceptance_checklist", { field: "acceptance_checklist" });
    }
    const dependsOn = [];
    if (body.depends_on !== undefined && body.depends_on !== null) {
      if (!Array.isArray(body.depends_on)) {
        return sendError(res, 422, "validation_error", "depends_on must be an array", { field: "depends_on" });
      }
      for (const raw of body.depends_on) {
        const dep = typeof raw === "string" ? state.issues.get(raw) : null;
        if (!dep || dep.project_id !== projectId) {
          return sendError(res, 422, "issue_not_in_project", "dependency must belong to the same project");
        }
        if (!dependsOn.includes(dep.id)) dependsOn.push(dep.id);
      }
    }
    const number = [...state.issues.values()]
      .filter((issue) => issue.project_id === projectId)
      .reduce((max, issue) => Math.max(max, issue.number), 0) + 1;
    const timestamp = now();
    const issue = {
      id: uid("i"),
      project_id: projectId,
      number,
      key: `${proj.key}-${number}`,
      title,
      description,
      status: "todo",
      priority,
      assignee_type: assigneeType,
      assignee_agent_id: assigneeAgentId,
      labels,
      estimate,
      branch,
      acceptance_checklist: checklist,
      source_ticket_id: null,
      depends_on: dependsOn,
      tickets: [],
      created_at: timestamp,
      updated_at: timestamp,
      completed_at: null,
    };
    state.issues.set(issue.id, issue);
    emit(
      projectId,
      "issue.created",
      { issue: issueEventSummary(issue), summary: `创建 Issue ${issue.key}` },
      { issue_id: issue.id },
    );
    return sendJson(res, 201, issueView(issue));
  }

  match = pathname.match(/^\/api\/issues\/([^/]+)$/);
  if (match && method === "GET") {
    const issue = state.issues.get(parseBodyId(match[1]));
    if (!issue) return sendError(res, 404, "issue_not_found", "Issue not found");
    return sendJson(res, 200, issueDetailView(issue));
  }
  if (match && method === "PATCH") {
    const issue = state.issues.get(parseBodyId(match[1]));
    if (!issue) return sendError(res, 404, "issue_not_found", "Issue not found");
    const body = await readJson(req);
    const readOnly = ["project_id", "number", "key", "source_ticket_id"].filter((name) => name in body);
    if (readOnly.length > 0) {
      return sendError(res, 422, "readonly_field", "fields are read-only", { fields: readOnly });
    }
    const changed = [];
    if ("title" in body) {
      const title = typeof body.title === "string" ? body.title.trim() : "";
      if (!title || title.length > 200) {
        return sendError(res, 422, "validation_error", "title must be 1-200 characters", { field: "title" });
      }
      if (title !== issue.title) {
        issue.title = title;
        changed.push("title");
      }
    }
    if ("description" in body) {
      if (typeof body.description !== "string" || body.description.length > 20000) {
        return sendError(res, 422, "validation_error", "invalid description", { field: "description" });
      }
      if (body.description !== issue.description) {
        issue.description = body.description;
        changed.push("description");
      }
    }
    if ("priority" in body) {
      if (!["low", "medium", "high"].includes(body.priority)) {
        return sendError(res, 422, "validation_error", "invalid priority", { field: "priority" });
      }
      if (body.priority !== issue.priority) {
        issue.priority = body.priority;
        changed.push("priority");
      }
    }
    let statusChangedToDone = false;
    if ("status" in body) {
      if (!["todo", "in_progress", "in_review", "done"].includes(body.status)) {
        return sendError(res, 422, "validation_error", "invalid status", { field: "status" });
      }
      if (body.status !== issue.status) {
        if (body.status === "done") {
          issue.completed_at = now();
          statusChangedToDone = true;
        } else if (issue.status === "done") {
          issue.completed_at = null;
        }
        issue.status = body.status;
        changed.push("status");
      }
    }
    if ("labels" in body) {
      if (!Array.isArray(body.labels) || body.labels.length > 20) {
        return sendError(res, 422, "validation_error", "invalid labels", { field: "labels" });
      }
      const labels = [];
      for (const raw of body.labels) {
        const label = typeof raw === "string" ? raw.trim() : "";
        if (!label || label.length > 32) {
          return sendError(res, 422, "validation_error", "invalid label", { field: "labels" });
        }
        if (!labels.includes(label)) labels.push(label);
      }
      if (JSON.stringify(labels) !== JSON.stringify(issue.labels)) {
        issue.labels = labels;
        changed.push("labels");
      }
    }
    if ("estimate" in body) {
      if (body.estimate !== null && (!Number.isInteger(body.estimate) || body.estimate < 0 || body.estimate > 1000)) {
        return sendError(res, 422, "validation_error", "estimate must be 0-1000", { field: "estimate" });
      }
      if (body.estimate !== issue.estimate) {
        issue.estimate = body.estimate;
        changed.push("estimate");
      }
    }
    if ("branch" in body) {
      let branch = null;
      if (body.branch !== null) {
        if (typeof body.branch !== "string") {
          return sendError(res, 422, "validation_error", "branch must be a string", { field: "branch" });
        }
        const trimmed = body.branch.trim();
        if (trimmed && !/^[a-z0-9][a-z0-9._/-]{0,63}$/.test(trimmed)) {
          return sendError(res, 422, "validation_error", "branch format is invalid", { field: "branch" });
        }
        branch = trimmed || null;
      }
      if (branch !== issue.branch) {
        issue.branch = branch;
        changed.push("branch");
      }
    }
    if ("acceptance_checklist" in body) {
      const checklist = normalizeChecklist(body.acceptance_checklist);
      if (checklist === null) {
        return sendError(res, 422, "validation_error", "invalid acceptance_checklist", { field: "acceptance_checklist" });
      }
      if (JSON.stringify(checklist) !== JSON.stringify(issue.acceptance_checklist)) {
        issue.acceptance_checklist = checklist;
        changed.push("acceptance_checklist");
      }
    }
    if ("assignee_type" in body || "assignee_agent_id" in body) {
      let nextType = "assignee_type" in body ? body.assignee_type : issue.assignee_type;
      let nextAgent = "assignee_agent_id" in body ? body.assignee_agent_id : issue.assignee_agent_id;
      if (!["none", "owner", "agent"].includes(nextType)) {
        return sendError(res, 422, "validation_error", "invalid assignee_type", { field: "assignee_type" });
      }
      if (nextAgent && !("assignee_type" in body) && nextType !== "agent") nextType = "agent";
      if (nextType === "agent") {
        if (!nextAgent || !PROJECT_AGENTS.some((agent) => agent.id === nextAgent)) {
          return sendError(res, 422, "invalid_assignee", "assignee must be a project agent");
        }
      } else {
        nextAgent = null;
      }
      if (nextType !== issue.assignee_type) {
        issue.assignee_type = nextType;
        changed.push("assignee_type");
      }
      if (nextAgent !== issue.assignee_agent_id) {
        issue.assignee_agent_id = nextAgent;
        changed.push("assignee_agent_id");
      }
    }
    if (changed.length > 0) {
      issue.updated_at = now();
      emitIssueUpdated(issue.project_id, issue, changed);
      if (statusChangedToDone) notifyIssueDependents(issue.project_id, issue);
    }
    return sendJson(res, 200, issueView(issue));
  }

  match = pathname.match(/^\/api\/issues\/([^/]+)\/dependencies$/);
  if (match && method === "POST") {
    const issue = state.issues.get(parseBodyId(match[1]));
    if (!issue) return sendError(res, 404, "issue_not_found", "Issue not found");
    const body = await readJson(req);
    const depId = typeof body.depends_on_issue_id === "string" ? body.depends_on_issue_id : "";
    const dep = state.issues.get(depId);
    if (!dep || dep.project_id !== issue.project_id) {
      return sendError(res, 422, "issue_not_in_project", "dependency must belong to the same project");
    }
    if (dep.id === issue.id) {
      return sendError(res, 422, "issue_self_dependency", "an issue cannot depend on itself");
    }
    if (issue.depends_on.includes(dep.id)) {
      return sendError(res, 409, "issue_dependency_exists", "dependency already exists");
    }
    if (wouldCreateIssueCycle(issue.project_id, issue.id, dep.id)) {
      return sendError(res, 422, "issue_dependency_cycle", "dependency would create a cycle");
    }
    issue.depends_on.push(dep.id);
    issue.updated_at = now();
    emitIssueUpdated(issue.project_id, issue, ["depends_on", "blocked"]);
    emitIssueDependencies(issue.project_id, issue);
    return sendJson(res, 201, issueView(issue));
  }

  match = pathname.match(/^\/api\/issues\/([^/]+)\/dependencies\/([^/]+)$/);
  if (match && method === "DELETE") {
    const issue = state.issues.get(parseBodyId(match[1]));
    if (!issue) return sendError(res, 404, "issue_not_found", "Issue not found");
    const depId = parseBodyId(match[2]);
    if (!issue.depends_on.includes(depId)) {
      return sendError(res, 404, "dependency_not_found", "dependency not found");
    }
    issue.depends_on = issue.depends_on.filter((id) => id !== depId);
    issue.updated_at = now();
    emitIssueUpdated(issue.project_id, issue, ["depends_on", "blocked"]);
    emitIssueDependencies(issue.project_id, issue);
    return sendJson(res, 200, issueView(issue));
  }

  match = pathname.match(/^\/api\/issues\/([^/]+)\/dispatch$/);
  if (match && method === "POST") {
    const issue = state.issues.get(parseBodyId(match[1]));
    if (!issue) return sendError(res, 404, "issue_not_found", "Issue not found");
    if (issue.assignee_type !== "agent" || !issue.assignee_agent_id) {
      return sendError(res, 422, "issue_not_assigned", "issue must be assigned to an agent before dispatch");
    }
    const view = issueView(issue);
    if (view.blocked) {
      return sendError(res, 409, "issue_blocked", "issue has unfinished dependencies", { blocked_by: view.blocked_by });
    }
    if (view.active_ticket_id) {
      return sendError(res, 409, "issue_has_active_ticket", "issue already has an active ticket");
    }
    const timestamp = now();
    const ticket = {
      id: uid("t"),
      stage: "working",
      outcome: null,
      source_type: "manual",
      created_at: timestamp,
    };
    issue.tickets.push(ticket);
    if (issue.status === "todo") issue.status = "in_progress";
    issue.updated_at = timestamp;
    emit(
      issue.project_id,
      "ticket.created",
      { ticket: { ...ticket, issue_id: issue.id }, summary: "创建工单（manual）" },
      { issue_id: issue.id, ticket_id: ticket.id },
    );
    emitIssueUpdated(issue.project_id, issue, ["status"]);
    setTimeout(() => {
      ticket.stage = "done";
      ticket.outcome = "delivered";
      if (issue.status !== "done") issue.status = "in_review";
      issue.updated_at = now();
      emit(
        issue.project_id,
        "ticket.updated",
        { ticket: { ...ticket, issue_id: issue.id }, summary: "工单完成（delivered）" },
        { issue_id: issue.id, ticket_id: ticket.id },
      );
      emitIssueUpdated(issue.project_id, issue, ["status"]);
    }, 1200);
    return sendJson(res, 202, { event_id: uid("ev"), issue_id: issue.id, queued: true });
  }

  /* Conversations & messages */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/conversations$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    return sendJson(res, 200, { items: projectConversations(projectId), next_cursor: null });
  }
  if (match && method === "POST") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    const body = await readJson(req);
    const conversation = createConversation(projectId, typeof body.title === "string" && body.title.trim() ? body.title.trim().slice(0, 80) : "新会话");
    emit(projectId, "conversation.created", { conversation });
    return sendJson(res, 201, conversation);
  }

  match = pathname.match(/^\/api\/conversations\/([^/]+)$/);
  if (match && method === "GET") {
    const cid = parseBodyId(match[1]);
    const conversation = state.conversations.get(cid);
    if (!conversation) return sendError(res, 404, "conversation_not_found", "conversation not found");
    return sendJson(res, 200, conversation);
  }
  if (match && method === "PATCH") {
    const cid = parseBodyId(match[1]);
    const conversation = state.conversations.get(cid);
    if (!conversation) return sendError(res, 404, "conversation_not_found", "conversation not found");
    const body = await readJson(req);
    if (typeof body.title === "string") conversation.title = body.title.slice(0, 80);
    if (body.current_version_id !== undefined) {
      if (body.current_version_id !== null) {
        const versions = state.versions.get(conversation.project_id) ?? [];
        const target = versions.find((version) => version.id === body.current_version_id);
        if (!target || target.status !== "verified") {
          return sendError(res, 409, "version_not_verified", "version is not verified");
        }
        if (state.runs.has(cid)) return sendError(res, 409, "conversation_busy", "conversation has an active ticket");
        conversation.current_version_id = target.id;
        conversation.current_branch = target.branch;
      } else {
        conversation.current_version_id = null;
      }
    }
    if (typeof body.current_branch === "string") conversation.current_branch = body.current_branch;
    conversation.updated_at = now();
    emit(conversation.project_id, "conversation.updated", { conversation }, { conversation_id: cid });
    return sendJson(res, 200, conversation);
  }

  match = pathname.match(/^\/api\/conversations\/([^/]+)\/messages$/);
  if (match && method === "GET") {
    const cid = parseBodyId(match[1]);
    if (!state.conversations.has(cid)) return sendError(res, 404, "conversation_not_found", "conversation not found");
    const items = conversationMessages(cid)
      .slice()
      .sort((a, b) => a.created_at.localeCompare(b.created_at) || (a.queue_order ?? 0) - (b.queue_order ?? 0));
    return sendJson(res, 200, { items, next_cursor: null });
  }
  if (match && method === "POST") {
    const cid = parseBodyId(match[1]);
    if (!state.conversations.has(cid)) return sendError(res, 404, "conversation_not_found", "conversation not found");
    const body = await readJson(req);
    const content = typeof body.content === "string" ? body.content.trim() : "";
    if (!content) return sendError(res, 400, "empty_message", "content is required");
    if (content.length > LIMITS.message_chars) return sendError(res, 422, "message_too_long", "message too long");
    const queued = conversationMessages(cid).filter(
      (message) => message.role === "user" && (message.status === "queued" || message.status === "processing"),
    ).length;
    if (queued >= LIMITS.conversation_queue) {
      return sendError(res, 409, "message_queue_full", "conversation queue is full");
    }
    const message = createMessage(cid, "user", content, {
      status: "queued",
      attachments: [],
      queue_order: nextQueueOrder(cid),
    });
    setTimeout(() => maybeStartPipeline(cid), 50);
    return sendJson(res, 202, message);
  }

  match = pathname.match(/^\/api\/messages\/([^/]+)$/);
  if (match && method === "PATCH") {
    const messageId = parseBodyId(match[1]);
    let found = null;
    for (const [cid, list] of state.messages) {
      const message = list.find((item) => item.id === messageId);
      if (message) {
        found = { cid, message };
        break;
      }
    }
    if (!found) return sendError(res, 404, "message_not_found", "message not found");
    if (found.message.role !== "user") return sendError(res, 403, "forbidden", "cannot edit bot/system message");
    if (found.message.status !== "queued") return sendError(res, 409, "message_not_editable", "message is not queued");
    const body = await readJson(req);
    const content = typeof body.content === "string" ? body.content.trim() : "";
    if (!content) return sendError(res, 400, "empty_message", "content is required");
    if (content.length > LIMITS.message_chars) return sendError(res, 422, "message_too_long", "message too long");
    const updated = updateMessage(found.cid, messageId, { content });
    return sendJson(res, 200, updated);
  }
  if (match && method === "DELETE") {
    const messageId = parseBodyId(match[1]);
    let found = null;
    for (const [cid, list] of state.messages) {
      const message = list.find((item) => item.id === messageId);
      if (message) {
        found = { cid, message };
        break;
      }
    }
    if (!found) return sendError(res, 404, "message_not_found", "message not found");
    if (found.message.role !== "user") return sendError(res, 403, "forbidden", "cannot cancel bot/system message");
    if (found.message.status === "cancelled") return sendJson(res, 200, { id: messageId, status: "cancelled" });
    if (found.message.status !== "queued") return sendError(res, 409, "message_not_cancellable", "message is not queued");
    updateMessage(found.cid, messageId, { status: "cancelled" });
    return sendJson(res, 200, { id: messageId, status: "cancelled" });
  }

  match = pathname.match(/^\/api\/conversations\/([^/]+)\/stop$/);
  if (match && method === "POST") {
    const cid = parseBodyId(match[1]);
    const conversation = state.conversations.get(cid);
    if (!conversation) return sendError(res, 404, "conversation_not_found", "conversation not found");
    const body = await readJson(req);
    const cancelQueued = body.cancel_queued !== false;
    const run = state.runs.get(cid);
    if (!run) {
      return sendJson(res, 200, { stopped: false, ticket_id: null, cancelled_message_ids: [] });
    }
    const cancelledIds = cancelRun(run, cancelQueued) ?? [];
    return sendJson(res, 202, {
      stopped: true,
      ticket_id: run.ticketId,
      cancelled_message_ids: cancelledIds,
      preserved_draft_version_id: null,
    });
  }

  /* Cards & requests */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/cards$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    const stateFilter = url.searchParams.get("state");
    const kindFilter = url.searchParams.get("kind");
    const cidFilter = url.searchParams.get("conversation_id");
    let items = [];
    for (const conversation of projectConversations(projectId)) {
      if (cidFilter && conversation.id !== cidFilter) continue;
      items.push(...conversationCards(conversation.id));
    }
    items = items
      .filter((card) => (!stateFilter || card.state === stateFilter) && (!kindFilter || card.kind === kindFilter))
      .sort((a, b) => (a.created_at ?? "").localeCompare(b.created_at ?? ""));
    return sendJson(res, 200, { items, next_cursor: null });
  }

  match = pathname.match(/^\/api\/cards\/([^/]+)\/actions$/);
  if (match && method === "POST") {
    const cardId = parseBodyId(match[1]);
    let found = null;
    for (const list of state.cards.values()) {
      const card = list.find((item) => item.id === cardId);
      if (card) {
        found = card;
        break;
      }
    }
    if (!found) return sendError(res, 404, "card_not_found", "card not found");
    if (["approval", "question", "connector_auth"].includes(found.kind)) {
      return sendError(res, 422, "card_action_not_supported", "use /requests/{id}/respond for request cards");
    }
    const body = await readJson(req);
    if (body.action === "dismiss") {
      const card = updateCard(found, { state: "dismissed" });
      return sendJson(res, 200, card);
    }
    if (body.action === "retry") {
      const card = updateCard(found, { state: "completed" });
      return sendJson(res, 200, card);
    }
    return sendError(res, 422, "card_action_not_supported", "unsupported card action");
  }

  match = pathname.match(/^\/api\/requests\/([^/]+)$/);
  if (match && method === "GET") {
    const request = state.requests.get(parseBodyId(match[1]));
    if (!request) return sendError(res, 404, "request_not_found", "request not found");
    return sendJson(res, 200, requestView(request));
  }

  match = pathname.match(/^\/api\/requests\/([^/]+)\/respond$/);
  if (match && method === "POST") {
    const requestId = parseBodyId(match[1]);
    const request = state.requests.get(requestId);
    if (!request) return sendError(res, 404, "request_not_found", "request not found");
    const body = await readJson(req);
    const action = typeof body.action === "string" ? body.action : "";
    const value = body.value ?? null;
    const card = conversationCards(request.conversation_id).find((item) => item.id === request.card_id) ?? null;
    if (request.status === "expired") return sendError(res, 410, "request_expired", "request has expired");
    if (request.status === "cancelled") return sendError(res, 409, "request_cancelled", "request was cancelled");
    if (request.status === "answered") {
      const same = request.action === action && JSON.stringify(request.value ?? null) === JSON.stringify(value);
      if (same) {
        return sendJson(res, 200, {
          request: { id: request.id, status: request.status, answered_at: request.answered_at },
          card: card ? { id: card.id, state: card.state } : null,
          accepted: true,
          idempotent: true,
        });
      }
      return sendError(res, 409, "request_already_answered", "request already answered with a different value");
    }
    const allowed =
      request.kind === "approval"
        ? ["approve", "deny", "always_allow"]
        : request.kind === "question"
          ? ["answer"]
          : ["complete", "cancel"];
    if (!allowed.includes(action)) return sendError(res, 422, "invalid_action", "unsupported action for this request");
    if (request.kind === "question" && (value === null || value === undefined || value === "")) {
      return sendError(res, 422, "invalid_action", "question answer is required");
    }
    request.status = "answered";
    request.answered_at = now();
    request.action = action;
    request.value = value;
    if (card) updateCard(card, { state: "answered" });
    emit(request.project_id, "request.updated", { request: requestView(request) }, { conversation_id: request.conversation_id, ticket_id: request.ticket_id });
    setTimeout(() => resumeAfterAnswer(request, action), 50);
    return sendJson(res, 200, {
      request: { id: request.id, status: request.status, answered_at: request.answered_at },
      card: card ? { id: card.id, state: card.state } : null,
      accepted: true,
      idempotent: false,
    });
  }

  /* Versions / preview */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/versions$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    const items = (state.versions.get(projectId) ?? []).slice().sort((a, b) => b.number - a.number);
    return sendJson(res, 200, { items, next_cursor: null });
  }

  match = pathname.match(/^\/api\/versions\/([^/]+)$/);
  if (match && method === "GET") {
    const versionId = parseBodyId(match[1]);
    let found = null;
    for (const versions of state.versions.values()) {
      const version = versions.find((item) => item.id === versionId);
      if (version) {
        found = version;
        break;
      }
    }
    if (!found) return sendError(res, 404, "version_not_found", "version not found");
    return sendJson(res, 200, found);
  }

  match = pathname.match(/^\/api\/projects\/([^/]+)\/versions\/([^/]+)\/preview-link$/);
  if (match && (method === "POST" || method === "DELETE")) {
    const projectId = parseBodyId(match[1]);
    const versionId = parseBodyId(match[2]);
    const versions = state.versions.get(projectId);
    const version = versions?.find((item) => item.id === versionId);
    if (!version) return sendError(res, 404, "version_not_found", "version not found");
    if (method === "DELETE") {
      version.preview_enabled = false;
      emit(projectId, "preview.updated", { version_id: versionId, preview_slug: version.preview_slug, preview_url: null, preview_enabled: false }, { ticket_id: version.ticket_id });
      return sendJson(res, 200, { version_id: versionId, preview_enabled: false });
    }
    if (version.status !== "verified") return sendError(res, 409, "version_not_verified", "version is not verified");
    const body = await readJson(req);
    const rotate = body.rotate === true;
    if (!version.preview_slug || rotate || !version.preview_enabled) {
      version.preview_slug = `pv-${randHex(8)}`;
    }
    version.preview_enabled = true;
    version.preview_url = `${PREVIEW_ORIGIN}/preview/${version.preview_slug}/`;
    emit(
      projectId,
      "preview.updated",
      { version_id: versionId, preview_slug: version.preview_slug, preview_url: version.preview_url, preview_enabled: true },
      { ticket_id: version.ticket_id },
    );
    return sendJson(res, 200, {
      version_id: versionId,
      preview_slug: version.preview_slug,
      preview_url: version.preview_url,
      preview_enabled: true,
    });
  }

  /* Publish */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/publish$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    return sendJson(res, 200, publishView(projectId));
  }
  if (match && method === "POST") {
    const projectId = parseBodyId(match[1]);
    const proj = state.projects.get(projectId);
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    const body = await readJson(req);
    const versions = state.versions.get(projectId) ?? [];
    const requestedId = typeof body.version_id === "string" ? body.version_id : null;
    const latestVerified = versions.filter((version) => version.status === "verified").sort((a, b) => b.number - a.number)[0] ?? null;
    let version = requestedId
      ? versions.find((item) => item.id === requestedId)
      : versions.find((item) => item.id === proj.head_version_id) ?? latestVerified;
    if (!version) return sendError(res, 404, "version_not_found", "version not found");
    if (version.status !== "verified") return sendError(res, 409, "version_not_verified", "version is not verified");
    const entryRoute = typeof body.entry_route === "string" && body.entry_route ? body.entry_route : "/";
    const pages = (version.pages ?? []).map((page) => page.path);
    if (!pages.includes(entryRoute)) return sendError(res, 409, "entry_route_not_found", "entry route not found in version pages");
    const base = state.publishes.get(projectId);
    let slug = base.slug ?? proj.slug ?? null;
    const bodySlug = typeof body.slug === "string" ? body.slug.trim() : "";
    if (base.published_at) {
      if (bodySlug && bodySlug !== slug) return sendError(res, 409, "slug_locked", "slug is locked after first publish");
    } else if (bodySlug) {
      if (!SLUG_RE.test(bodySlug)) return sendError(res, 422, "invalid_slug", "slug format is invalid");
      if (RESERVED_SLUGS.has(bodySlug) || bodySlug.startsWith("pv-")) return sendError(res, 422, "slug_reserved", "slug is reserved");
      if ([...state.projects.values()].some((item) => item.id !== projectId && item.slug === bodySlug)) {
        return sendError(res, 409, "slug_taken", "slug is taken");
      }
      slug = bodySlug;
    } else if (!slug) {
      slug = `app-${randHex(2)}`;
    }
    base.slug = slug;
    base.published_version_id = version.id;
    base.published_entry_route = entryRoute;
    base.published_at = now();
    base.published_url = `${PUBLISH_ORIGIN}/app/${slug}/`;
    proj.slug = slug;
    proj.published_version_id = version.id;
    proj.published_entry_route = entryRoute;
    proj.published_at = base.published_at;
    proj.updated_at = now();
    const view = publishView(projectId);
    emit(
      projectId,
      "publish.updated",
      {
        project_id: projectId,
        slug,
        published_version_id: version.id,
        published_url: base.published_url,
        published_entry_route: entryRoute,
        published_at: base.published_at,
      },
      { ticket_id: version.ticket_id },
    );
    return sendJson(res, 200, view);
  }

  match = pathname.match(/^\/api\/projects\/([^/]+)\/unpublish$/);
  if (match && method === "POST") {
    const projectId = parseBodyId(match[1]);
    const proj = state.projects.get(projectId);
    if (!proj) return sendError(res, 404, "project_not_found", "project not found");
    const base = state.publishes.get(projectId);
    base.published_version_id = null;
    base.published_url = null;
    base.published_entry_route = null;
    proj.published_version_id = null;
    proj.published_entry_route = null;
    proj.updated_at = now();
    const view = publishView(projectId);
    emit(
      projectId,
      "publish.updated",
      {
        project_id: projectId,
        slug: base.slug,
        published_version_id: null,
        published_url: null,
        published_entry_route: null,
        published_at: base.published_at,
      },
    );
    return sendJson(res, 200, view);
  }

  /* SSE */
  match = pathname.match(/^\/api\/projects\/([^/]+)\/events$/);
  if (match && method === "GET") {
    const projectId = parseBodyId(match[1]);
    if (!state.projects.has(projectId)) return sendError(res, 404, "project_not_found", "project not found");
    return openSse(req, res, projectId, url);
  }

  return sendError(res, 404, "not_found", `no mock route for ${method} ${pathname}`);
}

function openSse(req, res, projectId, url) {
  const events = state.events.get(projectId) ?? [];
  const latestSeq = state.seq.get(projectId) ?? 0;
  const retainedFrom = 1;
  const headerCursor = req.headers["last-event-id"];
  const queryCursor = url.searchParams.get("after_seq");
  const rawCursor = headerCursor !== undefined ? headerCursor : queryCursor;
  const cursor = rawCursor !== null && rawCursor !== undefined && Number.isFinite(Number(rawCursor)) ? Number(rawCursor) : null;

  res.writeHead(200, {
    "Content-Type": "text/event-stream; charset=utf-8",
    "Cache-Control": "no-cache, no-store",
    Connection: "keep-alive",
    "X-Accel-Buffering": "no",
  });

  if (cursor !== null && cursor < retainedFrom - 1) {
    res.write(
      `event: resync\ndata: ${JSON.stringify({ project_id: projectId, latest_seq: latestSeq, retained_from_seq: retainedFrom, reason: "cursor_expired" })}\n\n`,
    );
    res.end();
    return;
  }

  const hello = {
    project_id: projectId,
    latest_seq: latestSeq,
    retained_from_seq: retainedFrom,
    replayed: cursor !== null,
  };
  res.write(`event: hello\ndata: ${JSON.stringify(hello)}\n\n`);

  if (cursor !== null) {
    for (const envelope of events) {
      if (envelope.seq <= cursor) continue;
      res.write(`id: ${envelope.seq}\nevent: ${envelope.type}\ndata: ${JSON.stringify(envelope)}\n\n`);
    }
  }

  const client = { res, conversationId: url.searchParams.get("conversation_id") };
  const clients = state.sseClients.get(projectId) ?? new Set();
  clients.add(client);
  state.sseClients.set(projectId, clients);
  const ping = setInterval(() => {
    try {
      res.write(": ping\n\n");
    } catch {
      // closed
    }
  }, 15000);
  req.on("close", () => {
    clearInterval(ping);
    clients.delete(client);
  });
}

/* ------------------------------------------------------------------ */
/* App state mock (atomsdb-shaped) + preview/published app HTML        */
/* ------------------------------------------------------------------ */

function appNamespaceFor(url) {
  const match = url.pathname.match(/^\/api\/apps\/([^/]+)\/state/);
  return match ? decodeURIComponent(match[1]) : null;
}

function nsStore(namespace) {
  if (!state.appState.has(namespace)) state.appState.set(namespace, new Map());
  return state.appState.get(namespace);
}

function clientState(namespace, clientId) {
  const ns = nsStore(namespace);
  if (!ns.has(clientId)) ns.set(clientId, new Map());
  return ns.get(clientId);
}

function validClientId(value) {
  return typeof value === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(value);
}

async function handleAppState(req, res, url) {
  const namespace = appNamespaceFor(url);
  if (!namespace) return sendError(res, 404, "app_not_found", "app not found");
  const method = req.method ?? "GET";
  const rest = url.pathname.replace(`/api/apps/${encodeURIComponent(namespace)}/state`, "");
  if (namespace.startsWith("pv-")) {
    const known = [...state.versions.values()].some((versions) => versions.some((version) => version.preview_slug === namespace));
    if (!known) return sendError(res, 404, "app_not_found", "preview not found");
  } else if (![...state.projects.values()].some((proj) => proj.slug === namespace)) {
    return sendError(res, 404, "app_not_found", "app not found");
  }

  if (rest === "" || rest === "/") {
    if (method === "GET") {
      const clientId = url.searchParams.get("client_id");
      if (!validClientId(clientId)) return sendError(res, 400, "invalid_client_id", "client_id is required");
      const prefix = url.searchParams.get("prefix") ?? "";
      const limit = Math.min(Number(url.searchParams.get("limit") ?? 200) || 200, 1000);
      const map = clientState(namespace, clientId);
      const items = [...map.entries()]
        .filter(([key]) => key.startsWith(prefix))
        .sort(([a], [b]) => a.localeCompare(b))
        .slice(0, limit)
        .map(([key, entry]) => ({ key, ...entry }));
      return sendJson(res, 200, { namespace, client_id: clientId, items, total: items.length });
    }
    if (method === "POST" && rest === "/batch") {
      // handled below (unreachable here)
    }
    return sendError(res, 404, "not_found", "not found");
  }

  if (rest === "/batch" && method === "POST") {
    const body = await readJson(req);
    const clientId = body.client_id;
    if (!validClientId(clientId)) return sendError(res, 400, "invalid_client_id", "client_id is required");
    const operations = Array.isArray(body.operations) ? body.operations : [];
    if (operations.length > 50) return sendError(res, 413, "payload_too_large", "too many batch operations");
    const map = clientState(namespace, clientId);
    const results = [];
    for (const op of operations) {
      if (!op || typeof op.key !== "string" || !/^[A-Za-z0-9._:-]{1,128}$/.test(op.key)) {
        return sendError(res, 400, "invalid_key", "invalid key");
      }
      if (op.op === "put") {
        const serialized = JSON.stringify(op.value ?? null);
        if (Buffer.byteLength(serialized) > 64 * 1024) return sendError(res, 413, "payload_too_large", "value too large");
        if (!map.has(op.key) && map.size >= 256) return sendError(res, 413, "app_state_quota_exceeded", "too many keys");
        map.set(op.key, { value: op.value ?? null, updated_at: now() });
        results.push({ op: "put", key: op.key });
      } else if (op.op === "delete") {
        map.delete(op.key);
        results.push({ op: "delete", key: op.key });
      } else {
        return sendError(res, 422, "validation_error", "invalid batch operation");
      }
    }
    return sendJson(res, 200, { applied: results.length, results });
  }

  const key = decodeURIComponent(rest.slice(1));
  if (!/^[A-Za-z0-9._:-]{1,128}$/.test(key)) return sendError(res, 400, "invalid_key", "invalid key");
  if (method === "GET") {
    const clientId = url.searchParams.get("client_id");
    if (!validClientId(clientId)) return sendError(res, 400, "invalid_client_id", "client_id is required");
    const entry = clientState(namespace, clientId).get(key);
    if (!entry) return sendError(res, 404, "state_not_found", "state not found");
    return sendJson(res, 200, { key, ...entry });
  }
  if (method === "PUT") {
    const body = await readJson(req);
    const clientId = body.client_id;
    if (!validClientId(clientId)) return sendError(res, 400, "invalid_client_id", "client_id is required");
    const serialized = JSON.stringify(body.value ?? null);
    if (Buffer.byteLength(serialized) > 64 * 1024) return sendError(res, 413, "payload_too_large", "value too large");
    const map = clientState(namespace, clientId);
    if (!map.has(key) && map.size >= 256) return sendError(res, 413, "app_state_quota_exceeded", "too many keys");
    const entry = { value: body.value ?? null, updated_at: now() };
    map.set(key, entry);
    return sendJson(res, 200, { key, ...entry });
  }
  if (method === "DELETE") {
    const clientId = url.searchParams.get("client_id");
    if (!validClientId(clientId)) return sendError(res, 400, "invalid_client_id", "client_id is required");
    const deleted = clientState(namespace, clientId).delete(key);
    return sendJson(res, 200, { key, deleted });
  }
  return sendError(res, 405, "not_found", "method not allowed");
}

const APP_HTML = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>山野咖啡 · 品牌官网</title>
<style>
  :root { --paper:#f6f1e8; --ink:#2c2a26; --muted:#6d675f; --green:#3f6b4f; --line:#ded6c8; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; background:var(--paper); color:var(--ink); line-height:1.55; }
  header { display:flex; align-items:center; justify-content:space-between; padding:18px 28px; border-bottom:1px solid var(--line); }
  .brand { font-weight:700; letter-spacing:.08em; text-transform:uppercase; font-size:14px; }
  nav a { color:var(--muted); text-decoration:none; margin-left:18px; font-size:13px; }
  .hero { padding:56px 28px 40px; max-width:880px; margin:0 auto; }
  .hero h1 { font-size:34px; line-height:1.2; margin:0 0 12px; }
  .hero p { color:var(--muted); max-width:520px; margin:0; }
  section { max-width:880px; margin:0 auto; padding:24px 28px 36px; }
  h2 { font-size:18px; margin:0 0 14px; }
  .menu { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; }
  .menu article { background:#fff; border:1px solid var(--line); border-radius:12px; padding:14px; }
  .menu h3 { margin:0 0 4px; font-size:14px; }
  .menu p { margin:0; color:var(--muted); font-size:12px; }
  .price { color:var(--green); font-weight:600; font-size:12px; margin-top:8px; }
  form { background:#fff; border:1px solid var(--line); border-radius:14px; padding:18px; display:grid; gap:10px; max-width:480px; }
  label { display:grid; gap:4px; font-size:12px; color:var(--muted); }
  input, select { font:inherit; padding:8px 10px; border:1px solid var(--line); border-radius:8px; background:#fff; }
  button { font:inherit; padding:10px 16px; border:0; border-radius:999px; background:var(--green); color:#fff; font-weight:600; cursor:pointer; }
  button:disabled { opacity:.6; cursor:wait; }
  .status { font-size:12px; min-height:18px; }
  .status.err { color:#b42318; }
  .status.ok { color:var(--green); }
  .saved { max-width:480px; margin-top:14px; }
  .saved li { font-size:12px; color:var(--muted); }
  footer { border-top:1px solid var(--line); padding:18px 28px; font-size:12px; color:var(--muted); text-align:center; }
</style>
</head>
<body>
<header>
  <span class="brand">山野咖啡 · Wild Bean</span>
  <nav><a href="#menu">菜单</a><a href="#booking">到店预约</a></nav>
</header>
<main>
  <div class="hero">
    <h1>把山野的安静，装进一杯咖啡</h1>
    <p>每日手冲、当季豆单与周末烘焙。预约到店，我们会为你留一张靠窗的桌子。</p>
  </div>
  <section id="menu">
    <h2>当季菜单</h2>
    <div class="menu">
      <article><h3>山野手冲</h3><p>保山豆，柑橘与红茶尾韵</p><div class="price">¥32</div></article>
      <article><h3>云顶拿铁</h3><p>燕麦奶与焦糖坚果调</p><div class="price">¥34</div></article>
      <article><h3>冷萃橙香</h3><p>冷萃 16 小时，鲜橙皮</p><div class="price">¥30</div></article>
    </div>
  </section>
  <section id="booking">
    <h2>到店预约</h2>
    <form id="booking-form" novalidate>
      <label>姓名 <input name="name" placeholder="怎么称呼你" required /></label>
      <label>手机号 <input name="phone" placeholder="用于到店确认" required /></label>
      <label>到店时间 <input name="time" type="datetime-local" required /></label>
      <label>人数
        <select name="party"><option value="1">1 位</option><option value="2">2 位</option><option value="3">3 位</option><option value="4">4 位</option></select>
      </label>
      <button type="submit">提交预约</button>
      <p id="status" class="status" role="status"></p>
    </form>
    <div class="saved">
      <h2>最近预约记录（atomsdb 持久化）</h2>
      <ul id="saved-list"><li>加载中…</li></ul>
    </div>
  </section>
</main>
<footer>山野咖啡 · 本页为 S1-07 mock 验收样例（atomsdb 接入演示）</footer>
<script src="/sdk.js"></script>
<script>
  const form = document.getElementById("booking-form");
  const statusEl = document.getElementById("status");
  const savedList = document.getElementById("saved-list");

  function setStatus(text, kind) { statusEl.textContent = text; statusEl.className = "status " + (kind || ""); }

  async function renderSaved() {
    try {
      const items = await window.atomsdb.list("booking:");
      savedList.innerHTML = "";
      if (!items.length) {
        const li = document.createElement("li");
        li.textContent = "还没有预约记录，提交一次试试。";
        savedList.appendChild(li);
        return;
      }
      for (const item of items.slice(-5).reverse()) {
        const li = document.createElement("li");
        const v = item.value || {};
        li.textContent = (v.name || "访客") + " · " + (v.party || 1) + " 位 · " + (v.time || "") + " · " + item.key;
        savedList.appendChild(li);
      }
    } catch (error) {
      savedList.innerHTML = "";
      const li = document.createElement("li");
      li.textContent = "读取失败：" + (error && error.message ? error.message : String(error));
      savedList.appendChild(li);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const name = String(data.get("name") || "").trim();
    const phone = String(data.get("phone") || "").trim();
    const time = String(data.get("time") || "").trim();
    const party = Number(data.get("party") || 1);
    if (!name || !phone || !time) { setStatus("请填写姓名、手机号和到店时间。", "err"); return; }
    if (!/^[0-9+\\- ]{6,20}$/.test(phone)) { setStatus("手机号格式不正确。", "err"); return; }
    const button = form.querySelector("button");
    button.disabled = true;
    setStatus("正在提交…", "");
    try {
      const record = { name, phone, time, party, createdAt: new Date().toISOString() };
      await window.atomsdb.set("booking:last", record);
      await window.atomsdb.set("booking:" + Date.now(), record);
      setStatus("已收到，我们会在 24 小时内回电。", "ok");
      form.reset();
      await renderSaved();
    } catch (error) {
      setStatus("提交失败：" + (error && error.message ? error.message : String(error)), "err");
    } finally {
      button.disabled = false;
    }
  });

  renderSaved();
</script>
</body>
</html>`;

const SDK_JS = `/* Minimal mock of the /sdk.js atomsdb runtime (docs/api/09-apps-runtime.md). */
(function () {
  var CLIENT_KEY = "atomsdb:client_id";
  function getClientId() {
    try {
      var existing = localStorage.getItem(CLIENT_KEY);
      if (existing) return existing;
      var id = (crypto && crypto.randomUUID) ? crypto.randomUUID() : (Date.now().toString(16) + Math.random().toString(16).slice(2, 10));
      localStorage.setItem(CLIENT_KEY, id);
      return id;
    } catch (e) {
      if (!window.__atomsdbMemClientId) {
        window.__atomsdbMemClientId = "mem_" + Math.random().toString(16).slice(2, 18);
      }
      return window.__atomsdbMemClientId;
    }
  }
  function namespace() {
    var m = location.pathname.match(/^\\/preview\\/(pv-[^/]+)/);
    if (m) return m[1];
    m = location.pathname.match(/^\\/app\\/([^/]+)/);
    if (m) return decodeURIComponent(m[1]);
    return "unknown";
  }
  function base() { return "/api/apps/" + encodeURIComponent(namespace()) + "/state"; }
  function clientId() { return getClientId(); }
  async function request(url, options) {
    var response = await fetch(url, Object.assign({ headers: { "Content-Type": "application/json" } }, options || {}));
    var payload = await response.json().catch(function () { return {}; });
    if (!response.ok) {
      var err = new Error((payload.error && payload.error.message) || ("HTTP " + response.status));
      err.code = payload.error && payload.error.code;
      err.status = response.status;
      window.atomsdb.lastError = err;
      throw err;
    }
    window.atomsdb.lastError = null;
    return payload;
  }
  window.atomsdb = {
    clientId: getClientId(),
    lastError: null,
    get: async function (key) {
      var response = await fetch(base() + "/" + encodeURIComponent(key) + "?client_id=" + encodeURIComponent(clientId()));
      if (response.status === 404) { window.atomsdb.lastError = null; return null; }
      var payload = await response.json();
      if (!response.ok) {
        var err = new Error((payload.error && payload.error.message) || ("HTTP " + response.status));
        err.code = payload.error && payload.error.code; err.status = response.status;
        window.atomsdb.lastError = err; throw err;
      }
      return payload.value;
    },
    set: async function (key, value) {
      var payload = await request(base() + "/" + encodeURIComponent(key), { method: "PUT", body: JSON.stringify({ client_id: clientId(), value: value }) });
      return payload.value;
    },
    remove: async function (key) {
      var payload = await request(base() + "/" + encodeURIComponent(key) + "?client_id=" + encodeURIComponent(clientId()), { method: "DELETE" });
      return !!payload.deleted;
    },
    list: async function (prefix) {
      var payload = await request(base() + "?client_id=" + encodeURIComponent(clientId()) + "&prefix=" + encodeURIComponent(prefix || ""));
      return (payload.items || []).map(function (item) { return { key: item.key, value: item.value }; });
    },
    batch: async function (operations) {
      var payload = await request(base() + "/batch", { method: "POST", body: JSON.stringify({ client_id: clientId(), operations: operations }) });
      return payload.results || [];
    }
  };
})();`;

function handleStatic(req, res, url) {
  const { pathname } = url;
  if (pathname === "/sdk.js") {
    res.writeHead(200, { "Content-Type": "application/javascript; charset=utf-8", "Cache-Control": "no-store" });
    res.end(SDK_JS);
    return true;
  }
  if (/^\/preview\/(pv-[^/]+)\/?/.test(pathname)) {
    sendHtml(res, 200, APP_HTML);
    return true;
  }
  const appMatch = pathname.match(/^\/app\/([^/]+)\/?/);
  if (appMatch) {
    const slug = decodeURIComponent(appMatch[1]);
    const exists = [...state.projects.values()].some((proj) => proj.slug === slug);
    if (!exists) {
      sendHtml(res, 404, "<!doctype html><title>404</title><h1>404 · 应用未发布</h1>");
      return true;
    }
    sendHtml(res, 200, APP_HTML);
    return true;
  }
  return false;
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);
    if (url.pathname.startsWith("/api/")) {
      await handleApi(req, res, url);
      return;
    }
    if (handleStatic(req, res, url)) return;
    sendJson(res, 404, { error: { code: "not_found", message: "not found" }, request_id: uid("req") });
  } catch (error) {
    console.error("[mock] unhandled error:", error);
    if (!res.headersSent) sendError(res, 500, "internal_error", "mock server error");
    else res.end();
  }
});

server.listen(PORT, HOST, () => {
  console.log(`[mock] Super Atoms S1 mock API on http://127.0.0.1:${PORT}`);
  console.log(`[mock] dashboard dev proxy target: VITE_API_PROXY_TARGET=http://127.0.0.1:${PORT}`);
  console.log(`[mock] preview origin: ${PREVIEW_ORIGIN} · publish origin: ${PUBLISH_ORIGIN}`);
});
