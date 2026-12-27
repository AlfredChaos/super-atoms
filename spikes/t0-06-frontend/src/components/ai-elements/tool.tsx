// Adapted from shadcn/ui AI Elements — Tool (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/tool
// Changes: no AI SDK message parts; takes plain ToolCall rows.
import { TerminalIcon } from "lucide-react"

import { CodeBlock, CodeBlockContent } from "@/components/ui/code-block"
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"

export interface ToolCall {
  id: string
  name: string
  /** Human summary, e.g. the command line. */
  command: string
  status: "running" | "success" | "error" | "denied"
  output?: string
  errorText?: string
}

export function ToolTraceRow({
  call,
  defaultOpen,
}: {
  call: ToolCall
  defaultOpen?: boolean
}) {
  const failed = call.status === "error" || call.status === "denied"
  const title =
    call.status === "running"
      ? "执行中"
      : call.status === "error"
        ? "执行失败"
        : call.status === "denied"
          ? "已拒绝"
          : "已运行"
  const body = failed ? (call.errorText ?? "操作被拒绝") : call.output

  const line = (
    <TraceLine status={call.status === "running" ? "running" : failed ? "error" : undefined}>
      <TraceIcon>
        <TerminalIcon />
      </TraceIcon>
      <TraceTitle>
        {title} {call.command}
      </TraceTitle>
    </TraceLine>
  )

  if (body === undefined) return line

  return (
    <TraceCollapsible defaultOpen={defaultOpen}>
      <TraceCollapsibleTrigger>{line}</TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <CodeBlock size="sm">
          <CodeBlockContent wrap className="max-h-64">
            {body}
          </CodeBlockContent>
        </CodeBlock>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  )
}

export function ToolTrace({
  calls,
  defaultOpen,
}: {
  calls: ToolCall[]
  defaultOpen?: boolean
}) {
  if (calls.length === 0) return null
  return (
    <Trace>
      {calls.map((call) => (
        <ToolTraceRow
          key={call.id}
          call={call}
          defaultOpen={defaultOpen ?? call.status === "error"}
        />
      ))}
    </Trace>
  )
}
