import type { MemoryFile, Policy, PolicyPatch, Ticket } from "@/lib/types";

export interface LabeledOption {
  value: string;
  label: string;
}

/* Sources / labels ---------------------------------------------------- */

export const CONSOLE_SOURCE_OPTIONS: LabeledOption[] = [
  { value: "home", label: "首页" },
  { value: "chat", label: "聊天" },
  { value: "schedule", label: "定时" },
  { value: "webhook", label: "Webhook" },
  { value: "connector", label: "连接器" },
  { value: "issue", label: "Issue" },
  { value: "dependency", label: "依赖" },
  { value: "manual", label: "手动" },
  { value: "watchdog", label: "Watchdog" },
];
export const CONSOLE_SOURCE_VALUES = CONSOLE_SOURCE_OPTIONS.map((item) => item.value);

export const INBOX_STATUS_OPTIONS: LabeledOption[] = [
  { value: "received", label: "已接收" },
  { value: "processing", label: "处理中" },
  { value: "processed", label: "已处理" },
  { value: "ignored", label: "已忽略（含 observe）" },
  { value: "failed", label: "失败" },
];

export const TICKET_STAGE_OPTIONS: LabeledOption[] = [
  { value: "queued", label: "排队中" },
  { value: "working", label: "执行中" },
  { value: "awaiting_answer", label: "等待回答" },
  { value: "awaiting_review", label: "等待审核" },
  { value: "blocked", label: "阻塞" },
  { value: "failed", label: "失败" },
  { value: "done", label: "已完成" },
];

export const TICKET_OUTCOME_LABELS: Record<string, string> = {
  delivered: "已交付",
  stopped: "已停止",
  failed: "失败",
};

export const NEEDS_YOU_KIND_LABELS: Record<string, string> = {
  approval: "审批",
  question: "提问",
  oauth: "OAuth 授权",
  system_problem: "系统问题",
};

export const DECISION_MODE_LABELS: Record<string, string> = {
  observe: "observe（观察）",
  auto: "auto（自动）",
};

export const DECISION_OUTCOME_TEXT: Record<string, string> = {
  accept: "接受",
  ignore: "忽略",
  stop: "停止",
  would_accept: "would_accept（观察）",
};

export const DECISION_CORRECTION_OPTIONS: LabeledOption[] = [
  { value: "accept", label: "accept（接受）" },
  { value: "ignore", label: "ignore（忽略）" },
  { value: "stop", label: "stop（停止）" },
  { value: "would_accept", label: "would_accept（观察）" },
];

export function labelFor(options: LabeledOption[], value: string | null | undefined): string {
  if (!value) return "—";
  return options.find((item) => item.value === value)?.label ?? value;
}

/* Ticket action mapping ---------------------------------------------- */

const TERMINAL_TICKET_STAGES: Record<string, true> = { done: true, failed: true };

export function isTicketTerminal(stage: string | null | undefined): boolean {
  return Boolean(stage && TERMINAL_TICKET_STAGES[stage]);
}

export interface TicketActions {
  /** Stop is allowed for any non-terminal ticket that is not already stopping. */
  canStop: boolean;
  /** Retry is only allowed for `failed` or `blocked` tickets. */
  canRetry: boolean;
  /** A stop was requested and the worker has not finalized yet. */
  waitingStop: boolean;
}

export function ticketActions(
  ticket: Pick<Ticket, "stage" | "outcome" | "cancel_requested_at"> | null | undefined,
): TicketActions {
  if (!ticket) return { canStop: false, canRetry: false, waitingStop: false };
  const waitingStop = Boolean(ticket.cancel_requested_at);
  return {
    canStop: !isTicketTerminal(ticket.stage) && !waitingStop,
    canRetry: ticket.stage === "failed" || ticket.stage === "blocked",
    waitingStop,
  };
}

/* Policy draft validation -------------------------------------------- */

export const MAX_POLICY_RULES = 100;
export const MAX_POLICY_RULES_BYTES = 32 * 1024;
export const ACCEPT_MODES = ["observe", "auto"] as const;
export const ALLOWED_RULE_TYPES = ["always_allow"] as const;

export interface PolicyDraft {
  acceptMode: string;
  allowedSources: string[];
  paused: boolean;
  rulesText: string;
}

export type PolicyPatchBody = Required<
  Pick<PolicyPatch, "accept_mode" | "allowed_sources" | "paused" | "rules">
