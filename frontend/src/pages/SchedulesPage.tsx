import { ClockIcon } from "lucide-react";

import { EmptyState } from "@/components/states";

const PLACEHOLDER_ROWS = [
  { name: "每日竞品简报", trigger: "每天 09:00", project: "山野咖啡 · 品牌官网", lastRun: "占位" },
  { name: "周五上线检查", trigger: "每周五 17:00", project: "未关联", lastRun: "占位" },
];

/** `/schedules` placeholder (Milo dispatches schedules; S1/W2-03). */
export default function SchedulesPage() {
  return (
    <div data-testid="schedules-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[900px] px-6 py-8">
        <div className="mb-5 flex items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">定时</h1>
            <p className="mt-1 text-sm text-body">默认由 Milo 执行 · 触发 / 关联项目 / 提示词 / 最近运行</p>
          </div>
          <span className="rounded-full bg-secondary px-3 py-1.5 text-xs font-medium text-muted-foreground">
            新建占位
          </span>
        </div>

        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <div className="grid grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1.2fr)_80px] gap-3 border-b border-border bg-background/60 px-4 py-2.5 text-[11px] text-muted-foreground">
            <span>名称</span>
            <span>触发</span>
            <span>关联项目</span>
            <span>最近运行</span>
          </div>
          <ul className="divide-y divide-border">
            {PLACEHOLDER_ROWS.map((row) => (
              <li key={row.name} className="grid grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1.2fr)_80px] items-center gap-3 px-4 py-3 text-xs">
                <span className="truncate font-medium text-foreground">{row.name}</span>
                <span className="truncate text-body">{row.trigger}</span>
                <span className="truncate text-body">{row.project}</span>
                <span className="text-muted-foreground">{row.lastRun}</span>
              </li>
            ))}
          </ul>
        </div>

        <EmptyState
          className="mt-4"
          icon={<ClockIcon className="size-4" />}
          title="定时调度尚未接入"
          description="schedules 表、cron 扫描与运行历史由 S1/W2-03 实现。"
        />
      </div>
    </div>
  );
}
