import type { EvalDisagreement, EvalRun, EvalSuite } from "@/lib/types";
import type { LabeledOption } from "@/lib/console-helpers";

export type EvalTabId = "artifact" | "agent";

export const EVAL_TABS: Array<{ id: EvalTabId; label: string; kinds: string[] }> = [
  { id: "artifact", label: "产物评测", kinds: ["build", "judge"] },
  { id: "agent", label: "Agent 评测", kinds: ["triage", "concierge", "connector"] },
];

export const SUITE_KIND_LABELS: Record<string, string> = {
  triage: "Milo 准入",
  judge: "Pip 裁判",
  build: "Nova 构建",
  concierge: "Milo 对话",
  connector: "连接器能力",
};

export function suiteKindLabel(kind: string | null | undefined): string {
  if (!kind) return "—";
  return SUITE_KIND_LABELS[kind] ?? kind;
}

export function suiteTabIdForKind(kind: string | null | undefined): EvalTabId | null {
  if (!kind) return null;
  return EVAL_TABS.find((tab) => tab.kinds.includes(kind))?.id ?? null;
}

export function suitesForTab(suites: EvalSuite[], tab: EvalTabId): EvalSuite[] {
  const tabDef = EVAL_TABS.find((item) => item.id === tab);
  if (!tabDef) return suites;
  return suites.filter((suite) => tabDef.kinds.includes(suite.kind));
}

export function runMatchesTab(run: Pick<EvalRun, "suite" | "suite_kind">, tab: EvalTabId): boolean {
  const tabDef = EVAL_TABS.find((item) => item.id === tab);
  if (!tabDef) return true;
  const kindFromSuite: Record<string, string> = {
    "triage-20": "triage",
    "judge-12": "judge",
    "build-5": "build",
    "concierge-8": "concierge",
    "connector-6": "connector",
  };
  const kind = run.suite_kind || kindFromSuite[run.suite] || "";
  return tabDef.kinds.includes(kind);
}

/* Run / case / gate labels -------------------------------------------- */

export const RUN_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export function runStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return RUN_STATUS_LABELS[status] ?? status;
}

export function isRunActive(run: Pick<EvalRun, "status"> | null | undefined): boolean {
  return run?.status === "queued" || run?.status === "running";
}

export const CASE_RESULT_LABELS: Record<string, string> = {
  pass: "通过",
  fail: "失败",
  uncertain: "不确定",
};

export function caseResultLabel(result: string): string {
  return CASE_RESULT_LABELS[result] ?? result;
}

export type GateStatus = "pass" | "fail" | "unknown";

/** Only explicit `pass` / `fail` from the API are trusted; everything else is unknown. */
export function gateStatusKind(status: string | null | undefined): GateStatus {
  if (status === "pass") return "pass";
  if (status === "fail") return "fail";
  return "unknown";
}

export const GATE_STATUS_LABELS: Record<GateStatus, string> = {
  pass: "通过",
  fail: "未通过",
  unknown: "未知",
};

export function gateStatusLabel(status: string | null | undefined): string {
  return GATE_STATUS_LABELS[gateStatusKind(status)];
}

export function gateStatusDetail(status: string | null | undefined): string {
  switch (gateStatusKind(status)) {
    case "pass":
      return "达到阈值";
    case "fail":
      return "未达到阈值";
    default:
      return "未运行或无有效结果，不能视为通过";
  }
}

export function formatMetricValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return String(value);
    if (Number.isInteger(value)) return String(value);
    return String(Number(value.toFixed(4)));
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function stringifyValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function evalRunReportUrl(runId: string, format: "markdown" | "json" = "markdown"): string {
  return `/api/eval/runs/${encodeURIComponent(runId)}/report?format=${format}`;
}

export function markdownFilename(run: Pick<EvalRun, "suite" | "id">): string {
  const safeSuite = run.suite.replace(/[^a-zA-Z0-9._-]/g, "_");
  const safeId = run.id.replace(/[^a-zA-Z0-9._-]/g, "_");
  return `eval-${safeSuite}-${safeId}.md`;
}

