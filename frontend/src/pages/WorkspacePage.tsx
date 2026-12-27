import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";

import { ChatPane } from "@/components/ChatPane";
import { WorkspacePane, type WorkspaceTabId } from "@/components/WorkspacePane";
import { pickDefaultConversation } from "@/lib/conversation";
import { useConversations } from "@/lib/queries";
import { useProjectEventStream } from "@/lib/use-project-events";

/**
 * `/projects/:id` — three-column workbench: nav | chat | workspace tabs.
 * Owns the SSE stream, active conversation resolution (URL `?conversation=`
 * or the project's default 主聊天), the right-hand tab and the preview version
 * selected from chat version cards.
 */
export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const projectId = id ?? "";
  const [searchParams, setSearchParams] = useSearchParams();
  const conversationParam = searchParams.get("conversation");
  const conversationsQuery = useConversations(projectId);
  const conversations = conversationsQuery.data ?? [];
  const conversationId = conversationParam ?? pickDefaultConversation(conversations);

  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("overview");
  const [previewVersionId, setPreviewVersionId] = useState<string | null>(null);
  const previousProjectRef = useRef(projectId);

  useProjectEventStream(projectId || undefined);

  useEffect(() => {
    if (previousProjectRef.current === projectId) return;
    previousProjectRef.current = projectId;
    setActiveTab("overview");
    setPreviewVersionId(null);
    if (searchParams.has("conversation")) {
      const next = new URLSearchParams(searchParams);
      next.delete("conversation");
      setSearchParams(next, { replace: true });
    }
  }, [projectId, searchParams, setSearchParams]);

  function selectConversation(conversationIdValue: string) {
    const next = new URLSearchParams(searchParams);
    next.set("conversation", conversationIdValue);
    setSearchParams(next);
  }

  function openPreview(versionId?: string | null) {
    if (versionId) setPreviewVersionId(versionId);
    setActiveTab("preview");
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 overflow-hidden" data-testid="workspace-page">
      <ChatPane
        key={`${projectId}:${conversationId ?? "none"}`}
        projectId={projectId}
        conversationId={conversationId}
        onSelectConversation={selectConversation}
        onOpenPreview={openPreview}
      />
      <WorkspacePane
        key={`pane:${projectId}`}
        projectId={projectId}
        conversationId={conversationId}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        selectedVersionId={previewVersionId}
        onSelectVersion={setPreviewVersionId}
      />
    </div>
  );
}
