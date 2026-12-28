import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyProjectEventToCache } from "@/lib/event-bridge";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import { useProjectEventStream } from "@/lib/use-project-events";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";
import type {
  Card,
  Conversation,
  Message,
  Project,
  PublishState,
  RequestSummary,
  VersionSummary,
} from "@/lib/types";
import { createMockSseFetch, sseFrame } from "./mock-sse";

const P = "p_1";
const C = "c_1";

function envelope(
  seq: number,
  type: string,
  data: Record<string, unknown>,
  extra: Partial<ProjectEventEnvelope> = {},
): ProjectEventEnvelope {
  return {
    seq,
    type,
    project_id: P,
    conversation_id: C,
    ticket_id: null,
    issue_id: null,
    created_at: `2026-12-28T04:00:${String(seq % 60).padStart(2, "0")}Z`,
    data,
    ...extra,
  };
}

const baseMessage: Message = {
  id: "m_1",
  conversation_id: C,
  role: "user",
  status: "queued",
  queue_order: 1,
  content: "原始消息",
  created_at: "2026-12-28T04:00:00Z",
};

function baseCard(overrides: Partial<Card> = {}): Card {
  return {
    id: "card_1",
    conversation_id: C,
    kind: "approval",
    state: "pending",
    payload: { title: "审批" },
    created_at: "2026-12-28T04:00:01Z",
    request_id: "r_1",
    ...overrides,
  };
}

