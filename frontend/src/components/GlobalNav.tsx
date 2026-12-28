import {
  AtomIcon,
  BotIcon,
  ChevronRightIcon,
  ClockIcon,
  FlaskConicalIcon,
  FolderKanbanIcon,
  HomeIcon,
  LayoutDashboardIcon,
  PlugIcon,
  PlusIcon,
  SettingsIcon,
  SparklesIcon,
} from "lucide-react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { cn } from "cn";

import { PROJECT_STATUS_LABELS } from "@/lib/format";
import { useProjects, useSession } from "@/lib/queries";

const PRIMARY_NAV = [
  { to: "/", label: "首页", icon: HomeIcon, end: true },
  { to: "/projects", label: "项目", icon: FolderKanbanIcon, end: false },
  { to: "/schedules", label: "定时", icon: ClockIcon, end: false },
  { to: "/agents", label: "智能体", icon: BotIcon, end: false },
  { to: "/skills", label: "技能", icon: SparklesIcon, end: false },
] as const;

const SECONDARY_NAV = [
  { to: "/console", label: "控制台", icon: LayoutDashboardIcon },
  { to: "/eval", label: "评测", icon: FlaskConicalIcon },
  { to: "/connectors", label: "连接器", icon: PlugIcon },
] as const;

function navLinkClass({ isActive }: { isActive: boolean }): string {
  return cn(
    "flex items-center gap-2.5 rounded-full px-3 py-1.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background",
    isActive
      ? "bg-secondary font-medium text-foreground"
      : "text-body hover:bg-muted hover:text-foreground",
  );
}

export function GlobalNav({ className }: { className?: string } = {}) {
  const location = useLocation();
  const projectsQuery = useProjects();
  const session = useSession().data;
  const projects = projectsQuery.data ?? [];

  return (
    <aside
      aria-label="全局导航"
      className={cn(
        "flex h-full shrink-0 flex-col border-r border-border bg-background",
        className ?? "w-[220px]",
      )}
    >
      <div className="flex h-12 items-center gap-2 px-4">
        <AtomIcon className="size-4 text-primary" aria-hidden="true" />
        <Link to="/" className="text-[15px] font-semibold tracking-tight text-foreground">
          Super Atoms
        </Link>
      </div>

      <nav className="flex flex-col gap-0.5 px-2 pt-2" aria-label="主导航">
        {PRIMARY_NAV.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink key={item.to} to={item.to} end={item.end} className={navLinkClass}>
              <Icon className="size-4 shrink-0" aria-hidden="true" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="mx-4 my-3 border-t border-border" />

      <div className="flex min-h-0 flex-1 flex-col px-2">
        <div className="flex items-center justify-between px-2 pb-1 text-[11px] text-muted-foreground">
          <span>项目 {projects.length > 0 ? projects.length : session?.project_count ?? ""}</span>
          <Link
            to="/projects?new=1"
            aria-label="新建项目"
            title="新建项目"
            className="flex size-5 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <PlusIcon className="size-3.5" aria-hidden="true" />
          </Link>
        </div>
        <div
          className="scrollbar-thin flex flex-col gap-0.5 overflow-y-auto"
          data-testid="nav-project-list"
        >
          {projectsQuery.isLoading && (
            <span className="px-2 py-2 text-[11px] text-muted-foreground">正在加载项目…</span>
          )}
          {projectsQuery.error && (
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
          )}
          {!projectsQuery.isLoading &&
            !projectsQuery.error &&
            projects.map((project) => {
              const active =
                location.pathname === `/projects/${project.id}` ||
                location.pathname.startsWith(`/projects/${project.id}/`);
              return (
                <Link
                  key={project.id}
                  to={`/projects/${project.id}`}
                  aria-current={active ? "page" : undefined}
                  data-project-id={project.id}
                  className={cn(
                    "group flex items-start gap-2 rounded-lg px-2 py-2 text-[13px] outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
                    active && "bg-secondary font-medium",
                  )}
                >
                  <ChevronRightIcon
                    className="mt-0.5 size-3.5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-foreground">
                      {project.name || "未命名项目"}
                      {project.is_default && (
                        <span className="ml-1 rounded bg-background px-1 py-0.5 text-[9px] font-normal text-muted-foreground">
                          默认
                        </span>
                      )}
                    </span>
                    <span className="block truncate text-[11px] text-muted-foreground">
                      {project.key ?? "—"} · {PROJECT_STATUS_LABELS[project.status] ?? project.status}
                    </span>
                  </span>
                </Link>
              );
            })}
        </div>

        <div className="mt-4 border-t border-border pt-2">
          <div className="px-2 pb-1 text-[11px] text-muted-foreground">工作区</div>
          {SECONDARY_NAV.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink key={item.to} to={item.to} className={navLinkClass}>
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </div>
      </div>

      <div className="flex items-center gap-2 border-t border-border px-4 py-3">
        <div className="flex size-7 items-center justify-center rounded-full bg-secondary text-xs font-medium text-foreground">
          访
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-medium text-foreground">匿名 Owner</div>
          <div className="truncate text-[11px] text-muted-foreground">
            {session?.default_project_id ? "本机 Cookie 会话" : "本机匿名会话"}
          </div>
        </div>
        <SettingsIcon className="size-4 text-muted-foreground" aria-hidden="true" />
      </div>
    </aside>
  );
}
