/** The six stable avatar states (docs/api/12). */
export const AVATAR_STATES = ["idle", "thinking", "working", "waiting", "blocked", "done"] as const;
export type AvatarState = (typeof AVATAR_STATES)[number];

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
}

/** Product-facing bot profiles aligned with prototype/direction-g.html (`AGENTS`). */
export const BOT_PROFILES: Record<BotId, BotProfile> = {
  milo: { id: "milo", name: "Milo", role: "管家 · 接待、调度、汇总", color: "#f8a01c" },
  nova: { id: "nova", name: "Nova", role: "编码 · 页面与文件", color: "#1f7cf2" },
  pip: { id: "pip", name: "Pip", role: "质检 · 验收与部署", color: "#1fbf68" },
  scout: { id: "scout", name: "Scout", role: "调研 · 资料与参考", color: "#8b5cf6" },
};
