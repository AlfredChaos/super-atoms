import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkspacePage from "@/pages/WorkspacePage";
import { pickDefaultConversation } from "@/lib/conversation";
import { createQueryClient } from "@/lib/query-client";
import { useProjectEvents } from "@/lib/sse-store";
import type { Card, Conversation, Message, ProjectOverview, PublishState } from "@/lib/types";
import {
  CONVERSATION,
  CONVERSATION_ID,
  MESSAGES,
  OVERVIEW,
  PROJECT,
  PROJECT_ID,
  PUBLISH_STATE,
  SESSION,
  VERSION,
} from "./fixtures";
import { fetchCalls, installFetch, jsonResponse, sseEventFrame, sseHelloFrame, type MockRequest } from "./mock-api";

const C2: Conversation = {
  id: "c_2",
  project_id: PROJECT_ID,
  title: "菜单改版",
  status: "active",
  current_branch: "feat/menu",
  current_version_id: null,
};

/** PreviewTab is a lazy chunk gated on versions + publish queries; CI can be slower than the 1s default. */
const QUERY_TIMEOUT = { timeout: 5_000 } as const;

const P2 = "p_other";
const C_P2: Conversation = {
  id: "c_p2",
  project_id: P2,
  title: "主聊天",
  status: "active",
  current_branch: "main",
  current_version_id: null,
};

interface StreamHandle {
  push: (chunk: string) => void;
}

