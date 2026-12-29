import { describe, expect, it } from "vitest";

import { computeIssueDagLayout, dagLayerLabel, dagNodeState } from "@/lib/issue-dag";
import type { Issue } from "@/lib/types";

function makeIssue(
  id: string,
  number: number,
  overrides: Partial<Issue> = {},
): Issue {
  return {
    id,
    project_id: "p_1",
    number,
    key: `SA-${number}`,
    title: `Issue ${number}`,
    description: "",
    status: "todo",
    priority: "medium",
    assignee_type: "none",
    labels: [],
    acceptance_checklist: [],
    depends_on: [],
    dependents: [],
    blocked: false,
    blocked_by: [],
    ...overrides,
  };
}

const A = makeIssue("i_a", 1, { status: "done", title: "基础骨架" });
const B = makeIssue("i_b", 2, {
  status: "in_progress",
  title: "预约表单",
  depends_on: ["i_a"],
});
const C = makeIssue("i_c", 3, { title: "菜单视觉", depends_on: ["i_b"] });
const D = makeIssue("i_d", 4, { title: "上线检查", depends_on: ["i_a", "i_b"] });

describe("dagNodeState", () => {
  it("classifies active, ready, review, done and idle nodes", () => {
    expect(dagNodeState(makeIssue("i_1", 1, { status: "in_progress" }))).toBe("active");
    expect(
      dagNodeState(
        makeIssue("i_2", 2, { status: "todo", blocked: false, assignee_type: "agent" }),
      ),
    ).toBe("ready");
    expect(dagNodeState(makeIssue("i_3", 3, { status: "in_review" }))).toBe("review");
    expect(dagNodeState(makeIssue("i_4", 4, { status: "done" }))).toBe("done");
  });

  it("keeps blocked, unassigned and owner-assigned todo issues idle", () => {
    expect(
      dagNodeState(
        makeIssue("i_1", 1, { status: "todo", blocked: true, assignee_type: "agent" }),
      ),
    ).toBe("idle");
    expect(
      dagNodeState(
        makeIssue("i_2", 2, { status: "todo", blocked: false, assignee_type: "none" }),
      ),
    ).toBe("idle");
    expect(
      dagNodeState(
        makeIssue("i_3", 3, { status: "todo", blocked: false, assignee_type: "owner" }),
      ),
    ).toBe("idle");
    expect(dagNodeState(makeIssue("i_4", 4, { status: "in_progress" }))).toBe("active");
    expect(dagNodeState(makeIssue("i_5", 5, { status: "todo", blocked: true, assignee_type: "owner" }))).toBe("idle");
  });
});

