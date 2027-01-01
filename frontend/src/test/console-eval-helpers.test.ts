import { describe, expect, it } from "vitest";

import {
  MAX_MEMORY_BYTES,
  isTicketTerminal,
  ticketActions,
  validateMemoryContent,
  validatePolicyDraft,
  memoryByteLength,
} from "@/lib/console-helpers";
import {
  caseResultLabel,
  evalRunReportUrl,
  formatMetricValue,
  gateStatusDetail,
  gateStatusKind,
  gateStatusLabel,
  markdownFilename,
  runMatchesTab,
  suitesForTab,
  validateFeedbackDraft,
} from "@/lib/eval-helpers";
import type { EvalSuite } from "@/lib/types";

const SUITES: EvalSuite[] = [
  { id: "triage-20", name: "Milo", kind: "triage", description: "", case_count: 20, status: "ready", metrics: [], gate: { enabled: true, thresholds: { f1: 0.9 } } },
  { id: "judge-12", name: "Pip", kind: "judge", description: "", case_count: 12, status: "ready", metrics: [], gate: { enabled: true, thresholds: {} } },
  { id: "build-5", name: "Nova", kind: "build", description: "", case_count: 5, status: "planned", metrics: [], gate: { enabled: true, thresholds: {} } },
  { id: "concierge-8", name: "Milo 对话", kind: "concierge", description: "", case_count: 8, status: "planned", metrics: [], gate: { enabled: false, thresholds: {} } },
  { id: "connector-6", name: "连接器", kind: "connector", description: "", case_count: 6, status: "planned", metrics: [], gate: { enabled: true, thresholds: {} } },
];

describe("console helpers: ticket action mapping", () => {
  it("maps stage/outcome to stop/retry availability", () => {
    expect(ticketActions({ stage: "working", outcome: null, cancel_requested_at: null })).toEqual({
      canStop: true,
      canRetry: false,
      waitingStop: false,
    });
    expect(ticketActions({ stage: "queued", outcome: null, cancel_requested_at: null }).canStop).toBe(true);
    expect(ticketActions({ stage: "blocked", outcome: null, cancel_requested_at: null })).toEqual({
      canStop: true,
      canRetry: true,
      waitingStop: false,
    });
    expect(ticketActions({ stage: "failed", outcome: "failed", cancel_requested_at: null })).toEqual({
      canStop: false,
      canRetry: true,
      waitingStop: false,
    });
    expect(ticketActions({ stage: "done", outcome: "delivered", cancel_requested_at: null })).toEqual({
      canStop: false,
      canRetry: false,
      waitingStop: false,
    });
    expect(ticketActions({ stage: "done", outcome: "stopped", cancel_requested_at: "2026-12-28T04:00:00Z" })).toEqual({
      canStop: false,
      canRetry: false,
      waitingStop: true,
    });
    expect(ticketActions({ stage: "working", outcome: null, cancel_requested_at: "2026-12-28T04:00:00Z" })).toEqual({
      canStop: false,
      canRetry: false,
      waitingStop: true,
    });
    expect(ticketActions(null)).toEqual({ canStop: false, canRetry: false, waitingStop: false });
    expect(
      ticketActions({
        stage: "failed",
        outcome: "failed",
        cancel_requested_at: null,
        mandate: { error: { code: "dependency_not_allowed", retryable: false } },
      }).canRetry,
    ).toBe(false);
    expect(
      ticketActions({
        stage: "failed",
        outcome: "failed",
        cancel_requested_at: null,
        mandate: { error: { code: "verify_failed", retryable: true } },
      }).canRetry,
    ).toBe(true);
    expect(isTicketTerminal("done")).toBe(true);
    expect(isTicketTerminal("failed")).toBe(true);
    expect(isTicketTerminal("blocked")).toBe(false);
  });
});

describe("console helpers: policy validation", () => {
  const base = {
    acceptMode: "observe",
    allowedSources: ["chat", "schedule"],
    paused: false,
    rulesText: "[]",
  };

  it("accepts a valid draft and parses rules", () => {
    const result = validatePolicyDraft({
      ...base,
      acceptMode: "auto",
      paused: true,
      rulesText: '[{"type":"always_allow","source":"chat"}]',
    });
    expect(result).toEqual({
      ok: true,
      body: {
        accept_mode: "auto",
        allowed_sources: ["chat", "schedule"],
        paused: true,
        rules: [{ type: "always_allow", source: "chat" }],
      },
    });
  });

  it("treats blank rules text as an empty array", () => {
    const result = validatePolicyDraft({ ...base, rulesText: "  " });
    expect(result.ok && result.body.rules).toEqual([]);
  });

  it("rejects invalid accept_mode, sources, JSON and rule types", () => {
    expect(validatePolicyDraft({ ...base, acceptMode: "yolo" })).toMatchObject({ ok: false, field: "accept_mode" });
    expect(validatePolicyDraft({ ...base, allowedSources: ["chat", "ftp"] })).toMatchObject({
      ok: false,
      field: "allowed_sources",
    });
    expect(validatePolicyDraft({ ...base, rulesText: "[not json" })).toMatchObject({ ok: false, field: "rules" });
    expect(validatePolicyDraft({ ...base, rulesText: '{"type":"always_allow"}' })).toMatchObject({
      ok: false,
      field: "rules",
    });
    expect(validatePolicyDraft({ ...base, rulesText: "[1]" })).toMatchObject({ ok: false, field: "rules[0]" });
    expect(validatePolicyDraft({ ...base, rulesText: '[{"type":"always_deny"}]' })).toMatchObject({
      ok: false,
      field: "rules[0].type",
    });
  });

  it("rejects more than 100 rules and >32KB rule JSON", () => {
    const tooMany = JSON.stringify(
      Array.from({ length: 101 }, () => ({ type: "always_allow" })),
    );
    expect(validatePolicyDraft({ ...base, rulesText: tooMany })).toMatchObject({ ok: false, field: "rules" });
    const huge = JSON.stringify([
      { type: "always_allow", note: "x".repeat(33 * 1024) },
    ]);
    expect(validatePolicyDraft({ ...base, rulesText: huge })).toMatchObject({
      ok: false,
      message: expect.stringContaining("32 KB"),
    });
  });
});

