import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import IssueDag from "@/components/issues/IssueDag";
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

describe("IssueDag node states", () => {
  it("renders active, ready, review, done and idle nodes with data-state and labels", () => {
    const issues = [
      makeIssue("i_active", 1, {
        status: "in_progress",
        title: "执行中的任务",
        assignee_type: "agent",
        assignee_agent_key: "nova",
      }),
      makeIssue("i_ready", 2, {
        status: "todo",
        title: "下一步任务",
        assignee_type: "agent",
        assignee_agent_key: "nova",
      }),
      makeIssue("i_review", 3, { status: "in_review", title: "待验收任务" }),
      makeIssue("i_done", 4, { status: "done", title: "已完成任务" }),
      makeIssue("i_idle", 5, {
        status: "todo",
        title: "阻塞任务",
        blocked: true,
        depends_on: ["i_active"],
        assignee_type: "agent",
        assignee_agent_key: "nova",
      }),
    ];

    render(<IssueDag issues={issues} onOpenIssue={vi.fn()} />);

    const active = screen.getByTestId("dag-node-SA-1");
    expect(active).toHaveAttribute("data-state", "active");
    expect(active).toHaveClass("border-[#B04619]", "ring-2");
    expect(within(active).getByText("执行中")).toBeInTheDocument();

    const ready = screen.getByTestId("dag-node-SA-2");
    expect(ready).toHaveAttribute("data-state", "ready");
    expect(ready).toHaveClass("outline-dashed");
    expect(within(ready).getByText("下一步")).toBeInTheDocument();

    const review = screen.getByTestId("dag-node-SA-3");
    expect(review).toHaveAttribute("data-state", "review");
    expect(within(review).getByText("待验收", { selector: "span:not(.sr-only)" })).toBeInTheDocument();

    const done = screen.getByTestId("dag-node-SA-4");
    expect(done).toHaveAttribute("data-state", "done");
    expect(done).toHaveClass("opacity-80");
    expect(within(done).queryByText("执行中")).not.toBeInTheDocument();
    expect(within(done).queryByText("下一步")).not.toBeInTheDocument();
    expect(within(done).queryByText("待验收")).not.toBeInTheDocument();

    const idle = screen.getByTestId("dag-node-SA-5");
    expect(idle).toHaveAttribute("data-state", "idle");
    expect(within(idle).queryByText("执行中")).not.toBeInTheDocument();
    expect(within(idle).queryByText("下一步")).not.toBeInTheDocument();
    expect(within(idle).queryByText("待验收")).not.toBeInTheDocument();
  });
});
