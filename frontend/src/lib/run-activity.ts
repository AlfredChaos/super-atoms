export type StepPhase = "done" | "working" | "failed" | "pending";

export interface RunStepLike {
  key: string;
  ticket_id: string | null;
  assignment_id: string | null;
  agent_key: string;
  run_id?: string | null;
  round_index?: number | null;
  step_index: number;
  title: string;
  status: string;
  detail: string | null;
  started_at: number;
  updated_at: number;
  finished_at: number | null;
}

export interface TicketTerminalSignal {
  stage?: string | null;
  outcome?: string | null;
}

export interface ActivityStepView {
  key: string;
  /** 1-based ordinal in the group (step_index may start at 0). */
  number: number;
  phase: StepPhase;
  title: string;
  pillLabel: string | null;
  pillValue: string | null;
  startedAt: number;
}

export interface ActivityGroup {
  key: string;
  ticketId: string | null;
  assignmentId: string | null;
  agentKey: string;
  status: "working" | "done" | "failed";
  steps: ActivityStepView[];
  startedAt: number;
  finishedAt: number | null;
}

export interface ActivityRunContext {
  /** Conversation-level run is still in flight (processing/queued message or active steps). */
  runActive?: boolean;
}

interface ToolSpec {
  title: string;
  verb: string;
}

const TOOL_SPECS: Record<string, ToolSpec> = {
  file_write: { title: "写入文件", verb: "写入" },
  write_file: { title: "写入文件", verb: "写入" },
  create_file: { title: "写入文件", verb: "写入" },
  write: { title: "写入文件", verb: "写入" },
  file_edit: { title: "更新文件", verb: "更新" },
  edit_file: { title: "更新文件", verb: "更新" },
  str_replace: { title: "更新文件", verb: "更新" },
  replace_in_file: { title: "更新文件", verb: "更新" },
  apply_patch: { title: "更新文件", verb: "更新" },
  file_read: { title: "读取文件", verb: "读取" },
  read_file: { title: "读取文件", verb: "读取" },
  view_file: { title: "读取文件", verb: "读取" },
  file_list: { title: "浏览文件", verb: "浏览" },
  list_files: { title: "浏览文件", verb: "浏览" },
  list_dir: { title: "浏览文件", verb: "浏览" },
  glob: { title: "浏览文件", verb: "浏览" },
  search_files: { title: "浏览文件", verb: "浏览" },
  file_delete: { title: "删除文件", verb: "删除" },
  delete_file: { title: "删除文件", verb: "删除" },
  remove_file: { title: "删除文件", verb: "删除" },
  run_command: { title: "运行命令", verb: "运行" },
  shell: { title: "运行命令", verb: "运行" },
  bash: { title: "运行命令", verb: "运行" },
  terminal: { title: "运行命令", verb: "运行" },
  exec: { title: "运行命令", verb: "运行" },
  command: { title: "运行命令", verb: "运行" },
  web_search: { title: "搜索资料", verb: "搜索" },
  search_web: { title: "搜索资料", verb: "搜索" },
  build_version: { title: "构建版本", verb: "构建" },
  build: { title: "构建版本", verb: "构建" },
  verify: { title: "验收检查", verb: "验收" },
  acceptance_check: { title: "验收检查", verb: "验收" },
  // Milo system tools (W7-P2-3): chat tool steps get their own Chinese labels.
  create_project: { title: "创建项目", verb: "创建" },
  create_issue: { title: "创建 Issue", verb: "创建" },
  add_issue_dependency: { title: "添加依赖", verb: "添加" },
  remove_issue_dependency: { title: "移除依赖", verb: "移除" },
  update_project: { title: "更新项目", verb: "更新" },
  update_issue: { title: "更新 Issue", verb: "更新" },
  create_schedule: { title: "创建定时任务", verb: "创建" },
  update_schedule: { title: "更新定时任务", verb: "更新" },
  toggle_schedule: { title: "切换定时任务", verb: "切换" },
  set_default_project: { title: "设置默认项目", verb: "设置" },
  remember: { title: "记录项目记忆", verb: "记录" },
  list_projects: { title: "查看项目", verb: "查看" },
  list_issues: { title: "查看 Issue", verb: "查看" },
  get_project: { title: "查看项目详情", verb: "查看" },
  get_issue: { title: "查看 Issue 详情", verb: "查看" },
  get_issue_dag: { title: "查看依赖图", verb: "查看" },
  list_versions: { title: "查看版本", verb: "查看" },
  get_version: { title: "查看版本详情", verb: "查看" },
  get_project_overview: { title: "查看项目概览", verb: "查看" },
  list_schedules: { title: "查看定时任务", verb: "查看" },
  list_conversations: { title: "查看会话", verb: "查看" },
  list_agents: { title: "查看智能体", verb: "查看" },
  list_skills: { title: "查看技能", verb: "查看" },
  list_connectors: { title: "查看连接器", verb: "查看" },
};

