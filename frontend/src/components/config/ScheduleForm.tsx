import { useState, type SubmitEvent } from "react";
import { CalendarClockIcon, SaveIcon } from "lucide-react";

import { ConfigCard, ErrorBanner } from "@/components/config/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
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

type Frequency = "daily" | "weekly" | "monthly" | "custom";

const FREQUENCY_OPTIONS: Array<{ value: Frequency; label: string }> = [
  { value: "daily", label: "每天" },
  { value: "weekly", label: "每周" },
  { value: "monthly", label: "每月" },
  { value: "custom", label: "自定义" },
];

const WEEKDAY_OPTIONS = [
  { value: "1", label: "周一" },
  { value: "2", label: "周二" },
  { value: "3", label: "周三" },
  { value: "4", label: "周四" },
  { value: "5", label: "周五" },
  { value: "6", label: "周六" },
  { value: "0", label: "周日" },
];

interface ParsedCron {
  frequency: Frequency;
  time: string;
  weekday: string;
  dayOfMonth: string;
}

function parseCron(cron: string): ParsedCron {
  const parts = cron.trim().split(/\s+/);
  const fallback: ParsedCron = {
    frequency: "custom",
    time: "09:00",
    weekday: "1",
    dayOfMonth: "1",
  };
  if (parts.length !== 5) return fallback;
  const [minute, hour, dom, month, dow] = parts;
  const numericTime =
    /^\d+$/.test(minute) &&
    /^\d+$/.test(hour) &&
    Number(minute) >= 0 &&
    Number(minute) < 60 &&
    Number(hour) >= 0 &&
    Number(hour) < 24;
  if (!numericTime) return fallback;
  const time = `${String(Number(hour)).padStart(2, "0")}:${String(Number(minute)).padStart(2, "0")}`;
  if (dom === "*" && month === "*" && dow === "*") {
    return { frequency: "daily", time, weekday: "1", dayOfMonth: "1" };
  }
  if (dom === "*" && month === "*" && /^[0-6]$/.test(dow)) {
    return { frequency: "weekly", time, weekday: dow, dayOfMonth: "1" };
  }
  if (/^\d+$/.test(dom) && Number(dom) >= 1 && Number(dom) <= 31 && month === "*" && dow === "*") {
    return { frequency: "monthly", time, weekday: "1", dayOfMonth: String(Number(dom)) };
  }
  return { ...fallback, time };
}

function buildCron(
  frequency: Exclude<Frequency, "custom">,
  time: string,
  weekday: string,
  dayOfMonth: string,
): string {
  const [hourText = "", minuteText = ""] = time.split(":");
  const hour = Number(hourText);
  const minute = Number(minuteText);
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return DEFAULT_CRON;
  if (frequency === "weekly") return `${minute} ${hour} * * ${weekday}`;
  if (frequency === "monthly") return `${minute} ${hour} ${dayOfMonth} * *`;
  return `${minute} ${hour} * * *`;
}

interface ScheduleFormProps {
  projectId: string;
  schedule: Schedule | null;
  onCancel: () => void;
  onSaved: (schedule: Schedule, created: boolean) => void;
}