export function disagreementLabelsText(labels: Record<string, unknown>): string {
  const entries = Object.entries(labels ?? {});
  if (entries.length === 0) return "—";
  return entries.map(([key, value]) => `${key}: ${stringifyValue(value)}`).join(" · ");
}

export function disagreementStatusLabel(status: string): string {
  if (status === "open") return "待裁决";
  if (status === "resolved") return "已裁决";
  return status;
}

/* Feedback validation -------------------------------------------------- */

export const FEEDBACK_TARGET_OPTIONS: LabeledOption[] = [
  { value: "version", label: "版本（version）" },
  { value: "decision", label: "决策（decision）" },
  { value: "message", label: "消息（message）" },
  { value: "card", label: "卡片（card）" },
];

export const FEEDBACK_VERDICT_OPTIONS: LabeledOption[] = [
  { value: "up", label: "赞同（up）" },
  { value: "down", label: "不赞同（down）" },
  { value: "override", label: "纠偏（override）" },
  { value: "resolved", label: "已解决（resolved）" },
];

export const FEEDBACK_CORRECTION_OPTIONS: LabeledOption[] = [
  { value: "accept", label: "accept（接受）" },
  { value: "ignore", label: "ignore（忽略）" },
  { value: "stop", label: "stop（停止）" },
  { value: "would_accept", label: "would_accept（观察）" },
];

export const FEEDBACK_TARGET_VALUES = FEEDBACK_TARGET_OPTIONS.map((item) => item.value);
export const FEEDBACK_CORRECTION_VALUES = FEEDBACK_CORRECTION_OPTIONS.map((item) => item.value);
export const MAX_FEEDBACK_NOTE = 4000;

export function feedbackVerdictOptions(targetType: string): LabeledOption[] {
  if (targetType === "decision") {
    return FEEDBACK_VERDICT_OPTIONS.filter((item) => item.value !== "resolved");
  }
  return FEEDBACK_VERDICT_OPTIONS;
}

export interface FeedbackDraft {
  targetType: string;
  targetId: string;
  verdict: string;
  correctionOutcome: string;
  note: string;
}

export interface FeedbackBody {
  target_type: string;
  target_id: string;
  verdict: string;
  correction?: { outcome: string } | null;
  note: string | null;
}

export type FeedbackValidationResult =
  | { ok: true; body: FeedbackBody }
  | { ok: false; message: string };

export function validateFeedbackDraft(draft: FeedbackDraft): FeedbackValidationResult {
  if (!FEEDBACK_TARGET_VALUES.includes(draft.targetType)) {
    return { ok: false, message: "target_type 不合法（仅支持 version / decision / message / card）。" };
  }
  const targetId = draft.targetId.trim();
  if (!targetId) return { ok: false, message: "请填写反馈目标 ID（target_id）。" };
  if (targetId.length > 120) return { ok: false, message: "target_id 最多 120 个字符。" };
  const allowedVerdicts = feedbackVerdictOptions(draft.targetType).map((item) => item.value);
  if (!allowedVerdicts.includes(draft.verdict)) {
    return { ok: false, message: "verdict 与 target_type 不匹配。" };
  }
  const needsCorrection = draft.targetType === "decision" && draft.verdict === "override";
  if (needsCorrection && !FEEDBACK_CORRECTION_VALUES.includes(draft.correctionOutcome)) {
    return { ok: false, message: "decision 纠偏必须选择 correction.outcome（accept / ignore / stop / would_accept）。" };
  }
  if (draft.note.length > MAX_FEEDBACK_NOTE) {
    return { ok: false, message: `备注最多 ${MAX_FEEDBACK_NOTE} 个字符。` };
  }
  const trimmedNote = draft.note.trim();
  return {
    ok: true,
    body: {
      target_type: draft.targetType,
      target_id: targetId,
      verdict: draft.verdict,
      ...(needsCorrection ? { correction: { outcome: draft.correctionOutcome } } : {}),
      note: trimmedNote || null,
    },
  };
}

export function feedbackContextLabel(disagreement: EvalDisagreement): string {
  return `${disagreement.suite} · ${disagreement.case_id}`;
}
