import { useMemo } from "react";
import {
  Background,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { CircleAlertIcon } from "lucide-react";
import { cn } from "cn";

import { ISSUE_PRIORITY_LABELS, ISSUE_STATUS_LABELS } from "@/lib/issue-board";
import { computeIssueDagLayout, type IssueDagLayoutInput } from "@/lib/issue-dag";
import type { Issue, IssueDagEdge, IssuePriority, IssueStatus } from "@/lib/types";

interface IssueNodeData extends Record<string, unknown> {
  issueId: string;
  issueKey: string;
  title: string;
  status: IssueStatus;
  priority: IssuePriority;
  blocked: boolean;
  activeTicketId: string | null;
}

type IssueFlowNode = Node<IssueNodeData, "issue">;

function IssueNodeView({ data, selected }: NodeProps<IssueFlowNode>) {
  const statusLabel = ISSUE_STATUS_LABELS[data.status] ?? data.status;
  const showBlocked = data.blocked && data.status !== "done";
  return (
    <div
      className={cn(
        "flex h-full w-full flex-col gap-1.5 rounded-xl border bg-card p-2.5 text-left shadow-sm",
        data.status === "in_progress" && "border-primary/60 ring-1 ring-primary/25",
        data.status === "done" && "opacity-80",
        showBlocked && "border-destructive/40",
        selected && "ring-2 ring-ring",
      )}
      data-testid={`dag-node-${data.issueKey}`}
      data-status={data.status}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!size-1.5 !border-0 !bg-transparent !opacity-0"
      />
      <div className="flex items-center justify-between gap-1">
        <span className="font-mono text-[10px] text-muted-foreground">{data.issueKey}</span>
        <span className="flex items-center gap-1">
          {showBlocked && (
            <CircleAlertIcon className="size-3 text-destructive" aria-hidden="true" />
          )}
          <span
            className={cn(
              "rounded-full px-1.5 py-0.5 text-[9.5px] font-medium",
              data.status === "done"
                ? "bg-success-soft text-success"
                : data.status === "in_progress"
                  ? "bg-primary/10 text-primary"
                  : "bg-secondary text-muted-foreground",
            )}
          >
            {statusLabel}
          </span>
        </span>
      </div>
      <span className="line-clamp-2 text-[12px] font-medium leading-snug text-foreground">
        {data.title}
      </span>
      <span className="mt-auto flex items-center justify-between text-[10px] text-muted-foreground">
        <span>优先级 {ISSUE_PRIORITY_LABELS[data.priority] ?? data.priority}</span>
        {data.activeTicketId && (
          <span className="font-mono" title="活跃 Ticket">
            ticket
          </span>
        )}
      </span>
      <Handle
        type="source"
        position={Position.Right}
        className="!size-1.5 !border-0 !bg-transparent !opacity-0"
      />
    </div>
  );
}

const NODE_TYPES = { issue: IssueNodeView };

export interface IssueDagProps {
  issues: Issue[];
  edges?: IssueDagEdge[];
  layers?: string[][];
  onOpenIssue: (issueId: string) => void;
}

/** Dependency DAG: @dagrejs/dagre layered layout rendered with React Flow. */
export default function IssueDag({ issues, edges, layers, onOpenIssue }: IssueDagProps) {
  const layout = useMemo(
    () =>
      computeIssueDagLayout({
        issues,
        edges,
        layers,
      } satisfies IssueDagLayoutInput),
    [issues, edges, layers],
  );

  const flowNodes = useMemo<IssueFlowNode[]>(
    () =>
      layout.nodes.map((node) => ({
        id: node.id,
        type: "issue",
        position: { x: node.x, y: node.y },
        width: node.width,
        height: node.height,
        data: {
          issueId: node.id,
          issueKey: node.key,
          title: node.title,
          status: node.status,
          priority: node.priority,
          blocked: node.blocked,
          activeTicketId:
            issues.find((issue) => issue.id === node.id)?.active_ticket_id ?? null,
        },
      })),
    [layout.nodes, issues],
  );

  const flowEdges = useMemo<Edge[]>(
    () =>
      layout.edges.map((edge) => {
        const color = edge.hot ? "#b04619" : "#c9b9a9";
        return {
          id: edge.id,
          source: edge.source,
          target: edge.target,
          type: "smoothstep",
          animated: false,
          style: { stroke: color, strokeWidth: edge.hot ? 2 : 1.5 },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 18, height: 18 },
          data: { hot: edge.hot },
        };
      }),
    [layout.edges],
  );

  if (layout.nodes.length === 0) {
    return (
      <div
        className="rounded-xl border border-dashed border-border p-8 text-center text-xs text-muted-foreground"
        data-testid="issues-dag-empty"
      >
        暂无 Issue，创建后即可查看依赖分层。
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-border bg-card" data-testid="issues-dag">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2">
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 bg-primary" />
            依赖边（进行中高亮）
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 bg-border" />
            已完成依赖
          </span>
        </div>
        <span className="text-[11px] text-muted-foreground">
          共 {layout.layers.length} 层 · {layout.nodes.length} 个 Issue
        </span>
      </div>
      <div className="scrollbar-thin overflow-auto">
        <div
          className="relative"
          style={{ width: layout.width, height: layout.height }}
          data-testid="issues-dag-canvas"
        >
          {layout.layers.map((layer) => (
            <div
              key={layer.index}
              data-testid="dag-layer-label"
              className="pointer-events-none absolute flex items-center gap-1.5 whitespace-nowrap font-mono text-[10px] text-muted-foreground"
              style={{ left: layer.x, top: layer.y }}
            >
              <span
                className={cn(
                  "inline-block size-1.5 rounded-full",
                  layer.concurrent ? "bg-success" : "bg-muted-foreground/50",
                )}
              />
              <span>{layer.label}</span>
            </div>
          ))}
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={NODE_TYPES}
            onNodeClick={(_event, node) => onOpenIssue(node.id)}
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable
            panOnDrag={false}
            zoomOnScroll={false}
            zoomOnPinch={false}
            zoomOnDoubleClick={false}
            preventScrolling={false}
            proOptions={{ hideAttribution: true }}
            style={{ width: layout.width, height: layout.height }}
            data-testid="issues-dag-flow"
          >
            <Background gap={18} size={1} color="#e5ded6" />
          </ReactFlow>
        </div>
      </div>
      <div className="border-t border-border px-3 py-2 text-[11px] text-muted-foreground">
        每列一层 · 层内 Issue 可并发（{layout.layers.map((layer) => layer.label).join(" / ")}
        ）· 点击节点查看详情
      </div>
    </div>
  );
}
