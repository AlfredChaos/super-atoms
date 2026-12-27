import {
  AtomIcon,
  BotIcon,
  ChevronRightIcon,
  ClockIcon,
  FlaskConicalIcon,
  FolderKanbanIcon,
  HomeIcon,
  PlugIcon,
  PlusIcon,
  SettingsIcon,
  SparklesIcon,
} from "lucide-react";
import { Link, NavLink } from "react-router-dom";
import { cn } from "cn";

const PRIMARY_NAV = [
  { to: "/", label: "首页", icon: HomeIcon, end: true },
  { to: "/projects", label: "项目", icon: FolderKanbanIcon, end: false },
  { to: "/schedules", label: "定时", icon: ClockIcon, end: false },
  { to: "/agents", label: "智能体", icon: BotIcon, end: false },
  { to: "/skills", label: "技能", icon: SparklesIcon, end: false },
] as const;

const SECONDARY_NAV = [
  { to: "/eval", label: "评测", icon: FlaskConicalIcon },
  { to: "/connectors", label: "连接器", icon: PlugIcon },
] as const;

// Static placeholders for the S0 shell (S1-07 replaces with GET /api/projects).
const PROJECT_PLACEHOLDERS = [
  { id: "demo", name: "山野咖啡 · 品牌官网", conversations: 3 },
  { id: "spring-bakery", name: "春山烘焙 · 新品页", conversations: 1 },
  { id: "weekend-market", name: "周末市集 · 报名页", conversations: 1 },
] as const;

function navLinkClass({ isActive }: { isActive: boolean }): string {
  return cn(
    "flex items-center gap-2.5 rounded-full px-3 py-1.5 text-[13px] transition-colors",
    isActive
      ? "bg-secondary font-medium text-foreground"
      : "text-body hover:bg-muted hover:text-foreground",
  );
}

export function GlobalNav() {
  return (
    <aside
      aria-label="全局导航"
      className="flex h-full w-[220px] shrink-0 flex-col border-r border-border bg-background"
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
              {item.to === "/projects" && (
                <span className="ml-auto size-1.5 rounded-full bg-primary" aria-hidden="true" />
              )}
            </NavLink>
          );
        })}
      </nav>

      <div className="mx-4 my-3 border-t border-border" />

      <div className="flex min-h-0 flex-1 flex-col px-2">
        <div className="flex items-center justify-between px-2 pb-1 text-[11px] text-muted-foreground">
          <span>项目 3</span>
          <span
            aria-hidden="true"
            className="flex size-5 items-center justify-center rounded-md text-muted-foreground"
          >
            <PlusIcon className="size-3.5" />
          </span>
        </div>
        <div className="flex flex-col gap-0.5 overflow-y-auto">
          {PROJECT_PLACEHOLDERS.map((project, index) => (
            <Link
              key={project.id}
              to={`/projects/${project.id}`}
              className={cn(
                "group flex items-start gap-2 rounded-lg px-2 py-2 text-[13px] transition-colors hover:bg-muted",
                index === 0 && "bg-secondary/70",
              )}
            >
              <ChevronRightIcon
                className="mt-0.5 size-3.5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
                aria-hidden="true"
              />
              <span className="min-w-0">
                <span className="block truncate font-medium text-foreground">{project.name}</span>
                <span className="block text-[11px] text-muted-foreground">
                  {project.conversations} 个对话 · 占位
                </span>
              </span>
            </Link>
          ))}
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
          <div className="truncate text-[11px] text-muted-foreground">占位 · 未连接后端</div>
        </div>
        <SettingsIcon className="size-4 text-muted-foreground" aria-hidden="true" />
      </div>
    </aside>
  );
}
