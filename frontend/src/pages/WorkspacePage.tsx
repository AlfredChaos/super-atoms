import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { cn } from "cn";

import { ChatPane } from "@/components/ChatPane";
import {
  PanelRightGlyph,
  WorkspacePane,
  type WorkspaceTabId,
} from "@/components/WorkspacePane";
import type { CanvasBotInfo } from "@/components/workspace/canvas/canvas-types";
import { pickDefaultConversation } from "@/lib/conversation";
import {
  LAYOUT_STORAGE_KEYS,
  RIGHT_PANE_DEFAULT_WIDTH,
  RIGHT_PANE_MAX_WIDTH,
  RIGHT_PANE_MIN_WIDTH,
  clampRightPaneWidth,
  isRightPaneState,
  type RightPaneState,
} from "@/lib/layout";
import { useConversations } from "@/lib/queries";
import { isFiniteNumber, usePersistedState } from "@/lib/use-persisted-state";
import { useProjectEventStream } from "@/lib/use-project-events";
import { useNarrowViewport } from "@/lib/use-media-query";
import type { Card } from "@/lib/types";

/**
 * `/projects/:id/workspace` — three-column workbench: nav | chat | workspace tabs.
 * Owns the SSE stream, active conversation resolution (URL `?conversation=`
 * or the project's default 主聊天), the right-hand tab and the preview version
 * selected from chat version cards. Right pane collapse/maximize and its drag
 * width persist per browser.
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
  const [rightResizing, setRightResizing] = useState(false);

  const [rightPaneState, setRightPaneState] = usePersistedState<RightPaneState>(
    LAYOUT_STORAGE_KEYS.rightPaneState,
    "open",
    isRightPaneState,
  );
  const [rightPaneWidth, setRightPaneWidth] = usePersistedState(
    LAYOUT_STORAGE_KEYS.rightPaneWidth,
    RIGHT_PANE_DEFAULT_WIDTH,
    isFiniteNumber,
  );
  const workspaceRef = useRef<HTMLDivElement>(null);
  const rightResizeCleanupRef = useRef<(() => void) | null>(null);
  const effectiveRightWidth = clampRightPaneWidth(rightPaneWidth);
  const rightCollapsed = rightPaneState === "collapsed";
  const rightMaximized = rightPaneState === "maximized";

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

  useEffect(() => () => rightResizeCleanupRef.current?.(), []);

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

  function handleRightResizeStart(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = effectiveRightWidth;
    const availableWidth = workspaceRef.current?.getBoundingClientRect().width ?? window.innerWidth;
    const previousCursor = document.body.style.cursor;
    document.body.style.cursor = "col-resize";
    setRightResizing(true);
    const onMove = (moveEvent: globalThis.PointerEvent) => {
      setRightPaneWidth(
        clampRightPaneWidth(startWidth + (startX - moveEvent.clientX), availableWidth),
      );
    };
    const cleanup = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", cleanup);
      window.removeEventListener("pointercancel", cleanup);
      document.body.style.cursor = previousCursor;
      setRightResizing(false);
      rightResizeCleanupRef.current = null;
    };
    rightResizeCleanupRef.current = cleanup;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", cleanup);
    window.addEventListener("pointercancel", cleanup);
  }

  function handleRightResizeKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const availableWidth = workspaceRef.current?.getBoundingClientRect().width ?? window.innerWidth;
    const delta = event.key === "ArrowLeft" ? 16 : -16;
    setRightPaneWidth(clampRightPaneWidth(effectiveRightWidth + delta, availableWidth));
  }

  const chatPane = (
    <ChatPane
      key={`${projectId}:${conversationId ?? "none"}`}
      projectId={projectId}
      conversationId={conversationId}
      onSelectConversation={selectConversation}
      onOpenPreview={openPreview}
      fullWidth={rightCollapsed}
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
      width={effectiveRightWidth}
      maximized={rightMaximized}
      resizing={rightResizing}
      onCollapse={() => setRightPaneState("collapsed")}
      onToggleMaximize={() =>
        setRightPaneState((current) => (current === "maximized" ? "open" : "maximized"))
      }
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
    <div
      ref={workspaceRef}
      className="relative flex min-h-0 min-w-0 flex-1 overflow-hidden"
      data-testid="workspace-page"
      data-right-pane={rightPaneState}
    >
      <div
        className={cn(
          "flex min-h-0 min-w-0 flex-1",
          rightMaximized && "hidden",
        )}
        aria-hidden={rightMaximized || undefined}
      >
        {chatPane}
      </div>
      {!rightCollapsed && (
        <>
          {!rightMaximized && (
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="调整工作区侧栏宽度"
              aria-valuemin={RIGHT_PANE_MIN_WIDTH}
              aria-valuemax={RIGHT_PANE_MAX_WIDTH}
              aria-valuenow={Math.round(effectiveRightWidth)}
              tabIndex={0}
              data-testid="workspace-resize-handle"
              onPointerDown={handleRightResizeStart}
              onKeyDown={handleRightResizeKeyDown}
              className="group relative z-20 -mx-1 w-2 shrink-0 cursor-col-resize touch-none outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                className="pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-transparent transition-colors group-hover:bg-primary/50 group-focus-visible:bg-primary/60"
                aria-hidden="true"
              />
            </div>
          )}
          {workspacePane}
        </>
      )}
      {rightCollapsed && (
        <button
          type="button"
          aria-label="展开侧栏"
          title="展开侧栏"
          data-testid="workspace-expand-right"
          onClick={() => setRightPaneState("open")}
          className="absolute right-2 top-2.5 z-20 flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <PanelRightGlyph className="size-4" />
        </button>
      )}
    </div>
  );
}
