import type { ReactNode } from "react";

import type {
  Card,
  PublishState,
  RequestSummary,
  RespondResponse,
  VersionDetail,
  VersionSummary,
} from "@/lib/types";

/** Side-effecting callbacks injected by the chat surface; cards stay presentation-first. */
export interface CardActions {
  /** `POST /api/requests/{request_id}/respond` (approval/question/oauth). */
  respond: (requestId: string, action: string, value?: unknown) => Promise<RespondResponse>;
  /** `POST /api/cards/{card_id}/actions` for non-request cards (retry/dismiss). */
  cardAction: (cardId: string, action: string, payload?: Record<string, unknown>) => Promise<Card>;
  /** `GET /api/requests/{request_id}` + cache upsert for OAuth status polling. */
  refreshRequest?: (requestId: string) => Promise<RequestSummary>;
  /** Send a follow-up user message in the current conversation. */
  sendMessage: (content: string) => Promise<void> | void;
  /** Switch the right-hand workspace to 预览 for a version. */
  openPreview: (versionId?: string | null) => void;
  /** `PATCH /api/conversations/{cid}` with `current_version_id`. */
  setCurrentVersion?: (versionId: string) => Promise<void>;
  /** `POST /api/projects/{pid}/publish` for a version. */
  publishVersion?: (versionId: string) => Promise<PublishState>;
  /** `GET /api/versions/{vid}` for the inline eval report. */
  fetchVersion?: (versionId: string) => Promise<VersionDetail>;
}

export interface CardRenderProps {
  card: Card;
  payload: Record<string, unknown>;
  /** Effective state: card.state, refined by SSE request status when present. */
  state: string;
  projectId: string;
  conversationId?: string | null;
  request?: RequestSummary | null;
  version?: VersionSummary | null;
  actions: CardActions;
}

/** A card renderer. Register new kinds with `registerCard(kind, renderer)` (W2-F5). */
export type CardRenderer = (props: CardRenderProps) => ReactNode;

export function effectiveCardState(card: Card, request?: RequestSummary | null): string {
  if (request?.status === "answered") return card.state === "completed" ? "completed" : "answered";
  if (request?.status === "expired") return "expired";
  if (request?.status === "cancelled") return "cancelled";
  if (request?.status === "pending" && !card.state) return "pending";
  return card.state;
}
