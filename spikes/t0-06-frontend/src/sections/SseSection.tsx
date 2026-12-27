import { SSEPanel } from "@/components/SSEPanel"

export function SseSection() {
  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-xl border bg-card p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">SSE 客户端 + 状态 store</h2>
          <span className="text-xs text-muted-foreground">
            eventsource-parser@4.1.4 · fetch 流 · Zustand@5.1.1 · Last-Event-ID / resync（docs/api/10）
          </span>
        </div>
        <SSEPanel />
        <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
          客户端按 <code>envelope.seq</code> 更新游标并去重（忽略 <code>seq ≤ lastEventId</code>）；断线用固定{" "}
          <code>Last-Event-ID</code> 请求头重连；收到 <code>event: resync</code> 后中止流、重取快照、用快照{" "}
          <code>latest_seq</code> 重连；连续两次 resync 未收到任何事件即停止（禁止空转重连）。store 按项目隔离，
          切换项目重置；检测到 seq 缺口标记 <code>needsResync</code> 不应用乱序事件。
        </p>
      </section>
    </div>
  )
}
