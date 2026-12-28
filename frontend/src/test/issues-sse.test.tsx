import { describe, expect, it } from "vitest";

import { applyProjectEventToCache } from "@/lib/event-bridge";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type { ProjectEventEnvelope } from "@/lib/sse";
import type { Issue, IssueDagResponse, IssueDetail } from "@/lib/types";

const PROJECT_ID = "p_1";

function baseIssue(): Issue {
  return {
    id: "i1",
    project_id: PROJECT_ID,
    number: 1,
    key: "SA-1",
    title: "预约表单",
    description: "",
    status: "todo",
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

function envelope(
  seq: number,
  type: string,
  data: Record<string, unknown>,
  issueId: string | null = null,
): ProjectEventEnvelope {
  return {
    seq,
    type,
    project_id: PROJECT_ID,
    conversation_id: null,
    ticket_id: null,
    issue_id: issueId,
    created_at: `2026-12-28T04:00:${String(seq).padStart(2, "0")}Z`,
    data,
  };
}

function seedCaches() {
  const qc = createQueryClient();
  const issue = baseIssue();
  qc.setQueryData<Issue[]>(qk.issueBoard(PROJECT_ID), [issue]);
  qc.setQueryData<IssueDagResponse>(qk.issueDag(PROJECT_ID), {
    items: [issue],
    layers: [["i1"]],
    edges: [],
    next_cursor: null,
  });
  qc.setQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"), {
    ...issue,
    tickets: [],
    dependencies: [],
  });
  return qc;
}

describe("issue.* SSE cache bridge", () => {
  it("merges issue.updated summaries and invalidates issue queries", () => {
    const qc = seedCaches();
    applyProjectEventToCache(
      qc,
      envelope(1, "issue.updated", {
        issue: { id: "i1", title: "预约表单 v2", status: "in_progress", blocked: false },
        changed_fields: ["title", "status"],
      }),
    );
    expect(qc.getQueryData<Issue[]>(qk.issueBoard(PROJECT_ID))?.[0]).toMatchObject({
      id: "i1",
      title: "预约表单 v2",
      status: "in_progress",
      description: "",
    });
    expect(qc.getQueryData<IssueDagResponse>(qk.issueDag(PROJECT_ID))?.items[0].status).toBe(
      "in_progress",
    );
    expect(qc.getQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"))?.title).toBe("预约表单 v2");
    expect(qc.getQueryState(qk.issueBoard(PROJECT_ID))?.isInvalidated).toBe(true);
    expect(qc.getQueryState(qk.issue(PROJECT_ID, "i1"))?.isInvalidated).toBe(true);
  });

  it("applies issue.dependencies.updated blocked fields", () => {
    const qc = seedCaches();
    applyProjectEventToCache(
      qc,
      envelope(2, "issue.dependencies.updated", {
        issue_id: "i1",
        depends_on: ["i0"],
        dependents: ["i2"],
        blocked: true,
        blocked_by: ["i0"],
      }),
    );
    const issue = qc.getQueryData<Issue[]>(qk.issueBoard(PROJECT_ID))?.[0];
    expect(issue).toMatchObject({
      depends_on: ["i0"],
      dependents: ["i2"],
      blocked: true,
      blocked_by: ["i0"],
    });
    expect(qc.getQueryData<IssueDetail>(qk.issue(PROJECT_ID, "i1"))?.blocked_by).toEqual(["i0"]);
  });

  it("invalidates issue caches on issue.dispatched and ticket.* events for an issue", () => {
    const dispatched = seedCaches();
    applyProjectEventToCache(
      dispatched,
      envelope(3, "issue.dispatched", { issue_id: "i1", event_id: "ev_1" }),
    );
    expect(dispatched.getQueryState(qk.issueBoard(PROJECT_ID))?.isInvalidated).toBe(true);
    expect(dispatched.getQueryState(qk.issue(PROJECT_ID, "i1"))?.isInvalidated).toBe(true);

    const ticketed = seedCaches();
    applyProjectEventToCache(
      ticketed,
      envelope(
        4,
        "ticket.created",
        { ticket: { id: "t1", issue_id: "i1", stage: "queued" } },
        "i1",
      ),
    );
    expect(ticketed.getQueryState(qk.issueBoard(PROJECT_ID))?.isInvalidated).toBe(true);
    expect(ticketed.getQueryState(qk.issue(PROJECT_ID, "i1"))?.isInvalidated).toBe(true);
  });
});
