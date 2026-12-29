import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import {
  buildCanvasGraph,
  canvasAssetPlaceholders,
  clampCanvasZoom,
} from "@/lib/canvas-graph";
import { CanvasSyncController, type CanvasSyncApi } from "@/lib/canvas-store";
import { applyProjectEventToCache } from "@/lib/event-bridge";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type {
  CanvasGroup,
  CanvasGroupPatch,
  CanvasGroupResponse,
  CanvasNode,
  CanvasNodePatch,
  CanvasNodeResponse,
  CanvasSnapshot,
  CanvasViewport,
  CanvasViewportResponse,
} from "@/lib/workspace-types";
import {
  ASSET_FAILED,
  ASSET_HERO,
  ASSET_PENDING,
  CANVAS_NODE_ASSET,
  CANVAS_NODE_BOT,
  CANVAS_NODE_CARD,
  CANVAS_NODE_PREVIEW,
  CANVAS_NODE_VERSION_V1,
  CANVAS_NODE_VERSION_V2,
  CANVAS_SNAPSHOT,
} from "./workspace-fixtures";

function conflictError(): ApiError {
  return new ApiError({
    status: 409,
    code: "canvas_revision_conflict",
    message: "Canvas revision is stale; reload and retry",
  });
}

class FakeCanvasApi implements CanvasSyncApi {
  snapshot: CanvasSnapshot;
  getCalls = 0;
  nodePatches: Array<{ nodeId: string; body: CanvasNodePatch & { base_revision: number } }> = [];
  groupPatches: Array<{ groupId: string; body: CanvasGroupPatch & { base_revision: number } }> = [];
  viewportPatches: Array<CanvasViewport & { base_revision: number }> = [];
  alwaysConflict = false;

  constructor(snapshot: CanvasSnapshot = structuredClone(CANVAS_SNAPSHOT)) {
    this.snapshot = snapshot;
  }

  async getCanvas(projectId: string): Promise<CanvasSnapshot> {
    expect(projectId).toBe("demo");
    this.getCalls += 1;
    return structuredClone(this.snapshot);
  }

  async patchCanvasNode(
    projectId: string,
    nodeId: string,
    body: CanvasNodePatch & { base_revision: number },
  ): Promise<CanvasNodeResponse> {
    expect(projectId).toBe("demo");
    this.nodePatches.push({ nodeId, body });
    if (this.alwaysConflict || body.base_revision !== this.snapshot.revision) {
      throw conflictError();
    }
    const existing = this.snapshot.nodes.find((node) => node.id === nodeId);
    if (!existing) throw new Error("node missing");
    const updated: CanvasNode = {
      ...existing,
      ...body,
      updated_at: "2026-12-28T05:00:00Z",
    };
    this.snapshot = {
      ...this.snapshot,
      revision: this.snapshot.revision + 1,
      nodes: this.snapshot.nodes.map((node) => (node.id === nodeId ? updated : node)),
    };
    return { revision: this.snapshot.revision, node: structuredClone(updated) };
  }

  async patchCanvasGroup(
    projectId: string,
    groupId: string,
    body: CanvasGroupPatch & { base_revision: number },
  ): Promise<CanvasGroupResponse> {
    expect(projectId).toBe("demo");
    this.groupPatches.push({ groupId, body });
    if (this.alwaysConflict || body.base_revision !== this.snapshot.revision) {
      throw conflictError();
    }
    const existing = this.snapshot.groups.find((group) => group.id === groupId);
    if (!existing) throw new Error("group missing");
    const updated: CanvasGroup = { ...existing, ...body };
    this.snapshot = {
      ...this.snapshot,
      revision: this.snapshot.revision + 1,
      groups: this.snapshot.groups.map((group) => (group.id === groupId ? updated : group)),
    };
    return { revision: this.snapshot.revision, group: structuredClone(updated) };
  }

  async patchCanvasViewport(
    projectId: string,
    body: CanvasViewport & { base_revision: number },
  ): Promise<CanvasViewportResponse> {
    expect(projectId).toBe("demo");
    this.viewportPatches.push(body);
    if (this.alwaysConflict || body.base_revision !== this.snapshot.revision) {
      throw conflictError();
    }
    const viewport = { x: body.x, y: body.y, zoom: body.zoom };
    this.snapshot = {
      ...this.snapshot,
      revision: this.snapshot.revision + 1,
      viewport,
    };
    return { revision: this.snapshot.revision, viewport };
  }

