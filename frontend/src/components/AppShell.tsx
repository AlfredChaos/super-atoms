import { Suspense, useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { GlobalNav } from "@/components/GlobalNav";
import { RouteLoading } from "@/components/states";

const NARROW_QUERY = "(max-width: 1023px)";

function readNarrow(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia(NARROW_QUERY).matches;
}

/**
 * Three-column workbench shell (ADR-0007):
 * left global nav | center chat window | right project workspace tabs.
 * The workspace route supplies the center + right columns; global pages use
 * the full area to the right of the nav. Below 1024px the workbench degrades to
 * a placeholder; the projects list and project Issues views reflow to a single
 * column instead (W2-F2 narrow fallback).
 */
export function AppShell() {
  const location = useLocation();
  const [narrow, setNarrow] = useState(readNarrow);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const media = window.matchMedia(NARROW_QUERY);
    const listener = (event: MediaQueryListEvent) => setNarrow(event.matches);
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);

  const path = location.pathname;
  const supportsNarrowLayout =
    path === "/projects" || /^\/projects\/[^/]+\/issues\/?$/.test(path);
  if (narrow && supportsNarrowLayout) {
    return (
      <div className="min-h-dvh bg-background text-foreground" data-testid="narrow-shell">
        <main className="min-h-dvh min-w-0">
          <Suspense fallback={<RouteLoading label="加载页面…" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    );
  }

  return (
    <div className="h-dvh bg-background text-foreground">
      <div className="hidden h-full min-w-0 overflow-hidden lg:flex" data-testid="app-shell">
        <GlobalNav />
        <main className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <Suspense fallback={<RouteLoading label="加载页面…" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>

      <div
        className="flex min-h-dvh items-center justify-center p-8 lg:hidden"
        data-testid="narrow-fallback"
      >
        <div className="max-w-sm space-y-3 text-center">
          <div className="mx-auto flex size-10 items-center justify-center rounded-xl bg-primary text-sm font-semibold text-primary-foreground">
            SA
          </div>
          <h1 className="text-lg font-semibold tracking-tight">Super Atoms 工作台需要更宽的窗口</h1>
          <p className="text-sm leading-relaxed text-muted-foreground">
            当前是三栏桌面布局占位，请使用宽度 ≥ 1024px 的窗口。窄屏重排在 S1-07 接入。
          </p>
        </div>
      </div>
    </div>
  );
}
