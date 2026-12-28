import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import ProjectIssuesPage from "@/pages/ProjectIssuesPage";
import { createQueryClient } from "@/lib/query-client";
import type {
  AgentSummary,
  Issue,
  IssueCreateBody,
  IssueDependencySummary,
  IssueDetail,
  IssueTicketSummary,
  Project,
} from "@/lib/types";
import { CONVERSATION, CONVERSATION_ID, OVERVIEW, PROJECT, PROJECT_ID } from "./fixtures";
import {
  fetchCalls,
  installFetch,
  jsonResponse,
  sseHelloFrame,
  sseResponse,
  type MockRequest,
} from "./mock-api";

const AGENTS: AgentSummary[] = [
  { id: "a_milo", project_id: PROJECT_ID, key: "milo", name: "Milo", role: "管家" },
  { id: "a_nova", project_id: PROJECT_ID, key: "nova", name: "Nova", role: "编码" },
  { id: "a_pip", project_id: PROJECT_ID, key: "pip", name: "Pip", role: "验收" },
];

function baseIssue(id: string, number: number, overrides: Partial<Issue> = {}): Issue {
  return {
    id,
    project_id: PROJECT_ID,
    number,
    key: `SA-${number}`,
    title: `Issue ${number}`,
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
    ...overrides,
  };
}

function deriveIssue(issue: Issue, all: Issue[]): Issue {
  const blockedBy = issue.depends_on.filter(
    (id) => all.find((item) => item.id === id)?.status !== "done",
  );
  const dependents = all.filter((item) => item.depends_on.includes(issue.id)).map((item) => item.id);
  const tickets = issue.active_ticket_id ? [issue.active_ticket_id] : [];
  return {
    ...issue,
    blocked: blockedBy.length > 0,
    blocked_by: blockedBy,
    dependents,
    active_ticket_id: tickets[0] ?? null,
  };
}

interface ApiState {
  issues: Issue[];
  tickets: Record<string, IssueTicketSummary[]>;
  activeTickets: Record<string, string | null>;
}

function dependenciesFor(issue: Issue, all: Issue[]): IssueDependencySummary[] {
  return issue.depends_on
    .map((id) => all.find((item) => item.id === id))
    .filter((item): item is Issue => Boolean(item))
    .map((dep) => ({ id: dep.id, key: dep.key, title: dep.title, status: dep.status }));
}

