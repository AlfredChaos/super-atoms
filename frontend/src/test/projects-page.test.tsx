import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import ProjectsPage from "@/pages/ProjectsPage";
import { createQueryClient } from "@/lib/query-client";
import type { CreateProjectBody, Project } from "@/lib/types";
import { PROJECT, PROJECT_ID } from "./fixtures";
import { fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

const P2: Project = {
  ...PROJECT,
  id: "p2",
  key: "CS",
  name: "春山烘焙 · 新品页",
  description: "新品展示与预订",
  status: "awaiting_confirm",
  priority: "P2",
  tags: ["烘焙", "官网"],
  is_default: false,
  slug: "chunshan-bakery",
  issue_progress: { total: 4, done: 1, todo: 2, in_progress: 1, in_review: 0 },
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location-probe">{`${location.pathname}${location.search}`}</div>;
}

function installProjectsApi() {
  let projects: Project[] = [PROJECT, P2];
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path, body } = request;
    if (method === "GET" && path === "/api/projects") {
      return jsonResponse({ items: projects, next_cursor: null });
    }
    if (method === "POST" && path === "/api/projects/p2/set-default") {
      projects = projects.map((project) => ({
        ...project,
        is_default: project.id === "p2",
      }));
      return jsonResponse(projects.find((project) => project.id === "p2"));
    }
    if (method === "POST" && path === "/api/projects") {
      const input = body as CreateProjectBody;
      const created: Project = {
        ...PROJECT,
        id: "p_new",
        key: "P3",
        name: input.name ?? "未命名项目 3",
        description: input.description ?? "",
        priority: input.priority ?? "P1",
        tags: input.tags ?? [],
        is_default: false,
        issue_progress: { total: 0, done: 0, todo: 0, in_progress: 0, in_review: 0 },
      };
      projects = [...projects, created];
      return jsonResponse(created, 201);
    }
    return undefined;
  });
  return { fetchMock };
}

function renderProjects() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/projects"]}>
        <Routes>
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/:id" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ProjectsPage", () => {
  it("shows tags and issue progress, and switches the default project", async () => {
    const { fetchMock } = installProjectsApi();
    renderProjects();

    const row1 = await screen.findByTestId(`project-row-${PROJECT_ID}`);
    const row2 = await screen.findByTestId("project-row-p2");
    expect(within(row1).getByText("默认")).toBeInTheDocument();
    expect(within(row1).getByText("1/2")).toBeInTheDocument();
    expect(within(row1).getByText("50%")).toBeInTheDocument();
    expect(within(row1).getByText("官网")).toBeInTheDocument();
    expect(within(row2).getByText("烘焙")).toBeInTheDocument();
    expect(within(row2).getByText("1/4")).toBeInTheDocument();
    expect(within(row2).getByText("待确认")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("设 春山烘焙 · 新品页 为默认项目"));

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/projects/p2/set-default" && init.method === "POST",
      );
      expect(call).toBeTruthy();
    });
    await waitFor(() => {
      expect(within(screen.getByTestId("project-row-p2")).getByText("默认")).toBeInTheDocument();
    });
    expect(within(screen.getByTestId(`project-row-${PROJECT_ID}`)).queryByText("默认")).not.toBeInTheDocument();
    expect(screen.getByLabelText(`设 ${PROJECT.name} 为默认项目`)).toBeInTheDocument();
  });

  it("validates the new-project form with Zod and posts priority/tags before navigating to the workspace", async () => {
    const { fetchMock } = installProjectsApi();
    renderProjects();

    fireEvent.click(await screen.findByRole("button", { name: "新建项目" }));
    const form = await screen.findByTestId("projects-create-form");

    fireEvent.change(within(form).getByLabelText("项目名称"), {
      target: { value: "x".repeat(121) },
    });
    fireEvent.click(within(form).getByRole("button", { name: "创建项目" }));
    expect(await within(form).findByText("项目名称最多 120 字符")).toBeInTheDocument();
    expect(
      fetchCalls(fetchMock).filter(([url, init]) => url === "/api/projects" && init.method === "POST"),
    ).toHaveLength(0);

    fireEvent.change(within(form).getByLabelText("项目名称"), {
      target: { value: "周末市集 · 报名页" },
    });
    fireEvent.change(within(form).getByLabelText("项目简介"), {
      target: { value: "活动报名与名单管理" },
    });
    fireEvent.change(within(form).getByLabelText("项目优先级"), {
      target: { value: "P0" },
    });
    fireEvent.change(within(form).getByLabelText("项目标签"), {
      target: { value: "活动，官网，活动" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "创建项目" }));

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/projects" && init.method === "POST",
      );
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({
        name: "周末市集 · 报名页",
        description: "活动报名与名单管理",
        priority: "P0",
        tags: ["活动", "官网"],
      });
      expect(new Headers(call![1].headers).get("Idempotency-Key")).toBeTruthy();
    });
    expect(await screen.findByTestId("location-probe")).toHaveTextContent("/projects/p_new");
  });
});
