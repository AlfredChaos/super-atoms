import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import { ConfirmationCard } from "@/components/ai-elements/confirmation"
import { FileTree, type FileNode } from "@/components/ai-elements/file-tree"
import { MessageTurn } from "@/components/ai-elements/message"
import { PromptInput } from "@/components/ai-elements/prompt-input"
import { ToolTrace } from "@/components/ai-elements/tool"
import { TooltipProvider } from "@/components/ui/tooltip"

const TREE: FileNode[] = [
  {
    type: "folder",
    name: "src",
    path: "src",
    children: [
      { type: "file", name: "App.tsx", path: "src/App.tsx" },
      { type: "file", name: "Hero.tsx", path: "src/components/Hero.tsx" },
    ],
  },
]

describe("AI Elements adapted patterns", () => {
  it("FileTree expands folders and reports the selected file path", async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    const { rerender } = render(
      <FileTree nodes={TREE} selectedPath="src/App.tsx" onSelect={onSelect} />,
    )

    const appButton = screen.getByRole("button", { name: /App\.tsx/ })
    expect(appButton).toHaveAttribute("aria-current", "true")

    await user.click(screen.getByRole("button", { name: /Hero\.tsx/ }))
    expect(onSelect).toHaveBeenCalledWith("src/components/Hero.tsx")

    rerender(<FileTree nodes={TREE} selectedPath="src/components/Hero.tsx" onSelect={onSelect} />)
    expect(screen.getByRole("button", { name: /Hero\.tsx/ })).toHaveAttribute("aria-current", "true")
  })

  it("PromptInput sends trimmed text, exposes stop while busy, and disables empty send", async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    const onStop = vi.fn()
    const { rerender } = render(<PromptInput onSend={onSend} onStop={onStop} />)

    const sendButton = screen.getByRole("button", { name: "Send message" })
    expect(sendButton).toBeDisabled()

    const textarea = screen.getByPlaceholderText("让 Agent 修改你的项目...")
    await user.type(textarea, "  更新首页  ")
    expect(sendButton).toBeEnabled()
    await user.click(sendButton)

    expect(onSend).toHaveBeenCalledWith({ text: "更新首页", attachments: [] })
    expect(textarea).toHaveValue("")

    rerender(<PromptInput onSend={onSend} onStop={onStop} busy />)
    expect(screen.queryByRole("button", { name: "Send message" })).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Stop generation" }))
    expect(onStop).toHaveBeenCalledTimes(1)
  })

  it("ConfirmationCard requests approval and renders the resolved tool line", async () => {
    const user = userEvent.setup()
    const onDecide = vi.fn()
    const { rerender } = render(
      <ConfirmationCard
        id="req_1"
        title="运行 rm -rf dist？"
        description="该命令会删除构建目录，无法撤销。"
        command="rm -rf dist"
        onDecide={onDecide}
      />,
    )

    expect(screen.getByText("运行 rm -rf dist？")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "批准" }))
    expect(onDecide).toHaveBeenCalledWith("req_1", "approved")

    rerender(
      <ConfirmationCard
        id="req_1"
        title="运行 rm -rf dist？"
        command="rm -rf dist"
        decision="approved"
      />,
    )
    expect(screen.getByText(/已批准 rm -rf dist/)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "批准" })).not.toBeInTheDocument()

    rerender(
      <ConfirmationCard
        id="req_1"
        title="运行 rm -rf dist？"
        command="rm -rf dist"
        decision="denied"
      />,
    )
    expect(screen.getByText(/已拒绝 rm -rf dist/)).toBeInTheDocument()
  })

  it("ToolTrace shows output for expandable calls and error details", () => {
    render(
      <TooltipProvider>
        <ToolTrace
          calls={[
            {
              id: "c1",
              name: "run_command",
              command: "ls src",
              status: "success",
              output: "App.tsx",
            },
            {
              id: "c2",
              name: "run_command",
              command: "pnpm build",
              status: "error",
              errorText: "Build failed",
            },
          ]}
        />
      </TooltipProvider>,
    )

    expect(screen.getByText(/已运行 ls src/)).toBeInTheDocument()
    expect(screen.getByText(/执行失败 pnpm build/)).toBeInTheDocument()
    expect(screen.getByText("Build failed")).toBeInTheDocument()
  })

  it("MessageTurn renders user bubble vs assistant text with actions", () => {
    const { container } = render(
      <TooltipProvider>
        <MessageTurn turn={{ id: "u1", role: "user", text: "你好" }} />
        <MessageTurn turn={{ id: "a1", role: "assistant", text: "已收到" }} onRetry={vi.fn()} />
      </TooltipProvider>,
    )

    expect(screen.getByText("你好")).toBeInTheDocument()
    expect(screen.getByText("已收到")).toBeInTheDocument()
    const retryButtons = screen.getAllByRole("button", { name: "Retry" })
    expect(retryButtons).toHaveLength(1)
    const messageNodes = container.querySelectorAll('[data-slot="message"]')
    expect(messageNodes).toHaveLength(2)
    expect(within(messageNodes[0] as HTMLElement).getByText("你好")).toBeInTheDocument()
  })
})