function installIssuesApi(options: { description?: string } = {}) {
  let project: Project = {
    ...PROJECT,
    ...(options.description !== undefined ? { description: options.description } : {}),
  };
  const state: ApiState = {
    issues: [
      baseIssue("i1", 1, {
        title: "初始化项目",
        status: "todo",
        assignee_type: "agent",
        assignee_agent_id: "a_nova",
        assignee_agent_key: "nova",
        labels: ["基础"],
        branch: "feat/init",
      }),
      baseIssue("i2", 2, {
        title: "到店预约表单",
        description: "表单与校验",
        status: "todo",
        priority: "high",
        assignee_type: "agent",
        assignee_agent_id: "a_nova",
        assignee_agent_key: "nova",
        labels: ["前端", "表单"],
        estimate: 3,
        branch: "feat/booking-form",
        depends_on: ["i1"],
        acceptance_checklist: [
          { id: "c1", text: "必填校验", done: false },
          { id: "c2", text: "提交反馈", done: false },
        ],
      }),
      baseIssue("i3", 3, {
        title: "菜单视觉",
        status: "in_progress",
        assignee_type: "owner",
        labels: ["视觉"],
      }),
    ],
    tickets: {},
    activeTickets: {},
  };

  function view(issue: Issue): Issue {
    const derived = deriveIssue(issue, state.issues);
    return { ...derived, active_ticket_id: state.activeTickets[issue.id] ?? null };
  }

  function detail(issue: Issue): IssueDetail {
    return {
      ...view(issue),
      tickets: state.tickets[issue.id] ?? [],
      dependencies: dependenciesFor(issue, state.issues),
    };
  }

  function updateIssue(issueId: string, patch: Partial<Issue>): Issue {
    const index = state.issues.findIndex((item) => item.id === issueId);
    if (index === -1) throw new Error(`missing issue ${issueId}`);
    const updated = { ...state.issues[index], ...patch, updated_at: new Date().toISOString() };
    state.issues = state.issues.map((item, itemIndex) => (itemIndex === index ? updated : item));
    return updated;
  }

  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path, search, body } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse(project);
    }
    if (method === "PATCH" && path === `/api/projects/${PROJECT_ID}`) {
      const patch = body as Partial<Project>;
      project = { ...project, ...patch };
      return jsonResponse(project);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/agents`) {
      return jsonResponse({ items: AGENTS });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: [CONVERSATION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/events`) {
      return sseResponse([sseHelloFrame(PROJECT_ID, 0)], { keepOpen: true });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/issues`) {
      if (search.get("view") === "dag") {
        return jsonResponse({
          items: state.issues.map(view),
          layers: [["i1", "i3"], ["i2"]],
          edges: [{ issue_id: "i2", depends_on_issue_id: "i1" }],
          next_cursor: null,
        });
      }
      return jsonResponse({ items: state.issues.map(view), next_cursor: null });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/issues`) {
      const input = body as IssueCreateBody;
      const number = Math.max(...state.issues.map((issue) => issue.number)) + 1;
      const created: Issue = baseIssue(`i_new_${number}`, number, {
        title: input.title,
        description: input.description ?? "",
        priority: input.priority ?? "medium",
        assignee_type: input.assignee_type ?? "none",
        assignee_agent_id: input.assignee_agent_id ?? null,
        assignee_agent_key:
          AGENTS.find((agent) => agent.id === input.assignee_agent_id)?.key ?? null,
        labels: input.labels ?? [],
        estimate: input.estimate ?? null,
        branch: input.branch ?? null,
        depends_on: input.depends_on ?? [],
        acceptance_checklist: (input.acceptance_checklist ?? []).map((item, index) => ({
          id: `c${index + 1}`,
          text: item.text,
          done: Boolean(item.done),
        })),
      });
      state.issues.push(created);
      return jsonResponse(view(created), 201);
    }
    let match = path.match(/^\/api\/issues\/([^/]+)$/);
    if (match && method === "GET") {
      const issue = state.issues.find((item) => item.id === match![1]);
      if (!issue) return jsonResponse({ error: { code: "issue_not_found", message: "missing" }, request_id: "req" }, 404);
      return jsonResponse(detail(issue));
    }
    if (match && method === "PATCH") {
      const issue = state.issues.find((item) => item.id === match![1]);
      if (!issue) return jsonResponse({ error: { code: "issue_not_found", message: "missing" }, request_id: "req" }, 404);
      const patch = body as Partial<Issue>;
      const updated = updateIssue(issue.id, {
        ...(patch.title !== undefined ? { title: patch.title } : {}),
        ...(patch.description !== undefined ? { description: patch.description } : {}),
        ...(patch.status !== undefined ? { status: patch.status } : {}),
        ...(patch.priority !== undefined ? { priority: patch.priority } : {}),
        ...(patch.assignee_type !== undefined ? { assignee_type: patch.assignee_type } : {}),
        ...(patch.assignee_agent_id !== undefined
          ? {
              assignee_agent_id: patch.assignee_agent_id,
              assignee_agent_key:
                AGENTS.find((agent) => agent.id === patch.assignee_agent_id)?.key ?? null,
            }
          : {}),
        ...(patch.labels !== undefined ? { labels: patch.labels } : {}),
        ...(patch.estimate !== undefined ? { estimate: patch.estimate } : {}),
        ...(patch.branch !== undefined ? { branch: patch.branch } : {}),
        ...(patch.acceptance_checklist !== undefined
          ? {
              acceptance_checklist: patch.acceptance_checklist.map((item, index) => ({
                id: item.id ?? `c${index + 1}`,
                text: item.text,
                done: Boolean(item.done),
              })),
            }
          : {}),
      });
      return jsonResponse(view(updated));
    }
    match = path.match(/^\/api\/issues\/([^/]+)\/dependencies$/);
    if (match && method === "POST") {
      const issue = state.issues.find((item) => item.id === match![1]);
      if (!issue) return jsonResponse({ error: { code: "issue_not_found", message: "missing" }, request_id: "req" }, 404);
      const depId =
        body &&
        typeof body === "object" &&
        "depends_on_issue_id" in body &&
        typeof body.depends_on_issue_id === "string"
          ? body.depends_on_issue_id
          : "";
      if (!state.issues.some((item) => item.id === depId)) {
        return jsonResponse({ error: { code: "issue_not_in_project", message: "invalid" }, request_id: "req" }, 422);
      }
      const updated = updateIssue(issue.id, { depends_on: [...issue.depends_on, depId] });
      return jsonResponse(view(updated), 201);
    }
    match = path.match(/^\/api\/issues\/([^/]+)\/dependencies\/([^/]+)$/);
    if (match && method === "DELETE") {
      const issue = state.issues.find((item) => item.id === match![1]);
      if (!issue) return jsonResponse({ error: { code: "issue_not_found", message: "missing" }, request_id: "req" }, 404);
      const depId = match[2];
      const updated = updateIssue(issue.id, {
        depends_on: issue.depends_on.filter((id) => id !== depId),
      });
      return jsonResponse(view(updated));
    }
    match = path.match(/^\/api\/issues\/([^/]+)\/dispatch$/);
    if (match && method === "POST") {
      const issue = state.issues.find((item) => item.id === match![1]);
      if (!issue) return jsonResponse({ error: { code: "issue_not_found", message: "missing" }, request_id: "req" }, 404);
      const ticket: IssueTicketSummary = {
        id: "t_dispatch_1",
        stage: "working",
        outcome: null,
        source_type: "manual",
        created_at: "2026-12-28T05:00:00Z",
      };
      state.tickets[issue.id] = [...(state.tickets[issue.id] ?? []), ticket];
      state.activeTickets[issue.id] = ticket.id;
      updateIssue(issue.id, { status: "in_progress", active_ticket_id: ticket.id });
      return jsonResponse({ event_id: "ev_dispatch_1", issue_id: issue.id, queued: true }, 202);
    }
    return undefined;
  });

  return { state, fetchMock };
}

