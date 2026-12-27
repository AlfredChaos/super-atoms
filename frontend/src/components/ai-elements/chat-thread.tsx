// Adapted from shadcn/ui AI Elements — Chat (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/chat
// Uses Message Scroller from @shadcn/ui to keep reading position while streaming.
import type { ReactNode } from "react"

import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/message-scroller"
import { MessageTurn, type ChatTurn } from "@/components/ai-elements/message"

export function ChatThread({
  turns,
  onRetry,
  renderTurnFooter,
}: {
  turns: ChatTurn[]
  onRetry?: (id: string) => void
  renderTurnFooter?: (turn: ChatTurn) => ReactNode
}) {
  return (
    <MessageScrollerProvider>
      <MessageScroller className="h-[360px] rounded-xl border bg-card">
        <MessageScrollerViewport>
          <MessageScrollerContent className="gap-6 px-5 py-5">
            {turns.map((turn) => (
              <MessageScrollerItem
                key={turn.id}
                messageId={turn.id}
                scrollAnchor={turn.id === turns.at(-1)?.id}
              >
                <MessageTurn
                  turn={turn}
                  onRetry={onRetry}
                  footer={renderTurnFooter?.(turn)}
                />
              </MessageScrollerItem>
            ))}
          </MessageScrollerContent>
        </MessageScrollerViewport>
        <MessageScrollerButton direction="end" />
      </MessageScroller>
    </MessageScrollerProvider>
  )
}
