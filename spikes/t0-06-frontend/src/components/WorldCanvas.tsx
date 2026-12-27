import { useMemo, useState } from "react"
import {
  Background,
  Controls,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type NodeTypes,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"

import { AssetNode, VersionNode } from "@/components/canvas-nodes"
import {
  deriveCanvasEdges,
  toFlowNodes,
  WORLD_CANVAS_DEMO,
  type WorldCanvasNode,
} from "@/lib/canvas-model"

const nodeTypes: NodeTypes = {
  version: VersionNode,
  asset: AssetNode,
}

export function WorldCanvas() {
  const initialNodes = useMemo(() => toFlowNodes(WORLD_CANVAS_DEMO), [])
  const derivedEdges = useMemo(() => deriveCanvasEdges(WORLD_CANVAS_DEMO), [])
  const [nodes, , onNodesChange] = useNodesState<WorldCanvasNode>(initialNodes)
  const [edges, , onEdgesChange] = useEdgesState(derivedEdges)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)

  const selectedNodes = nodes.filter((node) => node.selected)
  const selectedLabel =
    selectedNodes.length > 0
      ? selectedNodes
          .map((node) => {
            const data = node.data
            return data.kind === "version"
              ? `V${data.version.number} · ${data.version.title}`
              : `${data.asset.name}（${data.asset.kind}）`
          })
          .join(" / ")
      : selectedNodeId
        ? selectedNodeId
        : "拖动节点、滚轮缩放、拖空白平移；点击节点查看"

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>
          节点 {nodes.length}（版本 {WORLD_CANVAS_DEMO.versions.length} / 资产{" "}
          {WORLD_CANVAS_DEMO.assets.length}） · 派生边 {edges.length}（只读，不落库）
        </span>
        <span data-testid="canvas-selection">{selectedLabel}</span>
      </div>
      <div
        className="h-[520px] w-full overflow-hidden rounded-xl border bg-card"
        data-testid="world-canvas"
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={(_, node) => setSelectedNodeId(node.id)}
          nodesConnectable={false}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          minZoom={0.3}
          maxZoom={2}
          proOptions={{ hideAttribution: false }}
        >
          <Background gap={18} size={1} color="#e5ded6" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <div className="rounded-lg border border-dashed bg-card/60 p-3 font-mono text-[11px] leading-relaxed text-muted-foreground">
        <div>deriveCanvasEdges(model)：</div>
        {edges.map((edge) => (
          <div key={edge.id}>
            {edge.source} → {edge.target}
            {typeof edge.label === "string" ? ` · ${edge.label}` : ""}
          </div>
        ))}
      </div>
    </div>
  )
}
