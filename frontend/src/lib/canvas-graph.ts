import type { Asset, CanvasNode, CanvasSnapshot } from "@/lib/workspace-types";

/** UI zoom bounds for the canvas (issue #26): 25%–200%. */
export const CANVAS_ZOOM_MIN = 0.25;
export const CANVAS_ZOOM_MAX = 2;

export function clampCanvasZoom(zoom: number): number {
  if (!Number.isFinite(zoom)) return 1;
  return Math.min(CANVAS_ZOOM_MAX, Math.max(CANVAS_ZOOM_MIN, zoom));
}

export function canvasGroupFlowId(groupId: string): string {
  return `group:${groupId}`;
}

export function isCanvasGroupFlowId(id: string): boolean {
  return id.startsWith("group:");
}

export function canvasGroupIdFromFlowId(id: string): string {
  return id.startsWith("group:") ? id.slice("group:".length) : id;
}

export interface CanvasGraphNode {
  id: string;
  itemType: string;
  refId: string;
  x: number;
  y: number;
  width: number;
  height: number;
  zIndex: number;
  groupId: string | null;
  data: Record<string, unknown>;
}

export interface CanvasGraphGroup {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  zIndex: number;
}

export interface CanvasGraphEdge {
  id: string;
  source: string;
  target: string;
  edgeType: string;
  label: string | null;
  derived: boolean;
}

export interface CanvasGraph {
  nodes: CanvasGraphNode[];
  groups: CanvasGraphGroup[];
  edges: CanvasGraphEdge[];
  unresolvedEdgeCount: number;
}

export interface CanvasPosition {
  x: number;
  y: number;
}

/**
 * Project the canvas snapshot into renderable graph nodes/groups/edges, with
 * optimistic pending positions overlaid on the server snapshot. Derived edges
 * whose endpoint is not a canvas node (e.g. `ticket`) are counted and skipped
 * rather than inventing positions that the API never returned.
 */
export function buildCanvasGraph(
  snapshot: CanvasSnapshot | null,
  pendingNodes: Record<string, CanvasPosition> = {},
  pendingGroups: Record<string, CanvasPosition> = {},
): CanvasGraph {
  if (!snapshot) {
    return { nodes: [], groups: [], edges: [], unresolvedEdgeCount: 0 };
  }
  const nodes: CanvasGraphNode[] = snapshot.nodes.map((node) => {
    const pending = pendingNodes[node.id];
    return {
      id: node.id,
      itemType: node.item_type,
      refId: node.ref_id,
      x: pending?.x ?? node.x,
      y: pending?.y ?? node.y,
      width: node.width,
      height: node.height,
      zIndex: node.z_index,
      groupId: node.group_id ?? null,
      data: node.data ?? {},
    };
  });

  const groups: CanvasGraphGroup[] = snapshot.groups.map((group) => {
    const pending = pendingGroups[group.id];
    return {
      id: group.id,
      label: group.label,
      x: pending?.x ?? group.x,
      y: pending?.y ?? group.y,
      width: group.width,
      height: group.height,
      zIndex: group.z_index,
    };
  });

  const nodeIdByEndpoint = new Map<string, string>();
  for (const node of snapshot.nodes) {
    const key = `${node.item_type}:${node.ref_id}`;
    if (!nodeIdByEndpoint.has(key)) nodeIdByEndpoint.set(key, node.id);
  }

  const edges: CanvasGraphEdge[] = [];
  let unresolvedEdgeCount = 0;
  for (const edge of snapshot.edges ?? []) {
    const source = nodeIdByEndpoint.get(`${edge.source.type}:${edge.source.id}`);
    const target = nodeIdByEndpoint.get(`${edge.target.type}:${edge.target.id}`);
    if (!source || !target) {
      unresolvedEdgeCount += 1;
      continue;
    }
    edges.push({
      id: edge.id,
      source,
      target,
      edgeType: edge.edge_type,
      label: edge.label ?? null,
      derived: edge.derived !== false,
    });
  }

  return { nodes, groups, edges, unresolvedEdgeCount };
}

export interface CanvasAssetPlaceholder {
  id: string;
  assetId: string;
  x: number;
  y: number;
  width: number;
  height: number;
  groupId: string | null;
}

/**
 * Pending/processing/failed assets are not canvas_items yet on the server
 * (backend only places an asset node once it is ready). Project them as
 * virtual placeholder nodes inside the 素材 group so progress, failure and
 * retry stay visible on the canvas, then let the real node replace them.
 */
export function canvasAssetPlaceholders(
  snapshot: CanvasSnapshot | null,
  assets: Asset[],
): CanvasAssetPlaceholder[] {
  const placed = new Set(
    (snapshot?.nodes ?? []).filter((node) => node.item_type === "asset").map((node) => node.ref_id),
  );
  const material = snapshot?.groups.find((group) => group.label === "素材") ?? null;
  const result: CanvasAssetPlaceholder[] = [];
  let index = 0;
  for (const asset of assets) {
    if (placed.has(asset.id)) continue;
    if (asset.status === "archived") continue;
    const meta = asset.meta ?? {};
    const placedByDefault = meta.place_on_canvas !== false && meta.purpose !== "message";
    if (asset.status === "ready" && !placedByDefault) continue;
    const column = index % 3;
    const row = Math.floor(index / 3);
    result.push({
      id: `placeholder:${asset.id}`,
      assetId: asset.id,
      x: material ? material.x + 20 + column * 190 : 60 + column * 190,
      y: material ? material.y + 36 + row * 122 : 350 + row * 122,
      width: 180,
      height: 110,
      groupId: material?.id ?? null,
    });
    index += 1;
  }
  return result;
}

/** Group the raw nodes for the narrow (<1024px) list fallback. */
export function sortNodesForList(nodes: CanvasNode[]): CanvasNode[] {
  const order: Record<string, number> = { version: 0, preview: 1, asset: 2, card: 3, bot: 4, signal: 5 };
  return [...nodes].sort((a, b) => {
    const rank = (order[a.item_type] ?? 9) - (order[b.item_type] ?? 9);
    if (rank !== 0) return rank;
    return (a.created_at ?? "").localeCompare(b.created_at ?? "") || a.id.localeCompare(b.id);
  });
}

