import { createContext } from "react";
import type { Node } from "@xyflow/react";

import { botProfileFor } from "@/lib/agent";
import type { Card, OverviewTeamMember, VersionSummary } from "@/lib/types";
import type { Asset, CanvasNode } from "@/lib/workspace-types";

export type CanvasNodeKind =
  | "version"
  | "preview"
  | "card"
  | "bot"
  | "asset"
  | "unknown"
  | "group";

export interface CanvasBotInfo {
  id: string;
  key: string;
  name: string;
  role?: string;
  status: string;
}

export interface CanvasFlowNodeData extends Record<string, unknown> {
  kind: CanvasNodeKind;
  flowNode?: CanvasNode;
  version?: VersionSummary;
  asset?: Asset;
  card?: Card;
  bot?: CanvasBotInfo;
  assetId?: string;
  placeholder?: boolean;
  groupLabel?: string;
}

export type CanvasFlowNode = Node<CanvasFlowNodeData>;

export interface CanvasNodeActions {
  openPreview: (versionId: string) => void;
  openCard: (cardId: string, card?: Card) => void;
  openBot: (bot: CanvasBotInfo) => void;
  retryAsset: (assetId: string) => void;
  retryingAssetIds: ReadonlySet<string>;
}

export const CanvasNodeActionsContext = createContext<CanvasNodeActions | null>(null);

export function canvasBotInfo(
  node: { refId: string; data: Record<string, unknown> },
  team: OverviewTeamMember[],
  botStates: Record<string, string>,
): CanvasBotInfo {
  const member = team.find(
    (item) => item.id === node.refId || `a_${item.key}` === node.refId || item.key === node.refId,
  );
  const key = member?.key ?? node.refId.replace(/^a_/, "");
  const profile = botProfileFor(key);
  const label = typeof node.data.label === "string" ? node.data.label : undefined;
  return {
    id: node.refId,
    key,
    name: member?.name ?? label ?? profile.name,
    role: member?.role ?? profile.role,
    status: botStates[key] ?? member?.status ?? "idle",
  };
}
