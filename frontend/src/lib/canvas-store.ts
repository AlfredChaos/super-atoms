import { ApiError } from "@/lib/api";
import { clampCanvasZoom, type CanvasPosition } from "@/lib/canvas-graph";
import {
  createCanvasGroup,
  getCanvas,
  patchCanvasGroup,
  patchCanvasNode,
  patchCanvasViewport,
} from "@/lib/workspace-contract";
import { describeWorkspaceError } from "@/lib/workspace-errors";
import type {
  CanvasGroup,
  CanvasGroupCreateBody,
  CanvasGroupPatch,
  CanvasGroupResponse,
  CanvasNode,
  CanvasNodePatch,
  CanvasNodeResponse,
  CanvasSnapshot,
  CanvasViewport,
  CanvasViewportResponse,
} from "@/lib/workspace-types";

export interface CanvasSyncApi {
  getCanvas: (projectId: string) => Promise<CanvasSnapshot>;
  patchCanvasNode: (
    projectId: string,
    nodeId: string,
    body: CanvasNodePatch & { base_revision: number },
  ) => Promise<CanvasNodeResponse>;
  patchCanvasGroup: (
    projectId: string,
    groupId: string,
    body: CanvasGroupPatch & { base_revision: number },
  ) => Promise<CanvasGroupResponse>;
  patchCanvasViewport: (
    projectId: string,
    body: CanvasViewport & { base_revision: number },
  ) => Promise<CanvasViewportResponse>;
  createCanvasGroup: (
    projectId: string,
    body: CanvasGroupCreateBody,
  ) => Promise<CanvasGroupResponse>;
}

export const defaultCanvasSyncApi: CanvasSyncApi = {
  getCanvas,
  patchCanvasNode,
  patchCanvasGroup,
  patchCanvasViewport,
  createCanvasGroup,
};

export type CanvasSyncStatus = "idle" | "loading" | "ready" | "error";

export interface CanvasSyncState {
  status: CanvasSyncStatus;
  snapshot: CanvasSnapshot | null;
  pendingNodes: Record<string, CanvasPosition>;
  pendingGroups: Record<string, CanvasPosition>;
  saving: boolean;
  notice: string | null;
  error: string | null;
}

export function createInitialCanvasSyncState(): CanvasSyncState {
  return {
    status: "idle",
    snapshot: null,
    pendingNodes: {},
    pendingGroups: {},
    saving: false,
    notice: null,
    error: null,
  };
}

function isRevisionConflict(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.code === "canvas_revision_conflict" || error.status === 409)
  );
}

function prunePending<T extends CanvasPosition>(
  pending: Record<string, T>,
  existingIds: Set<string>,
): Record<string, T> {
  const next: Record<string, T> = {};
  for (const [id, position] of Object.entries(pending)) {
    if (existingIds.has(id)) next[id] = position;
  }
  return next;
}

/**
 * Canvas optimistic-write controller (issue #26):
 * - owns the canvas snapshot + revision, optimistic pending positions, notices;
 * - serializes PATCH/POST writes so concurrent drags never reuse a stale revision;
 * - on 409 `canvas_revision_conflict`, re-fetches GET /canvas, keeps pending local
 *   positions, retries the write once with the fresh revision and surfaces a notice;
 * - errors are stored as user-facing text (never silently swallowed).
 */
export class CanvasSyncController {
  readonly projectId: string;
  private readonly api: CanvasSyncApi;
  private readonly listeners = new Set<(state: CanvasSyncState) => void>();
  private state: CanvasSyncState = createInitialCanvasSyncState();
  private chain: Promise<void> = Promise.resolve();
  private activeWrites = 0;
  private loadPromise: Promise<void> | null = null;

  constructor(
    projectId: string,
    api: CanvasSyncApi = defaultCanvasSyncApi,
    onState?: (state: CanvasSyncState) => void,
  ) {
    this.projectId = projectId;
    this.api = api;
    if (onState) this.listeners.add(onState);
  }

