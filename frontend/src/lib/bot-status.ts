import type { AvatarState } from "open-bot-avatar";

/**
 * Map ticket stages / run steps / request statuses onto the six
 * open-bot-avatar states (docs/api/10-events-sse.md §3.3, docs/api/12).
 * Returns null when the value carries no avatar meaning.
 */
export function avatarStateForTicketStage(stage: string | null | undefined): AvatarState | null {
  switch (stage) {
    case "queued":
    case "assigned":
      return "thinking";
    case "working":
    case "running":
      return "working";
    case "awaiting_answer":
    case "awaiting_review":
      return "waiting";
    case "blocked":
    case "failed":
      return "blocked";
    case "done":
    case "completed":
    case "delivered":
      return "done";
    case "stopped":
    case "cancelled":
      return "idle";
    default:
      return null;
  }
}

export function avatarStateForRunStep(status: string | null | undefined): AvatarState | null {
  switch (status) {
    case "working":
    case "running":
      return "working";
    case "done":
    case "completed":
      return "done";
    case "failed":
    case "error":
      return "blocked";
    case "queued":
    case "pending":
      return "thinking";
    default:
      return null;
  }
}
