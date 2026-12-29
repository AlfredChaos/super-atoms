import { useEffect, useState } from "react";
import { ChevronDownIcon } from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import { agentDisplayName } from "@/lib/agent";
import type { AvatarState } from "@/lib/avatar-state";
import { formatTime } from "@/lib/format";
import type { ActivityGroup } from "@/lib/run-activity";

export const ACTIVITY_VISIBLE_STEPS = 6;

function statusLabelFor(group: ActivityGroup): string {
  if (group.status === "working") return "执行中";
  if (group.status === "failed") return "失败";
  return "已完成";
}

function headingFor(group: ActivityGroup): string {
  if (group.status === "working") return "正在工作";
  if (group.status === "failed") return "执行失败";
  return "已完成";
}

function stepTime(startedAt: number): string {
  if (!Number.isFinite(startedAt)) return "";
  return formatTime(new Date(startedAt).toISOString());
}

function formatElapsed(ms: number): string {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return seconds > 0 ? `${minutes}分${seconds}秒` : `${minutes}分钟`;
}

/** Activity card avatar: working only once a step runs; pending work thinks. */
function activityAvatarState(group: ActivityGroup): AvatarState {
  if (group.status === "failed") return "blocked";
  if (group.status === "done") return "done";
  return group.steps.some((step) => step.phase === "working") ? "working" : "thinking";
}

/**
 * Prototype `.act` card: live agent progress in the conversation timeline.
 * Working groups open automatically and keep the latest steps visible;
 * completed groups start collapsed. No fabricated percentages.
 */
