import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OverviewTab from "@/components/workspace/OverviewTab";
import { createQueryClient } from "@/lib/query-client";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";
import type { ProjectOverview } from "@/lib/types";
import { CONVERSATION_ID, OVERVIEW, PROJECT, PROJECT_ID } from "./fixtures";
import { fetchCalls, installFetch, jsonResponse } from "./mock-api";

const OVERVIEW_WITH_TREE: ProjectOverview = {
  ...OVERVIEW,
  current: { branch: "feat/menu", version_id: "v_2", conversation_id: CONVERSATION_ID },
  team: [
    { id: "a_nova", key: "nova", name: "Nova", role: "编码", status: "idle", schedulable: true },
    { id: "a_scout", key: "scout", name: "Scout", role: "调研", status: "idle", schedulable: true },
  ],
  version_tree: {
    nodes: [
      { id: "v_1", number: 1, status: "verified", branch: "main", summary: "初始版本", created_at: "2026-12-28T04:10:00Z" },
      {
        id: "v_2",
        number: 2,
        status: "draft",
        branch: "feat/menu",
        parent_version_id: "v_1",
        summary: "菜单改版草稿",
        created_at: "2026-12-28T04:20:00Z",
      },
    ],
    edges: [{ from: "v_1", to: "v_2", edge_type: "parent" }],
  },
  needs_you: [
    {
      request_id: "r_1",
      card_id: "card_approval",
      kind: "approval",
      title: "把预约表单接入项目数据",
      conversation_id: CONVERSATION_ID,
      ticket_id: "t_need",
      created_at: "2026-12-28T04:13:00Z",
    },
  ],
  recent_activity: [
    { seq: 7, type: "version.created", created_at: "2026-12-28T04:20:00Z", summary: "版本 V2 草稿创建" },
  ],
};

const PROJECT_AGENTS = [
  { id: "a_milo", key: "milo", name: "Milo", role: "管家 / 接待、调度、汇总", avatar: "open-bot-avatar:milo" },
  { id: "a_nova", key: "nova", name: "Nova", role: "编码", avatar: "open-bot-avatar:nova" },
  { id: "a_pip", key: "pip", name: "Pip", role: "质检 / 验收与部署", avatar: "open-bot-avatar:pip" },
  { id: "a_scout", key: "scout", name: "Scout", role: "调研", avatar: "open-bot-avatar:scout" },
];

