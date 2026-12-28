import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CardView } from "@/components/cards/CardView";
import {
  getCardRenderer,
  listRegisteredCardKinds,
  registerCard,
  unregisterCard,
} from "@/components/cards/registry";
import type { CardActions } from "@/components/cards/types";
import { ApiError } from "@/lib/api";
import type { Card } from "@/lib/types";
import { APPROVAL_REQUEST, PUBLISHED_STATE, VERSION, VERSION_DETAIL } from "./fixtures";

afterEach(() => {
  unregisterCard("custom_kind");
});

function makeCard(kind: string, payload: Record<string, unknown>, extra: Partial<Card> = {}): Card {
  return {
    id: `card_${kind}`,
    project_id: "demo",
    conversation_id: "c_1",
    ticket_id: "t_1",
    request_id: null,
    kind,
    state: "pending",
    payload,
    created_at: "2026-12-28T04:12:00Z",
    completed_at: null,
    ...extra,
  };
}

function makeActions(overrides: Partial<CardActions> = {}): CardActions {
  return {
    respond: vi.fn().mockResolvedValue({
      request: { id: "r_1", status: "answered" },
      card: { id: "card_approval", state: "answered" },
      accepted: true,
      idempotent: false,
    }),
    cardAction: vi.fn().mockImplementation(async (cardId: string, action: string) => ({
      id: cardId,
      kind: "system_problem",
      state: action === "dismiss" ? "dismissed" : "pending",
      payload: {},
      created_at: "2026-12-28T04:12:00Z",
    })),
    sendMessage: vi.fn().mockResolvedValue(undefined),
    openPreview: vi.fn(),
    setCurrentVersion: vi.fn().mockResolvedValue(undefined),
    publishVersion: vi.fn().mockResolvedValue(PUBLISHED_STATE),
    fetchVersion: vi.fn().mockResolvedValue(VERSION_DETAIL),
    ...overrides,
  };
}

function renderCard(card: Card, actions: CardActions, extra: { request?: typeof APPROVAL_REQUEST; version?: typeof VERSION } = {}) {
  return render(
    <CardView
      card={card}
      actions={actions}
      projectId="demo"
      conversationId="c_1"
      request={extra.request}
      version={extra.version}
    />,
  );
}

describe("CardRegistry", () => {
  it("renders all ten frozen card kinds through the registry without unknown fallback", () => {
    const samples: Array<[string, Record<string, unknown>]> = [
      ["approval", { title: "审批", blast_radius: "影响范围：新增集合", actions: [] }],
      ["question", { title: "提问", questions: [] }],
      ["preview", { version_id: "v_1", summary: "摘要" }],
      ["eval_report", { verdict: "pass", checks: [] }],
      ["connector_auth", { toolkit: "gmail", display_name: "Gmail", status: "pending" }],
      ["tool_result", { tool: "web_search", ok: true, summary: "摘要" }],
      ["schedule_created", { schedule_id: "sch_1", title: "定时任务", next_run_at: "2026-12-29T01:00:00Z" }],
      ["system_problem", { title: "问题", detail: "细节", retryable: true, retry_target: "build:v_1" }],
      ["suggestion_chips", { suggestions: ["继续"] }],
      ["decision", { outcome: "accept", reason: "显式交付请求", evidence: ["证据"] }],
    ];
    for (const [kind, payload] of samples) {
      const { container, unmount } = renderCard(makeCard(kind, payload), makeActions(), {
        version: VERSION,
      });
      expect(container.querySelector(`[data-card-kind="${kind}"]`)).not.toBeNull();
      expect(screen.queryByText(/未识别的卡片/)).not.toBeInTheDocument();
      unmount();
    }
  });

  it("registers the S1 card kinds and allows W2-F5 extensions + unknown fallback", () => {
    const kinds = listRegisteredCardKinds();
    for (const kind of [
      "decision",
      "run.step",
      "preview",
      "eval_report",
      "system_problem",
      "suggestion_chips",
      "approval",
      "question",
      "connector_auth",
      "tool_result",
      "schedule_created",
    ]) {
      expect(kinds).toContain(kind);
    }
    expect(getCardRenderer("does.not.exist")).toBeUndefined();

    function CustomCard({ payload }: { payload: Record<string, unknown> }) {
      return <div data-testid="custom-card">{String(payload.label ?? "custom")}</div>;
    }
    registerCard("custom_kind", CustomCard);
    const { unmount } = renderCard(makeCard("custom_kind", { label: "扩展卡片" }), makeActions());
    expect(screen.getByTestId("custom-card")).toHaveTextContent("扩展卡片");
    unmount();
    unregisterCard("custom_kind");

    renderCard(makeCard("totally_unknown", { html: "<img src=x onerror=alert(1)>", n: 1 }), makeActions());
    expect(screen.getByText("未识别的卡片：totally_unknown")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText(/查看原始数据/)).toBeInTheDocument();
  });

  it("collapses and expands a card body", () => {
    renderCard(
      makeCard("decision", { outcome: "accept", reason: "显式交付请求" }),
      makeActions(),
    );
    expect(screen.getByText("显式交付请求")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Milo 准入决策/ }));
    expect(screen.queryByText("显式交付请求")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Milo 准入决策/ }));
    expect(screen.getByText("显式交付请求")).toBeInTheDocument();
  });
});

