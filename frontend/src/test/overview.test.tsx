import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: () => ({ update: () => undefined, destroy: () => undefined }),
}));

import OverviewTab from "@/components/workspace/OverviewTab";
import { createQueryClient } from "@/lib/query-client";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";
import type { ProjectOverview } from "@/lib/types";
import { CONVERSATION_ID, OVERVIEW, PROJECT, PROJECT_ID } from "./fixtures";
import { installFetch, jsonResponse } from "./mock-api";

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

function installOverviewApi(overview: ProjectOverview) {
  return installFetch((request) => {
    if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse(PROJECT);
    }
    if (request.method === "GET" && request.path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(overview);
    }
    return undefined;
  });
}

function renderOverview() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <OverviewTab projectId={PROJECT_ID} conversationId={CONVERSATION_ID} />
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

describe("OverviewTab roster, needs-you and version tree", () => {
  it("renders conversation team with Milo fixed, six-state avatar, needs-you badge, hover detail and config link", async () => {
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
    expect(screen.getByTestId("bot-milo")).toHaveTextContent("固定");
    expect(screen.getByTestId("bot-milo")).toHaveAttribute("href", "/agents?agent=milo");

    const nova = screen.getByTestId("bot-nova");
    expect(nova).toHaveAttribute("data-bot-state", "working");
    expect(nova).toHaveAttribute("data-bot-needs-you", "true");
    expect(nova).toHaveAttribute("href", "/agents?agent=nova");
    expect(nova).toHaveAttribute("title", expect.stringContaining("Nova"));
    expect(screen.getByTestId("bot-needs-you")).toHaveTextContent("1");
    expect(screen.getByTestId("bot-needs-you-label")).toHaveTextContent("Needs you");
    expect(screen.getByTestId("bot-milo")).toHaveAttribute("data-bot-needs-you", "false");
    expect(document.getElementById("bot-detail-nova")).toHaveTextContent("编码");
    expect(document.getElementById("bot-detail-nova")).toHaveTextContent("待你处理：1 个");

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
    expect(nodes[0]).toHaveAttribute("data-version-id", "v_1");
    expect(nodes[0]).toHaveAttribute("data-current", "false");
    expect(nodes[1]).toHaveAttribute("data-version-id", "v_2");
    expect(nodes[1]).toHaveAttribute("data-current", "true");
    expect(nodes[1]).toHaveTextContent("菜单改版草稿");
    expect(nodes[1]).toHaveTextContent("父版本 V1");
    expect(nodes[1]).toHaveStyle({ marginLeft: "14px" });

    // Needs you links into the conversation; recent activity is listed.
    const need = screen.getByTestId("needs-you-item");
    expect(need).toHaveAttribute("href", `/projects/${PROJECT_ID}?conversation=${CONVERSATION_ID}`);
    expect(need).toHaveTextContent("把预约表单接入项目数据");
    expect(screen.getByTestId("overview-needs-you")).toHaveTextContent("1");
    expect(screen.getByTestId("recent-activity")).toHaveTextContent("版本 V2 草稿创建");
  });

  it("falls back to all four bots with Milo first when the team list is empty", async () => {
    installOverviewApi({ ...OVERVIEW, team: [] });
    renderOverview();
    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
    const ids = (screen.getByTestId("bot-roster").querySelectorAll("a[data-testid^='bot-']"));
    expect([...ids].map((node) => node.getAttribute("data-testid"))).toEqual([
      "bot-milo",
      "bot-nova",
      "bot-pip",
      "bot-scout",
    ]);
    expect(screen.getByTestId("bot-milo")).toHaveTextContent("固定");
  });

  it("assigns Needs you to Milo when no SSE ticket mapping is available (reload case)", async () => {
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
    expect(screen.getByTestId("bot-milo")).toHaveAttribute("data-bot-needs-you", "true");
    expect(screen.getByTestId("bot-milo")).toHaveTextContent("Needs you");
    expect(screen.getByTestId("bot-nova")).toHaveAttribute("data-bot-needs-you", "false");
    expect(screen.getByTestId("overview-needs-you")).toHaveTextContent("1");
  });
});
