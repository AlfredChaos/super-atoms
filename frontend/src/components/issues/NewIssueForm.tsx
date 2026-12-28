import { useState, type SubmitEvent } from "react";
import { cn } from "cn";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { describeError } from "@/lib/error-text";
import {
  ISSUE_ASSIGNEE_TYPE_LABELS,
  ISSUE_PRIORITY_LABELS,
} from "@/lib/issue-board";
import {
  ISSUE_ASSIGNEE_TYPE_VALUES,
  ISSUE_PRIORITY_VALUES,
  emptyIssueForm,
  validateIssueCreateForm,
  type FormErrors,
  type IssueFormState,
} from "@/lib/issue-forms";
import { useCreateIssue } from "@/lib/queries";
import type { AgentSummary, Issue } from "@/lib/types";

export interface NewIssueFormProps {
  projectId: string;
  issues: Issue[];
  agents: AgentSummary[];
  onCancel: () => void;
  onCreated: (issue: Issue) => void;
}

function FieldError({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-destructive">{message}</p>;
}

/** Inline new-issue form on the project Issues page (Zod-validated). */
export default function NewIssueForm({
  projectId,
  issues,
  agents,
  onCancel,
  onCreated,
}: NewIssueFormProps) {
  const createIssue = useCreateIssue(projectId);
  const [form, setForm] = useState<IssueFormState>(emptyIssueForm);
  const [errors, setErrors] = useState<FormErrors>({});
  const [submitError, setSubmitError] = useState<unknown>(null);

  function patchForm(patch: Partial<IssueFormState>) {
    setForm((previous) => ({ ...previous, ...patch }));
  }

  function toggleDependency(issueId: string, checked: boolean) {
    patchForm({
      dependsOn: checked
        ? [...form.dependsOn, issueId]
        : form.dependsOn.filter((id) => id !== issueId),
    });
  }

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createIssue.isPending) return;
    const result = validateIssueCreateForm(form);
    if (!result.ok) {
      setErrors(result.errors);
      setSubmitError(null);
      return;
    }
    setErrors({});
    setSubmitError(null);
    try {
      const issue = await createIssue.mutateAsync(result.data);
      setForm(emptyIssueForm());
      onCreated(issue);
    } catch (cause) {
      setSubmitError(cause);
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      data-testid="new-issue-form"
      className="mb-4 rounded-xl border border-border bg-card p-4"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-[13px] font-semibold">新建 Issue</h2>
        <span className="text-[11px] text-muted-foreground">标题必填 · 指派 Agent 需选择 Agent</span>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="md:col-span-2">
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-title">
            标题
          </label>
          <Input
            id="new-issue-title"
            aria-label="新 Issue 标题"
            value={form.title}
            onChange={(event) => patchForm({ title: event.target.value })}
            disabled={createIssue.isPending}
            placeholder="到店预约表单与校验"
            className="mt-1"
          />
          <FieldError message={errors.title} />
        </div>

        <div className="md:col-span-2">
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-description">
            描述
          </label>
          <Textarea
            id="new-issue-description"
            aria-label="新 Issue 描述"
            value={form.description}
            onChange={(event) => patchForm({ description: event.target.value })}
            disabled={createIssue.isPending}
            className="mt-1 min-h-16 text-xs"
          />
          <FieldError message={errors.description} />
        </div>

        <div>
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-priority">
            优先级
          </label>
          <select
            id="new-issue-priority"
            aria-label="新 Issue 优先级"
            value={form.priority}
            onChange={(event) =>
              patchForm({ priority: event.target.value as IssueFormState["priority"] })
            }
            disabled={createIssue.isPending}
            className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
          >
            {ISSUE_PRIORITY_VALUES.map((priority) => (
              <option key={priority} value={priority}>
                {ISSUE_PRIORITY_LABELS[priority]}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-assignee-type">
            负责人
          </label>
          <div className="mt-1 flex gap-1.5">
            <select
              id="new-issue-assignee-type"
              aria-label="新 Issue 负责人类型"
              value={form.assigneeType}
              onChange={(event) => {
                const value = event.target.value as IssueFormState["assigneeType"];
                patchForm({
                  assigneeType: value,
                  assigneeAgentId:
                    value === "agent" ? form.assigneeAgentId || agents[0]?.id || "" : "",
                });
              }}
              disabled={createIssue.isPending}
              className="h-8 min-w-0 flex-1 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
            >
              {ISSUE_ASSIGNEE_TYPE_VALUES.map((value) => (
                <option key={value} value={value}>
                  {ISSUE_ASSIGNEE_TYPE_LABELS[value]}
                </option>
              ))}
            </select>
            {form.assigneeType === "agent" && (
              <select
                aria-label="新 Issue 选择 Agent"
                value={form.assigneeAgentId}
                onChange={(event) => patchForm({ assigneeAgentId: event.target.value })}
                disabled={createIssue.isPending}
                className="h-8 min-w-0 flex-1 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
              >
                <option value="">请选择 Agent</option>
                {agents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name}（{agent.key}）
                  </option>
                ))}
              </select>
            )}
          </div>
          <FieldError message={errors.assignee_agent_id} />
        </div>

        <div>
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-labels">
            标签（逗号分隔）
          </label>
          <Input
            id="new-issue-labels"
            aria-label="新 Issue 标签"
            value={form.labelsText}
            onChange={(event) => patchForm({ labelsText: event.target.value })}
            disabled={createIssue.isPending}
            placeholder="前端，表单"
            className="mt-1"
          />
          <FieldError message={errors.labels} />
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-estimate">
              工作量（pt）
            </label>
            <Input
              id="new-issue-estimate"
              aria-label="新 Issue 工作量"
              inputMode="numeric"
              value={form.estimateText}
              onChange={(event) => patchForm({ estimateText: event.target.value })}
              disabled={createIssue.isPending}
              placeholder="3"
              className="mt-1"
            />
            <FieldError message={errors.estimate} />
          </div>
          <div>
            <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-branch">
              分支
            </label>
            <Input
              id="new-issue-branch"
              aria-label="新 Issue 分支"
              value={form.branch}
              onChange={(event) => patchForm({ branch: event.target.value })}
              disabled={createIssue.isPending}
              placeholder="feat/booking-form"
              className="mt-1 font-mono text-xs"
            />
            <FieldError message={errors.branch} />
          </div>
        </div>

        <div>
          <label className="block text-[11px] text-muted-foreground" htmlFor="new-issue-checklist">
            验收清单（每行一条）
          </label>
          <Textarea
            id="new-issue-checklist"
            aria-label="新 Issue 验收清单"
            value={form.checklistText}
            onChange={(event) => patchForm({ checklistText: event.target.value })}
            disabled={createIssue.isPending}
            placeholder={"必填项缺失时提示错误\n提交成功后显示确认"}
            className="mt-1 min-h-16 text-xs"
          />
          <FieldError message={errors.acceptance_checklist} />
        </div>

        <fieldset className="min-w-0">
          <legend className="text-[11px] text-muted-foreground">依赖 Issue</legend>
          {issues.length === 0 ? (
            <p className="mt-1 text-[11px] text-muted-foreground">暂无可选依赖</p>
          ) : (
            <div className="scrollbar-thin mt-1 max-h-28 space-y-1 overflow-y-auto rounded-lg border border-border p-2">
              {issues.map((issue) => {
                const checked = form.dependsOn.includes(issue.id);
                return (
                  <label
                    key={issue.id}
                    className={cn(
                      "flex cursor-pointer items-center gap-1.5 rounded px-1 py-0.5 text-[11px] hover:bg-muted/60",
                      checked && "bg-secondary/60",
                    )}
                  >
                    <input
                      type="checkbox"
                      aria-label={`依赖 ${issue.key}`}
                      checked={checked}
                      onChange={(event) => toggleDependency(issue.id, event.target.checked)}
                      disabled={createIssue.isPending}
                      className="size-3.5 accent-[var(--primary)]"
                    />
                    <span className="font-mono text-[10px] text-muted-foreground">{issue.key}</span>
                    <span className="truncate text-foreground">{issue.title}</span>
                  </label>
                );
              })}
            </div>
          )}
          <p className="mt-1 text-[10.5px] text-muted-foreground">
            选择未完成的依赖后，新 Issue 会派生为阻塞状态。
          </p>
        </fieldset>
      </div>

      {submitError != null && (
        <p role="alert" className="mt-3 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
          {describeError(submitError)}
        </p>
      )}

      <div className="mt-4 flex items-center justify-end gap-2">
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={createIssue.isPending}>
          取消
        </Button>
        <Button type="submit" size="sm" disabled={createIssue.isPending}>
          {createIssue.isPending ? "创建中…" : "创建 Issue"}
        </Button>
      </div>
    </form>
  );
}
