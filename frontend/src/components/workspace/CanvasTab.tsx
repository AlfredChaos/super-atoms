import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

const NODES: Node[] = [
  {
    id: "version-v1",
    position: { x: 40, y: 90 },
    data: { label: "V1 · 版本占位" },
    style: {
      width: 140,
      borderRadius: 12,
      border: "1px solid #E3DAD0",
      background: "#FFFFFF",
      fontSize: 12,
    },
  },
  {
    id: "version-v2",
    position: { x: 240, y: 90 },
    data: { label: "V2 · 版本占位" },
    style: {
      width: 140,
      borderRadius: 12,
      border: "1px solid #B04619",
      background: "#FFFFFF",
      fontSize: 12,
    },
  },
];

const EDGES: Edge[] = [{ id: "v1-v2", source: "version-v1", target: "version-v2" }];

/**
 * 画布 tab placeholder. @xyflow/react is imported only in this lazy chunk;
 * the real World Canvas (derived edges, assets, canvas_items persistence) is W2-F1.
 */
export default function CanvasTab() {
  return (
    <div className="flex flex-col gap-3" data-testid="canvas-tab">
      <div className="rounded-xl border border-dashed border-border px-3 py-2 text-xs leading-relaxed text-muted-foreground">
        画布占位 · World Canvas（版本 / 资产 / 派生边）将在 W2-F1 接入，这里只验证 @xyflow/react
        的懒加载分区。
      </div>
      <div className="h-[360px] w-full overflow-hidden rounded-xl border border-border bg-card">
        <ReactFlow
          nodes={NODES}
          edges={EDGES}
          nodesConnectable={false}
          fitView
          fitViewOptions={{ padding: 0.3 }}
          proOptions={{ hideAttribution: false }}
        >
          <Background gap={18} size={1} color="#e5ded6" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </div>
  );
}
