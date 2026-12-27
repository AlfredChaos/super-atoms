import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: () => ({ update: () => undefined, destroy: () => undefined }),
}));

import { ChatPane, type ChatPaneProps } from "@/components/ChatPane";
import { createQueryClient } from "@/lib/query-client";
import { useProjectEvents } from "@/lib/sse-store";
import type { Card, Conversation, Message } from "@/lib/types";
import {
  APPROVAL_CARD,
  CARDS,
  CONVERSATION,
  CONVERSATION_ID,
  OVERVIEW,
  PROJECT_ID,
  SESSION,
  VERSION,
} from "./fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

const C2: Conversation = {
  id: "c_2",
  project_id: PROJECT_ID,
  title: "菜单改版",
  status: "active",
  current_branch: "feat/menu",
  current_version_id: null,
};

function requestContent(request: MockRequest): string {
  const body = request.body;
  if (body && typeof body === "object" && "content" in body && typeof body.content === "string") {
    return body.content;
  }
  return "";
}

function makeMessage(overrides: Partial<Message> & { id: string }): Message {
  return {
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    role: "user",
    agent_key: null,
    status: "completed",
    queue_order: 1,
    reply_to_message_id: null,
    content: "消息内容",
    attachments: [],
    card_id: null,
    error: null,
    created_at: "2026-12-28T04:05:00Z",
    updated_at: "2026-12-28T04:05:00Z",
    ...overrides,
  };
}

interface MockState {
  conversations: Conversation[];
  messages: Record<string, Message[]>;
  cards: Card[];
  overview?: typeof OVERVIEW;
  onPostMessage?: (request: MockRequest) => Response | Promise<Response>;
  onPostStop?: (request: MockRequest) => Response | Promise<Response>;
  onPatchMessage?: (request: MockRequest) => Response | Promise<Response>;
  onDeleteMessage?: (request: MockRequest) => Response | Promise<Response>;
  onRespond?: (request: MockRequest) => Response | Promise<Response>;
  onPatchConversation?: (request: MockRequest) => Response | Promise<Response>;
  onCreateConversation?: (request: MockRequest) => Response | Promise<Response>;
}

