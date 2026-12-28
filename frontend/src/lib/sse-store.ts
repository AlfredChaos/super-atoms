import { create } from "zustand";
import { avatarState, type AvatarState } from "@/lib/avatar-state";
import { avatarStateForRunStep, avatarStateForTicketStage } from "@/lib/bot-status";
import { stepPhase, terminalTicketPhase } from "@/lib/run-activity";
import type {
  HelloPayload,
  ProjectEventEnvelope,
  ResyncPayload,
  SseStatus,
} from "@/lib/sse";
import type { OverviewRunStep } from "@/lib/types";

export interface MessageSummary {
  id: string;
  conversation_id: string | null;
  role: "user" | "assistant" | "system";
  status: string;
  text?: string;
  /** Mirror of `text` for events that use the Message `content` field. */
  content?: string;
  queue_order?: number;
}

export interface CardSummary {
  id: string;
  kind: string;
  state: string;
  payload?: unknown;
}

export interface RunStepSummary {
  key: string;
  ticket_id: string | null;
  conversation_id: string | null;
  assignment_id: string | null;
  agent_key: string;
  run_id: string | null;
  round_index: number | null;
  step_index: number;
  title: string;
  status: string;
  detail: string | null;
  started_at: number;
  updated_at: number;
  finished_at: number | null;
}

export interface TicketSummary {
  id: string;
  stage: string | null;
  outcome: string | null;
  agent_key: string | null;
}

export interface RequestSummary {
  id: string;
  kind: string | null;
  status: string;
  card_id: string | null;
  ticket_id: string | null;
  conversation_id: string | null;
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
  runSteps: Record<string, RunStepSummary>;
  tickets: Record<string, TicketSummary>;
  requests: Record<string, RequestSummary>;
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
  markResynced: (lastSeq: number) => void;
  setConnection: (connection: SseStatus) => void;
  hydrateRunSteps: (
    projectId: string,
    conversationId: string | null | undefined,
    rows: OverviewRunStep[] | undefined,
  ) => void;
}

const EMPTY_MESSAGES: Record<string, MessageSummary> = {};
const EMPTY_CARDS: Record<string, CardSummary> = {};
const EMPTY_BOTS: Record<string, AvatarState> = {};
const EMPTY_RUN_STEPS: Record<string, RunStepSummary> = {};
const EMPTY_TICKETS: Record<string, TicketSummary> = {};
const EMPTY_REQUESTS: Record<string, RequestSummary> = {};
const INITIAL_CANVAS = { revision: 0, pendingReload: false };

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function isTerminalStepStatus(status: string): boolean {
  return status === "done" || status === "completed" || status === "failed" || status === "error";
}

function runStepKey(
  ticketId: string | null,
  assignmentId: string | null,
  agentKey: string,
  runId: string | null,
  roundIndex: number | null,
  stepIndex: number,
): string {
  const runKey = runId ?? (roundIndex !== null ? `r${roundIndex}` : "0");
  return `${ticketId ?? "ticket"}:${assignmentId ?? "assignment"}:${agentKey}:${runKey}:${stepIndex}`;
}

function normalizeStepStatusForTicket(
  status: string,
  ticket: TicketSummary | undefined,
): string {
  const phase = stepPhase(status);
  if (phase !== "working" && phase !== "pending") return status;
  return terminalTicketPhase(ticket) ?? status;
}

function stepTimestamp(value: string | number | null | undefined, fallback: number): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Date.parse(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return fallback;
}

function agentForTicket(
  ticketId: string | null | undefined,
  tickets: Record<string, TicketSummary>,
  runSteps: Record<string, RunStepSummary>,
): string | null {
  if (!ticketId) return null;
  const ticket = tickets[ticketId];
  if (ticket?.agent_key) return ticket.agent_key;
  const steps = Object.values(runSteps).filter((step) => step.ticket_id === ticketId);
  if (steps.length === 0) return null;
  return steps.sort((a, b) => b.updated_at - a.updated_at)[0].agent_key;
}

