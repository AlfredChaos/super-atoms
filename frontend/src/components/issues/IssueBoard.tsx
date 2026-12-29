import { useState } from "react";
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { CircleAlertIcon, Link2Icon, ListChecksIcon, UserIcon } from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import {
  ISSUE_COLUMNS,
  ISSUE_PRIORITY_LABELS,
  assigneeLabel,
  columnDroppableId,
  groupIssuesByStatus,
  resolveBoardDrop,
  type BoardDropTarget,
} from "@/lib/issue-board";
import type { Issue, IssuePriority, IssueStatus } from "@/lib/types";

const STATUS_DOT: Record<IssueStatus, string> = {
  todo: "#B9ADA0",
  in_progress: "#B04619",
  in_review: "#B5852E",
  done: "#2A6E52",
};

const PRIORITY_POWER: Record<IssuePriority, number> = {
  high: 3,
  medium: 2,
  low: 1,
};

export function IssuePriorityTag({
  priority,
  className,
}: {
  priority: IssuePriority;
  className?: string;
}) {
  const power = PRIORITY_POWER[priority] ?? 2;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-[5px] whitespace-nowrap font-mono text-[9.5px] text-muted-foreground",
        className,
      )}
    >
      <span className="inline-flex h-2.5 items-end gap-px" aria-hidden="true">
        {[0, 1, 2].map((index) => (
          <span
            key={index}
            className={cn(
              "w-0.5 rounded-full",
              index === 0 && "h-1",
              index === 1 && "h-[7px]",
              index === 2 && "h-2.5",
              index < power
                ? priority === "high"
                  ? "bg-primary"
                  : "bg-body"
                : "bg-muted-foreground/30",
            )}
          />
        ))}
      </span>
      {ISSUE_PRIORITY_LABELS[priority] ?? priority}
    </span>
  );
}

function IssueAssigneeAvatar({
  issue,
  agentNames,
  size = 19,
}: {
  issue: Issue;
  agentNames?: Map<string, string>;
  size?: number;
}) {
  const label = assigneeLabel(issue, agentNames);
  if (issue.assignee_type === "agent" && issue.assignee_agent_key) {
    return (
      <BotAvatar
        agent={issue.assignee_agent_key}
        size={size}
        label={`${label} avatar`}
        className="shrink-0"
      />
    );
  }
  if (issue.assignee_type === "owner") {
    return (
      <span
        className="grid shrink-0 place-items-center rounded-full bg-[#EEE9E3] font-display font-bold text-primary"
        style={{ width: size, height: size, fontSize: size * 0.45 }}
        aria-hidden="true"
      >
        {label.trim().charAt(0) || "O"}
      </span>
    );
  }
  return (
    <span
      className="grid shrink-0 place-items-center rounded-full bg-secondary text-muted-foreground"
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      <UserIcon className="size-3" />
    </span>
  );
}

function IssueCardBody({ issue, agentNames }: { issue: Issue; agentNames?: Map<string, string> }) {
  const checklistTotal = issue.acceptance_checklist?.length ?? 0;
  const checklistDone = issue.acceptance_checklist?.filter((item) => item.done).length ?? 0;
  const depsCount = issue.depends_on?.length ?? 0;
  const labels = issue.labels.slice(0, 3);
  const assignee = assigneeLabel(issue, agentNames);
  return (
    <>
      <span className="flex items-center gap-1.5 font-mono text-[9.5px] text-muted-foreground">
        <span
          className="size-1.5 shrink-0 rounded-full"
          style={{ backgroundColor: STATUS_DOT[issue.status] }}
          aria-hidden="true"
        />
        <span>{issue.key}</span>
        <IssuePriorityTag priority={issue.priority} className="ml-auto" />
        {issue.blocked && issue.status !== "done" && (
          <span className="inline-flex items-center gap-0.5 rounded-full bg-destructive/10 px-1.5 py-0.5 text-[9.5px] font-medium text-destructive">
            <CircleAlertIcon className="size-2.5" aria-hidden="true" />
            阻塞
          </span>
        )}
      </span>
      <span className="line-clamp-3 text-left text-[12.5px] font-semibold leading-[1.45] text-foreground">
        {issue.title}
      </span>
      {labels.length > 0 && (
        <span className="flex flex-wrap gap-1">
          {labels.map((label) => (
            <span
              key={label}
              className="rounded-[5px] bg-[#2A2320]/[0.055] px-1.5 py-px text-[9.5px] text-muted-foreground"
            >
              {label}
            </span>
          ))}
        </span>
      )}
      <span className="flex min-w-0 items-center gap-1.5 text-[10px] text-muted-foreground">
        <IssueAssigneeAvatar issue={issue} agentNames={agentNames} />
        <span className="truncate text-[10.5px] text-body">{assignee}</span>
        {depsCount > 0 && (
          <span
            className="inline-flex items-center gap-0.5 font-mono text-[9px]"
            title={`依赖 ${depsCount} 项`}
          >
            <Link2Icon className="size-2.5" aria-hidden="true" />
            {depsCount}
          </span>
        )}
        {checklistTotal > 0 && (
          <span
            className="inline-flex items-center gap-0.5 font-mono text-[9px]"
            title={`验收项 ${checklistDone}/${checklistTotal}`}
          >
            <ListChecksIcon className="size-2.5" aria-hidden="true" />
            {checklistDone}/{checklistTotal}
          </span>
        )}
      </span>
    </>
  );
}

