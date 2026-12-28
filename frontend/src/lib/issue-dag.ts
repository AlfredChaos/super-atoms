import dagre from "@dagrejs/dagre";

import type { Issue, IssueDagEdge, IssueStatus } from "@/lib/types";

export const DAG_NODE_WIDTH = 216;
export const DAG_NODE_HEIGHT = 96;
export const DAG_MARGIN_X = 28;
export const DAG_MARGIN_TOP = 44;
export const DAG_MARGIN_BOTTOM = 24;
export const DAG_RANK_SEP = 72;
export const DAG_NODE_SEP = 24;

export interface DagLayoutNode {
  id: string;
  key: string;
  title: string;
  status: IssueStatus;
  priority: Issue["priority"];
  blocked: boolean;
  assignee: string | null;
  x: number;
  y: number;
  width: number;
  height: number;
  layerIndex: number;
}

export interface DagLayoutEdge {
  id: string;
  source: string;
  target: string;
  hot: boolean;
}

export interface DagLayer {
  index: number;
  label: string;
  issueIds: string[];
  count: number;
  concurrent: boolean;
  x: number;
  y: number;
}

export interface IssueDagLayout {
  nodes: DagLayoutNode[];
  edges: DagLayoutEdge[];
  layers: DagLayer[];
  width: number;
  height: number;
}

export interface IssueDagLayoutInput {
  issues: Issue[];
  edges?: IssueDagEdge[];
  layers?: string[][];
}

export function dagLayerLabel(index: number, count: number): string {
  const prefix = `L${index + 1}`;
  if (count > 1) return `${prefix} · ${count} 项可并发`;
  return `${prefix} · ${count} 项`;
}