function deriveStateFromSteps(
  agentKey: string,
  runSteps: Record<string, RunStepSummary>,
): AvatarState | null {
  const steps = Object.values(runSteps).filter((step) => step.agent_key === agentKey);
  if (steps.length === 0) return null;
  const states = steps.map((step) => avatarStateForRunStep(step.status)).filter(Boolean) as AvatarState[];
  if (states.includes("working")) return "working";
  if (states.includes("thinking")) return "thinking";
  if (states.includes("blocked")) return "blocked";
  if (states.includes("done")) return "done";
  return null;
}

/** Project-scoped SSE projection store; reset on project switch, never shared across projects. */
export const useProjectEvents = create<ProjectEventState>((set, get) => ({
  projectId: null,
  lastSeq: 0,
  connection: "idle",
  messages: EMPTY_MESSAGES,
  cards: EMPTY_CARDS,
  bots: EMPTY_BOTS,
  runSteps: EMPTY_RUN_STEPS,
  tickets: EMPTY_TICKETS,
  requests: EMPTY_REQUESTS,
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
      runSteps: EMPTY_RUN_STEPS,
      tickets: EMPTY_TICKETS,
      requests: EMPTY_REQUESTS,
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
      runSteps: EMPTY_RUN_STEPS,
      tickets: EMPTY_TICKETS,
      requests: EMPTY_REQUESTS,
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

    const data = asRecord(event.data);
    if (event.type === "message.created" || event.type === "message.updated") {
      const incoming = data.message as Partial<MessageSummary> | undefined;
      if (incoming?.id) {
        const previous = state.messages[incoming.id];
        const incomingText =
          typeof incoming.content === "string"
            ? incoming.content
            : typeof incoming.text === "string"
              ? incoming.text
              : undefined;
        const text = incomingText ?? previous?.text;
        patch.messages = {
          ...state.messages,
          [incoming.id]: {
            id: incoming.id,
            conversation_id: incoming.conversation_id ?? previous?.conversation_id ?? null,
            role: incoming.role ?? previous?.role ?? "assistant",
            status: incoming.status ?? previous?.status ?? "completed",
            text,
            content: text,
            queue_order: incoming.queue_order ?? previous?.queue_order,
          },
        };
      }
    } else if (event.type === "message.delta") {
      const messageId = typeof data.message_id === "string" ? data.message_id : null;
      const delta = typeof data.delta === "string" ? data.delta : "";
      const previous = messageId ? state.messages[messageId] : undefined;
      const terminal =
        previous?.status === "completed" ||
        previous?.status === "failed" ||
        previous?.status === "cancelled";
      if (messageId && delta && !terminal) {
        const text = `${previous?.text ?? ""}${delta}`;
        patch.messages = {
          ...state.messages,
          [messageId]: {
            id: messageId,
            conversation_id:
              (typeof data.conversation_id === "string" ? data.conversation_id : null) ??
              previous?.conversation_id ??
              event.conversation_id ??
              null,
            role: previous?.role ?? "assistant",
            status: "processing",
            text,
            content: text,
            queue_order: previous?.queue_order,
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
    } else if (event.type === "run.step") {
      const agentKey = typeof data.agent_key === "string" ? data.agent_key : null;
      if (agentKey) {
        const now = Date.now();
        const at = stepTimestamp(event.created_at, now);
        const ticketId =
          typeof data.ticket_id === "string"
            ? data.ticket_id
            : event.ticket_id ?? null;
        const assignmentId = typeof data.assignment_id === "string" ? data.assignment_id : null;
        const runId =
          typeof data.run_id === "string" && data.run_id.trim() ? data.run_id : null;
        const roundIndex =
          typeof data.round_index === "number" && Number.isFinite(data.round_index)
            ? data.round_index
            : null;
        const stepIndex = typeof data.step_index === "number" ? data.step_index : 0;
        const key = runStepKey(ticketId, assignmentId, agentKey, runId, roundIndex, stepIndex);
        const previous = state.runSteps[key];
        const ticket = ticketId ? state.tickets[ticketId] : undefined;
        const status = normalizeStepStatusForTicket(
          typeof data.status === "string" ? data.status : "working",
          ticket,
        );
        const finished = isTerminalStepStatus(status);
        if (!previous || previous.updated_at <= at) {
          const step: RunStepSummary = {
            key,
            ticket_id: ticketId,
            conversation_id: event.conversation_id ?? previous?.conversation_id ?? null,
            assignment_id: assignmentId,
            agent_key: agentKey,
            run_id: runId,
            round_index: roundIndex,
            step_index: stepIndex,
            title: typeof data.title === "string" ? data.title : previous?.title ?? "执行步骤",
            status,
            detail: typeof data.detail === "string" ? data.detail : previous?.detail ?? null,
            started_at: Math.min(previous?.started_at ?? at, at),
            updated_at: at,
            finished_at: finished ? previous?.finished_at ?? at : null,
          };
          const runSteps = { ...state.runSteps, [key]: step };
          patch.runSteps = runSteps;
          let nextState = deriveStateFromSteps(agentKey, runSteps);
          if (ticket && agentKey === ticket.agent_key && terminalTicketPhase(ticket)) {
            const ticketState = avatarStateForTicketStage(
              ticket.outcome === "stopped" ? "stopped" : ticket.stage,
            );
            if (ticketState) nextState = ticketState;
          }
          if (nextState) patch.bots = { ...state.bots, [agentKey]: nextState };
        }
      }
    } else if (event.type === "ticket.updated") {
      const ticket = asRecord(data.ticket);
      const ticketId = typeof ticket.id === "string" ? ticket.id : event.ticket_id;
      if (ticketId) {
        const previous = state.tickets[ticketId];
        const stage = typeof ticket.stage === "string" ? ticket.stage : previous?.stage ?? null;
        const outcome = typeof ticket.outcome === "string" ? ticket.outcome : previous?.outcome ?? null;
        const explicitAgent = typeof ticket.agent_key === "string" ? ticket.agent_key : null;
        const agentKey =
          explicitAgent ?? agentForTicket(ticketId, state.tickets, state.runSteps);
        const tickets = {
          ...state.tickets,
          [ticketId]: { id: ticketId, stage, outcome, agent_key: agentKey ?? null },
        };
        patch.tickets = tickets;
        const nextState = avatarStateForTicketStage(outcome === "stopped" ? "stopped" : stage);
        const terminalPhase = terminalTicketPhase({ stage, outcome });
        const affectedAgents = new Set<string>();
        let runSteps = state.runSteps;
        if (terminalPhase) {
          const now = Date.now();
          const nextSteps = { ...state.runSteps };
          let changed = false;
          for (const [key, step] of Object.entries(nextSteps)) {
            if (step.ticket_id !== ticketId) continue;
            const phase = stepPhase(step.status);
            if (phase !== "working" && phase !== "pending") continue;
            nextSteps[key] = {
              ...step,
              status: terminalPhase,
              updated_at: Math.max(step.updated_at, now),
              finished_at: step.finished_at ?? now,
            };
            affectedAgents.add(step.agent_key);
            changed = true;
          }
          if (changed) {
            runSteps = nextSteps;
            patch.runSteps = runSteps;
          }
        }
        const bots = { ...state.bots };
        if (agentKey && nextState) bots[agentKey] = nextState;
        for (const affected of affectedAgents) {
          if (affected === agentKey && nextState) continue;
          const derived = deriveStateFromSteps(affected, runSteps);
          if (derived) bots[affected] = derived;
        }
        if ((agentKey && nextState) || affectedAgents.size > 0) patch.bots = bots;
      }
    } else if (event.type === "request.created" || event.type === "request.updated") {
      const request = asRecord(data.request);
      const requestId = typeof request.id === "string" ? request.id : null;
      if (requestId) {
        const previous = state.requests[requestId];
        const ticketId =
          typeof request.ticket_id === "string" ? request.ticket_id : previous?.ticket_id ?? null;
        const summary: RequestSummary = {
          id: requestId,
          kind: typeof request.kind === "string" ? request.kind : previous?.kind ?? null,
          status: typeof request.status === "string" ? request.status : previous?.status ?? "pending",
          card_id: typeof request.card_id === "string" ? request.card_id : previous?.card_id ?? null,
          ticket_id: ticketId,
          conversation_id:
            (typeof request.conversation_id === "string" ? request.conversation_id : null) ??
            previous?.conversation_id ??
            event.conversation_id ??
            null,
        };
        patch.requests = { ...state.requests, [requestId]: summary };
        const agentKey = agentForTicket(ticketId, state.tickets, state.runSteps);
        if (agentKey) {
          if (summary.status === "pending") {
            patch.bots = { ...state.bots, [agentKey]: "waiting" };
          } else if (summary.status === "answered" && state.bots[agentKey] === "waiting") {
            patch.bots = { ...state.bots, [agentKey]: "working" };
          } else if (
            (summary.status === "expired" || summary.status === "cancelled") &&
            state.bots[agentKey] === "waiting"
          ) {
            patch.bots = { ...state.bots, [agentKey]: "idle" };
          }
        }
        if (summary.card_id) {
          const card = state.cards[summary.card_id];
          if (card && summary.status !== "pending") {
            const cardState =
              summary.status === "answered"
                ? "answered"
                : summary.status === "expired"
                  ? "expired"
                  : summary.status === "cancelled"
                    ? "cancelled"
                    : card.state;
            patch.cards = { ...state.cards, [card.id]: { ...card, state: cardState } };
          }
        }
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

  markResynced: (lastSeq) => {
    const state = get();
    set({
      lastSeq: Math.max(state.lastSeq, lastSeq),
      needsResync: false,
      connection: state.connection === "resyncing" ? "connecting" : state.connection,
    });
  },

  setConnection: (connection) => set({ connection }),

  hydrateRunSteps: (projectId, conversationId, rows) => {
    const state = get();
    if (state.projectId !== projectId) return;
    if (!rows || rows.length === 0) return;
    const now = Date.now();
    const runSteps: Record<string, RunStepSummary> = { ...state.runSteps };
    const updatedAgents = new Set<string>();
    const terminalAgentStates = new Map<string, AvatarState>();
    let changed = false;
    for (const row of rows) {
      const agentKey = typeof row.agent_key === "string" ? row.agent_key.trim() : "";
      if (!agentKey) continue;
      const ticketId = typeof row.ticket_id === "string" ? row.ticket_id : row.ticket_id ?? null;
      const assignmentId = typeof row.assignment_id === "string" ? row.assignment_id : row.assignment_id ?? null;
      const runId =
        typeof row.run_id === "string" && row.run_id.trim() ? row.run_id : null;
      const roundIndex =
        typeof row.round_index === "number" && Number.isFinite(row.round_index)
          ? row.round_index
          : null;
      const stepIndex = typeof row.step_index === "number" ? row.step_index : 0;
      const key = runStepKey(ticketId, assignmentId, agentKey, runId, roundIndex, stepIndex);
      const previous = runSteps[key];
      const at = stepTimestamp(row.created_at, now);
      // Merge by key; an older snapshot row must not overwrite a newer SSE step.
      if (previous && previous.updated_at > at) continue;
      const ticket = ticketId ? state.tickets[ticketId] : undefined;
      const status = normalizeStepStatusForTicket(
        typeof row.status === "string" ? row.status : "working",
        ticket,
      );
      const finished = isTerminalStepStatus(status);
      const step: RunStepSummary = {
        key,
        ticket_id: ticketId,
        conversation_id: conversationId ?? previous?.conversation_id ?? null,
        assignment_id: assignmentId,
        agent_key: agentKey,
        run_id: runId,
        round_index: roundIndex,
        step_index: stepIndex,
        title: typeof row.title === "string" && row.title.trim() ? row.title : previous?.title ?? "执行步骤",
        status,
        detail: typeof row.detail === "string" ? row.detail : row.detail ?? previous?.detail ?? null,
        started_at: previous ? Math.min(previous.started_at, at) : at,
        updated_at: at,
        finished_at: finished ? previous?.finished_at ?? at : null,
      };
      runSteps[key] = step;
      updatedAgents.add(agentKey);
      if (ticket && terminalTicketPhase(ticket) && ticket.agent_key) {
        const ticketState = avatarStateForTicketStage(
          ticket.outcome === "stopped" ? "stopped" : ticket.stage,
        );
        if (ticketState) terminalAgentStates.set(ticket.agent_key, ticketState);
      }
      changed = true;
    }
    if (!changed) return;
    const patch: Partial<ProjectEventState> = { runSteps };
    const bots = { ...state.bots };
    for (const agentKey of updatedAgents) {
      const derived =
        terminalAgentStates.get(agentKey) ?? deriveStateFromSteps(agentKey, runSteps);
      if (derived) bots[agentKey] = derived;
    }
    patch.bots = bots;
    set(patch);
  },
}));
