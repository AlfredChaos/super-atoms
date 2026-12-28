import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "@/App";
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
import { installFetch, jsonResponse, sseHelloFrame, sseResponse } from "./mock-api";

function installDefaultApi() {
  return installFetch((request) => {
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
      return jsonResponse({ items: [CONVERSATION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/issues`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/agents`) {
      return jsonResponse({ items: [] });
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
    if (method === "GET" && path === `/api/conversations/${CONVERSATION_ID}/messages`) {
      return jsonResponse({ items: MESSAGES, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/events`) {
      return sseResponse([sseHelloFrame(PROJECT_ID, 10)], { keepOpen: true });
    }
    return undefined;
  });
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

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AppShell routing (S1 workbench)", () => {
  it("bootstraps, renders the three-column workspace shell, real overview and the four workspace tabs (no timeline tab)", async () => {
    installDefaultApi();
    renderAt(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("app-shell")).toBeInTheDocument();
    expect(screen.queryByTestId("narrow-shell")).not.toBeInTheDocument();
    expect(screen.queryByTestId("narrow-fallback")).not.toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "主导航" });
    for (const label of ["首页", "项目", "定时", "智能体", "技能"]) {
      expect(within(nav).getByText(label)).toBeInTheDocument();
    }

    expect(await screen.findByTestId("chat-pane")).toBeInTheDocument();
    expect(screen.getByTestId("workspace-pane")).toBeInTheDocument();

    const tabs = within(screen.getByTestId("workspace-tabs")).getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["概要", "预览", "画布", "文件"]);
    expect(screen.queryByRole("tab", { name: "时间线" })).not.toBeInTheDocument();

    await waitFor(() => expect(screen.getByTestId("overview-tab")).toBeInTheDocument());
    expect(await screen.findByText("山野咖啡 · 品牌官网", { selector: "p" })).toBeInTheDocument();
    expect(await screen.findByTestId("bot-milo")).toHaveAttribute("data-bot-state", "idle");
    expect(await screen.findByTestId("bot-nova")).toHaveAttribute("data-bot-state", "working");

    // Real chat timeline from REST snapshot (admission decision cards stay hidden).
    expect(await screen.findByText("收到，已接收为交付任务，Nova 开始搭建页面。")).toBeInTheDocument();
    expect(screen.queryByTestId("card-decision")).not.toBeInTheDocument();
    expect(await screen.findByTestId("card-preview")).toBeInTheDocument();

    // Global nav project list from GET /api/projects.
    expect(await within(screen.getByTestId("nav-project-list")).findByText("山野咖啡 · 品牌官网")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "预览" }));
    await waitFor(() => expect(screen.getByTestId("preview-tab")).toBeInTheDocument());
    expect(await screen.findByTestId("preview-iframe")).toHaveAttribute(
      "src",
      VERSION.preview_url,
    );
  });

  it("splits project detail (/projects/:id) and Issues board (/projects/:id/issues) into separate pages", async () => {
    installDefaultApi();
    const view = renderAt(`/projects/${PROJECT_ID}`);
    expect(await screen.findByTestId("project-detail-page")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "山野咖啡 · 品牌官网" })).toBeInTheDocument();
    expect(screen.getByTestId("project-workspace-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace`,
    );
    expect(screen.getByTestId("project-issues-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/issues`,
    );
    expect(screen.getByTestId("project-background")).toBeInTheDocument();
    expect(screen.queryByTestId("issues-board")).not.toBeInTheDocument();
    view.unmount();

    renderAt(`/projects/${PROJECT_ID}/issues`);
    expect(await screen.findByTestId("project-issues-page")).toBeInTheDocument();
    expect(await screen.findByTestId("project-detail-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}`,
    );
    expect(window.location.pathname).toBe(`/projects/${PROJECT_ID}/issues`);
  });

  it("shows the shared-demo badge on settings only when session.features.demo_shared_owner is true", async () => {
    installFetch((request) => {
      if (request.method === "POST" && request.path === "/api/session/bootstrap") {
        return jsonResponse({
          ...BOOTSTRAP,
          features: { ...SESSION.features, demo_shared_owner: true },
        });
      }
      if (request.method === "GET" && request.path === "/api/session") {
        return jsonResponse({
          ...SESSION,
          features: { ...SESSION.features, demo_shared_owner: true },
        });
      }
      if (request.method === "GET" && request.path === "/api/home") return jsonResponse(HOME);
      if (request.method === "GET" && request.path === "/api/projects") {
        return jsonResponse({ items: [PROJECT], next_cursor: null });
      }
      return undefined;
    });
    const view = renderAt("/settings");
    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
    const badge = await screen.findByTestId("demo-shared-owner-badge");
    expect(badge).toHaveTextContent("演示模式 · 共享身份");
    expect(badge).toHaveAttribute("title", "所有访客共享同一演示身份，内容公开可见");
    view.unmount();
    window.history.pushState({}, "", "/settings");
    vi.unstubAllGlobals();
    installDefaultApi();
    renderAt("/settings");
    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
    expect(screen.queryByTestId("demo-shared-owner-badge")).not.toBeInTheDocument();
  });

  it("renders the compact narrow shell and keyboard-operable slide-over nav below 1024px", async () => {
    installDefaultApi();
    mockViewport(true);
    renderAt("/agents");

    expect(await screen.findByTestId("narrow-shell")).toBeInTheDocument();
    expect(await screen.findByTestId("agents-page")).toBeInTheDocument();
    const toggle = screen.getByTestId("narrow-nav-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("aria-label", "打开导航");

    fireEvent.click(toggle);
    expect(screen.getByTestId("narrow-nav-drawer")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "主导航" })).toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByTestId("narrow-nav-drawer")).not.toBeInTheDocument(),
    );
  });

  it.each([
    ["/", "home-page"],
    ["/projects", "projects-page"],
    [`/projects/${PROJECT_ID}`, "project-detail-page"],
    [`/projects/${PROJECT_ID}/issues`, "project-issues-page"],
    [`/projects/${PROJECT_ID}/workspace`, "workspace-page"],
    ["/schedules", "schedules-page"],
    ["/agents", "agents-page"],
    ["/skills", "skills-page"],
    ["/settings", "settings-page"],
    ["/settings/console", "console-page"],
    ["/settings/eval", "eval-page"],
    ["/settings/connectors", "connectors-page"],
    ["/does-not-exist", "not-found-page"],
  ])("renders route %s", async (route, testId) => {
    installDefaultApi();
    renderAt(route);
    expect(await screen.findByTestId(testId)).toBeInTheDocument();
  });
});