describe("decision card", () => {
  it("renders outcome/reason and sends a follow-up suggestion prompt", async () => {
    const actions = makeActions();
    renderCard(
      makeCard("decision", {
        decision_id: "d_1",
        outcome: "clarify",
        reason: "需求缺少页面范围",
        matched_rule: "ambiguous_scope",
        evidence: ["缺少页面清单", "未说明预约字段"],
        suggestions: [{ label: "补充页面", prompt: "加菜单页和预约页" }],
      }),
      actions,
    );
    expect(screen.getByTestId("decision-outcome")).toHaveTextContent("需要澄清");
    expect(screen.getByText("需求缺少页面范围")).toBeInTheDocument();
    expect(screen.getByText("命中规则：ambiguous_scope")).toBeInTheDocument();
    const evidence = screen.getByTestId("decision-evidence");
    expect(evidence).toHaveTextContent("证据（2）");
    expect(evidence).toHaveTextContent("缺少页面清单");
    expect(evidence).toHaveTextContent("未说明预约字段");
    fireEvent.click(screen.getByRole("button", { name: "补充页面" }));
    await waitFor(() => expect(actions.sendMessage).toHaveBeenCalledWith("加菜单页和预约页"));
    expect(await screen.findByText("已继续输入：补充页面")).toBeInTheDocument();
  });
});

describe("run.step card", () => {
  it("shows agent, phase, elapsed time and status", () => {
    renderCard(
      makeCard("run.step", {
        agent_key: "nova",
        title: "写入预约表单组件",
        status: "done",
        detail: "src/components/BookingForm.tsx",
        step_index: 1,
        duration_ms: 2400,
      }),
      makeActions(),
    );
    const step = screen.getByTestId("run-step");
    expect(step).toHaveAttribute("data-step-status", "done");
    expect(within(step).getByText("2. 写入预约表单组件")).toBeInTheDocument();
    expect(within(step).getByText("Nova")).toBeInTheDocument();
    expect(within(step).getByText("耗时 2.4s")).toBeInTheDocument();
    expect(within(step).getByText("完成")).toBeInTheDocument();
  });
});

