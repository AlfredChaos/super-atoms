import { useProjectEvents } from "@/lib/sse-store";

/**
 * Tiny lazy chunk that reads the Zustand SSE store. Keeping it behind
 * React.lazy proves eventsource-parser + zustand stay out of the entry bundle
 * until the workspace pane mounts. It does not start a connection by itself.
 */
export default function EventsBadge() {
  const connection = useProjectEvents((state) => state.connection);
  const needsResync = useProjectEvents((state) => state.needsResync);

  return (
    <span
      className="hidden shrink-0 items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground md:inline-flex"
      title="项目事件流占位（S1-02 接入后端）"
      data-testid="events-badge"
    >
      <span
        className={`size-1.5 rounded-full ${needsResync ? "bg-warning" : "bg-success"}`}
        aria-hidden="true"
      />
      SSE {connection}
    </span>
  );
}
