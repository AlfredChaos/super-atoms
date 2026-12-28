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

  it("hydrates overview run_steps by key and keeps the newest timestamp during SSE merge", () => {
    const store = useProjectEvents.getState();
    // Newer SSE step (04:00:05) must not be overwritten by an older snapshot row (04:00:02).
    store.applyEvent(
      envelope(1, "run.step", {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 0,
        title: "file_write",
        status: "working",
        detail: "src/App.tsx",
      }),
    );
    const sseStep = useProjectEvents.getState().runSteps["t_1:a_1:nova:0:0"];
    expect(sseStep.status).toBe("working");
    // envelope seq1 -> created_at 04:00:01; force a known clock gap with a later envelope.
    store.applyEvent({
      seq: 2,
      type: "run.step",
      project_id: P1,
      conversation_id: "c_1",
      ticket_id: "t_1",
      issue_id: null,
      created_at: "2026-12-28T04:00:05Z",
      data: {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 0,
        title: "file_write",
        status: "done",
        detail: "src/App.tsx",
      },
    });
    expect(useProjectEvents.getState().runSteps["t_1:a_1:nova:0:0"].status).toBe("done");

    store.hydrateRunSteps(P1, "c_1", [
      {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 0,
        title: "file_write",
        status: "working",
        detail: "stale",
        created_at: "2026-12-28T04:00:02Z",
      },
      {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 1,
        title: "构建版本",
        status: "done",
        detail: "vite build",
        created_at: "2026-12-28T04:00:06Z",
      },
    ]);

    const steps = useProjectEvents.getState().runSteps;
    expect(Object.keys(steps).sort()).toEqual([
      "t_1:a_1:nova:0:0",
      "t_1:a_1:nova:0:1",
    ]);
    expect(steps["t_1:a_1:nova:0:0"].status).toBe("done");
    expect(steps["t_1:a_1:nova:0:0"].detail).toBe("src/App.tsx");
    expect(steps["t_1:a_1:nova:0:0"].conversation_id).toBe("c_1");
    expect(steps["t_1:a_1:nova:0:1"]).toMatchObject({
      status: "done",
      title: "构建版本",
      conversation_id: "c_1",
    });
    expect(steps["t_1:a_1:nova:0:1"].finished_at).not.toBeNull();

    // Newer snapshot row (04:00:08) updates an existing key.
    store.hydrateRunSteps(P1, "c_1", [
      {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 1,
        title: "构建版本",
        status: "failed",
        detail: "build failed",
        created_at: "2026-12-28T04:00:08Z",
      },
    ]);
    expect(useProjectEvents.getState().runSteps["t_1:a_1:nova:0:1"].status).toBe("failed");

    // Rows for another project are ignored.
    store.hydrateRunSteps("p_other", "c_1", [
      {
        ticket_id: "t_9",
        assignment_id: "a_9",
        agent_key: "pip",
        step_index: 0,
        title: "验收检查",
        status: "working",
        created_at: "2026-12-28T04:01:00Z",
      },
    ]);
    expect(useProjectEvents.getState().runSteps["t_9:a_9:pip:0:0"]).toBeUndefined();
  });

  it("appends message.delta chunks and replaces with final completed/failed content", () => {
    const store = useProjectEvents.getState();
    store.applyEvent(
      envelope(1, "message.created", {
        message: {
          id: "m_stream",
          conversation_id: "c_1",
          role: "assistant",
          status: "processing",
          content: "",
        },
      }),
    );
    expect(useProjectEvents.getState().messages.m_stream).toMatchObject({
      status: "processing",
      text: "",
      content: "",
    });

    store.applyEvent(
      envelope(2, "message.delta", { message_id: "m_stream", conversation_id: "c_1", delta: "你好" }),
    );
    store.applyEvent(
      envelope(3, "message.delta", { message_id: "m_stream", conversation_id: "c_1", delta: "，世界" }),
    );
    expect(useProjectEvents.getState().messages.m_stream).toMatchObject({
      status: "processing",
      text: "你好，世界",
      content: "你好，世界",
    });

    // Final event replaces the streamed text with the authoritative content.
    store.applyEvent(
      envelope(4, "message.updated", {
        message: { id: "m_stream", status: "completed", content: "你好，世界！" },
      }),
    );
    expect(useProjectEvents.getState().messages.m_stream).toMatchObject({
      status: "completed",
      text: "你好，世界！",
      content: "你好，世界！",
    });
    // Replayed seq is ignored (idempotent final content).
    expect(
      store.applyEvent(
        envelope(4, "message.updated", {
          message: { id: "m_stream", status: "completed", content: "重复旧内容" },
        }),
      ).status,
    ).toBe("duplicate");
    expect(useProjectEvents.getState().messages.m_stream.text).toBe("你好，世界！");

    store.applyEvent(
      envelope(5, "message.created", {
        message: {
          id: "m_fail",
          conversation_id: "c_1",
          role: "assistant",
          status: "processing",
          content: "",
        },
      }),
    );
    store.applyEvent(
      envelope(6, "message.delta", { message_id: "m_fail", conversation_id: "c_1", delta: "部分" }),
    );
    store.applyEvent(
      envelope(7, "message.updated", { message: { id: "m_fail", status: "failed" } }),
    );
    expect(useProjectEvents.getState().messages.m_fail).toMatchObject({
      status: "failed",
      text: "部分",
    });
  });
});