describe("applyProjectEventToCache", () => {
  it("merges message.created/updated into the conversation cache without duplicates", () => {
    const qc = createQueryClient();
    qc.setQueryData<Message[]>(qk.messages(C), [baseMessage]);

    applyProjectEventToCache(
      qc,
      envelope(1, "message.created", {
        message: { id: "m_2", conversation_id: C, role: "user", status: "queued", queue_order: 2, content: "第二条", created_at: "2026-12-28T04:00:02Z" },
      }),
    );
    expect(qc.getQueryData<Message[]>(qk.messages(C))?.map((m) => m.id)).toEqual(["m_1", "m_2"]);

    applyProjectEventToCache(
      qc,
      envelope(2, "message.updated", { message: { id: "m_1", status: "processing" } }),
    );
    applyProjectEventToCache(
      qc,
      envelope(3, "message.updated", { message: { id: "m_1", status: "completed" } }),
    );
    // Replayed created/updated events for the same id never duplicate the row.
    applyProjectEventToCache(
      qc,
      envelope(4, "message.created", {
        message: { id: "m_2", conversation_id: C, role: "user", status: "queued", queue_order: 2, content: "第二条", created_at: "2026-12-28T04:00:02Z" },
      }),
    );
    applyProjectEventToCache(
      qc,
      envelope(5, "message.updated", { message: { id: "m_2", status: "processing" } }),
    );
    const messages = qc.getQueryData<Message[]>(qk.messages(C))!;
    expect(messages.filter((message) => message.id === "m_2")).toHaveLength(1);
    expect(messages.find((message) => message.id === "m_2")).toMatchObject({ status: "processing", content: "第二条" });
    expect(messages).toHaveLength(2);
    expect(messages[0]).toMatchObject({ id: "m_1", status: "completed", content: "原始消息" });

    // Creating an event for a conversation without a loaded cache is a no-op.
    applyProjectEventToCache(
      qc,
      envelope(4, "message.created", { message: { id: "m_x", conversation_id: "c_unknown", role: "user", status: "queued" } }),
    );
    expect(qc.getQueryData(qk.messages("c_unknown"))).toBeUndefined();
  });

  it("streams message.created(processing) -> message.delta -> completed / failed into cache", () => {
    const qc = createQueryClient();
    qc.setQueryData<Message[]>(qk.messages(C), [baseMessage]);

    applyProjectEventToCache(
      qc,
      envelope(1, "message.created", {
        message: {
          id: "m_stream",
          conversation_id: C,
          role: "bot",
          status: "processing",
          content: "",
          created_at: "2026-12-28T04:10:00Z",
        },
      }),
    );
    expect(qc.getQueryData<Message[]>(qk.messages(C))?.find((m) => m.id === "m_stream")).toMatchObject({
      status: "processing",
      content: "",
    });

    applyProjectEventToCache(
      qc,
      envelope(2, "message.delta", { message_id: "m_stream", conversation_id: C, delta: "你好" }),
    );
    applyProjectEventToCache(
      qc,
      envelope(3, "message.delta", { message_id: "m_stream", conversation_id: C, delta: "，世界" }),
    );
    expect(qc.getQueryData<Message[]>(qk.messages(C))?.find((m) => m.id === "m_stream")).toMatchObject({
      status: "processing",
      content: "你好，世界",
    });

    applyProjectEventToCache(
      qc,
      envelope(4, "message.updated", {
        message: { id: "m_stream", status: "completed", content: "你好，世界！最终版" },
      }),
    );
    let messages = qc.getQueryData<Message[]>(qk.messages(C)) ?? [];
    expect(messages.filter((m) => m.id === "m_stream")).toHaveLength(1);
    expect(messages.find((m) => m.id === "m_stream")).toMatchObject({
      status: "completed",
      content: "你好，世界！最终版",
    });

    // Minimal processing event (no role/created_at) still creates a bot placeholder.
    applyProjectEventToCache(
      qc,
      envelope(5, "message.created", {
        message: { id: "m_min", status: "processing", content: "" },
      }),
    );
    applyProjectEventToCache(
      qc,
      envelope(6, "message.delta", { message_id: "m_min", conversation_id: C, delta: "流式" }),
    );
    applyProjectEventToCache(
      qc,
      envelope(7, "message.updated", {
        message: {
          id: "m_min",
          status: "failed",
          error: { code: "upstream_error", message: "模型调用失败" },
        },
      }),
    );
    messages = qc.getQueryData<Message[]>(qk.messages(C)) ?? [];
    expect(messages.find((m) => m.id === "m_min")).toMatchObject({
      role: "bot",
      status: "failed",
      content: "流式",
      error: { code: "upstream_error", message: "模型调用失败" },
    });
  });

  it("streams card.created -> card.updated deltas (partial payload) and preserves fields", () => {
    const qc = createQueryClient();
    qc.setQueryData<Card[]>(qk.cards(P, C), []);
    qc.setQueryData<Card[]>(qk.cards(P, "c_other"), []);

    applyProjectEventToCache(
      qc,
      envelope(1, "card.created", {
        card: { id: "card_stream", conversation_id: C, kind: "decision", state: "pending", payload: { title: "构建中" }, created_at: "2026-12-28T04:00:01Z" },
      }),
    );
    applyProjectEventToCache(
      qc,
      envelope(2, "card.updated", { card: { id: "card_stream", payload: { detail: "步骤 2/3" } } }),
    );
    applyProjectEventToCache(
      qc,
      envelope(3, "card.updated", { card: { id: "card_stream", state: "completed", payload: { outcome: "accept" } } }),
    );
    // Replayed card.created with the same id must not duplicate the card.
    applyProjectEventToCache(
      qc,
      envelope(4, "card.created", {
        card: { id: "card_stream", conversation_id: C, kind: "decision", state: "completed", payload: { outcome: "accept" }, created_at: "2026-12-28T04:00:01Z" },
      }),
    );

    const cards = qc.getQueryData<Card[]>(qk.cards(P, C))!;
    expect(cards).toHaveLength(1);
    expect(cards[0]).toMatchObject({
      id: "card_stream",
      kind: "decision",
      state: "completed",
      payload: { title: "构建中", detail: "步骤 2/3", outcome: "accept" },
    });
    // Cards from another conversation do not leak into the current conversation cache.
    expect(qc.getQueryData<Card[]>(qk.cards(P, "c_other"))).toEqual([]);
  });

  it("syncs request.created/updated into the request map and mirrors terminal states on cards", () => {
    const qc = createQueryClient();
    qc.setQueryData<Card[]>(qk.cards(P, C), [baseCard()]);
    qc.setQueryData<Record<string, RequestSummary>>(qk.requests(P), {});

    applyProjectEventToCache(
      qc,
      envelope(1, "request.created", {
        request: { id: "r_1", kind: "approval", status: "pending", card_id: "card_1", conversation_id: C },
      }),
    );
    expect(qc.getQueryData<Record<string, RequestSummary>>(qk.requests(P))?.r_1).toMatchObject({
      id: "r_1",
      status: "pending",
      kind: "approval",
      card_id: "card_1",
    });

    applyProjectEventToCache(
      qc,
      envelope(2, "request.updated", { request: { id: "r_1", status: "answered", card_id: "card_1" } }),
    );
    expect(qc.getQueryData<Record<string, RequestSummary>>(qk.requests(P))?.r_1.status).toBe("answered");
    expect(qc.getQueryData<Card[]>(qk.cards(P, C))?.[0].state).toBe("answered");

    // Expired request mirrors onto a second card; a completed card is not downgraded.
    qc.setQueryData<Card[]>(qk.cards(P, C), [
      baseCard({ id: "card_2", request_id: "r_2", state: "pending" }),
      baseCard({ id: "card_3", request_id: "r_3", state: "completed" }),
    ]);
    applyProjectEventToCache(
      qc,
      envelope(3, "request.updated", { request: { id: "r_2", status: "expired", card_id: "card_2" } }),
    );
    applyProjectEventToCache(
      qc,
      envelope(4, "request.updated", { request: { id: "r_3", status: "answered", card_id: "card_3" } }),
    );
    const cards = qc.getQueryData<Card[]>(qk.cards(P, C))!;
    expect(cards.find((card) => card.id === "card_2")?.state).toBe("expired");
    expect(cards.find((card) => card.id === "card_3")?.state).toBe("completed");
  });

  it("updates versions from version.*/preview.updated and invalidates snapshots", () => {
    const qc = createQueryClient();
    const v1: VersionSummary = { id: "v_1", number: 1, status: "verified", preview_url: "https://pv-old.example" };
    qc.setQueryData<VersionSummary[]>(qk.versions(P), [v1]);

    applyProjectEventToCache(
      qc,
      envelope(1, "version.created", { version: { id: "v_2", number: 2, status: "draft", summary: "新版本" } }),
    );
    let versions = qc.getQueryData<VersionSummary[]>(qk.versions(P))!;
    expect(versions.map((v) => v.id)).toEqual(["v_2", "v_1"]);
    expect(qc.getQueryState(qk.versions(P))?.isInvalidated).toBe(true);

    applyProjectEventToCache(
      qc,
      envelope(2, "version.updated", { version: { id: "v_2", status: "verified", eval_score: "5/5" } }),
    );
    versions = qc.getQueryData<VersionSummary[]>(qk.versions(P))!;
    expect(versions[0]).toMatchObject({ id: "v_2", status: "verified", eval_score: "5/5", summary: "新版本" });

    applyProjectEventToCache(
      qc,
      envelope(3, "preview.updated", {
        version_id: "v_2",
        preview_slug: "abcd1234efgh5678",
        preview_url: "https://pv-abcd1234efgh5678.alfred-develop.online",
        preview_enabled: true,
      }),
    );
    versions = qc.getQueryData<VersionSummary[]>(qk.versions(P))!;
    expect(versions[0]).toMatchObject({
      preview_url: "https://pv-abcd1234efgh5678.alfred-develop.online",
      preview_enabled: true,
      preview_slug: "abcd1234efgh5678",
    });
  });

  it("merges publish.updated into the publish/project caches and invalidates related queries", () => {
    const qc = createQueryClient();
    const publish: PublishState = {
      project_id: P,
      slug: "shanye-coffee",
      published_version_id: null,
      published_url: null,
      published_entry_route: null,
      published_at: null,
      head_version_id: "v_1",
      latest_verified_version_id: "v_1",
      update_available: true,
    };
    const project = {
      id: P,
      key: "SA",
      name: "山野咖啡",
      status: "in_progress",
      priority: "P1",
      is_default: true,
    } satisfies Project;
    qc.setQueryData(qk.publish(P), publish);
    qc.setQueryData(qk.projectDetail(P), project);
    qc.setQueryData(qk.overview(P, C), { project: { id: P, name: "山野咖啡" } });

    applyProjectEventToCache(
      qc,
      envelope(1, "publish.updated", {
        project_id: P,
        slug: "shanye-coffee",
        published_version_id: "v_1",
        published_url: "https://shanye-coffee.alfred-develop.online",
        published_entry_route: "/",
        published_at: "2026-12-28T04:30:00Z",
      }),
    );

    expect(qc.getQueryData<PublishState>(qk.publish(P))).toMatchObject({
      published_version_id: "v_1",
      published_url: "https://shanye-coffee.alfred-develop.online",
      published_entry_route: "/",
      published_at: "2026-12-28T04:30:00Z",
      slug: "shanye-coffee",
    });
    expect(qc.getQueryData<Project>(qk.projectDetail(P))).toMatchObject({
      published_version_id: "v_1",
      published_url: "https://shanye-coffee.alfred-develop.online",
    });
    expect(qc.getQueryState(qk.publish(P))?.isInvalidated).toBe(true);
    expect(qc.getQueryState(qk.overview(P, C))?.isInvalidated).toBe(true);
    expect(qc.getQueryState(qk.projectDetail(P))?.isInvalidated).toBe(true);
  });

  it("upserts conversations and project.updated fields", () => {
    const qc = createQueryClient();
    const conversation: Conversation = { id: C, project_id: P, title: "主聊天", current_version_id: null };
    qc.setQueryData<Conversation[]>(qk.conversations(P), [conversation]);
    qc.setQueryData<Project>(qk.projectDetail(P), {
      id: P,
      key: "SA",
      name: "旧名字",
      status: "in_progress",
      priority: "P1",
      is_default: true,
    });

    applyProjectEventToCache(
      qc,
      envelope(1, "conversation.updated", { conversation: { id: C, current_version_id: "v_1", title: "菜单改版" } }),
    );
    expect(qc.getQueryData<Conversation[]>(qk.conversations(P))?.[0]).toMatchObject({
      id: C,
      title: "菜单改版",
      current_version_id: "v_1",
      project_id: P,
    });

    applyProjectEventToCache(
      qc,
      envelope(2, "project.updated", { name: "新名字", status: "awaiting_confirm", slug: "new-slug" }),
    );
    expect(qc.getQueryData<Project>(qk.projectDetail(P))).toMatchObject({
      name: "新名字",
      status: "awaiting_confirm",
      slug: "new-slug",
    });
  });
});