describe("preview card", () => {
  it("renders version summary/eval score and wires preview, set-current, publish, eval report", async () => {
    const actions = makeActions();
    renderCard(
      makeCard("preview", {
        version_id: "v_1",
        preview_url: VERSION.preview_url,
        summary: VERSION.summary,
        eval_score: "5/5",
      }),
      actions,
      { version: VERSION },
    );

    expect(screen.getByText("版本 V1")).toBeInTheDocument();
    expect(screen.getByTestId("preview-eval-score")).toHaveTextContent("自检 5/5");
    expect(screen.getByText(VERSION.summary as string)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /预览/ }));
    expect(actions.openPreview).toHaveBeenCalledWith("v_1");

    fireEvent.click(screen.getByRole("button", { name: "设为当前" }));
    await waitFor(() => expect(actions.setCurrentVersion).toHaveBeenCalledWith("v_1"));
    expect(await screen.findByText("已设为当前版本")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "发布" }));
    await waitFor(() => expect(actions.publishVersion).toHaveBeenCalledWith("v_1"));
    expect(await screen.findByText(/已发布到线上/)).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /shanye-coffee\.alfred-develop\.online/ });
    expect(link).toHaveAttribute("href", PUBLISHED_STATE.published_url);

    fireEvent.click(screen.getByRole("button", { name: /查看 eval_report/ }));
    await waitFor(() => expect(actions.fetchVersion).toHaveBeenCalledWith("v_1"));
    expect(await screen.findByText("首页可访问")).toBeInTheDocument();
    expect(screen.getByTestId("preview-eval-panel")).toBeInTheDocument();
  });

  it("surfaces publish/set-current errors and disables actions for non-verified versions", async () => {
    const actions = makeActions({
      publishVersion: vi.fn().mockRejectedValue(
        new ApiError({ status: 409, code: "version_not_verified", message: "version not verified" }),
      ),
      setCurrentVersion: vi.fn().mockRejectedValue(
        new ApiError({ status: 409, code: "conversation_busy", message: "conversation busy" }),
      ),
    });
    const { unmount } = renderCard(
      makeCard("preview", { version_id: "v_1", eval_score: "4/4" }),
      actions,
      { version: VERSION },
    );
    fireEvent.click(screen.getByRole("button", { name: "发布" }));
    expect(await screen.findByText("该版本尚未通过验证，不能预览或发布。")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "设为当前" }));
    expect(await screen.findByText("会话正在运行中，暂时不能切换当前版本或分支。")).toBeInTheDocument();
    unmount();

    renderCard(
      makeCard("preview", { version_id: "v_draft", summary: "草稿" }),
      makeActions(),
      { version: { ...VERSION, id: "v_draft", number: 2, status: "draft", preview_url: null } },
    );
    expect(screen.getByRole("button", { name: /预览/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "设为当前" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "发布" })).toBeDisabled();
    expect(screen.getByText(/仅已验证版本可预览或发布/)).toBeInTheDocument();
  });
});

describe("eval_report card", () => {
  it("renders verdict, hard checks, pass/fail/uncertain items with expandable evidence", () => {
    const actions = makeActions();
    renderCard(
      makeCard("eval_report", {
        version_id: "v_1",
        verdict: "pass",
        hard_checks: { console_errors: 0, page_errors: 0 },
        checks: [
          { item: "首页可访问", result: "pass", evidence: "GET / 返回 200" },
          { item: "移动端布局", result: "fail", reason: "390px 下横向溢出" },
          { item: "对比度", result: "uncertain", evidence: "未实测色板" },
        ],
        evidence: ["构建日志 build-5 通过"],
      }),
      actions,
      { version: VERSION },
    );

    expect(screen.getByText("验收报告 · V1")).toBeInTheDocument();
    expect(screen.getByTestId("eval-verdict")).toHaveTextContent("结论：通过");
    expect(screen.getByText("console_errors:")).toBeInTheDocument();
    const items = screen.getAllByTestId("eval-check");
    expect(items.map((item) => item.getAttribute("data-result"))).toEqual(["pass", "fail", "uncertain"]);
    expect(within(items[0]).getByText("GET / 返回 200")).toBeInTheDocument();
    expect(within(items[1]).getByText("390px 下横向溢出")).toBeInTheDocument();
    expect(screen.getByText("证据（1）")).toBeInTheDocument();
    fireEvent.click(screen.getByText("打开预览"));
    expect(actions.openPreview).toHaveBeenCalledWith("v_1");
  });
});

