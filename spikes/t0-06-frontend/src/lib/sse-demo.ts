import type { ProjectEventEnvelope } from "@/lib/sse"
import { sseFrame, type MockSseConnection } from "@/lib/mock-sse"
import type { ProjectSnapshot } from "@/lib/sse-store"

export const DEMO_PROJECT_ID = "p_demo"

export const DEMO_SSE_SNAPSHOT: ProjectSnapshot = {
  projectId: DEMO_PROJECT_ID,
  lastSeq: 40,
  messages: [
    {
      id: "m_40",
      conversation_id: "c_1",
      role: "assistant",
      status: "completed",
      text: "项目已初始化，等待下一步指令。",
    },
  ],
  cards: [],
  bots: { milo: "idle", nova: "idle", pip: "idle", scout: "idle" },
  canvasRevision: 2,
}

export const DEMO_SSE_SNAPSHOT_AFTER_RESYNC: ProjectSnapshot = {
  projectId: DEMO_PROJECT_ID,
  lastSeq: 60,
  messages: [
    {
      id: "m_40",
      conversation_id: "c_1",
      role: "assistant",
      status: "completed",
      text: "项目已初始化，等待下一步指令。",
    },
    {
      id: "m_41",
      conversation_id: "c_1",
      role: "assistant",
      status: "completed",
      text: "已读取项目文件，开始修改 Hero 组件。",
    },
  ],
  cards: [
    {
      id: "card_1",
      kind: "approval",
      state: "pending",
      payload: { title: "运行 pnpm build？" },
    },
  ],
  bots: { milo: "idle", nova: "working", pip: "waiting", scout: "done" },
  canvasRevision: 4,
}

function envelope(seq: number, type: string, data: Record<string, unknown>): string {
  const payload: ProjectEventEnvelope = {
    seq,
    type,
    project_id: DEMO_PROJECT_ID,
    conversation_id: "c_1",
    ticket_id: "t_1",
    issue_id: null,
    created_at: `2026-12-28T04:00:${String(seq % 60).padStart(2, "0")}Z`,
    data,
  }
  return sseFrame({ id: seq, event: type, data: JSON.stringify(payload) })
}

const hello = (latest_seq: number, retained_from_seq = 1) =>
  sseFrame({
    event: "hello",
    data: JSON.stringify({
      project_id: DEMO_PROJECT_ID,
      latest_seq,
      retained_from_seq,
      replayed: false,
    }),
  })

const resync = (latest_seq = 60, retained_from_seq = 50) =>
  sseFrame({
    event: "resync",
    data: JSON.stringify({
      project_id: DEMO_PROJECT_ID,
      latest_seq,
      retained_from_seq,
      reason: "cursor_expired",
    }),
  })

/**
 * Three scripted connections:
 * 1. fresh subscribe at seq 40 → hello, events 41–42, then stream ends (disconnect)
 * 2. reconnect with Last-Event-ID: 42 → event 43, then resync (cursor expired)
 * 3. reconnect with Last-Event-ID: 60 (from snapshot) → hello, events 61–62
 */
export function createDemoSseScript(speed = 1): MockSseConnection[] {
  const d = (ms: number) => Math.max(0, Math.round(ms / speed))
  return [
    {
      frames: [
        { chunk: hello(40), delayMs: d(120) },
        {
          chunk: envelope(41, "message.created", {
            message: {
              id: "m_41",
              conversation_id: "c_1",
              role: "assistant",
              status: "streaming",
              text: "已读取项目文件，开始修改 Hero 组件。",
            },
          }),
          delayMs: d(420),
        },
        {
          chunk: envelope(42, "bot.status", { agent_key: "nova", status: "working" }),
          delayMs: d(420),
        },
      ],
    },
    {
      frames: [
        {
          chunk: envelope(43, "card.created", {
            card: { id: "card_1", kind: "approval", state: "pending" },
          }),
          delayMs: d(260),
        },
        { chunk: resync(60, 50), delayMs: d(360) },
      ],
    },
    {
      frames: [
        { chunk: hello(60, 50), delayMs: d(120) },
        {
          chunk: envelope(61, "message.updated", {
            message: {
              id: "m_41",
              conversation_id: "c_1",
              role: "assistant",
              status: "completed",
            },
          }),
          delayMs: d(320),
        },
        {
          chunk: envelope(62, "bot.status", { agent_key: "pip", status: "done" }),
          delayMs: d(320),
        },
      ],
    },
    {
      keepOpen: true,
      frames: [{ chunk: ": ping\n\n", delayMs: d(200) }],
    },
  ]
}
