import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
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

/**
 * Inline status toast with a quiet exit. Success/info messages fade out after
 * 3.5s (hover/focus pauses the timer); errors stay until the next action.
 */
export function StatusToast({
  tone,
  children,
  autoDismissMs = 3500,
  onDismiss,
  className,
  onMouseEnter,
  onMouseLeave,
  onFocus,
  onBlur,
  ...props
}: ComponentProps<"div"> & {
  tone: "success" | "error" | "info";
  autoDismissMs?: number;
  onDismiss?: () => void;
}) {
  const [exiting, setExiting] = useState(false);
  const onDismissRef = useRef(onDismiss);
  const timerRef = useRef<number | null>(null);
  const remainingRef = useRef(autoDismissMs);
  const startedAtRef = useRef(0);
  const exitingRef = useRef(false);
  const dismissible = tone !== "error" && autoDismissMs > 0 && onDismiss !== undefined;

  useEffect(() => {
    onDismissRef.current = onDismiss;
  });

  const clearTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  const armTimer = (delay: number) => {
    clearTimer();
    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(() => {
      exitingRef.current = true;
      setExiting(true);
      timerRef.current = window.setTimeout(() => onDismissRef.current?.(), 120);
    }, Math.max(0, delay));
  };

  useEffect(() => {
    if (!dismissible) return;
    remainingRef.current = autoDismissMs;
    armTimer(autoDismissMs);
    return clearTimer;
    // onDismiss is read through a ref so parent re-renders never restart the countdown.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dismissible, autoDismissMs]);

  const pauseTimer = () => {
    if (!dismissible || exitingRef.current || timerRef.current === null) return;
    clearTimer();
    remainingRef.current = Math.max(0, remainingRef.current - (Date.now() - startedAtRef.current));
  };

  const resumeTimer = () => {
    if (!dismissible || exitingRef.current || timerRef.current !== null) return;
    armTimer(remainingRef.current);
  };

  const toneClass =
    tone === "error"
      ? "border-destructive/25 bg-destructive/8 text-destructive"
      : tone === "success"
        ? "border-success/25 bg-success-soft text-success"
        : "border-border bg-secondary text-body";

  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-live={tone === "error" ? "assertive" : "polite"}
      className={cn(
        "rounded-lg border text-xs leading-relaxed",
        toneClass,
        exiting ? "ux-toast-exit" : "ux-toast",
        className,
      )}
      onMouseEnter={(event) => {
        pauseTimer();
        onMouseEnter?.(event);
      }}
      onMouseLeave={(event) => {
        resumeTimer();
        onMouseLeave?.(event);
      }}
      onFocus={(event) => {
        pauseTimer();
        onFocus?.(event);
      }}
      onBlur={(event) => {
        resumeTimer();
        onBlur?.(event);
      }}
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

