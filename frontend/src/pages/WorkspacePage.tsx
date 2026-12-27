import { useParams } from "react-router-dom";

import { ChatPane } from "@/components/ChatPane";
import { WorkspacePane } from "@/components/WorkspacePane";

/** `/projects/:id` — three-column workbench: nav | chat | workspace tabs. */
export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const projectId = id ?? "demo";

  return (
    <div className="flex min-h-0 min-w-0 flex-1 overflow-hidden" data-testid="workspace-page">
      <ChatPane projectId={projectId} />
      <WorkspacePane projectId={projectId} />
    </div>
  );
}
