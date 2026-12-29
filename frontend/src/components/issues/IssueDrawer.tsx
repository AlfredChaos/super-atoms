import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  CircleAlertIcon,
  PencilIcon,
  PlusIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { cn } from "cn";

import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { describeError } from "@/lib/error-text";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import {
  ISSUE_ASSIGNEE_TYPE_LABELS,
  ISSUE_COLUMNS,
  ISSUE_PRIORITY_LABELS,
  ISSUE_STATUS_LABELS,
} from "@/lib/issue-board";
import {
  ISSUE_ASSIGNEE_TYPE_VALUES,
  ISSUE_PRIORITY_VALUES,
} from "@/lib/issue-forms";
import { useIssueDetail, usePatchIssue } from "@/lib/queries";
import type {
  AgentSummary,
  Issue,
  IssueDetail,
  IssuePatchBody,
} from "@/lib/types";

export interface IssueDrawerProps {
  projectId: string;
  issueId: string;
  agents: AgentSummary[];
  onClose: () => void;
}

const DRAWER_PANEL_CLASS =
  "ux-drawer-enter fixed inset-y-0 right-0 z-[60] flex w-[400px] max-w-[92vw] flex-col border-l border-[#EDE5DC] bg-white shadow-[-22px_0_60px_rgba(60,40,20,0.14)]";

const INLINE_SELECT_CLASS =
  "h-7 w-auto min-w-[96px] rounded-[8px] border-transparent bg-transparent px-1 text-[11.5px] font-medium text-body hover:bg-[#F8F3ED] focus-visible:ring-2";

function statusPillClass(status: Issue["status"]): string {
  if (status === "done") return "bg-[#E7F3EC] text-[#2A6E52]";
  if (status === "in_progress") return "bg-[#FBEDE1] text-[#95400F]";
  if (status === "in_review") return "bg-[#FBF1DD] text-[#855800]";
  return "bg-[#2A2320]/[0.06] text-muted-foreground";
}

type ChecklistItem = { id?: string; text: string; done: boolean };

function toPatchChecklist(items: ChecklistItem[]) {
  return items.map((item) => ({
    ...(item.id ? { id: item.id } : {}),
    text: item.text,
    done: Boolean(item.done),
  }));
}

