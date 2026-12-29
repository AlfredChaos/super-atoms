import { useCallback, useEffect, useState, type CSSProperties } from "react";
import {
  BotIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ClockIcon,
  FolderKanbanIcon,
  HomeIcon,
  PlusIcon,
  SettingsIcon,
  SparklesIcon,
} from "lucide-react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { cn } from "cn";

import { BrandMark } from "@/components/BrandMark";
import { NavProjectItem } from "@/components/NavProjectItem";
import { Skeleton } from "@/components/states";
import { useProjects, useSession } from "@/lib/queries";

const PRIMARY_NAV = [
  { to: "/", label: "首页", icon: HomeIcon, end: true },
  { to: "/projects", label: "项目", icon: FolderKanbanIcon, end: false },
  { to: "/schedules", label: "定时", icon: ClockIcon, end: false },
  { to: "/agents", label: "智能体", icon: BotIcon, end: false },
  { to: "/skills", label: "技能", icon: SparklesIcon, end: false },
] as const;

function navLinkClass({ isActive, collapsed }: { isActive: boolean; collapsed: boolean }): string {
  return cn(
    "ux-press flex items-center outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background",
    collapsed
      ? "size-8 justify-center rounded-[12px]"
      : "h-[34px] gap-[9px] rounded-[12px] px-[9px] text-[13px] font-medium",
    isActive
      ? "bg-[var(--selected-bg)] font-semibold text-foreground"
      : "text-[var(--sidebar-muted)] hover:bg-[rgba(130,75,50,0.07)] hover:text-foreground",
  );
}

export interface GlobalNavProps {
  className?: string;
  style?: CSSProperties;
  collapsed?: boolean;
  resizing?: boolean;
  onToggleCollapse?: () => void;
}