  async createCanvasGroup(
    projectId: string,
    body: {
      label: string;
      x?: number;
      y?: number;
      width?: number;
      height?: number;
      z_index?: number;
      base_revision: number;
    },
  ): Promise<CanvasGroupResponse> {
    expect(projectId).toBe("demo");
    if (this.alwaysConflict || body.base_revision !== this.snapshot.revision) {
      throw conflictError();
    }
    const group: CanvasGroup = {
      id: `cg_${this.snapshot.groups.length + 1}`,
      project_id: "demo",
      label: body.label,
      x: body.x ?? 0,
      y: body.y ?? 0,
      width: body.width ?? 300,
      height: body.height ?? 200,
      z_index: body.z_index ?? 0,
    };
    this.snapshot = {
      ...this.snapshot,
      revision: this.snapshot.revision + 1,
      groups: [...this.snapshot.groups, group],
    };
    return { revision: this.snapshot.revision, group };
  }
}

describe("canvas graph mapping", () => {
  it("builds nodes/groups and maps derived edges by (item_type, ref_id), counting unresolved ticket edges", () => {
    const graph = buildCanvasGraph(CANVAS_SNAPSHOT, { cn_version_v1: { x: 99, y: 101 } }, {
      cg_material: { x: 50, y: 290 },
    });
    expect(graph.nodes.find((node) => node.id === "cn_version_v1")).toMatchObject({
      x: 99,
      y: 101,
      itemType: "version",
      refId: "v_1",
    });
    expect(graph.groups).toEqual([
      { id: "cg_material", label: "素材", x: 50, y: 290, width: 620, height: 300, zIndex: 0 },
    ]);
    expect(graph.edges.map((edge) => edge.id)).toEqual([
      "e:version_parent:v_2:v_1",
      "e:preview_version:v_2:v_2",
      "e:asset_version:as_hero:v_2",
    ]);
    expect(graph.edges[0]).toMatchObject({
      source: "cn_version_v2",
      target: "cn_version_v1",
      edgeType: "version_parent",
      derived: true,
    });
    expect(graph.edges[2]).toMatchObject({
      source: "cn_asset_hero",
      target: "cn_version_v2",
      label: "用于 V2",
    });
    expect(graph.unresolvedEdgeCount).toBe(1);
  });

  it("projects pending/processing/failed assets as virtual placeholders until a canvas node exists", () => {
    const placeholders = canvasAssetPlaceholders(CANVAS_SNAPSHOT, [
      ASSET_HERO,
      ASSET_FAILED,
      ASSET_PENDING,
    ]);
    expect(placeholders.map((item) => item.assetId)).toEqual(["as_failed", "as_pending"]);
    expect(placeholders[0]).toMatchObject({
      id: "placeholder:as_failed",
      groupId: "cg_material",
      x: 60,
      y: 316,
      width: 180,
      height: 110,
    });
    // Ready placed assets are not duplicated; the real canvas node renders them.
    expect(placeholders.some((item) => item.assetId === "as_hero")).toBe(false);

    // Once the canvas snapshot contains the asset node, its placeholder disappears.
    const withFailedNode: CanvasSnapshot = {
      ...CANVAS_SNAPSHOT,
      nodes: [
        ...CANVAS_SNAPSHOT.nodes,
        { ...CANVAS_NODE_ASSET, id: "cn_failed", ref_id: "as_failed", x: 250 },
      ],
    };
    expect(canvasAssetPlaceholders(withFailedNode, [ASSET_FAILED]).map((p) => p.assetId)).toEqual([]);
  });

  it("packs overlapping auto nodes (versions/preview/cards) into distinct visible positions", () => {
    const overlapping: CanvasSnapshot = {
      ...CANVAS_SNAPSHOT,
      groups: [],
      nodes: [
        CANVAS_NODE_BOT,
        { ...CANVAS_NODE_VERSION_V1, id: "cn_v1", ref_id: "v_1", x: 60, y: 80 },
        { ...CANVAS_NODE_VERSION_V2, id: "cn_v2", ref_id: "v_2", x: 60, y: 80 },
        { ...CANVAS_NODE_PREVIEW, id: "cn_pv", x: 300, y: 80 },
        { ...CANVAS_NODE_CARD, id: "cn_card_a", ref_id: "card_preview", x: 60, y: 260 },
        { ...CANVAS_NODE_CARD, id: "cn_card_b", ref_id: "card_other", x: 60, y: 260 },
      ],
    };
    const graph = buildCanvasGraph(overlapping);
    expect(graph.nodes.map((node) => node.id)).toEqual([
      "cn_bot_nova",
      "cn_v1",
      "cn_v2",
      "cn_pv",
      "cn_card_a",
      "cn_card_b",
    ]);
    // The bot dock keeps its authored position; colliding nodes move below it.
    expect(graph.nodes[0]).toMatchObject({ x: 40, y: 20 });
    for (let a = 0; a < graph.nodes.length; a += 1) {
      for (let b = a + 1; b < graph.nodes.length; b += 1) {
        const left = graph.nodes[a]!;
        const right = graph.nodes[b]!;
        const overlap =
          left.x < right.x + right.width &&
          left.x + left.width > right.x &&
          left.y < right.y + right.height &&
          left.y + left.height > right.y;
        expect(overlap, `${left.id} overlaps ${right.id}`).toBe(false);
      }
    }
    // Every moved node stays below the bot row.
    for (const node of graph.nodes.slice(1)) {
      expect(node.y).toBeGreaterThanOrEqual(CANVAS_NODE_BOT.y + CANVAS_NODE_BOT.height);
    }
  });

  it("clamps zoom into the 25%–200% range", () => {
    expect(clampCanvasZoom(0.1)).toBe(0.25);
    expect(clampCanvasZoom(5)).toBe(2);
    expect(clampCanvasZoom(Number.NaN)).toBe(1);
  });
});

