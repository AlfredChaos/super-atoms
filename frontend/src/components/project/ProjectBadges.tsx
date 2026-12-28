import { cn } from "cn";

import { PROJECT_PRIORITY_LABELS, PROJECT_STATUS_LABELS } from "@/lib/format";
import type { ProjectPriority, ProjectStatus } from "@/lib/types";

const STATUS_PILL_CLASS: Record<ProjectStatus, string> = {
  in_progress: "bg-primary/10 text-primary",
  awaiting_confirm: "bg-warning-soft text-warning",
  completed: "bg-success-soft text-success",
  draft: "bg-secondary text-muted-foreground",
};

const PRIORITY_POWER: Record<ProjectPriority, number> = {
  P0: 3,
  P1: 3,
  P2: 2,
  P3: 1,
};

export function ProjectStatusPill({
  status,
  className,
}: {
  status: ProjectStatus;
  className?: string;
}) {
  return (
    <span
      data-testid={`project-status-${status}`}
      className={cn(
        "inline-flex h-[22px] w-fit items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-[10.5px] font-semibold",
        STATUS_PILL_CLASS[status] ?? STATUS_PILL_CLASS.draft,
        className,
      )}
    >
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      {PROJECT_STATUS_LABELS[status] ?? status}
    </span>
  );
}

export function ProjectPriorityTag({
  priority,
  className,
}: {
  priority: ProjectPriority;
  className?: string;
}) {
  const power = PRIORITY_POWER[priority] ?? 2;
  const urgent = priority === "P0";
  return (
    <span
      data-testid={`project-priority-${priority}`}
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap font-mono text-[10px] text-body",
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
              index < power ? (urgent ? "bg-primary" : "bg-body") : "bg-muted-foreground/30",
            )}
          />
        ))}
      </span>
      <span>
        {priority} · {PROJECT_PRIORITY_LABELS[priority] ?? "中"}
      </span>
    </span>
  );
}

export function ProjectOwnerBadge({
  name,
  className,
}: {
  name: string;
  className?: string;
}) {
  const initial = name.trim().charAt(0) || "匿";
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1.5 text-xs text-body", className)}>
      <span
        className="flex size-5 shrink-0 items-center justify-center rounded-full bg-secondary text-[10px] font-semibold text-secondary-foreground"
        aria-hidden="true"
      >
        {initial}
      </span>
      <span className="truncate">{name}</span>
    </span>
  );
}