/** Normalize dependency edges to `depends_on -> issue` (work flows dependency first). */
function normalizedEdges(issues: Issue[], edges?: IssueDagEdge[]): Array<{ source: string; target: string }> {
  const ids = new Set(issues.map((issue) => issue.id));
  const pairs = edges
    ? edges.map((edge) => ({
        source: edge.depends_on_issue_id,
        target: edge.issue_id,
      }))
    : issues.flatMap((issue) =>
        issue.depends_on
          .filter((dep) => ids.has(dep))
          .map((dep) => ({ source: dep, target: issue.id })),
      );
  const seen = new Set<string>();
  return pairs.filter((pair) => {
    if (!ids.has(pair.source) || !ids.has(pair.target) || pair.source === pair.target) return false;
    const key = `${pair.source}->${pair.target}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * Topological layers by dependency depth (longest path from any root), which
 * matches the backend's `layers` projection: every issue sits after all of its
 * dependencies and same-layer issues are mutually independent (parallelizable).
 */
function computeLayers(
  issues: Issue[],
  pairs: Array<{ source: string; target: string }>,
): string[][] {
  const ids = issues.map((issue) => issue.id);
  const deps = new Map<string, string[]>();
  for (const id of ids) deps.set(id, []);
  for (const pair of pairs) deps.get(pair.target)?.push(pair.source);

  const depth = new Map<string, number>();
  const visiting = new Set<string>();
  const depthOf = (id: string): number => {
    const cached = depth.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0; // cycles are rejected by the API; stay finite defensively
    visiting.add(id);
    const parents = deps.get(id) ?? [];
    const next = parents.length === 0 ? 0 : Math.max(...parents.map((parent) => depthOf(parent) + 1));
    visiting.delete(id);
    depth.set(id, next);
    return next;
  };

  for (const id of ids) depthOf(id);
  const layerCount = ids.length === 0 ? 0 : Math.max(...ids.map((id) => depth.get(id) ?? 0)) + 1;
  const layers: string[][] = Array.from({ length: layerCount }, () => []);
  for (const id of ids) layers[depth.get(id) ?? 0].push(id);
  return layers.filter((layer) => layer.length > 0);
}

function normalizeLayers(
  issues: Issue[],
  pairs: Array<{ source: string; target: string }>,
  provided?: string[][],
): string[][] {
  const ids = issues.map((issue) => issue.id);
  const idSet = new Set(ids);
  if (!provided || provided.length === 0) return computeLayers(issues, pairs);

  const seen = new Set<string>();
  const layers: string[][] = [];
  for (const rawLayer of provided) {
    const layer = rawLayer.filter((id) => {
      if (!idSet.has(id) || seen.has(id)) return false;
      seen.add(id);
      return true;
    });
    if (layer.length > 0) layers.push(layer);
  }
  const computed = computeLayers(issues, pairs);
  const computedLayerById = new Map<string, number>();
  computed.forEach((layer, index) => {
    for (const id of layer) computedLayerById.set(id, index);
  });
  for (const id of ids) {
    if (seen.has(id)) continue;
    const layerIndex = computedLayerById.get(id) ?? layers.length;
    while (layers.length <= layerIndex) layers.push([]);
    layers[layerIndex].push(id);
    seen.add(id);
  }
  return layers.filter((layer) => layer.length > 0);
}

/**
 * Layered DAG layout (ADR-0011): @dagrejs/dagre positions nodes left-to-right
 * by dependency rank; each layer is rendered as a column of parallelizable
 * issues with a `L<n> · <count> 项可并发` header.
 */
export function computeIssueDagLayout(input: IssueDagLayoutInput): IssueDagLayout {
  const issues = [...input.issues].sort((a, b) => a.number - b.number || a.id.localeCompare(b.id));
  if (issues.length === 0) {
    return { nodes: [], edges: [], layers: [], width: 0, height: 0 };
  }

  const pairs = normalizedEdges(issues, input.edges);
  const layers = normalizeLayers(issues, pairs, input.layers);
  const layerIndexById = new Map<string, number>();
  layers.forEach((layer, index) => {
    for (const id of layer) layerIndexById.set(id, index);
  });

  const graph = new dagre.graphlib.Graph();
  graph.setGraph({
    rankdir: "LR",
    nodesep: DAG_NODE_SEP,
    ranksep: DAG_RANK_SEP,
    marginx: DAG_MARGIN_X,
    marginy: DAG_MARGIN_TOP,
  });
  graph.setDefaultEdgeLabel(() => ({}));

  for (const issue of issues) {
    graph.setNode(issue.id, { width: DAG_NODE_WIDTH, height: DAG_NODE_HEIGHT });
  }
  for (const pair of pairs) {
    graph.setEdge(pair.source, pair.target);
  }
  dagre.layout(graph);

  const statusById = new Map(issues.map((issue) => [issue.id, issue.status]));
  const nodes: DagLayoutNode[] = issues.map((issue) => {
    const position = graph.node(issue.id) as { x?: number; y?: number } | undefined;
    const centerX = typeof position?.x === "number" ? position.x : DAG_MARGIN_X + DAG_NODE_WIDTH / 2;
    const centerY = typeof position?.y === "number" ? position.y : DAG_MARGIN_TOP + DAG_NODE_HEIGHT / 2;
    return {
      id: issue.id,
      key: issue.key,
      title: issue.title,
      status: issue.status,
      priority: issue.priority,
      blocked: issue.blocked,
      assignee: issue.assignee_agent_key ?? null,
      x: Math.round(centerX - DAG_NODE_WIDTH / 2),
      y: Math.round(centerY - DAG_NODE_HEIGHT / 2),
      width: DAG_NODE_WIDTH,
      height: DAG_NODE_HEIGHT,
      layerIndex: layerIndexById.get(issue.id) ?? 0,
    };
  });

  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const edges: DagLayoutEdge[] = pairs.map((pair) => ({
    id: `${pair.source}->${pair.target}`,
    source: pair.source,
    target: pair.target,
    hot:
      statusById.get(pair.source) === "in_progress" ||
      statusById.get(pair.target) === "in_progress",
  }));

  const dagLayers: DagLayer[] = layers.map((ids, index) => {
    const layerNodes = ids
      .map((id) => nodeById.get(id))
      .filter((node): node is DagLayoutNode => Boolean(node));
    const minX = Math.min(...layerNodes.map((node) => node.x));
    return {
      index,
      label: dagLayerLabel(index, layerNodes.length),
      issueIds: ids,
      count: layerNodes.length,
      concurrent: layerNodes.length > 1,
      x: Math.round(minX),
      y: 10,
    };
  });

  const maxRight = Math.max(...nodes.map((node) => node.x + node.width));
  const maxBottom = Math.max(...nodes.map((node) => node.y + node.height));
  const width = Math.max(maxRight + DAG_MARGIN_X, ...dagLayers.map((layer) => layer.x + 160));
  const height = Math.max(maxBottom + DAG_MARGIN_BOTTOM, DAG_MARGIN_TOP + DAG_NODE_HEIGHT);

  return { nodes, edges, layers: dagLayers, width, height };
}
