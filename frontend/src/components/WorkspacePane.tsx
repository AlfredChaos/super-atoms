import { lazy, Suspense } from "react";
import { Maximize2Icon, Minimize2Icon, PanelRightCloseIcon } from "lucide-react";
import { cn } from "cn";

import { RouteLoading } from "@/components/states";
import type { CanvasBotInfo } from "@/components/workspace/canvas/canvas-types";
import { useNarrowViewport } from "@/lib/use-media-query";
import type { Card } from "@/lib/types";

const OverviewTab = lazy(() => import("@/components/workspace/OverviewTab"));
const PreviewTab = lazy(() => import("@/components/workspace/PreviewTab"));
const CanvasTab = lazy(() => import("@/components/workspace/CanvasTab"));
const FilesTab = lazy(() => import("@/components/workspace/FilesTab"));
const EventsBadge = lazy(() => import("@/components/workspace/EventsBadge"));

export type WorkspaceTabId = "overview" | "preview" | "canvas" | "files";

const WORKSPACE_TABS: ReadonlyArray<{ id: WorkspaceTabId; label: string }> = [
  { id: "overview", label: "概要" },
  { id: "preview", label: "预览" },
  { id: "canvas", label: "画布" },
  { id: "files", label: "文件" },
];

export interface WorkspacePaneProps {
  projectId: string;
  conversationId?: string | null;
  activeTab?: WorkspaceTabId;
  onTabChange?: (tab: WorkspaceTabId) => void;
  selectedVersionId?: string | null;
  onSelectVersion?: (versionId: string) => void;
  onOpenPreview?: (versionId: string) => void;
  onOpenCard?: (cardId: string, card?: Card) => void;
  onOpenBot?: (bot: CanvasBotInfo) => void;
  width?: number;
  maximized?: boolean;
  onCollapse?: () => void;
  onToggleMaximize?: () => void;
}

/**
 * Right project workspace pane (ADR-0007): four peer tabs — 概要 / 预览 / 画布 / 文件.
 * No standalone timeline tab. Canvas (React Flow), files (CodeMirror) and the
 * SSE store live in their own lazy chunks so they never enter the entry bundle.
 */
export function WorkspacePane({
  projectId,
  conversationId,
  activeTab: controlledTab,
  onTabChange,
  selectedVersionId,
  onSelectVersion,
  onOpenPreview,
  onOpenCard,
  onOpenBot,
  width,
  maximized = false,
  onCollapse,
  onToggleMaximize,
}: WorkspacePaneProps) {
  const activeTab = controlledTab ?? "overview";
  const setActiveTab = onTabChange ?? (() => undefined);
  const narrow = useNarrowViewport();
  const isMaximized = !narrow && maximized;

  return (
    <section
      aria-label="项目工作区"
      data-testid="workspace-pane"
      data-state={isMaximized ? "maximized" : "open"}
      style={!narrow && !isMaximized && width ? { width } : undefined}
      className={cn(
        "flex h-full min-h-0 flex-col bg-background",
        narrow
          ? "w-full min-w-0"
          : isMaximized
            ? "w-full min-w-0 flex-1 border-l-0"
            : "min-w-[320px] max-w-[calc(100%-320px)] shrink-0 border-l border-border",
      )}
    >
      <header className="flex h-12 shrink-0 items-center gap-1 border-b border-border px-3">
        <div
          role="tablist"
          aria-label="项目工作区"
          className="scrollbar-thin flex min-w-0 items-center gap-1 overflow-x-auto"
          data-testid="workspace-tabs"
        >
          {WORKSPACE_TABS.map((tab) => {
            const active = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                aria-controls={`workspace-panel-${tab.id}`}
                data-tab={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "relative shrink-0 rounded-md px-2.5 py-2 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "font-medium text-foreground after:absolute after:inset-x-2 after:-bottom-[9px] after:h-0.5 after:rounded-full after:bg-primary"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <Suspense fallback={null}>
            <EventsBadge />
          </Suspense>
          {!narrow && onToggleMaximize && (
            <button
              type="button"
              aria-label={maximized ? "还原工作区" : "最大化工作区"}
              title={maximized ? "还原工作区" : "最大化工作区"}
              data-testid="workspace-maximize"
              onClick={onToggleMaximize}
              className="flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              {maximized ? (
                <Minimize2Icon className="size-3.5" aria-hidden="true" />
              ) : (
                <Maximize2Icon className="size-3.5" aria-hidden="true" />
              )}
            </button>
          )}
          {!narrow && onCollapse && (
            <button
              type="button"
              aria-label="折叠侧栏"
              title="折叠侧栏"
              data-testid="workspace-collapse"
              onClick={onCollapse}
              className="flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <PanelRightCloseIcon className="size-4" aria-hidden="true" />
            </button>
          )}
        </div>
      </header>

      <div
        id={`workspace-panel-${activeTab}`}
        role="tabpanel"
        className="scrollbar-thin min-h-0 flex-1 overflow-x-hidden overflow-y-auto p-4"
      >
        <Suspense fallback={<RouteLoading label="加载分区…" />}>
          {activeTab === "overview" && (
            <OverviewTab projectId={projectId} conversationId={conversationId} />
          )}
          {activeTab === "preview" && (
            <PreviewTab
              projectId={projectId}
              conversationId={conversationId}
              selectedVersionId={selectedVersionId ?? null}
              onSelectVersion={onSelectVersion}
            />
          )}
          {activeTab === "canvas" && (
            <CanvasTab
              projectId={projectId}
              conversationId={conversationId}
              onOpenPreview={onOpenPreview}
              onOpenCard={onOpenCard}
              onOpenBot={onOpenBot}
            />
          )}
          {activeTab === "files" && <FilesTab projectId={projectId} />}
        </Suspense>
      </div>
    </section>
  );
}
