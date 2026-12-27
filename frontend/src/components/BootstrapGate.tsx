import { useEffect, useState, type ReactNode } from "react";

import { LoadingState } from "@/components/states";
import { bootstrapSession } from "@/lib/session";
import ProviderErrorPage from "@/pages/ProviderErrorPage";

const envEnabled = import.meta.env.VITE_BOOTSTRAP === "1";

interface BootstrapGateProps {
  children: ReactNode;
  /**
   * Opt-in via `VITE_BOOTSTRAP=1` (or the prop). Off by default for the static
   * S0 scaffold/preview so it does not hit `/api` without a backend; S1-07 /
   * deployment enables it once the API is running.
   */
  enabled?: boolean;
}

/**
 * Placeholder bootstrap flow: calls `POST /api/session/bootstrap` once on start
 * and renders the 503 provider error skeleton when the server reports
 * `provider_not_configured` (or any bootstrap failure).
 */
export function BootstrapGate({ children, enabled = envEnabled }: BootstrapGateProps) {
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<"loading" | "ready" | "error">(
    enabled ? "loading" : "ready",
  );
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    bootstrapSession()
      .then(() => {
        if (!cancelled) setStatus("ready");
      })
      .catch((cause: unknown) => {
        if (cancelled) return;
        setError(cause);
        setStatus("error");
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, attempt]);

  if (!enabled || status === "ready") return <>{children}</>;

  if (status === "loading") {
    return (
      <div className="flex h-dvh items-center justify-center bg-background">
        <LoadingState label="正在准备工作区…" />
      </div>
    );
  }

  return (
    <ProviderErrorPage
      error={error}
      onRetry={() => {
        setStatus("loading");
        setError(null);
        setAttempt((value) => value + 1);
      }}
    />
  );
}
