import { Link } from "react-router-dom";

import { BotAvatar } from "@/components/BotAvatar";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/states";
import { botProfileFor, normalizedBotId } from "@/lib/agent";
import { useProjectAgents } from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { useSession } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";

/**
 * `/agents`: 2x2 grid of the project's fixed team (Milo / Nova / Pip / Scout).
 * Each card links to `/agents/:id` for Soul, prompt, model and skill binding.
 */
export default function AgentsPage() {
  const session = useSession();
  const projectId = session.data?.default_project_id;
  const agentsQuery = useProjectAgents(projectId);
  const agents = agentsQuery.data ?? [];
  const bots = useProjectEvents((state) => state.bots);

  return (
    <div data-testid="agents-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1120px] px-4 pb-12 pt-5 sm:px-6 sm:pt-8 lg:px-10">
        <div className="mb-5">
          <p className="font-mono text-[10px] uppercase tracking-[.14em] text-[#B04619]">AGENTS</p>
          <h1 className="mt-1 text-[27px] font-extrabold leading-[1.15] tracking-[-.022em]">智能体</h1>
          <p className="mt-1.5 max-w-[64ch] text-[13px] leading-[1.65] text-body">
            Super Atoms 的固定班底。点击任意智能体，配置它的 Soul、系统提示词、模型与技能。
          </p>
        </div>

        {!projectId ? (
          <ErrorState title="无法确定默认项目" message="会话中缺少 default_project_id，请刷新页面重新建立会话。" />
        ) : agentsQuery.isLoading ? (
          <ListSkeleton rows={4} columns={2} label="正在加载智能体列表…" className="min-h-60" />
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
          <div data-testid="agent-grid" className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {agents.map((agent) => {
              const profile = botProfileFor(agent.key);
              const lead = normalizedBotId(agent.key) === "milo";
              const role = normalizedBotId(agent.key) ? profile.role : agent.role;
              return (
                <Link
                  key={agent.id}
                  to={`/agents/${agent.id}`}
                  data-testid={`agent-card-${agent.key}`}
                  className="group flex flex-col gap-2.5 rounded-[16px] border border-card-border bg-card p-4 pb-3.5 shadow-[0_8px_22px_rgba(104,62,38,.05)] transition duration-200 hover:-translate-y-px hover:border-[#E2D0BE] hover:shadow-[0_12px_28px_rgba(104,62,38,.09)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                >
                  <span className="flex items-start gap-2.5">
                    <BotAvatar
                      agent={profile.id}
                      state={bots[agent.key] ?? "idle"}
                      size={38}
                      label={`${agent.name} avatar`}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2">
                        <span className="truncate text-[15px] font-bold tracking-[-.01em] text-foreground">
                          {agent.name}
                        </span>
                        <span
                          className={
                            lead
                              ? "ml-auto shrink-0 rounded-full bg-[#FBEDE1] px-2 py-0.5 font-mono text-[9px] tracking-[.04em] text-[#B04619]"
                              : "ml-auto shrink-0 rounded-full bg-black/[.05] px-2 py-0.5 font-mono text-[9px] tracking-[.04em] text-muted-foreground"
                          }
                        >
                          {lead ? "默认接待" : "按需调度"}
                        </span>
                      </span>
                      <span className="mt-0.5 block truncate text-[10.5px] text-muted-foreground">{role}</span>
                    </span>
                  </span>
                  <p className="min-h-10 text-xs leading-[1.65] text-body">{agent.description}</p>
                  <span className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-dashed border-border pt-2.5">
                    <span className="rounded-full bg-black/[.045] px-2 py-0.5 text-[10px] text-muted-foreground">
                      技能 {agent.skills.length}
                    </span>
                    <span className="rounded-full bg-black/[.045] px-2 py-0.5 text-[10px] text-muted-foreground">
                      模型 {agent.effective_model?.adapter ?? "未配置"}
                    </span>
                    <span className="ml-auto font-mono text-[10px] text-muted-foreground transition-colors group-hover:text-[#B04619]">
                      配置 →
                    </span>
                  </span>
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
