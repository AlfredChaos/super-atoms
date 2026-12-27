import type { AvatarState } from "open-bot-avatar";

/** The six stable states exposed by open-bot-avatar@0.5.2. */
export const AVATAR_STATES: readonly AvatarState[] = [
  "idle",
  "thinking",
  "working",
  "waiting",
  "blocked",
  "done",
];

export const AVATAR_STATE_LABELS: Record<AvatarState, string> = {
  idle: "待命",
  thinking: "思考",
  working: "执行",
  waiting: "等待",
  blocked: "阻塞",
  done: "完成",
};

/**
 * Product-facing statuses (e.g. ticket/assignment states) map to one of the six
 * avatar states here. `bot.status` SSE events already carry the canonical name.
 */
export type BotStatus =
  | AvatarState
  | "queued"
  | "assigned"
  | "running"
  | "awaiting_approval"
  | "failed"
  | "completed"
  | "cancelled";

export const BOT_STATUS_TO_AVATAR: Record<BotStatus, AvatarState> = {
  idle: "idle",
  thinking: "thinking",
  working: "working",
  waiting: "waiting",
  blocked: "blocked",
  done: "done",
  queued: "idle",
  assigned: "thinking",
  running: "working",
  awaiting_approval: "waiting",
  failed: "blocked",
  completed: "done",
  cancelled: "idle",
};

/** Single mapping point `avatarState(status)`; unknown values fall back to idle. */
export function avatarState(status: string | null | undefined): AvatarState {
  if (status && Object.prototype.hasOwnProperty.call(BOT_STATUS_TO_AVATAR, status)) {
    return BOT_STATUS_TO_AVATAR[status as BotStatus];
  }
  return "idle";
}

export const BOT_IDS = ["milo", "nova", "pip", "scout"] as const;
export type BotId = (typeof BOT_IDS)[number];

export interface BotProfile {
  id: BotId;
  name: string;
  role: string;
  /** Brand color from prototype/CONCEPT.md (Apricot Paper). */
  color: string;
  /** Built-in open-bot-avatar example; brand glyphs are pending generate-avatar output. */
  exampleId: string;
}

/*
 * Four bot definitions for S0-02. open-bot-avatar@0.5.2 ships only 7 built-in
 * examples and has no CLI generator; the brand glyphs (cat/rocket/shield/magnifier)
 * come from the repo's generate-avatar design prompt and are not bundled, so we
 * use the nearest built-in examples with the CONCEPT brand colors. Swap exampleId
 * for custom AvatarDefinitions when generated (see README known limitations).
 */
export const BOT_PROFILES: Record<BotId, BotProfile> = {
  milo: { id: "milo", name: "Milo", role: "管家 · 默认接待", color: "#f8a01c", exampleId: "chat" },
  nova: { id: "nova", name: "Nova", role: "编码", color: "#1f7cf2", exampleId: "lightbulb" },
  pip: { id: "pip", name: "Pip", role: "质检 · 验收与部署", color: "#1fbf68", exampleId: "barbell" },
  scout: { id: "scout", name: "Scout", role: "调研", color: "#8b5cf6", exampleId: "sprout" },
};
