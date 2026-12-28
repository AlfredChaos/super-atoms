import { useState } from "react";
import { SparklesIcon } from "lucide-react";

import { CardShell, CardError } from "@/components/cards/CardShell";
import { asString, asStringArray, normalizeSuggestions } from "@/components/cards/helpers";
import type { CardRenderProps } from "@/components/cards/types";
import { describeError } from "@/lib/error-text";
import { DECISION_OUTCOME_LABELS } from "@/lib/format";

const OUTCOME_TONES: Record<string, string> = {
  accept: "bg-success-soft text-success",
  accepted: "bg-success-soft text-success",
  ignore: "bg-secondary text-muted-foreground",
  ignored: "bg-secondary text-muted-foreground",
  would_accept: "bg-warning-soft text-warning",
  clarify: "bg-warning-soft text-warning",
  stop: "bg-secondary text-muted-foreground",
  reject: "bg-destructive/10 text-destructive",
  rejected: "bg-destructive/10 text-destructive",
};

/** `decision` card: Milo triage outcome/reason plus optional follow-up suggestions. */
export function DecisionCard({ card, payload, state, actions }: CardRenderProps) {
  const outcome = asString(payload.outcome) ?? "unknown";
  const reason = asString(payload.reason);
  const matchedRule = asString(payload.matched_rule);
  const evidence =
    typeof payload.evidence === "string" ? [payload.evidence] : asStringArray(payload.evidence);
  const suggestions = normalizeSuggestions(payload.suggestions);
  const [busy, setBusy] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function send(label: string, prompt: string) {
    if (busy) return;
    setBusy(label);
    setError(null);
    try {
      await actions.sendMessage(prompt);
      setSent(label);
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <CardShell
      kind="decision"
      title="Milo 准入决策"
      icon={<SparklesIcon className="size-3.5" aria-hidden="true" />}
      state={state}
      createdAt={card.created_at}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span
          data-testid="decision-outcome"
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
            OUTCOME_TONES[outcome] ?? "bg-secondary text-foreground"
          }`}
        >
          {DECISION_OUTCOME_LABELS[outcome] ?? outcome}
        </span>
        {matchedRule && (
          <span className="text-[11px] text-muted-foreground">命中规则：{matchedRule}</span>
        )}
      </div>
      {reason && (
        <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-body">{reason}</p>
      )}
      {evidence.length > 0 && (
        <details data-testid="decision-evidence" className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer select-none text-body hover:text-foreground">
            证据（{evidence.length}）
          </summary>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {evidence.map((item, index) => (
              <li key={index} className="whitespace-pre-wrap break-words">
                {item}
              </li>
            ))}
          </ul>
        </details>
      )}
      {suggestions.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {suggestions.map((suggestion) => (
            <button
              key={`${suggestion.label}-${suggestion.prompt}`}
              type="button"
              disabled={busy !== null}
              onClick={() => void send(suggestion.label, suggestion.prompt)}
              className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-body transition-colors hover:bg-muted disabled:opacity-50"
            >
              {busy === suggestion.label ? "发送中…" : suggestion.label}
            </button>
          ))}
        </div>
      )}
      {sent && (
        <p role="status" className="text-xs text-success">
          已继续输入：{sent}
        </p>
      )}
      {error && <CardError message={error} />}
    </CardShell>
  );
}
