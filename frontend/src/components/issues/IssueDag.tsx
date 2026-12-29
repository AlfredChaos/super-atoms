import { useEffect, useMemo, useRef, useState } from "react";
import {
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { CircleAlertIcon, UserIcon } from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import { IssuePriorityTag } from "@/components/issues/IssueBoard";
import { ISSUE_STATUS_LABELS, assigneeLabel } from "@/lib/issue-board";
import {
  DAG_CANVAS_WIDTH,
  computeIssueDagLayout,
  dagNodeState,
  type DagNodeState,
  type IssueDagLayoutInput,
} from "@/lib/issue-dag";
import type {
  Issue,
  IssueAssigneeType,
  IssueDagEdge,
  IssuePriority,
  IssueStatus,
} from "@/lib/types";

const STATUS_DOT: Record<IssueStatus, string> = {
  todo: "#B9ADA0",
  in_progress: "#B04619",
  in_review: "#B5852E",
  done: "#2A6E52",
};

interface IssueNodeData extends Record<string, unknown> {
  issueId: string;
  issueKey: string;
  title: string;
  status: IssueStatus;
  state: DagNodeState;
  priority: IssuePriority;
  blocked: boolean;
  assigneeType: IssueAssigneeType;
  assigneeKey: string | null;
  assigneeName: string;
  estimate: number | null;
  depsCount: number;
}

type IssueFlowNode = Node<IssueNodeData, "issue">;

function DagAssignee({
  type,
  agentKey,
  name,
}: {
  type: IssueAssigneeType;
  agentKey: string | null;
  name: string;
}) {
  if (type === "agent" && agentKey) {
    return <BotAvatar agent={agentKey} size={16} label={`${name} avatar`} className="shrink-0" />;
  }
  if (type === "owner") {
    return (
      <span
        className="grid size-4 shrink-0 place-items-center rounded-full bg-[#EEE9E3] font-display text-[7.5px] font-bold text-primary"
        aria-hidden="true"
      >
        {name.trim().charAt(0) || "O"}
      </span>
    );
  }
  return (
    <span
      className="grid size-4 shrink-0 place-items-center rounded-full bg-secondary text-muted-foreground"
      aria-hidden="true"
    >
      <UserIcon className="size-2.5" />
    </span>
  );
}

const NODE_STATE_LABELS: Record<DagNodeState, string | null> = {
  active: "执行中",
  ready: "下一步",
  review: "待验收",
  done: null,
  idle: null,
};

function IssueNodeView({ data, selected }: NodeProps<IssueFlowNode>) {
  const statusLabel = ISSUE_STATUS_LABELS[data.status] ?? data.status;
  const state = data.state;
  const stateLabel = NODE_STATE_LABELS[state];
  const showBlocked = data.blocked && data.status !== "done";
  return (
    <div
      className={cn(
        "flex h-full w-full flex-col gap-[5px] rounded-[12px] border bg-white px-[10px] pt-[9px] pb-[8px] text-left shadow-[0_6px_16px_rgba(104,62,38,0.06)] transition-[transform,box-shadow,border-color] duration-150 hover:-translate-y-px hover:shadow-[0_10px_22px_rgba(104,62,38,0.10)]",
        showBlocked
          ? "border-destructive/40"
          : state === "active"
            ? "border-[#B04619]"
            : state === "ready"
              ? "border-[#D9A98F]"
              : state === "review"
                ? "border-[#E8D5A8]"
                : "border-[#EDE4DA]",
        state === "active" && "ring-2 ring-[#B04619]/25",
        state === "ready" && "outline-1 outline-dashed outline-offset-2 outline-[#B04619]/40",
        state === "review" && "ring-1 ring-[#B5852E]/15",
        state === "done" && "opacity-80",
        selected && "ring-2 ring-ring",
      )}
      data-testid={`dag-node-${data.issueKey}`}
      data-status={data.status}
      data-state={state}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!size-1.5 !border-0 !bg-transparent !opacity-0"
      />
      <div className="flex min-w-0 items-center gap-1.5 font-mono text-[9px] text-muted-foreground">
        <span
          className="size-1.5 shrink-0 rounded-full"
          style={{ backgroundColor: STATUS_DOT[data.status] }}
          aria-hidden="true"
        />
        <span className="shrink-0">{data.issueKey}</span>
        {stateLabel && (
          <span
            className={cn(
              "inline-flex shrink-0 items-center gap-0.5 rounded-full px-1 py-px font-sans text-[8px] leading-[1.4] font-semibold whitespace-nowrap",
              state === "active" && "bg-[#FBEDE1] text-[#95400F]",
              state === "ready" &&
                "border border-dashed border-[#B04619]/45 bg-[#FDFBF8] text-[#95400F]",
              state === "review" && "bg-[#FBF1DD] text-[#855800]",
            )}
          >
            {state === "active" && (
              <i
                className="size-1 rounded-full bg-[#B04619] motion-safe:animate-pulse"
                aria-hidden="true"
              />
            )}
            {stateLabel}
          </span>
        )}
        {showBlocked && (
          <CircleAlertIcon className="size-2.5 shrink-0 text-destructive" aria-hidden="true" />
        )}
        <span className="sr-only">{statusLabel}</span>
        <IssuePriorityTag priority={data.priority} className="ml-auto text-[9px]" />
      </div>
      <span
        title={data.title}
        className={cn(
          "line-clamp-2 text-[11.5px] leading-[1.4] font-semibold text-foreground",
          data.status === "done" && "text-body",
        )}
      >
        {data.title}
      </span>
      <div className="mt-auto flex min-w-0 items-center gap-1 text-[9px] text-muted-foreground">
        <DagAssignee type={data.assigneeType} agentKey={data.assigneeKey} name={data.assigneeName} />
        <span className="max-w-[46px] truncate">{data.assigneeName}</span>
        {data.estimate !== null && data.estimate !== undefined && (
          <span className="font-mono">{data.estimate} pt</span>
        )}
        <span className="ml-auto font-mono whitespace-nowrap">
          {data.depsCount > 0 ? `依赖 ${data.depsCount}` : "无前置"}
        </span>
      </div>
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

/** Dependency DAG: layered columns (max 3 rows per column, overflow wraps) rendered with React Flow. */
export default function IssueDag({ issues, edges, layers, onOpenIssue }: IssueDagProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [canvasWidth, setCanvasWidth] = useState(DAG_CANVAS_WIDTH);

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    function measure() {
      const width = Math.floor(element?.getBoundingClientRect().width ?? 0);
      if (width > 0) setCanvasWidth(width);
    }
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const layout = useMemo(
    () =>
      computeIssueDagLayout({
        issues,
        edges,
        layers,
        width: canvasWidth,
      } satisfies IssueDagLayoutInput),
    [issues, edges, layers, canvasWidth],
  );

  const issueById = useMemo(() => new Map(issues.map((issue) => [issue.id, issue])), [issues]);

  const flowNodes = useMemo<IssueFlowNode[]>(
    () =>
      layout.nodes.map((node) => {
        const issue = issueById.get(node.id);
        return {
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
            state: issue ? dagNodeState(issue) : "idle",
            priority: node.priority,
            blocked: node.blocked,
            assigneeType: issue?.assignee_type ?? "none",
            assigneeKey: issue?.assignee_agent_key ?? null,
            assigneeName: issue ? assigneeLabel(issue) : "未分配",
            estimate: issue?.estimate ?? null,
            depsCount: issue?.depends_on?.length ?? 0,
          },
        };
      }),
    [layout.nodes, issueById],
  );

  const flowEdges = useMemo<Edge[]>(
    () =>
      layout.edges.map((edge) => {
        const color = edge.hot ? "#BB7A5A" : edge.done ? "#D8CCBF" : "#C9B9A9";
        return {
          id: edge.id,
          source: edge.source,
          target: edge.target,
          type: "smoothstep",
          animated: false,
          style: {
            stroke: color,
            strokeWidth: 1.5,
            strokeDasharray: edge.done && !edge.hot ? "4 4" : undefined,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
          data: { hot: edge.hot, done: edge.done },
        };
      }),
    [layout.edges],
  );

  if (layout.nodes.length === 0) {
    return (
      <div
        className="rounded-[18px] border border-dashed border-[#EDE4DA] bg-white p-8 text-center text-xs text-muted-foreground"
        data-testid="issues-dag-empty"
      >
        暂无 Issue，创建后即可查看依赖分层。
      </div>
    );
  }

  const maxConcurrent = Math.max(...layout.layers.map((layer) => layer.count), 0);

  return (
    <div
      className="rounded-[18px] border border-[#EDE4DA] bg-white px-4 pt-3.5 pb-[18px] shadow-[0_10px_28px_rgba(104,62,38,0.06)]"
      data-testid="issues-dag"
    >
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block w-[22px] border-t-[1.5px] border-[#C9B9A9]" aria-hidden="true" />
            箭头 = 前置依赖
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i
              className="inline-block w-[22px] border-t-[1.5px] border-dashed border-[#C9B9A9]"
              aria-hidden="true"
            />
            虚线 = 已完成
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i
              className="inline-block size-2 rounded-[2px] border border-[#2A6E52]/40 bg-[#E7F3EC]"
              aria-hidden="true"
            />
            同列 = 可并发
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i
              className="inline-block size-2 rounded-[2px] border border-[#B04619] bg-[#FBEDE1]"
              aria-hidden="true"
            />
            执行中
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i
              className="inline-block size-2 rounded-[2px] border border-dashed border-[#B04619]/55 bg-white"
              aria-hidden="true"
            />
            下一步
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i
              className="inline-block size-2 rounded-[2px] border border-[#E8D5A8] bg-[#FBF1DD]"
              aria-hidden="true"
            />
            待验收
          </span>
        </div>
        <span className="font-mono text-[10px] text-muted-foreground">
          {issues.length} 个 Issue · {layout.layers.length} 层依赖 · 最多 {maxConcurrent} 项可并发
        </span>
      </div>
      <div ref={scrollRef} className="scrollbar-thin overflow-x-auto pb-1">
        <div
          className="relative"
          style={{ width: layout.width, height: layout.height, minHeight: 360 }}
          data-testid="issues-dag-canvas"
        >
          {layout.layers.map((layer) => (
            <div
              key={layer.index}
              data-testid="dag-layer-label"
              className="pointer-events-none absolute flex items-center gap-1.5 font-mono text-[9.5px] tracking-[0.04em] whitespace-nowrap text-muted-foreground"
              style={{ left: layer.x, top: layer.y }}
            >
              <span
                className={cn(
                  "inline-block size-1.5 rounded-full",
                  layer.concurrent ? "bg-[#2A6E52]/55" : "bg-muted-foreground/35",
                )}
                aria-hidden="true"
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
          />
        </div>
      </div>
      <div className="mt-1 text-[11px] text-muted-foreground">
        每列一层 · 层内最多 3 行，超过自动换子列 · 点击节点查看详情
      </div>
    </div>
  );
}
