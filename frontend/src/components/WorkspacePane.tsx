import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Maximize2Icon, Minimize2Icon } from "lucide-react";
import { cn } from "cn";

import { ListSkeleton } from "@/components/states";
import EventsBadge from "@/components/workspace/EventsBadge";
import type { CanvasBotInfo } from "@/components/workspace/canvas/canvas-types";
import { useNarrowViewport } from "@/lib/use-media-query";
import type { Card } from "@/lib/types";

const OverviewTab = lazy(() => import("@/components/workspace/OverviewTab"));
const PreviewTab = lazy(() => import("@/components/workspace/PreviewTab"));
const CanvasTab = lazy(() => import("@/components/workspace/CanvasTab"));
const FilesTab = lazy(() => import("@/components/workspace/FilesTab"));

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
  onOpenPreview?: (versionId?: string | null) => void;
  onOpenCard?: (cardId: string, card?: Card) => void;
  onOpenBot?: (bot: CanvasBotInfo) => void;
  width?: number;
  maximized?: boolean;
  resizing?: boolean;
  onCollapse?: () => void;
  onToggleMaximize?: () => void;
}

export function PanelRightGlyph({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <rect x="3" y="4" width="18" height="16" rx="3" />
      <path d="M14 4h4a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3h-4z" fill="currentColor" stroke="none" />
    </svg>
  );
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
  resizing = false,
  onCollapse,
  onToggleMaximize,
}: WorkspacePaneProps) {
  const activeTab = controlledTab ?? "overview";
  const setActiveTab = onTabChange ?? (() => undefined);
  const narrow = useNarrowViewport();
  const isMaximized = !narrow && maximized;
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [indicator, setIndicator] = useState<{ left: number; width: number }>({
    left: 0,
    width: 0,
  });
  const activeIndex = WORKSPACE_TABS.findIndex((tab) => tab.id === activeTab);

  useEffect(() => {
    const measure = () => {
      const button = tabRefs.current[activeTab];
      if (!button) return;
      const next = {
        left: button.offsetLeft + 12,
        width: Math.max(0, button.offsetWidth - 24),
      };
      setIndicator((previous) =>
        previous.left === next.left && previous.width === next.width ? previous : next,
      );
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [activeTab]);

  return (
    <section
      aria-label="项目工作区"
      data-testid="workspace-pane"
      data-state={isMaximized ? "maximized" : "open"}
      data-resizing={resizing ? "true" : undefined}
      style={!narrow && !isMaximized && width ? { width } : undefined}
      className={cn(
        "ux-pane flex h-full min-h-0 flex-col bg-background",
        narrow
          ? "w-full min-w-0"
          : isMaximized
            ? "w-full min-w-0 flex-1 border-l-0"
            : "min-w-[320px] max-w-[calc(100%-320px)] shrink-0 border-l border-[#EDE4DA]",
      )}
    >
      <header className="flex h-[46px] flex-[0_0_46px] shrink-0 items-center gap-1 border-b border-[#EDE4DA] bg-background pl-3.5 pr-2">
        <div
          role="tablist"
          aria-label="项目工作区"
          className="scrollbar-thin relative flex h-full min-w-0 items-center gap-0.5 overflow-x-auto"
          data-testid="workspace-tabs"
        >
          <span
            aria-hidden="true"
            data-testid="workspace-tab-indicator"
            data-active-index={activeIndex}
            className="ux-tab-indicator pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-primary"
            style={{
              width: indicator.width,
              transform: `translateX(${indicator.left}px)`,
              opacity: indicator.width > 0 ? 1 : 0,
            }}
          />
          {WORKSPACE_TABS.map((tab) => {
            const active = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                ref={(node) => {
                  tabRefs.current[tab.id] = node;
                }}
                aria-selected={active}
                aria-controls={`workspace-panel-${tab.id}`}
                data-tab={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "ux-press relative inline-flex h-full shrink-0 items-center px-3 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "font-bold text-foreground"
                    : "font-medium text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-0.5">
          <EventsBadge />
          {!narrow && onToggleMaximize && (
            <button
              type="button"
              aria-label={maximized ? "还原工作区" : "最大化工作区"}
              title={maximized ? "还原工作区" : "最大化工作区"}
              data-testid="workspace-maximize"
              onClick={onToggleMaximize}
              className="ux-press flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              {maximized ? (
                <Minimize2Icon className="size-[15px]" aria-hidden="true" />
              ) : (
                <Maximize2Icon className="size-[15px]" aria-hidden="true" />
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
              className="ux-press flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <PanelRightGlyph className="size-4" />
            </button>
          )}
        </div>
      </header>

      <div
        id={`workspace-panel-${activeTab}`}
        key={activeTab}
        role="tabpanel"
        className="ux-panel-enter flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
      >
        <Suspense
          fallback={
            <ListSkeleton
              rows={3}
              label="加载分区…"
              className="min-h-0 flex-1 overflow-hidden p-4"
            />
          }
        >
          {activeTab === "overview" && (
            <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-[14px] pb-[18px] pt-3">
              <OverviewTab
                projectId={projectId}
                conversationId={conversationId}
                onOpenPreview={() => {
                  if (onOpenPreview) onOpenPreview(null);
                  else setActiveTab("preview");
                }}
              />
            </div>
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
              onOpenPreview={(versionId) => onOpenPreview?.(versionId)}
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
