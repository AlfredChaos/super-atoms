import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: () => ({ update: () => undefined, destroy: () => undefined }),
}));

import App from "@/App";

function renderAt(route: string) {
  window.history.pushState({}, "", route);
  return render(<App />);
}

describe("AppShell routing", () => {
  it("renders the three-column workspace shell with nav, chat, and the four workspace tabs (no timeline tab)", async () => {
    renderAt("/projects/demo");

    expect(await screen.findByTestId("app-shell")).toBeInTheDocument();
    expect(screen.getByTestId("narrow-fallback")).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "主导航" });
    for (const label of ["首页", "项目", "定时", "智能体", "技能"]) {
      expect(within(nav).getByText(label)).toBeInTheDocument();
    }

    expect(await screen.findByTestId("chat-pane")).toBeInTheDocument();
    expect(screen.getByTestId("workspace-pane")).toBeInTheDocument();

    const tabs = within(screen.getByTestId("workspace-tabs")).getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["概要", "预览", "画布", "文件"]);
    expect(screen.queryByRole("tab", { name: "时间线" })).not.toBeInTheDocument();

    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "预览" }));
    expect(await screen.findByTestId("preview-tab")).toBeInTheDocument();
  });

  it.each([
    ["/", "home-page"],
    ["/projects", "projects-page"],
    ["/schedules", "schedules-page"],
    ["/agents", "agents-page"],
    ["/skills", "skills-page"],
    ["/eval", "eval-page"],
    ["/connectors", "connectors-page"],
    ["/does-not-exist", "not-found-page"],
  ])("renders placeholder route %s", async (route, testId) => {
    renderAt(route);
    expect(await screen.findByTestId(testId)).toBeInTheDocument();
  });
});
