import type { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi, type Mock } from "vitest";

import { applyProjectEventToCache } from "@/lib/event-bridge";
import { qk } from "@/lib/query-keys";
import type { ProjectEventEnvelope } from "@/lib/sse";

const PROJECT_ID = "p1";

function envelope(
  type: string,
  data: Record<string, unknown>,
  extra: Partial<ProjectEventEnvelope> = {},
): ProjectEventEnvelope {
  return {
    seq: 1,
    type,
    project_id: PROJECT_ID,
    conversation_id: null,
    ticket_id: null,
    issue_id: null,
    created_at: "2026-12-28T04:00:00Z",
    data,
    ...extra,
  };
}

function mockClient() {
  const invalidateQueries = vi.fn().mockResolvedValue(undefined);
  const client = {
    invalidateQueries,
    getQueryData: vi.fn().mockReturnValue(undefined),
    setQueryData: vi.fn(),
    getQueryCache: vi.fn().mockReturnValue({ getAll: () => [] }),
  } as unknown as QueryClient;
  return { client, invalidateQueries };
}

function expectInvalidated(invalidateQueries: Mock, queryKey: readonly unknown[]) {
  expect(invalidateQueries).toHaveBeenCalledWith({ queryKey });
}

describe("SSE event bridge: console & eval invalidations", () => {
  it("ticket.updated invalidates tickets list, ticket detail and overview", () => {
    const { client, invalidateQueries } = mockClient();
    applyProjectEventToCache(
      client,
      envelope("ticket.updated", { ticket: { id: "t_1", stage: "working" } }, { ticket_id: "t_1" }),
    );
    expectInvalidated(invalidateQueries, qk.ticket("t_1"));
    expectInvalidated(invalidateQueries, qk.ticketsPrefix(PROJECT_ID));
    expectInvalidated(invalidateQueries, qk.overviewPrefix(PROJECT_ID));
  });

  it("inbox.created and decision.created refresh console lists", () => {
    const { client, invalidateQueries } = mockClient();
    applyProjectEventToCache(client, envelope("inbox.created", { inbox_event: { id: "ev_1" } }));
    expectInvalidated(invalidateQueries, qk.inboxPrefix(PROJECT_ID));
    applyProjectEventToCache(client, envelope("decision.created", { decision: { id: "d_1" } }));
    expectInvalidated(invalidateQueries, qk.decisions(PROJECT_ID));
  });

  it("eval.updated refreshes runs, run detail and summary", () => {
    const { client, invalidateQueries } = mockClient();
    applyProjectEventToCache(
      client,
      envelope("eval.updated", { eval_run: { id: "er_9", status: "succeeded" } }),
    );
    expectInvalidated(invalidateQueries, qk.evalRun("er_9"));
    expectInvalidated(invalidateQueries, qk.evalRunsPrefix());
    expectInvalidated(invalidateQueries, qk.evalSummaryAll());
  });

  it("feedback.created refreshes project feedback", () => {
    const { client, invalidateQueries } = mockClient();
    applyProjectEventToCache(client, envelope("feedback.created", { feedback: { id: "fb_1" } }));
    expectInvalidated(invalidateQueries, qk.feedbackPrefix(PROJECT_ID));
  });

  it("request/card updates refresh needs-you; memory project.updated refreshes memory", () => {
    const { client, invalidateQueries } = mockClient();
    applyProjectEventToCache(
      client,
      envelope("request.updated", { request: { id: "r_1", status: "answered" } }),
    );
    expectInvalidated(invalidateQueries, qk.needsYouPrefix(PROJECT_ID));
    applyProjectEventToCache(
      client,
      envelope("card.updated", {
        card: {
          id: "card_1",
          project_id: PROJECT_ID,
          conversation_id: "c_1",
          kind: "system_problem",
          state: "completed",
          payload: {},
        },
      }),
    );
    expectInvalidated(invalidateQueries, qk.needsYouPrefix(PROJECT_ID));
    applyProjectEventToCache(
      client,
      envelope("project.updated", { memory_file: { name: "notes", bytes: 12 } }),
    );
    expectInvalidated(invalidateQueries, qk.memoryPrefix(PROJECT_ID));
  });
});
