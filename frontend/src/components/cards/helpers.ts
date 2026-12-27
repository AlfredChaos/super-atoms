import type {
  ApprovalAction,
  EvalCheck,
  QuestionItem,
  QuestionOption,
  SuggestionChip,
} from "@/lib/types";

export function asString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value : null;
}

export function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => {
      if (typeof item === "string") return item;
      if (item && typeof item === "object") {
        const record = item as Record<string, unknown>;
        return asString(record.label) ?? asString(record.text) ?? asString(record.detail) ?? null;
      }
      return null;
    })
    .filter((item): item is string => Boolean(item));
}

export function normalizeSuggestions(value: unknown): Array<{ label: string; prompt: string }> {
  if (!Array.isArray(value)) return [];
  const result: Array<{ label: string; prompt: string }> = [];
  for (const item of value) {
    if (typeof item === "string") {
      if (item.trim()) result.push({ label: item, prompt: item });
      continue;
    }
    if (item && typeof item === "object") {
      const chip = item as SuggestionChip;
      const prompt = asString(chip.prompt) ?? asString(chip.label);
      if (!prompt) continue;
      result.push({ label: asString(chip.label) ?? prompt, prompt });
    }
  }
  return result;
}

export const DEFAULT_APPROVAL_ACTIONS: ApprovalAction[] = [
  { id: "approve", label: "批准", style: "primary" },
  { id: "always_allow", label: "总是允许" },
  { id: "deny", label: "拒绝", style: "danger" },
];

export function normalizeApprovalActions(value: unknown): ApprovalAction[] {
  if (!Array.isArray(value)) return DEFAULT_APPROVAL_ACTIONS;
  const actions: ApprovalAction[] = [];
  for (const item of value) {
    if (typeof item === "string") {
      actions.push({ id: item, label: item });
      continue;
    }
    if (item && typeof item === "object") {
      const record = item as Record<string, unknown>;
      const id = asString(record.id) ?? asString(record.action);
      if (!id) continue;
      const style = asString(record.style);
      actions.push({ id, label: asString(record.label) ?? id, ...(style ? { style } : {}) });
    }
  }
  return actions.length > 0 ? actions : DEFAULT_APPROVAL_ACTIONS;
}

export interface NormalizedQuestion {
  id: string;
  text: string;
  type: "single" | "multi" | "text";
  options: Array<{ value: string; label: string }>;
  required: boolean;
}

function normalizeOptions(value: unknown): Array<{ value: string; label: string }> {
  if (!Array.isArray(value)) return [];
  const result: Array<{ value: string; label: string }> = [];
  for (const [index, item] of value.entries()) {
    if (typeof item === "string") {
      result.push({ value: item, label: item });
      continue;
    }
    if (item && typeof item === "object") {
      const option = item as QuestionOption;
      const label = asString(option.label) ?? asString(option.value) ?? asString(option.id);
      const optionValue = asString(option.value) ?? asString(option.id) ?? label;
      if (label && optionValue) result.push({ value: optionValue, label });
      else result.push({ value: String(index), label: String(index) });
    }
  }
  return result;
}

export function normalizeQuestions(value: unknown): NormalizedQuestion[] {
  if (!Array.isArray(value)) return [];
  return value.map((raw, index) => {
    const item = (raw && typeof raw === "object" ? raw : {}) as QuestionItem & { options?: Array<string | QuestionOption> };
    const id = asString(item.id) ?? `q${index + 1}`;
    const text = asString(item.text) ?? asString(item.question) ?? asString(item.label) ?? asString(item.title) ?? `问题 ${index + 1}`;
    const options = normalizeOptions(item.options);
    const rawType = (item.type ?? "").toLowerCase();
    let type: NormalizedQuestion["type"];
    if (rawType === "multi" || rawType === "multiple" || rawType === "checkbox" || item.multiple === true) {
      type = "multi";
    } else if (rawType === "single" || rawType === "radio" || rawType === "select" || rawType === "choice") {
      type = "single";
    } else if (rawType === "text" || rawType === "string" || rawType === "textarea" || rawType === "free_text" || rawType === "input") {
      type = "text";
    } else {
      type = options.length > 0 ? "single" : "text";
    }
    return { id, text, type, options, required: item.required !== false };
  });
}

export function checkResult(check: EvalCheck): "pass" | "fail" | "uncertain" {
  const raw = (check.result ?? check.status ?? check.verdict ?? "").toLowerCase();
  if (raw === "pass" || raw === "passed" || raw === "ok") return "pass";
  if (raw === "fail" || raw === "failed" || raw === "error") return "fail";
  return "uncertain";
}

export function checkName(check: EvalCheck, index: number): string {
  return asString(check.item) ?? asString(check.label) ?? asString(check.name) ?? `检查项 ${index + 1}`;
}

export function checkEvidenceText(check: EvalCheck): string | null {
  const evidence = Array.isArray(check.evidence) ? check.evidence.join("\n") : asString(check.evidence);
  const reason = asString(check.reason) ?? asString(check.detail);
  return [evidence, reason].filter(Boolean).join("\n") || null;
}
