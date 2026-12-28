import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import ConsolePage from "@/pages/ConsolePage";
import { createQueryClient } from "@/lib/query-client";
import type { Decision, Feedback, HealthReadyResponse, MemoryFile, Ticket, TicketDetail } from "@/lib/types";
import { chooseSelectOption } from "./select-helpers";
import {
  apiError,
  fetchCalls,
  installFetch,
  jsonResponse,
  sseHelloFrame,
  sseResponse,
  type MockHandler,
  type MockRequest,
} from "./mock-api";

const PROJECT_ID = "p1";

const SESSION = {
  authenticated: true,
  default_project_id: PROJECT_ID,
  project_count: 1,
  system_provider_ok: true,
  features: { demo_tools: false, aigc: "mock", custom_agents: false },
  limits: {
    message_chars: 16000,
    conversation_queue: 20,
    message_attachments: 4,
    quota_enforcement: "placeholder",
  },
};

const PROJECT = {
  id: PROJECT_ID,
  key: "SA",
  name: "山野咖啡 · 品牌官网",
  status: "in_progress",
  priority: "P1",
  is_default: true,
};

const HEALTH_READY: HealthReadyResponse = {
  status: "ready",
  checks: { database: "ok", migrations: "ok", system_provider: "ok", asset_store: "ok" },
  system_default: { provider_id: "sys_deepseek", adapter: "deepseek", default_model: "deepseek-chat" },
};

function ticketDetail(
  id: string,
  title: string,
  stage: string,
  outcome: string | null,
): TicketDetail {
  const ticket: Ticket = {
    id,
    project_id: PROJECT_ID,
    issue_id: null,
    kind: "routine",
    source_type: "schedule",
    source_id: "ev_1",
    conversation_id: "c_1",
    title,
    stage,
    outcome,
    cancel_requested_at: null,
    mandate: { accept_mode: "observe", policy_version: 3 },
    decision_id: "d_1",
    created_at: "2026-12-28T04:00:00Z",
    closed_at: stage === "done" || stage === "failed" ? "2026-12-28T04:10:00Z" : null,
    latest_assignment: {
      id: `asg_${id}`,
      worker: "nova",
      attempt: 1,
      status: stage === "done" ? "done" : stage === "failed" ? "failed" : "working",
      run_id: `run_${id}`,
      started_at: "2026-12-28T04:00:01Z",
      finished_at: null,
    },
  };
  return {
    ticket,
    assignments: [
      {
        id: `asg_${id}`,
        worker: "nova",
        attempt: 1,
        status: ticket.latest_assignment?.status ?? "working",
        run_id: `run_${id}`,
        started_at: "2026-12-28T04:00:01Z",
        finished_at: null,
      },
    ],
    requests: [{ id: "r_1", kind: "approval", status: "answered", card_id: "card_approval" }],
    cards: [{ id: "card_preview", kind: "preview", state: "pending" }],
    versions: [{ id: "v_1", number: 1, status: "verified", preview_url: "https://pv-demo.example" }],
  };
}

