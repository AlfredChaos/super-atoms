import { Suspense, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { MenuIcon, XIcon } from "lucide-react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { GlobalNav } from "@/components/GlobalNav";
import { RouteLoading } from "@/components/states";
import {
  LAYOUT_STORAGE_KEYS,
  SIDEBAR_COLLAPSED_WIDTH,
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  clampSidebarWidth,
} from "@/lib/layout";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { isBooleanValue, isFiniteNumber, usePersistedState } from "@/lib/use-persisted-state";
import { useMediaQuery } from "@/lib/use-media-query";

const NARROW_QUERY = "(max-width: 1023px)";

/**
 * Three-column workbench shell (ADR-0007):
 * left global nav | center chat window | right project workspace tabs.
 * The workspace route supplies the center + right columns; global pages use
 * the full area to the right of the nav. Below 1024px the shell switches to a
 * compact top bar + slide-over navigation drawer so every route stays usable
 * at 390×844 (W3-02). Desktop sidebar collapse/width persist across visits.
 */
export function AppShell() {
  const narrow = useMediaQuery(NARROW_QUERY);
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);
  const [resizing, setResizing] = useState(false);
  const narrowNavRef = useRef<HTMLDivElement>(null);
  useDialogFocus(narrowNavRef, narrow && navOpen);
  const [sidebarCollapsed, setSidebarCollapsed] = usePersistedState(
    LAYOUT_STORAGE_KEYS.sidebarCollapsed,
    false,
    isBooleanValue,
  );
  const [sidebarWidth, setSidebarWidth] = usePersistedState(
    LAYOUT_STORAGE_KEYS.sidebarWidth,
    SIDEBAR_DEFAULT_WIDTH,
    isFiniteNumber,
  );
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  const effectiveSidebarWidth = sidebarCollapsed
    ? SIDEBAR_COLLAPSED_WIDTH
    : clampSidebarWidth(sidebarWidth);

  useEffect(() => {
    setNavOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!narrow || !navOpen) return;
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setNavOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [narrow, navOpen]);

  useEffect(() => () => resizeCleanupRef.current?.(), []);

  function handleSidebarResizeStart(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || sidebarCollapsed) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = effectiveSidebarWidth;
    const previousCursor = document.body.style.cursor;
    document.body.style.cursor = "col-resize";
    setResizing(true);
    const onMove = (moveEvent: globalThis.PointerEvent) => {
      setSidebarWidth(clampSidebarWidth(startWidth + moveEvent.clientX - startX));
    };
    const cleanup = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", cleanup);
      window.removeEventListener("pointercancel", cleanup);
      document.body.style.cursor = previousCursor;
      setResizing(false);
      resizeCleanupRef.current = null;
    };
    resizeCleanupRef.current = cleanup;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", cleanup);
    window.addEventListener("pointercancel", cleanup);
  }

  function handleSidebarResizeKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (sidebarCollapsed) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const delta = event.key === "ArrowLeft" ? -16 : 16;
    setSidebarWidth(clampSidebarWidth(effectiveSidebarWidth + delta));
  }

  if (narrow) {
    return (
      <div
        className="flex h-dvh flex-col bg-background text-foreground"
        data-testid="narrow-shell"
      >
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-[60] focus:rounded-lg focus:bg-card focus:px-3 focus:py-2 focus:text-xs focus:text-foreground focus:shadow"
        >
          跳到主要内容
        </a>
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background px-3">
          <button
            type="button"
            aria-label={navOpen ? "关闭导航" : "打开导航"}
            aria-expanded={navOpen}
            aria-controls="narrow-nav-drawer"
            data-testid="narrow-nav-toggle"
            onClick={() => setNavOpen((open) => !open)}
            className="flex size-8 items-center justify-center rounded-lg text-body outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"
          >
            {navOpen ? (
              <XIcon className="size-4" aria-hidden="true" />
            ) : (
              <MenuIcon className="size-4" aria-hidden="true" />
            )}
          </button>
          <Link
            to="/"
            className="rounded-md px-1 text-[15px] font-semibold tracking-tight text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"
          >
            Super Atoms
          </Link>
        </header>

        {navOpen && (
          <div className="fixed inset-0 z-50 lg:hidden" data-testid="narrow-nav-overlay">
            <div
              className="ux-scrim-enter absolute inset-0 bg-black/30"
              aria-hidden="true"
              onClick={() => setNavOpen(false)}
            />
            <div
              id="narrow-nav-drawer"
              ref={narrowNavRef}
              role="dialog"
              aria-modal="true"
              aria-label="全局导航面板"
              data-testid="narrow-nav-drawer"
              className="ux-drawer-enter absolute inset-y-0 left-0 flex w-[260px] max-w-[85vw] bg-background shadow-xl"
            >
              <GlobalNav className="w-full" />
            </div>
          </div>
        )}

        <main id="main-content" className="min-h-0 flex-1 overflow-hidden">
          <Suspense fallback={<RouteLoading label="加载页面…" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    );
  }

  return (
    <div className="h-dvh bg-background text-foreground">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-[60] focus:rounded-lg focus:bg-card focus:px-3 focus:py-2 focus:text-xs focus:text-foreground focus:shadow"
      >
        跳到主要内容
      </a>
      <div className="hidden h-full min-w-0 overflow-hidden lg:flex" data-testid="app-shell">
        <GlobalNav
          style={{ width: effectiveSidebarWidth }}
          collapsed={sidebarCollapsed}
          resizing={resizing}
          onToggleCollapse={() => setSidebarCollapsed((collapsed) => !collapsed)}
        />
        {!sidebarCollapsed && (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="调整侧边栏宽度"
            aria-valuemin={SIDEBAR_MIN_WIDTH}
            aria-valuemax={SIDEBAR_MAX_WIDTH}
            aria-valuenow={Math.round(effectiveSidebarWidth)}
            tabIndex={0}
            data-testid="sidebar-resize-handle"
            onPointerDown={handleSidebarResizeStart}
            onKeyDown={handleSidebarResizeKeyDown}
            className="group relative z-20 -mx-1 w-2 shrink-0 cursor-col-resize touch-none outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span
              className="pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-transparent transition-colors group-hover:bg-primary/50 group-focus-visible:bg-primary/60"
              aria-hidden="true"
            />
          </div>
        )}
        <main id="main-content" className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <Suspense fallback={<RouteLoading label="加载页面…" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
