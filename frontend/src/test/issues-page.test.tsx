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
import { CONVERSATION, OVERVIEW, PROJECT, PROJECT_ID } from "./fixtures";
import { chooseSelectOption } from "./select-helpers";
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
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}/issues`]}>
        <Routes>
          <Route path="/projects/:id/issues" element={<ProjectIssuesPage />} />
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
  it("renders the board and simplifies the issue drawer to instant-save metadata, title, and checklist", async () => {
    const { fetchMock } = installIssuesApi();
    renderIssuesPage();

    expect(await screen.findByTestId("project-issues-header")).toHaveTextContent("Issues");
    expect(screen.getByTestId("project-detail-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}`,
    );
    expect(screen.getByTestId("project-workspace-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace`,
    );
    expect(await screen.findByTestId("issues-board")).toBeInTheDocument();

    const blockedCard = await screen.findByTestId("issue-card-i2");
    expect(within(blockedCard).getByText("阻塞")).toBeInTheDocument();
    expect(within(screen.getByTestId("board-column-todo")).getAllByRole("button")).toHaveLength(2);

    // Open blocked issue drawer: blocked badge + read-only dependency row, no scrim.
    fireEvent.click(blockedCard);
    expect(await screen.findByTestId("issue-drawer")).toBeInTheDocument();
    expect(await screen.findByTestId("issue-blocked-banner")).toHaveTextContent("已阻塞");
    expect(screen.getByTestId("issue-blocked-banner")).toHaveTextContent("SA-1");
    expect(screen.getByTestId("issue-dependencies")).toHaveTextContent("初始化项目");
    expect(screen.queryByText("添加依赖")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Issue 分支")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Issue 工作量")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /派发 Issue/ })).not.toBeInTheDocument();
    expect(screen.queryByText("关联 Tickets")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存修改" })).not.toBeInTheDocument();
    expect(screen.getByTestId("issue-workspace-link")).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/workspace`,
    );

    // Title is read-only until double-clicked; Enter sends {title} immediately.
    expect(screen.queryByLabelText("Issue 标题")).not.toBeInTheDocument();
    fireEvent.doubleClick(screen.getByTestId("issue-drawer-title"));
    const titleInput = screen.getByLabelText("Issue 标题");
    fireEvent.change(titleInput, { target: { value: "预约表单 v2" } });
    fireEvent.keyDown(titleInput, { key: "Enter" });
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(
        ([url, init]) =>
          url === "/api/issues/i2" &&
          init.method === "PATCH" &&
          JSON.parse(init.body as string).title === "预约表单 v2",
      );
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({ title: "预约表单 v2" });
    });
    await waitFor(() =>
      expect(screen.getByTestId("issue-drawer-title")).toHaveTextContent("预约表单 v2"),
    );

    // Status/priority/assignee auto-save inline; no form submit button exists.
    chooseSelectOption(screen.getByLabelText("Issue 优先级"), "低");
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(([url, init]) => {
        if (url !== "/api/issues/i2" || init.method !== "PATCH") return false;
        return JSON.parse(init.body as string).priority === "low";
      });
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1].body as string)).toEqual({ priority: "low" });
    });

    // Checklist toggles save immediately.
    await waitFor(() =>
      expect(screen.getByLabelText("验收项完成 1")).toBeEnabled(),
    );
    fireEvent.click(screen.getByLabelText("验收项完成 1"));
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(([url, init]) => {
        if (url !== "/api/issues/i2" || init.method !== "PATCH") return false;
        const body = JSON.parse(init.body as string);
        return body.acceptance_checklist?.some(
          (item: { id?: string; done?: boolean }) => item.id === "c1" && item.done === true,
        );
      });
      expect(call).toBeTruthy();
      const body = JSON.parse(call![1].body as string);
      expect(body).toEqual({
        acceptance_checklist: [
          { id: "c1", text: "必填校验", done: true },
          { id: "c2", text: "提交反馈", done: false },
        ],
      });
    });

    // Add and delete acceptance items with immediate PATCH.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "添加验收项" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "添加验收项" }));
    const newItemInput = await screen.findByLabelText("新验收项");
    fireEvent.change(newItemInput, { target: { value: "提交成功提示" } });
    fireEvent.keyDown(newItemInput, { key: "Enter" });
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(([url, init]) => {
        if (url !== "/api/issues/i2" || init.method !== "PATCH") return false;
        const body = JSON.parse(init.body as string);
        return body.acceptance_checklist?.length === 3;
      });
      expect(call).toBeTruthy();
    });
    // The new item renders optimistically without an id and is re-keyed when the
    // PATCH response assigns one. Assert inside waitFor so the query and matcher
    // share one synchronous DOM snapshot instead of retaining a node across the
    // Testing Library drain (which can run the remount and detach that node).
    await waitFor(() => {
      expect(screen.getByText("提交成功提示")).toBeInTheDocument();
      expect(screen.getByLabelText("删除验收项 3")).toBeEnabled();
    });
    fireEvent.click(screen.getByLabelText("删除验收项 3"));
    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(([url, init]) => {
        if (url !== "/api/issues/i2" || init.method !== "PATCH") return false;
        const body = JSON.parse(init.body as string);
        const list = body.acceptance_checklist as Array<{ text: string }> | undefined;
        return Array.isArray(list) && list.length === 2 && !list.some((item) => item.text === "提交成功提示");
      });
      expect(call).toBeTruthy();
    });
    expect(screen.queryByText("提交成功提示")).not.toBeInTheDocument();

    // Close drawer and reopen an unblocked issue: blocked badge is absent.
    fireEvent.click(screen.getByLabelText("关闭 Issue 抽屉"));
    expect(screen.queryByTestId("issue-drawer")).not.toBeInTheDocument();
    fireEvent.click(await screen.findByTestId("issue-card-i1"));
    await waitFor(() =>
      expect(screen.getByTestId("issue-drawer")).toHaveTextContent("初始化项目"),
    );
    expect(screen.queryByTestId("issue-blocked-banner")).not.toBeInTheDocument();
    expect(screen.getByTestId("issue-description")).toHaveTextContent("暂无描述");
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
    chooseSelectOption(within(form).getByLabelText("新 Issue 优先级"), "高");
    chooseSelectOption(within(form).getByLabelText("新 Issue 负责人类型"), "Agent");
    chooseSelectOption(within(form).getByLabelText("新 Issue 选择 Agent"), /Nova/);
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
    expect(screen.getByTestId("dag-node-SA-1")).toHaveAttribute("data-state", "ready");
    expect(screen.getByTestId("dag-node-SA-1")).toHaveTextContent("下一步");
    expect(screen.getByTestId("dag-node-SA-2")).toHaveAttribute("data-state", "idle");
    expect(screen.getByTestId("dag-node-SA-3")).toHaveAttribute("data-state", "active");
    expect(screen.getByTestId("dag-node-SA-3")).toHaveTextContent("执行中");
  });
});