describe("console helpers: memory byte limit", () => {
  it("accepts 64KB and rejects 64KB+1 in UTF-8 bytes", () => {
    expect(validateMemoryContent("a".repeat(MAX_MEMORY_BYTES)).ok).toBe(true);
    expect(validateMemoryContent("a".repeat(MAX_MEMORY_BYTES + 1))).toMatchObject({
      ok: false,
      bytes: MAX_MEMORY_BYTES + 1,
    });
    const chinese = "中".repeat(21845);
    expect(memoryByteLength(chinese)).toBe(65535);
    expect(validateMemoryContent(chinese).ok).toBe(true);
    expect(validateMemoryContent(`${chinese}中`)).toMatchObject({ ok: false, bytes: 65538 });
  });
});

describe("eval helpers: gate status mapping", () => {
  it("only explicit pass/fail are trusted; everything else is unknown", () => {
    expect(gateStatusKind("pass")).toBe("pass");
    expect(gateStatusKind("fail")).toBe("fail");
    expect(gateStatusKind("unknown")).toBe("unknown");
    expect(gateStatusKind(undefined)).toBe("unknown");
    expect(gateStatusKind(null)).toBe("unknown");
    expect(gateStatusKind("running")).toBe("unknown");
    expect(gateStatusKind("skipped")).toBe("unknown");
  });

  it("labels unknown without pretending pass", () => {
    expect(gateStatusLabel("pass")).toBe("通过");
    expect(gateStatusLabel("fail")).toBe("未通过");
    expect(gateStatusLabel("unknown")).toBe("未知");
    expect(gateStatusLabel(undefined)).toBe("未知");
    expect(gateStatusLabel("weird")).toBe("未知");
    expect(gateStatusLabel("unknown")).not.toContain("通过");
    expect(gateStatusDetail("unknown")).toContain("不能视为通过");
  });
});

describe("eval helpers: tabs, formatting, feedback validation", () => {
  it("splits suites/runs into artifact and agent tabs", () => {
    expect(suitesForTab(SUITES, "artifact").map((s) => s.id)).toEqual(["judge-12", "build-5"]);
    expect(suitesForTab(SUITES, "agent").map((s) => s.id)).toEqual([
      "triage-20",
      "concierge-8",
      "connector-6",
    ]);
    expect(runMatchesTab({ suite: "triage-20", suite_kind: "triage" }, "agent")).toBe(true);
    expect(runMatchesTab({ suite: "judge-12", suite_kind: "judge" }, "artifact")).toBe(true);
    expect(runMatchesTab({ suite: "build-5", suite_kind: "build" }, "agent")).toBe(false);
  });

  it("formats metrics, case results and report links", () => {
    expect(formatMetricValue(0.08333)).toBe("0.0833");
    expect(formatMetricValue(1)).toBe("1");
    expect(formatMetricValue(null)).toBe("—");
    expect(formatMetricValue(undefined)).toBe("—");
    expect(formatMetricValue("mocked")).toBe("mocked");
    expect(caseResultLabel("uncertain")).toBe("不确定");
    expect(evalRunReportUrl("er_1", "markdown")).toBe("/api/eval/runs/er_1/report?format=markdown");
    expect(markdownFilename({ id: "er_1", suite: "triage-20" })).toBe("eval-triage-20-er_1.md");
  });

  it("validates feedback drafts, including decision override corrections", () => {
    const base = {
      targetType: "version",
      targetId: "v_1",
      verdict: "down",
      correctionOutcome: "",
      note: "移动端溢出",
    };
    expect(validateFeedbackDraft(base)).toEqual({
      ok: true,
      body: {
        target_type: "version",
        target_id: "v_1",
        verdict: "down",
        note: "移动端溢出",
      },
    });
    expect(validateFeedbackDraft({ ...base, targetId: "  " })).toMatchObject({ ok: false });
    expect(validateFeedbackDraft({ ...base, targetType: "nope" })).toMatchObject({ ok: false });
    expect(validateFeedbackDraft({ ...base, targetType: "decision", verdict: "resolved" })).toMatchObject({
      ok: false,
    });
    expect(
      validateFeedbackDraft({ ...base, targetType: "decision", verdict: "override" }),
    ).toMatchObject({ ok: false, message: expect.stringContaining("correction") });
    expect(
      validateFeedbackDraft({
        ...base,
        targetType: "decision",
        targetId: "d_1",
        verdict: "override",
        correctionOutcome: "accept",
      }),
    ).toEqual({
      ok: true,
      body: {
        target_type: "decision",
        target_id: "d_1",
        verdict: "override",
        correction: { outcome: "accept" },
        note: "移动端溢出",
      },
    });
    expect(validateFeedbackDraft({ ...base, note: "x".repeat(4001) })).toMatchObject({ ok: false });
  });
});