export function ActivityCard({ group }: { group: ActivityGroup }) {
  const active = group.status === "working";
  const [open, setOpen] = useState(active);
  const [showAll, setShowAll] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (active) setOpen(true);
  }, [active]);

  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);

  const durationMs = (() => {
    if (!Number.isFinite(group.startedAt)) return null;
    const end = active ? now : group.finishedAt;
    if (end === null || !Number.isFinite(end)) return null;
    return Math.max(0, end - group.startedAt);
  })();

  const agentName = agentDisplayName(group.agentKey);
  const statusLabel = statusLabelFor(group);
  const heading = headingFor(group);
  const steps = group.steps;
  const hiddenCount = active && !showAll ? Math.max(0, steps.length - ACTIVITY_VISIBLE_STEPS) : 0;
  const visibleSteps = hiddenCount > 0 ? steps.slice(-ACTIVITY_VISIBLE_STEPS) : steps;
  const bodyId = `activity-body-${group.key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;

  return (
    <section
      data-testid="activity-card"
      data-activity-status={group.status}
      data-agent-key={group.agentKey}
      data-ticket-id={group.ticketId ?? ""}
      data-assignment-id={group.assignmentId ?? ""}
      aria-label={`${agentName} 执行进度`}
      aria-live={active ? "polite" : undefined}
      className="overflow-hidden rounded-[16px] border border-[#EDE4DA] bg-[#FCF9F6]"
    >
      <button
        type="button"
        data-testid="activity-card-header"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-left"
      >
        <span className="flex shrink-0 items-center gap-1.5 text-[12px] font-bold text-foreground">
          <BotAvatar
            agent={group.agentKey}
            state={activityAvatarState(group)}
            size={20}
            label={`${agentName} avatar`}
          />
          <span>
            {agentName} {heading}
          </span>
        </span>
        <span className="truncate text-[12px] text-body">· 已处理 {steps.length} 步</span>
        {durationMs !== null && (
          <span
            data-testid={active ? "activity-elapsed" : "activity-duration"}
            className="shrink-0 font-mono text-[10.5px] tabular-nums text-muted-foreground"
          >
            {active ? `已用 ${formatElapsed(durationMs)}` : `耗时 ${formatElapsed(durationMs)}`}
          </span>
        )}
        <span className="ml-auto flex items-center gap-1.5">
          <span
            data-testid="activity-status"
            className={cn(
              "inline-flex items-center gap-1 text-[11px] font-semibold",
              group.status === "working"
                ? "text-primary"
                : group.status === "failed"
                  ? "text-destructive"
                  : "text-success",
            )}
          >
            <span
              className={cn(
                "size-1.5 rounded-full",
                group.status === "working"
                  ? "ux-breathe-dot bg-primary"
                  : group.status === "failed"
                    ? "bg-destructive"
                    : "bg-success",
              )}
              aria-hidden="true"
            />
            {statusLabel}
          </span>
          <ChevronDownIcon
            className={cn("size-3.5 text-muted-foreground transition-transform", open && "rotate-180")}
            aria-hidden="true"
          />
        </span>
      </button>
      {open && (
        <div id={bodyId} className="ux-collapse-enter border-t border-[#EDE4DA] px-3 pb-3 pt-0.5">
          <ol>
            {visibleSteps.map((step, index) => (
              <li
                key={step.key}
                data-testid="activity-step"
                data-step-status={step.phase}
                data-step-index={step.number}
                className={cn(
                  "ux-step-enter flex items-start gap-2.5 py-2",
                  index > 0 && "border-t border-dashed border-[#EDE4DA]",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-[18px] shrink-0 items-center justify-center rounded-full font-mono text-[10px]",
                    step.phase === "working"
                      ? "bg-primary text-primary-foreground"
                      : step.phase === "failed"
                        ? "bg-destructive text-primary-foreground"
                        : "bg-[#F2EBE3] text-[#6F5D4D]",
                  )}
                  aria-hidden="true"
                >
                  {step.number}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="break-words text-[12.5px] font-medium leading-snug text-foreground">
                    {step.title}
                  </div>
                  {step.pillLabel && step.pillValue && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      <span className="inline-flex max-w-full items-center gap-1 rounded-[5px] bg-[#F4EEE7] px-1.5 py-px font-mono text-[10px] text-[#70665D]">
                        <b className="shrink-0 font-medium text-[#5B4636]">{step.pillLabel}</b>
                        <span className="max-w-[260px] truncate">{step.pillValue}</span>
                      </span>
                    </div>
                  )}
                </div>
                <span className="shrink-0 pt-0.5 font-mono text-[10px] tabular-nums text-muted-foreground">
                  {stepTime(step.startedAt)}
                </span>
              </li>
            ))}
          </ol>
          {active && steps.length > ACTIVITY_VISIBLE_STEPS && (
            <button
              type="button"
              data-testid="activity-toggle-all"
              onClick={() => setShowAll((value) => !value)}
              className="mt-1 text-[11px] text-primary underline-offset-2 hover:underline"
            >
              {showAll ? "收起步骤" : `展开全部 ${steps.length} 步`}
            </button>
          )}
          <div
            data-testid="activity-progress"
            data-progress={active ? "indeterminate" : "complete"}
            className="mt-2 border-t border-dashed border-[#EDE4DA] pt-2.5"
            aria-label={active ? "执行进度" : "已完成"}
          >
            <div className="h-[5px] overflow-hidden rounded-full bg-[#2A2320]/10">
              {active ? (
                <div className="activity-bar-indeterminate h-full rounded-full bg-primary" />
              ) : (
                <div
                  className={cn(
                    "ux-progress-fill h-full w-full rounded-full",
                    group.status === "failed" ? "bg-destructive" : "bg-primary",
                  )}
                />
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

/** Placeholder shown immediately while a processing message has no run.step yet. */
export function ActivityPlaceholder({
  agentKey,
  label,
}: {
  agentKey: string;
  label: string;
}) {
  const agentName = agentDisplayName(agentKey);
  return (
    <section
      data-testid="activity-placeholder"
      data-agent-key={agentKey}
      aria-label={label}
      aria-live="polite"
      className="ux-step-enter overflow-hidden rounded-[16px] border border-[#EDE4DA] bg-[#FCF9F6]"
    >
      <div className="flex items-center gap-2 px-3 py-2.5">
        <BotAvatar agent={agentKey} state="thinking" size={20} label={`${agentName} avatar`} />
        <span className="text-xs font-semibold text-foreground">{label}</span>
        <span className="ml-auto inline-flex items-center gap-1 text-[11px] font-semibold text-primary">
          <span className="ux-breathe-dot size-1.5 rounded-full bg-primary" aria-hidden="true" />
          执行中
        </span>
      </div>
      <div className="px-3 pb-3">
        <div className="h-[5px] overflow-hidden rounded-full bg-[#2A2320]/10">
          <div className="activity-bar-indeterminate h-full rounded-full bg-primary" />
        </div>
      </div>
    </section>
  );
}
