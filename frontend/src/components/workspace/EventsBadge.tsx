import { useProjectEvents } from "@/lib/sse-store";

const WARNING_TONES: Record<string, string> = {
  reconnecting: "bg-warning",
  resyncing: "bg-warning",
  closed: "bg-destructive",
};

/**
 * Tiny lazy chunk that reads the Zustand SSE store. Keeping it behind
 * React.lazy proves eventsource-parser + zustand stay out of the entry bundle
 * until the workspace pane mounts. Healthy connections render nothing; only
 * degraded states (reconnecting / resyncing / closed) surface a warning.
 */
export default function EventsBadge() {
  const connection = useProjectEvents((state) => state.connection);
  const needsResync = useProjectEvents((state) => state.needsResync);
  const warning =
    needsResync ||
    connection === "reconnecting" ||
    connection === "resyncing" ||
    connection === "closed";
  if (!warning) return null;

  const disconnected = connection === "closed" && !needsResync;
  const label = needsResync
    ? "需同步"
    : disconnected
      ? "连接已断开"
      : connection === "resyncing"
        ? "同步中"
        : "重连中";
  const dotTone = needsResync
    ? "bg-warning"
    : (WARNING_TONES[connection] ?? "bg-muted-foreground/50");

  return (
    <span
      className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"
      title={
        disconnected
          ? "事件流已断开（已重试 5 次）。刷新页面可重新建立连接。"
          : needsResync
            ? "事件序列存在缺口，正在重新获取快照…"
            : `项目事件流：${label}`
      }
      aria-live="polite"
      data-testid="events-badge"
      data-connection={connection}
    >
      <span className={`size-1.5 rounded-full ${dotTone}`} aria-hidden="true" />
      {label}
    </span>
  );
}