function installWorkspaceApi(options: { conversations?: Conversation[]; messages?: Record<string, Message[]>; cards?: Card[]; overview?: ProjectOverview } = {}) {
  const encoder = new TextEncoder();
  const streams = new Map<string, StreamHandle>();
  const pushTo = (projectId: string, chunk: string) => {
    streams.get(projectId)?.push(chunk);
  };
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === `/api/projects/${P2}`) {
      return jsonResponse({ ...PROJECT, id: P2, key: "P2", name: "新项目", is_default: false, slug: null, head_version_id: null });
    }
    if (method === "GET" && path === `/api/projects/${P2}/conversations`) {
      return jsonResponse({ items: [C_P2], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${P2}/overview`) {
      return jsonResponse({
        project: { id: P2, name: "新项目", status: "in_progress", priority: "P2", slug: null },
        head_version: null,
        published: { version_id: null, url: null, published_at: null },
        current: { branch: "main", version_id: null, conversation_id: C_P2.id },
        team: [],
        version_tree: { nodes: [], edges: [] },
        needs_you: [],
        recent_activity: [],
      });
    }
    if (method === "GET" && path === `/api/projects/${P2}/cards`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${P2}/versions`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${P2}/publish`) {
      return jsonResponse({
        project_id: P2,
        slug: null,
        published_version_id: null,
        published_url: null,
        published_at: null,
      } satisfies PublishState);
    }
    if (method === "GET" && path === `/api/conversations/${C_P2.id}/messages`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    if (path === `/api/projects/${P2}/events` || path === `/api/projects/${PROJECT_ID}/events`) {
      const projectId = path.split("/")[3] ?? "";
      const hello = sseHelloFrame(projectId, 10);
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          let closed = false;
          const handle: StreamHandle = {
            push(chunk: string) {
              if (closed) return;
              try {
                controller.enqueue(encoder.encode(chunk));
              } catch {
                closed = true;
              }
            },
          };
          streams.set(projectId, handle);
          handle.push(hello);
          request.signal?.addEventListener("abort", () => {
            closed = true;
            try {
              controller.close();
            } catch {
              // already closed
            }
          });
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream; charset=utf-8" },
      });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) return jsonResponse(PROJECT);
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(options.overview ?? OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: options.conversations ?? [C2, CONVERSATION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/cards`) {
      return jsonResponse({ items: options.cards ?? [], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: [VERSION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/publish`) return jsonResponse(PUBLISH_STATE);
    if (method === "GET" && path.startsWith("/api/conversations/") && path.endsWith("/messages")) {
      const cid = decodeURIComponent(path.split("/")[3] ?? "");
      const messages = options.messages ?? { [CONVERSATION_ID]: MESSAGES, c_2: [] };
      return jsonResponse({ items: messages[cid] ?? [], next_cursor: null });
    }
    return undefined;
  });
  return { fetchMock, pushTo, streams };
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location-probe">{`${location.pathname}${location.search}`}</div>;
}

function SwitchProjectButton() {
  const navigate = useNavigate();
  return (
    <button type="button" onClick={() => navigate(`/projects/${P2}/workspace`)}>
      切项目
    </button>
  );
}

function mockNarrowViewport() {
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    matches: query.includes("max-width: 1023px"),
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

function renderWorkspace(route: string) {
  const queryClient = createQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <SwitchProjectButton />
        <Routes>
          <Route path="/projects/:id/workspace" element={<WorkspacePage />} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { queryClient, ...view };
}

beforeEach(() => {
  useProjectEvents.getState().resetForProject(PROJECT_ID);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("WorkspacePage narrow layout (<1024px)", () => {
  it("stacks chat and workspace behind a 聊天/工作区 switch and keeps both mounted", async () => {
    mockNarrowViewport();
    installWorkspaceApi();
    renderWorkspace(`/projects/${PROJECT_ID}/workspace`);

    expect(await screen.findByTestId("workspace-narrow-switch")).toBeInTheDocument();
    expect(screen.getByTestId("narrow-tab-chat")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("narrow-chat-panel")).toHaveAttribute("data-state", "active");
    expect(screen.getByTestId("narrow-workspace-panel")).toHaveAttribute("data-state", "inactive");
    expect(await screen.findByTestId("workspace-pane")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("narrow-tab-workspace"));
    expect(screen.getByTestId("narrow-tab-workspace")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("narrow-workspace-panel")).toHaveAttribute("data-state", "active");
    expect(screen.getByTestId("narrow-chat-panel")).toHaveAttribute("data-state", "inactive");
    expect(await screen.findByTestId("overview-tab")).toBeInTheDocument();
  });
});

describe("WorkspacePage orchestration", () => {
  it("pickDefaultConversation prefers 主聊天, then an active conversation", () => {
    expect(pickDefaultConversation([])).toBeNull();
    expect(pickDefaultConversation([C2, CONVERSATION])).toBe(CONVERSATION_ID);
    expect(pickDefaultConversation([C2, { ...C2, id: "c_archive", status: "archived" }])).toBe("c_2");
    expect(pickDefaultConversation([{ ...C2, id: "c_archived", status: "archived" }])).toBe("c_archived");
  });

  it("resolves the default 主聊天 conversation, streams SSE into the store/overview/chat and syncs version cards with the preview tab", async () => {
    const { pushTo, fetchMock } = installWorkspaceApi();
    renderWorkspace(`/projects/${PROJECT_ID}/workspace`);

    // Default conversation resolution: 主聊天 (c_1) wins over the newer-looking 菜单改版 (c_2).
    expect(await screen.findByTestId("message-m_1")).toBeInTheDocument();
    const messageUrls = fetchCalls(fetchMock)
      .filter(([url]) => url.includes("/messages"))
      .map(([url]) => url);
    expect(messageUrls.some((url) => url.startsWith(`/api/conversations/${CONVERSATION_ID}/messages`))).toBe(true);
    expect(messageUrls.some((url) => url.startsWith("/api/conversations/c_2/messages"))).toBe(false);

    // Overview bot roster loads from overview.team; SSE bot.status updates it live.
    await waitFor(() => expect(screen.getByTestId("bot-nova")).toHaveAttribute("data-bot-state", "working"));
    expect(screen.getByTestId("bot-milo")).toHaveAttribute("data-bot-state", "idle");
    await waitFor(() => expect(useProjectEvents.getState().connection).toBe("open"));

    pushTo(
      PROJECT_ID,
      sseEventFrame({
        seq: 11,
        type: "bot.status",
        projectId: PROJECT_ID,
        data: { agent_key: "nova", status: "blocked" },
      }),
    );
    await waitFor(() => expect(screen.getByTestId("bot-nova")).toHaveAttribute("data-bot-state", "blocked"));
    expect(document.getElementById("bot-detail-nova")).toHaveTextContent("状态：阻塞（blocked）");
    expect(screen.getByTestId("bot-flag-nova")).toHaveTextContent("按需调度");

    // run.step creates a live step row and working state; request.created moves the agent to waiting.
    pushTo(
      PROJECT_ID,
      sseEventFrame({
        seq: 12,
        type: "run.step",
        projectId: PROJECT_ID,
        conversationId: CONVERSATION_ID,
        ticketId: "t_2",
        data: {
          ticket_id: "t_2",
          assignment_id: "a_2",
          agent_key: "milo",
          step_index: 0,
          title: "拆解交付请求",
          status: "working",
        },
      }),
    );
    await waitFor(() => expect(screen.getByTestId("bot-milo")).toHaveAttribute("data-bot-state", "working"));
    expect(await screen.findByText(/拆解交付请求/)).toBeInTheDocument();

    pushTo(
      PROJECT_ID,
      sseEventFrame({
        seq: 13,
        type: "request.created",
        projectId: PROJECT_ID,
        conversationId: CONVERSATION_ID,
        ticketId: "t_2",
        data: {
          request: {
            id: "r_9",
            kind: "approval",
            status: "pending",
            ticket_id: "t_2",
            card_id: "card_9",
            conversation_id: CONVERSATION_ID,
          },
        },
      }),
    );
    await waitFor(() => expect(screen.getByTestId("bot-milo")).toHaveAttribute("data-bot-state", "waiting"));

    // message.created upserts into the messages Query cache without duplicates.
    pushTo(
      PROJECT_ID,
      sseEventFrame({
        seq: 14,
        type: "message.created",
        projectId: PROJECT_ID,
        conversationId: CONVERSATION_ID,
        data: {
          message: {
            id: "m_3",
            conversation_id: CONVERSATION_ID,
            role: "user",
            status: "queued",
            queue_order: 3,
            content: "再加一个营业时间区块",
            created_at: "2026-12-28T04:20:00Z",
          },
        },
      }),
    );
    const live = await screen.findByTestId("message-m_3");
    expect(live).toHaveAttribute("data-message-status", "queued");
    expect(within(live).getByText("再加一个营业时间区块")).toBeInTheDocument();

    // card.created renders a version card; clicking 预览 switches the right tab and selects that version.
    pushTo(
      PROJECT_ID,
      sseEventFrame({
        seq: 15,
        type: "card.created",
        projectId: PROJECT_ID,
        conversationId: CONVERSATION_ID,
        data: {
          card: {
            id: "card_live_preview",
            conversation_id: CONVERSATION_ID,
            kind: "preview",
            state: "pending",
            payload: { version_id: "v_1", summary: "新版本摘要", eval_score: "5/5" },
            created_at: "2026-12-28T04:21:00Z",
          },
        },
      }),
    );
    const card = await screen.findByTestId("card-preview");
    fireEvent.click(within(card).getByRole("button", { name: /预览/ }));

    const previewTab = screen.getByRole("tab", { name: "预览" });
    await waitFor(() => expect(previewTab).toHaveAttribute("aria-selected", "true"));
    // The publish query is only requested once PreviewTab's lazy chunk has mounted;
    // wait for it, then for the selector (which waits on versions + publish data).
    await waitFor(
      () =>
        expect(
          fetchCalls(fetchMock).some(([url]) => url === `/api/projects/${PROJECT_ID}/publish`),
        ).toBe(true),
      QUERY_TIMEOUT,
    );
    const selector = await screen.findByTestId("version-selector", undefined, QUERY_TIMEOUT);
    await waitFor(() => expect(selector).toHaveAttribute("data-value", "v_1"));
    expect(await screen.findByTestId("preview-iframe")).toHaveAttribute("src", VERSION.preview_url);
  });

  it("honours ?conversation=, switches conversations through the tab list and clears the param when switching projects", async () => {
    const { fetchMock, streams } = installWorkspaceApi();
    renderWorkspace(`/projects/${PROJECT_ID}/workspace?conversation=c_2`);

    expect(await screen.findByTestId("location-probe")).toHaveTextContent(
      `/projects/${PROJECT_ID}/workspace?conversation=c_2`,
    );
    await waitFor(() =>
      expect(fetchCalls(fetchMock).some(([url]) => url.startsWith("/api/conversations/c_2/messages"))).toBe(true),
    );
    const tabs = screen.getByTestId("conversation-tabs");
    await waitFor(() =>
      expect(within(tabs).getByRole("tab", { name: "菜单改版" })).toHaveAttribute("aria-selected", "true"),
    );

    fireEvent.click(within(tabs).getByRole("tab", { name: "主聊天" }));
    await waitFor(() => expect(screen.getByTestId("message-m_1")).toBeInTheDocument());
    expect(screen.getByTestId("location-probe")).toHaveTextContent(
      `/projects/${PROJECT_ID}/workspace?conversation=${CONVERSATION_ID}`,
    );

    await waitFor(() => expect(streams.has(PROJECT_ID)).toBe(true));
    expect(useProjectEvents.getState().projectId).toBe(PROJECT_ID);

    // Project switch: SSE stream for the new project, store reset, conversation param cleared.
    fireEvent.click(screen.getByRole("button", { name: "切项目" }));
    await waitFor(() => expect(streams.has(P2)).toBe(true));
    await waitFor(() => expect(useProjectEvents.getState().projectId).toBe(P2));
    expect(useProjectEvents.getState().bots).toEqual({});
    await waitFor(() => expect(screen.getByTestId("location-probe")).toHaveTextContent(`/projects/${P2}/workspace`));
    expect(await screen.findByTestId("chat-empty")).toBeInTheDocument();
    await waitFor(() =>
      expect(fetchCalls(fetchMock).some(([url]) => url.startsWith(`/api/projects/${P2}/conversations`))).toBe(true),
    );
  });
});
