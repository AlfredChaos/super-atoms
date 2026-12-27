import { useEffect, useRef, useState } from "react"

import { ChatThread } from "@/components/ai-elements/chat-thread"
import {
  ConfirmationCard,
  type ConfirmationDecision,
} from "@/components/ai-elements/confirmation"
import { FileTree } from "@/components/ai-elements/file-tree"
import type { ChatTurn } from "@/components/ai-elements/message"
import { PromptInput } from "@/components/ai-elements/prompt-input"
import { ToolTrace, type ToolCall } from "@/components/ai-elements/tool"
import { Badge } from "@/components/ui/badge"
import { DEMO_CHAT_TURNS, DEMO_FILE_TREE } from "@/lib/demo-data"

const BASE_TOOL_CALLS: ToolCall[] = [
  {
    id: "call_read",
    name: "read_file",
    command: "src/components/Hero.tsx",
    status: "success",
    output: "... 24 行，包含 hero-view.jpg 引用",
  },
  {
    id: "call_build",
    name: "run_command",
    command: "pnpm build",
    status: "success",
    output: "vite v8.4.6 building for production...\n✓ 34 modules transformed.\n✓ built in 1.2s",
  },
]

export function AIElementsSection() {
  const [turns, setTurns] = useState<ChatTurn[]>(DEMO_CHAT_TURNS)
  const [busy, setBusy] = useState(false)
  const [decision, setDecision] = useState<ConfirmationDecision | null>(null)
  const [resolvedCalls, setResolvedCalls] = useState<ToolCall[]>([])
  const [selectedFile, setSelectedFile] = useState("src/components/Hero.tsx")
  const timersRef = useRef<Array<ReturnType<typeof setTimeout>>>([])

  useEffect(() => {
    return () => {
      for (const timer of timersRef.current) clearTimeout(timer)
      timersRef.current = []
    }
  }, [])

  function handleSend(payload: {
    text: string
    attachments: { id: string; name: string }[]
  }) {
    const userTurn: ChatTurn = {
      id: `u_${Date.now()}`,
      role: "user",
      text: payload.text,
    }
    setTurns((current) => [...current, userTurn])
    setBusy(true)
    const timer = setTimeout(() => {
      const attachmentNote =
        payload.attachments.length > 0
          ? `（附件：${payload.attachments.map((file) => file.name).join("、")}）`
          : ""
      setTurns((current) => [
        ...current,
        {
          id: `a_${Date.now()}`,
          role: "assistant",
          text: `已收到指令：「${payload.text}」${attachmentNote}。这是 spike 的占位回复，不调用模型。`,
        },
      ])
      setBusy(false)
    }, 500)
    timersRef.current.push(timer)
  }

  function handleStop() {
    for (const timer of timersRef.current) clearTimeout(timer)
    timersRef.current = []
    setBusy(false)
    setTurns((current) => [
      ...current,
      { id: `a_${Date.now()}`, role: "assistant", text: "已停止生成。" },
    ])
  }

  function handleDecide(id: string, next: ConfirmationDecision) {
    setDecision(next)
    setResolvedCalls([
      {
        id: `call_clean_${id}`,
        name: "run_command",
        command: "rm -rf dist",
        status: next === "approved" ? "success" : "denied",
        output: next === "approved" ? "dist/ 已清空（mock）" : undefined,
        errorText: next === "denied" ? "用户拒绝执行" : undefined,
      },
    ])
  }

  const calls = [...BASE_TOOL_CALLS, ...resolvedCalls]

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_280px]">
      <section className="flex flex-col gap-3 rounded-xl border bg-card p-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">聊天线程（Message / Message Scroller）</h2>
          <Badge variant="outline">AI Elements radix</Badge>
          <Badge variant="secondary">无 AI SDK 运行时</Badge>
        </div>

        <ChatThread
          turns={turns}
          renderTurnFooter={(turn) =>
            turn.id === "m2" ? (
              <div className="flex flex-col gap-2.5">
                <ToolTrace calls={calls} />
                <ConfirmationCard
                  id="req_clean_dist"
                  title="运行 rm -rf dist？"
                  description="该命令会删除构建目录，无法撤销。"
                  command="rm -rf dist"
                  decision={decision}
                  onDecide={handleDecide}
                />
              </div>
            ) : undefined
          }
        />

        <PromptInput onSend={handleSend} onStop={handleStop} busy={busy} />
        <p className="text-xs text-muted-foreground">
          Prompt Input 复用 Input Group + Attachment（附件按钮、移除、Enter 发送 / Shift+Enter 换行、停止按钮）。
        </p>
      </section>

      <aside className="flex flex-col gap-3 rounded-xl border bg-card p-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">文件树（File Tree）</h2>
          <Badge variant="outline">Collapsible + Button</Badge>
        </div>
        <FileTree
          nodes={DEMO_FILE_TREE}
          selectedPath={selectedFile}
          onSelect={setSelectedFile}
        />
        <div className="mt-auto rounded-lg bg-muted/60 px-2.5 py-2 font-mono text-[11px] text-muted-foreground">
          已选：{selectedFile}
        </div>
        <p className="text-xs text-muted-foreground">
          文件树只负责目录展开与选中；内容查看与 v1→v2 diff 在「文件」演示中。
        </p>
      </aside>
    </div>
  )
}
