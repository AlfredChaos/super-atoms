import { describe, expect, it } from "vitest";

import {
  assigneeLabel,
  columnDroppableId,
  countIssueDistribution,
  groupIssuesByStatus,
  parseColumnDroppableId,
  resolveBoardDrop,
} from "@/lib/issue-board";
import type { Issue } from "@/lib/types";

function makeIssue(id: string, number: number, overrides: Partial<Issue> = {}): Issue {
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

const ISSUES = [
  makeIssue("i_1", 1, { status: "todo", priority: "low" }),
  makeIssue("i_2", 2, { status: "todo", priority: "high" }),
  makeIssue("i_3", 3, { status: "in_progress", priority: "medium" }),
  makeIssue("i_4", 4, { status: "done", priority: "medium" }),
];

describe("issue board helpers", () => {
  it("maps drag active/over ids to a status change target", () => {
    expect(resolveBoardDrop(ISSUES, "i_1", columnDroppableId("in_progress"))).toEqual({
      issueId: "i_1",
      fromStatus: "todo",
      toStatus: "in_progress",
    });
    // Dropping onto another card uses that card's column.
    expect(resolveBoardDrop(ISSUES, "i_2", "i_4")).toEqual({
      issueId: "i_2",
      fromStatus: "todo",
      toStatus: "done",
    });
    // Same column, missing/unknown over target or active id are no-ops.
    expect(resolveBoardDrop(ISSUES, "i_1", columnDroppableId("todo"))).toBeNull();
    expect(resolveBoardDrop(ISSUES, "i_1", "i_2")).toBeNull();
    expect(resolveBoardDrop(ISSUES, "i_1", null)).toBeNull();
    expect(resolveBoardDrop(ISSUES, "i_1", "unknown")).toBeNull();
    expect(resolveBoardDrop(ISSUES, "missing", columnDroppableId("done"))).toBeNull();
  });

  it("parses only known column droppable ids", () => {
    for (const status of ["todo", "in_progress", "in_review", "done"] as const) {
      expect(parseColumnDroppableId(columnDroppableId(status))).toBe(status);
    }
    expect(parseColumnDroppableId("column:blocked")).toBeNull();
    expect(parseColumnDroppableId("i_1")).toBeNull();
  });

  it("groups issues by status, ordered by priority then number", () => {
    const grouped = groupIssuesByStatus(ISSUES);
    expect(grouped.todo.map((issue) => issue.id)).toEqual(["i_2", "i_1"]);
    expect(grouped.in_progress.map((issue) => issue.id)).toEqual(["i_3"]);
    expect(grouped.in_review).toEqual([]);
    expect(grouped.done.map((issue) => issue.id)).toEqual(["i_4"]);
  });

  it("counts the issue distribution used in project headers", () => {
    expect(countIssueDistribution(ISSUES)).toEqual({
      total: 4,
      done: 1,
      todo: 2,
      in_progress: 1,
      in_review: 0,
    });
  });

  it("labels assignees with agent names when available", () => {
    const names = new Map([["a_nova", "Nova"]]);
    expect(
      assigneeLabel(
        { assignee_type: "agent", assignee_agent_id: "a_nova", assignee_agent_key: "nova" },
        names,
      ),
    ).toBe("Nova");
    expect(
      assigneeLabel({ assignee_type: "agent", assignee_agent_key: "pip" }),
    ).toBe("Pip");
    expect(assigneeLabel({ assignee_type: "owner" })).toBe("Owner");
    expect(assigneeLabel({ assignee_type: "none" })).toBe("未分配");
  });
});
