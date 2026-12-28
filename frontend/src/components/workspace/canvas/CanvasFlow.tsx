import { useCallback, useMemo } from "react";
import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useViewport,
  type Edge,
  type NodeMouseHandler,
  type NodeTypes,
  type OnMoveEnd,
  type OnNodeDrag,
  type OnNodesChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Maximize2Icon, MinusIcon, PlusIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { isHiddenChatCardKind } from "@/lib/card-filters";
import {
  CANVAS_ZOOM_MAX,
  CANVAS_ZOOM_MIN,
  buildCanvasGraph,
  canvasAssetPlaceholders,
  canvasGroupFlowId,
  canvasGroupIdFromFlowId,
  isCanvasGroupFlowId,
  type CanvasPosition,
} from "@/lib/canvas-graph";
import type { Card, OverviewTeamMember, VersionSummary } from "@/lib/types";
import type { Asset, CanvasSnapshot, CanvasViewport } from "@/lib/workspace-types";
import { CanvasGroupNodeView, CanvasNodeView } from "./CanvasNodes";
import {
  CanvasNodeActionsContext,
  canvasBotInfo,
  type CanvasFlowNode,
  type CanvasFlowNodeData,
  type CanvasNodeActions,
  type CanvasNodeKind,
} from "./canvas-types";

const NODE_TYPES = {
  canvasNode: CanvasNodeView,
  canvasGroup: CanvasGroupNodeView,
} as unknown as NodeTypes;

const KIND_BY_ITEM: Record<string, CanvasNodeKind> = {
  version: "version",
  preview: "preview",
  card: "card",
  bot: "bot",
  asset: "asset",
};

export interface CanvasFlowProps {
  snapshot: CanvasSnapshot;
  pendingNodes: Record<string, CanvasPosition>;
  pendingGroups: Record<string, CanvasPosition>;
  assets: Asset[];
  versions: VersionSummary[];
  cards: Card[];
  team: OverviewTeamMember[];
  botStates: Record<string, string>;
  actions: CanvasNodeActions;
  onNodePositionChange: (nodeId: string, x: number, y: number) => void;
  onGroupPositionChange: (groupId: string, x: number, y: number) => void;
  onNodeDragStop: (nodeId: string) => void;
  onGroupDragStop: (groupId: string) => void;
  onViewportChange: (viewport: CanvasViewport) => void;
  onNodeClick: (node: CanvasFlowNode) => void;
}

