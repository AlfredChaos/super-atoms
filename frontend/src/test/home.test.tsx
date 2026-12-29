import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import HomePage from "@/pages/HomePage";
import { createQueryClient } from "@/lib/query-client";
import { BOOTSTRAP, HOME, PROJECT, PROJECT_ID, SESSION } from "./fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location-probe">{`${location.pathname}${location.search}`}</div>;
}

function renderHome() {
  const queryClient = createQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/projects/:id" element={<LocationProbe />} />
          <Route path="/projects/:id/workspace" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { queryClient, ...view };
}

const HOME_MESSAGE_RESPONSE = {
  project_id: PROJECT_ID,
  conversation_id: "c_new",
  message: {
    id: "m_new",
    conversation_id: "c_new",
    role: "user",
    status: "queued",
    queue_order: 1,
    content: "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
    attachments: [],
    created_at: "2026-12-28T04:20:00Z",
  },
};

function baseHandler(overrides: { onPostHome?: (request: MockRequest) => Response | Promise<Response> } = {}) {
  return (request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === "/api/home") return jsonResponse(HOME);
    if (method === "POST" && path === "/api/home/messages") {
      if (overrides.onPostHome) return overrides.onPostHome(request);
      return jsonResponse(HOME_MESSAGE_RESPONSE, 202);
    }
    if (method === "POST" && path === "/api/projects") {
      return jsonResponse(
        { ...PROJECT, id: "p_new", name: "春山烘焙 · 新品页", is_default: false },
        201,
      );
    }
    return undefined;
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("HomePage", () => {
  it("renders server suggestions, fills the prompt, supports Enter submit / Shift+Enter newline and navigates to the workspace", async () => {
    const fetchMock = installFetch(baseHandler());
    renderHome();

    expect(await screen.findByTestId("home-page")).toBeInTheDocument();
    expect(await screen.findByText("不与 Bug 鏖战，只与创意同行")).toBeInTheDocument();
    expect(await screen.findByText("由 Milo 接待")).toBeInTheDocument();
    expect(screen.queryByText(/默认项目/)).not.toBeInTheDocument();
    const greeterAvatar = screen
      .getByTestId("home-greeter")
      .querySelector("[data-testid='bot-avatar']");
    expect(greeterAvatar).toHaveAttribute("data-agent", "milo");
    expect(screen.getByTestId("home-title")).toHaveClass("sm:text-[36px]", "font-extrabold");
    expect(screen.getByTestId("home-composer")).toHaveClass("rounded-[22px]");

    const send = screen.getByRole("button", { name: "发送需求" });
    expect(send).toBeDisabled();
    expect(send.className).toContain("disabled:opacity-100");
    // Character counter is intentionally not rendered (limit stays enforced invisibly).
    expect(screen.queryByText(/^\d+\/\d+$/)).not.toBeInTheDocument();
    expect((screen.getByLabelText("描述你想做的产品") as HTMLTextAreaElement).maxLength).toBe(
      SESSION.limits.message_chars,
    );

    const suggestion = await screen.findByRole("button", { name: "做一个咖啡店预约页" });
    fireEvent.click(suggestion);
    const textarea = screen.getByLabelText("描述你想做的产品") as HTMLTextAreaElement;
    expect(textarea.value).toBe("帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单");
    expect(send).toBeEnabled();

    // Shift+Enter must not submit.
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: true });
    expect(fetchCalls(fetchMock).filter(([url]) => url === "/api/home/messages")).toHaveLength(0);

    fireEvent.keyDown(textarea, { key: "Enter" });

    const probe = await screen.findByTestId("location-probe");
    expect(probe).toHaveTextContent(`/projects/${PROJECT_ID}/workspace?conversation=c_new`);

    const messageCall = fetchCalls(fetchMock).find(([url]) => url === "/api/home/messages")!;
    expect(messageCall[1].method).toBe("POST");
    expect(JSON.parse(messageCall[1].body as string)).toEqual({
      content: "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
      conversation_id: null,
    });
    expect(new Headers(messageCall[1].headers).get("Idempotency-Key")).toBeTruthy();
  });

  it("disables the submit button while posting", async () => {
    const deferred = Promise.withResolvers<Response>();
    installFetch(baseHandler({ onPostHome: () => deferred.promise }));
    renderHome();

    const textarea = await screen.findByLabelText("描述你想做的产品");
    fireEvent.change(textarea, { target: { value: "做一个待办清单网页" } });
    const send = screen.getByRole("button", { name: "发送需求" });
    fireEvent.click(send);

    await waitFor(() => expect(send).toBeDisabled());
    expect(textarea).toBeDisabled();
    deferred.resolve(jsonResponse({ ...HOME_MESSAGE_RESPONSE, conversation_id: "c_new2" }, 202));
    expect(await screen.findByTestId("location-probe")).toHaveTextContent(
      `/projects/${PROJECT_ID}/workspace?conversation=c_new2`,
    );
  });

  it("shows the error envelope (code + request_id) and keeps the prompt on failure", async () => {
    installFetch(
      baseHandler({
        onPostHome: () => apiError(409, "message_queue_full", "queue full", "req_queue"),
      }),
    );
    renderHome();

    const textarea = await screen.findByLabelText("描述你想做的产品");
    fireEvent.change(textarea, { target: { value: "继续做一个页面" } });
    fireEvent.click(screen.getByRole("button", { name: "发送需求" }));

    const alert = await screen.findByTestId("home-submit-error");
    expect(alert).toHaveTextContent("排队消息已达上限");
    expect(alert).toHaveTextContent("message_queue_full");
    expect(alert).toHaveTextContent("req_queue");
    expect(screen.queryByTestId("location-probe")).not.toBeInTheDocument();
    expect((textarea as HTMLTextAreaElement).value).toBe("继续做一个页面");
    expect(screen.getByRole("button", { name: "发送需求" })).toBeEnabled();
  });

  it("shows a 401 recovery card and re-bootstraps the session", async () => {
    let homeCalls = 0;
    const fetchMock = installFetch((request) => {
      if (request.path === "/api/session" && request.method === "GET") return jsonResponse(SESSION);
      if (request.path === "/api/home" && request.method === "GET") {
        homeCalls += 1;
        return homeCalls === 1
          ? apiError(401, "unauthenticated", "no owner cookie", "req_unauth")
          : jsonResponse(HOME);
      }
      if (request.path === "/api/session/bootstrap" && request.method === "POST") {
        return jsonResponse(BOOTSTRAP);
      }
      return undefined;
    });
    renderHome();

    expect(await screen.findByTestId("home-unauthenticated")).toBeInTheDocument();
    expect(screen.getByText("匿名会话已失效（401）")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重新建立会话" }));

    expect(await screen.findByRole("button", { name: "做一个咖啡店预约页" })).toBeInTheDocument();
    expect(fetchCalls(fetchMock).some(([url, init]) => url === "/api/session/bootstrap" && init.method === "POST")).toBe(true);
    expect(homeCalls).toBeGreaterThanOrEqual(2);
  });

  it("renders ProviderErrorPage when home reports 503 provider_not_configured", async () => {
    installFetch((request) => {
      if (request.path === "/api/session") return jsonResponse(SESSION);
      if (request.path === "/api/home") {
        return apiError(503, "provider_not_configured", "system default provider missing");
      }
      return undefined;
    });
    renderHome();
    expect(await screen.findByTestId("provider-error-page")).toBeInTheDocument();
    expect(screen.getByText("系统 Provider 尚未配置")).toBeInTheDocument();
  });

  it("creates a project from the new-project entry and navigates to it", async () => {
    const fetchMock = installFetch(baseHandler());
    renderHome();
    await screen.findByRole("button", { name: "做一个咖啡店预约页" });

    fireEvent.click(screen.getByRole("button", { name: /新建项目/ }));
    expect(screen.getByTestId("new-project-form")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "春山烘焙 · 新品页" } });
    fireEvent.click(screen.getByRole("button", { name: "创建项目" }));

    expect(await screen.findByTestId("location-probe")).toHaveTextContent("/projects/p_new");
    const call = fetchCalls(fetchMock).find(([url]) => url === "/api/projects")!;
    expect(call[1].method).toBe("POST");
    expect(JSON.parse(call[1].body as string)).toEqual({ name: "春山烘焙 · 新品页" });
  });
});
