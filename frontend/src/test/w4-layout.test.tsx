import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: () => ({ update: () => undefined, destroy: () => undefined }),
}));

import App from "@/App";
import {
  LAYOUT_STORAGE_KEYS,
  RIGHT_PANE_MAX_WIDTH,
  RIGHT_PANE_MIN_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  clampRightPaneWidth,
  clampSidebarWidth,
} from "@/lib/layout";
import { useProjectEvents } from "@/lib/sse-store";
import type { Conversation } from "@/lib/types";
import {
  BOOTSTRAP,
  CARDS,
  CONVERSATION,
  CONVERSATION_ID,
  HOME,
  MESSAGES,
  OVERVIEW,
  PROJECT,
  PROJECT_ID,
  PUBLISH_STATE,
  SESSION,
  VERSION,
} from "./fixtures";
import {
  apiError,
  fetchCalls,
  installFetch,
  jsonResponse,
  sseHelloFrame,
  sseResponse,
  type MockRequest,
} from "./mock-api";

const SECOND_CONVERSATION: Conversation = {
  ...CONVERSATION,
  id: "c_2",
  title: "菜单改版",
  thread_key: "c_2",
};

interface ApiOptions {
  conversations?: Conversation[];
  createError?: boolean;
}

function installApi(options: ApiOptions = {}) {
  let conversations = options.conversations ? [...options.conversations] : [CONVERSATION];
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "POST" && path === "/api/session/bootstrap") return jsonResponse(BOOTSTRAP);
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === "/api/home") return jsonResponse(HOME);
    if (method === "GET" && path === "/api/projects") {
      return jsonResponse({ items: [PROJECT], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) return jsonResponse(PROJECT);
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: conversations, next_cursor: null });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      if (options.createError) return apiError(500, "internal_error", "服务器错误");
      const created: Conversation = {
        ...CONVERSATION,
        id: "c_new",
        title: "新会话",
        thread_key: "c_new",
        last_message_at: "2026-12-28T05:00:00Z",
      };
      conversations = [created, ...conversations];
      return jsonResponse(created, 201);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/cards`) {
      return jsonResponse({ items: CARDS, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: [VERSION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/publish`) {
      return jsonResponse(PUBLISH_STATE);
    }
    if (method === "GET" && path.startsWith("/api/conversations/") && path.endsWith("/messages")) {
      const items = path.includes(CONVERSATION_ID) ? MESSAGES : [];
      return jsonResponse({ items, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/events`) {
      return sseResponse([sseHelloFrame(PROJECT_ID, 10)], { keepOpen: true });
    }
    return undefined;
  });
  return fetchMock;
}

function renderAt(route: string) {
  window.history.pushState({}, "", route);
  return render(<App />);
}

function mockViewport(narrow: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    matches: narrow && query.includes("max-width: 1023px"),
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

beforeEach(() => {
  window.localStorage.clear();
  useProjectEvents.getState().resetForProject(PROJECT_ID);
});

afterEach(() => {
  window.localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("W4-2 settings hub", () => {
  it("serves /settings with 控制台 default, switches tabs, and keeps nav free of 工作区 links", async () => {
    installApi();
    renderAt("/settings");

    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
    const tablist = screen.getByRole("tablist", { name: "设置分区" });
    expect(within(tablist).getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "控制台",
      "评测",
      "连接器",
    ]);
    expect(await screen.findByTestId("console-page")).toBeInTheDocument();
    expect(screen.getByTestId("settings-tab-console")).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("设置");

    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).queryByText("工作区")).not.toBeInTheDocument();
    for (const label of ["控制台", "评测", "连接器"]) {
      expect(within(nav).queryByRole("link", { name: label })).not.toBeInTheDocument();
    }

    fireEvent.click(screen.getByTestId("settings-tab-eval"));
    expect(await screen.findByTestId("eval-page")).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe("/settings/eval"));
    expect(screen.getByTestId("settings-tab-eval")).toHaveAttribute("aria-selected", "true");

    fireEvent.click(screen.getByTestId("settings-tab-connectors"));
    expect(await screen.findByTestId("connectors-page")).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe("/settings/connectors"));
    expect(screen.getByTestId("settings-tab-connectors")).toHaveAttribute("aria-selected", "true");
  });

  it.each([
    ["/console", "/settings/console", "console-page", "console"],
    ["/eval", "/settings/eval", "eval-page", "eval"],
    ["/connectors", "/settings/connectors", "connectors-page", "connectors"],
  ])("redirects legacy route %s to %s", async (legacy, expectedPath, testId, section) => {
    installApi();
    renderAt(legacy);

    expect(await screen.findByTestId(testId)).toBeInTheDocument();
    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe(expectedPath));
    expect(screen.getByTestId(`settings-tab-${section}`)).toHaveAttribute("aria-selected", "true");
  });

  it("links the owner gear to /settings with an active state on settings routes", async () => {
    installApi();
    renderAt("/");

    const gear = await screen.findByRole("link", { name: "设置" });
    expect(gear).toHaveAttribute("href", "/settings");
    expect(gear).not.toHaveAttribute("aria-current");

    fireEvent.click(gear);
    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe("/settings"));
    expect(screen.getByRole("link", { name: "设置" })).toHaveAttribute("aria-current", "page");
  });
});

describe("W4-2 layout controls", () => {
  it("collapses the left sidebar into a usable icon rail and persists the state", async () => {
    installApi();
    const view = renderAt("/");

    expect(await screen.findByTestId("home-page")).toBeInTheDocument();
    const aside = screen.getByRole("complementary", { name: "全局导航" });
    expect(screen.getByTestId("nav-projects-dot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "折叠侧边栏" }));

    const expand = await screen.findByRole("button", { name: "展开侧边栏" });
    expect(expand).toBeInTheDocument();
    expect(aside).toHaveStyle({ width: "64px" });
    expect(window.localStorage.getItem(LAYOUT_STORAGE_KEYS.sidebarCollapsed)).toBe("true");
    expect(screen.queryByRole("button", { name: "折叠侧边栏" })).not.toBeInTheDocument();
    expect(within(aside).getByRole("link", { name: "首页" })).toBeInTheDocument();
    expect(within(aside).getByRole("link", { name: "设置" })).toBeInTheDocument();
    const collapsedProject = await within(aside).findByRole("link", {
      name: "山野咖啡 · 品牌官网",
    });
    expect(collapsedProject).toHaveAttribute("title", expect.stringContaining("山野咖啡 · 品牌官网"));
    fireEvent.focus(collapsedProject);
    expect(await screen.findByRole("tooltip")).toHaveTextContent("山野咖啡 · 品牌官网");

    view.unmount();
    renderAt("/");
    expect(await screen.findByRole("button", { name: "展开侧边栏" })).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "全局导航" })).toHaveStyle({
      width: "64px",
    });

    fireEvent.click(screen.getByRole("button", { name: "展开侧边栏" }));
    expect(await screen.findByRole("button", { name: "折叠侧边栏" })).toBeInTheDocument();
    expect(window.localStorage.getItem(LAYOUT_STORAGE_KEYS.sidebarCollapsed)).toBe("false");
  });

  it("clamps sidebar and right pane widths to sensible bounds", () => {
    expect(clampSidebarWidth(10)).toBe(SIDEBAR_MIN_WIDTH);
    expect(clampSidebarWidth(999)).toBe(SIDEBAR_MAX_WIDTH);
    expect(clampSidebarWidth(260)).toBe(260);
    expect(clampRightPaneWidth(100)).toBe(RIGHT_PANE_MIN_WIDTH);
    expect(clampRightPaneWidth(9999)).toBe(RIGHT_PANE_MAX_WIDTH);
    expect(clampRightPaneWidth(500, 800)).toBe(480);
    expect(clampRightPaneWidth(500, 500)).toBe(RIGHT_PANE_MIN_WIDTH);
  });

  it("collapses, expands and maximizes the right pane and persists the state", async () => {
    installApi();
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("chat-pane")).toBeInTheDocument();
    expect(await screen.findByTestId("workspace-pane")).toHaveAttribute("data-state", "open");
    expect(screen.getByTestId("chat-pane")).toHaveAttribute("data-chat-width", "contained");
    expect(screen.getByTestId("chat-timeline-inner")).toHaveClass("max-w-[640px]");
    expect(screen.getByTestId("chat-composer-inner")).toHaveClass("max-w-[640px]");

    fireEvent.click(screen.getByRole("button", { name: "最大化工作区" }));
    await waitFor(() =>
      expect(screen.getByTestId("workspace-pane")).toHaveAttribute("data-state", "maximized"),
    );
    expect(screen.getByRole("button", { name: "还原工作区" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "还原工作区" }));
    await waitFor(() =>
      expect(screen.getByTestId("workspace-pane")).toHaveAttribute("data-state", "open"),
    );

    fireEvent.click(screen.getByRole("button", { name: "折叠侧栏" }));
    await waitFor(() =>
      expect(screen.queryByTestId("workspace-pane")).not.toBeInTheDocument(),
    );
    const expandButton = screen.getByRole("button", { name: "展开侧栏" });
    expect(expandButton).toBeInTheDocument();
    expect(expandButton.className).not.toMatch(/\bborder\b|\bbg-card\b|\bshadow-/);
    expect(expandButton).toHaveClass("size-7");
    expect(screen.getByTestId("chat-pane")).toBeInTheDocument();
    expect(screen.getByTestId("chat-pane")).toHaveAttribute("data-chat-width", "full");
    expect(screen.getByTestId("chat-timeline-inner")).not.toHaveClass("max-w-[640px]");
    expect(screen.getByTestId("chat-composer-inner")).not.toHaveClass("max-w-[640px]");
    await waitFor(() =>
      expect(window.localStorage.getItem(LAYOUT_STORAGE_KEYS.rightPaneState)).toBe(
        JSON.stringify("collapsed"),
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "展开侧栏" }));
    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "展开侧栏" })).not.toBeInTheDocument();
  });

  it("keeps the narrow layout usable even when the desktop right pane was collapsed", async () => {
    window.localStorage.setItem(
      LAYOUT_STORAGE_KEYS.rightPaneState,
      JSON.stringify("collapsed"),
    );
    installApi();
    mockViewport(true);
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("narrow-shell")).toBeInTheDocument();
    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "展开侧栏" })).not.toBeInTheDocument();
  });

  it("shows the EventsBadge in the workspace header only when the event stream degrades", async () => {
    installApi();
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    const pane = await screen.findByTestId("workspace-pane");
    await waitFor(() => expect(useProjectEvents.getState().connection).toBe("open"));
    const header = pane.querySelector("header");
    expect(header).not.toBeNull();
    expect(within(header as HTMLElement).queryByTestId("events-badge")).not.toBeInTheDocument();
    expect(within(header as HTMLElement).queryByText(/实时/)).not.toBeInTheDocument();

    act(() => {
      useProjectEvents.getState().setConnection("closed");
    });
    const badge = await within(header as HTMLElement).findByTestId("events-badge");
    expect(badge).toHaveTextContent("连接已断开");
    expect(badge).toHaveAttribute("data-connection", "closed");
    expect(within(header as HTMLElement).queryByText(/实时/)).not.toBeInTheDocument();
  });
});

describe("W4-2 project conversation tree", () => {
  it("expands a project independently of navigation and highlights the active conversation", async () => {
    installApi({ conversations: [CONVERSATION, SECOND_CONVERSATION] });
    renderAt("/");

    expect(await screen.findByTestId("home-page")).toBeInTheDocument();
    const group = await screen.findByTestId(`nav-project-${PROJECT_ID}`);
    const toggle = within(group).getByTestId(`project-toggle-${PROJECT_ID}`);
    await waitFor(() => expect(within(group).getByText("2 个对话")).toBeInTheDocument());
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(within(group).queryByRole("link", { name: "主聊天" })).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(window.location.pathname).toBe("/");
    const mainLink = await within(group).findByRole("link", { name: "主聊天" });
    expect(mainLink).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace?conversation=${CONVERSATION_ID}`,
    );
    const secondLink = within(group).getByRole("link", { name: "菜单改版" });
    expect(secondLink).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace?conversation=c_2`,
    );

    fireEvent.click(secondLink);
    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();
    await waitFor(() => expect(window.location.search).toBe("?conversation=c_2"));
    const activeSecond = await within(
      screen.getByTestId(`nav-project-${PROJECT_ID}`),
    ).findByRole("link", { name: "菜单改版" });
    expect(activeSecond).toHaveAttribute("aria-current", "page");
  });

  it("creates a conversation with POST + Idempotency-Key, refreshes the tree and navigates", async () => {
    const fetchMock = installApi({ conversations: [CONVERSATION] });
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();
    const group = await screen.findByTestId(`nav-project-${PROJECT_ID}`);
    fireEvent.click(within(group).getByRole("button", { name: "新建会话" }));

    await waitFor(() => {
      const post = fetchCalls(fetchMock).find(
        ([url, init]) =>
          url === `/api/projects/${PROJECT_ID}/conversations` && init.method === "POST",
      );
      expect(post).toBeTruthy();
      const headers = new Headers(post?.[1].headers);
      expect(headers.get("Idempotency-Key")).toBeTruthy();
    });
    await waitFor(() => expect(window.location.search).toBe("?conversation=c_new"));
    expect(window.location.pathname).toBe(`/projects/${PROJECT_ID}/workspace`);
    expect(
      await within(screen.getByTestId(`nav-project-${PROJECT_ID}`)).findByRole("link", {
        name: "新会话",
      }),
    ).toBeInTheDocument();
  });

  it("surfaces conversation creation errors inline without navigating", async () => {
    installApi({ conversations: [CONVERSATION], createError: true });
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();
    const group = await screen.findByTestId(`nav-project-${PROJECT_ID}`);
    fireEvent.click(within(group).getByRole("button", { name: "新建会话" }));

    expect(await within(group).findByRole("status")).toHaveTextContent("服务器错误");
    expect(window.location.search).toBe("");
    expect(screen.getByTestId("workspace-pane")).toBeInTheDocument();
  });
});