>;

export type PolicyValidationResult =
  | { ok: true; body: PolicyPatchBody }
  | { ok: false; field: string; message: string };

export function policyToDraft(policy: Policy): PolicyDraft {
  return {
    acceptMode: policy.accept_mode,
    allowedSources: [...policy.allowed_sources],
    paused: policy.paused,
    rulesText: JSON.stringify(policy.rules ?? [], null, 2),
  };
}

export function validatePolicyDraft(draft: PolicyDraft): PolicyValidationResult {
  if (!ACCEPT_MODES.includes(draft.acceptMode as (typeof ACCEPT_MODES)[number])) {
    return { ok: false, field: "accept_mode", message: "accept_mode 只能是 observe 或 auto。" };
  }
  const invalidSource = draft.allowedSources.find(
    (source) => !CONSOLE_SOURCE_VALUES.includes(source),
  );
  if (invalidSource) {
    return {
      ok: false,
      field: "allowed_sources",
      message: `allowed_sources 包含无效来源：${invalidSource}。`,
    };
  }

  let parsed: unknown;
  try {
    parsed = draft.rulesText.trim() === "" ? [] : JSON.parse(draft.rulesText);
  } catch {
    return { ok: false, field: "rules", message: "规则必须是合法的 JSON 数组（例如 []）。" };
  }
  if (!Array.isArray(parsed)) {
    return { ok: false, field: "rules", message: "规则必须是 JSON 数组。" };
  }
  if (parsed.length > MAX_POLICY_RULES) {
    return { ok: false, field: "rules", message: `规则最多 ${MAX_POLICY_RULES} 条。` };
  }
  const rules: Array<Record<string, unknown>> = [];
  for (let index = 0; index < parsed.length; index += 1) {
    const item = parsed[index];
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return { ok: false, field: `rules[${index}]`, message: `第 ${index + 1} 条规则必须是对象。` };
    }
    const rule = item as Record<string, unknown>;
    const ruleType = rule.type;
    if (
      typeof ruleType !== "string" ||
      !ALLOWED_RULE_TYPES.includes(ruleType as (typeof ALLOWED_RULE_TYPES)[number])
    ) {
      return {
        ok: false,
        field: `rules[${index}].type`,
        message: `第 ${index + 1} 条规则类型不受支持（仅支持 always_allow）。`,
      };
    }
    rules.push(rule);
  }
  const encodedBytes = new TextEncoder().encode(JSON.stringify(rules)).length;
  if (encodedBytes > MAX_POLICY_RULES_BYTES) {
    return { ok: false, field: "rules", message: "规则 JSON 超过 32 KB 上限。" };
  }
  return {
    ok: true,
    body: {
      accept_mode: draft.acceptMode,
      allowed_sources: [...new Set(draft.allowedSources)],
      paused: draft.paused,
      rules,
    },
  };
}

/* Memory files -------------------------------------------------------- */

export const MEMORY_FILE_NAMES = ["instructions", "notes", "progress", "reported"] as const;
export const MEMORY_FILE_LABELS: Record<string, string> = {
  instructions: "项目指令",
  notes: "笔记",
  progress: "进度",
  reported: "汇报",
};
export const MAX_MEMORY_BYTES = 64 * 1024;

export function memoryFileLabel(name: string): string {
  return MEMORY_FILE_LABELS[name] ? `${MEMORY_FILE_LABELS[name]}（${name}）` : name;
}

export function memoryByteLength(content: string): number {
  return new TextEncoder().encode(content).length;
}

export type MemoryValidationResult =
  | { ok: true; bytes: number }
  | { ok: false; bytes: number; message: string };

export function validateMemoryContent(content: string): MemoryValidationResult {
  const bytes = memoryByteLength(content);
  if (bytes > MAX_MEMORY_BYTES) {
    return {
      ok: false,
      bytes,
      message: `内容 ${bytes} 字节，超过 64 KB（${MAX_MEMORY_BYTES} 字节）上限。`,
    };
  }
  return { ok: true, bytes };
}

export function mergeMemoryFile(files: MemoryFile[], updated: MemoryFile): MemoryFile[] {
  const exists = files.some((file) => file.name === updated.name);
  if (!exists) return [...files, updated];
  return files.map((file) => (file.name === updated.name ? updated : file));
}
