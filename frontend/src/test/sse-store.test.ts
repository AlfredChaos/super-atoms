import { beforeEach, describe, expect, it } from "vitest";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";

const P1 = "p_one";

function envelope(
  seq: number,
  type: string,
  data: Record<string, unknown>,
  projectId = P1,
): ProjectEventEnvelope {
  return {
    seq,
    type,
    project_id: projectId,
    conversation_id: "c_1",
    ticket_id: null,
    issue_id: null,
    created_at: `2026-12-28T04:00:${String(seq).padStart(2, "0")}Z`,
    data,
  };
}

beforeEach(() => {
  useProjectEvents.getState().resetForProject(P1);
});

describe("project SSE store", () => {
  it("applies events in seq order and merges message/card/bot/canvas state", () => {
    const store = useProjectEvents.getState();
    store.applySnapshot({
      projectId: P1,
      lastSeq: 40,
      messages: [{ id: "m1", conversation_id: "c_1", role: "assistant", status: "queued" }],
      cards: [],
      bots: { milo: "idle" },
      canvasRevision: 2,
    });

    expect(
      useProjectEvents.getState().applyEvent(
        envelope(41, "message.updated", {
          message: { id: "m1", status: "streaming", text: "正在修改 Hero" },
        }),
      ),
    ).toEqual({ status: "applied", seq: 41 });

    expect(
      useProjectEvents.getState().applyEvent(
        envelope(42, "message.created", {
          message: { id: "m2", conversation_id: "c_1", role: "user", status: "queued", text: "继续" },
        }),
      ).status,
    ).toBe("applied");

    useProjectEvents
      .getState()
      .applyEvent(envelope(43, "card.created", { card: { id: "card_1", kind: "approval", state: "pending" } }));
    useProjectEvents
      .getState()
      .applyEvent(envelope(44, "bot.status", { agent_key: "nova", status: "working" }));
    useProjectEvents
      .getState()
      .applyEvent(envelope(45, "canvas.updated", { revision: 7, changed: { node_ids: ["a_hero"] } }));

    const state = useProjectEvents.getState();
    expect(state.lastSeq).toBe(45);
    expect(state.appliedCount).toBe(5);
    expect(state.needsResync).toBe(false);
    expect(state.messages.m1).toMatchObject({
      role: "assistant",
      status: "streaming",
      text: "正在修改 Hero",
    });
    expect(state.messages.m2).toMatchObject({ role: "user", status: "queued", text: "继续" });
    expect(state.cards.card_1).toMatchObject({ kind: "approval", state: "pending" });
    expect(state.bots.nova).toBe("working");
    expect(state.canvas).toEqual({ revision: 7, pendingReload: true });
    expect(state.log.map((entry) => entry.seq)).toEqual([45, 44, 43, 42, 41]);
    expect(state.lastEventType).toBe("canvas.updated");
  });

  it("ignores duplicate/older seq and flags gaps without applying them", () => {
    const store = useProjectEvents.getState();
    store.applySnapshot({ projectId: P1, lastSeq: 10 });
    store.applyEvent(envelope(11, "bot.status", { agent_key: "milo", status: "thinking" }));

    expect(
      useProjectEvents
        .getState()
        .applyEvent(envelope(11, "bot.status", { agent_key: "milo", status: "blocked" })),
    ).toEqual({ status: "duplicate", seq: 11 });
    expect(
      useProjectEvents.getState().applyEvent(envelope(9, "bot.status", { agent_key: "milo", status: "done" })),
    ).toEqual({ status: "duplicate", seq: 9 });
    expect(useProjectEvents.getState().bots.milo).toBe("thinking");

    expect(
      useProjectEvents.getState().applyEvent(envelope(13, "bot.status", { agent_key: "nova", status: "done" })),
    ).toEqual({ status: "gap", seq: 13, expected: 12 });
    const state = useProjectEvents.getState();
    expect(state.needsResync).toBe(true);
    expect(state.lastSeq).toBe(11);
    expect(state.bots.nova).toBeUndefined();
    expect(state.appliedCount).toBe(1);
  });

  it("isolates state per project and ignores events from other projects", () => {
    const store = useProjectEvents.getState();
    store.applySnapshot({ projectId: P1, lastSeq: 5 });
    expect(
      useProjectEvents.getState().applyEvent(
        envelope(6, "bot.status", { agent_key: "milo", status: "done" }, "p_other"),
      ),
    ).toEqual({ status: "ignored", reason: "project_mismatch" });
    expect(useProjectEvents.getState().lastSeq).toBe(5);
    expect(useProjectEvents.getState().bots).toEqual({});

    store.resetForProject("p_other");
    const reset = useProjectEvents.getState();
    expect(reset.projectId).toBe("p_other");
    expect(reset.lastSeq).toBe(0);
    expect(reset.messages).toEqual({});
    expect(reset.log).toEqual([]);
    expect(reset.appliedCount).toBe(0);
  });

  it("uses hello.latest_seq as baseline only when no cursor exists yet", () => {
    const store = useProjectEvents.getState();
    store.resetForProject(P1);
    store.applyHello({ project_id: P1, latest_seq: 40, retained_from_seq: 1 });
    expect(useProjectEvents.getState().lastSeq).toBe(40);

    store.applySnapshot({ projectId: P1, lastSeq: 60 });
    store.applyHello({ project_id: P1, latest_seq: 40, retained_from_seq: 1 });
    expect(useProjectEvents.getState().lastSeq).toBe(60);
  });

  it("marks needsResync on resync request and clears it after snapshot reload", () => {
    const store = useProjectEvents.getState();
    store.applySnapshot({ projectId: P1, lastSeq: 40 });
    store.requestResync({
      project_id: P1,
      latest_seq: 60,
      retained_from_seq: 50,
      reason: "cursor_expired",
    });
    expect(useProjectEvents.getState().needsResync).toBe(true);
    expect(useProjectEvents.getState().connection).toBe("resyncing");
    expect(useProjectEvents.getState().resyncCount).toBe(1);

    useProjectEvents.getState().applySnapshot({ projectId: P1, lastSeq: 60 });
    expect(useProjectEvents.getState().needsResync).toBe(false);
    expect(useProjectEvents.getState().lastSeq).toBe(60);
  });
});
