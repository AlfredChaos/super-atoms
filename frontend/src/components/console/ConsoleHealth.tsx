import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState } from "@/components/states";
import { describeError } from "@/lib/error-text";
import { useHealthReady } from "@/lib/console-queries";
import { useSession } from "@/lib/queries";
import { Pill, type PillTone } from "@/components/status-ui";

const READY_CHECK_LABELS: Record<string, string> = {
  database: "数据库",
  migrations: "迁移",
  system_provider: "系统默认 Provider",
  asset_store: "资产存储",
};

const READY_CHECK_TONES: Record<string, PillTone> = {
  ok: "success",
  pending: "warning",
  missing: "warning",
  error: "danger",
  unknown: "warning",
};

/** Minimal health/system panel from `/health/ready` + session summary (no secrets). */
export function ConsoleHealth() {
  const health = useHealthReady();
  const session = useSession().data;
  const data = health.data;
  const ready = data?.status === "ready";

  return (
    <section
      data-testid="console-health"
      aria-label="系统健康"
      className="rounded-xl border border-border bg-card p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold tracking-tight">系统健康</h2>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            来自 /health/ready 与会话摘要；只展示探针状态，不包含任何密钥或连接串。
          </p>
        </div>
        <Button
          size="xs"
          variant="outline"
          onClick={() => void health.refetch()}
          disabled={health.isFetching}
        >
          {health.isFetching ? "刷新中…" : "刷新健康"}
        </Button>
      </div>

      {health.isLoading ? (
        <LoadingState label="正在检查健康状态…" className="min-h-16" />
      ) : health.error ? (
        <ErrorState
          className="mt-3"
          title="健康检查失败"
          message={describeError(health.error)}
          onRetry={() => void health.refetch()}
        />
      ) : data ? (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Pill
              data-testid="health-status"
              tone={ready ? "success" : "danger"}
            >
              {ready ? "就绪（ready）" : "未就绪（not_ready）"}
            </Pill>
            {data.error && (
              <span className="text-destructive">
                {data.error.code}：{data.error.message}
              </span>
            )}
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
                <dd className="mt-1 flex items-center gap-2 text-xs">
                  <Pill tone={READY_CHECK_TONES[value] ?? "neutral"}>{value}</Pill>
                  <span className="font-mono text-[10px] text-muted-foreground">{key}</span>
                </dd>
              </div>
            ))}
          </dl>
          {data.system_default && (
            <p className="text-xs text-body" data-testid="health-system-default">
              系统默认模型：{data.system_default.adapter} · {data.system_default.default_model}
              <span className="ml-1 font-mono text-[10px] text-muted-foreground">
                ({data.system_default.provider_id})
              </span>
            </p>
          )}
        </div>
      ) : null}

      {session && (
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-border pt-2 text-[11px] text-muted-foreground">
          <span>会话系统 Provider：{session.system_provider_ok ? "可用" : "不可用"}</span>
          <span>
            配额/预算：
            {session.limits.quota_enforcement === "enforced"
              ? "已执行（enforced）"
              : session.limits.quota_enforcement === "placeholder"
                ? "未执行（placeholder 占位）"
                : session.limits.quota_enforcement}
          </span>
          <span>AIGC：{session.features.aigc}</span>
          <span>
            消息上限 {session.limits.message_chars} 字符 · 队列 {session.limits.conversation_queue}
          </span>
        </div>
      )}
    </section>
  );
}