function renderIssuesPage() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectIssuesPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ProjectIssuesPage", () => {
  it("renders project detail and board, then edits the issue, manages dependencies and dispatches with ticket feedback", async () => {
    const { fetchMock } = installIssuesApi();
    renderIssuesPage();

    const header = await screen.findByTestId("project-detail-header");
    expect(header).toHaveTextContent("SA");
    expect(header).toHaveTextContent("默认项目");
    expect(screen.getByTestId("project-tags")).toHaveTextContent("官网");
    expect(screen.getByTestId("project-current-branch")).toHaveTextContent("main");
    expect(screen.getByTestId("project-current-version")).toHaveTextContent("V1 · verified");
    expect(screen.getByTestId("project-workspace-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace`,
    );
    expect(screen.getByTestId("project-background")).toHaveTextContent("菜单展示与到店预约");
    const conversationLink = await screen.findByTestId(`project-conversation-${CONVERSATION_ID}`);
    expect(conversationLink).toHaveTextContent("主聊天");
    expect(conversationLink).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace?conversation=${CONVERSATION_ID}`,
    );
    expect(await screen.findByTestId("issues-board")).toBeInTheDocument();
    expect(screen.getByTestId("issue-progress-text")).toHaveTextContent("0/3");
    await waitFor(() => expect(screen.getByTestId("issue-distribution")).toHaveTextContent("待办2"));
    expect(screen.getByTestId("issue-distribution")).toHaveTextContent("进行中1");

    const blockedCard = await screen.findByTestId("issue-card-i2");
    expect(within(blockedCard).getByText("阻塞")).toBeInTheDocument();
    expect(within(screen.getByTestId("board-column-todo")).getAllByRole("button")).toHaveLength(2);

    // Open blocked issue drawer: derived blocked banner, dependency, disabled dispatch.
    fireEvent.click(blockedCard);
    expect(await screen.findByTestId("issue-drawer")).toBeInTheDocument();
    expect(await screen.findByTestId("issue-blocked-banner")).toHaveTextContent("已阻塞");
    expect(screen.getByTestId("issue-blocked-banner")).toHaveTextContent("SA-1");
    expect(screen.getByTestId("issue-dependencies")).toHaveTextContent("初始化项目");
    expect(screen.getByRole("button", { name: /派发 Issue/ })).toBeDisabled();

    // Save edited fields via PATCH.
    const titleInput = screen.getByLabelText("Issue 标题");
    fireEvent.change(titleInput, { target: { value: "预约表单 v2" } });
    fireEvent.change(screen.getByLabelText("Issue 优先级"), { target: { value: "low" } });
    fireEvent.click(screen.getByLabelText("验收项完成 1"));
    fireEvent.click(screen.getByRole("button", { name: "保存修改" }));
    await waitFor(() => {
      const patchCall = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/issues/i2" && init.method === "PATCH",
      );
      expect(patchCall).toBeTruthy();
      const patchBody = JSON.parse(patchCall![1].body as string);
      expect(patchBody.title).toBe("预约表单 v2");
      expect(patchBody.priority).toBe("low");
      expect(patchBody.status).toBe("todo");
      expect(patchBody.acceptance_checklist[0]).toMatchObject({ id: "c1", done: true });
    });
    expect(await screen.findByText("已保存")).toBeInTheDocument();

    // Add a dependency and remove the old one.
    fireEvent.change(screen.getByLabelText("添加依赖"), { target: { value: "i3" } });
    fireEvent.click(screen.getByRole("button", { name: "添加依赖" }));
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/issues/i2/dependencies" && init.method === "POST",
      );
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({ depends_on_issue_id: "i3" });
    });
    expect(await screen.findByLabelText("移除依赖 SA-3")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("移除依赖 SA-1"));
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) =>
          url === "/api/issues/i2/dependencies/i1" && init.method === "DELETE",
      );
      expect(call).toBeTruthy();
    });
    await waitFor(() =>
      expect(screen.queryByLabelText("移除依赖 SA-1")).not.toBeInTheDocument(),
    );

    // Close drawer and dispatch an unblocked assigned issue.
    fireEvent.click(screen.getByLabelText("关闭 Issue 抽屉"));
    fireEvent.click(await screen.findByTestId("issue-card-i1"));
    await waitFor(() =>
      expect(screen.getByTestId("issue-drawer")).toHaveTextContent("初始化项目"),
    );
    expect(await screen.findByText("暂无关联 Ticket")).toBeInTheDocument();
    const dispatchButton = screen.getByRole("button", { name: /派发 Issue/ });
    expect(dispatchButton).toBeEnabled();
    fireEvent.click(dispatchButton);
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === "/api/issues/i1/dispatch" && init.method === "POST",
      );
      expect(call).toBeTruthy();
      expect(new Headers(call![1].headers).get("Idempotency-Key")).toBeTruthy();
    });
    expect(await screen.findByTestId("dispatch-success")).toHaveTextContent("ev_dispatch_1");
    const dispatchedTicket = await screen.findByTestId("issue-ticket-t_dispatch_1");
    expect(dispatchedTicket).toHaveTextContent("t_dispatch_1");
    expect(screen.getByTestId("issue-tickets")).toHaveTextContent("执行中");
  });

  it("renders a long project background with expand/collapse and saves inline edits via PATCH", async () => {
    const longDescription = Array.from(
      { length: 7 },
      (_, index) => `背景第 ${index + 1} 段：说明项目目标、范围、约束与交付背景。`,
    ).join("\n");
    const { fetchMock } = installIssuesApi({ description: longDescription });
    renderIssuesPage();

    const background = await screen.findByTestId("project-background");
    expect(background).toHaveTextContent("背景第 1 段");
    expect(background).toHaveTextContent("背景第 7 段");
    const expandButton = within(background).getByRole("button", { name: "展开全文" });
    expect(expandButton).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(expandButton);
    expect(within(background).getByRole("button", { name: "收起" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );

    fireEvent.click(within(background).getByRole("button", { name: "编辑" }));
    const textarea = within(background).getByLabelText("项目背景描述");
    expect((textarea as HTMLTextAreaElement).value).toBe(longDescription);
    const updated = "新的项目背景：目标、范围与约束\n第二行补充说明";
    fireEvent.change(textarea, { target: { value: updated } });
    fireEvent.click(within(background).getByRole("button", { name: "保存" }));

    await waitFor(() => {
      const patchCall = fetchCalls(fetchMock).find(
        ([url, init]) => url === `/api/projects/${PROJECT_ID}` && init.method === "PATCH",
      );
      expect(patchCall).toBeTruthy();
      expect(JSON.parse(patchCall![1].body as string)).toEqual({ description: updated });
    });
    await waitFor(() =>
      expect(screen.getByTestId("project-background")).toHaveTextContent(
        "新的项目背景：目标、范围与约束",
      ),
    );
    expect(screen.getByText("已保存")).toBeInTheDocument();
    expect(screen.queryByLabelText("项目背景描述")).not.toBeInTheDocument();
    expect(screen.getByTestId("project-background")).not.toHaveTextContent("背景第 1 段");
  });

  it("validates the new-issue form and creates an issue assigned to Nova with a dependency", async () => {
    const { fetchMock } = installIssuesApi();
    renderIssuesPage();

    fireEvent.click(await screen.findByRole("button", { name: /新建 Issue/ }));
    const form = await screen.findByTestId("new-issue-form");

    // Empty title is rejected client-side (Zod).
    fireEvent.click(within(form).getByRole("button", { name: "创建 Issue" }));
    expect(await within(form).findByText("标题不能为空")).toBeInTheDocument();
    expect(
      fetchCalls(fetchMock).filter(
        ([url, init]) => url === `/api/projects/${PROJECT_ID}/issues` && init.method === "POST",
      ),
    ).toHaveLength(0);

    fireEvent.change(within(form).getByLabelText("新 Issue 标题"), {
      target: { value: "到店预约通知" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 描述"), {
      target: { value: "短信与邮件通知" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 优先级"), {
      target: { value: "high" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 负责人类型"), {
      target: { value: "agent" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 选择 Agent"), {
      target: { value: "a_nova" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 标签"), {
      target: { value: "通知，后端" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 工作量"), {
      target: { value: "2" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 分支"), {
      target: { value: "feat/notify" },
    });
    fireEvent.change(within(form).getByLabelText("新 Issue 验收清单"), {
      target: { value: "提交后发送通知\n失败可重试" },
    });
    fireEvent.click(within(form).getByLabelText("依赖 SA-1"));
    fireEvent.click(within(form).getByRole("button", { name: "创建 Issue" }));

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) => url === `/api/projects/${PROJECT_ID}/issues` && init.method === "POST",
      );
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({
        title: "到店预约通知",
        description: "短信与邮件通知",
        priority: "high",
        assignee_type: "agent",
        assignee_agent_id: "a_nova",
        labels: ["通知", "后端"],
        estimate: 2,
        branch: "feat/notify",
        depends_on: ["i1"],
        acceptance_checklist: [
          { text: "提交后发送通知", done: false },
          { text: "失败可重试", done: false },
        ],
      });
    });

    // Created Issue is inserted on the board and its drawer opens (blocked by SA-1).
    expect(await screen.findByTestId("issue-card-i_new_4")).toHaveTextContent("到店预约通知");
    expect(await screen.findByTestId("issue-drawer")).toHaveTextContent("到店预约通知");
    expect(await screen.findByTestId("issue-blocked-banner")).toHaveTextContent("SA-1");
  });

  it("switches to the DAG view and renders dagre layers with concurrent-layer labels", async () => {
    const { fetchMock } = installIssuesApi();
    renderIssuesPage();

    expect(await screen.findByTestId("issues-board")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /依赖图/ }));

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url]) => url.startsWith(`/api/projects/${PROJECT_ID}/issues?`) && url.includes("view=dag"),
      );
      expect(call).toBeTruthy();
    });
    const layerLabels = await screen.findAllByTestId("dag-layer-label");
    expect(layerLabels.map((node) => node.textContent)).toEqual([
      expect.stringContaining("L1 · 2 项可并发"),
      expect.stringContaining("L2 · 1 项"),
    ]);
    expect(await screen.findByTestId("issues-dag")).toBeInTheDocument();
    expect(await screen.findByTestId("dag-node-SA-2")).toHaveTextContent("到店预约表单");
  });
});