function IssueDrawerBody({
  detail,
  projectId,
  agents,
  onClose,
}: {
  detail: IssueDetail;
  projectId: string;
  agents: AgentSummary[];
  onClose: () => void;
}) {
  const panelRef = useRef<HTMLElement>(null);
  useDialogFocus(panelRef, true);
  const patchMutation = usePatchIssue(projectId, detail.id);

  const [title, setTitle] = useState(detail.title);
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState(detail.title);
  const [titleError, setTitleError] = useState<string | null>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const titleSavingRef = useRef(false);
  const titleCancelledRef = useRef(false);

  const [status, setStatus] = useState(detail.status);
  const [priority, setPriority] = useState(detail.priority);
  const [assigneeType, setAssigneeType] = useState(detail.assignee_type);
  const [assigneeAgentId, setAssigneeAgentId] = useState(detail.assignee_agent_id ?? "");
  const [checklist, setChecklist] = useState<ChecklistItem[]>(() =>
    (detail.acceptance_checklist ?? []).map((item) => ({
      id: item.id,
      text: item.text,
      done: Boolean(item.done),
    })),
  );
  const [addingChecklist, setAddingChecklist] = useState(false);
  const [newChecklistText, setNewChecklistText] = useState("");
  const [saveError, setSaveError] = useState<unknown>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    setTitle(detail.title);
    setStatus(detail.status);
    setPriority(detail.priority);
    setAssigneeType(detail.assignee_type);
    setAssigneeAgentId(detail.assignee_agent_id ?? "");
  }, [
    detail.title,
    detail.status,
    detail.priority,
    detail.assignee_type,
    detail.assignee_agent_id,
  ]);

  useEffect(() => {
    setChecklist(
      (detail.acceptance_checklist ?? []).map((item) => ({
        id: item.id,
        text: item.text,
        done: Boolean(item.done),
      })),
    );
  }, [detail.acceptance_checklist]);

  useEffect(() => {
    if (!editingTitle) return;
    titleInputRef.current?.focus();
    titleInputRef.current?.select();
  }, [editingTitle]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "F2" || editingTitle) return;
      event.preventDefault();
      titleCancelledRef.current = false;
      setTitleDraft(title);
      setTitleError(null);
      setEditingTitle(true);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [editingTitle, title]);

  const dependencies = detail.dependencies?.length
    ? detail.dependencies
    : (detail.depends_on ?? []).map((id) => ({
        id,
        key: id,
        title: "",
        status: "todo" as const,
      }));

  async function applyPatch(patch: IssuePatchBody, revert: () => void, notice = "已保存") {
    setSaveError(null);
    setSavedNotice(null);
    try {
      await patchMutation.mutateAsync(patch);
      setSavedNotice(notice);
    } catch (cause) {
      revert();
      setSaveError(cause);
    }
  }

  function startTitleEdit() {
    if (editingTitle) return;
    titleCancelledRef.current = false;
    setTitleDraft(title);
    setTitleError(null);
    setEditingTitle(true);
  }

  function cancelTitleEdit() {
    titleCancelledRef.current = true;
    setEditingTitle(false);
    setTitleDraft(title);
    setTitleError(null);
  }

  async function commitTitle() {
    if (!editingTitle || titleSavingRef.current) return;
    const next = titleDraft.trim();
    if (!next) {
      setTitleError("标题不能为空");
      return;
    }
    if (next === title) {
      setEditingTitle(false);
      return;
    }
    titleSavingRef.current = true;
    setTitleError(null);
    setSaveError(null);
    setSavedNotice(null);
    try {
      const updated = await patchMutation.mutateAsync({ title: next });
      setTitle(updated.title);
      setEditingTitle(false);
      setSavedNotice("已保存");
    } catch (cause) {
      setTitleError(describeError(cause));
    } finally {
      titleSavingRef.current = false;
    }
  }

  function changeStatus(next: Issue["status"]) {
    const previous = status;
    setStatus(next);
    void applyPatch({ status: next }, () => setStatus(previous));
  }

  function acceptIssue() {
    if (patchMutation.isPending) return;
    const previous = status;
    setStatus("done");
    void applyPatch({ status: "done" }, () => setStatus(previous), "验收通过，已标记为已完成");
  }

  function changePriority(next: Issue["priority"]) {
    const previous = priority;
    setPriority(next);
    void applyPatch({ priority: next }, () => setPriority(previous));
  }

  function changeAssigneeType(next: Issue["assignee_type"]) {
    const previousType = assigneeType;
    const previousAgent = assigneeAgentId;
    const nextAgent = next === "agent" ? assigneeAgentId || agents[0]?.id || "" : "";
    setAssigneeType(next);
    setAssigneeAgentId(nextAgent);
    void applyPatch(
      {
        assignee_type: next,
        assignee_agent_id: next === "agent" ? nextAgent || null : null,
      },
      () => {
        setAssigneeType(previousType);
        setAssigneeAgentId(previousAgent);
      },
    );
  }

  function changeAssigneeAgent(next: string) {
    const previous = assigneeAgentId;
    setAssigneeAgentId(next);
    void applyPatch({ assignee_agent_id: next || null }, () => setAssigneeAgentId(previous));
  }

  function toggleChecklistItem(index: number) {
    const previous = checklist;
    const next = checklist.map((item, itemIndex) =>
      itemIndex === index ? { ...item, done: !item.done } : item,
    );
    setChecklist(next);
    void applyPatch(
      { acceptance_checklist: toPatchChecklist(next) },
      () => setChecklist(previous),
    );
  }

  function removeChecklistItem(index: number) {
    const previous = checklist;
    const next = checklist.filter((_, itemIndex) => itemIndex !== index);
    setChecklist(next);
    void applyPatch(
      { acceptance_checklist: toPatchChecklist(next) },
      () => setChecklist(previous),
    );
  }

  function commitNewChecklistItem() {
    const text = newChecklistText.trim();
    if (!text) {
      setAddingChecklist(false);
      setNewChecklistText("");
      return;
    }
    const previous = checklist;
    const next = [...checklist, { text, done: false }];
    setChecklist(next);
    setAddingChecklist(false);
    setNewChecklistText("");
    void applyPatch(
      { acceptance_checklist: toPatchChecklist(next) },
      () => {
        setChecklist(previous);
        setAddingChecklist(true);
        setNewChecklistText(text);
      },
    );
  }

  return (
    <aside
      ref={panelRef}
      role="dialog"
      aria-label={`Issue ${detail.key} 详情`}
      data-testid="issue-drawer"
      className={DRAWER_PANEL_CLASS}
    >
      <div className="scrollbar-thin flex-1 overflow-y-auto px-[22px] pt-5 pb-4">
        <header className="flex items-center gap-[8px]">
          <span className="font-mono text-[10.5px] text-muted-foreground">{detail.key}</span>
          <span
            className={cn(
              "inline-flex h-[22px] items-center gap-1 rounded-full px-2 text-[10.5px] font-semibold whitespace-nowrap",
              statusPillClass(status),
            )}
          >
            <i className="size-[5px] rounded-full bg-current" aria-hidden="true" />
            {ISSUE_STATUS_LABELS[status]}
          </span>
          {detail.blocked && detail.status !== "done" && (
            <span
              data-testid="issue-blocked-banner"
              className="inline-flex items-center gap-1 text-[10px] font-medium text-destructive"
            >
              <CircleAlertIcon className="size-3" aria-hidden="true" />
              已阻塞 · 等待{" "}
              {detail.dependencies?.find((dep) => dep.id === detail.blocked_by[0])?.key ??
                detail.blocked_by[0]}
            </span>
          )}
          <button
            type="button"
            aria-label="关闭 Issue 抽屉"
            onClick={onClose}
            className="ml-auto grid size-[26px] shrink-0 place-items-center rounded-[8px] text-muted-foreground transition-colors hover:bg-[#2A2320]/[0.06] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <XIcon className="size-4" aria-hidden="true" />
          </button>
        </header>

        <div className="mt-2.5 mb-3.5 flex items-start gap-1.5">
          {editingTitle ? (
            <form
              className="flex min-w-0 flex-1 flex-col gap-1"
              onSubmit={(event) => {
                event.preventDefault();
                void commitTitle();
              }}
            >
              <input
                ref={titleInputRef}
                aria-label="Issue 标题"
                value={titleDraft}
                onChange={(event) => setTitleDraft(event.target.value)}
                onBlur={() => {
                  if (titleCancelledRef.current) {
                    titleCancelledRef.current = false;
                    return;
                  }
                  void commitTitle();
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void commitTitle();
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    cancelTitleEdit();
                  }
                }}
                disabled={patchMutation.isPending}
                className="w-full rounded-[6px] border-b border-primary bg-[#FDFBF8] px-1 py-0.5 font-display text-[19px] leading-[1.3] font-extrabold tracking-[-0.015em] text-foreground outline-none"
              />
              {titleError && (
                <p role="alert" className="text-[10.5px] text-destructive">
                  {titleError}
                </p>
              )}
            </form>
          ) : (
            <>
              <h2
                data-testid="issue-drawer-title"
                title="双击编辑标题"
                onDoubleClick={startTitleEdit}
                className="min-w-0 flex-1 cursor-text rounded-[4px] font-display text-[19px] leading-[1.3] font-extrabold tracking-[-0.015em] break-words text-foreground hover:underline hover:decoration-dashed hover:underline-offset-4"
              >
                {title}
              </h2>
              <button
                type="button"
                aria-label="编辑标题"
                title="编辑标题（F2）"
                onClick={startTitleEdit}
                className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-[6px] text-muted-foreground opacity-60 transition-opacity hover:bg-[#2A2320]/[0.06] hover:text-foreground hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring"
              >
                <PencilIcon className="size-3.5" aria-hidden="true" />
              </button>
            </>
          )}
        </div>

        <div className="mb-3.5 flex flex-col gap-2 border-y border-[#EDE5DC] py-3">
          <div className="flex min-h-6 items-center gap-2">
            <span className="w-[72px] shrink-0 font-mono text-[9.5px] tracking-[0.04em] text-muted-foreground uppercase">
              状态
            </span>
            <Select
              aria-label="Issue 状态"
              className={INLINE_SELECT_CLASS}
              value={status}
              onChange={(value) => changeStatus(value as Issue["status"])}
              disabled={patchMutation.isPending}
            >
              {ISSUE_COLUMNS.map((column) => (
                <option key={column.status} value={column.status}>
                  {column.label}
                </option>
              ))}
            </Select>
            {status === "in_review" && (
              <Button
                type="button"
                size="xs"
                data-testid="accept-issue-button"
                disabled={patchMutation.isPending}
                onClick={acceptIssue}
                className="ml-auto"
              >
                验收通过
              </Button>
            )}
          </div>
          {status === "in_review" && (
            <p
              data-testid="accept-hint"
              className="pl-[80px] text-[10.5px] leading-[1.5] text-muted-foreground"
            >
              任务已交付，等待你验收；通过后状态变为已完成
            </p>
          )}

          <div className="flex min-h-6 items-center gap-2">
            <span className="w-[72px] shrink-0 font-mono text-[9.5px] tracking-[0.04em] text-muted-foreground uppercase">
              优先级
            </span>
            <Select
              aria-label="Issue 优先级"
              className={INLINE_SELECT_CLASS}
              value={priority}
              onChange={(value) => changePriority(value as Issue["priority"])}
              disabled={patchMutation.isPending}
            >
              {ISSUE_PRIORITY_VALUES.map((value) => (
                <option key={value} value={value}>
                  {ISSUE_PRIORITY_LABELS[value]}
                </option>
              ))}
            </Select>
          </div>

          <div className="flex min-h-6 items-center gap-2">
            <span className="w-[72px] shrink-0 font-mono text-[9.5px] tracking-[0.04em] text-muted-foreground uppercase">
              负责人
            </span>
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1">
              <Select
                aria-label="Issue 负责人类型"
                className={INLINE_SELECT_CLASS}
                value={assigneeType}
                onChange={(value) => changeAssigneeType(value as Issue["assignee_type"])}
                disabled={patchMutation.isPending}
              >
                {ISSUE_ASSIGNEE_TYPE_VALUES.map((value) => (
                  <option key={value} value={value}>
                    {ISSUE_ASSIGNEE_TYPE_LABELS[value]}
                  </option>
                ))}
              </Select>
              {assigneeType === "agent" && (
                <Select
                  aria-label="选择 Agent"
                  className={INLINE_SELECT_CLASS}
                  value={assigneeAgentId}
                  onChange={changeAssigneeAgent}
                  disabled={patchMutation.isPending}
                >
                  <option value="">请选择 Agent</option>
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}（{agent.key}）
                    </option>
                  ))}
                  {assigneeAgentId &&
                    !agents.some((agent) => agent.id === assigneeAgentId) && (
                      <option value={assigneeAgentId}>
                        {detail.assignee_agent_key ?? assigneeAgentId}
                      </option>
                    )}
                </Select>
              )}
            </div>
          </div>

          <div className="flex min-h-6 items-center gap-2">
            <span className="w-[72px] shrink-0 font-mono text-[9.5px] tracking-[0.04em] text-muted-foreground uppercase">
              标签
            </span>
            {detail.labels.length > 0 ? (
              <span className="flex flex-wrap gap-1" data-testid="issue-labels">
                {detail.labels.map((label) => (
                  <span
                    key={label}
                    className="rounded-[5px] bg-[#2A2320]/[0.055] px-1.5 py-px text-[9.5px] text-muted-foreground"
                  >
                    {label}
                  </span>
                ))}
              </span>
            ) : (
              <span className="text-[11.5px] text-muted-foreground">—</span>
            )}
          </div>

          <div className="flex min-h-6 items-start gap-2">
            <span className="w-[72px] shrink-0 pt-0.5 font-mono text-[9.5px] tracking-[0.04em] text-muted-foreground uppercase">
              被依赖
            </span>
            {dependencies.length > 0 ? (
              <span className="flex flex-wrap gap-1" data-testid="issue-dependencies">
                {dependencies.map((dep) => (
                  <span
                    key={dep.id}
                    className={cn(
                      "inline-flex items-center gap-1 rounded-[6px] px-1.5 py-0.5 text-[9.5px]",
                      dep.status === "done"
                        ? "bg-[#E7F3EC] text-[#2A6E52]"
                        : "bg-[#FBEDE1] text-[#95400F]",
                    )}
                  >
                    <span className="font-mono">
                      {dep.status !== "done" && "等待 "}
                      {dep.key}
                    </span>
                    {dep.title && (
                      <span className="max-w-[140px] truncate text-[10px] font-medium">
                        {dep.title}
                      </span>
                    )}
                  </span>
                ))}
              </span>
            ) : (
              <span className="pt-0.5 text-[11.5px] text-muted-foreground">无前置</span>
            )}
          </div>
        </div>

        <section aria-label="Issue 描述" className="mb-3.5">
          <p
            data-testid="issue-description"
            className="text-[12.5px] leading-[1.75] whitespace-pre-wrap break-words text-body"
          >
            {detail.description?.trim() || "暂无描述"}
          </p>
        </section>

        <section aria-label="验收标准" className="mb-2">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className="font-mono text-[9.5px] tracking-[0.08em] text-muted-foreground uppercase">
              验收标准
            </span>
            <Button
              type="button"
              size="xs"
              variant="ghost"
              onClick={() => {
                setNewChecklistText("");
                setAddingChecklist(true);
              }}
              disabled={addingChecklist || patchMutation.isPending}
            >
              <PlusIcon className="size-3" aria-hidden="true" />
              添加验收项
            </Button>
          </div>
          {checklist.length === 0 && !addingChecklist ? (
            <p className="text-[11px] text-muted-foreground">暂无验收项</p>
          ) : (
            <ul className="flex flex-col gap-1.5" data-testid="issue-checklist">
              {checklist.map((item, index) => (
                <li key={item.id ?? `item-${index}`} className="flex items-start gap-1.5">
                  <input
                    type="checkbox"
                    aria-label={`验收项完成 ${index + 1}`}
                    checked={Boolean(item.done)}
                    onChange={() => toggleChecklistItem(index)}
                    disabled={patchMutation.isPending}
                    className="mt-[3px] size-3.5 shrink-0 rounded-[4px] accent-[#2A6E52]"
                  />
                  <span
                    className={cn(
                      "min-w-0 flex-1 text-[12px] leading-[1.5] break-words",
                      item.done ? "text-muted-foreground line-through" : "text-body",
                    )}
                  >
                    {item.text}
                  </span>
                  <button
                    type="button"
                    aria-label={`删除验收项 ${index + 1}`}
                    title="删除验收项"
                    onClick={() => removeChecklistItem(index)}
                    disabled={patchMutation.isPending}
                    className="grid size-5 shrink-0 place-items-center rounded-[5px] text-muted-foreground opacity-60 transition-opacity hover:bg-[#2A2320]/[0.06] hover:text-foreground hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Trash2Icon className="size-3" aria-hidden="true" />
                  </button>
                </li>
              ))}
              {addingChecklist && (
                <li className="flex items-center gap-1.5">
                  <Input
                    aria-label="新验收项"
                    value={newChecklistText}
                    autoFocus
                    onChange={(event) => setNewChecklistText(event.target.value)}
                    onBlur={() => {
                      if (addingChecklist) commitNewChecklistItem();
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        commitNewChecklistItem();
                      } else if (event.key === "Escape") {
                        event.preventDefault();
                        setAddingChecklist(false);
                        setNewChecklistText("");
                      }
                    }}
                    placeholder="输入验收项后回车保存"
                    className="h-7 flex-1 text-xs"
                    disabled={patchMutation.isPending}
                  />
                </li>
              )}
            </ul>
          )}
        </section>

        {saveError != null && (
          <p role="alert" className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-[11px] text-destructive">
            {describeError(saveError)}
          </p>
        )}
        {savedNotice && (
          <p role="status" className="mt-2 text-[10.5px] text-success">
            {savedNotice}
          </p>
        )}
      </div>

      <footer className="flex shrink-0 items-center gap-2 border-t border-[#EDE5DC] bg-white px-[22px] pt-3 pb-4">
        <Button size="sm" asChild>
          <Link to={`/projects/${projectId}/workspace`} data-testid="issue-workspace-link">
            在工作台查看
          </Link>
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onClose}>
          关闭
        </Button>
      </footer>
    </aside>
  );
}

/** Right-side Issue drawer shared by the kanban and DAG views. */
export default function IssueDrawer({
  projectId,
  issueId,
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

  if (detailQuery.isLoading) {
    return (
      <aside
        role="dialog"
        aria-label="Issue 详情"
        data-testid="issue-drawer"
        className={cn(DRAWER_PANEL_CLASS, "items-center justify-center")}
      >
        <LoadingState label="正在加载 Issue 详情…" />
      </aside>
    );
  }

  if (detailQuery.error) {
    return (
      <aside
        role="dialog"
        aria-label="Issue 详情"
        data-testid="issue-drawer"
        className={cn(DRAWER_PANEL_CLASS, "gap-3 p-4")}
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
    );
  }

  if (!detailQuery.data) return null;

  return (
    <IssueDrawerBody
      key={issueId}
      detail={detailQuery.data}
      projectId={projectId}
      agents={agents}
      onClose={onClose}
    />
  );
}