  subscribe = (listener: (state: CanvasSyncState) => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  getState = (): CanvasSyncState => this.state;

  private update(patch: Partial<CanvasSyncState>): void {
    this.state = { ...this.state, ...patch };
    for (const listener of this.listeners) listener(this.state);
  }

  private applyFreshSnapshot(fresh: CanvasSnapshot): void {
    const nodeIds = new Set(fresh.nodes.map((node) => node.id));
    const groupIds = new Set(fresh.groups.map((group) => group.id));
    this.update({
      status: "ready",
      snapshot: fresh,
      pendingNodes: prunePending(this.state.pendingNodes, nodeIds),
      pendingGroups: prunePending(this.state.pendingGroups, groupIds),
      error: null,
    });
  }

  load(): Promise<void> {
    if (this.loadPromise) return this.loadPromise;
    this.update({ status: "loading", error: null });
    this.loadPromise = this.api
      .getCanvas(this.projectId)
      .then((snapshot) => {
        this.applyFreshSnapshot(snapshot);
      })
      .catch((error: unknown) => {
        this.update({ status: "error", error: describeWorkspaceError(error, "画布加载失败") });
      })
      .finally(() => {
        this.loadPromise = null;
      });
    return this.loadPromise;
  }

  reload(): Promise<void> {
    return this.load();
  }

  dismissNotice(): void {
    this.update({ notice: null });
  }

  dismissError(): void {
    this.update({ error: null });
  }

  /** SSE `canvas.updated`: reload only when the stream revision is ahead of ours. */
  refreshIfStale(serverRevision: number): Promise<void> {
    if (!Number.isFinite(serverRevision) || serverRevision <= 0) return Promise.resolve();
    if (this.state.status !== "ready" || !this.state.snapshot) return Promise.resolve();
    if (serverRevision <= this.state.snapshot.revision) return Promise.resolve();
    return this.enqueue(async () => {
      const snapshot = this.state.snapshot;
      if (!snapshot || serverRevision <= snapshot.revision) return;
      const fresh = await this.api.getCanvas(this.projectId);
      this.applyFreshSnapshot(fresh);
    });
  }

  moveNodeLocal(nodeId: string, x: number, y: number): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    this.update({
      pendingNodes: { ...this.state.pendingNodes, [nodeId]: { x, y } },
    });
  }

