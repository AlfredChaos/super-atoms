import { useState } from "react";
import { MessageSquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Notice, PanelSection, Pill } from "@/components/status-ui";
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

const TARGET_LABELS: Record<string, string> = {
  version: "版本",
  decision: "决策",
  message: "消息",
  card: "卡片",
};

const VERDICT_LABELS: Record<string, string> = {
  up: "赞同",
  down: "不赞同",
  override: "纠偏",
  resolved: "已解决",
};

const CORRECTION_LABELS: Record<string, string> = {
  accept: "接受",
  ignore: "忽略",
  stop: "停止",
  would_accept: "暂缓接受",
};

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
    const trimmedTargetId = targetId.trim();
    if (!trimmedTargetId) {
      setFormError("请填写对象 ID。");
      return;
    }
    if (trimmedTargetId.length > 120) {
      setFormError("对象 ID 最多 120 个字符。");
      return;
    }
    if (targetType === "decision" && verdict === "override" && !correctionOutcome) {
      setFormError("纠偏时必须选择纠偏结果。");
      return;
    }
    const result = validateFeedbackDraft({ targetType, targetId: trimmedTargetId, verdict, correctionOutcome, note });
    if (!result.ok) {
      setFormError(result.message);
      return;
    }
    try {
      await createFeedback.mutateAsync({ projectId, body: result.body });
      setNotice("已记录反馈。");
      setTargetId("");
      setNote("");
    } catch (cause) {
      setFormError(describeError(cause));
    }
  }

  return (
    <PanelSection title="人工反馈" testId="feedback-panel">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            反馈项目
            <Select
              aria-label="反馈项目"
              className="w-auto text-xs"
              value={projectId}
              onChange={onProjectChange}
              disabled={projects.length === 0}
            >
              {projects.length === 0 && <option value="">（无项目）</option>}
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name || "未命名项目"} · {project.key ?? project.id}
                </option>
              ))}
            </Select>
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
              反馈对象
              <Select
                aria-label="反馈目标类型"
                data-testid="feedback-target-type"
                className="text-xs"
                value={targetType}
                onChange={changeTargetType}
              >
                {FEEDBACK_TARGET_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {TARGET_LABELS[option.value] ?? option.label}
                  </option>
                ))}
              </Select>
            </label>
            <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              对象 ID
              <Input
                aria-label="反馈目标 ID"
                data-testid="feedback-target-id"
                placeholder={targetType === "version" ? "从列表选择版本" : "对象 ID"}
                list={targetType === "version" && projectId ? LIST_ID : undefined}
                value={targetId}
                onChange={(event) => setTargetId(event.target.value)}
                maxLength={120}
              />
              {targetType === "version" && projectId && <VersionDatalist projectId={projectId} />}
            </label>
            <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
              结论
              <Select
                aria-label="反馈结论"
                data-testid="feedback-verdict"
                className="text-xs"
                value={verdict}
                onChange={setVerdict}
              >
                {verdicts.map((option) => (
                  <option key={option.value} value={option.value}>
                    {VERDICT_LABELS[option.value] ?? option.label}
                  </option>
                ))}
              </Select>
            </label>
          </div>

          {targetType === "decision" && verdict === "override" && (
            <label className="mt-2 flex max-w-xs flex-col gap-1 text-[11px] text-muted-foreground">
              纠偏结果（必填）
              <Select
                aria-label="纠偏结果"
                data-testid="feedback-correction-outcome"
                className="text-xs"
                value={correctionOutcome}
                onChange={setCorrectionOutcome}
              >
                <option value="">选择纠偏结果</option>
                {FEEDBACK_CORRECTION_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {CORRECTION_LABELS[option.value] ?? option.label}
                  </option>
                ))}
              </Select>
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
              {items.map((item) => {
                const outcome =
                  item.correction && typeof item.correction === "object"
                    ? (item.correction as Record<string, unknown>).outcome
                    : undefined;
                return (
                  <li
                    key={item.id}
                    data-testid="feedback-item"
                    data-target-type={item.target_type}
                    className="rounded-lg border border-border bg-background/60 p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Pill tone="info">{TARGET_LABELS[item.target_type] ?? item.target_type}</Pill>
                      <span className="font-mono text-[10px] text-muted-foreground">{item.target_id}</span>
                      <Pill
                        tone={item.verdict === "down" ? "danger" : item.verdict === "up" ? "success" : "warning"}
                      >
                        {VERDICT_LABELS[item.verdict] ?? item.verdict}
                      </Pill>
                      <span className="ml-auto text-[11px] text-muted-foreground">
                        {formatDateTime(item.created_at)}
                      </span>
                    </div>
                    {outcome !== undefined && (
                      <p className="mt-1 text-[11px] text-body">
                        纠偏结果：{CORRECTION_LABELS[String(outcome)] ?? String(outcome)}
                      </p>
                    )}
                    {item.note && <p className="mt-1 text-xs leading-relaxed text-body">{item.note}</p>}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </PanelSection>
  );
}
