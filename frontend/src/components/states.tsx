import type { ReactNode } from "react";
import { AlertCircleIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "cn";

/** Loading / empty / error building blocks shared by routes and tabs. */

export function RouteLoading({ label = "加载中…", className }: { label?: string; className?: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "ux-delayed-enter flex min-h-40 w-full flex-1 items-center justify-center gap-3 p-6 text-sm text-muted-foreground",
        className,
      )}
    >
      <Spinner />
      <span>{label}</span>
    </div>
  );
}

/** Warm paper placeholder block; the sheen only runs when motion is allowed. */
export function Skeleton({ className }: { className?: string }) {
  return <span aria-hidden="true" className={cn("ux-skeleton block", className)} />;
}

/**
 * Loading placeholder for list/grid pages: reserves the real row geometry so
 * the page does not jump when data arrives (CLS), with a quiet paper sheen.
 */
export function ListSkeleton({
  rows = 3,
  columns = 1,
  label = "加载中…",
  className,
}: {
  rows?: number;
  columns?: 1 | 2;
  label?: string;
  className?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      data-testid="list-skeleton"
      className={cn("ux-delayed-enter flex w-full flex-col gap-2.5", className)}
    >
      <span className="sr-only">{label}</span>
      <div
        aria-hidden="true"
        className={cn(
          "flex flex-col gap-2.5",
          columns === 2 && "md:grid md:grid-cols-2 md:gap-3",
        )}
      >
        {Array.from({ length: rows }).map((_, index) => (
          <div
            key={index}
            className="flex items-center gap-3 rounded-[16px] border border-[#EDE4DA] bg-card px-4 py-3.5 shadow-[0_4px_14px_rgba(104,62,38,0.035)]"
          >
            <Skeleton className="size-8 shrink-0 rounded-full" />
            <div className="min-w-0 flex-1 space-y-2">
              <Skeleton
                className={cn(
                  "h-3 rounded-full",
                  index % 3 === 0 ? "w-[44%]" : index % 3 === 1 ? "w-[32%]" : "w-[52%]",
                )}
              />
              <Skeleton
                className={cn("h-2.5 rounded-full", index % 2 === 0 ? "w-[74%]" : "w-[56%]")}
              />
            </div>
            <Skeleton className="hidden h-5 w-16 shrink-0 rounded-full sm:block" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Home route loading: mirrors the hero heading + composer geometry instead of a lone spinner. */
export function HomeSkeleton({ label = "加载中…" }: { label?: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      data-testid="home-skeleton"
      className="ux-delayed-enter flex h-full w-full items-center justify-center px-4 py-8 sm:px-6 sm:py-10"
    >
      <span className="sr-only">{label}</span>
      <div aria-hidden="true" className="w-full max-w-[760px]">
        <Skeleton className="mx-auto h-2.5 w-40 rounded-full" />
        <Skeleton className="mx-auto mt-4 h-8 w-[min(100%,420px)] rounded-[10px]" />
        <Skeleton className="mx-auto mt-3 h-4 w-[min(100%,320px)] rounded-full" />
        <div className="mt-[26px] rounded-[22px] border border-[#EDE4DA] bg-card p-[17px_16px_12px_19px] shadow-[0_16px_40px_rgba(104,62,38,0.07)]">
          <div className="space-y-2.5">
            <Skeleton className="h-3.5 w-[62%] rounded-full" />
            <Skeleton className="h-3.5 w-[38%] rounded-full" />
          </div>
          <div className="mt-6 flex items-center justify-between">
            <Skeleton className="size-[29px] rounded-full" />
            <Skeleton className="size-[31px] rounded-full" />
          </div>
        </div>
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <Skeleton className="h-7 w-28 rounded-full" />
          <Skeleton className="h-7 w-36 rounded-full" />
          <Skeleton className="h-7 w-32 rounded-full" />
        </div>
      </div>
    </div>
  );
}

/** Chat timeline loading: two bot rows and a user bubble, plus the status caption. */
export function ChatThreadSkeleton({
  label = "正在加载消息…",
  className,
}: {
  label?: string;
  className?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      data-testid="chat-skeleton"
      className={cn("ux-delayed-enter flex w-full flex-col gap-4 py-2", className)}
    >
      <div aria-hidden="true" className="flex flex-col gap-4">
        <div className="flex items-start gap-2.5">
          <Skeleton className="size-[30px] shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2 pt-1">
            <Skeleton className="h-2.5 w-24 rounded-full" />
            <Skeleton className="h-3 w-[78%] rounded-full" />
            <Skeleton className="h-3 w-[54%] rounded-full" />
          </div>
        </div>
        <div className="flex justify-end">
          <Skeleton className="h-11 w-[min(100%,360px)] rounded-[18px]" />
        </div>
        <div className="flex items-start gap-2.5">
          <Skeleton className="size-[30px] shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2 pt-1">
            <Skeleton className="h-2.5 w-20 rounded-full" />
            <Skeleton className="h-3 w-[66%] rounded-full" />
            <Skeleton className="h-3 w-[42%] rounded-full" />
          </div>
        </div>
      </div>
      <p className="text-center text-[11px] text-muted-foreground">{label}</p>
    </div>
  );
}

export function LoadingState({ label = "加载中…", className }: { label?: string; className?: string }) {
  return <RouteLoading label={label} className={className} />;
}

export function EmptyState({
  title,
  description,
  icon,
  action,
  className,
}: {
  title: string;
  description?: string;
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <Empty className={cn("ux-panel-enter border border-dashed", className)}>
      <EmptyHeader>
        {icon && <EmptyMedia variant="icon">{icon}</EmptyMedia>}
        <EmptyTitle>{title}</EmptyTitle>
        {description && <EmptyDescription>{description}</EmptyDescription>}
      </EmptyHeader>
      {action && <div className="flex items-center gap-2">{action}</div>}
    </Empty>
  );
}

export function ErrorState({
  title = "出错了",
  message,
  onRetry,
  retryLabel = "重试",
  className,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "flex flex-col items-start gap-3 rounded-xl border border-destructive/25 bg-destructive/5 p-4 text-sm",
        className,
      )}
    >
      <div className="flex items-start gap-2">
        <AlertCircleIcon className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-medium text-foreground">{title}</p>
          <p className="text-muted-foreground">{message}</p>
        </div>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          {retryLabel}
        </Button>
      )}
    </div>
  );
}
