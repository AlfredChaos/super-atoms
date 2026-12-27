// Adapted from shadcn/ui AI Elements — Confirmation (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/confirmation
// Changes: no "use client", no AI SDK; approval state is owned by the caller.
import { CircleCheckIcon, TerminalIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemMedia,
  ItemTitle,
} from "@/components/ui/item"
import { Trace, TraceIcon, TraceLine, TraceTitle } from "@/components/ui/trace"

export type ConfirmationDecision = "approved" | "denied"

export interface ConfirmationProps {
  id: string
  /** Short question, e.g. "运行 rm -rf dist？" */
  title: string
  description?: string
  command?: string
  decision?: ConfirmationDecision | null
  onDecide?: (id: string, decision: ConfirmationDecision) => void
}

export function ConfirmationCard({
  id,
  title,
  description,
  command,
  decision,
  onDecide,
}: ConfirmationProps) {
  if (decision) {
    const denied = decision === "denied"
    return (
      <Trace>
        <TraceLine status={denied ? "error" : undefined}>
          <TraceIcon>
            <CircleCheckIcon />
          </TraceIcon>
          <TraceTitle>
            {denied ? "已拒绝" : "已批准"} {command ?? title}
          </TraceTitle>
        </TraceLine>
      </Trace>
    )
  }

  return (
    <Item variant="outline" size="sm" className="flex-wrap">
      <ItemMedia variant="icon">
        <TerminalIcon />
      </ItemMedia>
      <ItemContent>
        <ItemTitle>{title}</ItemTitle>
        {description && <ItemDescription>{description}</ItemDescription>}
      </ItemContent>
      <ItemActions>
        <Button size="sm" variant="outline" onClick={() => onDecide?.(id, "denied")}>
          拒绝
        </Button>
        <Button size="sm" onClick={() => onDecide?.(id, "approved")}>
          批准
        </Button>
      </ItemActions>
    </Item>
  )
}
