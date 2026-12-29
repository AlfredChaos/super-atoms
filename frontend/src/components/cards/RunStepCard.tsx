import { WrenchIcon } from "lucide-react";
import { cn } from "cn";

import { CardShell } from "@/components/cards/CardShell";
import { asString } from "@/components/cards/helpers";
import type { CardRenderProps } from "@/components/cards/types";
import { agentDisplayName } from "@/lib/agent";
import { formatDuration } from "@/lib/format";
import type { RunStepPayload } from "@/lib/types";

const STEP_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  pending: "等待中",
  working: "执行中",
  running: "执行中",
  done: "完成",
  completed: "完成",
  failed: "失败",
};

export interface RunStepRowProps {
  agentKey?: string | null;
  title: string;
  status: string;
  detail?: string | null;
  durationMs?: number | null;
  stepIndex?: number;
}

/** One run step row (Agent / phase / elapsed / status) used by cards and the chat progress panel. */
export function RunStepRow({ agentKey, title, status, detail, durationMs, stepIndex }: RunStepRowProps) {
  const label = STEP_STATUS_LABELS[status] ?? status;
  const tone =
    status === "done" || status === "completed"
      ? "bg-success-soft text-success"
      : status === "failed"
        ? "bg-destructive/10 text-destructive"
        : status === "working" || status === "running"
          ? "bg-warning-soft text-warning"
          : "bg-secondary text-muted-foreground";
  return (
    <li className="flex items-start gap-2.5 py-1.5" data-testid="run-step" data-step-status={status}>
      <span
        className={cn(
          "mt-1 size-1.5 shrink-0 rounded-full",
          status === "done" || status === "completed"
            ? "bg-success"
            : status === "failed"
              ? "bg-destructive"
              : status === "working" || status === "running"
                ? "ux-breathe-dot bg-warning"
                : "bg-muted-foreground/50",
        )}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
          <span className="font-medium text-foreground">
            {stepIndex !== undefined ? `${stepIndex}. ` : ""}
            {title}
          </span>
          {agentKey && <span className="text-[11px] text-muted-foreground">{agentDisplayName(agentKey)}</span>}
          <span className={cn("rounded-full px-1.5 py-0.5 text-[10px] font-medium", tone)}>{label}</span>
          {durationMs !== undefined && durationMs !== null && (
            <span className="ml-auto text-[11px] tabular-nums text-muted-foreground">
              耗时 {formatDuration(durationMs)}
            </span>
          )}
        </div>
        {detail && (
          <p className="mt-0.5 whitespace-pre-wrap break-words text-[11px] leading-relaxed text-muted-foreground">
            {detail}
          </p>
        )}
      </div>
    </li>
  );
}

/** `run.step` card renderer: a single streamed step (agent / phase / elapsed / status). */
export function RunStepCard({ card, payload, state }: CardRenderProps) {
  const step = payload as RunStepPayload & { duration_ms?: number; elapsed_ms?: number };
  const agentKey = asString(step.agent_key);
  const title = asString(step.title) ?? "执行步骤";
  const status = asString(step.status) ?? "working";
  const detail = asString(step.detail);
  const durationMs =
    typeof step.duration_ms === "number"
      ? step.duration_ms
      : typeof step.elapsed_ms === "number"
        ? step.elapsed_ms
        : null;
  const shellState = status === "failed" ? "cancelled" : status === "done" || status === "completed" ? "completed" : state;
  return (
    <CardShell
      kind="run.step"
      title={`${agentKey ? `${agentDisplayName(agentKey)} · ` : ""}执行进度`}
      icon={<WrenchIcon className="size-3.5" aria-hidden="true" />}
      state={shellState}
      stateLabel={STEP_STATUS_LABELS[status] ?? status}
      createdAt={card.created_at}
    >
      <ul>
        <RunStepRow
          agentKey={agentKey}
          title={title}
          status={status}
          detail={detail}
          durationMs={durationMs}
          stepIndex={typeof step.step_index === "number" ? step.step_index + 1 : undefined}
        />
      </ul>
    </CardShell>
  );
}
