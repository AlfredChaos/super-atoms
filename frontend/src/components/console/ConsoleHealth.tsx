import { useState } from "react";
import { ChevronDownIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState } from "@/components/states";
import { describeError } from "@/lib/error-text";
import { useHealthReady } from "@/lib/console-queries";
import { useSession } from "@/lib/queries";
import { Pill, type PillTone } from "@/components/status-ui";

const READY_CHECK_LABELS: Record<string, string> = {
  database: "数据库",
  migrations: "迁移",
  system_provider: "系统模型服务",
  asset_store: "资产存储",
};

const READY_CHECK_VALUE_LABELS: Record<string, string> = {
  ok: "正常",
  pending: "待处理",
  missing: "未配置",
  error: "异常",
  unknown: "未知",
};

const READY_CHECK_TONES: Record<string, PillTone> = {
  ok: "success",
  pending: "warning",
  missing: "warning",
  error: "danger",
  unknown: "warning",
};

/** Compact system status row from `/health/ready` + session summary (no secrets). */
export function ConsoleHealth() {
  const health = useHealthReady();
  const session = useSession().data;
  const [expanded, setExpanded] = useState(false);
  const data = health.data;
  const ready = data?.status === "ready";
  const statusLabel = health.isLoading && !data ? "检查中" : ready ? "系统正常" : "系统未就绪";
  const statusTone: PillTone = health.isLoading && !data ? "neutral" : ready ? "success" : "danger";

  return (
    <section
      data-testid="console-health"
      aria-label="系统状态"
      className="rounded-xl border border-border bg-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Pill data-testid="health-status" tone={statusTone}>
            {statusLabel}
          </Pill>
          {data?.system_default && (
            <span data-testid="health-system-default" className="text-body">
              模型：{data.system_default.default_model}
            </span>
          )}
        </div>
        <button
          type="button"
          data-testid="health-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
          className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs text-body transition-colors hover:bg-muted hover:text-foreground"
        >
          {expanded ? "收起" : "查看"}
          <ChevronDownIcon
            className={`size-3.5 transition-transform ${expanded ? "rotate-180" : ""}`}
            aria-hidden="true"
          />
        </button>
      </div>

      {expanded && (
        <div className="space-y-3 border-t border-border px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-medium text-foreground">探针详情</h2>
            <Button
              size="xs"
              variant="outline"
              loading={health.isFetching}
              onClick={() => void health.refetch()}
              disabled={health.isFetching}
            >
              {health.isFetching ? "刷新中…" : "刷新"}
            </Button>
          </div>

          {health.isLoading ? (
            <LoadingState label="正在检查…" className="min-h-12" />
          ) : health.error ? (
            <ErrorState
              title="健康检查失败"
              message={describeError(health.error)}
              onRetry={() => void health.refetch()}
            />
          ) : data ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <Pill tone={ready ? "success" : "danger"}>
                  {ready ? "就绪" : "未就绪"}
                </Pill>
                {data.error && <span className="text-destructive">{data.error.message}</span>}
              </div>
              <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {Object.entries(data.checks ?? {}).map(([key, value]) => (
                  <div
                    key={key}
                    data-testid={`health-check-${key}`}
                    className="rounded-lg border border-border bg-background/60 px-3 py-2"
                  >
                    <dt className="text-[11px] text-muted-foreground">
                      {READY_CHECK_LABELS[key] ?? key}
                    </dt>
                    <dd className="mt-1 text-xs">
                      <Pill tone={READY_CHECK_TONES[value] ?? "neutral"}>
                        {READY_CHECK_VALUE_LABELS[value] ?? value}
                      </Pill>
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          ) : null}

          {session && (
            <details
              data-testid="system-status-advanced"
              className="rounded-lg border border-border bg-background/60 px-3 py-2 text-xs"
            >
              <summary className="cursor-pointer select-none font-medium text-body">
                系统状态（高级）
              </summary>
              <dl className="mt-2 grid gap-1.5 text-muted-foreground sm:grid-cols-2">
                <div>
                  <dt className="inline">会话模型服务：</dt>
                  <dd className="inline text-body">
                    {session.system_provider_ok ? "正常" : "异常"}
                  </dd>
                </div>
                <div>
                  <dt className="inline">配额与预算：</dt>
                  <dd className="inline text-body">
                    {session.limits.quota_enforcement === "enforced"
                      ? "已启用"
                      : session.limits.quota_enforcement === "placeholder"
                        ? "暂未启用"
                        : session.limits.quota_enforcement}
                  </dd>
                </div>
                <div>
                  <dt className="inline">AIGC：</dt>
                  <dd className="inline text-body">
                    {session.features.aigc === "mock" ? "模拟" : session.features.aigc}
                  </dd>
                </div>
                <div>
                  <dt className="inline">消息上限：</dt>
                  <dd className="inline text-body">
                    {session.limits.message_chars.toLocaleString("en-US")} 字符
                  </dd>
                </div>
                <div>
                  <dt className="inline">对话队列：</dt>
                  <dd className="inline text-body">{session.limits.conversation_queue}</dd>
                </div>
              </dl>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
