import type { ReactNode } from "react";
import { ChevronDownIcon } from "lucide-react";
import { cn } from "cn";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { CARD_STATE_LABELS, formatTime } from "@/lib/format";

const STATE_TONES: Record<string, string> = {
  pending: "bg-warning-soft text-warning",
  answered: "bg-success-soft text-success",
  completed: "bg-success-soft text-success",
  dismissed: "bg-secondary text-muted-foreground",
  expired: "bg-secondary text-muted-foreground",
  cancelled: "bg-secondary text-muted-foreground",
};

export interface CardShellProps {
  kind: string;
  title: string;
  icon?: ReactNode;
  state: string;
  createdAt?: string;
  stateLabel?: string;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}

/**
 * Shared card chrome (Apricot Paper): no left color stripe, white surface,
 * collapsible header, state badge, live region for streamed payload updates.
 */
export function CardShell({
  kind,
  title,
  icon,
  state,
  createdAt,
  stateLabel,
  defaultOpen = true,
  className,
  children,
}: CardShellProps) {
  const label = stateLabel ?? CARD_STATE_LABELS[state] ?? state;
  const tone = STATE_TONES[state] ?? "bg-secondary text-muted-foreground";

  return (
    <Collapsible
      defaultOpen={defaultOpen}
      data-testid={`card-${kind}`}
      data-card-kind={kind}
      data-card-state={state}
      className={cn(
        "w-full rounded-xl border border-border bg-card text-sm shadow-[0_1px_2px_rgba(42,35,32,0.04)]",
        className,
      )}
    >
      <CollapsibleTrigger className="group flex w-full items-center gap-2 rounded-xl px-3.5 py-2.5 text-left outline-none transition-colors hover:bg-muted/40 focus-visible:ring-3 focus-visible:ring-ring/40">
        {icon && (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-secondary text-foreground">
            {icon}
          </span>
        )}
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground">{title}</span>
        {createdAt && (
          <span className="hidden shrink-0 text-[11px] tabular-nums text-muted-foreground sm:inline">
            {formatTime(createdAt)}
          </span>
        )}
        <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium", tone)}>
          {label}
        </span>
        <ChevronDownIcon
          className="size-3.5 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-180"
          aria-hidden="true"
        />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="min-w-0 space-y-3 border-t border-border px-3.5 py-3" aria-live="polite">
          {children}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}

/** Small inline error block used inside card bodies. */
export function CardError({ message }: { message: string }) {
  return (
    <p role="alert" className="rounded-lg bg-destructive/8 px-2.5 py-2 text-xs leading-relaxed text-destructive">
      {message}
    </p>
  );
}
