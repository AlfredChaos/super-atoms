import { ApprovalCard, ConnectorAuthCard, QuestionCard } from "@/components/cards/ApprovalCards";
import { DecisionCard } from "@/components/cards/DecisionCard";
import { RunStepCard } from "@/components/cards/RunStepCard";
import {
  ScheduleCreatedCard,
  SuggestionChipsCard,
  SystemProblemCard,
  ToolResultCard,
} from "@/components/cards/SystemCards";
import type { CardRenderer } from "@/components/cards/types";
import { EvalReportCard, PreviewCard } from "@/components/cards/VersionCards";

/**
 * Card registry (docs/api/03-conversations.md Card.kind).
 *
 * W2-F5 or later feature slices extend the card system without touching the
 * chat renderer:
 *
 * ```ts
 * import { registerCard } from "@/components/cards/registry";
 * registerCard("tool_result", MyToolResultCard); // receives CardRenderProps
 * ```
 *
 * Production slices should register at module load in their lazy chunk or
 * before mounting the workspace. Unknown kinds fall back to `UnknownCard`.
 */
const registry = new Map<string, CardRenderer>();

export function registerCard(kind: string, renderer: CardRenderer): void {
  registry.set(kind, renderer);
}

export function unregisterCard(kind: string): void {
  registry.delete(kind);
}

export function getCardRenderer(kind: string): CardRenderer | undefined {
  return registry.get(kind);
}

export function listRegisteredCardKinds(): string[] {
  return [...registry.keys()];
}

// Built-in S1 renderers (the ten frozen kinds + SSE run.step progress).
registerCard("decision", DecisionCard);
registerCard("run.step", RunStepCard);
registerCard("preview", PreviewCard);
registerCard("eval_report", EvalReportCard);
registerCard("system_problem", SystemProblemCard);
registerCard("suggestion_chips", SuggestionChipsCard);
registerCard("approval", ApprovalCard);
registerCard("question", QuestionCard);
registerCard("connector_auth", ConnectorAuthCard);
registerCard("tool_result", ToolResultCard);
registerCard("schedule_created", ScheduleCreatedCard);
