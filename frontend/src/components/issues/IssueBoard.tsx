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
import { CircleAlertIcon, GitBranchIcon, MessageSquareIcon, UserIcon } from "lucide-react";
import { cn } from "cn";

import { Badge } from "@/components/ui/badge";
import {
  ISSUE_ASSIGNEE_TYPE_LABELS,
  ISSUE_COLUMNS,
  ISSUE_PRIORITY_LABELS,
  assigneeLabel,
  columnDroppableId,
  groupIssuesByStatus,
  resolveBoardDrop,
  type BoardDropTarget,
} from "@/lib/issue-board";
import type { Issue } from "@/lib/types";

function IssueCardBody({ issue, agentNames }: { issue: Issue; agentNames?: Map<string, string> }) {
  const checklistTotal = issue.acceptance_checklist?.length ?? 0;
  const checklistDone = issue.acceptance_checklist?.filter((item) => item.done).length ?? 0;
  return (
    <>
      <span className="flex items-center gap-1.5">
        <span className="font-mono text-[10px] text-muted-foreground">{issue.key}</span>
        <Badge
          variant={issue.priority === "high" ? "destructive" : "outline"}
          className="h-4 px-1.5 text-[10px]"
        >
          {ISSUE_PRIORITY_LABELS[issue.priority]}
        </Badge>
        {issue.blocked && issue.status !== "done" && (
          <Badge variant="destructive" className="h-4 gap-0.5 px-1.5 text-[10px]">
            <CircleAlertIcon className="size-2.5" aria-hidden="true" />
            阻塞
          </Badge>
        )}
      </span>
      <span className="block text-left text-[13px] font-medium leading-snug text-foreground">
        {issue.title}
      </span>
      {issue.labels.length > 0 && (
        <span className="flex flex-wrap gap-1">
          {issue.labels.map((label) => (
            <span
              key={label}
              className="rounded-full bg-secondary px-1.5 py-0.5 text-[10px] text-secondary-foreground"
            >
              {label}
            </span>
          ))}
        </span>
      )}
      <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10.5px] text-muted-foreground">
        <span className="inline-flex items-center gap-1">
          <UserIcon className="size-3" aria-hidden="true" />
          {issue.assignee_type === "owner"
            ? ISSUE_ASSIGNEE_TYPE_LABELS.owner
            : assigneeLabel(issue, agentNames)}
        </span>
        {issue.estimate !== null && issue.estimate !== undefined && (
          <span className="font-mono">{issue.estimate} pt</span>
        )}
        {checklistTotal > 0 && (
          <span className="inline-flex items-center gap-1">
            <MessageSquareIcon className="size-3" aria-hidden="true" />
            {checklistDone}/{checklistTotal}
          </span>
        )}
        {issue.branch && (
          <span className="inline-flex max-w-[140px] items-center gap-1 truncate">
            <GitBranchIcon className="size-3 shrink-0" aria-hidden="true" />
            <span className="truncate font-mono">{issue.branch}</span>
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
        "flex w-full touch-none flex-col gap-1.5 rounded-xl border border-border bg-card p-2.5 text-left shadow-sm transition-shadow hover:shadow-md",
        isDragging && "z-20 opacity-60 shadow-lg",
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
  status: Issue["status"];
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
        "flex min-h-[140px] flex-col gap-2 rounded-xl border border-border bg-background/60 p-2 transition-colors",
        isOver && "border-primary/60 bg-primary/5",
      )}
    >
      <header className="flex items-center justify-between px-1 pt-0.5">
        <h3 className="text-xs font-semibold text-foreground">{label}</h3>
        <span className="rounded-full bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
          {issues.length}
        </span>
      </header>
      <div className="flex flex-1 flex-col gap-2">
        {issues.length === 0 ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-border p-3 text-[11px] text-muted-foreground">
            暂无 Issue
          </div>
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
        className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4"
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
          <div className="flex w-[260px] flex-col gap-1.5 rounded-xl border border-primary/50 bg-card p-2.5 shadow-xl">
            <IssueCardBody issue={activeIssue} agentNames={agentNames} />
          </div>
        ) : null}
      </DragOverlay>
    </DndContext>
  );
}