export function GlobalNav({
  className,
  style,
  collapsed = false,
  resizing = false,
  onToggleCollapse,
}: GlobalNavProps = {}) {
  const location = useLocation();
  const projectsQuery = useProjects();
  const session = useSession().data;
  const projects = projectsQuery.data ?? [];
  const projectCount = projects.length > 0 ? projects.length : (session?.project_count ?? 0);

  const activeProjectMatch = location.pathname.match(/^\/projects\/([^/]+)/);
  const activeProjectId = activeProjectMatch ? decodeURIComponent(activeProjectMatch[1]) : null;
  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>(() =>
    activeProjectId ? { [activeProjectId]: true } : {},
  );

  useEffect(() => {
    if (!activeProjectId) return;
    setExpandedProjects((previous) =>
      previous[activeProjectId] ? previous : { ...previous, [activeProjectId]: true },
    );
  }, [activeProjectId]);

  const setProjectExpanded = useCallback((projectId: string, expanded: boolean) => {
    setExpandedProjects((previous) =>
      previous[projectId] === expanded ? previous : { ...previous, [projectId]: expanded },
    );
  }, []);

  const onSettings =
    location.pathname === "/settings" || location.pathname.startsWith("/settings/");

  return (
    <aside
      aria-label="全局导航"
      style={style}
      data-resizing={resizing ? "true" : undefined}
      className={cn(
        "ux-pane flex h-full shrink-0 flex-col border-r border-[var(--sidebar-line)] bg-[var(--sidebar-bg)]",
        collapsed ? "px-2 pb-3 pt-3.5" : "px-3 pb-3 pt-3.5",
        !style && !className && "w-[232px]",
        className,
      )}
    >
      {collapsed ? (
        <div className="flex flex-col items-center gap-1.5 pb-3">
          <Link
            to="/"
            aria-label="Super Atoms 首页"
            title="Super Atoms"
            className="ux-press flex size-8 items-center justify-center rounded-lg text-primary outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
          >
            <BrandMark className="size-[18px]" />
          </Link>
          {onToggleCollapse && (
            <button
              type="button"
              aria-label="展开侧边栏"
              title="展开侧边栏"
              onClick={onToggleCollapse}
              className="ux-press flex size-7 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <ChevronRightIcon className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      ) : (
        <div className="flex items-center gap-2 px-1 pb-3.5 pt-0.5">
          <BrandMark className="size-[22px] shrink-0 text-primary" />
          <Link
            to="/"
            className="rounded-md text-[17px] font-extrabold leading-none tracking-[-0.02em] text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background"
          >
            Super <span className="text-primary">Atoms</span>
          </Link>
          {onToggleCollapse && (
            <button
              type="button"
              aria-label="折叠侧边栏"
              title="折叠侧边栏"
              onClick={onToggleCollapse}
              className="ux-press ml-auto flex size-[26px] items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <ChevronLeftIcon className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      )}

      <nav
        className={cn("flex flex-col", collapsed ? "items-center gap-1" : "gap-0.5")}
        aria-label="主导航"
      >
        {PRIMARY_NAV.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              aria-label={collapsed ? item.label : undefined}
              title={collapsed ? item.label : undefined}
              className={(props) => navLinkClass({ isActive: props.isActive, collapsed })}
            >
              <Icon className="size-4 shrink-0" aria-hidden="true" />
              {!collapsed && <span>{item.label}</span>}
              {!collapsed && item.to === "/projects" && (
                <span
                  aria-hidden="true"
                  data-testid="nav-projects-dot"
                  className="ml-auto size-[6px] shrink-0 rounded-full bg-[var(--accent)]"
                />
              )}
            </NavLink>
          );
        })}
      </nav>

      <div
        className={cn(
          "border-t border-[#E8DFD4]",
          collapsed ? "my-3 w-8 self-center" : "mx-0.5 mb-3 mt-3.5",
        )}
      />

      <div className="flex min-h-0 flex-1 flex-col">
        {collapsed ? (
          <div className="flex flex-col items-center pb-1.5">
            <Link
              to="/projects?new=1"
              aria-label="新建项目"
              title="新建项目"
              className="ux-press flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <PlusIcon className="size-3.5" aria-hidden="true" />
            </Link>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 px-1 pb-2">
            <span className="kicker text-[var(--sidebar-muted)]">项目</span>
            <span className="meta tabular-nums">{projectCount}</span>
            <Link
              to="/projects?new=1"
              aria-label="新建项目"
              title="新建项目"
              className="ux-press ml-auto flex size-[22px] items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <PlusIcon className="size-3.5" aria-hidden="true" />
            </Link>
          </div>
        )}

        <div
          className={cn(
            "scrollbar-thin flex flex-col overflow-y-auto",
            collapsed ? "items-center gap-1" : "gap-1",
          )}
          data-testid="nav-project-list"
        >
          {projectsQuery.isLoading &&
            (collapsed ? (
              <span role="status" aria-label="正在加载项目" className="py-2">
                <Skeleton className="size-7 rounded-lg" />
              </span>
            ) : (
              <div role="status" aria-busy="true" className="flex flex-col gap-1.5 px-1 py-1.5">
                <span className="sr-only">正在加载项目…</span>
                <Skeleton className="h-8 w-full rounded-[10px]" />
                <Skeleton className="h-8 w-[88%] rounded-[10px]" />
              </div>
            ))}
          {projectsQuery.error &&
            (collapsed ? (
              <button
                type="button"
                aria-label="重试加载项目"
                title="重试加载项目"
                onClick={() => void projectsQuery.refetch()}
                className="flex size-7 items-center justify-center rounded-full border border-border text-[11px] text-body outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
              >
                ↻
              </button>
            ) : (
              <div className="px-2 py-2 text-[11px] text-muted-foreground">
                <p>无法加载项目</p>
                <button
                  type="button"
                  onClick={() => void projectsQuery.refetch()}
                  className="mt-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-body outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
                >
                  重试
                </button>
              </div>
            ))}
          {!projectsQuery.isLoading &&
            !projectsQuery.error &&
            projects.map((project) => (
              <NavProjectItem
                key={project.id}
                project={project}
                collapsed={collapsed}
                expanded={Boolean(expandedProjects[project.id])}
                setExpanded={(next) => setProjectExpanded(project.id, next)}
              />
            ))}
        </div>
      </div>

      <div
        className={cn(
          "mt-3 flex items-center border-t border-[var(--sidebar-line)] pt-2.5",
          collapsed ? "flex-col gap-2" : "gap-1.5",
        )}
      >
        <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-transparent font-display text-[11px] font-bold text-primary">
          匿
        </div>
        {!collapsed && (
          <div
            className="min-w-0 flex-1 truncate text-[10.5px] leading-tight text-foreground"
            title={`匿名 Owner · OWNER · ${projectCount} 个项目`}
          >
            <span className="font-semibold">匿名 Owner</span>
            <span className="text-muted-foreground"> · OWNER · {projectCount} 个项目</span>
          </div>
        )}
        <Link
          to="/settings"
          aria-label="设置"
          title="设置"
          aria-current={onSettings ? "page" : undefined}
          data-active={onSettings ? "true" : undefined}
          className={cn(
            "ux-press flex size-7 shrink-0 items-center justify-center rounded-lg outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
            !collapsed && "ml-auto",
            onSettings
              ? "bg-[var(--selected-bg)] text-foreground"
              : "text-[var(--sidebar-muted)] hover:bg-[rgba(42,35,32,0.06)] hover:text-foreground",
          )}
        >
          <SettingsIcon className="size-4" aria-hidden="true" />
        </Link>
      </div>
    </aside>
  );
}
