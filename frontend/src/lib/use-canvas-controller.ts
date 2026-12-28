import { useEffect, useMemo, useSyncExternalStore } from "react";

import { CanvasSyncController, type CanvasSyncState } from "@/lib/canvas-store";

/**
 * Mount a project-scoped CanvasSyncController and expose its state to React.
 * The controller is recreated only when the project changes; `load()` runs on
 * mount and SSE `canvas.updated` revisions call `refreshIfStale`.
 */
export function useCanvasController(projectId: string): {
  controller: CanvasSyncController;
  state: CanvasSyncState;
} {
  const controller = useMemo(() => new CanvasSyncController(projectId), [projectId]);
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getState,
    controller.getState,
  );

  useEffect(() => {
    void controller.load();
  }, [controller]);

  return { controller, state };
}