describe("SSE store avatar mapping for run.step / ticket / request", () => {
  beforeEach(() => {
    useProjectEvents.getState().resetForProject(P);
  });

  it("maps bot.status, run.step, ticket and request states onto the six avatar states", () => {
    const apply = (seq: number, type: string, data: Record<string, unknown>) =>
      useProjectEvents.getState().applyEvent(envelope(seq, type, data));

    apply(1, "bot.status", { agent_key: "milo", status: "thinking" });
    expect(useProjectEvents.getState().bots.milo).toBe("thinking");

    apply(2, "run.step", { ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 0, title: "写文件", status: "working" });
    expect(useProjectEvents.getState().bots.nova).toBe("working");
    apply(3, "run.step", { ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 1, title: "构建", status: "done" });
    expect(useProjectEvents.getState().bots.nova).toBe("working");
    apply(4, "run.step", { ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 0, title: "写文件", status: "done" });
    expect(useProjectEvents.getState().bots.nova).toBe("done");
    const steps = Object.values(useProjectEvents.getState().runSteps);
    expect(steps).toHaveLength(2);
    expect(steps[0].conversation_id).toBe(C);
    expect(steps[0].finished_at).not.toBeNull();

    apply(5, "ticket.updated", { ticket: { id: "t_1", stage: "awaiting_answer" } });
    expect(useProjectEvents.getState().bots.nova).toBe("waiting");

    apply(6, "request.created", {
      request: { id: "r_1", kind: "approval", status: "pending", ticket_id: "t_1", card_id: "card_1", conversation_id: C },
    });
    expect(useProjectEvents.getState().requests.r_1).toMatchObject({ status: "pending", ticket_id: "t_1" });
    expect(useProjectEvents.getState().bots.nova).toBe("waiting");

    apply(7, "request.updated", { request: { id: "r_1", status: "answered", ticket_id: "t_1" } });
    expect(useProjectEvents.getState().bots.nova).toBe("working");

    apply(8, "run.step", { ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 2, title: "部署", status: "failed" });
    expect(useProjectEvents.getState().bots.nova).toBe("blocked");

    apply(9, "ticket.updated", { ticket: { id: "t_1", stage: "working" } });
    expect(useProjectEvents.getState().bots.nova).toBe("working");
    apply(10, "ticket.updated", { ticket: { id: "t_1", stage: "done", outcome: "delivered" } });
    expect(useProjectEvents.getState().bots.nova).toBe("done");

    apply(11, "bot.status", { agent_key: "scout", status: "blocked" });
    expect(useProjectEvents.getState().bots.scout).toBe("blocked");
  });

  it("resolves working steps when a ticket becomes terminal and coerces late working events", () => {
    const apply = (seq: number, type: string, data: Record<string, unknown>) =>
      useProjectEvents.getState().applyEvent(envelope(seq, type, data));

    apply(1, "run.step", {
      ticket_id: "t_term",
      assignment_id: "a_1",
      agent_key: "pip",
      run_id: "pip_r1",
      step_index: 4,
      title: "Pip 清单判断（第 3 轮）",
      status: "working",
    });
    expect(useProjectEvents.getState().bots.pip).toBe("working");

    apply(2, "ticket.updated", {
      ticket: { id: "t_term", stage: "failed", outcome: "failed", agent_key: "nova" },
    });
    const state = useProjectEvents.getState();
    expect(state.bots.pip).toBe("blocked");
    expect(state.bots.nova).toBe("blocked");
    expect(
      Object.values(state.runSteps)
        .filter((step) => step.ticket_id === "t_term")
        .map((step) => step.status),
    ).toEqual(["failed"]);

    // A late orphan run.step event must not resurrect the working state.
    apply(3, "run.step", {
      ticket_id: "t_term",
      assignment_id: "a_1",
      agent_key: "pip",
      run_id: "pip_r2",
      step_index: 1,
      title: "迟到的步骤",
      status: "working",
    });
    const late = Object.values(useProjectEvents.getState().runSteps).find(
      (step) => step.title === "迟到的步骤",
    );
    expect(late?.status).toBe("failed");
    expect(useProjectEvents.getState().bots.pip).toBe("blocked");
  });

  it("keys steps by agent and run round so Nova and Pip never overwrite each other", () => {
    const apply = (seq: number, type: string, data: Record<string, unknown>) =>
      useProjectEvents.getState().applyEvent(envelope(seq, type, data));
    const shared = { ticket_id: "t_shared", assignment_id: "a_shared", step_index: 1 };

    apply(1, "run.step", { ...shared, agent_key: "nova", run_id: "nova_r1", round_index: 0, title: "读文件", status: "working" });
    apply(2, "run.step", { ...shared, agent_key: "pip", run_id: "pip_r1", round_index: 0, title: "构建版本", status: "working" });
    apply(3, "run.step", { ...shared, agent_key: "nova", run_id: "nova_r2", round_index: 1, title: "读文件", status: "working" });
    apply(4, "run.step", { ...shared, agent_key: "nova", run_id: "nova_r1", round_index: 0, title: "读文件", status: "done" });

    const steps = Object.values(useProjectEvents.getState().runSteps);
    expect(steps).toHaveLength(3);
    expect(
      steps
        .map((step) => `${step.agent_key}:${step.run_id}:${step.status}`)
        .sort(),
    ).toEqual(["nova:nova_r1:done", "nova:nova_r2:working", "pip:pip_r1:working"]);
  });
});