function installOverviewApi(overview: ProjectOverview, teamPuts?: unknown[]) {
  return installFetch((request) => {
    if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse(PROJECT);
    }
    if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(overview);
    }
    if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}/agents`) {
      return jsonResponse({ items: PROJECT_AGENTS });
    }
    if (request.method === "PUT" && request.path === `/api/conversations/${CONVERSATION_ID}/team`) {
      teamPuts?.push(request.body);
      const body = request.body as { agent_ids?: string[] };
      const wanted = new Set(body.agent_ids ?? []);
      return jsonResponse({
        items: PROJECT_AGENTS.filter((agent) => wanted.has(agent.id) || agent.key === "milo"),
      });
    }
    return undefined;
  });
}

function renderOverview(onOpenPreview?: () => void) {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <OverviewTab
          projectId={PROJECT_ID}
          conversationId={CONVERSATION_ID}
          onOpenPreview={onOpenPreview}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function envelope(seq: number, type: string, data: Record<string, unknown>): ProjectEventEnvelope {
  return {
    seq,
    type,
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    ticket_id: "t_need",
    issue_id: null,
    created_at: "2026-12-28T04:30:00Z",
    data,
  };
}

beforeEach(() => {
  useProjectEvents.getState().resetForProject(PROJECT_ID);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("OverviewTab prototype team card and version tree", () => {
  it("renders the prototype roster (avatars, roles, flags, config link), live state and no needs-you surfaces", async () => {
    const store = useProjectEvents.getState();
    store.applyEvent(
      envelope(1, "run.step", {
        ticket_id: "t_need",
        assignment_id: "a_need",
        agent_key: "nova",
        step_index: 0,
        title: "等待审批",
        status: "working",
      }),
    );
    installOverviewApi(OVERVIEW_WITH_TREE);
    renderOverview();

    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    expect(screen.getByTestId("bot-milo")).toBeInTheDocument();
    expect(screen.getByTestId("bot-nova")).toBeInTheDocument();
    expect(screen.getByTestId("bot-scout")).toBeInTheDocument();
    expect(screen.queryByTestId("bot-pip")).not.toBeInTheDocument();

    const roster = screen.getByTestId("bot-roster");
    expect(roster).toHaveTextContent("团队");
    expect(roster).not.toHaveTextContent("本会话可调度");
    expect(screen.getByTestId("team-config-link")).toHaveTextContent("配置");
    expect(screen.getByTestId("team-config-link")).toHaveAttribute("aria-haspopup", "dialog");
    expect(screen.getByTestId("team-config-link")).not.toHaveAttribute("href");
    expect(screen.getByTestId("bot-flag-milo")).toHaveTextContent("当前对话");
    expect(screen.getByTestId("bot-flag-nova")).toHaveTextContent("按需调度");
    expect(screen.getByTestId("bot-flag-scout")).toHaveTextContent("按需调度");

    // Prototype role labels are used even when the API returns older role text.
    expect(screen.getByTestId("bot-nova")).toHaveTextContent("编码 · 页面与文件");
    expect(screen.getByTestId("bot-scout")).toHaveTextContent("调研 · 资料与参考");
    expect(screen.getByTestId("bot-milo")).toHaveTextContent("管家 · 接待、调度、汇总");
    expect(screen.getByTestId("bot-milo")).toHaveAttribute("href", "/agents?agent=milo");

    // Project avatars are bare glyph hosts driven by the live bot state.
    const miloAvatar = screen.getByTestId("bot-milo").querySelector("[data-testid='bot-avatar']");
    expect(miloAvatar).toHaveAttribute("data-agent", "milo");
    expect(miloAvatar).toHaveAttribute("data-state", "idle");
    expect(screen.getByTestId("bot-nova").querySelector("[data-testid='bot-avatar']")).toHaveAttribute(
      "data-agent",
      "nova",
    );

    const nova = screen.getByTestId("bot-nova");
    expect(nova).toHaveAttribute("data-bot-state", "working");
    expect(nova.querySelector("[data-testid='bot-avatar']")).toHaveAttribute("data-state", "working");
    expect(nova).not.toHaveAttribute("data-bot-needs-you");
    expect(nova).toHaveAttribute("title", expect.stringContaining("Nova"));
    expect(document.getElementById("bot-detail-nova")).toHaveTextContent("编码 · 页面与文件");
    expect(document.getElementById("bot-detail-nova")).not.toHaveTextContent("待你处理");

    // Needs-you only lives in the conversation tab; overview/roster must not show it.
    expect(screen.queryByTestId("overview-needs-you")).not.toBeInTheDocument();
    expect(screen.queryByTestId("needs-you-item")).not.toBeInTheDocument();
    expect(screen.queryByTestId("bot-needs-you")).not.toBeInTheDocument();
    expect(screen.queryByTestId("bot-needs-you-label")).not.toBeInTheDocument();
    expect(screen.queryByText(/Needs you/i)).not.toBeInTheDocument();
    expect(roster).not.toHaveTextContent("待你处理");
    expect(roster).not.toHaveTextContent("把预约表单接入项目数据");

    // Live SSE updates move the avatar state without losing the roster entry.
    act(() => {
      useProjectEvents.getState().applyEvent(envelope(2, "bot.status", { agent_key: "nova", status: "waiting" }));
    });
    await waitFor(() => expect(screen.getByTestId("bot-nova")).toHaveAttribute("data-bot-state", "waiting"));
    act(() => {
      useProjectEvents.getState().applyEvent(envelope(3, "bot.status", { agent_key: "nova", status: "done" }));
    });
    await waitFor(() => expect(screen.getByTestId("bot-nova")).toHaveAttribute("data-bot-state", "done"));

    // Current branch/version + logical version tree.
    expect(screen.getByTestId("overview-current-branch")).toHaveTextContent("feat/menu");
    expect(screen.getByTestId("overview-current-version")).toHaveTextContent("V2 · 草稿");
    const nodes = screen.getAllByTestId("version-node");
    expect(nodes).toHaveLength(2);
    // Newest first, matching the prototype git log; HEAD on the side branch.
    expect(nodes[0]).toHaveAttribute("data-version-id", "v_2");
    expect(nodes[0]).toHaveAttribute("data-current", "true");
    expect(nodes[0]).toHaveAttribute("data-lane", "side");
    expect(nodes[0]).toHaveTextContent("菜单改版草稿");
    expect(nodes[0]).toHaveTextContent("HEAD");
    expect(nodes[0]).toHaveTextContent("父版本 V1");
    // Rows stay one compact line (no stacked pill/meta block).
    expect(nodes[0].querySelector("svg")).not.toBeNull();
    expect(nodes[0].querySelector("svg")?.innerHTML).toContain("C");
    expect(nodes[1]).toHaveAttribute("data-version-id", "v_1");
    expect(nodes[1]).toHaveAttribute("data-current", "false");
    expect(nodes[1]).toHaveAttribute("data-lane", "main");
    const tree = screen.getByTestId("version-tree");
    expect(tree.parentElement).toHaveTextContent("main");
    expect(tree.parentElement).toHaveTextContent("feat/menu");

    expect(screen.getByTestId("recent-activity")).toHaveTextContent("版本 V2 草稿创建");
  });

  it("opens the per-conversation team dialog, locks Milo and PUTs the selected agent_ids", async () => {
    const teamPuts: unknown[] = [];
    const fetchMock = installOverviewApi(OVERVIEW_WITH_TREE, teamPuts);
    renderOverview();
    await screen.findByTestId("overview-tab");

    fireEvent.click(screen.getByTestId("team-config-link"));
    const dialog = await screen.findByTestId("team-config-dialog");
    expect(dialog).toHaveTextContent("团队配置");
    const milo = within(dialog).getByTestId("team-agent-milo") as HTMLInputElement;
    const nova = within(dialog).getByTestId("team-agent-nova") as HTMLInputElement;
    const pip = within(dialog).getByTestId("team-agent-pip") as HTMLInputElement;
    const scout = within(dialog).getByTestId("team-agent-scout") as HTMLInputElement;
    expect(milo.checked).toBe(true);
    expect(milo.disabled).toBe(true);
    // Overview team only has Nova + Scout; Milo is always added.
    expect(nova.checked).toBe(true);
    expect(pip.checked).toBe(false);
    expect(scout.checked).toBe(true);

    fireEvent.click(nova);
    fireEvent.click(pip);
    fireEvent.click(within(dialog).getByTestId("team-config-save"));

    await waitFor(() => expect(teamPuts).toHaveLength(1));
    expect(teamPuts[0]).toEqual({ agent_ids: ["a_milo", "a_pip", "a_scout"] });
    await waitFor(() => expect(screen.queryByTestId("team-config-dialog")).not.toBeInTheDocument());
    // Team/overview refresh after save (overview query invalidated -> refetched).
    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).filter(
          ([url]) => url.startsWith(`/api/projects/${PROJECT_ID}/overview`),
        ).length,
      ).toBeGreaterThanOrEqual(2),
    );
  });

  it("humanizes recent activity, merges duplicates, hides unknown raw events", async () => {
    installOverviewApi({
      ...OVERVIEW_WITH_TREE,
      recent_activity: [
        { seq: 1, type: "canvas.updated", created_at: "2026-12-28T04:20:00Z" },
        { seq: 2, type: "canvas.updated", created_at: "2026-12-28T04:21:00Z" },
        { seq: 3, type: "canvas.updated", created_at: "2026-12-28T04:22:00Z" },
        { seq: 4, type: "totally.unknown_event", created_at: "2026-12-28T04:23:00Z" },
        { seq: 5, type: "version.verified", summary: "版本 1 通过自检 5/5", created_at: "2026-12-28T04:24:00Z" },
      ],
    });
    renderOverview();
    const recent = await screen.findByTestId("recent-activity");
    expect(recent).toHaveTextContent("画布已更新");
    expect(recent).toHaveTextContent("×3");
    expect(recent).toHaveTextContent("版本 1 通过自检 5/5");
    expect(recent).not.toHaveTextContent("canvas.updated");
    expect(recent).not.toHaveTextContent("totally.unknown_event");
  });

  it("falls back to all four bots with Milo first and prototype flags when the team list is empty", async () => {
    installOverviewApi({ ...OVERVIEW, team: [] });
    renderOverview();
    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    const ids = screen.getByTestId("bot-roster").querySelectorAll("a[data-testid^='bot-']");
    expect([...ids].map((node) => node.getAttribute("data-testid"))).toEqual([
      "bot-milo",
      "bot-nova",
      "bot-pip",
      "bot-scout",
    ]);
    expect(screen.getByTestId("bot-flag-milo")).toHaveTextContent("当前对话");
    expect(screen.getByTestId("bot-flag-nova")).toHaveTextContent("按需调度");
    expect(screen.getByTestId("bot-pip")).toHaveTextContent("质检 · 验收与部署");
    expect(screen.getByTestId("bot-scout")).toHaveTextContent("调研 · 资料与参考");
  });

  it("renders team before the current project card with prototype meta, opens preview and has no publish block", async () => {
    const onOpenPreview = vi.fn();
    installOverviewApi(OVERVIEW_WITH_TREE);
    renderOverview(onOpenPreview);

    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    const roster = screen.getByTestId("bot-roster");
    const projectCard = screen.getByRole("region", { name: "当前项目" });
    expect(
      roster.compareDocumentPosition(projectCard) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(projectCard).toHaveTextContent("当前项目");
    expect(projectCard).toHaveTextContent("山野咖啡 · 品牌官网");
    expect(projectCard).toHaveTextContent("菜单展示与到店预约");
    expect(projectCard).toHaveTextContent("进行中");
    expect(projectCard).toHaveTextContent("P1 · 高");
    expect(projectCard).toHaveTextContent("匿名 Owner");
    expect(projectCard).toHaveTextContent("1/2 Issues");
    expect(projectCard).toHaveTextContent("GIT 树 · 附近提交");
    expect(screen.getByTestId("overview-tab")).not.toHaveTextContent("发布状态");

    fireEvent.click(screen.getByRole("button", { name: "打开预览" }));
    expect(onOpenPreview).toHaveBeenCalledTimes(1);
  });

  it("renders the owner display name from project data when present", async () => {
    installFetch((request) => {
      if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}`) {
        return jsonResponse({ ...PROJECT, owner_name: "山野店长" });
      }
      if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}/overview`) {
        return jsonResponse(OVERVIEW_WITH_TREE);
      }
      return undefined;
    });
    renderOverview();
    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    const projectCard = screen.getByRole("region", { name: "当前项目" });
    await waitFor(() => expect(projectCard).toHaveTextContent("山野店长"));
    expect(projectCard).not.toHaveTextContent("匿名 Owner");
  });

  it("keeps pending requests out of the overview on reload (needs-you lives in the conversation tab)", async () => {
    installOverviewApi({
      ...OVERVIEW,
      team: [],
      needs_you: [
        {
          request_id: "r_reload",
          kind: "approval",
          title: "刷新后仍未处理的请求",
          ticket_id: "t_missing",
          created_at: "2026-12-28T04:13:00Z",
        },
      ],
    });
    renderOverview();
    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    expect(screen.queryByTestId("overview-needs-you")).not.toBeInTheDocument();
    expect(screen.queryByText("刷新后仍未处理的请求")).not.toBeInTheDocument();
    expect(screen.queryByText(/Needs you/i)).not.toBeInTheDocument();
    expect(screen.getByTestId("bot-milo")).not.toHaveAttribute("data-bot-needs-you");
  });
});
