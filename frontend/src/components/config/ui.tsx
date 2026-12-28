import type { ReactNode } from "react";
import { AlertCircleIcon, CheckCircle2Icon, InfoIcon } from "lucide-react";
import { cn } from "cn";

import { ApiError } from "@/lib/api";
import { describeError, errorCode } from "@/lib/error-text";

/** Shared banners and card shell for the W2-F3 configuration pages. */

export function ErrorBanner({
  error,
  title = "操作失败",
  className,
  testId,
}: {
  error: unknown;
  title?: string;
  className?: string;
  testId?: string;
}) {
  const code = errorCode(error);
  const status = error instanceof ApiError ? error.status : null;
  return (
    <div
      role="alert"
      data-testid={testId}
      className={cn(
        "flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive",
        className,
      )}
    >
      <AlertCircleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0 space-y-0.5">
        <p className="font-medium">{title}</p>
        <p className="text-destructive/90">{describeError(error)}</p>
        {(code || status) && (
          <p className="font-mono text-[10px] text-destructive/70">
            {status ? `HTTP ${status}` : null}
            {status && code ? " · " : null}
            {code}
          </p>
        )}
      </div>
    </div>
  );
}

export function ErrorNote({
  message,
  code,
  className,
  testId,
}: {
  message: string;
  code?: string | null;
  className?: string;
  testId?: string;
}) {
  return (
    <div
      role="alert"
      data-testid={testId}
      className={cn(
        "flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive",
        className,
      )}
    >
      <AlertCircleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0 space-y-0.5">
        <p className="text-destructive/90">{message}</p>
        {code && <p className="font-mono text-[10px] text-destructive/70">{code}</p>}
      </div>
    </div>
  );
}

export function SuccessBanner({
  message,
  className,
  testId = "config-success",
}: {
  message: ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    <div
      role="status"
      data-testid={testId}
      className={cn(
        "flex items-start gap-2 rounded-lg border border-emerald-600/25 bg-emerald-50 px-3 py-2 text-xs text-emerald-800",
        className,
      )}
    >
      <CheckCircle2Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0">{message}</div>
    </div>
  );
}

export function InfoBanner({
  children,
  className,
  tone = "info",
  testId,
}: {
  children: ReactNode;
  className?: string;
  tone?: "info" | "warning";
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      className={cn(
        "flex items-start gap-2 rounded-lg border px-3 py-2 text-xs",
        tone === "warning"
          ? "border-amber-600/25 bg-amber-50 text-amber-900"
          : "border-border bg-secondary/60 text-body",
        className,
      )}
    >
      {tone === "warning" ? (
        <AlertCircleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      ) : (
        <InfoIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      )}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export function ConfigCard({
  title,
  description,
  actions,
  children,
  className,
  testId,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    <section data-testid={testId} className={cn("rounded-xl border border-border bg-card p-4", className)}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight text-foreground">{title}</h2>
          {description && <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