describe("useProjectEventStream", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function wrapperFor(client: ReturnType<typeof createQueryClient>) {
    return function Wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    };
  }

  it("applies SSE events to Query caches/store, sends Last-Event-ID on reconnect and resyncs snapshots", async () => {
    const qc = createQueryClient();
    qc.setQueryData<Message[]>(qk.messages(C), [baseMessage]);
    qc.setQueryData<Card[]>(qk.cards(P, C), []);
    qc.setQueryData(qk.overview(P, C), { project: { id: P, name: "x" } });

    const frame = (seq: number, type: string, data: Record<string, unknown>) =>
      sseFrame({
        id: seq,
        event: type,
        data: JSON.stringify(envelope(seq, type, data)),
      });
    const hello = (latest: number) =>
      sseFrame({
        event: "hello",
        data: JSON.stringify({ project_id: P, latest_seq: latest, retained_from_seq: 1, replayed: false }),
      });
    const resync = (latest: number, retained: number) =>
      sseFrame({
        event: "resync",
        data: JSON.stringify({ project_id: P, latest_seq: latest, retained_from_seq: retained, reason: "cursor_expired" }),
      });

    const transport = createMockSseFetch([
      {
        frames: [
          { chunk: hello(10) },
          {
            chunk: frame(11, "message.created", {
              message: { id: "m_2", conversation_id: C, role: "bot", status: "processing", content: "生成中", created_at: "2026-12-28T04:00:05Z" },
            }),
          },
          { chunk: frame(12, "bot.status", { agent_key: "nova", status: "working" }) },
          { chunk: resync(25, 20) },
        ],
      },
      {
        frames: [
          { chunk: hello(25) },
          {
            chunk: frame(26, "card.created", {
              card: { id: "card_9", conversation_id: C, kind: "decision", state: "pending", payload: { outcome: "accept" }, created_at: "2026-12-28T04:00:06Z" },
            }),
          },
        ],
        keepOpen: true,
      },
    ]);
    vi.stubGlobal("fetch", transport.fetchImpl);

    const { unmount } = renderHook(() => useProjectEventStream(P), {
      wrapper: wrapperFor(qc),
    });

    await waitFor(() => expect(qc.getQueryData<Message[]>(qk.messages(C))?.some((m) => m.id === "m_2")).toBe(true));
    expect(qc.getQueryData<Message[]>(qk.messages(C))?.[1]).toMatchObject({
      id: "m_2",
      role: "bot",
      status: "processing",
      content: "生成中",
    });

    await waitFor(() => expect(transport.requests.length).toBeGreaterThanOrEqual(2));
    expect(transport.requests[0].url).toBe(`/api/projects/${P}/events`);
    expect(transport.requests[0].headers["last-event-id"]).toBeUndefined();
    // Reconnect after `resync` uses the latest_seq returned by snapshot reload.
    expect(transport.requests[1].headers["last-event-id"]).toBe("25");

    await waitFor(() => expect(qc.getQueryData<Card[]>(qk.cards(P, C))?.some((c) => c.id === "card_9")).toBe(true));
    const state = useProjectEvents.getState();
    expect(state.bots.nova).toBe("working");
    expect(state.lastSeq).toBe(26);
    expect(state.needsResync).toBe(false);
    expect(state.resyncCount).toBe(1);
    expect(qc.getQueryState(qk.overview(P, C))?.isInvalidated).toBe(true);

    unmount();
  });

  it("recovers from a seq gap by reloading snapshots and advancing the cursor", async () => {
    const qc = createQueryClient();
    const frame = (seq: number, data: Record<string, unknown>) =>
      sseFrame({
        id: seq,
        event: "bot.status",
        data: JSON.stringify(envelope(seq, "bot.status", data)),
      });
    const hello = sseFrame({
      event: "hello",
      data: JSON.stringify({ project_id: P, latest_seq: 10, retained_from_seq: 1, replayed: false }),
    });
    const transport = createMockSseFetch([
      {
        frames: [
          { chunk: hello },
          { chunk: frame(11, { agent_key: "milo", status: "thinking" }) },
          { chunk: frame(13, { agent_key: "nova", status: "working" }) },
          { chunk: frame(14, { agent_key: "pip", status: "waiting" }) },
        ],
        keepOpen: true,
      },
    ]);
    vi.stubGlobal("fetch", transport.fetchImpl);

    const { unmount } = renderHook(() => useProjectEventStream(P), {
      wrapper: wrapperFor(qc),
    });

    await waitFor(() => expect(useProjectEvents.getState().bots.pip).toBe("waiting"));
    const state = useProjectEvents.getState();
    expect(state.bots.milo).toBe("thinking");
    expect(state.bots.nova).toBeUndefined();
    expect(state.lastSeq).toBe(14);
    expect(state.needsResync).toBe(false);
    expect(state.appliedCount).toBe(2);
    unmount();
  });
});
