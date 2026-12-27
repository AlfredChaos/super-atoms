import { Link } from "react-router-dom";
import { ArrowRightIcon, FolderKanbanIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";

const PLACEHOLDER_PROJECTS = [
  {
    id: "demo",
    name: "山野咖啡 · 品牌官网",
    status: "进行中",
    priority: "P1",
    owner: "Milo",
    updated: "12 分钟前",
    issues: "2 / 8",
  },
  {
    id: "spring-bakery",
    name: "春山烘焙 · 新品页",
    status: "待确认",
    priority: "P2",
    owner: "Nova",
    updated: "1 小时前",
    issues: "1 / 4",
  },
  {
    id: "weekend-market",
    name: "周末市集 · 报名页",
    status: "已完成",
    priority: "P3",
    owner: "Pip",
    updated: "昨天",
    issues: "4 / 4",
  },
];

/** `/projects` placeholder list (GET /api/projects arrives in S1-05/S1-07). */
export default function ProjectsPage() {
  return (
    <div data-testid="projects-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[980px] px-6 py-8">
        <div className="mb-5">
          <h1 className="text-xl font-semibold tracking-tight">项目</h1>
          <p className="mt-1 text-sm text-body">项目列表占位 · 状态 / 优先级 / 负责人 / Issue 进度</p>
        </div>

        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <div className="hidden grid-cols-[minmax(0,2.2fr)_90px_70px_80px_100px_90px_32px] items-center gap-3 border-b border-border bg-background/60 px-4 py-2.5 text-[11px] text-muted-foreground md:grid">
            <span>项目</span>
            <span>状态</span>
            <span>优先级</span>
            <span>负责人</span>
            <span>时间</span>
            <span>Issues</span>
            <span />
          </div>
          <ul className="divide-y divide-border">
            {PLACEHOLDER_PROJECTS.map((project) => (
              <li key={project.id}>
                <Link
                  to={`/projects/${project.id}`}
                  className="grid grid-cols-1 items-center gap-2 px-4 py-3 transition-colors hover:bg-muted/60 md:grid-cols-[minmax(0,2.2fr)_90px_70px_80px_100px_90px_32px] md:gap-3"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-secondary text-muted-foreground">
                      <FolderKanbanIcon className="size-4" aria-hidden="true" />
                    </span>
                    <span className="truncate text-sm font-medium text-foreground">{project.name}</span>
                  </div>
                  <span>
                    <Badge variant="secondary">{project.status}</Badge>
                  </span>
                  <span className="text-xs text-body">{project.priority}</span>
                  <span className="text-xs text-body">{project.owner}</span>
                  <span className="text-xs text-muted-foreground">{project.updated}</span>
                  <span className="text-xs text-body">{project.issues}</span>
                  <ArrowRightIcon className="hidden size-3.5 text-muted-foreground md:block" aria-hidden="true" />
                </Link>
              </li>
            ))}
          </ul>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">
          以上为静态占位数据，不来自后端；点击项目进入三栏工作区占位。
        </p>
      </div>
    </div>
  );
}