describe("system_problem card", () => {
  it("retries, dismisses and handles errors/terminal states", async () => {
    const actions = makeActions();
    const { unmount } = renderCard(
      makeCard("system_problem", {
        title: "构建失败",
        detail: "vite build 退出码 1",
        retryable: true,
        retry_target: "build:v_1",
      }),
      actions,
    );
    expect(screen.getByText("构建失败")).toBeInTheDocument();
    expect(screen.getByText("vite build 退出码 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() =>
      expect(actions.cardAction).toHaveBeenCalledWith("card_system_problem", "retry", {
        retry_target: "build:v_1",
      }),
    );
    expect(await screen.findByText(/已请求重试/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "忽略" }));
    await waitFor(() =>
      expect(actions.cardAction).toHaveBeenCalledWith("card_system_problem", "dismiss", {}),
    );
    unmount();

    const failing = makeActions({
      cardAction: vi.fn().mockRejectedValue(
        new ApiError({ status: 422, code: "card_action_not_supported", message: "nope" }),
      ),
    });
    renderCard(
      makeCard("system_problem", { title: "不可重试", detail: "破坏了依赖", retryable: false }),
      failing,
    );
    expect(screen.queryByRole("button", { name: "重试" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "忽略" }));
    expect(await screen.findByText("该卡片不支持这个动作。")).toBeInTheDocument();
  });

  it("hides actions when dismissed", () => {
    renderCard(
      makeCard("system_problem", { title: "已忽略的问题", detail: "x" }, { state: "dismissed" }),
      makeActions(),
    );
    expect(screen.queryByRole("button", { name: "忽略" })).not.toBeInTheDocument();
    expect(screen.getByText("该问题已关闭。")).toBeInTheDocument();
  });
});

describe("suggestion_chips card", () => {
  it("sends the chip prompt and reports failures", async () => {
    const actions = makeActions();
    const { unmount } = renderCard(
      makeCard("suggestion_chips", {
        suggestions: ["加一个营业时间区块", { label: "做英文版", prompt: "增加英文版页面" }],
      }),
      actions,
    );
    fireEvent.click(screen.getByRole("button", { name: "做英文版" }));
    await waitFor(() => expect(actions.sendMessage).toHaveBeenCalledWith("增加英文版页面"));
    expect(await screen.findByText("已发送：做英文版")).toBeInTheDocument();
    unmount();

    const failing = makeActions({
      sendMessage: vi.fn().mockRejectedValue(
        new ApiError({ status: 409, code: "message_queue_full", message: "full" }),
      ),
    });
    renderCard(makeCard("suggestion_chips", { suggestions: ["重试一下"] }), failing);
    fireEvent.click(screen.getByRole("button", { name: "重试一下" }));
    expect(await screen.findByText(/排队消息已达上限/)).toBeInTheDocument();
  });
});

describe("approval card", () => {
  const payload = {
    title: "把预约表单接入项目数据",
    blast_radius: "影响范围：新增 bookings 集合；访客提交后写入一条记录。",
    actions: [
      { id: "approve", label: "批准", style: "primary" },
      { id: "always_allow", label: "总是允许" },
      { id: "deny", label: "拒绝", style: "danger" },
    ],
    evidence: ["来自工单「到店预约表单」"],
  };

  it("shows blast radius on the first line and submits approve/always_allow/deny with optional note", async () => {
    const actions = makeActions();
    renderCard(makeCard("approval", payload, { request_id: "r_1" }), actions, {
      request: APPROVAL_REQUEST,
    });
    const blast = screen.getByTestId("approval-blast-radius");
    expect(blast).toHaveTextContent("影响范围：新增 bookings 集合；访客提交后写入一条记录。");
    expect(screen.getByText("来自工单「到店预约表单」")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("审批备注"), { target: { value: "同意，注意校验" } });
    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(actions.respond).toHaveBeenCalledWith("r_1", "approve", "同意，注意校验"),
    );
    expect(await screen.findByText("已提交：批准")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "总是允许" }));
    await waitFor(() => expect(actions.respond).toHaveBeenCalledWith("r_1", "always_allow", "同意，注意校验"));
    fireEvent.click(screen.getByRole("button", { name: "拒绝" }));
    await waitFor(() => expect(actions.respond).toHaveBeenCalledWith("r_1", "deny", "同意，注意校验"));
  });

  it("handles idempotent, already-answered and expired states", async () => {
    const idempotent = makeActions({
      respond: vi.fn().mockResolvedValue({
        request: { id: "r_1", status: "answered" },
        card: { id: "card_approval", state: "answered" },
        accepted: true,
        idempotent: true,
      }),
    });
    const { unmount } = renderCard(makeCard("approval", payload, { request_id: "r_1" }), idempotent, {
      request: APPROVAL_REQUEST,
    });
    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    expect(await screen.findByText(/重复提交已幂等忽略/)).toBeInTheDocument();
    unmount();

    const failing = makeActions({
      respond: vi.fn().mockRejectedValue(
        new ApiError({ status: 409, code: "request_already_answered", message: "already answered" }),
      ),
    });
    const second = renderCard(makeCard("approval", payload, { request_id: "r_1" }), failing, {
      request: APPROVAL_REQUEST,
    });
    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    expect(await screen.findByText(/该请求已被回答/)).toBeInTheDocument();
    second.unmount();

    const expired = renderCard(makeCard("approval", payload, { request_id: "r_1", state: "expired" }), makeActions(), {
      request: { ...APPROVAL_REQUEST, status: "expired" },
    });
    expect(expired.queryByRole("button", { name: "批准" })).not.toBeInTheDocument();
    expect(screen.getByText("请求已过期，无法再响应。")).toBeInTheDocument();
    expired.unmount();

    renderCard(makeCard("approval", payload, { request_id: "r_1", state: "answered" }), makeActions(), {
      request: { ...APPROVAL_REQUEST, status: "answered" },
    });
    expect(screen.queryByRole("button", { name: "批准" })).not.toBeInTheDocument();
    expect(screen.getByText("已响应，等待 Agent 继续执行。")).toBeInTheDocument();
  });

  it("reports a missing request_id instead of posting", async () => {
    const actions = makeActions();
    renderCard(makeCard("approval", payload), actions);
    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    expect(await screen.findByText(/缺少 request_id/)).toBeInTheDocument();
    expect(actions.respond).not.toHaveBeenCalled();
  });
});

