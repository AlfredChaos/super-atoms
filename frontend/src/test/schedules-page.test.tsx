import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import SchedulesPage from "@/pages/SchedulesPage";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import type { Schedule } from "@/lib/types";
import { PROJECT, PROJECT_ID, SESSION } from "./fixtures";
import { SCHEDULES } from "./config-fixtures";
import { chooseSelectOption } from "./select-helpers";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

interface SchedulesMockState {
  schedules: Schedule[];
  previewError?: (request: MockRequest) => Response | undefined;
  createError?: (request: MockRequest) => Response | undefined;
  patchError?: (request: MockRequest) => Response | undefined;
  deleteError?: (request: MockRequest) => Response | undefined;
  runError?: (request: MockRequest) => Response | undefined;
}

function installSchedulesApi(state: SchedulesMockState) {
  return installFetch((request) => {
    const { method, path } = request;

    if (method === "GET" && path === "/api/projects") {
      return jsonResponse({ items: [PROJECT], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/schedules`) {
      return jsonResponse({ items: state.schedules, next_cursor: null });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/schedules`) {
      const override = state.createError?.(request);
      if (override) return override;
      const body = (request.body ?? {}) as {
        name: string;
        cron: string;
        timezone: string;
        instruction: string;
        enabled: boolean;
      };
      const created: Schedule = {
        id: "s_new",
        project_id: PROJECT_ID,
        ...body,
        next_run_at: body.enabled ? "2026-12-29T00:30:00Z" : null,
        last_run_at: null,
        created_at: "2026-12-28T06:00:00Z",
        updated_at: "2026-12-28T06:00:00Z",
      };
      state.schedules = [created, ...state.schedules];
      return jsonResponse(created, 201);
    }
    if (method === "POST" && path === "/api/schedules/preview") {
      const override = state.previewError?.(request);
      if (override) return override;
      const body = (request.body ?? {}) as { cron?: string; timezone?: string; count?: number };
      const count = Math.min(body.count ?? 5, 5);
      const runs = Array.from({ length: count }, (_, index) =>
        new Date(Date.UTC(2026, 11, 29 + index, 0, 30, 0)).toISOString().replace(".000Z", "Z"),
      );
      return jsonResponse({ next_runs: runs });
    }
    if (method === "POST" && /^\/api\/schedules\/[^/]+\/run-now$/.test(path)) {
      const override = state.runError?.(request);
      if (override) return override;
      const scheduleId = decodeURIComponent(path.split("/")[3] ?? "");
      const schedule = state.schedules.find((item) => item.id === scheduleId);
      if (!schedule) return apiError(404, "schedule_not_found");
      if (!schedule.enabled) return apiError(409, "schedule_disabled");
      schedule.last_run_at = "2026-12-28T06:30:00Z";
      return jsonResponse({ event_id: "ev_manual_1", queued: true }, 202);
    }
    if (method === "PATCH" && /^\/api\/schedules\/[^/]+$/.test(path)) {
      const override = state.patchError?.(request);
      if (override) return override;
      const scheduleId = decodeURIComponent(path.split("/")[3] ?? "");
      const schedule = state.schedules.find((item) => item.id === scheduleId);
      if (!schedule) return apiError(404, "schedule_not_found");
      const body = (request.body ?? {}) as Partial<Schedule>;
      Object.assign(schedule, body);
      if (!schedule.enabled) schedule.next_run_at = null;
      else if (body.cron || body.timezone || body.enabled) schedule.next_run_at = "2026-12-30T00:30:00Z";
      schedule.updated_at = "2026-12-28T06:10:00Z";
      return jsonResponse(schedule);
    }
    if (method === "DELETE" && /^\/api\/schedules\/[^/]+$/.test(path)) {
      const override = state.deleteError?.(request);
      if (override) return override;
      const scheduleId = decodeURIComponent(path.split("/")[3] ?? "");
      const exists = state.schedules.some((item) => item.id === scheduleId);
      if (!exists) return apiError(404, "schedule_not_found");
      state.schedules = state.schedules.filter((item) => item.id !== scheduleId);
      return jsonResponse({ deleted: true, id: scheduleId });
    }
    return undefined;
  });
}

function renderSchedulesPage(overrides: Partial<SchedulesMockState> = {}) {
  const state: SchedulesMockState = {
    schedules: structuredClone(SCHEDULES),
    ...overrides,
  };
  const fetchMock = installSchedulesApi(state);
  const queryClient = createQueryClient();
  queryClient.setQueryData(qk.session, SESSION);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <SchedulesPage />
    </QueryClientProvider>,
  );
  return { fetchMock, state, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("SchedulesPage", () => {
  it("lists schedules with Milo default hint and creates one after previewing the next 5 runs", async () => {
    const { fetchMock } = renderSchedulesPage();

    expect(await screen.findByTestId("schedules-page")).toBeInTheDocument();
    expect(await screen.findByTestId("milo-default-note")).toHaveTextContent("由 Milo 接手执行");
    expect(await screen.findByTestId("schedule-row-s_daily")).toHaveTextContent("每天 08:30 上线巡检");
    expect(screen.getByTestId("schedule-row-s_daily")).toHaveTextContent("30 8 * * *");
    expect(screen.getByTestId("schedule-row-s_daily")).toHaveTextContent("Asia/Shanghai");
    const disabledRow = screen.getByTestId("schedule-row-s_weekly");
    expect(disabledRow).toHaveTextContent("已停用");
    expect((within(disabledRow).getByLabelText("启用 周五发布检查") as HTMLInputElement).checked).toBe(false);

    fireEvent.click(screen.getByTestId("new-schedule"));
    const form = await screen.findByTestId("schedule-form");
    fireEvent.change(within(form).getByLabelText("定时任务名称"), { target: { value: "每日巡检" } });
    expect(within(form).getByLabelText("执行频率")).toHaveTextContent("每天");
    fireEvent.change(within(form).getByLabelText("执行时间"), { target: { value: "08:30" } });
    fireEvent.click(within(form).getByText("高级（cron / 时区）"));
    expect(within(form).getByLabelText("cron 表达式")).toHaveValue("30 8 * * *");
    fireEvent.change(within(form).getByLabelText("定时任务时区"), { target: { value: "Asia/Shanghai" } });
    fireEvent.change(within(form).getByLabelText("定时任务提示词"), {
      target: { value: "检查站点并汇总" },
    });

    fireEvent.click(within(form).getByTestId("preview-schedule"));
    const preview = await screen.findByTestId("schedule-preview");
    expect(within(preview).getAllByRole("listitem").length).toBe(5);
    const previewCall = fetchCalls(fetchMock).find(([url]) => url === "/api/schedules/preview");
    expect(previewCall).toBeTruthy();
    expect(JSON.parse(previewCall![1].body as string)).toEqual({
      cron: "30 8 * * *",
      timezone: "Asia/Shanghai",
      count: 5,
    });

    fireEvent.click(within(form).getByTestId("submit-schedule-form"));
    expect(await screen.findByTestId("schedules-success")).toHaveTextContent("已创建定时任务「每日巡检」");
    const createCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === `/api/projects/${PROJECT_ID}/schedules` && init.method === "POST",
    );
    expect(JSON.parse(createCall![1].body as string)).toEqual({
      name: "每日巡检",
      cron: "30 8 * * *",
      timezone: "Asia/Shanghai",
      instruction: "检查站点并汇总",
      enabled: true,
    });
    expect(await screen.findByTestId("schedule-row-s_new")).toHaveTextContent("每日巡检");
    expect(screen.queryByTestId("schedule-form")).not.toBeInTheDocument();

    // Weekly frequency maps to a valid cron expression.
    fireEvent.click(screen.getByTestId("new-schedule"));
    const weeklyForm = await screen.findByTestId("schedule-form");
    chooseSelectOption(within(weeklyForm).getByLabelText("执行频率"), "每周");
    chooseSelectOption(within(weeklyForm).getByLabelText("每周几"), "周五");
    fireEvent.change(within(weeklyForm).getByLabelText("执行时间"), { target: { value: "17:00" } });
    fireEvent.click(within(weeklyForm).getByText("高级（cron / 时区）"));
    expect(within(weeklyForm).getByLabelText("cron 表达式")).toHaveValue("0 17 * * 5");
    fireEvent.click(within(weeklyForm).getByRole("button", { name: "取消" }));

    // Local cron validation (5 fields) is readable before any request.
    fireEvent.click(screen.getByTestId("new-schedule"));
    const form2 = await screen.findByTestId("schedule-form");
    fireEvent.change(within(form2).getByLabelText("定时任务名称"), { target: { value: "坏任务" } });
    chooseSelectOption(within(form2).getByLabelText("执行频率"), "自定义");
    fireEvent.click(within(form2).getByText("高级（cron / 时区）"));
    fireEvent.change(within(form2).getByLabelText("cron 表达式"), { target: { value: "bad cron" } });
    fireEvent.change(within(form2).getByLabelText("定时任务提示词"), { target: { value: "x" } });
    fireEvent.click(within(form2).getByTestId("preview-schedule"));
    expect(await screen.findByTestId("schedule-preview-error")).toHaveTextContent("5 段");
    fireEvent.click(within(form2).getByTestId("submit-schedule-form"));
    expect(within(form2).getAllByText(/cron 需要恰好 5 段/).length).toBeGreaterThan(0);
    expect(
      fetchCalls(fetchMock).filter(
        ([url, init]) => url === `/api/projects/${PROJECT_ID}/schedules` && init.method === "POST",
      ),
    ).toHaveLength(1);
  });

  it("edits a schedule, toggles enabled, runs now, and surfaces readable 422/409 errors", async () => {
    const { fetchMock, state } = renderSchedulesPage();
    await screen.findByTestId("schedule-row-s_daily");

    // Edit with a 422 error first, then succeed.
    fireEvent.click(within(screen.getByTestId("schedule-row-s_daily")).getByRole("button", { name: /编辑/ }));
    const form = await screen.findByTestId("schedule-form");
    const nameInput = within(form).getByLabelText("定时任务名称") as HTMLInputElement;
    expect(nameInput.value).toBe("每天 08:30 上线巡检");
    fireEvent.change(nameInput, { target: { value: "每天 09:00 上线巡检" } });
    state.patchError = () => apiError(422, "invalid_schedule");
    fireEvent.click(within(form).getByTestId("submit-schedule-form"));
    const formError = await screen.findByTestId("schedule-form-error");
    expect(formError).toHaveTextContent("cron 或时区不合法");
    expect(formError).toHaveTextContent("invalid_schedule");
    state.patchError = undefined;

    fireEvent.click(within(form).getByTestId("submit-schedule-form"));
    expect(await screen.findByTestId("schedules-success")).toHaveTextContent("已更新定时任务「每天 09:00 上线巡检」");
    const patchCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/schedules/s_daily" && init.method === "PATCH",
    );
    expect(JSON.parse(patchCall![1].body as string)).toEqual({
      name: "每天 09:00 上线巡检",
      cron: "30 8 * * *",
      timezone: "Asia/Shanghai",
      instruction: "检查昨天上线的站点是否有问题，汇总给 owner",
      enabled: true,
    });
    await waitFor(() =>
      expect(screen.getByTestId("schedule-row-s_daily")).toHaveTextContent("每天 09:00 上线巡检"),
    );

    // run-now on a disabled schedule returns readable 409 schedule_disabled.
    fireEvent.click(screen.getByTestId("run-now-s_weekly"));
    const rowError = await screen.findByTestId("schedule-row-error-s_weekly");
    expect(rowError).toHaveTextContent("已停用，请先启用后再立即运行");
    expect(rowError).toHaveTextContent("schedule_disabled");

    // Enable toggle sends PATCH {enabled:true} and refreshes next run.
    const enableCheckbox = screen.getByLabelText("启用 周五发布检查") as HTMLInputElement;
    fireEvent.click(enableCheckbox);
    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).some(
          ([url, init]) =>
            url === "/api/schedules/s_weekly" &&
            init.method === "PATCH" &&
            (init.body as string).includes('"enabled":true'),
        ),
      ).toBe(true),
    );
    expect(await screen.findByTestId("schedules-success")).toHaveTextContent("已启用定时任务「周五发布检查」");
    await waitFor(() => expect(screen.getByTestId("schedule-next-s_weekly")).toHaveTextContent("2026-12-30"));

    // run-now on an enabled schedule mentions Milo.
    fireEvent.click(screen.getByTestId("run-now-s_weekly"));
    expect(await screen.findByTestId("schedules-success")).toHaveTextContent("已触发「周五发布检查」");
    expect(screen.getByTestId("schedules-success")).toHaveTextContent("Milo");
  });

  it("deletes with confirmation, surfaces delete errors, and shows the empty state", async () => {
    const { fetchMock, state } = renderSchedulesPage();
    await screen.findByTestId("schedule-row-s_daily");

    fireEvent.click(screen.getByTestId("delete-schedule-s_daily"));
    expect(await screen.findByTestId("confirm-delete-s_daily")).toBeInTheDocument();
    expect(screen.getByText(/历史记录保留/)).toBeInTheDocument();

    state.deleteError = () => apiError(404, "schedule_not_found");
    fireEvent.click(screen.getByTestId("confirm-delete-s_daily"));
    expect(await screen.findByTestId("schedule-row-error-s_daily")).toHaveTextContent("定时任务不存在");
    state.deleteError = undefined;

    fireEvent.click(screen.getByTestId("confirm-delete-s_daily"));
    expect(await screen.findByTestId("schedules-success")).toHaveTextContent("已删除定时任务「每天 08:30 上线巡检」");
    const deleteCall = fetchCalls(fetchMock).find(
      ([url, init]) => url === "/api/schedules/s_daily" && init.method === "DELETE",
    );
    expect(deleteCall).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("schedule-row-s_daily")).not.toBeInTheDocument());

    fireEvent.click(screen.getByTestId("delete-schedule-s_weekly"));
    fireEvent.click(await screen.findByTestId("confirm-delete-s_weekly"));
    await waitFor(() => expect(screen.queryByTestId("schedule-row-s_weekly")).not.toBeInTheDocument());
    expect(await screen.findByText("还没有定时任务")).toBeInTheDocument();
    expect(screen.getByTestId("empty-new-schedule")).toBeInTheDocument();
  });
});
