import { useEffect, useMemo, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { useProjectEvents } from "@/lib/sse-store"
import { SseClient } from "@/lib/sse"
import { createMockSseFetch, type RecordedSseRequest } from "@/lib/mock-sse"
import {
  createDemoSseScript,
  DEMO_PROJECT_ID,
  DEMO_SSE_SNAPSHOT,
  DEMO_SSE_SNAPSHOT_AFTER_RESYNC,
} from "@/lib/sse-demo"

const CONNECTION_LABEL: Record<string, string> = {
  idle: "未连接",
  connecting: "连接中",
  open: "已连接",
  reconnecting: "重连中",
  resyncing: "重同步",
  closed: "已关闭",
}

export function SSEPanel() {
  const state = useProjectEvents()
  const [requests, setRequests] = useState<RecordedSseRequest[]>([])
  const [errors, setErrors] = useState<string[]>([])
  const clientRef = useRef<SseClient | null>(null)
  const snapshotTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const reset = () => {
    clientRef.current?.stop()
    clientRef.current = null
    clearTimeout(snapshotTimerRef.current)
    state.resetForProject(DEMO_PROJECT_ID)
    state.applySnapshot(DEMO_SSE_SNAPSHOT)
    setRequests([])
    setErrors([])
  }

  useEffect(() => {
    reset()
    return () => {
      clientRef.current?.stop()
      clearTimeout(snapshotTimerRef.current)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const start = () => {
    if (clientRef.current) return
    reset()
    const transport = createMockSseFetch(createDemoSseScript())
    setRequests([])
    setErrors([])

    const client = new SseClient({
      url: `/api/projects/${DEMO_PROJECT_ID}/events`,
      projectId: DEMO_PROJECT_ID,
      initialLastEventId: DEMO_SSE_SNAPSHOT.lastSeq,
      fetchImpl: transport.fetchImpl,
      retry: { initialDelayMs: 350, maxDelayMs: 1200, maxAttempts: 4 },
      onStateChange: (status) => {
        useProjectEvents.getState().setConnection(status)
        setRequests([...transport.requests])
      },
      onHello: (hello) => {
        useProjectEvents.getState().applyHello(hello)
      },
      onEvent: (event) => {
        const result = useProjectEvents.getState().applyEvent(event)
        if (result.status === "gap") {
          setErrors((current) => [
            ...current,
            `seq 缺口：期望 ${result.expected}，收到 ${result.seq} → 需要快照重同步`,
          ])
        }
        setRequests([...transport.requests])
      },
      onResync: (payload) => {
        useProjectEvents.getState().requestResync(payload)
        console.info("[T0-06 SSE] resync received:", payload)
        setRequests([...transport.requests])
        return new Promise<number>((resolve) => {
          snapshotTimerRef.current = setTimeout(() => {
            // Simulates re-fetching project/messages/cards/canvas snapshots.
            useProjectEvents.getState().applySnapshot(DEMO_SSE_SNAPSHOT_AFTER_RESYNC)
            resolve(DEMO_SSE_SNAPSHOT_AFTER_RESYNC.lastSeq)
          }, 500)
        })
      },
      onError: (error) => {
        const message = error instanceof Error ? error.message : String(error)
        // Clean EOF is expected between scripted connections; it triggers a Last-Event-ID reconnect.
        if (message === "SSE stream ended") return
        setErrors((current) => [...current.slice(-4), message])
      },
    })
    clientRef.current = client
    void client.start().finally(() => {
      setRequests([...transport.requests])
    })
  }

  const stop = () => {
    clientRef.current?.stop()
    clientRef.current = null
    clearTimeout(snapshotTimerRef.current)
  }

  const messages = useMemo(() => Object.values(state.messages), [state.messages])
  const cards = useMemo(() => Object.values(state.cards), [state.cards])

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={start}>
          开始 SSE 演示
        </Button>
        <Button size="sm" variant="outline" onClick={stop}>
          停止
        </Button>
        <Button size="sm" variant="ghost" onClick={reset}>
          重置
        </Button>
        <Badge variant="outline" data-testid="sse-connection">
          {CONNECTION_LABEL[state.connection] ?? state.connection}
        </Badge>
        <span className="text-xs text-muted-foreground">
          脚本：连接→事件 41/42→断线；带 Last-Event-ID: 42 重连→事件 43→resync；重取快照到 60→重连→61/62
        </span>
      </div>

      <div className="grid gap-3 md:grid-cols-4">
        <Metric label="lastSeq" value={String(state.lastSeq)} />
        <Metric label="appliedCount" value={String(state.appliedCount)} />
        <Metric label="resyncCount" value={String(state.resyncCount)} />
        <Metric label="needsResync" value={state.needsResync ? "true" : "false"} />
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-xl border bg-card p-3">
          <div className="mb-2 text-xs font-medium text-muted-foreground">服务端请求（证明 Last-Event-ID）</div>
          <div className="flex flex-col gap-1.5 font-mono text-[11px]">
            {requests.length === 0 && <span className="text-muted-foreground">尚未发起请求</span>}
            {requests.map((req, index) => (
              <div key={index} className="flex items-center justify-between gap-2 rounded-md bg-muted/50 px-2 py-1">
                <span>#{index + 1} {req.url}</span>
                <Badge variant={req.headers["last-event-id"] ? "secondary" : "outline"}>
                  Last-Event-ID: {req.headers["last-event-id"] ?? "（无）"}
                </Badge>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border bg-card p-3">
          <div className="mb-2 text-xs font-medium text-muted-foreground">SSE 状态 store（Zustand）</div>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
            <dt className="text-muted-foreground">消息</dt>
            <dd className="truncate" data-testid="sse-messages">
              {messages.map((m) => `${m.id}:${m.status}`).join(", ") || "—"}
            </dd>
            <dt className="text-muted-foreground">卡片</dt>
            <dd>{cards.map((c) => `${c.kind}:${c.state}`).join(", ") || "—"}</dd>
            <dt className="text-muted-foreground">Bot 头像状态</dt>
            <dd data-testid="sse-bots">
              {Object.entries(state.bots)
                .map(([key, value]) => `${key}:${value}`)
                .join(", ") || "—"}
            </dd>
            <dt className="text-muted-foreground">画布 revision</dt>
            <dd>
              {state.canvas.revision}
              {state.canvas.pendingReload ? "（待重取）" : ""}
            </dd>
            <dt className="text-muted-foreground">最后事件</dt>
            <dd>{state.lastEventType ? `${state.lastEventType} @ ${state.lastEventAt}` : "—"}</dd>
          </dl>
          {errors.length > 0 && (
            <div className="mt-2 rounded-md bg-destructive/10 px-2 py-1.5 text-[11px] text-destructive">
              {errors.map((error, index) => (
                <div key={index}>{error}</div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border bg-card p-3">
        <div className="mb-2 text-xs font-medium text-muted-foreground">已应用事件（新→旧，最多 50）</div>
        <div className="flex max-h-44 flex-col gap-1 overflow-auto font-mono text-[11px]">
          {state.log.length === 0 && <span className="text-muted-foreground">暂无事件</span>}
          {state.log.map((entry) => (
            <div key={entry.seq} className="flex items-center gap-2">
              <span className="w-8 text-right tabular-nums text-muted-foreground">{entry.seq}</span>
              <span className="font-medium">{entry.type}</span>
              <span className="text-muted-foreground">{entry.at}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border bg-card px-3 py-2">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="font-mono text-lg font-medium tabular-nums">{value}</div>
    </div>
  )
}
