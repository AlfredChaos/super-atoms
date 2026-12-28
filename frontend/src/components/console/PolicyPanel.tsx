import { useState } from "react";

import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Notice, PanelSection, type PillTone } from "@/components/status-ui";
import {
  CONSOLE_SOURCE_OPTIONS,
  policyToDraft,
  validatePolicyDraft,
  type PolicyDraft,
  type PolicyPatchBody,
} from "@/lib/console-helpers";
import { describeError } from "@/lib/error-text";
import { usePatchPolicy, usePolicy } from "@/lib/console-queries";

const ACCEPT_MODE_OPTIONS: Array<{ value: string; label: string; hint: string; tone: PillTone }> = [
  {
    value: "observe",
    label: "observe（观察）",
    hint: "推断事件（schedule / webhook / connector）只记录 would_accept，不执行；显式请求仍生效。",
    tone: "warning",
  },
  {
    value: "auto",
    label: "auto（自动）",
    hint: "推断事件按策略自动进入执行；显式请求始终有效。",
    tone: "danger",
  },
];

interface PolicyNotice {
  tone: "success" | "error" | "info";
  text: string;
}

export function PolicyPanel({ projectId }: { projectId: string }) {
  const query = usePolicy(projectId);
  const mutation = usePatchPolicy(projectId);
  const [edited, setEdited] = useState<PolicyDraft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmBody, setConfirmBody] = useState<PolicyPatchBody | null>(null);
  const [notice, setNotice] = useState<PolicyNotice | null>(null);
  const draft = edited ?? (query.data ? policyToDraft(query.data) : null);
  const dirty = edited !== null;

  function updateDraft(patch: Partial<PolicyDraft>) {
    if (!draft) return;
    setEdited((previous) => ({ ...(previous ?? draft), ...patch }));
    setError(null);
    setConfirmBody(null);
    setNotice(null);
  }

  function toggleSource(source: string) {
    if (!draft) return;
    const exists = draft.allowedSources.includes(source);
    updateDraft({
      allowedSources: exists
        ? draft.allowedSources.filter((item) => item !== source)
        : [...draft.allowedSources, source],
    });
  }

  function requestSave() {
    if (!draft) return;
    const result = validatePolicyDraft(draft);
    if (!result.ok) {
      setError(result.message);
      setConfirmBody(null);
      return;
    }
    setError(null);
    setNotice(null);
    setConfirmBody(result.body);
  }

  async function confirmSave() {
    if (!confirmBody || mutation.isPending) return;
    try {
      await mutation.mutateAsync(confirmBody);
      setNotice({ tone: "success", text: "策略已保存（修改不追溯已发生事件）。" });
      setEdited(null);
      setConfirmBody(null);
    } catch (cause) {
      setConfirmBody(null);
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  function discard() {
    setEdited(null);
    setError(null);
    setConfirmBody(null);
    setNotice(null);
  }

  return (
    <PanelSection
      title="策略（Policy）"
      description="accept_mode / allowed_sources / paused / rules；保存前需确认，修改不追溯已发生事件。"
      testId="policy-panel"
    >
      {query.isLoading ? (
        <LoadingState label="正在加载策略…" className="min-h-24" />
      ) : query.error ? (
        <ErrorState message={describeError(query.error)} onRetry={() => void query.refetch()} />
      ) : !draft || !query.data ? (
        <p className="text-xs text-muted-foreground">暂无策略数据。</p>
      ) : (
        <div className="space-y-4">
          {notice && (
            <Notice tone={notice.tone} data-testid="policy-notice">
              {notice.text}
            </Notice>
          )}

          <fieldset>
            <legend className="text-xs font-medium text-foreground">accept_mode</legend>
            <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
              {ACCEPT_MODE_OPTIONS.map((option) => (
                <label
                  key={option.value}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    draft.acceptMode === option.value
                      ? "border-primary/60 bg-primary/5"
                      : "border-border bg-background/60"
                  }`}
                >
                  <input
                    type="radio"
                    name={`accept-mode-${projectId}`}
                    value={option.value}
                    checked={draft.acceptMode === option.value}
                    onChange={() => updateDraft({ acceptMode: option.value })}
                    className="mt-0.5"
                  />
                  <span>
                    <span className="block font-medium text-foreground">{option.label}</span>
                    <span className="mt-0.5 block text-[11px] leading-relaxed text-muted-foreground">
                      {option.hint}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-xs font-medium text-foreground">allowed_sources</legend>
            <div className="mt-1.5 grid gap-1.5 sm:grid-cols-3">
              {CONSOLE_SOURCE_OPTIONS.map((option) => (
                <label
                  key={option.value}
                  className="flex cursor-pointer items-center gap-2 rounded-md border border-border bg-background/60 px-2.5 py-1.5 text-xs"
                >
                  <input
                    type="checkbox"
                    checked={draft.allowedSources.includes(option.value)}
                    onChange={() => toggleSource(option.value)}
                  />
                  <span className="text-body">{option.label}</span>
                  <span className="ml-auto font-mono text-[10px] text-muted-foreground">
                    {option.value}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <label className="flex items-center gap-2 rounded-lg border border-border bg-background/60 px-3 py-2 text-xs">
            <input
              type="checkbox"
              checked={draft.paused}
              onChange={(event) => updateDraft({ paused: event.target.checked })}
              aria-label="暂停自动处理"
            />
            <span className="font-medium text-foreground">paused</span>
            <span className="text-[11px] text-muted-foreground">
              暂停后不派发新的自动处理（已在运行的任务不受影响）。
            </span>
          </label>

          <label className="block">
            <span className="text-xs font-medium text-foreground">rules（JSON 数组）</span>
            <span className="ml-2 text-[11px] text-muted-foreground">
              仅支持 type=always_allow；≤100 条、JSON ≤32 KB
            </span>
            <Textarea
              aria-label="rules JSON"
              value={draft.rulesText}
              onChange={(event) => updateDraft({ rulesText: event.target.value })}
              spellCheck={false}
              className="mt-1 min-h-28 font-mono text-xs"
              placeholder='[{"type":"always_allow","source":"chat","action":"approve"}]'
            />
          </label>

          {error && (
            <Notice tone="error" data-testid="policy-error">
              {error}
            </Notice>
          )}

          {confirmBody && (
            <div
              data-testid="policy-confirm"
              className="flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
            >
              <span>
                确认保存策略？accept_mode={confirmBody.accept_mode} · paused=
                {String(confirmBody.paused)} · {confirmBody.allowed_sources.length} 个来源 ·{" "}
                {confirmBody.rules.length} 条规则（不追溯已发生事件）
              </span>
              <Button
                size="xs"
                data-testid="policy-confirm-save"
                disabled={mutation.isPending}
                onClick={() => void confirmSave()}
              >
                {mutation.isPending ? "保存中…" : "确认保存"}
              </Button>
              <Button
                size="xs"
                variant="outline"
                disabled={mutation.isPending}
                onClick={() => setConfirmBody(null)}
              >
                取消
              </Button>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" data-testid="policy-save" onClick={requestSave} disabled={mutation.isPending}>
              保存策略
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={discard}
              disabled={!dirty || mutation.isPending}
              data-testid="policy-discard"
            >
              放弃修改
            </Button>
            <span className="text-[11px] text-muted-foreground">
              每日 token 预算 / 限流拦截未执行（quota_enforcement:{" "}
              {query.data.quota_enforcement ?? "placeholder"} 占位）。
            </span>
          </div>
        </div>
      )}
    </PanelSection>
  );
}
