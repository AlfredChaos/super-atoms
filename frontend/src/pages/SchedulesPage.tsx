import { useState } from "react";
import { ClockIcon, PencilIcon, PlayIcon, PlusIcon, Trash2Icon } from "lucide-react";

import { ScheduleForm } from "@/components/config/ScheduleForm";
import { ErrorBanner, InfoBanner, SuccessBanner } from "@/components/config/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  useDeleteSchedule,
  usePatchSchedule,
  useRunScheduleNow,
  useSchedules,
} from "@/lib/config-queries";
import { describeError } from "@/lib/error-text";
import { formatDateTime } from "@/lib/format";
import { useProjects, useSession } from "@/lib/queries";
import type { Schedule } from "@/lib/types";

const SELECT_CLASS =
  "h-8 rounded-lg border border-input bg-background px-2.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

/** `/schedules`: project schedules CRUD, cron preview, run-now and enable toggle. */
export default function SchedulesPage() {
  const session = useSession();
  const projectsQuery = useProjects();
  const sessionProjectId = session.data?.default_project_id;
  const projects = projectsQuery.data ?? [];
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const activeProjectId = selectedProjectId ?? sessionProjectId ?? projects[0]?.id;

  const schedulesQuery = useSchedules(activeProjectId);
  const schedules = schedulesQuery.data ?? [];

  const patchSchedule = usePatchSchedule(activeProjectId);
  const deleteSchedule = useDeleteSchedule(activeProjectId);
  const runNow = useRunScheduleNow(activeProjectId);

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Schedule | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [rowError, setRowError] = useState<{ scheduleId: string; error: unknown } | null>(null);
  const [busy, setBusy] = useState<{ scheduleId: string; action: "toggle" | "run" | "delete" } | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const activeProject = projects.find((project) => project.id === activeProjectId);

  function openCreate() {
    setEditing(null);
    setFormOpen(true);
    setRowError(null);
    setNotice(null);
  }

  function openEdit(schedule: Schedule) {
    setEditing(schedule);
    setFormOpen(true);
    setRowError(null);
    setNotice(null);
  }

  function handleSaved(schedule: Schedule, created: boolean) {
    setFormOpen(false);
    setEditing(null);
    setRowError(null);
    setNotice(
      created
        ? `已创建定时任务「${schedule.name}」${
            schedule.next_run_at ? `，下次运行 ${formatDateTime(schedule.next_run_at)}` : "（当前停用）"
          }。`
        : `已更新定时任务「${schedule.name}」${
            schedule.enabled && schedule.next_run_at
              ? `，下次运行 ${formatDateTime(schedule.next_run_at)}`
              : "（当前停用）"
          }。`,
    );
  }

  async function handleToggle(schedule: Schedule) {
    if (busy) return;
    setRowError(null);
    setNotice(null);
    setBusy({ scheduleId: schedule.id, action: "toggle" });
    try {
      const updated = await patchSchedule.mutateAsync({
        scheduleId: schedule.id,
        body: { enabled: !schedule.enabled },
      });
      setNotice(`已${updated.enabled ? "启用" : "停用"}定时任务「${updated.name}」。`);
    } catch (cause) {
      setRowError({ scheduleId: schedule.id, error: cause });
    } finally {
      setBusy(null);
    }
  }

  async function handleRunNow(schedule: Schedule) {
    if (busy) return;
    setRowError(null);
    setNotice(null);
    setBusy({ scheduleId: schedule.id, action: "run" });
    try {
      const result = await runNow.mutateAsync(schedule.id);
      setNotice(
        `已触发「${schedule.name}」：写入收件箱（event ${result.event_id}），默认由 Milo 接手处理。`,
      );
    } catch (cause) {
      setRowError({ scheduleId: schedule.id, error: cause });
    } finally {
      setBusy(null);
    }
  }

  async function handleDelete(schedule: Schedule) {
    if (busy) return;
    setRowError(null);
    setNotice(null);
    setBusy({ scheduleId: schedule.id, action: "delete" });
    try {
      await deleteSchedule.mutateAsync(schedule.id);
      setConfirmDeleteId(null);
      if (editing?.id === schedule.id) {
        setEditing(null);
        setFormOpen(false);
      }
      setNotice(`已删除定时任务「${schedule.name}」。`);
    } catch (cause) {
      setRowError({ scheduleId: schedule.id, error: cause });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div data-testid="schedules-page" className="scrollbar-thin h-full w-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1120px] px-4 py-5 sm:px-6 sm:py-8">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">定时</h1>
            <p className="mt-1 text-sm text-body">
              触发 / 下次运行 / 最近运行 / 启用 · {activeProject ? activeProject.name : "当前项目"}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {projects.length > 1 && (
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                项目
                <select
                  aria-label="选择项目"
                  className={SELECT_CLASS}
                  value={activeProjectId ?? ""}
                  onChange={(event) => {
                    setSelectedProjectId(event.target.value);
                    setFormOpen(false);
                    setEditing(null);
                    setConfirmDeleteId(null);
                    setRowError(null);
                    setNotice(null);
                  }}
                >
                  {projects.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name || project.key || project.id}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <Button
              type="button"
              size="sm"
              data-testid="new-schedule"
              disabled={!activeProjectId}
              onClick={openCreate}
            >
              <PlusIcon className="size-3.5" aria-hidden="true" />
              新建定时
            </Button>
          </div>
        </div>

        <InfoBanner className="mb-4" testId="milo-default-note">
          <strong>默认由 Milo 执行：</strong>定时任务没有执行者字段；到期（或手动 run-now）只写入收件箱事件，
          Milo 会接手判断并调度 Nova / Pip / Scout。时间由服务端按 cron + IANA 时区计算，停用时不计算下次运行。
        </InfoBanner>

        {notice && <SuccessBanner className="mb-4" message={notice} testId="schedules-success" />}

        {formOpen && activeProjectId && (
          <div className="mb-4">
            <ScheduleForm
              key={editing?.id ?? "new"}
              projectId={activeProjectId}
              schedule={editing}
              onCancel={() => {
                setFormOpen(false);
                setEditing(null);
              }}
              onSaved={handleSaved}
            />
          </div>
        )}

        {!activeProjectId ? (
          <ErrorState title="无法确定默认项目" message="会话中缺少 default_project_id，请刷新页面重新建立会话。" />
        ) : schedulesQuery.isLoading ? (
          <LoadingState label="正在加载定时任务…" />
        ) : schedulesQuery.error ? (
          <ErrorState
            title="无法加载定时任务"
            message={describeError(schedulesQuery.error)}
            onRetry={() => void schedulesQuery.refetch()}
          />
        ) : schedules.length === 0 ? (
          <EmptyState
            icon={<ClockIcon className="size-4" />}
            title="还没有定时任务"
            description="新建一个定时任务，按 cron + 时区到期写入收件箱，由 Milo 接手执行。"
            action={
              <Button type="button" size="sm" data-testid="empty-new-schedule" onClick={openCreate}>
                <PlusIcon className="size-3.5" aria-hidden="true" />
                新建定时
              </Button>
            }
          />
        ) : (
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            <div className="hidden grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_72px_minmax(0,230px)] gap-3 border-b border-border bg-background/60 px-4 py-2.5 text-[11px] text-muted-foreground md:grid">
              <span>名称</span>
              <span>触发</span>
              <span>下次运行</span>
              <span>最近运行</span>
              <span>启用</span>
              <span className="text-right">操作</span>
            </div>
            <ul className="divide-y divide-border">
              {schedules.map((schedule) => {
                const rowBusy = busy?.scheduleId === schedule.id ? busy.action : null;
                const error = rowError?.scheduleId === schedule.id ? rowError.error : null;
                const confirming = confirmDeleteId === schedule.id;
                return (
                  <li key={schedule.id} data-testid={`schedule-row-${schedule.id}`} className="px-4 py-3">
                    <div className="grid gap-3 md:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_72px_minmax(0,230px)] md:items-center">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-sm font-medium text-foreground">{schedule.name}</span>
                          {!schedule.enabled && <Badge variant="outline">已停用</Badge>}
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-muted-foreground" title={schedule.instruction}>
                          {schedule.instruction}
                        </p>
                      </div>

                      <div className="min-w-0 space-y-1">
                        <span className="block text-[10px] text-muted-foreground md:hidden">触发</span>
                        <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[11px] text-foreground">
                          {schedule.cron}
                        </code>
                        <span className="block text-[11px] text-muted-foreground">{schedule.timezone}</span>
                      </div>

                      <div className="min-w-0 text-xs">
                        <span className="block text-[10px] text-muted-foreground md:hidden">下次运行</span>
                        {schedule.enabled ? (
                          <span data-testid={`schedule-next-${schedule.id}`} className="tabular-nums">
                            {formatDateTime(schedule.next_run_at)}
                          </span>
                        ) : (
                          <span className="text-muted-foreground">已停用</span>
                        )}
                      </div>

                      <div className="min-w-0 text-xs">
                        <span className="block text-[10px] text-muted-foreground md:hidden">最近运行</span>
                        <span className="tabular-nums text-body">
                          {schedule.last_run_at ? formatDateTime(schedule.last_run_at) : "—"}
                        </span>
                      </div>

                      <label className="flex items-center gap-2 text-xs text-body">
                        <input
                          type="checkbox"
                          className="size-4 accent-primary"
                          aria-label={`启用 ${schedule.name}`}
                          checked={schedule.enabled}
                          disabled={Boolean(rowBusy) || patchSchedule.isPending}
                          onChange={() => void handleToggle(schedule)}
                        />
                        <span className="md:hidden">启用</span>
                      </label>

                      <div className="flex flex-wrap items-center gap-1.5 md:justify-end">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          data-testid={`run-now-${schedule.id}`}
                          disabled={Boolean(rowBusy)}
                          onClick={() => void handleRunNow(schedule)}
                        >
                          {rowBusy === "run" ? (
                            <Spinner className="size-3" />
                          ) : (
                            <PlayIcon className="size-3" aria-hidden="true" />
                          )}
                          {rowBusy === "run" ? "触发中…" : "立即运行"}
                        </Button>
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          disabled={Boolean(rowBusy)}
                          onClick={() => openEdit(schedule)}
                        >
                          <PencilIcon className="size-3" aria-hidden="true" />
                          编辑
                        </Button>
                        {confirming ? (
                          <>
                            <Button
                              type="button"
                              size="xs"
                              variant="destructive"
                              data-testid={`confirm-delete-${schedule.id}`}
                              disabled={Boolean(rowBusy)}
                              onClick={() => void handleDelete(schedule)}
                            >
                              {rowBusy === "delete" ? <Spinner className="size-3" /> : null}
                              {rowBusy === "delete" ? "删除中…" : "确认删除"}
                            </Button>
                            <Button
                              type="button"
                              size="xs"
                              variant="ghost"
                              disabled={Boolean(rowBusy)}
                              onClick={() => setConfirmDeleteId(null)}
                            >
                              取消
                            </Button>
                          </>
                        ) : (
                          <Button
                            type="button"
                            size="xs"
                            variant="ghost"
                            data-testid={`delete-schedule-${schedule.id}`}
                            disabled={Boolean(rowBusy)}
                            onClick={() => setConfirmDeleteId(schedule.id)}
                          >
                            <Trash2Icon className="size-3" aria-hidden="true" />
                            删除
                          </Button>
                        )}
                      </div>
                    </div>

                    {confirming && (
                      <p className="mt-2 text-[11px] text-muted-foreground">
                        删除后不再产生新事件；历史收件箱/工单保留。点击「确认删除」完成删除。
                      </p>
                    )}
                    {error != null && (
                      <ErrorBanner
                        className="mt-2"
                        error={error}
                        title="操作失败"
                        testId={`schedule-row-error-${schedule.id}`}
                      />
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