function consoleServer(
  health: HealthReadyResponse = HEALTH_READY,
  overrides: { needsYou?: Array<Record<string, unknown>> } = {},
) {
  const state = {
    health,
    needsYou: overrides.needsYou ?? [
      {
        request_id: "r_approve",
        card_id: "card_approve",
        kind: "approval",
        title: "把预约表单接入项目数据",
        conversation_id: "c_1",
        ticket_id: "t_work",
        issue_id: null,
        created_at: "2026-12-28T04:12:00Z",
      },
      {
        request_id: "r_question",
        card_id: "card_question",
        kind: "question",
        title: "确认配色方案",
        conversation_id: "c_1",
        ticket_id: null,
        issue_id: null,
        created_at: "2026-12-28T04:11:00Z",
      },
    ] as Array<Record<string, unknown>>,
    responses: [] as Array<{ path: string; body: unknown; idempotencyKey: string | null }>,
    inbox: [
      {
        id: "ev_1",
        project_id: PROJECT_ID,
        source: "schedule",
        dedupe_key: "schedule:tick:s_1",
        text: "检查上线站点是否正常",
        payload: { schedule_id: "s_1" },
        status: "processed",
        decision_id: "d_1",
        received_at: "2026-12-28T04:00:00Z",
      },
      {
        id: "ev_2",
        project_id: PROJECT_ID,
        source: "webhook",
        dedupe_key: "wh:ci",
        text: "CI 构建失败",
        payload: {},
        status: "failed",
        decision_id: null,
        received_at: "2026-12-28T04:01:00Z",
      },
    ],
    decisions: [
      {
        id: "d_1",
        project_id: PROJECT_ID,
        event_id: "ev_1",
        mode: "observe",
        model: "deepseek-chat",
        outcome: "would_accept",
        reason: "定时巡检请求，但项目处于 observe 模式",
        matched_rule: "inferred_event_observe",
        confidence: 0.82,
        needs_approval: false,
        latency_ms: 420,
        tokens: { in: 900, out: 120 },
        created_at: "2026-12-28T04:00:02Z",
      },
    ] as Decision[],
    ticketDetails: {
      t_work: ticketDetail("t_work", "上线巡检", "working", null),
      t_done: ticketDetail("t_done", "已完成工单", "done", "delivered"),
      t_fail: ticketDetail("t_fail", "失败工单", "failed", "failed"),
    } as Record<string, TicketDetail>,
    policy: {
      accept_mode: "observe",
      allowed_sources: ["chat"],
      paused: false,
      rules: [] as Array<Record<string, unknown>>,
      daily_token_budget: null,
      quota_enforcement: "placeholder",
    },
    policyPatchFails: false,
    patches: [] as Array<Record<string, unknown>>,
    memory: [
      { name: "instructions", content: "保持简洁", bytes: 12, updated_at: "2026-12-28T04:00:00Z" },
      { name: "notes", content: "", bytes: 0, updated_at: null },
      { name: "progress", content: "", bytes: 0, updated_at: null },
      { name: "reported", content: "", bytes: 0, updated_at: null },
    ] as MemoryFile[],
    memoryPuts: [] as Array<{ file: string; body: unknown }>,
    stopRequests: [] as string[],
    retryRequests: [] as string[],
    feedback: [] as Feedback[],
  };

  const handler: MockHandler = (request: MockRequest) => {
    const { method, path, search } = request;
    if (method === "GET" && path === "/health/ready") return jsonResponse(state.health);
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === "/api/projects") {
      return jsonResponse({ items: [PROJECT], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/events`) {
      return sseResponse([sseHelloFrame(PROJECT_ID, 0)], { keepOpen: true });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/needs-you`) {
      return jsonResponse({ count: state.needsYou.length, items: state.needsYou });
    }
    const respondMatch = path.match(/^\/api\/requests\/([^/]+)\/respond$/);
    if (method === "POST" && respondMatch) {
      const requestId = decodeURIComponent(respondMatch[1]);
      state.responses.push({
        path,
        body: request.body,
        idempotencyKey: request.headers.get("Idempotency-Key"),
      });
      state.needsYou = state.needsYou.filter((item) => item.request_id !== requestId);
      return jsonResponse({
        request: { id: requestId, status: "answered", answered_at: "2026-12-28T04:20:00Z" },
        card: { id: "card_approve", state: "answered" },
        accepted: true,
        idempotent: false,
      });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/inbox-events`) {
      const source = search.get("source");
      const status = search.get("status");
      const items = state.inbox.filter(
        (item) => (!source || item.source === source) && (!status || item.status === status),
      );
      return jsonResponse({ items, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/decisions`) {
      return jsonResponse({ items: state.decisions, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/tickets`) {
      const items = Object.values(state.ticketDetails).map((detail) => detail.ticket);
      return jsonResponse({ items, next_cursor: null });
    }
    const ticketMatch = path.match(/^\/api\/tickets\/([^/]+)(?:\/(stop|retry))?$/);
    if (ticketMatch) {
      const ticketId = decodeURIComponent(ticketMatch[1]);
      const action = ticketMatch[2];
      const detail = state.ticketDetails[ticketId];
      if (!detail) return apiError(404, "ticket_not_found", "Ticket not found");
      if (method === "GET" && !action) return jsonResponse(detail);
      if (method === "POST" && action === "stop") {
        state.stopRequests.push(ticketId);
        const active = detail.ticket.stage !== "done" && detail.ticket.stage !== "failed";
        if (!active) {
          return jsonResponse({
            stopping: false,
            ticket_id: ticketId,
            stage: detail.ticket.stage,
            outcome: detail.ticket.outcome,
          });
        }
        detail.ticket = { ...detail.ticket, cancel_requested_at: "2026-12-28T04:21:00Z" };
        return jsonResponse({ stopping: true, ticket_id: ticketId }, 202);
      }
      if (method === "POST" && action === "retry") {
        state.retryRequests.push(ticketId);
        detail.ticket = {
          ...detail.ticket,
          stage: "queued",
          outcome: null,
          cancel_requested_at: null,
          latest_assignment: {
            id: "asg_retry",
            worker: "nova",
            attempt: 2,
            status: "queued",
            run_id: "run_retry",
            started_at: null,
            finished_at: null,
          },
        };
        return jsonResponse(detail.ticket, 202);
      }
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/policy`) {
      return jsonResponse(state.policy);
    }
    if (method === "PATCH" && path === `/api/projects/${PROJECT_ID}/policy`) {
      const body = (request.body ?? {}) as Record<string, unknown>;
      state.patches.push(body);
      if (state.policyPatchFails) {
        return apiError(422, "validation_error", "Invalid accept_mode");
      }
      state.policy = {
        ...state.policy,
        accept_mode: String(body.accept_mode ?? state.policy.accept_mode),
        allowed_sources: Array.isArray(body.allowed_sources)
          ? (body.allowed_sources as string[])
          : state.policy.allowed_sources,
        paused: Boolean(body.paused),
        rules: Array.isArray(body.rules) ? (body.rules as Array<Record<string, unknown>>) : state.policy.rules,
      };
      return jsonResponse(state.policy);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/memory`) {
      return jsonResponse({ files: state.memory });
    }
    const memoryMatch = path.match(/^\/api\/projects\/[^/]+\/memory\/([^/]+)$/);
    if (method === "PUT" && memoryMatch) {
      const file = decodeURIComponent(memoryMatch[1]);
      const content = String((request.body as { content?: unknown } | undefined)?.content ?? "");
      state.memoryPuts.push({ file, body: request.body });
      const bytes = new TextEncoder().encode(content).length;
      const updated: MemoryFile = {
        name: file,
        content,
        bytes,
        updated_at: "2026-12-28T04:30:00Z",
      };
      state.memory = state.memory.map((item) => (item.name === file ? updated : item));
      return jsonResponse(updated);
    }
    const decisionFeedbackMatch = path.match(
      /^\/api\/projects\/[^/]+\/decisions\/([^/]+)\/feedback$/,
    );
    if (method === "POST" && decisionFeedbackMatch) {
      const decisionId = decodeURIComponent(decisionFeedbackMatch[1]);
      const body = (request.body ?? {}) as Record<string, unknown>;
      const created: Feedback = {
        id: "fb_1",
        project_id: PROJECT_ID,
        target_type: "decision",
        target_id: decisionId,
        verdict: String(body.verdict ?? "up"),
        correction: (body.correction as Record<string, unknown> | undefined) ?? null,
        note: typeof body.note === "string" ? body.note : null,
        created_at: "2026-12-28T04:31:00Z",
      };
      state.feedback = [created, ...state.feedback];
      return jsonResponse(created, 201);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/feedback`) {
      return jsonResponse({ items: state.feedback, next_cursor: null });
    }
    return undefined;
  };

  return { handler, state };
}

function renderConsole() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/console"]}>
        <ConsolePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function requestsWith(fetchMock: ReturnType<typeof vi.fn>, method: string, pathPart: string) {
  return fetchCalls(fetchMock).filter(
    ([url, init]) =>
      (init?.method ?? "GET").toUpperCase() === method && String(url).includes(pathPart),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ConsolePage", () => {
  it("shows health and needs-you; approval + question respond with confirm and idempotency key; links to conversation card", async () => {
    const { handler, state } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    expect(await screen.findByTestId("console-page")).toBeInTheDocument();
    expect(await screen.findByTestId("health-status")).toHaveTextContent("系统正常");
    expect(screen.getByTestId("health-system-default")).toHaveTextContent("模型：deepseek-chat");
    fireEvent.click(screen.getByTestId("health-toggle"));
    const advancedStatus = screen.getByTestId("system-status-advanced");
    expect(advancedStatus).toHaveTextContent("配额与预算：暂未启用");
    expect(advancedStatus).toHaveTextContent("AIGC：模拟");
    expect(advancedStatus).toHaveTextContent("消息上限：16,000 字符");
    expect(advancedStatus).toHaveTextContent("对话队列：20");

    expect(await screen.findAllByTestId("needs-you-item")).toHaveLength(2);
    expect(screen.getAllByTestId("needs-you-open-card")[0]).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace?conversation=c_1`,
    );

    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    expect(screen.getByTestId("needs-you-confirm")).toHaveTextContent("确认执行「批准」？");
    fireEvent.click(screen.getByTestId("needs-you-confirm-submit"));

    await waitFor(() => expect(state.responses).toHaveLength(1));
    expect(state.responses[0].body).toEqual({ action: "approve" });
    expect(state.responses[0].idempotencyKey).toBeTruthy();
    expect(await screen.findByTestId("needs-you-notice")).toHaveTextContent("已提交：批准");
    await waitFor(() =>
      expect(screen.queryByText("把预约表单接入项目数据")).not.toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("回答内容"), { target: { value: "用暖色" } });
    fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
    fireEvent.click(await screen.findByTestId("needs-you-confirm-submit"));
    await waitFor(() => expect(state.responses).toHaveLength(2));
    expect(state.responses[1].body).toEqual({ action: "answer", value: "用暖色" });
    expect(state.responses[1].idempotencyKey).toBeTruthy();
    expect(requestsWith(fetchMock, "POST", "/api/requests/")).toHaveLength(2);
  });

  it("shows a direct OAuth authorization button in NeedsYou when the request has auth_url", async () => {
    const { handler } = consoleServer(HEALTH_READY, {
      needsYou: [
        {
          request_id: "r_oauth",
          card_id: "card_oauth",
          kind: "oauth",
          title: "完成 Gmail 授权",
          conversation_id: null,
          ticket_id: null,
          issue_id: null,
          auth_url: "https://example.test/oauth/authorize?state=abc",
          created_at: "2026-12-28T04:15:00Z",
        },
      ],
    });
    installFetch(handler);
    renderConsole();

    const link = await screen.findByTestId("needs-you-oauth-link");
    expect(link).toHaveAttribute("href", "https://example.test/oauth/authorize?state=abc");
    expect(link).toHaveAttribute("target", "_blank");
    expect(screen.getByTestId("needs-you-oauth-connectors")).toHaveAttribute("href", "/settings/connectors");
  });

  it("shows not_ready health state with probes hidden until expanded", async () => {
    const { handler } = consoleServer({
      status: "not_ready",
      checks: { database: "error", migrations: "pending", system_provider: "missing", asset_store: "ok" },
      error: { code: "provider_not_configured", message: "system default provider missing" },
    });
    installFetch(handler);
    renderConsole();

    await waitFor(() =>
      expect(screen.getByTestId("health-status")).toHaveTextContent("系统未就绪"),
    );
    expect(screen.queryByTestId("health-check-database")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("health-toggle"));
    expect(await screen.findByTestId("health-check-database")).toHaveTextContent("异常");
    expect(screen.getByTestId("health-check-migrations")).toHaveTextContent("待处理");
    expect(screen.getByTestId("health-check-system_provider")).toHaveTextContent("未配置");
    expect(screen.getByTestId("health-check-asset_store")).toHaveTextContent("正常");
    expect(screen.getByText(/system default provider missing/)).toBeInTheDocument();
  });

  it("opens a ticket from NeedsYou into the inbox tickets segment", async () => {
    const { handler } = consoleServer();
    installFetch(handler);
    renderConsole();

    fireEvent.click((await screen.findAllByRole("button", { name: "查看工单" }))[0]);
    expect(await screen.findByTestId("inbox-segment-tickets")).toHaveAttribute("aria-selected", "true");
    expect(await screen.findAllByTestId("ticket-row")).toHaveLength(3);
  });

  it("inbox filters by source/status and links a decision into the highlighted decisions tab", async () => {
    const { handler } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    fireEvent.click(await screen.findByTestId("console-tab-inbox"));
    expect(await screen.findByText("检查上线站点是否正常")).toBeInTheDocument();
    expect(screen.getByText("CI 构建失败")).toBeInTheDocument();

    chooseSelectOption(screen.getByLabelText("来源筛选"), "定时");
    await waitFor(() =>
      expect(
        requestsWith(fetchMock, "GET", "/inbox-events").some(([url]) =>
          String(url).includes("source=schedule"),
        ),
      ).toBe(true),
    );
    await waitFor(() => expect(screen.queryByText("CI 构建失败")).not.toBeInTheDocument());

    chooseSelectOption(screen.getByLabelText("状态筛选"), "已处理");
    await waitFor(() =>
      expect(
        requestsWith(fetchMock, "GET", "/inbox-events").some(
          ([url]) =>
            String(url).includes("source=schedule") && String(url).includes("status=processed"),
        ),
      ).toBe(true),
    );

    fireEvent.click(await screen.findByTestId("inbox-decision-link"));
    const decisionItem = await screen.findByTestId("decision-item");
    expect(decisionItem).toHaveAttribute("data-highlighted", "true");
    expect(within(decisionItem).getByText("暂缓接受")).toBeInTheDocument();
    expect(within(decisionItem).getByText("观察")).toBeInTheDocument();
    expect(within(decisionItem).getByText("inferred_event_observe")).toBeInTheDocument();
    expect(within(decisionItem).getByText("0.82")).toBeInTheDocument();
  });

  it("tickets: detail shows relations; stop/retry buttons follow stage mapping", async () => {
    const { handler, state } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    fireEvent.click(await screen.findByTestId("console-tab-inbox"));
    fireEvent.click(await screen.findByTestId("inbox-segment-tickets"));
    expect(await screen.findAllByTestId("ticket-row")).toHaveLength(3);
    const detail = screen.getByTestId("ticket-detail");

    const row = (id: string) =>
      screen.getAllByTestId("ticket-row").find((el) => el.getAttribute("data-ticket-id") === id) as HTMLElement;

    fireEvent.click(row("t_work"));
    expect(await screen.findByTestId("ticket-stop-button")).toBeInTheDocument();
    expect(screen.queryByTestId("ticket-retry-button")).not.toBeInTheDocument();
    expect(await within(detail).findByText("run_t_work")).toBeInTheDocument();
    expect(within(detail).getByText("card card_approval")).toBeInTheDocument();
    expect(within(detail).getByText("card_preview")).toBeInTheDocument();
    expect(within(detail).getByText("V1")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("ticket-stop-button"));
    expect(screen.getByTestId("ticket-confirm")).toHaveTextContent("确认停止该工单");
    fireEvent.click(screen.getByTestId("ticket-confirm-submit"));
    await waitFor(() => expect(state.stopRequests).toEqual(["t_work"]));
    expect(await screen.findByTestId("ticket-notice")).toHaveTextContent("已请求停止");
    await waitFor(() =>
      expect(screen.queryByTestId("ticket-stop-button")).not.toBeInTheDocument(),
    );
    expect(within(detail).getAllByText(/已请求停止，等待 worker 收尾/).length).toBeGreaterThan(0);

    fireEvent.click(row("t_done"));
    expect(
      await within(detail).findByText(/当前状态（已完成）没有可执行的操作/),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("ticket-stop-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("ticket-retry-button")).not.toBeInTheDocument();

    fireEvent.click(row("t_fail"));
    expect(await screen.findByTestId("ticket-retry-button")).toBeInTheDocument();
    expect(screen.queryByTestId("ticket-stop-button")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("ticket-retry-button"));
    expect(screen.getByTestId("ticket-confirm")).toHaveTextContent("确认重试该工单");
    fireEvent.click(screen.getByTestId("ticket-confirm-submit"));
    await waitFor(() => expect(state.retryRequests).toEqual(["t_fail"]));
    expect(await screen.findByTestId("ticket-notice")).toHaveTextContent("已重新入队（attempt 2）");
    expect(requestsWith(fetchMock, "POST", "/api/tickets/t_fail/retry")).toHaveLength(1);
  });

  it("decision override feedback posts correction + note and shows result", async () => {
    const { handler, state } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    fireEvent.click(await screen.findByTestId("console-tab-decisions"));
    expect(await screen.findByText("定时巡检请求，但项目处于 observe 模式")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("decision-feedback-toggle"));
    fireEvent.change(screen.getByLabelText("反馈备注"), {
      target: { value: "这是显式请求，不应 ignore" },
    });
    fireEvent.click(screen.getByTestId("decision-feedback-submit"));

    await waitFor(() => expect(state.feedback).toHaveLength(1));
    const [, init] = requestsWith(fetchMock, "POST", "/decisions/d_1/feedback")[0];
    expect(JSON.parse(String(init?.body))).toEqual({
      verdict: "override",
      correction: { outcome: "accept" },
      note: "这是显式请求，不应 ignore",
    });
    expect(await screen.findByTestId("decision-notice")).toHaveTextContent(
      "已记录反馈，历史决策不会被改写",
    );
  });

  it("policy validates locally, confirms save, posts body and surfaces server errors", async () => {
    const { handler, state } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    fireEvent.click(await screen.findByTestId("console-tab-settings"));
    expect(await screen.findByTestId("policy-panel")).toBeInTheDocument();
    const rules = await screen.findByLabelText("rules JSON");

    fireEvent.change(rules, { target: { value: '[{"type":"nope"}]' } });
    fireEvent.click(screen.getByTestId("policy-save"));
    expect(screen.getByTestId("policy-error")).toHaveTextContent("规则类型不受支持");
    expect(state.patches).toHaveLength(0);

    fireEvent.change(rules, { target: { value: '[{"type":"always_allow","source":"chat"}]' } });
    fireEvent.click(screen.getByRole("radio", { name: /自动模式/ }));
    fireEvent.click(screen.getByTestId("policy-save"));
    expect(screen.getByTestId("policy-confirm")).toHaveTextContent("确认保存策略？");
    fireEvent.click(screen.getByTestId("policy-confirm-save"));

    await waitFor(() => expect(state.patches).toHaveLength(1));
    expect(requestsWith(fetchMock, "PATCH", `/api/projects/${PROJECT_ID}/policy`)).toHaveLength(1);
    expect(state.patches[0]).toEqual({
      accept_mode: "auto",
      allowed_sources: ["chat"],
      paused: false,
      rules: [{ type: "always_allow", source: "chat" }],
    });
    expect(await screen.findByTestId("policy-notice")).toHaveTextContent("策略已保存");

    state.policyPatchFails = true;
    fireEvent.click(screen.getByRole("checkbox", { name: "暂停自动处理" }));
    fireEvent.click(screen.getByTestId("policy-save"));
    fireEvent.click(screen.getByTestId("policy-confirm-save"));
    await waitFor(() => expect(state.patches).toHaveLength(2));
    expect(await screen.findByTestId("policy-notice")).toHaveTextContent("Invalid accept_mode");
  });

  it("memory saves via PUT with confirmation and blocks >64KB content locally", async () => {
    const { handler, state } = consoleServer();
    const fetchMock = installFetch(handler);
    renderConsole();

    fireEvent.click(await screen.findByTestId("console-tab-settings"));
    expect(await screen.findByTestId("memory-panel")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("memory-toggle"));
    fireEvent.click(await screen.findByTestId("memory-file-notes"));
    const editor = screen.getByLabelText("笔记 内容");
    fireEvent.change(editor, { target: { value: "hello memory" } });
    expect(screen.getByTestId("memory-bytes")).toHaveTextContent("12 / 65536 字节");

    fireEvent.click(screen.getByTestId("memory-save"));
    expect(screen.getByTestId("memory-confirm")).toHaveTextContent("确认保存 笔记（12 字节）");
    fireEvent.click(screen.getByTestId("memory-confirm-save"));

    await waitFor(() => expect(state.memoryPuts).toHaveLength(1));
    expect(state.memoryPuts[0]).toEqual({ file: "notes", body: { content: "hello memory" } });
    expect(requestsWith(fetchMock, "PUT", `/api/projects/${PROJECT_ID}/memory/notes`)).toHaveLength(1);
    expect(await screen.findByTestId("memory-notice")).toHaveTextContent("已保存");
    expect(screen.getByTestId("memory-notice")).toHaveTextContent("12 字节");

    fireEvent.change(editor, { target: { value: "x".repeat(65537) } });
    expect(screen.getByTestId("memory-limit-error")).toHaveTextContent("超过 64 KB");
    expect(screen.getByTestId("memory-save")).toBeDisabled();
    expect(state.memoryPuts).toHaveLength(1);
  });
});
