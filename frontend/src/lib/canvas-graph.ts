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

const LAYOUT_OVERLAP_MARGIN = 16;
const LAYOUT_PACK_GAP = 24;
const LAYOUT_PACK_ROW_WIDTH = 960;
const LAYOUT_START_X = 40;
const NODE_LAYOUT_ORDER: Record<string, number> = {
  bot: 0,
  version: 1,
  preview: 2,
  card: 3,
  asset: 4,
};

interface LayoutRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

function rectsOverlap(a: LayoutRect, b: LayoutRect): boolean {
  return (
    a.x < b.x + b.width + LAYOUT_OVERLAP_MARGIN &&
    a.x + a.width + LAYOUT_OVERLAP_MARGIN > b.x &&
    a.y < b.y + b.height + LAYOUT_OVERLAP_MARGIN &&
    a.y + a.height + LAYOUT_OVERLAP_MARGIN > b.y
  );
}

/**
 * Server auto-nodes (versions/cards) all arrive at the same anchor coordinates
 * and would stack on top of each other. Keep explicit user positions untouched;
 * only nodes that collide with an earlier node/group are packed below the bot
 * dock in a deterministic row grid so every node stays visible and clickable.
 */
export function resolveCanvasNodeLayout(
  nodes: CanvasNode[],
  groups: CanvasSnapshot["groups"],
): CanvasNode[] {
  if (nodes.length === 0) return nodes;
  const ordered = [...nodes].sort((a, b) => {
    const byType =
      (NODE_LAYOUT_ORDER[a.item_type] ?? 9) - (NODE_LAYOUT_ORDER[b.item_type] ?? 9);
    if (byType !== 0) return byType;
    if (a.z_index !== b.z_index) return a.z_index - b.z_index;
    const byCreated = (a.created_at ?? "").localeCompare(b.created_at ?? "");
    if (byCreated !== 0) return byCreated;
    return a.id.localeCompare(b.id);
  });
  const groupRects = groups.map((group) => ({
    id: group.id,
    x: group.x,
    y: group.y,
    width: group.width,
    height: group.height,
  }));
  const placed: Array<{ groupId: string | null; rect: LayoutRect }> = [];
  const bots = nodes.filter((node) => node.item_type === "bot");
  let cursorX = LAYOUT_START_X;
  let cursorY = bots.length > 0 ? Math.max(...bots.map((node) => node.y + node.height)) + 40 : 20;
  let rowHeight = 0;

  const collides = (rect: LayoutRect, groupId: string | null): boolean =>
    placed.some((item) => rectsOverlap(rect, item.rect)) ||
    groupRects.some((group) => group.id !== groupId && rectsOverlap(rect, group));

  const takeSlot = (width: number, height: number, groupId: string | null): LayoutRect => {
    for (let attempt = 0; attempt < 400; attempt += 1) {
      if (cursorX + width > LAYOUT_PACK_ROW_WIDTH && cursorX > LAYOUT_START_X) {
        cursorY += rowHeight + LAYOUT_PACK_GAP;
        cursorX = LAYOUT_START_X;
        rowHeight = 0;
      }
      const candidate = { x: cursorX, y: cursorY, width, height };
      cursorX += width + LAYOUT_PACK_GAP;
      rowHeight = Math.max(rowHeight, height);
      if (!collides(candidate, groupId)) return candidate;
    }
    const fallback = { x: LAYOUT_START_X, y: cursorY + rowHeight + LAYOUT_PACK_GAP, width, height };
    cursorX = LAYOUT_START_X + width + LAYOUT_PACK_GAP;
    rowHeight = height;
    return fallback;
  };

  const positioned = new Map<string, CanvasNode>();
  for (const node of ordered) {
    const groupId = node.group_id ?? null;
    const rect = { x: node.x, y: node.y, width: node.width, height: node.height };
    const anchored = node.item_type === "bot" || Boolean(groupId);
    if (anchored || !collides(rect, groupId)) {
      placed.push({ groupId, rect });
      positioned.set(node.id, node);
      continue;
    }
    const slot = takeSlot(node.width, node.height, groupId);
    placed.push({ groupId, rect: slot });
    positioned.set(node.id, { ...node, x: slot.x, y: slot.y });
  }
  return nodes.map((node) => positioned.get(node.id) ?? node);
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
  const nodes: CanvasGraphNode[] = resolveCanvasNodeLayout(
    snapshot.nodes,
    snapshot.groups,
  ).map((node) => {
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

