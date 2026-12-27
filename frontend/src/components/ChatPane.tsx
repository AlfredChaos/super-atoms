import { useState } from "react";
import { PlusIcon } from "lucide-react";
import { cn } from "cn";

import { MessageTurn, type ChatTurn } from "@/components/ai-elements/message";
import { PromptInput } from "@/components/ai-elements/prompt-input";
import { Badge } from "@/components/ui/badge";

const CONVERSATION_TABS = ["主聊天", "菜单改版", "上线前检查"] as const;

const PLACEHOLDER_TURNS: ChatTurn[] = [
  {
    id: "placeholder-user",
    role: "user",
    text: "把主色换成陶土橙，预约按钮文字改成「预约到店」。",
  },
  {
    id: "placeholder-assistant",
    role: "assistant",
    text: "沿用上一版接着改，不重新拆。消息流、流式输出与卡片将在 S1-07 接入，这里只是布局占位。",
  },
];

/**
 * Center chat window placeholder (ADR-0007): conversation tabs + message flow +
 * prompt input. No message sending / SSE wiring yet.
 */
export function ChatPane({ projectId }: { projectId?: string }) {
  const [activeTab, setActiveTab] = useState<string>(CONVERSATION_TABS[0]);

  return (
    <section
      aria-label="聊天窗口"
      data-testid="chat-pane"
      className="flex min-h-0 min-w-0 flex-1 flex-col bg-card"
    >
      <header className="flex h-12 shrink-0 items-center gap-1 border-b border-border px-3">
        <div role="tablist" aria-label="会话标签" className="flex min-w-0 items-center gap-1">
          {CONVERSATION_TABS.map((tab) => {
            const active = tab === activeTab;
            return (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setActiveTab(tab)}
                className={cn(
                  "flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[13px] transition-colors",
                  active
                    ? "bg-secondary font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <span className="max-w-[140px] truncate">{tab}</span>
                {tab === "主聊天" && (
                  <span
                    className="flex size-4 items-center justify-center rounded-full bg-warning-soft text-[10px] font-semibold text-warning"
                    title="有待确认请求（占位）"
                  >
                    ?
                  </span>
                )}
              </button>
            );
          })}
        </div>
        <button
          type="button"
          aria-label="新建会话（占位）"
          className="ml-1 flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          <PlusIcon className="size-4" aria-hidden="true" />
        </button>
        <Badge variant="outline" className="ml-auto hidden shrink-0 xl:inline-flex">
          {projectId ? `项目 ${projectId}` : "会话占位"}
        </Badge>
      </header>

      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-5 py-5">
        <div className="mx-auto flex max-w-[640px] flex-col gap-5">
          {PLACEHOLDER_TURNS.map((turn) => (
            <MessageTurn key={turn.id} turn={turn} />
          ))}

          <div className="rounded-xl border border-border bg-background p-3.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-medium">
                <span className="size-2 rounded-full bg-warning" aria-hidden="true" />
                Nova 正在工作 · 占位
              </div>
              <span className="text-xs text-muted-foreground">步骤列表与工具轨迹将在 W2-F5 接入</span>
            </div>
            <div className="mt-3 space-y-1.5">
              <div className="h-2.5 w-3/4 rounded-full bg-muted" />
              <div className="h-2.5 w-1/2 rounded-full bg-muted" />
              <div className="h-2.5 w-2/3 rounded-full bg-muted" />
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {["加一个「营业时间」区块", "做一个英文版", "菜单改横向滚动"].map((chip) => (
              <button
                key={chip}
                type="button"
                className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-body transition-colors hover:bg-muted"
              >
                {chip}
              </button>
            ))}
          </div>
        </div>
      </div>

      <footer className="shrink-0 border-t border-border p-4">
        <div className="mx-auto max-w-[640px]">
          <PromptInput
            onSend={() => undefined}
            placeholder="继续和 Milo 说…（输入占位，S1-07 接入）"
          />
          <p className="mt-2 text-[11px] text-muted-foreground">
            队列 / 停止 / 附件仅保留输入组件形态，尚未连接后端。
          </p>
        </div>
      </footer>
    </section>
  );
}
