import { createElement } from "react";

import { getCardRenderer } from "@/components/cards/registry";
import { UnknownCard } from "@/components/cards/SystemCards";
import { effectiveCardState, type CardActions, type CardRenderProps } from "@/components/cards/types";
import type { Card, RequestSummary, VersionSummary } from "@/lib/types";

export interface CardViewProps {
  card: Card;
  actions: CardActions;
  projectId: string;
  conversationId?: string | null;
  request?: RequestSummary | null;
  version?: VersionSummary | null;
}

/** Resolves the renderer from the registry (fallback: UnknownCard) and renders one card. */
export function CardView({ card, actions, projectId, conversationId, request, version }: CardViewProps) {
  const Renderer = getCardRenderer(card.kind) ?? UnknownCard;
  const state = effectiveCardState(card, request);
  const props: CardRenderProps = {
    card,
    payload: card.payload && typeof card.payload === "object" ? card.payload : {},
    state,
    projectId,
    conversationId,
    request,
    version,
    actions,
  };
  return (
    <div data-card-id={card.id} data-card-kind={card.kind} data-card-state={state} className="min-w-0">
      {createElement(Renderer, props)}
    </div>
  );
}
