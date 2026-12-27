import { AlertTriangleIcon, RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { ApiError } from "@/lib/api";

/**
 * Skeleton for the 503 `provider_not_configured` bootstrap failure
 * (docs/api/01-auth-session.md §2). Ops/deployment issue, not a user error.
 */
export default function ProviderErrorPage({
  error,
  onRetry,
}: {
  error?: unknown;
  onRetry?: () => void;
}) {
  const apiError = error instanceof ApiError ? error : null;
  const code = apiError?.code ?? "provider_not_configured";
  const status = apiError?.status ? apiError.status : 503;
  const message =
    apiError?.message ?? "系统默认 Provider 尚未配置或已停用，工作区暂时不可用。";

  return (
    <div
      className="flex min-h-dvh items-center justify-center bg-background px-6 py-10"
      data-testid="provider-error-page"
    >
      <div className="w-full max-w-md space-y-5 rounded-2xl border bg-card p-6 shadow-sm">
        <div className="flex size-10 items-center justify-center rounded-xl bg-warning-soft text-warning">
          <AlertTriangleIcon className="size-5" aria-hidden="true" />
        </div>
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">{status}</Badge>
            <Badge variant="secondary">{code}</Badge>
          </div>
          <h1 className="text-xl font-semibold tracking-tight">系统 Provider 尚未配置</h1>
          <p className="text-sm leading-relaxed text-body">{message}</p>
        </div>
        <div className="rounded-lg border border-dashed bg-background p-3 text-xs leading-relaxed text-muted-foreground">
          这是部署/运维问题：请在服务端配置系统默认 LLM Provider（<code>provider_configs</code>{" "}
          的 system default 与对应 Secret）后重试。不会创建可用的匿名工作区。
        </div>
        {onRetry && (
          <Button onClick={onRetry} className="gap-2">
            <RefreshCwIcon className="size-4" aria-hidden="true" />
            重试
          </Button>
        )}
      </div>
    </div>
  );
}