function CanvasFlowCanvas({
  snapshot,
  pendingNodes,
  pendingGroups,
  assets,
  versions,
  cards,
  team,
  botStates,
  onNodePositionChange,
  onGroupPositionChange,
  onNodeDragStop,
  onGroupDragStop,
  onViewportChange,
  onNodeClick,
}: CanvasFlowProps) {
  const graph = useMemo(
    () => buildCanvasGraph(snapshot, pendingNodes, pendingGroups),
    [snapshot, pendingNodes, pendingGroups],
  );
  const placeholders = useMemo(
    () => canvasAssetPlaceholders(snapshot, assets),
    [snapshot, assets],
  );
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  const viewport = useViewport();

  const hiddenCardNodeIds = useMemo(() => {
    const hidden = new Set<string>();
    const kindByCardId = new Map(cards.map((card) => [card.id, card.kind]));
    for (const node of snapshot.nodes) {
      if (node.item_type !== "card") continue;
      if (isHiddenChatCardKind(kindByCardId.get(node.ref_id))) hidden.add(node.id);
    }
    return hidden;
  }, [snapshot.nodes, cards]);

  const flowNodes = useMemo<CanvasFlowNode[]>(() => {
    const rawById = new Map(snapshot.nodes.map((node) => [node.id, node]));
    const versionById = new Map(versions.map((version) => [version.id, version]));
    const assetById = new Map(assets.map((asset) => [asset.id, asset]));
    const cardById = new Map(cards.map((card) => [card.id, card]));
    const result: CanvasFlowNode[] = [];

    for (const group of graph.groups) {
      result.push({
        id: canvasGroupFlowId(group.id),
        type: "canvasGroup",
        position: { x: group.x, y: group.y },
        width: group.width,
        height: group.height,
        style: { width: group.width, height: group.height },
        data: { kind: "group", groupLabel: group.label },
        draggable: true,
        selectable: false,
        connectable: false,
        zIndex: -1,
      });
    }

    for (const node of graph.nodes) {
      if (hiddenCardNodeIds.has(node.id)) continue;
      const kind = KIND_BY_ITEM[node.itemType] ?? "unknown";
      const data: CanvasFlowNodeData = {
        kind,
        flowNode: rawById.get(node.id),
      };
      if (kind === "version" || kind === "preview") {
        data.version = versionById.get(node.refId);
      } else if (kind === "asset") {
        data.asset = assetById.get(node.refId);
      } else if (kind === "card") {
        data.card = cardById.get(node.refId);
      } else if (kind === "bot") {
        data.bot = canvasBotInfo(node, team, botStates);
      }
      result.push({
        id: node.id,
        type: "canvasNode",
        position: { x: node.x, y: node.y },
        width: node.width,
        height: node.height,
        style: { width: node.width, height: node.height },
        data,
        draggable: true,
        selectable: true,
        connectable: false,
        zIndex: Math.max(0, node.zIndex),
      });
    }

    for (const placeholder of placeholders) {
      const data: CanvasFlowNodeData = {
        kind: "asset",
        asset: assetById.get(placeholder.assetId),
        assetId: placeholder.assetId,
        placeholder: true,
      };
      result.push({
        id: placeholder.id,
        type: "canvasNode",
        position: { x: placeholder.x, y: placeholder.y },
        width: placeholder.width,
        height: placeholder.height,
        style: { width: placeholder.width, height: placeholder.height },
        data,
        draggable: false,
        selectable: false,
        connectable: false,
        zIndex: 2,
      });
    }
    return result;
  }, [graph, snapshot.nodes, versions, assets, cards, team, botStates, placeholders, hiddenCardNodeIds]);

  const flowEdges = useMemo<Edge[]>(
    () =>
      graph.edges
        .filter((edge) => !hiddenCardNodeIds.has(edge.source) && !hiddenCardNodeIds.has(edge.target))
        .map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        type: "smoothstep",
        label: edge.label ?? undefined,
        style: {
          stroke: "#b04619",
          strokeWidth: 1.4,
          strokeDasharray: edge.derived ? "5 4" : undefined,
        },
        labelStyle: { fontSize: 10, fill: "#5d534d" },
        labelBgStyle: { fill: "#faf6f1", fillOpacity: 0.92 },
        labelBgPadding: [4, 2] as [number, number],
      })),
    [graph.edges, hiddenCardNodeIds],
  );

  const handleNodesChange = useCallback<OnNodesChange<CanvasFlowNode>>(
    (changes) => {
      for (const change of changes) {
        if (change.type !== "position" || !change.position) continue;
        if (isCanvasGroupFlowId(change.id)) {
          onGroupPositionChange(
            canvasGroupIdFromFlowId(change.id),
            change.position.x,
            change.position.y,
          );
        } else if (!change.id.startsWith("placeholder:")) {
          onNodePositionChange(change.id, change.position.x, change.position.y);
        }
      }
    },
    [onGroupPositionChange, onNodePositionChange],
  );

  const handleNodeDragStop = useCallback<OnNodeDrag<CanvasFlowNode>>(
    (_event, node) => {
      if (isCanvasGroupFlowId(node.id)) {
        onGroupPositionChange(
          canvasGroupIdFromFlowId(node.id),
          node.position.x,
          node.position.y,
        );
        onGroupDragStop(canvasGroupIdFromFlowId(node.id));
      } else if (!node.id.startsWith("placeholder:")) {
        onNodePositionChange(node.id, node.position.x, node.position.y);
        onNodeDragStop(node.id);
      }
    },
    [onGroupDragStop, onGroupPositionChange, onNodeDragStop, onNodePositionChange],
  );

  const handleNodeClick = useCallback<NodeMouseHandler<CanvasFlowNode>>(
    (_event, node) => {
      if (isCanvasGroupFlowId(node.id)) return;
      const clicked = flowNodes.find((item) => item.id === node.id) ?? node;
      onNodeClick(clicked);
    },
    [flowNodes, onNodeClick],
  );

  const handleMoveEnd = useCallback<OnMoveEnd>(
    (_event, nextViewport) => {
      onViewportChange({ x: nextViewport.x, y: nextViewport.y, zoom: nextViewport.zoom });
    },
    [onViewportChange],
  );

  return (
    <div className="flex min-h-0 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-border bg-card px-2 py-1.5">
        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="outline"
            size="icon-xs"
            aria-label="缩小画布"
            data-testid="canvas-zoom-out"
            onClick={() => void zoomOut({ duration: 120 })}
          >
            <MinusIcon className="size-3" aria-hidden="true" />
          </Button>
          <span
            data-testid="canvas-zoom"
            className="w-10 text-center text-[11px] tabular-nums text-body"
          >
            {Math.round(viewport.zoom * 100)}%
          </span>
          <Button
            type="button"
            variant="outline"
            size="icon-xs"
            aria-label="放大画布"
            data-testid="canvas-zoom-in"
            onClick={() => void zoomIn({ duration: 120 })}
          >
            <PlusIcon className="size-3" aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            data-testid="canvas-fit-view"
            onClick={() => void fitView({ padding: 0.2, duration: 150 })}
          >
            <Maximize2Icon className="size-3" aria-hidden="true" />
            适应视图
          </Button>
        </div>
        <div className="ml-auto flex items-center gap-2 text-[10px] text-muted-foreground">
          <span data-testid="canvas-derived-count">派生边 {graph.edges.length}</span>
          {graph.unresolvedEdgeCount > 0 && (
            <span
              title="指向未上画布对象（例如工单）的派生边不绘制"
              data-testid="canvas-unresolved-edges"
            >
              · 未绘制 {graph.unresolvedEdgeCount}
            </span>
          )}
          <span className="rounded-full bg-secondary px-1.5 py-0.5">
            {Math.round(CANVAS_ZOOM_MIN * 100)}%–{Math.round(CANVAS_ZOOM_MAX * 100)}%
          </span>
        </div>
      </div>

      <div
        className="h-[480px] min-h-[360px] w-full overflow-hidden rounded-xl border border-border bg-[#f6f1ea]"
        data-testid="canvas-flow"
      >
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={NODE_TYPES}
          onNodesChange={handleNodesChange}
          onNodeDragStop={handleNodeDragStop}
          onNodeClick={handleNodeClick}
          onMoveEnd={handleMoveEnd}
          defaultViewport={snapshot.viewport}
          minZoom={CANVAS_ZOOM_MIN}
          maxZoom={CANVAS_ZOOM_MAX}
          nodesConnectable={false}
          deleteKeyCode={null}
          onlyRenderVisibleElements
          proOptions={{ hideAttribution: false }}
        >
          <Background gap={18} size={1} color="#e2d8cc" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </div>
  );
}

export function CanvasFlow(props: CanvasFlowProps) {
  return (
    <CanvasNodeActionsContext.Provider value={props.actions}>
      <ReactFlowProvider>
        <CanvasFlowCanvas {...props} />
      </ReactFlowProvider>
    </CanvasNodeActionsContext.Provider>
  );
}
