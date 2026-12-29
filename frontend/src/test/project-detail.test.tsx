import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import ProjectDetailPage from "@/pages/ProjectDetailPage";
import { createQueryClient } from "@/lib/query-client";
import type { Project } from "@/lib/types";
import { CONVERSATION, CONVERSATION_ID, OVERVIEW, PROJECT, PROJECT_ID } from "./fixtures";
import { fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

function installDetailApi(options: { description?: string } = {}) {
  let project: Project = {
    ...PROJECT,
    ...(options.description !== undefined ? { description: options.description } : {}),
  };
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path, body } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) return jsonResponse(project);
    if (method === "PATCH" && path === `/api/projects/${PROJECT_ID}`) {
      project = { ...project, ...(body as Partial<Project>) };
      return jsonResponse(project);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: [CONVERSATION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/issues`) {
      return jsonResponse({
        items: [
          {
            id: "i1",
            project_id: PROJECT_ID,
            number: 1,
            key: "SA-1",
            title: "初始化",
            description: "",
            status: "done",
            priority: "medium",
            assignee_type: "none",
            assignee_agent_id: null,
            assignee_agent_key: null,
            labels: [],
            estimate: null,
            branch: null,
            acceptance_checklist: [],
            depends_on: [],
            dependents: [],
            blocked: false,
            blocked_by: [],
            active_ticket_id: null,
            created_at: "2026-12-28T04:00:00Z",
            updated_at: "2026-12-28T04:00:00Z",
          },
          {
            id: "i2",
            project_id: PROJECT_ID,
            number: 2,
            key: "SA-2",
            title: "表单",
            description: "",
            status: "todo",
            priority: "medium",
            assignee_type: "none",
            assignee_agent_id: null,
            assignee_agent_key: null,
            labels: [],
            estimate: null,
            branch: null,
            acceptance_checklist: [],
            depends_on: [],
            dependents: [],
            blocked: false,
            blocked_by: [],
            active_ticket_id: null,
            created_at: "2026-12-28T04:00:00Z",
            updated_at: "2026-12-28T04:00:00Z",
          },
        ],
        next_cursor: null,
      });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/events`) {
      return jsonResponse({}, 500);
    }
    return undefined;
  });
  return { fetchMock };
}

function renderDetail() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ProjectDetailPage", () => {
  it("renders header, compact stats strip, conversations and links to workspace / Issues — without the board", async () => {
    installDetailApi();
    renderDetail();

    const header = await screen.findByTestId("project-detail-header");
    expect(header).toHaveTextContent("P1");
    expect(header).not.toHaveTextContent("默认项目");
    expect(screen.getByTestId("project-key")).toHaveTextContent("SA");
    expect(screen.getByTestId("project-meta").children).toHaveLength(6);
    expect(screen.getByTestId("project-tags")).toHaveTextContent("官网");
    expect(screen.getByTestId("project-current-branch")).toHaveTextContent("main");
    expect(screen.getByTestId("project-current-version")).toHaveTextContent(
      "V1 · 已验证 · 自检 5/5",
    );
    expect(screen.getByTestId("project-workspace-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace`,
    );
    expect(screen.getByTestId("project-issues-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/issues`,
    );
    await waitFor(() => expect(screen.getByTestId("issue-progress-text")).toHaveTextContent("1/2"));
    await waitFor(() =>
      expect(screen.getByTestId("issue-distribution")).toHaveTextContent("待办1"),
    );
    const conversationLink = await screen.findByTestId(`project-conversation-${CONVERSATION_ID}`);
    expect(conversationLink).toHaveTextContent("主聊天");
    expect(conversationLink).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace?conversation=${CONVERSATION_ID}`,
    );
    expect(screen.getByTestId("project-background")).toHaveTextContent("菜单展示与到店预约");
    expect(screen.queryByTestId("issues-board")).not.toBeInTheDocument();
    expect(screen.queryByTestId("issues-dag")).not.toBeInTheDocument();
  });

  it("renders an empty background as a single add button and saves long-form edits inline", async () => {
    const longDescription = Array.from(
      { length: 7 },
      (_, index) => `背景第 ${index + 1} 段：说明项目目标、范围、约束与交付背景。`,
    ).join("\n");
    const { fetchMock } = installDetailApi({ description: "" });
    renderDetail();

    const background = await screen.findByTestId("project-background");
    expect(screen.queryByText(/还没有项目背景描述/)).not.toBeInTheDocument();
    fireEvent.click(within(background).getByRole("button", { name: "添加项目背景" }));
    const textarea = within(background).getByLabelText("项目背景描述") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: longDescription } });
    fireEvent.click(within(background).getByRole("button", { name: "保存" }));
    await waitFor(() => {
      const patchCall = fetchCalls(fetchMock).find(
        ([url, init]) => url === `/api/projects/${PROJECT_ID}` && init.method === "PATCH",
      );
      expect(patchCall).toBeTruthy();
      expect(JSON.parse(patchCall![1].body as string)).toEqual({
        description: longDescription,
      });
    });
    expect(await screen.findByText("已保存")).toBeInTheDocument();
    expect(within(background).getByRole("button", { name: "展开全文" })).toBeInTheDocument();
  });
});