function installChatApi(state: MockState) {
  return installFetch((request) => {
    const { method, path } = request;
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: state.conversations, next_cursor: null });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      if (state.onCreateConversation) return state.onCreateConversation(request);
      return jsonResponse({ ...CONVERSATION, id: "c_new", title: "主聊天" }, 201);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(state.overview ?? OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/cards`) {
      const cid = request.search.get("conversation_id");
      const items = cid
        ? state.cards.filter((card) => !card.conversation_id || card.conversation_id === cid)
        : state.cards;
      return jsonResponse({ items, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: [VERSION], next_cursor: null });
    }
    if (method === "GET" && path.endsWith("/messages")) {
      const cid = decodeURIComponent(path.split("/")[3] ?? "");
      return jsonResponse({ items: state.messages[cid] ?? [], next_cursor: null });
    }
    if (method === "POST" && path.endsWith("/messages")) {
      if (state.onPostMessage) return state.onPostMessage(request);
      const cid = decodeURIComponent(path.split("/")[3] ?? CONVERSATION_ID);
      return jsonResponse(
        makeMessage({
          id: "m_new",
          conversation_id: cid,
          content: requestContent(request),
          status: "queued",
          queue_order: 9,
          created_at: "2026-12-28T04:06:00Z",
          updated_at: "2026-12-28T04:06:00Z",
        }),
        202,
      );
    }
    if (method === "POST" && path.endsWith("/stop")) {
      if (state.onPostStop) return state.onPostStop(request);
      return jsonResponse({
        stopped: true,
        ticket_id: "t_1",
        cancelled_message_ids: [],
        preserved_draft_version_id: null,
      });
    }
    if (method === "PATCH" && path.startsWith("/api/messages/")) {
      if (state.onPatchMessage) return state.onPatchMessage(request);
      return jsonResponse({});
    }
    if (method === "DELETE" && path.startsWith("/api/messages/")) {
      if (state.onDeleteMessage) return state.onDeleteMessage(request);
      return jsonResponse({ id: path.split("/").pop(), status: "cancelled" });
    }
    if (method === "POST" && path.startsWith("/api/requests/")) {
      if (state.onRespond) return state.onRespond(request);
      return jsonResponse({
        request: { id: "r_1", status: "answered" },
        card: { id: "card_approval", state: "answered" },
        accepted: true,
        idempotent: false,
      });
    }
    if (method === "PATCH" && path.startsWith("/api/conversations/")) {
      if (state.onPatchConversation) return state.onPatchConversation(request);
      return jsonResponse({ ...CONVERSATION, current_version_id: "v_1" });
    }
    return undefined;
  });
}

function renderChat(props: Partial<ChatPaneProps> = {}) {
  const queryClient = createQueryClient();
  const onSelectConversation = props.onSelectConversation ?? vi.fn();
  const onOpenPreview = props.onOpenPreview ?? vi.fn();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <ChatPane
        projectId={PROJECT_ID}
        conversationId={CONVERSATION_ID}
        onSelectConversation={onSelectConversation}
        onOpenPreview={onOpenPreview}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { queryClient, onSelectConversation, onOpenPreview, ...view };
}

beforeEach(() => {
  useProjectEvents.getState().resetForProject(PROJECT_ID);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ChatPane messages", () => {
  it("renders message roles/statuses, sorts queued messages by queue_order and shows cards", async () => {
    const messages: Message[] = [
      makeMessage({ id: "m_user", content: "帮我做一个品牌官网", created_at: "2026-12-28T04:01:00Z", queue_order: 1 }),
      makeMessage({
        id: "m_q3",
        content: "第三条排队",
        status: "queued",
        queue_order: 3,
        created_at: "2026-12-28T04:05:00Z",
      }),
      makeMessage({
        id: "m_q2",
        content: "第二条排队",
        status: "queued",
        queue_order: 2,
        created_at: "2026-12-28T04:05:00Z",
      }),
      makeMessage({
        id: "m_failed",
        content: "失败的消息",
        status: "failed",
        queue_order: 4,
        error: { code: "upstream_error", message: "模型调用超时" },
        created_at: "2026-12-28T04:06:00Z",
      }),
      makeMessage({
        id: "m_cancel",
        content: "被取消的消息",
        status: "cancelled",
        queue_order: 5,
        created_at: "2026-12-28T04:07:00Z",
      }),
      makeMessage({
        id: "m_bot",
        role: "bot",
        agent_key: "milo",
        content: "收到，已交给 Nova 执行。",
        status: "completed",
        created_at: "2026-12-28T04:08:00Z",
      }),
    ];
    installChatApi({ conversations: [CONVERSATION, C2], messages: { [CONVERSATION_ID]: messages }, cards: CARDS });
    renderChat();

    expect(await screen.findByText("收到，已交给 Nova 执行。")).toBeInTheDocument();
    const userMessage = screen.getByTestId("message-m_user");
    expect(within(userMessage).getByTestId("message-status")).toHaveTextContent("已完成");
    expect(userMessage).toHaveAttribute("data-message-role", "user");

    const botMessage = screen.getByTestId("message-m_bot");
    expect(botMessage).toHaveAttribute("data-message-role", "bot");
    expect(within(botMessage).getByText("Milo")).toBeInTheDocument();

    // Same created_at -> queue_order decides order (2 before 3).
    const queueBadges = screen.getAllByTestId("queue-order");
    expect(queueBadges.map((node) => node.textContent)).toEqual(["队列 #2", "队列 #3"]);
    const q2 = screen.getByTestId("message-m_q2");
    expect(within(q2).getByTestId("message-status")).toHaveTextContent("排队中");
    expect(within(q2).getByRole("button", { name: "编辑消息" })).toBeInTheDocument();
    expect(within(q2).getByRole("button", { name: "删除排队消息" })).toBeInTheDocument();
    expect(within(screen.getByTestId("message-m_q3")).getByTestId("message-status")).toHaveTextContent("排队中");

    const failed = screen.getByTestId("message-m_failed");
    expect(within(failed).getByTestId("message-status")).toHaveTextContent("失败");
    expect(within(failed).getByText(/模型调用超时/)).toBeInTheDocument();
    expect(within(failed).getByRole("button", { name: /重试/ })).toBeInTheDocument();
    expect(within(screen.getByTestId("message-m_cancel")).getByTestId("message-status")).toHaveTextContent("已取消");

    // Cards render in the timeline with version lookup from GET /versions.
    expect(await screen.findByTestId("card-decision")).toBeInTheDocument();
    expect(await screen.findByTestId("card-preview")).toBeInTheDocument();
    expect(screen.getByText("版本 V1")).toBeInTheDocument();

    // Not running (no queued/processing user messages once cards loaded? m_q2/m_q3 are queued -> STOP visible).
    expect(screen.getByRole("button", { name: "停止当前运行" })).toBeInTheDocument();
  });

  it("shows the empty state and switches conversation tabs", async () => {
    const onSelectConversation = vi.fn();
    installChatApi({
      conversations: [CONVERSATION, C2],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    renderChat({ onSelectConversation });

    expect(await screen.findByTestId("chat-empty")).toBeInTheDocument();
    expect(screen.getByText("这个会话还没有消息")).toBeInTheDocument();
    const tabs = screen.getByTestId("conversation-tabs");
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["主聊天", "菜单改版"]);
    fireEvent.click(within(tabs).getByRole("tab", { name: "菜单改版" }));
    expect(onSelectConversation).toHaveBeenCalledWith("c_2");
  });
});

describe("ChatPane queue / STOP / send", () => {
  it("sends a queued message while running with Enter and shows queue_order", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_proc", content: "正在生成", status: "processing", queue_order: 1 }),
        ],
      },
      cards: [],
    });
    renderChat();

    expect(await screen.findByTestId("message-m_proc")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "停止当前运行" })).toBeInTheDocument();

    const composer = screen.getByLabelText("继续和 Milo 说");
    fireEvent.change(composer, { target: { value: "再加一个预约表单" } });
    fireEvent.keyDown(composer, { key: "Enter" });

    const created = await screen.findByTestId("message-m_new");
    expect(created).toHaveAttribute("data-message-status", "queued");
    expect(within(created).getByText("再加一个预约表单")).toBeInTheDocument();
    expect(within(created).getByText("排队中")).toBeInTheDocument();
    expect(within(created).getByText("队列 #9")).toBeInTheDocument();

    const call = fetchCalls(fetchMock).find(([url, init]) => url.endsWith("/messages") && init.method === "POST")!;
    expect(call[0]).toBe(`/api/conversations/${CONVERSATION_ID}/messages`);
    expect(JSON.parse(call[1].body as string)).toEqual({ content: "再加一个预约表单" });
    expect(new Headers(call[1].headers).get("Idempotency-Key")).toBeTruthy();
    // Draft cleared after success.
    expect((composer as HTMLTextAreaElement).value).toBe("");
  });

  it("STOP posts cancel_queued=true and marks cancelled messages", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_proc", content: "运行中的消息", status: "processing", queue_order: 1 }),
          makeMessage({ id: "m_queued", content: "排队消息", status: "queued", queue_order: 2 }),
        ],
      },
      cards: [],
      onPostStop: () =>
        jsonResponse(
          {
            stopped: true,
            ticket_id: "t_1",
            cancelled_message_ids: ["m_proc", "m_queued"],
            preserved_draft_version_id: "v_draft",
          },
          202,
        ),
    });
    renderChat();

    await screen.findByTestId("message-m_proc");
    fireEvent.click(screen.getByRole("button", { name: "停止当前运行" }));

    expect(await screen.findByText(/已请求停止，并取消 2 条排队消息/)).toBeInTheDocument();
    const call = fetchCalls(fetchMock).find(([url]) => url.endsWith("/stop"))!;
    expect(call[0]).toBe(`/api/conversations/${CONVERSATION_ID}/stop`);
    expect(JSON.parse(call[1].body as string)).toEqual({ cancel_queued: true });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_queued")).toHaveAttribute("data-message-status", "cancelled"),
    );
    expect(screen.getByTestId("message-m_proc")).toHaveAttribute("data-message-status", "cancelled");
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "停止当前运行" })).not.toBeInTheDocument(),
    );
  });

  it("shows a notice when STOP finds no active run", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [makeMessage({ id: "m_q", content: "排队中", status: "queued", queue_order: 1 })],
      },
      cards: [],
      onPostStop: () =>
        jsonResponse({ stopped: false, ticket_id: null, cancelled_message_ids: [] }),
    });
    renderChat();
    await screen.findByTestId("message-m_q");
    fireEvent.click(screen.getByRole("button", { name: "停止当前运行" }));
    expect(await screen.findByText("当前没有运行中的任务。")).toBeInTheDocument();
  });

  it("shows the send error envelope and keeps the draft when the queue is full", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
      onPostMessage: () => apiError(409, "message_queue_full", "queue full", "req_full"),
    });
    renderChat();
    const composer = await screen.findByLabelText("继续和 Milo 说");
    fireEvent.change(composer, { target: { value: "再来一条" } });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("排队消息已达上限");
    expect((composer as HTMLTextAreaElement).value).toBe("再来一条");
  });

  it("creates a conversation on first send when none is selected", async () => {
    const onSelectConversation = vi.fn();
    const fetchMock = installChatApi({
      conversations: [],
      messages: { c_new: [] },
      cards: [],
      onCreateConversation: () => jsonResponse({ ...CONVERSATION, id: "c_new", title: "主聊天" }, 201),
      onPostMessage: () =>
        jsonResponse(
          makeMessage({
            id: "m_created_conv",
            conversation_id: "c_new",
            content: "第一条消息",
            status: "queued",
            queue_order: 1,
          }),
          202,
        ),
    });
    renderChat({ conversationId: null, onSelectConversation });

    const composer = await screen.findByLabelText("继续和 Milo 说");
    fireEvent.change(composer, { target: { value: "第一条消息" } });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));

    await waitFor(() => expect(onSelectConversation).toHaveBeenCalledWith("c_new"));
    const paths = fetchCalls(fetchMock).map(([url, init]) => `${init.method} ${url}`);
    expect(paths).toContain(`POST /api/projects/${PROJECT_ID}/conversations`);
    expect(paths).toContain("POST /api/conversations/c_new/messages");
  });
});

describe("ChatPane message editing, cancellation and retry", () => {
  it("edits and deletes only queued messages via PATCH / DELETE", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [makeMessage({ id: "m_q", content: "旧内容", status: "queued", queue_order: 2 })],
      },
      cards: [],
      onPatchMessage: (request) =>
        jsonResponse(
          makeMessage({
            id: "m_q",
            content: requestContent(request),
            status: "queued",
            queue_order: 2,
          }),
        ),
      onDeleteMessage: () => jsonResponse({ id: "m_q", status: "cancelled" }),
    });
    renderChat();

    await screen.findByTestId("message-m_q");
    fireEvent.click(screen.getByRole("button", { name: "编辑消息" }));
    const editor = screen.getByLabelText("编辑排队消息");
    fireEvent.change(editor, { target: { value: "新内容" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() => expect(screen.getByText("新内容")).toBeInTheDocument());
    const patchCall = fetchCalls(fetchMock).find(([, init]) => init.method === "PATCH")!;
    expect(patchCall[0]).toBe("/api/messages/m_q");
    expect(JSON.parse(patchCall[1].body as string)).toEqual({ content: "新内容" });

    fireEvent.click(screen.getByRole("button", { name: "删除排队消息" }));
    await waitFor(() =>
      expect(screen.getByTestId("message-m_q")).toHaveAttribute("data-message-status", "cancelled"),
    );
    const deleteCall = fetchCalls(fetchMock).find(([, init]) => init.method === "DELETE")!;
    expect(deleteCall[0]).toBe("/api/messages/m_q");
    expect(screen.queryByRole("button", { name: "编辑消息" })).not.toBeInTheDocument();
  });

  it("retries a failed user message by resending its content as a new queued message", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({
            id: "m_failed",
            content: "重试内容",
            status: "failed",
            error: { code: "upstream_error", message: "模型超时" },
            queue_order: 1,
          }),
        ],
      },
      cards: [],
    });
    renderChat();
    const failed = await screen.findByTestId("message-m_failed");
    expect(within(failed).getByText(/upstream_error/)).toBeInTheDocument();
    fireEvent.click(within(failed).getByRole("button", { name: /重试/ }));

    expect(await screen.findByTestId("message-m_new")).toHaveAttribute("data-message-status", "queued");
    expect(screen.getByText("已重新发送该消息。")).toBeInTheDocument();
    const call = fetchCalls(fetchMock).find(([url, init]) => url.endsWith("/messages") && init.method === "POST")!;
    expect(JSON.parse(call[1].body as string)).toEqual({ content: "重试内容" });
  });
});

describe("ChatPane card integration", () => {
  it("responds to an approval card, updates state and shows the needs-you tab badge", async () => {
    const overviewWithNeed = {
      ...OVERVIEW,
      needs_you: [
        {
          request_id: "r_1",
          card_id: "card_approval",
          kind: "approval",
          title: "把预约表单接入项目数据",
          conversation_id: CONVERSATION_ID,
          created_at: "2026-12-28T04:13:00Z",
        },
      ],
    };
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [APPROVAL_CARD],
      overview: overviewWithNeed,
    });
    renderChat();

    expect(await screen.findByTestId("card-approval")).toBeInTheDocument();
    const tab = screen.getByRole("tab", { name: /主聊天/ });
    expect(await within(tab).findByLabelText("1 个待处理请求")).toBeInTheDocument();
    expect(screen.getByTestId("approval-blast-radius")).toHaveTextContent("影响范围");

    fireEvent.click(screen.getByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(fetchCalls(fetchMock).some(([url]) => url === "/api/requests/r_1/respond")).toBe(true),
    );
    const call = fetchCalls(fetchMock).find(([url]) => url === "/api/requests/r_1/respond")!;
    expect(JSON.parse(call[1].body as string)).toEqual({ action: "approve", value: null });
    expect(await screen.findByText("已提交：批准")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("card-approval")).toHaveAttribute("data-card-state", "answered"),
    );
    expect(screen.queryByRole("button", { name: "批准" })).not.toBeInTheDocument();
  });

  it("sets the conversation current version from a preview card and opens preview from the card", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [CARDS.find((card) => card.kind === "preview") as Card],
    });
    const onOpenPreview = vi.fn();
    renderChat({ onOpenPreview });

    const card = await screen.findByTestId("card-preview");
    fireEvent.click(within(card).getByRole("button", { name: /预览/ }));
    expect(onOpenPreview).toHaveBeenCalledWith("v_1");

    fireEvent.click(within(card).getByRole("button", { name: "设为当前" }));
    expect(await within(card).findByText("已设为当前版本")).toBeInTheDocument();
    const call = fetchCalls(fetchMock).find(
      ([url, init]) => url === `/api/conversations/${CONVERSATION_ID}` && init.method === "PATCH",
    )!;
    expect(JSON.parse(call[1].body as string)).toEqual({ current_version_id: "v_1" });
  });

  it("renders live run.step progress rows from the SSE store", async () => {
    const store = useProjectEvents.getState();
    store.resetForProject(PROJECT_ID);
    store.applyEvent({
      seq: 1,
      type: "run.step",
      project_id: PROJECT_ID,
      conversation_id: CONVERSATION_ID,
      ticket_id: "t_1",
      issue_id: null,
      created_at: "2026-12-28T04:10:00Z",
      data: {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 0,
        title: "写入预约表单",
        status: "done",
      },
    });
    store.applyEvent({
      seq: 2,
      type: "run.step",
      project_id: PROJECT_ID,
      conversation_id: CONVERSATION_ID,
      ticket_id: "t_1",
      issue_id: null,
      created_at: "2026-12-28T04:10:01Z",
      data: {
        ticket_id: "t_1",
        assignment_id: "a_1",
        agent_key: "nova",
        step_index: 1,
        title: "构建预览",
        status: "working",
      },
    });
    installChatApi({ conversations: [CONVERSATION], messages: { [CONVERSATION_ID]: [] }, cards: [] });
    renderChat();

    const panel = await screen.findByTestId("run-steps");
    const steps = within(panel).getAllByTestId("run-step");
    expect(steps).toHaveLength(2);
    expect(steps[0]).toHaveAttribute("data-step-status", "done");
    expect(within(steps[0]).getByText(/写入预约表单/)).toBeInTheDocument();
    expect(within(steps[0]).getByText("Nova")).toBeInTheDocument();
    expect(steps[1]).toHaveAttribute("data-step-status", "working");
    expect(screen.getByText("运行中")).toBeInTheDocument();
  });
});
