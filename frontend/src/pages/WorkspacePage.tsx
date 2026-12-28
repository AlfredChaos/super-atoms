import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { cn } from "cn";

import { ChatPane } from "@/components/ChatPane";
import { WorkspacePane, type WorkspaceTabId } from "@/components/WorkspacePane";
import type { CanvasBotInfo } from "@/components/workspace/canvas/canvas-types";
import { pickDefaultConversation } from "@/lib/conversation";
import { useConversations } from "@/lib/queries";
import { useProjectEventStream } from "@/lib/use-project-events";
import { useNarrowViewport } from "@/lib/use-media-query";
import type { Card } from "@/lib/types";

/**
 * `/projects/:id` — three-column workbench: nav | chat | workspace tabs.
 * Owns the SSE stream, active conversation resolution (URL `?conversation=`
 * or the project's default 主聊天), the right-hand tab and the preview version
 * selected from chat version cards.
 */
export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const projectId = id ?? "";
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const conversationParam = searchParams.get("conversation");
  const conversationsQuery = useConversations(projectId);
  const conversations = conversationsQuery.data ?? [];
  const conversationId = conversationParam ?? pickDefaultConversation(conversations);

  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("overview");
  const [previewVersionId, setPreviewVersionId] = useState<string | null>(null);
  const previousProjectRef = useRef(projectId);
  const narrow = useNarrowViewport();
  const [narrowTab, setNarrowTab] = useState<"chat" | "workspace">("chat");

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
    if (narrow) setNarrowTab("workspace");
  }

  function openCard(cardId: string, card?: Card) {
    if (card?.conversation_id && card.conversation_id !== conversationId) {
      selectConversation(card.conversation_id);
    }
    window.setTimeout(() => {
      const target = [...document.querySelectorAll<HTMLElement>("[data-card-id]")].find(
        (element) => element.dataset.cardId === cardId,
      );
      target?.scrollIntoView({ block: "center" });
    }, 120);
  }

  function openBot(bot: CanvasBotInfo) {
    navigate(`/agents?agent=${encodeURIComponent(bot.key || bot.id)}`);
  }

  const chatPane = (
    <ChatPane
      key={`${projectId}:${conversationId ?? "none"}`}
      projectId={projectId}
      conversationId={conversationId}
      onSelectConversation={selectConversation}
      onOpenPreview={openPreview}
    />
  );
  const workspacePane = (
    <WorkspacePane
      key={`pane:${projectId}`}
      projectId={projectId}
      conversationId={conversationId}
      activeTab={activeTab}
      onTabChange={setActiveTab}
      selectedVersionId={previewVersionId}
      onSelectVersion={setPreviewVersionId}
      onOpenPreview={openPreview}
      onOpenCard={openCard}
      onOpenBot={openBot}
    />
  );

  if (narrow) {
    const switchClass = (active: boolean) =>
      cn(
        "flex-1 rounded-lg px-3 py-1.5 text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
        active
          ? "bg-card font-medium text-foreground shadow-sm"
          : "text-body hover:bg-muted hover:text-foreground",
      );
    return (
      <div
        className="flex h-full min-h-0 min-w-0 flex-col"
        data-testid="workspace-page"
        data-layout="narrow"
      >
        <div
          role="tablist"
          aria-label="窄屏视图切换"
          data-testid="workspace-narrow-switch"
          className="flex shrink-0 items-center gap-1 border-b border-border bg-secondary/60 p-1.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={narrowTab === "chat"}
            data-testid="narrow-tab-chat"
            onClick={() => setNarrowTab("chat")}
            className={switchClass(narrowTab === "chat")}
          >
            聊天
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={narrowTab === "workspace"}
            data-testid="narrow-tab-workspace"
            onClick={() => setNarrowTab("workspace")}
            className={switchClass(narrowTab === "workspace")}
          >
            工作区
          </button>
        </div>
        <div
          data-testid="narrow-chat-panel"
          data-state={narrowTab === "chat" ? "active" : "inactive"}
          className={cn(
            "min-h-0 flex-1 overflow-hidden",
            narrowTab !== "chat" && "hidden",
          )}
        >
          {chatPane}
        </div>
        <div
          data-testid="narrow-workspace-panel"
          data-state={narrowTab === "workspace" ? "active" : "inactive"}
          className={cn(
            "min-h-0 flex-1 overflow-hidden",
            narrowTab !== "workspace" && "hidden",
          )}
        >
          {workspacePane}
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 overflow-hidden" data-testid="workspace-page">
      {chatPane}
      {workspacePane}
    </div>
  );
}
