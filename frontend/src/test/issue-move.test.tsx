import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { qk } from "@/lib/query-keys";
import { createQueryClient } from "@/lib/query-client";
import { useMoveIssueStatus } from "@/lib/queries";
import type { Issue, IssueDagResponse, IssueDetail } from "@/lib/types";
import { apiError, installFetch, jsonResponse, type MockRequest } from "./mock-api";

const PROJECT_ID = "demo";

function baseIssue(status: Issue["status"]): Issue {
  return {
    id: "i1",
    project_id: PROJECT_ID,
    number: 1,
    key: "SA-1",
    title: "预约表单",
    description: "",
    status,
    priority: "medium",
    assignee_type: "agent",
    assignee_agent_id: "a_nova",
    labels: [],
    estimate: null,
    branch: null,
    acceptance_checklist: [],
    depends_on: [],
    dependents: [],
    blocked: false,
    blocked_by: [],
    active_ticket_id: null,
  };
}

function installMoveApi(options: { fail: boolean; failGate?: Promise<Response> }) {
  return installFetch((request: MockRequest) => {
    if (request.method === "PATCH" && request.path === "/api/issues/i1") {
      if (options.fail) {
        return options.failGate ?? apiError(500, "internal_error", "mock failure");
      }
      const body = request.body as { status?: Issue["status"] } | null;
      return jsonResponse({ ...baseIssue(body?.status ?? "todo"), updated_at: "2026-12-28T05:00:00Z" });
    }
    return undefined;
  });
}

function setup() {
  const queryClient = createQueryClient();
  const issue = baseIssue("todo");
  queryClient.setQueryData<Issue[]>(qk.issueBoard(PROJECT_ID), [issue]);
  queryClient.setQueryData<IssueDagResponse>(qk.issueDag(PROJECT_ID), {
    items: [issue],
    layers: [["i1"]],
    edges: [],
    next_cursor: null,
  });
  queryClient.setQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"), {
    ...issue,
    tickets: [],
    dependencies: [],
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => useMoveIssueStatus(PROJECT_ID), { wrapper });
  return { queryClient, hook };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useMoveIssueStatus optimistic updates", () => {
  it("moves the issue status optimistically and rolls back every cache on API failure", async () => {
    const failGate = Promise.withResolvers<Response>();
    const fetchMock = installMoveApi({ fail: true, failGate: failGate.promise });
    const { queryClient, hook } = setup();

    act(() => {
      hook.result.current.mutate({ issueId: "i1", status: "in_progress" });
    });

    // The optimistic move is visible before the PATCH settles.
    await waitFor(() =>
      expect(
        queryClient.getQueryData<Issue[]>(qk.issueBoard(PROJECT_ID))?.[0].status,
      ).toBe("in_progress"),
    );
    expect(
      queryClient.getQueryData<IssueDagResponse>(qk.issueDag(PROJECT_ID))?.items[0].status,
    ).toBe("in_progress");
    expect(
      queryClient.getQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"))?.status,
    ).toBe("in_progress");

    failGate.resolve(apiError(500, "internal_error", "mock failure"));
    await waitFor(() => expect(hook.result.current.isError).toBe(true));

    expect(queryClient.getQueryData<Issue[]>(qk.issueBoard(PROJECT_ID))?.[0].status).toBe("todo");
    expect(
      queryClient.getQueryData<IssueDagResponse>(qk.issueDag(PROJECT_ID))?.items[0].status,
    ).toBe("todo");
    expect(
      queryClient.getQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"))?.status,
    ).toBe("todo");

    const call = fetchMock.mock.calls.find(
      ([url, init]) => url === "/api/issues/i1" && (init as RequestInit).method === "PATCH",
    );
    expect(call).toBeTruthy();
    expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
      status: "in_progress",
    });
  });

  it("keeps the moved status once the PATCH succeeds", async () => {
    installMoveApi({ fail: false });
    const { queryClient, hook } = setup();

    act(() => {
      hook.result.current.mutate({ issueId: "i1", status: "done" });
    });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(queryClient.getQueryData<Issue[]>(qk.issueBoard(PROJECT_ID))?.[0].status).toBe("done");
    expect(
      queryClient.getQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"))?.status,
    ).toBe("done");
  });
});
