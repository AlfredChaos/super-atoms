import { useState } from "react";
import { ScaleIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill } from "@/components/status-ui";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import {
  caseResultLabel,
  disagreementLabelsText,
  disagreementStatusLabel,
} from "@/lib/eval-helpers";
import { useEvalDisagreements, useResolveDisagreement } from "@/lib/eval-queries";
import type { EvalDisagreement } from "@/lib/types";

const RESOLVE_LABELS = [
  { value: "pass", label: "pass（通过）" },
  { value: "fail", label: "fail（失败）" },
  { value: "uncertain", label: "uncertain（不确定）" },
];

interface Draft {
  label: string;
  note: string;
}

interface PanelNotice {
  tone: "success" | "error";
  text: string;
}

export function DisagreementsPanel({ onOpenRun }: { onOpenRun: (runId: string) => void }) {
  const [status, setStatus] = useState<"open" | "resolved">("open");
  const query = useEvalDisagreements(status);
  const mutation = useResolveDisagreement();
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [itemErrors, setItemErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<PanelNotice | null>(null);
  const items = query.data ?? [];

  function updateDraft(id: string, patch: Partial<Draft>) {
    setDrafts((previous) => ({
      ...previous,
      [id]: { ...(previous[id] ?? { label: "", note: "" }), ...patch },
    }));
    setItemErrors((previous) => {
      if (!previous[id]) return previous;
      const next = { ...previous };
      delete next[id];
      return next;
    });
  }

  async function resolve(item: EvalDisagreement) {
    const draft = drafts[item.id] ?? { label: "", note: "" };
    if (!draft.label) {
      setItemErrors((previous) => ({ ...previous, [item.id]: "请选择裁决结果（pass / fail / uncertain）。" }));
      return;
    }
    setNotice(null);
    try {
      await mutation.mutateAsync({
        disagreementId: item.id,
        resolvedLabel: draft.label,
        note: draft.note.trim() || null,
      });
      setNotice({
        tone: "success",
        text: `已裁决 ${item.case_id}：${caseResultLabel(draft.label)}（写入人工裁决；同值重复提交幂等）。`,
      });
      setDrafts((previous) => {
        const next = { ...previous };
        delete next[item.id];
        return next;
      });
    } catch (cause) {
      setItemErrors((previous) => ({ ...previous, [item.id]: describeError(cause) }));
    }
  }

  return (
    <PanelSection
      title="裁判分歧"
      description="judge 运行中 actual ≠ human_label 的用例会生成 open 分歧；人工裁决写入 resolved_label 与 note。"
      testId="disagreements-panel"
      actions={
        <>
          <div className="flex items-center gap-1" role="tablist" aria-label="分歧状态">
            {(["open", "resolved"] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={status === value}
                data-testid={`disagreement-tab-${value}`}
                onClick={() => {
                  setStatus(value);
                  setNotice(null);
                  setItemErrors({});
                }}
                className={`rounded-full px-2.5 py-1 text-[11px] transition-colors ${
                  status === value
                    ? "bg-secondary font-medium text-foreground"
                    : "text-body hover:bg-muted"
                }`}
              >
                {value === "open" ? "待裁决" : "已裁决"}
              </button>
            ))}
          </div>
          <Button
            size="xs"
            variant="outline"
            onClick={() => void query.refetch()}
            disabled={query.isFetching}
          >
            {query.isFetching ? "刷新中…" : "刷新"}
          </Button>
        </>
      }
    >
      {notice && (
        <Notice tone={notice.tone} className="mb-3" data-testid="disagreement-notice">
          {notice.text}
        </Notice>
      )}
      {query.isLoading ? (
        <LoadingState label="正在加载分歧…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<ScaleIcon className="size-4" />}
          title={status === "open" ? "暂无待裁决分歧" : "暂无已裁决分歧"}
          description="运行 judge-12 后，与人工标签不一致的用例会自动出现在这里。"
        />
      ) : (
        <ul className="space-y-2" data-testid="disagreement-list">
          {items.map((item) => {
            const draft = drafts[item.id] ?? { label: "", note: "" };
            const pending = mutation.isPending && mutation.variables?.disagreementId === item.id;
            return (
              <li
                key={item.id}
                data-testid="disagreement-item"
                data-disagreement-id={item.id}
                data-status={item.status}
                className="rounded-lg border border-border bg-background/60 p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-foreground">{item.suite}</span>
                  <span className="font-mono text-[10px] text-muted-foreground">{item.case_id}</span>
                  <Pill tone={item.status === "resolved" ? "success" : "warning"}>
                    {disagreementStatusLabel(item.status)}
                  </Pill>
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    {formatDateTime(item.created_at)}
                  </span>
                </div>
                <p className="mt-1 text-xs text-body">
                  labels：{disagreementLabelsText(item.labels)}
                </p>
                {item.reason && (
                  <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                    {item.reason}
                  </p>
                )}
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                  <span>run：</span>
                  <button
                    type="button"
                    data-testid="disagreement-open-run"
                    onClick={() => onOpenRun(item.eval_run_id)}
                    className="font-mono text-[10px] text-primary underline-offset-2 hover:underline"
                  >
                    {item.eval_run_id}
                  </button>
                </div>

                {item.status === "open" ? (
                  <div className="mt-2 space-y-2 rounded-lg border border-border bg-background p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                        裁决
                        <Select
                          aria-label={`裁决结果 ${item.id}`}
                          className="w-auto text-xs"
                          value={draft.label}
                          onChange={(value) => updateDraft(item.id, { label: value })}
                        >
                          <option value="">选择裁决结果</option>
                          {RESOLVE_LABELS.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </Select>
                      </label>
                      <Input
                        className="max-w-xs"
                        aria-label={`裁决备注 ${item.id}`}
                        placeholder="备注（可选，≤4000 字符）"
                        value={draft.note}
                        maxLength={4000}
                        onChange={(event) => updateDraft(item.id, { note: event.target.value })}
                      />
                      <Button
                        size="xs"
                        data-testid={`disagreement-resolve-${item.id}`}
                        disabled={pending}
                        onClick={() => void resolve(item)}
                      >
                        {pending ? "保存中…" : "保存裁决"}
                      </Button>
                    </div>
                    {itemErrors[item.id] && (
                      <Notice tone="error" data-testid={`disagreement-error-${item.id}`}>
                        {itemErrors[item.id]}
                      </Notice>
                    )}
                  </div>
                ) : (
                  <div className="mt-2 space-y-1 text-[11px] text-body">
                    <p>
                      已裁决为：
                      <Pill tone="success" className="ml-1">
                        {caseResultLabel(item.resolved_label ?? "")}
                      </Pill>
                      <span className="ml-2 text-muted-foreground">
                        于 {formatDateTime(item.resolved_at)}
                      </span>
                    </p>
                    {item.note && <p className="text-muted-foreground">备注：{item.note}</p>}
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
