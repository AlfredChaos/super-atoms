import { useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangleIcon, RefreshCwIcon } from "lucide-react";

import { BrandMark } from "@/components/BrandMark";
import { Skeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { qk } from "@/lib/query-keys";
import { bootstrapSession, getSession } from "@/lib/session";
import ProviderErrorPage from "@/pages/ProviderErrorPage";

const rawFlag = import.meta.env.VITE_BOOTSTRAP as string | undefined;
const envEnabled = rawFlag !== "0" && rawFlag !== "false";

interface BootstrapGateProps {
  children: ReactNode;
  /**
   * Enabled by default (S1-07): runs `POST /api/session/bootstrap` then
   * `GET /api/session`, caches the session and renders the 503
   * `provider_not_configured` page on a missing system provider.
   * Set `VITE_BOOTSTRAP=0` (or pass `enabled={false}`) for a static S0/storybook
   * preview without a backend.
   */
  enabled?: boolean;
}

function BootstrapErrorPage({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const apiError = error instanceof ApiError ? error : null;
  const status = apiError?.status ?? 0;
  const code = apiError?.code ?? "bootstrap_failed";
  const isUnauthenticated = status === 401;
  const title = isUnauthenticated ? "会话未建立" : "无法启动工作区";
  const message = isUnauthenticated
    ? "匿名 Owner 会话 Cookie 未生效（401）。请检查浏览器是否允许 Cookie，然后重试。"
    : (apiError?.message ?? "启动请求失败，请检查网络连接后重试。");

  return (
    <div
      className="flex min-h-dvh items-center justify-center bg-background px-6 py-10"
      data-testid="bootstrap-error-page"
    >
      <div className="w-full max-w-md space-y-5 rounded-2xl border bg-card p-6 shadow-sm">
        <div className="flex size-10 items-center justify-center rounded-xl bg-destructive/10 text-destructive">
          <AlertTriangleIcon className="size-5" aria-hidden="true" />
        </div>
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">{status === 0 ? "网络错误" : status}</Badge>
            <Badge variant="secondary">{code}</Badge>
          </div>
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          <p className="text-sm leading-relaxed text-body">{message}</p>
          {apiError?.requestId && (
            <p className="text-[11px] text-muted-foreground">请求 ID：{apiError.requestId}</p>
          )}
        </div>
        <Button onClick={onRetry} className="gap-2">
          <RefreshCwIcon className="size-4" aria-hidden="true" />
          重试
        </Button>
      </div>
    </div>
  );
}

/**
 * Startup gate: `POST /api/session/bootstrap` (sets the HttpOnly `sa_owner`
 * cookie) followed by `GET /api/session` (caches the session for limits and
 * default project). See docs/api/01-auth-session.md §2.
 */
export function BootstrapGate({ children, enabled = envEnabled }: BootstrapGateProps) {
  const queryClient = useQueryClient();
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<"loading" | "ready" | "error">(
    enabled ? "loading" : "ready",
  );
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    (async () => {
      setStatus("loading");
      setError(null);
      try {
        await bootstrapSession();
        const session = await getSession();
        if (cancelled) return;
        queryClient.setQueryData(qk.session, session);
        setStatus("ready");
      } catch (cause) {
        if (cancelled) return;
        setError(cause);
        setStatus("error");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [enabled, attempt, queryClient]);

  if (!enabled || status === "ready") return <>{children}</>;

  if (status === "loading") {
    return (
      <div
        role="status"
        aria-live="polite"
        aria-busy="true"
        data-testid="bootstrap-loading"
        className="ux-delayed-enter flex h-dvh flex-col items-center justify-center gap-5 bg-background px-6"
      >
        <div className="flex items-center gap-2" aria-hidden="true">
          <BrandMark className="size-6 text-primary" />
          <span className="text-[17px] font-extrabold leading-none tracking-[-0.02em] text-foreground">
            Super <span className="text-primary">Atoms</span>
          </span>
        </div>
        <div aria-hidden="true" className="w-full max-w-[420px] space-y-2.5">
          <Skeleton className="mx-auto h-3 w-40 rounded-full" />
          <Skeleton className="h-16 w-full rounded-[18px]" />
          <Skeleton className="mx-auto h-2.5 w-56 rounded-full" />
        </div>
        <span className="sr-only">正在准备工作区…</span>
      </div>
    );
  }

  const retry = () => {
    setStatus("loading");
    setError(null);
    setAttempt((value) => value + 1);
  };

  const providerMissing =
    error instanceof ApiError && (error.code === "provider_not_configured" || error.status === 503);
  if (providerMissing) return <ProviderErrorPage error={error} onRetry={retry} />;
  return <BootstrapErrorPage error={error} onRetry={retry} />;
}
