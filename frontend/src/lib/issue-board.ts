import type { Issue, IssueAssigneeType, IssuePriority, IssueStatus } from "@/lib/types";

export interface IssueColumn {
  status: IssueStatus;
  label: string;
}

export const ISSUE_COLUMNS: readonly IssueColumn[] = [
  { status: "todo", label: "待办" },
  { status: "in_progress", label: "进行中" },
  { status: "in_review", label: "待验收" },
  { status: "done", label: "已完成" },
];

export const ISSUE_STATUS_LABELS: Record<IssueStatus, string> = {
  todo: "待办",
  in_progress: "进行中",
  in_review: "待验收",
  done: "已完成",
};

export const ISSUE_PRIORITY_LABELS: Record<IssuePriority, string> = {
  low: "低",
  medium: "中",
  high: "高",
};

export const ISSUE_ASSIGNEE_TYPE_LABELS: Record<IssueAssigneeType, string> = {
  agent: "Agent",
  owner: "Owner",
  none: "未分配",
};

export const ISSUE_PRIORITY_ORDER: Record<IssuePriority, number> = {
  high: 0,
  medium: 1,
  low: 2,
};

export const TICKET_STAGE_LABELS: Record<string, string> = {
  queued: "排队中",
  working: "执行中",
  awaiting_answer: "等待回答",
  awaiting_review: "等待验收",
  blocked: "已阻塞",
  failed: "失败",
  done: "已完成",
  cancelled: "已取消",
};

/** dnd-kit droppable id for a kanban column. */
export function columnDroppableId(status: IssueStatus): string {
  return `column:${status}`;
}

export function parseColumnDroppableId(id: string): IssueStatus | null {
  const match = /^column:(todo|in_progress|in_review|done)$/.exec(id);
  return match ? (match[1] as IssueStatus) : null;
}

export function sortIssuesForBoard(issues: Issue[]): Issue[] {
  return [...issues].sort(
    (a, b) =>
      ISSUE_PRIORITY_ORDER[a.priority] - ISSUE_PRIORITY_ORDER[b.priority] ||
      a.number - b.number ||
      a.id.localeCompare(b.id),
  );
}

export function groupIssuesByStatus(issues: Issue[]): Record<IssueStatus, Issue[]> {
  const groups: Record<IssueStatus, Issue[]> = {
    todo: [],
    in_progress: [],
    in_review: [],
    done: [],
  };
  for (const issue of sortIssuesForBoard(issues)) {
    groups[issue.status]?.push(issue);
  }
  return groups;
}

export interface BoardDropTarget {
  issueId: string;
  fromStatus: IssueStatus;
  toStatus: IssueStatus;
}

/**
 * Map a dnd-kit drag end (`active.id` -> `over.id`) onto an issue status change.
 * `over.id` may be a column droppable (`column:<status>`) or another issue card.
 * Returns null for self-drops, same-column drops and unknown targets.
 */
export function resolveBoardDrop(
  issues: Issue[],
  activeId: string,
  overId: string | null | undefined,
): BoardDropTarget | null {
  if (!overId) return null;
  const active = issues.find((issue) => issue.id === activeId);
  if (!active) return null;
  let toStatus = parseColumnDroppableId(overId);
  if (!toStatus) {
    const overIssue = issues.find((issue) => issue.id === overId);
    if (!overIssue) return null;
    toStatus = overIssue.status;
  }
  if (toStatus === active.status) return null;
  return { issueId: active.id, fromStatus: active.status, toStatus };
}

export interface IssueDistribution {
  total: number;
  done: number;
  todo: number;
  in_progress: number;
  in_review: number;
}

export function countIssueDistribution(issues: Issue[]): IssueDistribution {
  const distribution: IssueDistribution = {
    total: issues.length,
    done: 0,
    todo: 0,
    in_progress: 0,
    in_review: 0,
  };
  for (const issue of issues) {
    distribution[issue.status] += 1;
  }
  return distribution;
}

export function assigneeLabel(
  issue: Pick<Issue, "assignee_type" | "assignee_agent_key" | "assignee_agent_id">,
  agentNames?: Map<string, string>,
): string {
  if (issue.assignee_type === "owner") return "Owner";
  if (issue.assignee_type === "agent") {
    const id = issue.assignee_agent_id ?? "";
    const name = agentNames?.get(id);
    if (name) return name;
    if (issue.assignee_agent_key) {
      return issue.assignee_agent_key.charAt(0).toUpperCase() + issue.assignee_agent_key.slice(1);
    }
    return "Agent";
  }
  return "未分配";
}
