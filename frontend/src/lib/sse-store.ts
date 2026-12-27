import { create } from "zustand";
import type { AvatarState } from "open-bot-avatar";
import { avatarState } from "@/lib/avatar-state";
import type {
  HelloPayload,
  ProjectEventEnvelope,
  ResyncPayload,
  SseStatus,
} from "@/lib/sse";

export interface MessageSummary {
  id: string;
  conversation_id: string | null;
  role: "user" | "assistant" | "system";
  status: string;
  text?: string;
  queue_order?: number;
}

export interface CardSummary {
  id: string;
  kind: string;
  state: string;
  payload?: unknown;
}

export interface ProjectSnapshot {
  projectId: string;
  lastSeq: number;
  messages?: MessageSummary[];
  cards?: CardSummary[];
  bots?: Record<string, AvatarState>;
  canvasRevision?: number;
}

export type ApplyResult =
  | { status: "applied"; seq: number }
  | { status: "duplicate"; seq: number }
  | { status: "gap"; seq: number; expected: number }
  | { status: "ignored"; reason: "project_mismatch" };

export interface EventLogEntry {
  seq: number;
  type: string;
  projectId: string;
  at: string;
}

export interface ProjectEventState {
  projectId: string | null;
  lastSeq: number;
  connection: SseStatus;
  messages: Record<string, MessageSummary>;
  cards: Record<string, CardSummary>;
  bots: Record<string, AvatarState>;
  canvas: { revision: number; pendingReload: boolean };
  needsResync: boolean;
  resyncCount: number;
  appliedCount: number;
  lastEventType: string | null;
  lastEventAt: string | null;
  log: EventLogEntry[];
  resetForProject: (projectId: string) => void;
  applySnapshot: (snapshot: ProjectSnapshot) => void;
  applyHello: (hello: HelloPayload) => void;
  applyEvent: (event: ProjectEventEnvelope) => ApplyResult;
  requestResync: (resync: ResyncPayload) => void;
  setConnection: (connection: SseStatus) => void;
}

const EMPTY_MESSAGES: Record<string, MessageSummary> = {};
const EMPTY_CARDS: Record<string, CardSummary> = {};
const EMPTY_BOTS: Record<string, AvatarState> = {};
const INITIAL_CANVAS = { revision: 0, pendingReload: false };

/** Project-scoped SSE projection store; reset on project switch, never shared across projects. */
export const useProjectEvents = create<ProjectEventState>((set, get) => ({
  projectId: null,
  lastSeq: 0,
  connection: "idle",
  messages: EMPTY_MESSAGES,
  cards: EMPTY_CARDS,
  bots: EMPTY_BOTS,
  canvas: INITIAL_CANVAS,
  needsResync: false,
  resyncCount: 0,
  appliedCount: 0,
  lastEventType: null,
  lastEventAt: null,
  log: [],

  resetForProject: (projectId) =>
    set({
      projectId,
      lastSeq: 0,
      connection: "idle",
      messages: EMPTY_MESSAGES,
      cards: EMPTY_CARDS,
      bots: EMPTY_BOTS,
      canvas: INITIAL_CANVAS,
      needsResync: false,
      resyncCount: 0,
      appliedCount: 0,
      lastEventType: null,
      lastEventAt: null,
      log: [],
    }),

  applyHello: (hello) => {
    if (get().projectId !== hello.project_id) return;
    // A fresh connection without a cursor starts after latest_seq; hello never
    // sets Last-Event-ID (docs/api/10-events-sse.md §1).
    if (get().lastSeq === 0 && hello.latest_seq > 0) {
      set({ lastSeq: hello.latest_seq });
    }
  },

  applySnapshot: (snapshot) => {
    const toRecord = <T extends { id: string }>(items: T[] | undefined) =>
      Object.fromEntries((items ?? []).map((item) => [item.id, item])) as Record<string, T>;
    set({
      projectId: snapshot.projectId,
      lastSeq: snapshot.lastSeq,
      messages: toRecord(snapshot.messages),
      cards: toRecord(snapshot.cards),
      bots: { ...(snapshot.bots ?? {}) },
      canvas: { revision: snapshot.canvasRevision ?? 0, pendingReload: false },
      needsResync: false,
      connection: get().connection === "resyncing" ? "connecting" : get().connection,
    });
  },

  applyEvent: (event) => {
    const state = get();
    if (state.projectId === null || event.project_id !== state.projectId) {
      return { status: "ignored", reason: "project_mismatch" };
    }
    if (event.seq <= state.lastSeq) {
      return { status: "duplicate", seq: event.seq };
    }
    if (state.lastSeq > 0 && event.seq > state.lastSeq + 1) {
      set({ needsResync: true });
      return { status: "gap", seq: event.seq, expected: state.lastSeq + 1 };
    }

    const patch: Partial<ProjectEventState> = {
      lastSeq: event.seq,
      appliedCount: state.appliedCount + 1,
      lastEventType: event.type,
      lastEventAt: event.created_at,
      needsResync: false,
      log: [
        { seq: event.seq, type: event.type, projectId: event.project_id, at: event.created_at },
        ...state.log,
      ].slice(0, 50),
    };

    const data = (event.data ?? {}) as Record<string, unknown>;
    if (event.type === "message.created" || event.type === "message.updated") {
      const incoming = data.message as Partial<MessageSummary> | undefined;
      if (incoming?.id) {
        const previous = state.messages[incoming.id];
        patch.messages = {
          ...state.messages,
          [incoming.id]: {
            id: incoming.id,
            conversation_id: incoming.conversation_id ?? previous?.conversation_id ?? null,
            role: incoming.role ?? previous?.role ?? "assistant",
            status: incoming.status ?? previous?.status ?? "completed",
            text: incoming.text ?? previous?.text,
            queue_order: incoming.queue_order ?? previous?.queue_order,
          },
        };
      }
    } else if (event.type === "card.created" || event.type === "card.updated") {
      const incoming = data.card as Partial<CardSummary> | undefined;
      if (incoming?.id) {
        const previous = state.cards[incoming.id];
        patch.cards = {
          ...state.cards,
          [incoming.id]: {
            id: incoming.id,
            kind: incoming.kind ?? previous?.kind ?? "unknown",
            state: incoming.state ?? previous?.state ?? "pending",
            payload: incoming.payload ?? previous?.payload,
          },
        };
      }
    } else if (event.type === "bot.status") {
      const agentKey = data.agent_key;
      if (typeof agentKey === "string" && agentKey.length > 0) {
        patch.bots = { ...state.bots, [agentKey]: avatarState(String(data.status ?? "idle")) };
      }
    } else if (event.type === "canvas.updated") {
      const revision = typeof data.revision === "number" ? data.revision : state.canvas.revision;
      patch.canvas = {
        revision,
        pendingReload: revision !== state.canvas.revision,
      };
    }

    set(patch);
    return { status: "applied", seq: event.seq };
  },

  requestResync: (resync) => {
    if (get().projectId !== resync.project_id) return;
    set({
      needsResync: true,
      resyncCount: get().resyncCount + 1,
      connection: "resyncing",
    });
  },

  setConnection: (connection) => set({ connection }),
}));
