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
  kicker?: string;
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
  kicker,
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
  const isVersionCard = kind === "preview";
  const isNeedCard =
    kind === "approval" || kind === "question" || kind === "connector_auth";
  const isPrototypeCard = isVersionCard || isNeedCard;

  return (
    <Collapsible
      defaultOpen={defaultOpen}
      data-testid={`card-${kind}`}
      data-card-kind={kind}
      data-card-state={state}
      className={cn(
        "ux-ring w-full border border-[#EDE4DA] bg-card text-sm shadow-[0_10px_28px_rgba(104,62,38,0.07)]",
        isPrototypeCard ? "rounded-[20px]" : "rounded-[16px]",
        className,
      )}
    >
      <CollapsibleTrigger
        className={cn(
          "group flex w-full items-start gap-2 text-left outline-none transition-colors hover:bg-muted/40 focus-visible:ring-3 focus-visible:ring-ring/40",
          isPrototypeCard ? "rounded-t-[20px] px-[18px] pb-2 pt-4" : "rounded-[16px] px-3.5 py-2.5",
        )}
      >
        {icon && !isPrototypeCard && (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-[#F2EBE3] text-[#6F5D4D]">
            {icon}
          </span>
        )}
        <span className="min-w-0 flex-1">
          {kicker && (
            <span className="mb-1 block font-mono text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
              {kicker}
            </span>
          )}
          <span
            className={cn(
              "block break-words text-foreground",
              isVersionCard
                ? "font-heading text-[18px] font-extrabold leading-tight tracking-[-0.015em]"
                : isNeedCard
                  ? "font-heading text-[16px] font-extrabold leading-tight tracking-[-0.015em]"
                  : "truncate text-[13px] font-semibold",
            )}
          >
            {title}
          </span>
        </span>
        {createdAt && !isPrototypeCard && (
          <span className="mt-0.5 hidden shrink-0 text-[10px] tabular-nums text-muted-foreground sm:inline">
            {formatTime(createdAt)}
          </span>
        )}
        {(!isPrototypeCard || state !== "pending") && (
          <span className={cn("mt-0.5 shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-medium", tone)}>
            {label}
          </span>
        )}
        <ChevronDownIcon
          className="mt-1 size-3.5 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-180"
          aria-hidden="true"
        />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div
          className={cn(
            "ux-collapse-enter min-w-0 space-y-3",
            isPrototypeCard
              ? "px-[18px] pb-[14px] pt-1"
              : "border-t border-[#EDE4DA] px-3.5 py-3",
          )}
          aria-live="polite"
        >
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
