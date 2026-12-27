// Adapted from shadcn/ui AI Elements — Message (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/message
// Changes: no "use client", no AI SDK; takes a plain ChatTurn prop.
import * as React from "react"
import { CheckIcon, CopyIcon, RefreshCcwIcon } from "lucide-react"

import { Bubble, BubbleContent } from "@/components/ui/bubble"
import { Button } from "@/components/ui/button"
import {
  Message,
  MessageContent,
  MessageFooter,
} from "@/components/ui/message"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

export interface ChatTurn {
  id: string
  role: "user" | "assistant"
  text: string
  streaming?: boolean
}

function MessageAction({
  label,
  children,
  ...props
}: React.ComponentProps<typeof Button> & { label: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={label} {...props}>
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>
        <p>{label}</p>
      </TooltipContent>
    </Tooltip>
  )
}

export function MessageTurn({
  turn,
  onRetry,
  footer,
}: {
  turn: ChatTurn
  onRetry?: (id: string) => void
  footer?: React.ReactNode
}) {
  const [copied, setCopied] = React.useState(false)

  React.useEffect(() => {
    if (!copied) return
    const timeout = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timeout)
  }, [copied])

  if (turn.role === "user") {
    return (
      <Message align="end">
        <MessageContent className="gap-2">
          <Bubble align="end" variant="muted">
            <BubbleContent>{turn.text}</BubbleContent>
          </Bubble>
          <MessageFooter>
            <MessageAction
              label={copied ? "Copied" : "Copy"}
              onClick={() => {
                void navigator.clipboard?.writeText(turn.text)
                setCopied(true)
              }}
            >
              {copied ? <CheckIcon /> : <CopyIcon />}
            </MessageAction>
          </MessageFooter>
        </MessageContent>
      </Message>
    )
  }

  return (
    <Message>
      <MessageContent className="gap-2">
        <div
          className="whitespace-pre-wrap leading-relaxed"
          aria-busy={turn.streaming || undefined}
        >
          {turn.text}
        </div>
        {footer ?? (
          <MessageFooter className="px-0">
            <MessageAction
              label={copied ? "Copied" : "Copy"}
              onClick={() => {
                void navigator.clipboard?.writeText(turn.text)
                setCopied(true)
              }}
            >
              {copied ? <CheckIcon /> : <CopyIcon />}
            </MessageAction>
            {onRetry && (
              <MessageAction label="Retry" onClick={() => onRetry(turn.id)}>
                <RefreshCcwIcon />
              </MessageAction>
            )}
          </MessageFooter>
        )}
      </MessageContent>
    </Message>
  )
}