  moveGroupLocal(groupId: string, x: number, y: number): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    this.update({
      pendingGroups: { ...this.state.pendingGroups, [groupId]: { x, y } },
    });
  }

  private clearPendingNodeIfSame(nodeId: string, target: CanvasPosition): void {
    const current = this.state.pendingNodes[nodeId];
    if (!current) return;
    if (Math.abs(current.x - target.x) > 0.001 || Math.abs(current.y - target.y) > 0.001) return;
    const next = { ...this.state.pendingNodes };
    delete next[nodeId];
    this.update({ pendingNodes: next });
  }

  private clearPendingGroupIfSame(groupId: string, target: CanvasPosition): void {
    const current = this.state.pendingGroups[groupId];
    if (!current) return;
    if (Math.abs(current.x - target.x) > 0.001 || Math.abs(current.y - target.y) > 0.001) return;
    const next = { ...this.state.pendingGroups };
    delete next[groupId];
    this.update({ pendingGroups: next });
  }

  private applyNodeSaved(node: CanvasNode, revision: number, target: CanvasPosition): void {
    const snapshot = this.state.snapshot;
    if (!snapshot) return;
    const nodes = snapshot.nodes.map((item) => (item.id === node.id ? { ...item, ...node } : item));
    const pendingNodes = { ...this.state.pendingNodes };
    const current = pendingNodes[node.id];
    if (!current || (current.x === target.x && current.y === target.y)) {
      delete pendingNodes[node.id];
    }
    this.update({
      snapshot: { ...snapshot, revision, nodes },
      pendingNodes,
      error: null,
    });
  }

  private applyGroupSaved(group: CanvasGroup, revision: number, target: CanvasPosition): void {
    const snapshot = this.state.snapshot;
    if (!snapshot) return;
    const groups = snapshot.groups.map((item) =>
      item.id === group.id ? { ...item, ...group } : item,
    );
    const pendingGroups = { ...this.state.pendingGroups };
    const current = pendingGroups[group.id];
    if (!current || (current.x === target.x && current.y === target.y)) {
      delete pendingGroups[group.id];
    }
    this.update({
      snapshot: { ...snapshot, revision, groups },
      pendingGroups,
      error: null,
    });
  }

  private applyViewportSaved(viewport: CanvasViewport, revision: number): void {
    const snapshot = this.state.snapshot;
    if (!snapshot) return;
    this.update({
      snapshot: { ...snapshot, revision, viewport },
      error: null,
    });
  }

  private async fetchFreshOnConflict(): Promise<void> {
    const fresh = await this.api.getCanvas(this.projectId);
    this.applyFreshSnapshot(fresh);
  }

  /**
   * Run one write against the latest known revision. A 409 refetches the
   * snapshot and retries once with the fresh revision; a second conflict
   * reloads and asks the user to retry instead of looping.
   */
  private async runWithConflictRetry(
    attempt: (baseRevision: number) => Promise<void>,
    onAbandon: () => void,
  ): Promise<void> {
    for (let tryIndex = 0; tryIndex < 2; tryIndex += 1) {
      const baseRevision = this.state.snapshot?.revision;
      if (baseRevision === undefined) throw new Error("画布尚未加载");
      try {
        await attempt(baseRevision);
        if (tryIndex === 1) {
          this.update({
            notice: "画布已被其他操作更新，已重新同步并保存你的调整。",
            error: null,
          });
        }
        return;
      } catch (error) {
        if (!isRevisionConflict(error)) {
          onAbandon();
          throw error;
        }
        if (tryIndex === 1) {
          try {
            await this.fetchFreshOnConflict();
          } catch {
            // Keep the previous snapshot; the notice below still tells the user to retry.
          }
          onAbandon();
          this.update({
            notice: "画布发生并发更新，已重新加载最新画布，请再次拖动保存。",
          });
          return;
        }
        try {
          await this.fetchFreshOnConflict();
        } catch (reloadError) {
          onAbandon();
          throw reloadError;
        }
        this.update({ notice: "画布已被其他操作更新，正在重新同步并重试…", error: null });
      }
    }
  }

  private enqueue(task: () => Promise<void>): Promise<void> {
    this.activeWrites += 1;
    if (!this.state.saving) this.update({ saving: true });
    const run = this.chain
      .then(async () => {
        try {
          await task();
        } catch (error) {
          this.update({ error: describeWorkspaceError(error, "画布保存失败") });
        }
      })
      .finally(() => {
        this.activeWrites -= 1;
        if (this.activeWrites === 0) this.update({ saving: false });
      });
    this.chain = run;
    return run;
  }

  saveNodePosition(nodeId: string): Promise<void> {
    const pending = this.state.pendingNodes[nodeId];
    if (!pending || !this.state.snapshot) return Promise.resolve();
    const target = { x: pending.x, y: pending.y };
    this.update({ notice: null, error: null });
    return this.enqueue(() =>
      this.runWithConflictRetry(
        async (baseRevision) => {
          const response = await this.api.patchCanvasNode(this.projectId, nodeId, {
            ...target,
            base_revision: baseRevision,
          });
          this.applyNodeSaved(response.node, response.revision, target);
        },
        () => this.clearPendingNodeIfSame(nodeId, target),
      ),
    );
  }

  saveGroupPosition(groupId: string): Promise<void> {
    const pending = this.state.pendingGroups[groupId];
    if (!pending || !this.state.snapshot) return Promise.resolve();
    const target = { x: pending.x, y: pending.y };
    this.update({ notice: null, error: null });
    return this.enqueue(() =>
      this.runWithConflictRetry(
        async (baseRevision) => {
          const response = await this.api.patchCanvasGroup(this.projectId, groupId, {
            ...target,
            base_revision: baseRevision,
          });
          this.applyGroupSaved(response.group, response.revision, target);
        },
        () => this.clearPendingGroupIfSame(groupId, target),
      ),
    );
  }

  saveViewport(viewport: CanvasViewport): Promise<void> {
    const snapshot = this.state.snapshot;
    if (!snapshot) return Promise.resolve();
    const target: CanvasViewport = {
      x: viewport.x,
      y: viewport.y,
      zoom: clampCanvasZoom(viewport.zoom),
    };
    const current = snapshot.viewport;
    if (
      current &&
      Math.abs(current.x - target.x) < 0.5 &&
      Math.abs(current.y - target.y) < 0.5 &&
      Math.abs(current.zoom - target.zoom) < 0.001
    ) {
      return Promise.resolve();
    }
    this.update({ notice: null, error: null });
    return this.enqueue(() =>
      this.runWithConflictRetry(
        async (baseRevision) => {
          const response = await this.api.patchCanvasViewport(this.projectId, {
            ...target,
            base_revision: baseRevision,
          });
          this.applyViewportSaved(response.viewport ?? target, response.revision);
        },
        () => undefined,
      ),
    );
  }

  createGroup(label = "素材"): Promise<CanvasGroup | null> {
    const snapshot = this.state.snapshot;
    if (!snapshot) return Promise.resolve(null);
    const zoom = snapshot.viewport.zoom || 1;
    const x = Math.round((120 - snapshot.viewport.x) / zoom);
    const y = Math.round((120 - snapshot.viewport.y) / zoom);
    const baseBody = { label, x, y, width: 420, height: 300, z_index: 0 };
    let created: CanvasGroup | null = null;
    this.update({ notice: null, error: null });
    return this.enqueue(() =>
      this.runWithConflictRetry(
        async (baseRevision) => {
          const response = await this.api.createCanvasGroup(this.projectId, {
            ...baseBody,
            base_revision: baseRevision,
          });
          created = response.group;
          const current = this.state.snapshot;
          if (current) {
            const groups = current.groups.some((group) => group.id === response.group.id)
              ? current.groups
              : [...current.groups, response.group];
            this.update({
              snapshot: { ...current, revision: response.revision, groups },
              error: null,
            });
          }
        },
        () => undefined,
      ),
    ).then(() => created);
  }
}
