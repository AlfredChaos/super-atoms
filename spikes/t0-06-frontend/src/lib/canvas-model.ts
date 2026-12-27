import type { Edge, Node } from "@xyflow/react";

/**
 * Domain-side inputs for the World Canvas demo (ADR-0007 §4). Edges are
 * derived from these relations on every render; nothing is persisted as edges.
 */
export interface CanvasVersion {
  id: string;
  number: number;
  title: string;
  status: "draft" | "verified" | "failed";
  selfCheck: { passed: number; total: number };
  parentVersionId?: string;
  thumbnailUrl?: string;
  position: { x: number; y: number };
}

export interface CanvasAsset {
  id: string;
  name: string;
  kind: "image" | "video" | "audio" | "text" | "other";
  status: "pending" | "processing" | "ready" | "failed" | "archived";
  /** Object URL / URL for image or video poster in the real app. */
  previewUrl?: string;
  prompt?: string;
  progress?: number;
  /** version_assets: versions that reference this asset. */
  usedByVersionIds: string[];
  position: { x: number; y: number };
}

export interface CanvasModel {
  versions: CanvasVersion[];
  assets: CanvasAsset[];
}

export type VersionNodeData = {
  kind: "version";
  version: Omit<CanvasVersion, "position">;
  isHead?: boolean;
};

export type AssetNodeData = {
  kind: "asset";
  asset: Omit<CanvasAsset, "position">;
};

export type WorldCanvasNode =
  | Node<VersionNodeData, "version">
  | Node<AssetNodeData, "asset">;

export const WORLD_CANVAS_DEMO: CanvasModel = {
  versions: [
    {
      id: "v1",
      number: 1,
      title: "山野咖啡 · 首页骨架",
      status: "verified",
      selfCheck: { passed: 5, total: 5 },
      position: { x: 40, y: 80 },
    },
    {
      id: "2",
      number: 2,
      title: "菜单改版 + 上新图",
      status: "verified",
      selfCheck: { passed: 5, total: 5 },
      parentVersionId: "v1",
      position: { x: 380, y: 80 },
    },
    {
      id: "v3",
      number: 3,
      title: "上线前检查修复",
      status: "draft",
      selfCheck: { passed: 3, total: 5 },
      parentVersionId: "2",
      position: { x: 720, y: 80 },
    },
  ],
  assets: [
    {
      id: "a_hero",
      name: "hero-view.jpg",
      kind: "image",
      status: "ready",
      previewUrl: "data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='100'%3E%3Crect width='160' height='100' fill='%23d8c3ad'/%3E%3Cpath d='M0 80 L50 40 L95 75 L125 55 L160 85 L160 100 L0 100Z' fill='%2373563f'/%3E%3Ccircle cx='120' cy='28' r='12' fill='%23b04619'/%3E%3C/svg%3E",
      usedByVersionIds: ["v1"],
      position: { x: 40, y: 320 },
    },
    {
      id: "a_coldbrew",
      name: "冷萃新品图",
      kind: "image",
      status: "processing",
      prompt: "冷萃咖啡玻璃杯，暖纸背景，自然光",
      progress: 64,
      usedByVersionIds: [],
      position: { x: 360, y: 320 },
    },
    {
      id: "a_video",
      name: "latte-close.mp4",
      kind: "video",
      status: "ready",
      usedByVersionIds: ["2"],
      position: { x: 680, y: 320 },
    },
  ],
};

export function toFlowNodes(model: CanvasModel, headVersionId?: string): WorldCanvasNode[] {
  const headId = headVersionId ?? model.versions.at(-1)?.id;
  const versionNodes: WorldCanvasNode[] = model.versions.map(({ position, ...version }) => ({
    id: `version:${version.id}`,
    type: "version",
    position,
    data: { kind: "version", version, isHead: version.id === headId },
  }));
  const assetNodes: WorldCanvasNode[] = model.assets.map(({ position, ...asset }) => ({
    id: `asset:${asset.id}`,
    type: "asset",
    position,
    data: { kind: "asset", asset },
  }));
  return [...versionNodes, ...assetNodes];
}

const VERSION_NODE_PREFIX = "version:";
const ASSET_NODE_PREFIX = "asset:";

/**
 * Derive read-only edges from domain relations (ADR-0007 §4): version lineage
 * and asset references (`version_assets`). Every edge carries `derived: true`.
 */
export function deriveCanvasEdges(model: CanvasModel): Edge[] {
  const edges: Edge[] = [];

  for (const version of model.versions) {
    if (!version.parentVersionId) continue;
    edges.push({
      id: `derived:version:${version.parentVersionId}->${version.id}`,
      source: `${VERSION_NODE_PREFIX}${version.parentVersionId}`,
      target: `${VERSION_NODE_PREFIX}${version.id}`,
      sourceHandle: "child",
      targetHandle: "parent",
      type: "smoothstep",
      label: `V${version.parentVersionId.replace(/^v/, "")} → V${version.number}`,
      data: { derived: true, edgeType: "version_parent", derivedFrom: "parent_version_id" },
    });
  }

  const versionNumber = new Map(model.versions.map((v) => [v.id, v.number]));
  for (const asset of model.assets) {
    if (asset.status === "archived") continue;
    for (const versionId of asset.usedByVersionIds) {
      const number = versionNumber.get(versionId) ?? versionId;
      edges.push({
        id: `derived:asset:${asset.id}->version:${versionId}`,
        source: `${ASSET_NODE_PREFIX}${asset.id}`,
        target: `${VERSION_NODE_PREFIX}${versionId}`,
        sourceHandle: "asset-out",
        targetHandle: "asset-in",
        type: "smoothstep",
        label: `已用于 V${number}`,
        data: { derived: true, edgeType: "version_asset", derivedFrom: "version_assets" },
      });
    }
  }

  return edges;
}
