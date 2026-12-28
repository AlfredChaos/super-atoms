import { useState } from "react";
import { MessageSquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill, SELECT_CLASS } from "@/components/status-ui";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import {
  FEEDBACK_CORRECTION_OPTIONS,
  FEEDBACK_TARGET_OPTIONS,
  MAX_FEEDBACK_NOTE,
  feedbackVerdictOptions,
  validateFeedbackDraft,
} from "@/lib/eval-helpers";
import { useCreateFeedback, useProjectFeedback } from "@/lib/eval-queries";
import { useVersions } from "@/lib/queries";
import type { Project } from "@/lib/types";

export interface FeedbackContext {
  runId: string;
  suite: string;
  caseId?: string | null;
  projectId?: string | null;
}

const LIST_ID = "feedback-version-options";

function VersionDatalist({ projectId }: { projectId: string }) {
  const versions = useVersions(projectId);
  return (
    <datalist id={LIST_ID}>
      {(versions.data ?? []).map((version) => (
        <option key={version.id} value={version.id}>
          {`V${version.number} · ${version.status}${version.summary ? ` · ${version.summary}` : ""}`}
        </option>
      ))}
    </datalist>
  );
}

export function FeedbackPanel({
  projects,
  projectId,
  onProjectChange,
  context,
  onClearContext,
}: {
  projects: Project[];
  projectId: string;
  onProjectChange: (projectId: string) => void;
  context: FeedbackContext | null;
  onClearContext: () => void;
}) {
  const feedbackQuery = useProjectFeedback(projectId || undefined);
  const createFeedback = useCreateFeedback();
  const [targetType, setTargetType] = useState("version");
  const [targetId, setTargetId] = useState("");
  const [verdict, setVerdict] = useState("down");
  const [correctionOutcome, setCorrectionOutcome] = useState("");
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const verdicts = feedbackVerdictOptions(targetType);
  const items = feedbackQuery.data ?? [];

  function changeTargetType(next: string) {
    setTargetType(next);
    const allowed = feedbackVerdictOptions(next).map((item) => item.value);
    if (!allowed.includes(verdict)) setVerdict(allowed[0] ?? "down");
    setFormError(null);
  }

  async function submit() {
    setNotice(null);
    setFormError(null);
    if (!projectId) {
      setFormError("请先选择项目，再提交反馈。");
      return;
    }
    const result = validateFeedbackDraft({ targetType, targetId, verdict, correctionOutcome, note });
    if (!result.ok) {
      setFormError(result.message);
      return;
    }
    try {
      const created = await createFeedback.mutateAsync({ projectId, body: result.body });
      setNotice(`已记录反馈 ${created.id}（不改变工单/版本/decision 状态，用于评测候选与人工复核）。`);
      setTargetId("");
      setNote("");
    } catch (cause) {
      setFormError(describeError(cause));
    }
  }

  return (
    <PanelSection
      title="人工反馈"
      description="版本 / Decision / 消息 / 卡片反馈；不改变业务状态，进入评测候选与人工复核（docs/api/08 §4）。"
      testId="feedback-panel"
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            反馈项目
            <select
              aria-label="反馈项目"
              className={SELECT_CLASS}
              value={projectId}
              onChange={(event) => onProjectChange(event.target.value)}
              disabled={projects.length === 0}
            >
              {projects.length === 0 && <option value="">（无项目）</option>}
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name || "未命名项目"} · {project.key ?? project.id}
                </option>
              ))}
            </select>
          </label>
          {projects.length === 0 && (
            <span className="text-[11px] text-muted-foreground">创建项目后才能提交反馈。</span>
          )}
        </div>

        {context && (
          <div
            data-testid="feedback-context"
            className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-secondary/60 px-3 py-2 text-xs text-body"
          >
            <span>
              反馈关联：运行 <span className="font-mono text-[10px]">{context.runId}</span> ·{" "}
              {context.suite}
              {context.caseId ? ` · 用例 ${context.caseId}` : ""}
            </span>
            {!context.projectId && (
              <span className="text-[11px] text-muted-foreground">（该运行未关联项目，使用上方所选项目）</span>
            )}
            <Button size="xs" variant="ghost" onClick={onClearContext}>
              清除关联
            </Button>
          </div>
        )}

        <div className="rounded-lg border border-border bg-background/60 p-3">
          <h3 className="text-xs font-medium text-foreground">提交反馈</h3>
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              target_type
              <select
                aria-label="反馈目标类型"
                data-testid="feedback-target-type"
                className={SELECT_CLASS}
                value={targetType}
                onChange={(event) => changeTargetType(event.target.value)}
              >
                {FEEDBACK_TARGET_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              target_id
              <Input
                aria-label="反馈目标 ID"
                data-testid="feedback-target-id"
                placeholder={targetType === "version" ? "v_..." : targetType === "decision" ? "d_..." : "目标 ID"}
                list={targetType === "version" && projectId ? LIST_ID : undefined}
                value={targetId}
                onChange={(event) => setTargetId(event.target.value)}
                maxLength={120}
              />
              {targetType === "version" && projectId && <VersionDatalist projectId={projectId} />}
            </label>
            <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              verdict
              <select
                aria-label="反馈结论"
                data-testid="feedback-verdict"
                className={SELECT_CLASS}
                value={verdict}
                onChange={(event) => setVerdict(event.target.value)}
              >
                {verdicts.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {targetType === "decision" && verdict === "override" && (
            <label className="mt-2 flex max-w-xs flex-col gap-1 text-[11px] text-muted-foreground">
              correction.outcome（纠偏必填）
              <select
                aria-label="纠偏结果"
                data-testid="feedback-correction-outcome"
                className={SELECT_CLASS}
                value={correctionOutcome}
                onChange={(event) => setCorrectionOutcome(event.target.value)}
              >
                <option value="">选择纠正结果</option>
                {FEEDBACK_CORRECTION_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="mt-2 block">
            <span className="text-[11px] text-muted-foreground">备注（可选）</span>
            <Textarea
              aria-label="反馈备注"
              data-testid="feedback-note"
              placeholder="说明问题或期望（≤4000 字符）"
              value={note}
              maxLength={MAX_FEEDBACK_NOTE}
              onChange={(event) => setNote(event.target.value)}
              className="mt-1 min-h-16 text-xs"
            />
            <span className="mt-0.5 block text-right text-[10px] text-muted-foreground">
              {note.length}/{MAX_FEEDBACK_NOTE}
            </span>
          </label>

          {formError && (
            <Notice tone="error" className="mt-2" data-testid="feedback-form-error">
              {formError}
            </Notice>
          )}
          {notice && (
            <Notice tone="success" className="mt-2" data-testid="feedback-notice">
              {notice}
            </Notice>
          )}

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              data-testid="feedback-submit"
              onClick={() => void submit()}
              disabled={createFeedback.isPending || !projectId}
            >
              {createFeedback.isPending ? "提交中…" : "提交反馈"}
            </Button>
            <span className="text-[11px] text-muted-foreground">
              decision 纠偏必须选择 correction.outcome；反馈不会重放旧事件。
            </span>
          </div>
        </div>

        <section>
          <h3 className="mb-1 text-[11px] font-medium text-muted-foreground">
            反馈记录（{items.length}）
          </h3>
          {!projectId ? (
            <EmptyState title="未选择项目" description="选择项目后查看该项目的反馈记录。" />
          ) : feedbackQuery.isLoading ? (
            <LoadingState label="正在加载反馈…" className="min-h-20" />
          ) : feedbackQuery.error ? (
            <ErrorState
              message={describeError(feedbackQuery.error)}
              onRetry={() => void feedbackQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<MessageSquareIcon className="size-4" />}
              title="暂无反馈"
              description="可从运行详情或控制台决策提交反馈。"
            />
          ) : (
            <ul className="space-y-2" data-testid="feedback-list">
              {items.map((item) => (
                <li
                  key={item.id}
                  data-testid="feedback-item"
                  data-target-type={item.target_type}
                  className="rounded-lg border border-border bg-background/60 p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill tone="info">{item.target_type}</Pill>
                    <span className="font-mono text-[10px] text-muted-foreground">{item.target_id}</span>
                    <Pill tone={item.verdict === "down" ? "danger" : item.verdict === "up" ? "success" : "warning"}>
                      {item.verdict}
                    </Pill>
                    <span className="ml-auto text-[11px] text-muted-foreground">
                      {formatDateTime(item.created_at)}
                    </span>
                  </div>
                  {item.correction && (
                    <p className="mt-1 font-mono text-[10px] text-body">
                      correction：{JSON.stringify(item.correction)}
                    </p>
                  )}
                  {item.note && <p className="mt-1 text-xs leading-relaxed text-body">{item.note}</p>}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </PanelSection>
  );
}
