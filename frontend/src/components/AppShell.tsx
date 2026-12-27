import { Suspense } from "react";
import { Outlet } from "react-router-dom";

import { GlobalNav } from "@/components/GlobalNav";
import { RouteLoading } from "@/components/states";

/**
 * Three-column workbench shell (ADR-0007):
 * left global nav | center chat window | right project workspace tabs.
 * The workspace route supplies the center + right columns; global pages use
 * the full area to the right of the nav. Below 1024px the shell degrades to a
 * placeholder note instead of squeezing the columns.
 */
export function AppShell() {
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
