import type { ComponentProps, ReactNode } from "react";
import { cn } from "cn";

export type PillTone = "neutral" | "success" | "warning" | "danger" | "info";

const PILL_TONES: Record<PillTone, string> = {
  neutral: "bg-secondary text-body",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-destructive/10 text-destructive",
  info: "bg-secondary text-foreground",
};

export function Pill({
  tone = "neutral",
  className,
  ...props
}: ComponentProps<"span"> & { tone?: PillTone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium leading-5 whitespace-nowrap",
        PILL_TONES[tone],
        className,
      )}
      {...props}
    />
  );
}

export function Notice({
  tone,
  children,
  ...props
}: ComponentProps<"div"> & { tone: "success" | "error" | "info" }) {
  const toneClass =
    tone === "success"
      ? "border-success/30 bg-success-soft text-success"
      : tone === "error"
        ? "border-destructive/30 bg-destructive/5 text-destructive"
        : "border-border bg-secondary text-body";
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cn("rounded-lg border px-3 py-2 text-xs leading-relaxed", toneClass)}
      {...props}
    >
      {children}
    </div>
  );
}

export function PanelSection({
  title,
  description,
  actions,
  children,
  testId,
  className,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  testId?: string;
  className?: string;
}) {
  return (
    <section
      data-testid={testId}
      className={cn("rounded-xl border border-border bg-card p-4", className)}
    >
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          {description && (
            <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">{description}</p>
          )}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

export const SELECT_CLASS =
  "h-8 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";
