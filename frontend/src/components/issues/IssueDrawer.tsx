import { useEffect, useState, type SubmitEvent } from "react";
import {
  CircleAlertIcon,
  Link2Icon,
  PlusIcon,
  RocketIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { cn } from "cn";

import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import {
  ISSUE_ASSIGNEE_TYPE_LABELS,
  ISSUE_COLUMNS,
  ISSUE_PRIORITY_LABELS,
  ISSUE_STATUS_LABELS,
  TICKET_STAGE_LABELS,
} from "@/lib/issue-board";
import {
  ISSUE_ASSIGNEE_TYPE_VALUES,
  ISSUE_PRIORITY_VALUES,
  issueToFormState,
  validateIssuePatchForm,
  type FormErrors,
  type IssueFormState,
} from "@/lib/issue-forms";
import {
  useAddIssueDependency,
  useDispatchIssue,
  useIssueDetail,
  usePatchIssue,
  useRemoveIssueDependency,
} from "@/lib/queries";
import { formatDateTime } from "@/lib/format";
import type {
  AgentSummary,
  DispatchResponse,
  Issue,
  IssueAssigneeType,
  IssueDetail,
} from "@/lib/types";

export interface IssueDrawerProps {
  projectId: string;
  issueId: string;
  issues: Issue[];
  agents: AgentSummary[];
  onClose: () => void;
}

function FieldError({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-destructive">{message}</p>;
}

function statusBadgeClass(status: Issue["status"]): string {
  if (status === "done") return "bg-success-soft text-success";
  if (status === "in_progress") return "bg-primary/10 text-primary";
  return "bg-secondary text-muted-foreground";
}

function IssueDrawerBody({
  detail,
  projectId,
  issues,
  agents,
  onClose,
}: {
  detail: IssueDetail;
  projectId: string;
  issues: Issue[];
  agents: AgentSummary[];
  onClose: () => void;
}) {
  const patchMutation = usePatchIssue(projectId, detail.id);
  const addDependency = useAddIssueDependency(projectId);
  const removeDependency = useRemoveIssueDependency(projectId);
  const dispatchMutation = useDispatchIssue(projectId);

  const [form, setForm] = useState<IssueFormState>(() => issueToFormState(detail));
  const [errors, setErrors] = useState<FormErrors>({});
  const [saveError, setSaveError] = useState<unknown>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [depSelection, setDepSelection] = useState("");
  const [depError, setDepError] = useState<unknown>(null);
  const [dispatchResult, setDispatchResult] = useState<DispatchResponse | null>(null);
  const [dispatchError, setDispatchError] = useState<unknown>(null);

  // Server-side status changes (e.g. dispatch -> in_progress -> in_review via SSE)
  // refresh the select without discarding other local edits.
  const [syncedStatus, setSyncedStatus] = useState(detail.status);
  if (syncedStatus !== detail.status) {
    setSyncedStatus(detail.status);
    if (form.status !== detail.status) {
      setForm((previous) => ({ ...previous, status: detail.status }));
    }
  }

  const checklist = form.checklist ?? [];
  const dependencyIds = detail.depends_on ?? [];
  const dependencyOptions = issues.filter(
    (issue) => issue.id !== detail.id && !dependencyIds.includes(issue.id),
  );
  const issueById = new Map(issues.map((issue) => [issue.id, issue]));

  function patchForm(patch: Partial<IssueFormState>) {
    setForm((previous) => ({ ...previous, ...patch }));
  }

  function changeAssigneeType(value: IssueAssigneeType) {
    if (value === "agent") {
      patchForm({
        assigneeType: "agent",
        assigneeAgentId: form.assigneeAgentId || agents[0]?.id || "",
      });
    } else {
      patchForm({ assigneeType: value, assigneeAgentId: "" });
    }
  }

  function updateChecklistItem(index: number, patch: Partial<{ id?: string; text: string; done: boolean }>) {
    const next = checklist.map((item, itemIndex) =>
      itemIndex === index ? { ...item, ...patch } : item,
    );
    patchForm({ checklist: next });
  }

  async function handleSave(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (patchMutation.isPending) return;
    const result = validateIssuePatchForm(form);
    if (!result.ok) {
      setErrors(result.errors);
      setSaveError(null);
      setSavedNotice(null);
      return;
    }
    setErrors({});
    setSaveError(null);
    setSavedNotice(null);
    try {
      await patchMutation.mutateAsync(result.data);
      setSavedNotice("已保存");
    } catch (cause) {
      setSaveError(cause);
    }
  }

  async function handleAddDependency() {
    if (!depSelection || addDependency.isPending) return;
    setDepError(null);
    try {
      await addDependency.mutateAsync({ issueId: detail.id, dependsOnIssueId: depSelection });
      setDepSelection("");
    } catch (cause) {
      setDepError(cause);
    }
  }

  async function handleRemoveDependency(dependsOnIssueId: string) {
    if (removeDependency.isPending) return;
    setDepError(null);
    try {
      await removeDependency.mutateAsync({ issueId: detail.id, dependsOnIssueId });
    } catch (cause) {
      setDepError(cause);
    }
  }

  async function handleDispatch() {
    if (dispatchMutation.isPending) return;
    setDispatchError(null);
    setDispatchResult(null);
    try {
      const response = await dispatchMutation.mutateAsync({
        issueId: detail.id,
        idempotencyKey: newIdempotencyKey(),
      });
      setDispatchResult(response);
    } catch (cause) {
      setDispatchError(cause);
    }
  }

  const dispatchBlockedReason =
    detail.assignee_type !== "agent"
      ? "需先指派给 Agent"
      : detail.blocked
        ? "存在未完成依赖"
        : detail.active_ticket_id
          ? "已有活跃 Ticket"
          : null;

  return (
    <aside
      role="dialog"
      aria-modal="true"
      aria-label={`Issue ${detail.key} 详情`}
      data-testid="issue-drawer"
      className="fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l border-border bg-background shadow-2xl sm:w-[430px] sm:max-w-[94vw]"
    >
      <header className="flex shrink-0 items-start gap-2 border-b border-border px-4 py-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-xs text-muted-foreground">{detail.key}</span>
            <span
              className={cn(
                "rounded-full px-1.5 py-0.5 text-[10px] font-medium",
                statusBadgeClass(detail.status),
              )}
            >
              {ISSUE_STATUS_LABELS[detail.status]}
            </span>
            {detail.blocked && detail.status !== "done" && (
              <Badge variant="destructive" className="h-4 gap-0.5 px-1.5 text-[10px]">
                <CircleAlertIcon className="size-2.5" aria-hidden="true" />
                阻塞
              </Badge>
            )}
          </div>
          <h2 className="mt-1 break-words text-sm font-semibold text-foreground">
            {detail.title}
          </h2>
        </div>
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          aria-label="关闭 Issue 抽屉"
          onClick={onClose}
        >
          <XIcon className="size-4" aria-hidden="true" />
        </Button>
      </header>

      <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {detail.blocked && detail.status !== "done" ? (
          <div
            role="status"
            data-testid="issue-blocked-banner"
            className="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-xs text-destructive"
          >
            <p className="font-medium">已阻塞：等待 {detail.blocked_by.length} 项依赖完成</p>
            <ul className="mt-1 space-y-0.5">
              {detail.blocked_by.map((id) => {
                const dep = detail.dependencies?.find((item) => item.id === id);
                const issue = issueById.get(id);
                const key = dep?.key ?? issue?.key ?? id;
                const title = dep?.title ?? issue?.title ?? "";
                const status = dep?.status ?? issue?.status;
                return (
                  <li key={id} className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px]">{key}</span>
                    <span className="truncate">{title}</span>
                    {status && (
                      <span className="ml-auto shrink-0 text-[10px]">
                        {ISSUE_STATUS_LABELS[status] ?? status}
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        ) : !detail.blocked && dependencyIds.length > 0 ? (
          <div
            role="status"
            data-testid="issue-ready-banner"
            className="rounded-lg border border-success/25 bg-success-soft px-3 py-2 text-xs text-success"
          >
            依赖已全部完成，可派发。
          </div>
        ) : null}

        <form onSubmit={handleSave} className="space-y-3" data-testid="issue-drawer-form">
          <div>
            <label className="block text-[11px] text-muted-foreground" htmlFor="issue-title">
              标题
            </label>
            <Input
              id="issue-title"
              aria-label="Issue 标题"
              value={form.title}
              onChange={(event) => patchForm({ title: event.target.value })}
              className="mt-1"
              disabled={patchMutation.isPending}
            />
            <FieldError message={errors.title} />
          </div>

          <div>
            <label className="block text-[11px] text-muted-foreground" htmlFor="issue-description">
              描述
            </label>
            <Textarea
              id="issue-description"
              aria-label="Issue 描述"
              value={form.description}
              onChange={(event) => patchForm({ description: event.target.value })}
              className="mt-1 min-h-20 text-xs"
              disabled={patchMutation.isPending}
            />
            <FieldError message={errors.description} />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-muted-foreground" htmlFor="issue-status">
                状态
              </label>
              <select
                id="issue-status"
                aria-label="Issue 状态"
                value={form.status}
                onChange={(event) => patchForm({ status: event.target.value as Issue["status"] })}
                disabled={patchMutation.isPending}
                className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
              >
                {ISSUE_COLUMNS.map((column) => (
                  <option key={column.status} value={column.status}>
                    {column.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-muted-foreground" htmlFor="issue-priority">
                优先级
              </label>
              <select
                id="issue-priority"
                aria-label="Issue 优先级"
                value={form.priority}
                onChange={(event) =>
                  patchForm({ priority: event.target.value as Issue["priority"] })
                }
                disabled={patchMutation.isPending}
                className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
              >
                {ISSUE_PRIORITY_VALUES.map((priority) => (
                  <option key={priority} value={priority}>
                    {ISSUE_PRIORITY_LABELS[priority]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-muted-foreground" htmlFor="issue-assignee-type">
                负责人
              </label>
              <select
                id="issue-assignee-type"
                aria-label="Issue 负责人类型"
                value={form.assigneeType}
                onChange={(event) => changeAssigneeType(event.target.value as IssueAssigneeType)}
                disabled={patchMutation.isPending}
                className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
              >
                {ISSUE_ASSIGNEE_TYPE_VALUES.map((value) => (
                  <option key={value} value={value}>
                    {ISSUE_ASSIGNEE_TYPE_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
            {form.assigneeType === "agent" && (
              <div>
                <label className="block text-[11px] text-muted-foreground" htmlFor="issue-assignee-agent">
                  Agent
                </label>
                <select
                  id="issue-assignee-agent"
                  aria-label="选择 Agent"
                  value={form.assigneeAgentId}
                  onChange={(event) => patchForm({ assigneeAgentId: event.target.value })}
                  disabled={patchMutation.isPending}
                  className="mt-1 h-8 w-full rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
                >
                  <option value="">请选择 Agent</option>
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}（{agent.key}）
                    </option>
                  ))}
                  {form.assigneeAgentId &&
                    !agents.some((agent) => agent.id === form.assigneeAgentId) && (
                      <option value={form.assigneeAgentId}>
                        {detail.assignee_agent_key ?? form.assigneeAgentId}
                      </option>
                    )}
                </select>
                <FieldError message={errors.assignee_agent_id} />
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-muted-foreground" htmlFor="issue-estimate">
                工作量（pt）
              </label>
              <Input
                id="issue-estimate"
                aria-label="Issue 工作量"
                inputMode="numeric"
                value={form.estimateText}
                onChange={(event) => patchForm({ estimateText: event.target.value })}
                disabled={patchMutation.isPending}
                className="mt-1"
              />
              <FieldError message={errors.estimate} />
            </div>
            <div>
              <label className="block text-[11px] text-muted-foreground" htmlFor="issue-branch">
                分支
              </label>
              <Input
                id="issue-branch"
                aria-label="Issue 分支"
                value={form.branch}
                onChange={(event) => patchForm({ branch: event.target.value })}
                disabled={patchMutation.isPending}
                placeholder="feat/booking-form"
                className="mt-1 font-mono text-xs"
              />
              <FieldError message={errors.branch} />
            </div>
          </div>

          <div>
            <label className="block text-[11px] text-muted-foreground" htmlFor="issue-labels">
              标签（逗号分隔）
            </label>
            <Input
              id="issue-labels"
              aria-label="Issue 标签"
              value={form.labelsText}
              onChange={(event) => patchForm({ labelsText: event.target.value })}
              disabled={patchMutation.isPending}
              placeholder="前端，表单"
              className="mt-1"
            />
            <FieldError message={errors.labels} />
          </div>

          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] text-muted-foreground">验收清单</span>
              <Button
                type="button"
                size="xs"
                variant="outline"
                onClick={() => patchForm({ checklist: [...checklist, { text: "", done: false }] })}
                disabled={patchMutation.isPending}
              >
                <PlusIcon className="size-3" aria-hidden="true" />
                添加验收项
              </Button>
            </div>
            {checklist.length === 0 ? (
              <p className="mt-1 text-[11px] text-muted-foreground">暂无验收项</p>
            ) : (
              <ul className="mt-1.5 space-y-1.5" data-testid="issue-checklist">
                {checklist.map((item, index) => (
                  <li key={item.id ?? `new-${index}`} className="flex items-start gap-1.5">
                    <input
                      type="checkbox"
                      aria-label={`验收项完成 ${index + 1}`}
                      checked={Boolean(item.done)}
                      onChange={(event) =>
                        updateChecklistItem(index, { done: event.target.checked })
                      }
                      disabled={patchMutation.isPending}
                      className="mt-2 size-3.5 accent-[var(--primary)]"
                    />
                    <Input
                      aria-label={`验收项文本 ${index + 1}`}
                      value={item.text}
                      onChange={(event) => updateChecklistItem(index, { text: event.target.value })}
                      disabled={patchMutation.isPending}
                      className="h-7 text-xs"
                    />
                    <Button
                      type="button"
                      size="icon-xs"
                      variant="ghost"
                      aria-label={`删除验收项 ${index + 1}`}
                      onClick={() =>
                        patchForm({ checklist: checklist.filter((_, i) => i !== index) })
                      }
                      disabled={patchMutation.isPending}
                    >
                      <Trash2Icon className="size-3" aria-hidden="true" />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <FieldError message={errors.acceptance_checklist} />
          </div>

          {saveError != null && (
            <p role="alert" className="rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
              {describeError(saveError)}
            </p>
          )}
          {savedNotice && (
            <p role="status" className="rounded-lg bg-success-soft px-2.5 py-2 text-xs text-success">
              {savedNotice}
            </p>
          )}
          <div className="flex items-center justify-end gap-2">
            <Button type="submit" size="sm" disabled={patchMutation.isPending}>
              {patchMutation.isPending ? "保存中…" : "保存修改"}
            </Button>
          </div>
        </form>

        <section className="border-t border-border pt-3" data-testid="issue-dependencies">
          <h3 className="flex items-center gap-1.5 text-xs font-semibold">
            <Link2Icon className="size-3.5" aria-hidden="true" />
            依赖
          </h3>
          {dependencyIds.length === 0 ? (
            <p className="mt-1 text-[11px] text-muted-foreground">暂无依赖</p>
          ) : (
            <ul className="mt-1.5 space-y-1">
              {dependencyIds.map((id) => {
                const dep = detail.dependencies?.find((item) => item.id === id);
                const issue = issueById.get(id);
                const key = dep?.key ?? issue?.key ?? id;
                const title = dep?.title ?? issue?.title ?? "";
                const status = dep?.status ?? issue?.status;
                return (
                  <li
                    key={id}
                    className="flex items-center gap-2 rounded-lg border border-border px-2 py-1.5 text-xs"
                  >
                    <span className="font-mono text-[10px] text-muted-foreground">{key}</span>
                    <span className="min-w-0 flex-1 truncate">{title}</span>
                    {status && (
                      <span
                        className={cn(
                          "shrink-0 rounded-full px-1.5 py-0.5 text-[10px]",
                          statusBadgeClass(status),
                        )}
                      >
                        {ISSUE_STATUS_LABELS[status] ?? status}
                      </span>
                    )}
                    <Button
                      type="button"
                      size="icon-xs"
                      variant="ghost"
                      aria-label={`移除依赖 ${key}`}
                      onClick={() => void handleRemoveDependency(id)}
                      disabled={removeDependency.isPending}
                    >
                      <XIcon className="size-3" aria-hidden="true" />
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}
          <div className="mt-2 flex items-center gap-1.5">
            <select
              aria-label="添加依赖"
              value={depSelection}
              onChange={(event) => setDepSelection(event.target.value)}
              disabled={addDependency.isPending || dependencyOptions.length === 0}
              className="h-8 min-w-0 flex-1 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
            >
              <option value="">
                {dependencyOptions.length === 0 ? "没有可添加的依赖" : "选择依赖 Issue"}
              </option>
              {dependencyOptions.map((issue) => (
                <option key={issue.id} value={issue.id}>
                  {issue.key} · {issue.title}
                </option>
              ))}
            </select>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void handleAddDependency()}
              disabled={!depSelection || addDependency.isPending}
            >
              {addDependency.isPending ? "添加中…" : "添加依赖"}
            </Button>
          </div>
          {depError != null && (
            <p role="alert" className="mt-1.5 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
              {describeError(depError)}
            </p>
          )}
        </section>

        <section className="border-t border-border pt-3" data-testid="issue-dispatch">
          <h3 className="text-xs font-semibold">派发</h3>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {dispatchBlockedReason
              ? `暂不可派发：${dispatchBlockedReason}。`
              : detail.active_ticket_id
                ? "已有活跃 Ticket。"
                : "已满足派发条件，可手动派发到 Fast Path。"}
          </p>
          <div className="mt-2 flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              onClick={() => void handleDispatch()}
              disabled={Boolean(dispatchBlockedReason) || dispatchMutation.isPending}
            >
              <RocketIcon className="size-3.5" aria-hidden="true" />
              {dispatchMutation.isPending ? "派发中…" : "派发 Issue"}
            </Button>
            {detail.active_ticket_id && (
              <span className="truncate font-mono text-[10px] text-muted-foreground">
                active ticket: {detail.active_ticket_id}
              </span>
            )}
          </div>
          {dispatchError != null && (
            <p role="alert" className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
              {describeError(dispatchError)}
            </p>
          )}
          {dispatchResult && (
            <p
              role="status"
              data-testid="dispatch-success"
              className="mt-2 rounded-lg bg-success-soft px-2.5 py-2 text-xs text-success"
            >
              已派发 · 事件 {dispatchResult.event_id} · {dispatchResult.queued ? "已入队" : "未入队"}
            </p>
          )}
        </section>

        <section className="border-t border-border pt-3" data-testid="issue-tickets">
          <h3 className="text-xs font-semibold">关联 Tickets</h3>
          {detail.tickets.length === 0 ? (
            <p className="mt-1 text-[11px] text-muted-foreground">暂无关联 Ticket</p>
          ) : (
            <ul className="mt-1.5 space-y-1.5">
              {detail.tickets.map((ticket) => (
                <li
                  key={ticket.id}
                  className="rounded-lg border border-border px-2.5 py-2 text-xs"
                  data-testid={`issue-ticket-${ticket.id}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono text-[10px] text-muted-foreground">
                      {ticket.id}
                    </span>
                    <Badge variant="outline" className="h-4 px-1.5 text-[10px]">
                      {TICKET_STAGE_LABELS[ticket.stage] ?? ticket.stage}
                    </Badge>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[10.5px] text-muted-foreground">
                    <span>来源 {ticket.source_type}</span>
                    {ticket.outcome && <span>结果 {ticket.outcome}</span>}
                    <span>{formatDateTime(ticket.created_at)}</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </aside>
  );
}

/** Right-side Issue drawer shared by the kanban and DAG views. */
export default function IssueDrawer({
  projectId,
  issueId,
  issues,
  agents,
  onClose,
}: IssueDrawerProps) {
  const detailQuery = useIssueDetail(projectId, issueId);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-black/20"
        aria-hidden="true"
        onClick={onClose}
      />
      {detailQuery.isLoading ? (
        <aside
          role="dialog"
          aria-modal="true"
          aria-label="Issue 详情"
          data-testid="issue-drawer"
          className="fixed inset-y-0 right-0 z-50 flex w-full items-center justify-center border-l border-border bg-background shadow-2xl sm:w-[430px] sm:max-w-[94vw]"
        >
          <LoadingState label="正在加载 Issue 详情…" />
        </aside>
      ) : detailQuery.error ? (
        <aside
          role="dialog"
          aria-modal="true"
          aria-label="Issue 详情"
          data-testid="issue-drawer"
          className="fixed inset-y-0 right-0 z-50 flex w-full flex-col gap-3 border-l border-border bg-background p-4 shadow-2xl sm:w-[430px] sm:max-w-[94vw]"
        >
          <div className="flex justify-end">
            <Button type="button" size="icon-sm" variant="ghost" aria-label="关闭 Issue 抽屉" onClick={onClose}>
              <XIcon className="size-4" aria-hidden="true" />
            </Button>
          </div>
          <ErrorState
            title="Issue 详情加载失败"
            message={describeError(detailQuery.error)}
            onRetry={() => void detailQuery.refetch()}
          />
        </aside>
      ) : detailQuery.data ? (
        <IssueDrawerBody
          key={issueId}
          detail={detailQuery.data}
          projectId={projectId}
          issues={issues}
          agents={agents}
          onClose={onClose}
        />
      ) : null}
    </>
  );
}