describe("CanvasSyncController", () => {
  it("on 409 refetches the snapshot, preserves external changes and retries the PATCH once with the fresh revision", async () => {
    const api = new FakeCanvasApi();
    const controller = new CanvasSyncController("demo", api);
    await controller.load();
    expect(controller.getState().snapshot?.revision).toBe(3);

    // Another tab moves V2 and advances the server revision to 4.
    api.snapshot = {
      ...api.snapshot,
      revision: 4,
      nodes: api.snapshot.nodes.map((node) =>
        node.id === "cn_version_v2" ? { ...node, x: 500, y: 300 } : node,
      ),
    };

    controller.moveNodeLocal("cn_version_v1", 120, 140);
    await controller.saveNodePosition("cn_version_v1");

    expect(api.nodePatches.map((entry) => entry.body.base_revision)).toEqual([3, 4]);
    expect(api.nodePatches[0]?.body).toMatchObject({ x: 120, y: 140, base_revision: 3 });
    expect(api.getCalls).toBe(2);
    const state = controller.getState();
    expect(state.snapshot?.revision).toBe(5);
    expect(state.pendingNodes).toEqual({});
    expect(state.snapshot?.nodes.find((node) => node.id === "cn_version_v1")).toMatchObject({
      x: 120,
      y: 140,
    });
    expect(state.snapshot?.nodes.find((node) => node.id === "cn_version_v2")).toMatchObject({
      x: 500,
      y: 300,
    });
    expect(state.notice).toContain("已重新同步并保存");
    expect(state.error).toBeNull();
    expect(state.saving).toBe(false);
  });

  it("serializes concurrent drags so the second PATCH uses the revision returned by the first", async () => {
    const api = new FakeCanvasApi();
    const controller = new CanvasSyncController("demo", api);
    await controller.load();

    controller.moveNodeLocal("cn_version_v1", 10, 20);
    const first = controller.saveNodePosition("cn_version_v1");
    controller.moveNodeLocal("cn_version_v2", 30, 40);
    const second = controller.saveNodePosition("cn_version_v2");
    expect(controller.getState().saving).toBe(true);

    await Promise.all([first, second]);
    expect(api.nodePatches.map((entry) => [entry.nodeId, entry.body.base_revision])).toEqual([
      ["cn_version_v1", 3],
      ["cn_version_v2", 4],
    ]);
    expect(api.getCalls).toBe(1);
    expect(controller.getState().snapshot?.revision).toBe(5);
    expect(controller.getState().saving).toBe(false);
  });

  it("stops after one retry when the revision conflicts twice, reloads and asks the user to retry", async () => {
    const api = new FakeCanvasApi();
    api.alwaysConflict = true;
    const controller = new CanvasSyncController("demo", api);
    await controller.load();

    controller.moveNodeLocal("cn_version_v1", 77, 88);
    await controller.saveNodePosition("cn_version_v1");

    expect(api.nodePatches).toHaveLength(2);
    expect(api.nodePatches.map((entry) => entry.body.base_revision)).toEqual([3, 3]);
    // initial load + reload after each of the two conflicts
    expect(api.getCalls).toBe(3);
    expect(controller.getState().notice).toContain("请再次拖动保存");
    expect(controller.getState().pendingNodes).toEqual({});
    expect(controller.getState().error).toBeNull();
  });

  it("saves group and viewport positions with base_revision, clamping zoom to 200%", async () => {
    const api = new FakeCanvasApi();
    const controller = new CanvasSyncController("demo", api);
    await controller.load();

    controller.moveGroupLocal("cg_material", 60, 300);
    await controller.saveGroupPosition("cg_material");
    expect(api.groupPatches[0]).toMatchObject({
      groupId: "cg_material",
      body: { x: 60, y: 300, base_revision: 3 },
    });
    expect(controller.getState().snapshot?.revision).toBe(4);

    await controller.saveViewport({ x: 12, y: -8, zoom: 3.5 });
    expect(api.viewportPatches[0]).toMatchObject({ x: 12, y: -8, zoom: 2, base_revision: 4 });
    expect(controller.getState().snapshot?.viewport).toEqual({ x: 12, y: -8, zoom: 2 });

    // Saving the identical viewport is a no-op (no extra PATCH).
    await controller.saveViewport({ x: 12, y: -8, zoom: 2 });
    expect(api.viewportPatches).toHaveLength(1);
  });

  it("only reloads on SSE canvas.updated when the server revision is ahead", async () => {
    const api = new FakeCanvasApi();
    const controller = new CanvasSyncController("demo", api);
    await controller.load();
    await controller.refreshIfStale(3);
    expect(api.getCalls).toBe(1);

    api.snapshot = { ...api.snapshot, revision: 6 };
    await controller.refreshIfStale(6);
    expect(api.getCalls).toBe(2);
    expect(controller.getState().snapshot?.revision).toBe(6);
  });

  it("creates a group using the current revision and exposes it in the snapshot", async () => {
    const api = new FakeCanvasApi();
    const controller = new CanvasSyncController("demo", api);
    await controller.load();
    const group = await controller.createGroup("素材");
    expect(group).toMatchObject({ label: "素材", width: 420, height: 300 });
    expect(controller.getState().snapshot?.groups.map((item) => item.label)).toEqual([
      "素材",
      "素材",
    ]);
    expect(controller.getState().snapshot?.revision).toBe(4);
  });

  it("surfaces non-conflict PATCH errors as user-facing text and reverts the pending position", async () => {
    const api = new FakeCanvasApi();
    api.patchCanvasNode = async () => {
      throw new ApiError({ status: 404, code: "canvas_node_not_found", message: "gone" });
    };
    const controller = new CanvasSyncController("demo", api);
    await controller.load();
    controller.moveNodeLocal("cn_version_v1", 999, 999);
    await controller.saveNodePosition("cn_version_v1");
    expect(controller.getState().error).toContain("画布节点不存在");
    expect(controller.getState().pendingNodes).toEqual({});
    expect(controller.getState().snapshot?.nodes[0]).toMatchObject({ x: 40, y: 130 });
  });
});

describe("asset SSE cache invalidation", () => {
  it("invalidates the project assets query on asset.* / asset_job.* events", () => {
    const qc = createQueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const event = {
      seq: 1,
      type: "asset.updated",
      project_id: "demo",
      conversation_id: null,
      ticket_id: null,
      issue_id: null,
      created_at: "2026-12-28T04:00:00Z",
      data: { asset: ASSET_HERO },
    };
    applyProjectEventToCache(qc, event);
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.assets("demo") });
    spy.mockClear();
    applyProjectEventToCache(qc, { ...event, seq: 2, type: "asset_job.updated", data: {} });
    expect(spy).toHaveBeenCalledWith({ queryKey: qk.assets("demo") });
  });
});