describe("computeIssueDagLayout", () => {
  it("lays out dependency layers left-to-right with @dagrejs/dagre and marks concurrent layers", () => {
    const layout = computeIssueDagLayout({
      issues: [D, B, A, C],
      layers: [["i_a"], ["i_b"], ["i_c", "i_d"]],
      edges: [
        { issue_id: "i_b", depends_on_issue_id: "i_a" },
        { issue_id: "i_c", depends_on_issue_id: "i_b" },
        { issue_id: "i_d", depends_on_issue_id: "i_a" },
        { issue_id: "i_d", depends_on_issue_id: "i_b" },
      ],
    });

    expect(layout.nodes.map((node) => node.id).sort()).toEqual(["i_a", "i_b", "i_c", "i_d"]);
    const byId = new Map(layout.nodes.map((node) => [node.id, node]));
    expect(byId.get("i_a")?.layerIndex).toBe(0);
    expect(byId.get("i_b")?.layerIndex).toBe(1);
    expect(byId.get("i_c")?.layerIndex).toBe(2);
    expect(byId.get("i_d")?.layerIndex).toBe(2);

    // Dependency rank increases left-to-right; parallel nodes share x, differ in y.
    expect(byId.get("i_a")!.x).toBeLessThan(byId.get("i_b")!.x);
    expect(byId.get("i_b")!.x).toBeLessThan(byId.get("i_c")!.x);
    expect(Math.abs(byId.get("i_c")!.x - byId.get("i_d")!.x)).toBeLessThanOrEqual(1);
    expect(byId.get("i_c")!.y).not.toBe(byId.get("i_d")!.y);
    for (const node of layout.nodes) {
      expect(Number.isFinite(node.x)).toBe(true);
      expect(Number.isFinite(node.y)).toBe(true);
      expect(node.x).toBeGreaterThanOrEqual(0);
      expect(node.y).toBeGreaterThanOrEqual(0);
      expect(node.width).toBeGreaterThan(0);
      expect(node.height).toBeGreaterThan(0);
    }

    expect(layout.layers).toHaveLength(3);
    expect(layout.layers.map((layer) => layer.label)).toEqual([
      "L1 · 1 项",
      "L2 · 1 项",
      "L3 · 2 项可并发",
    ]);
    expect(layout.layers.map((layer) => layer.concurrent)).toEqual([false, false, true]);
    expect(layout.layers[2].issueIds).toEqual(["i_c", "i_d"]);

    expect(layout.edges).toHaveLength(4);
    const edge = layout.edges.find((item) => item.source === "i_a" && item.target === "i_b");
    expect(edge).toBeDefined();
    expect(edge?.hot).toBe(true); // i_b is in_progress
    expect(layout.edges.find((item) => item.source === "i_c")).toBeUndefined();
    expect(layout.width).toBeGreaterThan(byId.get("i_c")!.x + byId.get("i_c")!.width);
    expect(layout.height).toBeGreaterThan(0);
  });

  it("derives layers and edges from depends_on when the API omits them", () => {
    const layout = computeIssueDagLayout({ issues: [C, A, B] });
    expect(layout.layers.map((layer) => layer.issueIds)).toEqual([["i_a"], ["i_b"], ["i_c"]]);
    expect(layout.layers.map((layer) => layer.label)).toEqual([
      "L1 · 1 项",
      "L2 · 1 项",
      "L3 · 1 项",
    ]);
    expect(layout.edges.map((edge) => `${edge.source}->${edge.target}`).sort()).toEqual([
      "i_a->i_b",
      "i_b->i_c",
    ]);
    // No in_progress issue in this chain? B is in_progress, so both incident edges are hot.
    expect(layout.edges.every((edge) => edge.hot)).toBe(true);
  });

  it("handles root siblings in one concurrent layer and ignores unknown edges", () => {
    const x = makeIssue("i_x", 5, { title: "Root X" });
    const y = makeIssue("i_y", 6, { title: "Root Y" });
    const layout = computeIssueDagLayout({
      issues: [x, y],
      edges: [{ issue_id: "i_y", depends_on_issue_id: "i_missing" }],
      layers: [["i_x", "i_y", "i_missing"]],
    });
    expect(layout.layers).toHaveLength(1);
    expect(layout.layers[0].label).toBe("L1 · 2 项可并发");
    expect(layout.layers[0].issueIds).toEqual(["i_x", "i_y"]);
    expect(layout.edges).toEqual([]);
    expect(layout.nodes).toHaveLength(2);
  });

  it("wraps layers with more than 3 nodes into sibling sub-columns and keeps height bounded", () => {
    const nodes = Array.from({ length: 7 }, (_, index) => makeIssue(`i_${index + 1}`, index + 1));
    const layout = computeIssueDagLayout({
      issues: nodes,
      layers: [nodes.map((node) => node.id)],
      width: 1036,
    });
    expect(layout.nodes).toHaveLength(7);
    const xs = [...new Set(layout.nodes.map((node) => node.x))].sort((a, b) => a - b);
    expect(xs).toHaveLength(3);
    for (const x of xs) {
      expect(layout.nodes.filter((node) => node.x === x).length).toBeLessThanOrEqual(3);
    }
    expect(layout.height).toBeLessThanOrEqual(400);
    expect(layout.width).toBeGreaterThanOrEqual(1036);
    for (const node of layout.nodes) {
      expect(node.y).toBeGreaterThanOrEqual(0);
      expect(node.y + node.height).toBeLessThanOrEqual(layout.height);
    }
  });

  it("returns an empty layout for no issues", () => {
    expect(computeIssueDagLayout({ issues: [] })).toEqual({
      nodes: [],
      edges: [],
      layers: [],
      width: 0,
      height: 0,
    });
  });

  it("formats layer labels by concurrency count", () => {
    expect(dagLayerLabel(0, 1)).toBe("L1 · 1 项");
    expect(dagLayerLabel(2, 3)).toBe("L3 · 3 项可并发");
  });
});
