import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import IssueDrawer from "@/components/issues/IssueDrawer";
import { createQueryClient } from "@/lib/query-client";
import type { IssueDetail, IssueStatus } from "@/lib/types";
import { PROJECT_ID } from "./fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

function makeDetail(status: IssueStatus): IssueDetail {
  return {
    id: "i_1",
    project_id: PROJECT_ID,
    number: 1,
    key: "SA-1",
    title: "到店预约表单",
    description: "表单与校验",
    status,
    priority: "medium",
    assignee_type: "agent",
    assignee_agent_id: "a_nova",
    assignee_agent_key: "nova",
    labels: [],
    estimate: null,
    branch: null,
    acceptance_checklist: [],
    depends_on: [],
    dependents: [],
    blocked: false,
    blocked_by: [],
    active_ticket_id: null,
    created_at: "2026-12-28T04:00:00Z",
    updated_at: "2026-12-28T04:00:00Z",
    tickets: [],
    dependencies: [],
  };
}

function renderDrawer(initial: IssueDetail, patchError?: () => Response | undefined) {
  let issue = initial;
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path, body } = request;
    if (method === "GET" && path === `/api/issues/${initial.id}`) {
      return jsonResponse(issue);
    }
    if (method === "PATCH" && path === `/api/issues/${initial.id}`) {
      const error = patchError?.();
      if (error) return error;
      const patch = body as Partial<IssueDetail>;
      issue = { ...issue, ...patch };
      return jsonResponse(issue);
    }
    return undefined;
  });
  const queryClient = createQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <IssueDrawer
          projectId={PROJECT_ID}
          issueId={initial.id}
          agents={[]}
          onClose={vi.fn()}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetchMock, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("IssueDrawer human acceptance", () => {
  it("shows 验收通过 for in_review, PATCHes status=done and hides the button after success", async () => {
    const { fetchMock } = renderDrawer(makeDetail("in_review"));

    const accept = await screen.findByTestId("accept-issue-button");
    expect(accept).toHaveTextContent("验收通过");
    expect(screen.getByTestId("accept-hint")).toHaveTextContent(
      "任务已交付，等待你验收；通过后状态变为已完成",
    );

    fireEvent.click(accept);

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/issues/i_1" && init.method === "PATCH",
      );
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({ status: "done" });
    });
    await waitFor(() =>
      expect(screen.queryByTestId("accept-issue-button")).not.toBeInTheDocument(),
    );
    expect(screen.queryByTestId("accept-hint")).not.toBeInTheDocument();
    expect(screen.getByTestId("issue-drawer")).toHaveTextContent("已完成");
    expect(await screen.findByText("验收通过，已标记为已完成")).toBeInTheDocument();
  });

  it.each<IssueStatus>(["todo", "done"])("does not show the acceptance action for %s", async (status) => {
    renderDrawer(makeDetail(status));
    await screen.findByTestId("issue-drawer");
    await waitFor(() => expect(screen.getByTestId("issue-drawer-title")).toBeInTheDocument());
    expect(screen.queryByTestId("accept-issue-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("accept-hint")).not.toBeInTheDocument();
  });

  it("rolls back to in_review and surfaces the error when acceptance fails", async () => {
    renderDrawer(makeDetail("in_review"), () =>
      apiError(500, "internal_error", "accept failed", "req_accept"),
    );

    const accept = await screen.findByTestId("accept-issue-button");
    fireEvent.click(accept);

    expect(await screen.findByRole("alert")).toHaveTextContent("accept failed");
    expect(screen.getByTestId("accept-issue-button")).toBeInTheDocument();
    expect(screen.getByTestId("accept-hint")).toBeInTheDocument();
    expect(screen.getByLabelText("Issue 状态")).toHaveAttribute("data-value", "in_review");
  });
});