const MAX_TITLE_CHARS = 80;
const MAX_PILL_CHARS = 72;
const MAX_PLAIN_DETAIL_CHARS = 120;

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function parseJson(value: string | null | undefined): unknown {
  const text = (value ?? "").trim();
  if (!text || (text[0] !== "{" && text[0] !== "[")) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

function pickString(record: Record<string, unknown> | null, keys: string[]): string | null {
  if (!record) return null;
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return null;
}

function cleanToken(value: string | null | undefined, maxChars: number): string | null {
  if (!value) return null;
  const text = value.replace(/\s+/g, " ").trim();
  if (!text) return null;
  if (/[\r\n]/.test(value)) return null;
  if (text.startsWith("{") || text.startsWith("[")) return null;
  return text.length > maxChars ? `${text.slice(0, maxChars - 1)}…` : text;
}

function toolNameFrom(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const normalized = raw.trim().toLowerCase();
  const last = normalized.includes(".") ? normalized.slice(normalized.lastIndexOf(".") + 1) : normalized;
  if (last in TOOL_SPECS) return last;
  return null;
}

function extractArgs(parsed: Record<string, unknown> | null): Record<string, unknown> {
  if (!parsed) return {};
  const nested =
    asRecord(parsed.args) ??
    asRecord(parsed.arguments) ??
    asRecord(parsed.input) ??
    asRecord(parsed.params) ??
    {};
  const merged: Record<string, unknown> = { ...nested };
  for (const key of ["path", "file_path", "file", "filename", "target", "dir", "command", "cmd", "query", "url"]) {
    if (typeof parsed[key] === "string" && !(key in merged)) merged[key] = parsed[key];
  }
  return merged;
}

function targetFromArgs(args: Record<string, unknown>): string | null {
  const picked = pickString(args, [
    "path",
    "file_path",
    "file",
    "filename",
    "target",
    "dir",
    "directory",
    "command",
    "cmd",
    "query",
    "url",
  ]);
  return cleanToken(picked, MAX_PILL_CHARS);
}

function inferDetailLabel(value: string): string {
  if (/^(npm|pnpm|yarn|node|npx|vite|python|pytest|uv|python3|git)\b/i.test(value)) return "命令";
  const tokens = value.split(/\s*[·,]\s*|\s+/).filter(Boolean);
  const looksLikePaths =
    tokens.length > 0 &&
    tokens.every(
      (token) =>
        /^[\w./@+\\-]+$/.test(token) &&
        (/[/\\]/.test(token) || /\.[a-z0-9]{1,8}$/i.test(token)),
    );
  return looksLikePaths ? "文件" : "说明";
}

function safePlainDetail(detail: string | null | undefined): string | null {
  const raw = (detail ?? "").trim();
  if (!raw) return null;
  if (/[\r\n]/.test(raw)) return null;
  if (raw.startsWith("{") || raw.startsWith("[")) {
    const parsed = asRecord(parseJson(raw));
    if (!parsed) return null;
    const args = extractArgs(parsed);
    return cleanToken(targetFromArgs(args), MAX_PILL_CHARS);
  }
  if (raw.length > MAX_PLAIN_DETAIL_CHARS) return null;
  if (/^\s*(<!doctype|<html|<svg|<script)/i.test(raw)) return null;
  return cleanToken(raw, MAX_PILL_CHARS);
}

interface HumanizedStep {
  title: string;
  pillLabel: string | null;
  pillValue: string | null;
}

/**
 * Convert run.step rows into human-readable timeline copy.
 * Tool names and tool-call JSON become Chinese labels; raw JSON and long file
 * contents are never returned.
 */
export function humanizeRunStep(
  rawTitle: string | null | undefined,
  rawDetail?: string | null,
): HumanizedStep {
  const titleText = (rawTitle ?? "").trim();
  const detailText = rawDetail ?? null;
  const parsedTitle = asRecord(parseJson(titleText));
  const parsedDetail = asRecord(parseJson(detailText));

  let toolName: string | null = null;
  if (parsedTitle) {
    toolName =
      toolNameFrom(pickString(parsedTitle, ["tool", "name", "tool_name", "action", "type"])) ??
      toolNameFrom(pickString(parsedDetail, ["tool", "name", "tool_name", "action", "type"]));
  } else if (parsedDetail) {
    toolName = toolNameFrom(pickString(parsedDetail, ["tool", "name", "tool_name", "action", "type"]));
  }
  if (!toolName) {
    const prefixed = titleText.match(/^(?:完成|调用)工具\s+(\S+)/);
    if (prefixed) toolName = toolNameFrom(prefixed[1]);
  }
  if (!toolName && titleText && !/\s/.test(titleText)) {
    toolName = toolNameFrom(titleText);
  }

  const args = {
    ...extractArgs(parsedDetail),
    ...extractArgs(parsedTitle),
  };
  const target = targetFromArgs(args);

  if (toolName) {
    const spec = TOOL_SPECS[toolName];
    const plain = safePlainDetail(detailText);
    return {
      title: spec.title,
      pillLabel: spec.verb,
      pillValue: target ?? plain,
    };
  }

  // JSON title that did not name a known tool must not leak raw JSON.
  if (parsedTitle || titleText.startsWith("{") || titleText.startsWith("[")) {
    const plain = safePlainDetail(detailText);
    return {
      title: "执行步骤",
      pillLabel: plain ? inferDetailLabel(plain) : null,
      pillValue: plain,
    };
  }

  // Unknown snake_case tool identifiers are technical noise, not human titles.
  if (titleText && /^[a-z][a-z0-9_]*$/.test(titleText) && (titleText.includes("_") || titleText.length <= 24)) {
    return { title: "执行步骤", pillLabel: null, pillValue: target ?? safePlainDetail(detailText) };
  }

  const cleanTitle = cleanToken(titleText, MAX_TITLE_CHARS) ?? "执行步骤";
  const plainDetail = safePlainDetail(detailText);
  return {
    title: cleanTitle,
    pillLabel: plainDetail || target ? inferDetailLabel(plainDetail ?? target ?? "") : null,
    pillValue: plainDetail ?? target,
  };
}

export function stepPhase(status: string | null | undefined): StepPhase {
  switch (status) {
    case "done":
    case "completed":
      return "done";
    case "failed":
    case "error":
      return "failed";
    case "working":
    case "running":
      return "working";
    default:
      return "pending";
  }
}

export function isActiveStepStatus(status: string | null | undefined): boolean {
  const phase = stepPhase(status);
  return phase === "working" || phase === "pending";
}

/** Terminal ticket phase used to stop stale working UI once a ticket is closed. */
export function terminalTicketPhase(
  ticket: TicketTerminalSignal | null | undefined,
): "done" | "failed" | null {
  if (!ticket) return null;
  if (ticket.stage === "failed") return "failed";
  if (ticket.stage === "done") {
    return ticket.outcome === "delivered" || ticket.outcome == null ? "done" : "failed";
  }
  return null;
}

function resolvedStepPhase(
  step: RunStepLike,
  terminalTickets?: Record<string, TicketTerminalSignal>,
): StepPhase {
  const phase = stepPhase(step.status);
  if (phase !== "working" && phase !== "pending") return phase;
  if (!step.ticket_id || !terminalTickets) return phase;
  return terminalTicketPhase(terminalTickets[step.ticket_id]) ?? phase;
}

export function isActiveRunStep(
  step: RunStepLike,
  terminalTickets?: Record<string, TicketTerminalSignal>,
): boolean {
  const phase = resolvedStepPhase(step, terminalTickets);
  return phase === "working" || phase === "pending";
}

export function activityGroupKey(step: {
  ticket_id: string | null;
  assignment_id: string | null;
  agent_key: string;
  run_id?: string | null;
}): string {
  const base = `${step.ticket_id ?? "ticket"}:${step.assignment_id ?? "assignment"}:${step.agent_key}`;
  // Milo's tool runs have no ticket/assignment; keep each conversational turn
  // as its own activity group instead of merging all turns in the chat.
  if (!step.ticket_id && !step.assignment_id && step.run_id) {
    return `${base}:${step.run_id}`;
  }
  return base;
}

function finalRoundSteps(sorted: RunStepLike[]): RunStepLike[] {
  const roundIndexes = sorted
    .map((step) => step.round_index)
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  if (roundIndexes.length > 0) {
    const finalRound = Math.max(...roundIndexes);
    return sorted.filter((step) => step.round_index === finalRound);
  }
  const withRun = sorted.filter((step) => step.run_id);
  if (withRun.length > 0) {
    const finalRun = withRun[withRun.length - 1]?.run_id;
    return sorted.filter((step) => step.run_id === finalRun);
  }
  return sorted;
}

function latestTicketIdIn(steps: RunStepLike[]): string | null {
  let latestId: string | null = null;
  let latestStarted = -Infinity;
  let latestUpdated = -Infinity;
  for (const step of steps) {
    if (!step.ticket_id) continue;
    if (
      step.started_at > latestStarted ||
      (step.started_at === latestStarted && step.updated_at > latestUpdated)
    ) {
      latestId = step.ticket_id;
      latestStarted = step.started_at;
      latestUpdated = step.updated_at;
    }
  }
  return latestId;
}

/**
 * Group run steps by ticket/assignment (and agent when an assignment carries
 * multiple) in chronological order.
 *
 * Group status follows the ticket's terminal state when known, otherwise the
 * final round's result, so historical failed rounds do not fail a completed
 * run. While the ticket or conversation run is still in flight, an all-done
 * group stays working until the terminal success/failed state arrives.
 */
export function groupRunSteps(
  steps: RunStepLike[],
  terminalTickets?: Record<string, TicketTerminalSignal>,
  context?: ActivityRunContext,
): ActivityGroup[] {
  const latestTicketId = latestTicketIdIn(steps);
  const buckets = new Map<string, RunStepLike[]>();
  for (const step of steps) {
    const key = activityGroupKey(step);
    const bucket = buckets.get(key);
    if (bucket) bucket.push(step);
    else buckets.set(key, [step]);
  }
  const groups: ActivityGroup[] = [];
  for (const [key, bucket] of buckets) {
    const sorted = [...bucket].sort(
      (a, b) =>
        a.started_at - b.started_at ||
        (a.round_index ?? 0) - (b.round_index ?? 0) ||
        a.step_index - b.step_index ||
        a.key.localeCompare(b.key),
    );
    const views: ActivityStepView[] = sorted.map((step, index) => {
      const human = humanizeRunStep(step.title, step.detail);
      return {
        key: step.key,
        number: index + 1,
        phase: resolvedStepPhase(step, terminalTickets),
        title: human.title,
        pillLabel: human.pillLabel,
        pillValue: human.pillValue,
        startedAt: step.started_at,
      };
    });
    const hasActive = views.some((step) => step.phase === "working" || step.phase === "pending");
    const finalRoundFailed = finalRoundSteps(sorted).some(
      (step) => resolvedStepPhase(step, terminalTickets) === "failed",
    );
    const last = sorted[sorted.length - 1];
    const ticketId = last?.ticket_id ?? null;
    const ticket = ticketId ? terminalTickets?.[ticketId] : undefined;
    const ticketPhase = terminalTicketPhase(ticket);
    const latestTicketActive =
      context?.runActive === true &&
      (ticketId !== null ? ticketId === latestTicketId : latestTicketId === null);
    let status: ActivityGroup["status"];
    if (ticketPhase) status = ticketPhase;
    else if (hasActive || Boolean(ticket?.stage) || latestTicketActive) status = "working";
    else if (finalRoundFailed) status = "failed";
    else status = "done";
    const startedAt = Math.min(...sorted.map((step) => step.started_at));
    const terminalTimes = sorted
      .map((step) => step.finished_at ?? step.updated_at)
      .filter((value): value is number => Number.isFinite(value));
    groups.push({
      key,
      ticketId,
      assignmentId: last?.assignment_id ?? null,
      agentKey: last?.agent_key ?? "milo",
      status,
      steps: views,
      startedAt,
      finishedAt: status === "working" ? null : Math.max(...terminalTimes, startedAt),
    });
  }
  return groups.sort((a, b) => a.startedAt - b.startedAt || a.key.localeCompare(b.key));
}
