import { lazy, Suspense } from "react";
import { FlaskConicalIcon, LayoutDashboardIcon, PlugIcon, SettingsIcon } from "lucide-react";
import { NavLink } from "react-router-dom";
import { cn } from "cn";

import { RouteLoading } from "@/components/states";
import { useSession } from "@/lib/queries";

const ConsolePage = lazy(() => import("@/pages/ConsolePage"));
const EvalPage = lazy(() => import("@/pages/EvalPage"));
const ConnectorsPage = lazy(() => import("@/pages/ConnectorsPage"));

export type SettingsSection = "console" | "eval" | "connectors";

const SECTIONS: ReadonlyArray<{
  id: SettingsSection;
  label: string;
  to: string;
  icon: typeof LayoutDashboardIcon;
}> = [
  { id: "console", label: "控制台", to: "/settings/console", icon: LayoutDashboardIcon },
  { id: "eval", label: "评测", to: "/settings/eval", icon: FlaskConicalIcon },
  { id: "connectors", label: "连接器", to: "/settings/connectors", icon: PlugIcon },
];

const SECTION_LABELS: Record<SettingsSection, string> = {
  console: "控制台",
  eval: "评测",
  connectors: "连接器",
};

/**
 * `/settings` hub: single shell + left secondary nav for 控制台 / 评测 / 连接器.
 * Legacy `/console` `/eval` `/connectors` routes redirect here.
 */
export default function SettingsPage({ section = "console" }: { section?: SettingsSection } = {}) {
  const session = useSession().data;
  const demoSharedOwner = session?.features?.demo_shared_owner === true;

  return (
    <div
      data-testid="settings-page"
      className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
    >
      <div className="mx-auto max-w-[1120px] px-4 py-5 sm:px-6 sm:py-7">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
            <SettingsIcon className="size-5 text-primary" aria-hidden="true" />
            设置
          </h1>
          {demoSharedOwner && (
            <span
              data-testid="demo-shared-owner-badge"
              title="所有访客共享同一演示身份，内容公开可见"
              className="pill"
              style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
            >
              演示模式 · 共享身份
            </span>
          )}
        </div>

        <div className="flex flex-col gap-4 md:flex-row md:gap-8">
          <nav
            role="tablist"
            aria-label="设置分区"
            className="flex shrink-0 flex-row gap-1 md:w-[148px] md:flex-col"
          >
            {SECTIONS.map((item) => {
              const Icon = item.icon;
              const active = item.id === section;
              return (
                <NavLink
                  key={item.id}
                  to={item.to}
                  role="tab"
                  aria-selected={active}
                  data-testid={`settings-tab-${item.id}`}
                  className={cn(
                    "ux-press flex items-center gap-2 rounded-lg px-2.5 py-2 text-[12.5px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                    active
                      ? "bg-secondary font-semibold text-foreground"
                      : "text-body hover:bg-muted hover:text-foreground",
                  )}
                >
                  <Icon className="size-3.5" aria-hidden="true" />
                  {item.label}
                </NavLink>
              );
            })}
          </nav>

          <div
            key={section}
            role="tabpanel"
            aria-label={SECTION_LABELS[section]}
            className="ux-panel-enter min-w-0 flex-1"
          >
            <Suspense fallback={<RouteLoading label="加载设置分区…" />}>
              {section === "console" && <ConsolePage embedded />}
              {section === "eval" && <EvalPage embedded />}
              {section === "connectors" && <ConnectorsPage embedded />}
            </Suspense>
          </div>
        </div>
      </div>
    </div>
  );
}
