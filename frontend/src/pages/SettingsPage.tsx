import { lazy, Suspense } from "react";
import { FlaskConicalIcon, LayoutDashboardIcon, PlugIcon, SettingsIcon } from "lucide-react";
import { NavLink } from "react-router-dom";
import { cn } from "cn";

import { RouteLoading } from "@/components/states";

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
 * `/settings` hub: single shell + tabs for 控制台 / 评测 / 连接器. The legacy
 * `/console`, `/eval`, `/connectors` routes redirect here so old links keep working.
 */
export default function SettingsPage({ section = "console" }: { section?: SettingsSection } = {}) {
  return (
    <div
      data-testid="settings-page"
      className="scrollbar-thin h-full w-full overflow-y-auto bg-background"
    >
      <div className="mx-auto max-w-[1120px] space-y-4 px-4 py-5 sm:px-6 sm:py-8">
        <div>
          <p className="mb-1.5 text-[10px] font-medium uppercase tracking-[0.14em] text-primary">
            Settings
          </p>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
            <SettingsIcon className="size-5 text-primary" aria-hidden="true" />
            设置
          </h1>
          <p className="mt-1 text-sm text-body">
            控制台、评测与连接器集中在这里，通过下方分区切换。
          </p>
        </div>

        <div
          role="tablist"
          aria-label="设置分区"
          className="flex flex-wrap gap-1 border-b border-border pb-2"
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
                  "flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "bg-secondary font-medium text-foreground"
                    : "text-body hover:bg-muted hover:text-foreground",
                )}
              >
                <Icon className="size-3.5" aria-hidden="true" />
                {item.label}
              </NavLink>
            );
          })}
        </div>

        <div role="tabpanel" aria-label={SECTION_LABELS[section]}>
          <Suspense fallback={<RouteLoading label="加载设置分区…" />}>
            {section === "console" && <ConsolePage embedded />}
            {section === "eval" && <EvalPage embedded />}
            {section === "connectors" && <ConnectorsPage embedded />}
          </Suspense>
        </div>
      </div>
    </div>
  );
}
