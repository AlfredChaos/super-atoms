import { PlugIcon } from "lucide-react";

import { EmptyState } from "@/components/states";

/** `/connectors` placeholder: owner accounts + per-agent grants (W2-04). */
export default function ConnectorsPage() {
  return (
    <div data-testid="connectors-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[900px] px-6 py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">连接器</h1>
          <p className="mt-1 text-sm text-body">
            Owner 账号 + 每个 Agent 单独授权（只读 / 写入需审批，默认拒绝）
          </p>
        </div>
        <EmptyState
          icon={<PlugIcon className="size-4" />}
          title="连接器尚未授权"
          description="connector_accounts / agent_tool_grants / OAuth 流程由 W2-04 接入；真实 Composio 待验收阶段配置。"
        />
      </div>
    </div>
  );
}
