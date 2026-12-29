import type { Issue, IssueDagEdge, IssueStatus } from "@/lib/types";

export const DAG_NODE_WIDTH = 164;
export const DAG_NODE_HEIGHT = 92;
export const DAG_CANVAS_WIDTH = 1036;
export const DAG_CANVAS_MIN_WIDTH = 920;
export const DAG_MARGIN_X = 8;
export const DAG_MARGIN_TOP = 36;
export const DAG_MARGIN_BOTTOM = 20;
export const DAG_MIN_HEIGHT = 360;
export const DAG_COLUMN_GAP_MIN = 24;
export const DAG_ROW_GAP = 20;
export const DAG_MAX_ROWS_PER_COLUMN = 3;

export type DagNodeState = "active" | "ready" | "review" | "done" | "idle";

/**
 * Visual state narrated on the dependency graph:
 * - active: an agent is working on it (in_progress)
 * - ready: todo, unblocked, assigned to an agent — the next task to start
 * - review: delivered, waiting for human acceptance (in_review)
 * - done: completed (weakened)
 * - idle: everything else (blocked todo, unassigned/owner todo, ...)
 */
export function dagNodeState(
  issue: Pick<Issue, "status" | "blocked" | "assignee_type">,
): DagNodeState {
  if (issue.status === "in_progress") return "active";
  if (issue.status === "in_review") return "review";
  if (issue.status === "done") return "done";
  if (issue.status === "todo" && !issue.blocked && issue.assignee_type === "agent") {
    return "ready";
  }
  return "idle";
}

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
  done: boolean;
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
  /** Target canvas width; columns spread across it so the graph fills the page. */
  width?: number;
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

function chunk<T>(items: T[], size: number): T[][] {
  const chunks: T[][] = [];
  for (let index = 0; index < items.length; index += size) {
    chunks.push(items.slice(index, index + size));
  }
  return chunks;
}

/**
 * Layered DAG layout: one column group per dependency layer, at most
 * `DAG_MAX_ROWS_PER_COLUMN` nodes stacked per column (overflow wraps into a
 * sibling column of the same layer). Columns spread across the target width so
 * the canvas fills the page, and height stays bounded so bottom nodes are
 * reachable by normal page scroll.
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

  const issueById = new Map(issues.map((issue) => [issue.id, issue]));
  const columns: Array<{ layerIndex: number; ids: string[] }> = [];
  for (let layerIndex = 0; layerIndex < layers.length; layerIndex += 1) {
    for (const ids of chunk(layers[layerIndex], DAG_MAX_ROWS_PER_COLUMN)) {
      columns.push({ layerIndex, ids });
    }
  }

  const minWidth =
    DAG_MARGIN_X * 2 +
    columns.length * DAG_NODE_WIDTH +
    Math.max(0, columns.length - 1) * DAG_COLUMN_GAP_MIN;
  const targetWidth = Math.max(
    input.width ?? DAG_CANVAS_WIDTH,
    DAG_CANVAS_MIN_WIDTH,
    minWidth,
  );
  const columnGap =
    columns.length > 1
      ? Math.max(
          DAG_COLUMN_GAP_MIN,
          (targetWidth - DAG_MARGIN_X * 2 - columns.length * DAG_NODE_WIDTH) /
            (columns.length - 1),
        )
      : 0;

  const maxRows = Math.max(...columns.map((column) => column.ids.length));
  const fullHeight = maxRows * DAG_NODE_HEIGHT + Math.max(0, maxRows - 1) * DAG_ROW_GAP;
  const height = Math.max(
    DAG_MIN_HEIGHT,
    DAG_MARGIN_TOP + fullHeight + DAG_MARGIN_BOTTOM,
  );

  const positionById = new Map<string, { x: number; y: number }>();
  const layerStartX = new Map<number, number>();
  columns.forEach((column, columnIndex) => {
    const x = DAG_MARGIN_X + columnIndex * (DAG_NODE_WIDTH + columnGap);
    if (!layerStartX.has(column.layerIndex)) layerStartX.set(column.layerIndex, x);
    const columnHeight =
      column.ids.length * DAG_NODE_HEIGHT + Math.max(0, column.ids.length - 1) * DAG_ROW_GAP;
    const startY = DAG_MARGIN_TOP + (fullHeight - columnHeight) / 2;
    column.ids.forEach((id, rowIndex) => {
      positionById.set(id, {
        x,
        y: startY + rowIndex * (DAG_NODE_HEIGHT + DAG_ROW_GAP),
      });
    });
  });

  const statusById = new Map(issues.map((issue) => [issue.id, issue.status]));
  const nodes: DagLayoutNode[] = issues.map((issue) => {
    const position = positionById.get(issue.id) ?? { x: DAG_MARGIN_X, y: DAG_MARGIN_TOP };
    return {
      id: issue.id,
      key: issue.key,
      title: issue.title,
      status: issue.status,
      priority: issue.priority,
      blocked: issue.blocked,
      assignee: issue.assignee_agent_key ?? null,
      x: Math.round(position.x),
      y: Math.round(position.y),
      width: DAG_NODE_WIDTH,
      height: DAG_NODE_HEIGHT,
      layerIndex: layerIndexById.get(issue.id) ?? 0,
    };
  });

  const edges: DagLayoutEdge[] = pairs.map((pair) => ({
    id: `${pair.source}->${pair.target}`,
    source: pair.source,
    target: pair.target,
    hot:
      statusById.get(pair.source) === "in_progress" ||
      statusById.get(pair.target) === "in_progress",
    done: statusById.get(pair.target) === "done",
  }));

  const dagLayers: DagLayer[] = layers.map((ids, index) => {
    const count = ids.filter((id) => issueById.has(id)).length;
    return {
      index,
      label: dagLayerLabel(index, count),
      issueIds: ids,
      count,
      concurrent: count > 1,
      x: Math.round(layerStartX.get(index) ?? DAG_MARGIN_X),
      y: 10,
    };
  });

  return { nodes, edges, layers: dagLayers, width: Math.round(targetWidth), height: Math.round(height) };
}
