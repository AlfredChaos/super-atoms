import { useState, type SubmitEvent } from "react";
import { CalendarClockIcon, SaveIcon } from "lucide-react";

import { ConfigCard, ErrorBanner } from "@/components/config/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import {
  useCreateSchedule,
  usePatchSchedule,
  usePreviewSchedule,
} from "@/lib/config-queries";
import { formatDateTime } from "@/lib/format";
import type { Schedule } from "@/lib/types";

const DEFAULT_CRON = "0 9 * * *";
const DEFAULT_TIMEZONE = "Asia/Shanghai";
const TIMEZONE_SUGGESTIONS = [
  "Asia/Shanghai",
  "UTC",
  "Asia/Tokyo",
  "Europe/London",
  "America/New_York",
  "America/Los_Angeles",
];

interface ScheduleFormProps {
  projectId: string;
  schedule: Schedule | null;
  onCancel: () => void;
  onSaved: (schedule: Schedule, created: boolean) => void;
}

/** Create/edit form with cron + timezone preview of the next 5 runs. */
export function ScheduleForm({ projectId, schedule, onCancel, onSaved }: ScheduleFormProps) {
  const editing = schedule !== null;
  const [name, setName] = useState(schedule?.name ?? "");
  const [cron, setCron] = useState(schedule?.cron ?? DEFAULT_CRON);
  const [timezone, setTimezone] = useState(schedule?.timezone ?? DEFAULT_TIMEZONE);
  const [instruction, setInstruction] = useState(schedule?.instruction ?? "");
  const [enabled, setEnabled] = useState(schedule?.enabled ?? true);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<unknown>(null);
  const [previewRuns, setPreviewRuns] = useState<string[] | null>(null);
  const [previewError, setPreviewError] = useState<unknown>(null);

  const createSchedule = useCreateSchedule(projectId);
  const patchSchedule = usePatchSchedule(projectId);
  const preview = usePreviewSchedule();
  const submitting = createSchedule.isPending || patchSchedule.isPending;

  function validateFields(): boolean {
    const next: Record<string, string> = {};
    if (!name.trim()) next.name = "请填写任务名称（1–120 字符）。";
    else if (name.trim().length > 120) next.name = "任务名称不能超过 120 个字符。";
    if (!cron.trim()) next.cron = "请填写 cron 表达式（5 段：分 时 日 月 周）。";
    else if (cron.trim().split(/\s+/).length !== 5) next.cron = "cron 需要恰好 5 段（分 时 日 月 周），例如 30 8 * * *。";
    if (!timezone.trim()) next.timezone = "请填写 IANA 时区名，例如 Asia/Shanghai。";
    if (!instruction.trim()) next.instruction = "请填写提示词，到期后由 Milo 接手执行。";
    else if (instruction.trim().length > 4000) next.instruction = "提示词不能超过 4000 个字符。";
    setFieldErrors(next);
    return Object.keys(next).length === 0;
  }

  async function handlePreview() {
    setPreviewError(null);
    setPreviewRuns(null);
    if (!cron.trim() || cron.trim().split(/\s+/).length !== 5) {
      setPreviewError(new Error("cron 需要恰好 5 段（分 时 日 月 周），例如 30 8 * * *。"));
      return;
    }
    if (!timezone.trim()) {
      setPreviewError(new Error("请填写 IANA 时区名，例如 Asia/Shanghai。"));
      return;
    }
    try {
      const result = await preview.mutateAsync({
        cron: cron.trim(),
        timezone: timezone.trim(),
        count: 5,
      });
      setPreviewRuns(result.next_runs);
    } catch (cause) {
      setPreviewError(cause);
    }
  }

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    if (submitting) return;
    if (!validateFields()) return;
    const body = {
      name: name.trim(),
      cron: cron.trim(),
      timezone: timezone.trim(),
      instruction: instruction.trim(),
      enabled,
    };
    try {
      if (schedule) {
        const updated = await patchSchedule.mutateAsync({ scheduleId: schedule.id, body });
        onSaved(updated, false);
      } else {
        const created = await createSchedule.mutateAsync(body);
        onSaved(created, true);
      }
    } catch (cause) {
      setFormError(cause);
    }
  }

  return (
    <ConfigCard
      title={editing ? `编辑定时任务：${schedule.name}` : "新建定时任务"}
      description="到期后写入收件箱事件，默认由 Milo 接手执行；没有执行者/agent 字段。使用标准 5 段 cron 与 IANA 时区。"
      testId="schedule-form"
      actions={
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={submitting}>
          取消
        </Button>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-3" noValidate>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor="schedule-name" className="block text-xs font-medium text-foreground">
              名称
            </label>
            <Input
              id="schedule-name"
              aria-label="定时任务名称"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：每天 08:30 上线巡检"
              aria-invalid={Boolean(fieldErrors.name)}
              maxLength={120}
            />
            {fieldErrors.name && <p role="alert" className="text-[11px] text-destructive">{fieldErrors.name}</p>}
          </div>

          <div className="space-y-1">
            <label htmlFor="schedule-timezone" className="block text-xs font-medium text-foreground">
              时区（IANA）
            </label>
            <Input
              id="schedule-timezone"
              aria-label="定时任务时区"
              list="schedule-timezone-options"
              value={timezone}
              onChange={(event) => {
                setTimezone(event.target.value);
                setPreviewRuns(null);
              }}
              placeholder="Asia/Shanghai"
              aria-invalid={Boolean(fieldErrors.timezone)}
            />
            <datalist id="schedule-timezone-options">
              {TIMEZONE_SUGGESTIONS.map((zone) => (
                <option key={zone} value={zone} />
              ))}
            </datalist>
            {fieldErrors.timezone && (
              <p role="alert" className="text-[11px] text-destructive">{fieldErrors.timezone}</p>
            )}
          </div>
        </div>

        <div className="space-y-1">
          <label htmlFor="schedule-cron" className="block text-xs font-medium text-foreground">
            cron（分 时 日 月 周，5 段）
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              id="schedule-cron"
              aria-label="cron 表达式"
              className="min-w-[200px] flex-1 font-mono"
              value={cron}
              onChange={(event) => {
                setCron(event.target.value);
                setPreviewRuns(null);
              }}
              placeholder="30 8 * * *"
              aria-invalid={Boolean(fieldErrors.cron)}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              data-testid="preview-schedule"
              disabled={preview.isPending}
              onClick={() => void handlePreview()}
            >
              {preview.isPending ? <Spinner className="size-3.5" /> : <CalendarClockIcon className="size-3.5" aria-hidden="true" />}
              {preview.isPending ? "计算中…" : "预览下次 5 次"}
            </Button>
          </div>
          {fieldErrors.cron && <p role="alert" className="text-[11px] text-destructive">{fieldErrors.cron}</p>}
          <p className="text-[11px] text-muted-foreground">
            示例：<code>30 8 * * *</code> 表示每天 08:30；时区决定本地时间到 UTC 的换算。
          </p>
        </div>

        {previewError != null && (
          <ErrorBanner error={previewError} title="无法预览下次运行" testId="schedule-preview-error" />
        )}
        {previewRuns && (
          <div
            data-testid="schedule-preview"
            className="rounded-lg border border-border bg-background/60 p-3 text-xs"
          >
            <p className="mb-1.5 font-medium text-foreground">
              下次运行时间（服务端按 cron + {timezone.trim()} 计算，下方按浏览器本地时区显示）
            </p>
            <ol className="space-y-1">
              {previewRuns.map((run, index) => (
                <li key={`${run}-${index}`} className="flex items-center gap-2">
                  <span className="w-4 text-right font-mono text-[10px] text-muted-foreground">{index + 1}.</span>
                  <time dateTime={run} className="font-mono text-[11px] text-foreground">
                    {formatDateTime(run)}
                  </time>
                  <span className="font-mono text-[10px] text-muted-foreground">{run}</span>
                </li>
              ))}
            </ol>
          </div>
        )}

        <div className="space-y-1">
          <label htmlFor="schedule-instruction" className="block text-xs font-medium text-foreground">
            提示词（instruction）
          </label>
          <Textarea
            id="schedule-instruction"
            aria-label="定时任务提示词"
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            rows={3}
            placeholder="例如：检查昨天上线的站点是否有问题，汇总给 owner"
            aria-invalid={Boolean(fieldErrors.instruction)}
          />
          <div className="flex items-center justify-between gap-2">
            {fieldErrors.instruction ? (
              <p role="alert" className="text-[11px] text-destructive">{fieldErrors.instruction}</p>
            ) : (
              <span />
            )}
            <span className={instruction.length > 4000 ? "text-[11px] text-destructive" : "text-[11px] text-muted-foreground"}>
              {instruction.length} / 4000
            </span>
          </div>
        </div>

        <label className="flex items-center gap-2 text-xs text-foreground">
          <input
            type="checkbox"
            className="size-4 accent-primary"
            aria-label="启用定时任务"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          启用（停用后不计算下次运行时间，run-now 会返回 409 schedule_disabled）
        </label>

        {formError != null && (
          <ErrorBanner error={formError} title={editing ? "保存失败" : "创建失败"} testId="schedule-form-error" />
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button type="submit" size="sm" data-testid="submit-schedule-form" disabled={submitting}>
            {submitting ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {submitting ? "保存中…" : editing ? "保存修改" : "创建定时任务"}
          </Button>
          <span className="text-[11px] text-muted-foreground">
            {editing ? "保存后重算下次运行时间并写 schedule.updated 事件。" : "创建成功后立即出现在列表中并写 schedule.created 事件。"}
          </span>
        </div>
      </form>
    </ConfigCard>
  );
}

