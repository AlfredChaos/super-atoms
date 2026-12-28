import { useState } from "react";

import { AgentDetailPanel } from "@/components/config/AgentDetail";
import { BotAvatar } from "@/components/BotAvatar";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { botProfileFor, normalizedBotId } from "@/lib/agent";
import { useProjectAgents } from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { useSession } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";

/**
 * `/agents`: project agent roster (Milo / Nova / Pip / Scout) + configuration
 * detail panel (instructions, model_config, skills binding, tool grants).
 */
export default function AgentsPage() {
  const session = useSession();
  const projectId = session.data?.default_project_id;
  const agentsQuery = useProjectAgents(projectId);
  const agents = agentsQuery.data ?? [];
  const bots = useProjectEvents((state) => state.bots);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected = agents.find((agent) => agent.id === selectedId) ?? agents[0] ?? null;

  return (
    <div data-testid="agents-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1120px] px-4 py-5 sm:px-6 sm:py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">智能体</h1>
          <p className="mt-1 text-sm text-body">4 个固定成员</p>
        </div>

        {!projectId ? (
          <ErrorState title="无法确定默认项目" message="会话中缺少 default_project_id，请刷新页面重新建立会话。" />
        ) : agentsQuery.isLoading ? (
          <LoadingState label="正在加载智能体列表…" />
        ) : agentsQuery.error ? (
          <ErrorState
            title="无法加载智能体列表"
            message={describeError(agentsQuery.error)}
            onRetry={() => void agentsQuery.refetch()}
          />
        ) : agents.length === 0 ? (
          <EmptyState
            title="项目里还没有智能体"
            description="系统会自动创建 Milo / Nova / Pip / Scout 四个成员。"
          />
        ) : (
          <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
            <nav aria-label="智能体列表" className="space-y-2">
              {agents.map((agent) => {
                const profile = botProfileFor(agent.key);
                const active = selected?.id === agent.id;
                const needsModel = !agent.effective_model;
                const role = normalizedBotId(agent.key) ? profile.role : agent.role;
                return (
                  <button
                    key={agent.id}
                    type="button"
                    data-testid={`agent-list-item-${agent.key}`}
                    aria-pressed={active}
                    onClick={() => setSelectedId(agent.id)}
                    className={
                      active
                        ? "flex w-full items-start gap-3 rounded-xl border border-primary/40 bg-card p-3 text-left shadow-sm"
                        : "flex w-full items-start gap-3 rounded-xl border border-border bg-card p-3 text-left transition-colors hover:bg-muted/40"
                    }
                  >
                    <BotAvatar
                      agent={profile.id}
                      state={bots[agent.key] ?? "idle"}
                      size={44}
                      label={`${agent.name} avatar`}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-semibold text-foreground">{agent.name}</span>
                        <span
                          role="status"
                          aria-label={needsModel ? "未配置模型" : "已就绪"}
                          title={needsModel ? "未配置模型" : "已就绪"}
                          className={`size-2 shrink-0 rounded-full ${
                            needsModel ? "bg-destructive" : "bg-success"
                          }`}
                        />
                      </span>
                      <span className="mt-0.5 block text-[11px] text-muted-foreground">{role}</span>
                    </span>
                  </button>
                );
              })}
            </nav>

            <div className="min-w-0">
              {selected && (
                <AgentDetailPanel
                  key={selected.id}
                  agentId={selected.id}
                  projectId={projectId}
                />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
