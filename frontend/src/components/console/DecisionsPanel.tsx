import { useState } from "react";
import { ScaleIcon } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Notice, PanelSection, Pill, SELECT_CLASS, type PillTone } from "@/components/status-ui";
import {
  DECISION_CORRECTION_OPTIONS,
  DECISION_MODE_LABELS,
  DECISION_OUTCOME_TEXT,
  labelFor,
} from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { useDecisions } from "@/lib/console-queries";
import { useCreateDecisionFeedback } from "@/lib/eval-queries";
import type { Decision } from "@/lib/types";

const OUTCOME_TONES: Record<string, PillTone> = {
  accept: "success",
  ignore: "neutral",
  stop: "danger",
  would_accept: "warning",
};

const FEEDBACK_VERDICTS = [
  { value: "up", label: "赞同（up）" },
  { value: "down", label: "不赞同（down）" },
  { value: "override", label: "纠偏（override）" },
];

interface DecisionNotice {
  tone: "success" | "error";
  text: string;
}

export function DecisionsPanel({
  projectId,
  highlightDecisionId,
}: {
  projectId: string;
  highlightDecisionId?: string | null;
}) {
  const query = useDecisions(projectId);
  const feedback = useCreateDecisionFeedback(projectId);
  const [openId, setOpenId] = useState<string | null>(null);
  const [verdict, setVerdict] = useState("override");
  const [correctionOutcome, setCorrectionOutcome] = useState("accept");
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<DecisionNotice | null>(null);
  const decisions = query.data ?? [];

  function openForm(decisionId: string) {
    setOpenId(openId === decisionId ? null : decisionId);
    setVerdict("override");
    setCorrectionOutcome("accept");
    setNote("");
    setFormError(null);
    setNotice(null);
  }

  async function submitFeedback(decision: Decision) {
    setFormError(null);
    setNotice(null);
    if (note.length > 4000) {
      setFormError("备注最多 4000 个字符。");
      return;
    }
    const trimmedNote = note.trim();
    try {
      const created = await feedback.mutateAsync({
        decisionId: decision.id,
        body: {
          verdict,
          ...(verdict === "override" ? { correction: { outcome: correctionOutcome } } : {}),
          note: trimmedNote || null,
        },
      });
      setNotice({ tone: "success", text: `已记录反馈 ${created.id}（不改变历史 decision）。` });
      setOpenId(null);
    } catch (cause) {
      setFormError(describeError(cause));
    }
  }

  return (
    <PanelSection
      title="Milo 决策"
      description="mode / outcome / reason / matched_rule / confidence；可提交人工纠偏（进入评测候选，不重放旧事件）。"
      testId="decisions-panel"
      actions={
        <Button size="xs" variant="outline" onClick={() => void query.refetch()} disabled={query.isFetching}>
          {query.isFetching ? "刷新中…" : "刷新"}
        </Button>
      }
    >
      {notice && (
        <Notice tone={notice.tone} className="mb-3" data-testid="decision-notice">
          {notice.text}
        </Notice>
      )}
      {query.isLoading ? (
        <LoadingState label="正在加载决策…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : decisions.length === 0 ? (
        <EmptyState
          icon={<ScaleIcon className="size-4" />}
          title="暂无决策记录"
          description="Milo 处理 Inbox 事件后会在这里留下决策审计。"
        />
      ) : (
        <ul className="space-y-2" data-testid="decision-list">
          {decisions.map((decision) => {
            const highlighted = Boolean(highlightDecisionId && decision.id === highlightDecisionId);
            const isOpen = openId === decision.id;
            return (
              <li
                key={decision.id}
                data-testid="decision-item"
                data-decision-id={decision.id}
                data-highlighted={highlighted ? "true" : undefined}
                className={`rounded-lg border p-3 ${
                  highlighted
                    ? "border-primary/60 bg-primary/5 ring-2 ring-primary/30"
                    : "border-border bg-background/60"
                }`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone="info">{labelFor(
                    Object.entries(DECISION_MODE_LABELS).map(([value, label]) => ({ value, label })),
                    decision.mode,
                  )}</Pill>
                  <Pill tone={OUTCOME_TONES[decision.outcome] ?? "neutral"}>
                    {DECISION_OUTCOME_TEXT[decision.outcome] ?? decision.outcome}
                  </Pill>
                  {decision.needs_approval && <Pill tone="warning">需审批</Pill>}
                  <span className="font-mono text-[10px] text-muted-foreground">{decision.id}</span>
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    {formatDateTime(decision.created_at)}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-foreground">{decision.reason}</p>
                <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                  <div>
                    <dt className="inline">matched_rule：</dt>
                    <dd className="inline font-mono text-body">{decision.matched_rule ?? "—"}</dd>
                  </div>
                  <div>
                    <dt className="inline">confidence：</dt>
                    <dd className="inline text-body">
                      {typeof decision.confidence === "number"
                        ? decision.confidence.toFixed(2)
                        : "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="inline">model：</dt>
                    <dd className="inline text-body">{decision.model ?? "—"}</dd>
                  </div>
                  {typeof decision.latency_ms === "number" && (
                    <div>
                      <dt className="inline">latency：</dt>
                      <dd className="inline text-body">{decision.latency_ms}ms</dd>
                    </div>
                  )}
                  {decision.event_id && (
                    <div>
                      <dt className="inline">event：</dt>
                      <dd className="inline font-mono text-body">{decision.event_id}</dd>
                    </div>
                  )}
                </dl>

                <div className="mt-2">
                  <Button
                    size="xs"
                    variant="outline"
                    data-testid="decision-feedback-toggle"
                    onClick={() => openForm(decision.id)}
                  >
                    {isOpen ? "收起反馈" : "反馈 / 纠偏"}
                  </Button>
                </div>

                {isOpen && (
                  <div className="mt-2 space-y-2 rounded-lg border border-border bg-background p-3">
                    <div className="flex flex-wrap gap-2">
                      <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                        结论
                        <select
                          aria-label="反馈结论"
                          className={SELECT_CLASS}
                          value={verdict}
                          onChange={(event) => setVerdict(event.target.value)}
                        >
                          {FEEDBACK_VERDICTS.map((item) => (
                            <option key={item.value} value={item.value}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      {verdict === "override" && (
                        <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                          纠正为
                          <select
                            aria-label="纠正结果"
                            className={SELECT_CLASS}
                            value={correctionOutcome}
                            onChange={(event) => setCorrectionOutcome(event.target.value)}
                          >
                            {DECISION_CORRECTION_OPTIONS.map((item) => (
                              <option key={item.value} value={item.value}>
                                {item.label}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </div>
                    <Textarea
                      aria-label="反馈备注"
                      placeholder="说明为什么需要纠偏（可选，≤4000 字符）"
                      value={note}
                      maxLength={4000}
                      onChange={(event) => setNote(event.target.value)}
                      className="min-h-16 text-xs"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[10px] text-muted-foreground">{note.length}/4000</span>
                      <div className="flex gap-2">
                        <Button
                          size="xs"
                          variant="outline"
                          onClick={() => setOpenId(null)}
                          disabled={feedback.isPending}
                        >
                          取消
                        </Button>
                        <Button
                          size="xs"
                          data-testid="decision-feedback-submit"
                          onClick={() => void submitFeedback(decision)}
                          disabled={feedback.isPending}
                        >
                          {feedback.isPending ? "提交中…" : "提交反馈"}
                        </Button>
                      </div>
                    </div>
                    {formError && (
                      <Notice tone="error" data-testid="decision-feedback-error">
                        {formError}
                      </Notice>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </PanelSection>
  );
}
