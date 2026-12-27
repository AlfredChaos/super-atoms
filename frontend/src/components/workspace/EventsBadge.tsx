import { useProjectEvents } from "@/lib/sse-store";
import type { SseStatus } from "@/lib/sse";

const CONNECTION_LABELS: Record<SseStatus, string> = {
  idle: "未连接",
  connecting: "连接中",
  open: "实时",
  reconnecting: "重连中",
  resyncing: "同步中",
  closed: "已断开",
};

const DOT_TONES: Record<SseStatus, string> = {
  idle: "bg-muted-foreground/50",
  connecting: "bg-warning",
  open: "bg-success",
  reconnecting: "bg-warning",
  resyncing: "bg-warning",
  closed: "bg-destructive",
};

/**
 * Tiny lazy chunk that reads the Zustand SSE store. Keeping it behind
 * React.lazy proves eventsource-parser + zustand stay out of the entry bundle
 * until the workspace pane mounts. Shows live / reconnecting / resync / closed.
 */
export default function EventsBadge() {
  const connection = useProjectEvents((state) => state.connection);
  const needsResync = useProjectEvents((state) => state.needsResync);
  const label = needsResync ? "需同步" : (CONNECTION_LABELS[connection] ?? connection);
  const disconnected = connection === "closed" && !needsResync;

  return (
    <span
      className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"
      title={
        disconnected
          ? "实时事件流已断开（已重试 5 次）。刷新页面可重新建立连接。"
          : needsResync
            ? "事件序列存在缺口，正在重新获取快照…"
            : `项目事件流：${label}`
      }
      aria-live="polite"
      data-testid="events-badge"
      data-connection={connection}
    >
      <span
        className={`size-1.5 rounded-full ${needsResync ? "bg-warning" : (DOT_TONES[connection] ?? "bg-muted-foreground/50")}`}
        aria-hidden="true"
      />
      {disconnected ? "实时已断开" : label}
    </span>
  );
}