describe("question card", () => {
  const payload = {
    title: "确认页面与风格",
    questions: [
      { id: "color", text: "主色", type: "single", options: ["陶土橙", "墨绿"] },
      {
        id: "pages",
        question: "需要哪些页面",
        type: "multiple",
        options: [
          { value: "menu", label: "菜单" },
          { value: "booking", label: "预约" },
        ],
      },
      { id: "note", label: "补充说明", required: false },
    ],
  };

  it("validates required answers and submits single/multi/free-text values", async () => {
    const actions = makeActions();
    renderCard(makeCard("question", payload, { request_id: "r_q" }), actions);
    fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
    expect(await screen.findByText("请回答：主色")).toBeInTheDocument();
    expect(actions.respond).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText("陶土橙"));
    fireEvent.click(screen.getByLabelText("预约"));
    fireEvent.change(screen.getByLabelText("补充说明"), { target: { value: "预约需要日期" } });
    fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
    await waitFor(() =>
      expect(actions.respond).toHaveBeenCalledWith("r_q", "answer", {
        color: "陶土橙",
        pages: ["booking"],
        note: "预约需要日期",
      }),
    );
    expect(await screen.findByText(/已回答/)).toBeInTheDocument();
  });

  it("handles a single text question and expiry errors", async () => {
    const expired = makeActions({
      respond: vi.fn().mockRejectedValue(
        new ApiError({ status: 410, code: "request_expired", message: "expired" }),
      ),
    });
    const { unmount } = renderCard(
      makeCard("question", { title: "标题", questions: [{ id: "q1", text: "页面主题" }] }, { request_id: "r_q" }),
      expired,
    );
    fireEvent.change(screen.getByLabelText("页面主题"), { target: { value: "山野咖啡" } });
    fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
    await waitFor(() => expect(expired.respond).toHaveBeenCalledWith("r_q", "answer", "山野咖啡"));
    expect(await screen.findByText("该请求已过期，无法再响应。")).toBeInTheDocument();
    unmount();

    renderCard(
      makeCard("question", payload, { request_id: "r_q", state: "answered" }),
      makeActions(),
    );
    expect(screen.queryByRole("button", { name: "提交回答" })).not.toBeInTheDocument();
    expect(screen.getByText("已响应，等待 Agent 继续执行。")).toBeInTheDocument();
  });
});