/** Create/edit form: name / frequency / time / instruction, with cron + timezone under 高级. */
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
  const parsed = parseCron(cron);

  function updateCron(next: string) {
    setCron(next);
    setPreviewRuns(null);
  }

  function selectFrequency(next: Frequency) {
    if (next === "custom") return;
    updateCron(buildCron(next, parsed.time, parsed.weekday, parsed.dayOfMonth));
  }

  function selectTime(nextTime: string) {
    if (!nextTime) return;
    const frequency = parsed.frequency === "custom" ? "daily" : parsed.frequency;
    updateCron(buildCron(frequency, nextTime, parsed.weekday, parsed.dayOfMonth));
  }

  function selectWeekday(nextWeekday: string) {
    updateCron(buildCron("weekly", parsed.time, nextWeekday, parsed.dayOfMonth));
  }

  function selectDayOfMonth(value: string) {
    const day = Math.max(1, Math.min(31, Number(value) || 1));
    updateCron(buildCron("monthly", parsed.time, parsed.weekday, String(day)));
  }

  function validateFields(): boolean {
    const next: Record<string, string> = {};
    if (!name.trim()) next.name = "请填写任务名称（1–120 字符）。";
    else if (name.trim().length > 120) next.name = "任务名称不能超过 120 个字符。";
    if (!cron.trim()) next.cron = "请填写执行时间（每天 / 每周 / 每月，或在高级中填写 cron）。";
    else if (cron.trim().split(/\s+/).length !== 5)
      next.cron = "cron 需要恰好 5 段（分 时 日 月 周），例如 30 8 * * *。";
    if (!timezone.trim()) next.timezone = "请填写时区，例如 Asia/Shanghai。";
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
      setPreviewError(new Error("请填写时区，例如 Asia/Shanghai。"));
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
      testId="schedule-form"
      actions={
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={submitting}>
          取消
        </Button>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-3" noValidate>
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
          {fieldErrors.name && (
            <p role="alert" className="text-[11px] text-destructive">
              {fieldErrors.name}
            </p>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor="schedule-frequency" className="block text-xs font-medium text-foreground">
              频率
            </label>
            <Select
              id="schedule-frequency"
              aria-label="执行频率"
              value={parsed.frequency}
              onChange={(value) => selectFrequency(value as Frequency)}
            >
              {FREQUENCY_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>

          {parsed.frequency === "custom" ? (
            <p className="self-end pb-2 text-[11px] text-muted-foreground">
              自定义频率请在下方「高级」中填写 cron。
            </p>
          ) : (
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-[120px] flex-1 space-y-1">
                <label htmlFor="schedule-time" className="block text-xs font-medium text-foreground">
                  时间
                </label>
                <Input
                  id="schedule-time"
                  type="time"
                  aria-label="执行时间"
                  value={parsed.time}
                  onChange={(event) => selectTime(event.target.value)}
                />
              </div>
              {parsed.frequency === "weekly" && (
                <div className="min-w-[96px] space-y-1">
                  <label htmlFor="schedule-weekday" className="block text-xs font-medium text-foreground">
                    星期
                  </label>
                  <Select
                    id="schedule-weekday"
                    aria-label="每周几"
                    className="w-auto"
                    value={parsed.weekday}
                    onChange={selectWeekday}
                  >
                    {WEEKDAY_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </Select>
                </div>
              )}
              {parsed.frequency === "monthly" && (
                <div className="min-w-[96px] space-y-1">
                  <label htmlFor="schedule-day" className="block text-xs font-medium text-foreground">
                    日期
                  </label>
                  <Select
                    id="schedule-day"
                    aria-label="每月几号"
                    className="w-auto"
                    value={parsed.dayOfMonth}
                    onChange={selectDayOfMonth}
                  >
                    {Array.from({ length: 31 }, (_, index) => String(index + 1)).map((day) => (
                      <option key={day} value={day}>
                        {day} 号
                      </option>
                    ))}
                  </Select>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="space-y-1">
          <label htmlFor="schedule-instruction" className="block text-xs font-medium text-foreground">
            提示词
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
              <p role="alert" className="text-[11px] text-destructive">
                {fieldErrors.instruction}
              </p>
            ) : (
              <span />
            )}
            <span
              className={
                instruction.length > 4000
                  ? "text-[11px] text-destructive"
                  : "text-[11px] text-muted-foreground"
              }
            >
              {instruction.length} / 4000
            </span>
          </div>
        </div>

        <details
          data-testid="schedule-advanced"
          className="rounded-lg border border-border bg-background/60 px-3 py-2"
        >
          <summary className="cursor-pointer select-none text-xs font-medium text-foreground">
            高级（cron / 时区）
          </summary>
          <div className="mt-3 space-y-3">
            <div className="space-y-1">
              <label htmlFor="schedule-cron" className="block text-xs font-medium text-foreground">
                cron
              </label>
              <Input
                id="schedule-cron"
                aria-label="cron 表达式"
                className="font-mono"
                value={cron}
                onChange={(event) => updateCron(event.target.value)}
                placeholder="30 8 * * *"
                aria-invalid={Boolean(fieldErrors.cron)}
              />
              {fieldErrors.cron && (
                <p role="alert" className="text-[11px] text-destructive">
                  {fieldErrors.cron}
                </p>
              )}
            </div>

            <div className="space-y-1">
              <label htmlFor="schedule-timezone" className="block text-xs font-medium text-foreground">
                时区
              </label>
              <Input
                id="schedule-timezone"
                aria-label="定时任务时区"
                list="schedule-timezone-options"
                value={timezone}
                onChange={(event) => setTimezone(event.target.value)}
                placeholder="Asia/Shanghai"
                aria-invalid={Boolean(fieldErrors.timezone)}
              />
              <datalist id="schedule-timezone-options">
                {TIMEZONE_SUGGESTIONS.map((zone) => (
                  <option key={zone} value={zone} />
                ))}
              </datalist>
              {fieldErrors.timezone && (
                <p role="alert" className="text-[11px] text-destructive">
                  {fieldErrors.timezone}
                </p>
              )}
            </div>

            <Button
              type="button"
              size="sm"
              variant="outline"
              data-testid="preview-schedule"
              disabled={preview.isPending}
              onClick={() => void handlePreview()}
            >
              {preview.isPending ? (
                <Spinner className="size-3.5" />
              ) : (
                <CalendarClockIcon className="size-3.5" aria-hidden="true" />
              )}
              {preview.isPending ? "计算中…" : "预览下次 5 次"}
            </Button>

            {previewError != null && (
              <ErrorBanner error={previewError} title="无法预览下次运行" testId="schedule-preview-error" />
            )}
            {previewRuns && (
              <div
                data-testid="schedule-preview"
                className="rounded-lg border border-border bg-background p-3 text-xs"
              >
                <p className="mb-1.5 font-medium text-foreground">下次 5 次运行</p>
                <ol className="space-y-1">
                  {previewRuns.map((run, index) => (
                    <li key={`${run}-${index}`} className="flex items-center gap-2">
                      <span className="w-4 text-right font-mono text-[10px] text-muted-foreground">
                        {index + 1}.
                      </span>
                      <time dateTime={run} className="font-mono text-[11px] text-foreground">
                        {formatDateTime(run)}
                      </time>
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        </details>

        <label className="flex items-center gap-2 text-xs text-foreground">
          <input
            type="checkbox"
            className="size-4 accent-primary"
            aria-label="启用定时任务"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          启用
        </label>

        {formError != null && (
          <ErrorBanner error={formError} title={editing ? "保存失败" : "创建失败"} testId="schedule-form-error" />
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button type="submit" size="sm" data-testid="submit-schedule-form" disabled={submitting}>
            {submitting ? <Spinner className="size-3.5" /> : <SaveIcon className="size-3.5" aria-hidden="true" />}
            {submitting ? "保存中…" : editing ? "保存修改" : "创建定时任务"}
          </Button>
        </div>
      </form>
    </ConfigCard>
  );
}
