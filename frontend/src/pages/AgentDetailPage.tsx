import { Link, useParams } from "react-router-dom";

import { AgentDetailPanel } from "@/components/config/AgentDetail";
import { ErrorState } from "@/components/states";
import { useSession } from "@/lib/queries";

/**
 * `/agents/:id`: single-column agent configuration (Soul, prompt + model,
 * skill binding, connector/tool grants).
 */
export default function AgentDetailPage() {
  const { id } = useParams();
  const session = useSession();
  const projectId = session.data?.default_project_id;

  return (
    <div data-testid="agent-detail-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1036px] px-4 pb-12 pt-5 sm:px-6 sm:pt-8 lg:px-10">
        <Link
          to="/agents"
          className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          ← 全部智能体
        </Link>
        <div className="mt-4">
          {id ? (
            <AgentDetailPanel agentId={id} projectId={projectId} />
          ) : (
            <ErrorState title="缺少智能体编号" message="URL 中缺少智能体 id。" />
          )}
        </div>
      </div>
    </div>
  );
}