describe("connector_auth card", () => {
  it("shows toolkit/status/connect link and responds complete/cancel", async () => {
    const actions = makeActions();
    const card = makeCard(
      "connector_auth",
      {
        toolkit: "gmail",
        display_name: "Gmail",
        connect_url: "https://accounts.example.com/oauth?state=abc",
        status: "pending",
      },
      { request_id: "r_oauth" },
    );
    renderCard(card, actions);
    expect(screen.getByText("Gmail")).toBeInTheDocument();
    expect(screen.getByText("gmail")).toBeInTheDocument();
    expect(screen.getByText("待授权")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /打开授权页面/ });
    expect(link).toHaveAttribute("href", "https://accounts.example.com/oauth?state=abc");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");

    fireEvent.click(screen.getByRole("button", { name: "我已完成连接" }));
    await waitFor(() => expect(actions.respond).toHaveBeenCalledWith("r_oauth", "complete", undefined));
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    await waitFor(() => expect(actions.respond).toHaveBeenCalledWith("r_oauth", "cancel", undefined));
  });

  it("polls pending OAuth status and reflects callback completion from request state", async () => {
    vi.useFakeTimers();
    try {
      const refreshRequest = vi.fn().mockResolvedValue({
        ...APPROVAL_REQUEST,
        id: "r_oauth",
        kind: "oauth",
        status: "answered",
      });
      const actions = makeActions({ refreshRequest });
      const payload = {
        toolkit: "gmail",
        display_name: "Gmail",
        connect_url: "https://accounts.example.com/oauth?state=abc",
        status: "pending",
      };
      const { rerender, unmount } = renderCard(
        makeCard("connector_auth", payload, { request_id: "r_oauth" }),
        actions,
      );
      expect(screen.getByTestId("connector-status")).toHaveTextContent("待授权");
      await act(async () => {
        vi.advanceTimersByTime(4000);
        await Promise.resolve();
      });
      expect(refreshRequest).toHaveBeenCalledWith("r_oauth");

      rerender(
        <CardView
          card={makeCard("connector_auth", payload, { request_id: "r_oauth", state: "completed" })}
          actions={actions}
          projectId="demo"
          conversationId="c_1"
          request={{ ...APPROVAL_REQUEST, id: "r_oauth", kind: "oauth", status: "answered" }}
        />,
      );
      expect(screen.getByTestId("connector-status")).toHaveTextContent("已连接");
      expect(screen.queryByRole("button", { name: "我已完成连接" })).not.toBeInTheDocument();
      expect(screen.getByText(/连接器已授权完成/)).toBeInTheDocument();
      unmount();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("tool_result / schedule_created cards", () => {
  it("renders compact summaries, detail, error, duration and schedule link", () => {
    const { unmount } = renderCard(
      makeCard("tool_result", {
        tool: "web_search",
        ok: true,
        summary: "找到 3 条结果",
        detail: "来源：mock 搜索",
        duration_ms: 1280,
      }),
      makeActions(),
    );
    expect(screen.getByText("工具结果 · web_search")).toBeInTheDocument();
    expect(screen.getByText("找到 3 条结果")).toBeInTheDocument();
    expect(screen.getByText("来源：mock 搜索")).toBeInTheDocument();
    expect(screen.getByText("耗时 1.3s")).toBeInTheDocument();
    unmount();

    const failed = renderCard(
      makeCard("tool_result", {
        tool: "shell",
        ok: false,
        summary: "命令失败",
        error: { code: "exit_1", message: "exit code 1" },
      }),
      makeActions(),
    );
    expect(screen.getByText("执行失败")).toBeInTheDocument();
    expect(screen.getByText("exit code 1")).toBeInTheDocument();
    failed.unmount();

    renderCard(
      makeCard("schedule_created", {
        schedule_id: "sch_1",
        title: "每日竞品简报",
        next_run_at: "2026-12-29T01:00:00Z",
        enabled: true,
      }),
      makeActions(),
    );
    expect(screen.getByText("每日竞品简报")).toBeInTheDocument();
    expect(screen.getByText("sch_1")).toBeInTheDocument();
    expect(screen.getByTestId("schedule-next-run")).toHaveTextContent("下次运行：");
    expect(screen.getByRole("link", { name: "查看定时任务" })).toHaveAttribute("href", "/schedules");
  });
});
