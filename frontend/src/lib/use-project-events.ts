import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { invalidateProjectSnapshots } from "@/lib/cache-updates";
import { applyProjectEventToCache } from "@/lib/event-bridge";
import { SseClient } from "@/lib/sse";
import { useProjectEvents } from "@/lib/sse-store";

/**
 * Owns the project-level SSE subscription (docs/api/10-events-sse.md):
 * - REST snapshots come from TanStack Query; SSE events update/invalidate them.
 * - Reconnects carry Last-Event-ID automatically (SseClient).
 * - `resync` / seq gaps reload snapshots before continuing.
 * - Project switches tear down the old stream and reset the Zustand store.
 * Mount this only inside the workspace chunk so SSE/store stay out of entry.
 */
export function useProjectEventStream(projectId: string | undefined): void {
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!projectId) return;
    useProjectEvents.getState().resetForProject(projectId);
    let disposed = false;
    let firstHelloSeen = false;

    const client = new SseClient({
      url: `/api/projects/${encodeURIComponent(projectId)}/events`,
      projectId,
      onHello: (hello) => {
        useProjectEvents.getState().applyHello(hello);
        // A fresh connect without Last-Event-ID starts after latest_seq and
        // does not replay history. If events predate the stream baseline (e.g.
        // emitted while the route was mounting), refetch snapshots once so the
        // REST snapshot + SSE projection cannot miss that window.
        if (!firstHelloSeen) {
          firstHelloSeen = true;
          if (hello.latest_seq > 0) {
            void invalidateProjectSnapshots(queryClient, projectId);
          }
        }
      },
      onEvent: (event) => {
        applyProjectEventToCache(queryClient, event);
        const result = useProjectEvents.getState().applyEvent(event);
        if (result.status === "gap") {
          // Advance the cursor synchronously so later contiguous events keep
          // flowing; the snapshot reload backfills the missing sequence.
          useProjectEvents.getState().markResynced(event.seq);
          void invalidateProjectSnapshots(queryClient, projectId);
        }
      },
      onResync: async (payload) => {
        useProjectEvents.getState().requestResync(payload);
        await invalidateProjectSnapshots(queryClient, projectId);
        if (!disposed) useProjectEvents.getState().markResynced(payload.latest_seq);
        return payload.latest_seq;
      },
      onStateChange: (status) => {
        if (!disposed) useProjectEvents.getState().setConnection(status);
      },
      // Connection state is surfaced through EventsBadge in the workspace
      // header; never log transport errors to the console (browser evidence
      // requires clean console).
      onError: () => undefined,
    });

    void client.start();

    return () => {
      disposed = true;
      client.stop();
      useProjectEvents.getState().setConnection("closed");
    };
  }, [projectId, queryClient]);
}