function DraggableIssueCard({
  issue,
  agentNames,
  onOpen,
}: {
  issue: Issue;
  agentNames?: Map<string, string>;
  onOpen: (issueId: string) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: issue.id,
    data: { status: issue.status },
  });
  return (
    <button
      type="button"
      ref={setNodeRef}
      data-testid={`issue-card-${issue.id}`}
      onClick={() => onOpen(issue.id)}
      {...listeners}
      {...attributes}
      style={
        transform
          ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` }
          : undefined
      }
      className={cn(
        "flex w-full touch-none flex-col gap-[7px] rounded-[14px] border border-[#EDE4DA] bg-white px-[11px] pt-[10px] pb-[9px] text-left shadow-[0_4px_12px_rgba(104,62,38,0.045)] transition-[transform,box-shadow,border-color] duration-150 hover:-translate-y-px hover:border-[#E2D0BE] hover:shadow-[0_9px_20px_rgba(104,62,38,0.09)]",
        isDragging && "z-20 opacity-60 shadow-[0_9px_20px_rgba(104,62,38,0.09)]",
      )}
    >
      <IssueCardBody issue={issue} agentNames={agentNames} />
    </button>
  );
}

function IssueColumn({
  status,
  label,
  issues,
  agentNames,
  onOpen,
}: {
  status: IssueStatus;
  label: string;
  issues: Issue[];
  agentNames?: Map<string, string>;
  onOpen: (issueId: string) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: columnDroppableId(status) });
  return (
    <section
      ref={setNodeRef}
      data-testid={`board-column-${status}`}
      aria-label={`${label}（${issues.length}）`}
      className={cn(
        "flex min-w-0 flex-col gap-2 rounded-[16px] bg-[#F8F3ED] p-2.5 transition-colors",
        isOver && "bg-primary/[0.07] ring-1 ring-inset ring-primary/30",
      )}
      style={{ minHeight: 180 }}
    >
      <header className="flex items-center gap-[7px] px-1 pt-0.5 pb-0.5 text-xs font-semibold text-foreground">
        <span
          className="size-[7px] shrink-0 rounded-full"
          style={{ backgroundColor: STATUS_DOT[status] }}
          aria-hidden="true"
        />
        <h3>{label}</h3>
        <span className="ml-auto font-mono text-[10px] font-medium text-muted-foreground">
          {issues.length}
        </span>
      </header>
      <div className="flex flex-col gap-2">
        {issues.length === 0 ? (
          <p className="px-1.5 py-3 text-center text-[11px] text-muted-foreground">暂无 Issue</p>
        ) : (
          issues.map((issue) => (
            <DraggableIssueCard
              key={issue.id}
              issue={issue}
              agentNames={agentNames}
              onOpen={onOpen}
            />
          ))
        )}
      </div>
    </section>
  );
}

export interface IssueBoardProps {
  issues: Issue[];
  agentNames?: Map<string, string>;
  onOpenIssue: (issueId: string) => void;
  onMoveIssue: (target: BoardDropTarget) => void;
}

/** Four-column kanban using @dnd-kit; narrow viewports collapse to a vertical list. */
export default function IssueBoard({
  issues,
  agentNames,
  onOpenIssue,
  onMoveIssue,
}: IssueBoardProps) {
  const [activeId, setActiveId] = useState<string | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );
  const groups = groupIssuesByStatus(issues);
  const activeIssue = activeId ? issues.find((issue) => issue.id === activeId) ?? null : null;

  function handleDragStart(event: DragStartEvent) {
    setActiveId(String(event.active.id));
  }

  function handleDragEnd(event: DragEndEvent) {
    const overId = event.over ? String(event.over.id) : null;
    setActiveId(null);
    const target = resolveBoardDrop(issues, String(event.active.id), overId);
    if (target) onMoveIssue(target);
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCorners}
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setActiveId(null)}
    >
      <div
        className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4 lg:items-start"
        data-testid="issues-board"
      >
        {ISSUE_COLUMNS.map((column) => (
          <IssueColumn
            key={column.status}
            status={column.status}
            label={column.label}
            issues={groups[column.status]}
            agentNames={agentNames}
            onOpen={onOpenIssue}
          />
        ))}
      </div>
      <DragOverlay>
        {activeIssue ? (
          <div className="flex w-[240px] flex-col gap-[7px] rounded-[14px] border border-primary/50 bg-white px-[11px] pt-[10px] pb-[9px] shadow-[0_16px_36px_rgba(104,62,38,0.16)]">
            <IssueCardBody issue={activeIssue} agentNames={agentNames} />
          </div>
        ) : null}
      </DragOverlay>
    </DndContext>
  );
}
