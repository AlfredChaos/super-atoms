import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChatPane, type ChatPaneProps } from "@/components/ChatPane";
import { applyProjectEventToCache } from "@/lib/event-bridge";
import { createQueryClient } from "@/lib/query-client";
import { qk } from "@/lib/query-keys";
import { useProjectEvents } from "@/lib/sse-store";
import type { Card, Conversation, Message, ProjectOverview, SessionResponse } from "@/lib/types";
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
  overview?: ProjectOverview;
  session?: SessionResponse | null;
  onPostMessage?: (request: MockRequest) => Response | Promise<Response>;
  onPostStop?: (request: MockRequest) => Response | Promise<Response>;
  onPatchMessage?: (request: MockRequest) => Response | Promise<Response>;
  onDeleteMessage?: (request: MockRequest) => Response | Promise<Response>;
  onRespond?: (request: MockRequest) => Response | Promise<Response>;
  onPatchConversation?: (request: MockRequest) => Response | Promise<Response>;
  onCreateConversation?: (request: MockRequest) => Response | Promise<Response>;
  onUploadAsset?: (request: MockRequest) => Response | Promise<Response>;
  onGetAsset?: (assetId: string) => Response | Promise<Response>;
}

function installChatApi(state: MockState) {
  const uploadedAssets = new Map<
    string,
    { id: string; kind: string; original_filename: string; mime: string; thumbnail_url: string | null; content_url: string }
  >();
  let assetSeq = 0;
  return installFetch((request) => {
    const { method, path } = request;
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/assets`) {
      if (state.onUploadAsset) return state.onUploadAsset(request);
      assetSeq += 1;
      const id = `as_${assetSeq}`;
      const body = request.body;
      let file: File | null = null;
      if (typeof FormData !== "undefined" && body instanceof FormData) {
        const value = body.get("file");
        if (value instanceof File) file = value;
      }
      const mime = file?.type || "image/png";
      const kind = mime.startsWith("image/") ? "image" : "text";
      const asset = {
        id,
        kind,
        original_filename: file?.name ?? "upload.png",
        mime,
        thumbnail_url: kind === "image" ? `/api/assets/${id}/thumbnail` : null,
        content_url: `/api/assets/${id}/content`,
      };
      uploadedAssets.set(id, asset);
      return jsonResponse(
        {
          asset: {
            ...asset,
            project_id: PROJECT_ID,
            status: "ready",
            meta: {},
          },
          job_id: "aj_1",
        },
        202,
      );
    }
    if (method === "GET" && path.startsWith("/api/assets/")) {
      const assetId = decodeURIComponent(path.split("/")[3] ?? "");
      if (state.onGetAsset) return state.onGetAsset(assetId);
      return jsonResponse({ ...(uploadedAssets.get(assetId) ?? { id: assetId, kind: "image", original_filename: "asset.png", mime: "image/png" }), status: "ready" });
    }
    if (method === "GET" && path === "/api/session") {
      if (state.session === null) return apiError(500, "session_error");
      return jsonResponse(state.session ?? SESSION);
    }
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
      const body = request.body as { attachment_ids?: string[] } | undefined;
      const attachments = (body?.attachment_ids ?? []).map((assetId, index) => {
        const asset = uploadedAssets.get(assetId);
        return {
          asset_id: assetId,
          position: index,
          kind: asset?.kind ?? "image",
          mime: asset?.mime ?? "image/png",
          filename: asset?.original_filename ?? `${assetId}.png`,
          thumbnail_url: asset?.thumbnail_url ?? undefined,
        };
      });
      return jsonResponse(
        makeMessage({
          id: "m_new",
          conversation_id: cid,
          content: requestContent(request),
          status: "queued",
          queue_order: 9,
          attachments,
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
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ChatPane messages", () => {
  it("renders roles, sorts queued messages by queue_order, hides decision cards and keeps visible cards", async () => {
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
    expect(userMessage).toHaveAttribute("data-message-role", "user");
    expect(userMessage).toHaveAttribute("data-message-status", "completed");
    expect(within(userMessage).queryByTestId("message-status")).not.toBeInTheDocument();
    expect(within(userMessage).queryByTestId("queue-order")).not.toBeInTheDocument();
    expect(within(userMessage).queryByText("已完成")).not.toBeInTheDocument();

    const botMessage = screen.getByTestId("message-m_bot");
    expect(botMessage).toHaveAttribute("data-message-role", "bot");
    expect(within(botMessage).getByText("Milo")).toBeInTheDocument();
    expect(within(botMessage).getByTestId("bot-avatar")).toHaveAttribute("data-agent", "milo");

    // Same created_at -> queue_order decides order (2 before 3); no queue-order or status chips leak.
    expect(screen.queryAllByTestId("queue-order")).toHaveLength(0);
    expect(screen.queryAllByTestId("message-status")).toHaveLength(0);
    const q2 = screen.getByTestId("message-m_q2");
    const q3 = screen.getByTestId("message-m_q3");
    expect(q2.compareDocumentPosition(q3) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(q2).queryByText("排队中")).not.toBeInTheDocument();
    expect(within(q2).getByRole("button", { name: "编辑消息" })).toBeInTheDocument();
    expect(within(q2).getByRole("button", { name: "删除排队消息" })).toBeInTheDocument();

    const failed = screen.getByTestId("message-m_failed");
    expect(within(failed).queryByTestId("message-status")).not.toBeInTheDocument();
    expect(within(failed).getByText(/模型调用超时/)).toBeInTheDocument();
    expect(within(failed).getByRole("button", { name: /重试/ })).toBeInTheDocument();
    expect(screen.getByTestId("message-m_cancel")).toHaveAttribute("data-message-status", "cancelled");

    // Decision cards stay in the data/console but never render in the timeline.
    expect(screen.queryByTestId("card-decision")).not.toBeInTheDocument();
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

describe("ChatPane session tabs", () => {
  it("closes inactive tabs locally and switches away when closing the active tab", async () => {
    window.sessionStorage.clear();
    const onSelectConversation = vi.fn();
    installChatApi({
      conversations: [CONVERSATION, C2],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    const first = renderChat({ onSelectConversation });
    await screen.findByTestId("chat-empty");
    const tabs = screen.getByTestId("conversation-tabs");
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "主聊天",
      "菜单改版",
    ]);
    fireEvent.click(screen.getByTestId("close-conversation-c_2"));
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["主聊天"]);
    expect(screen.queryByTestId("close-conversation-c_1")).not.toBeInTheDocument();
    first.unmount();

    window.sessionStorage.clear();
    installChatApi({
      conversations: [CONVERSATION, C2],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    const second = renderChat({ onSelectConversation });
    await screen.findByTestId("chat-empty");
    fireEvent.click(screen.getByTestId("close-conversation-c_1"));
    expect(onSelectConversation).toHaveBeenCalledWith("c_2");
    second.unmount();
  });
});

describe("ChatPane queue / STOP / send", () => {
  it("sends a queued message while running with Enter without queue hint/order/status text", async () => {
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
    expect(screen.queryByTestId("queue-hint")).not.toBeInTheDocument();
    expect(screen.queryByText(/运行中 · 新消息会排队/)).not.toBeInTheDocument();

    const composer = screen.getByLabelText("继续和 Milo 说");
    fireEvent.change(composer, { target: { value: "再加一个预约表单" } });
    fireEvent.keyDown(composer, { key: "Enter" });

    const created = await screen.findByTestId("message-m_new");
    expect(created).toHaveAttribute("data-message-status", "queued");
    expect(within(created).getByText("再加一个预约表单")).toBeInTheDocument();
    expect(within(created).queryByText("排队中")).not.toBeInTheDocument();
    expect(within(created).queryByText("队列 #9")).not.toBeInTheDocument();
    expect(within(created).queryByTestId("message-status")).not.toBeInTheDocument();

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

  it("shows 正在停止 while STOP is in flight, then preserves the draft version after cancellation", async () => {
    const deferred = Promise.withResolvers<Response>();
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_proc", content: "运行中", status: "processing", queue_order: 1 }),
        ],
      },
      cards: [],
      onPostStop: () => deferred.promise,
    });
    renderChat();
    await screen.findByTestId("message-m_proc");
    const stopButton = screen.getByRole("button", { name: "停止当前运行" });
    fireEvent.click(stopButton);

    await waitFor(() => expect(stopButton).toHaveTextContent("正在停止…"));
    expect(stopButton).toBeDisabled();
    expect(screen.getByTestId("stopping-indicator")).toHaveTextContent("正在停止…");
    expect(screen.queryByTestId("stopped-draft")).not.toBeInTheDocument();

    deferred.resolve(
      jsonResponse(
        {
          stopped: true,
          ticket_id: "t_1",
          cancelled_message_ids: ["m_proc"],
          preserved_draft_version_id: "v_1",
        },
        202,
      ),
    );
    await waitFor(() =>
      expect(screen.getByTestId("message-m_proc")).toHaveAttribute("data-message-status", "cancelled"),
    );
    await waitFor(() =>
      expect(screen.getByTestId("stopped-draft")).toHaveTextContent("草稿版本 V1 已保留（v_1）"),
    );
    expect(screen.getAllByText(/草稿版本 V1 已保留/).length).toBeGreaterThanOrEqual(1);
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "停止当前运行" })).not.toBeInTheDocument(),
    );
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

  it("retries a failed message with its attachment_ids and edits queued message attachments", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({
            id: "m_failed_att",
            content: "带图重试",
            status: "failed",
            error: { code: "upstream_error", message: "模型超时" },
            queue_order: 1,
            attachments: [
              { asset_id: "as_9", kind: "image", mime: "image/png", filename: "retry.png", thumbnail_url: "/api/assets/as_9/thumbnail" },
            ],
          }),
          makeMessage({
            id: "m_q_att",
            content: "旧内容",
            status: "queued",
            queue_order: 2,
            attachments: [
              { asset_id: "as_1", kind: "image", mime: "image/png", filename: "a.png", thumbnail_url: "/api/assets/as_1/thumbnail" },
              { asset_id: "as_2", kind: "text", mime: "text/plain", filename: "b.txt" },
            ],
          }),
        ],
      },
      cards: [],
      onPatchMessage: (request) =>
        jsonResponse(
          makeMessage({
            id: "m_q_att",
            content: requestContent(request),
            status: "queued",
            queue_order: 2,
            attachments: [{ asset_id: "as_2", kind: "text", mime: "text/plain", filename: "b.txt" }],
          }),
        ),
    });
    renderChat();

    const failed = await screen.findByTestId("message-m_failed_att");
    fireEvent.click(within(failed).getByRole("button", { name: /重试/ }));
    await screen.findByTestId("message-m_new");
    const retryCall = fetchCalls(fetchMock).find(([url, init]) => url.endsWith("/messages") && init.method === "POST")!;
    expect(JSON.parse(retryCall[1].body as string)).toEqual({
      content: "带图重试",
      attachment_ids: ["as_9"],
    });

    const queued = screen.getByTestId("message-m_q_att");
    fireEvent.click(within(queued).getByRole("button", { name: "编辑消息" }));
    const editChips = screen.getByLabelText("编辑消息附件");
    expect(within(editChips).getAllByTestId("attachment-chip")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("编辑排队消息"), { target: { value: "新内容" } });
    fireEvent.click(screen.getByRole("button", { name: "移除附件 a.png" }));
    fireEvent.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() =>
      expect(screen.getByTestId("message-m_q_att")).toHaveTextContent("新内容"),
    );
    const patchCall = fetchCalls(fetchMock).find(([url, init]) => url === "/api/messages/m_q_att" && init.method === "PATCH")!;
    expect(JSON.parse(patchCall[1].body as string)).toEqual({
      content: "新内容",
      attachment_ids: ["as_2"],
    });
    expect(within(screen.getByTestId("message-m_q_att")).getByText("b.txt")).toBeInTheDocument();
  });

  it("hides retry for capability mismatches and shows the Chinese message with the code once", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({
            id: "m_capability",
            content: "用 Vue 3 做一个任务清单",
            status: "failed",
            error: {
              code: "dependency_not_allowed",
              message: "dependency_not_allowed: source files import modules outside the sandbox whitelist",
              retryable: false,
            },
            queue_order: 1,
          }),
        ],
      },
      cards: [],
    });
    renderChat();
    const failed = await screen.findByTestId("message-m_capability");
    expect(failed).toHaveTextContent(
      "使用了当前档位不支持的依赖或文件，请改用受支持的 React、Vue 3 或纯静态方案后重新发送。",
    );
    expect(failed).toHaveTextContent("请修改需求或更换技术栈后重新发送。");
    expect(within(failed).getAllByText("dependency_not_allowed")).toHaveLength(1);
    expect(failed).not.toHaveTextContent("source files import modules outside the sandbox whitelist");
    expect(within(failed).queryByRole("button", { name: /重试/ })).not.toBeInTheDocument();
  });
});

describe("ChatPane attachments", () => {
  it("uploads an image, warns about vision=false, sends attachment_ids and renders the sent attachment", async () => {
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    renderChat();
    await screen.findByTestId("chat-empty");

    const input = screen.getByTestId("composer-attachment-input");
    const file = new File(["png-bytes"], "storefront.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [file] } });

    const chip = await screen.findByTestId("attachment-chip");
    expect(chip).toHaveTextContent("storefront.png");
    await waitFor(() => expect(chip).toHaveAttribute("data-attachment-status", "ready"));
    expect(screen.getByTestId("vision-warning")).toHaveTextContent("vision=false");
    expect(screen.getByTestId("attachment-count")).toHaveTextContent("1/4");

    fireEvent.change(screen.getByLabelText("继续和 Milo 说"), { target: { value: "看看这张图" } });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));
    await screen.findByTestId("message-m_new");

    const postCall = fetchCalls(fetchMock).find(
      ([url, init]) => url.endsWith("/messages") && init.method === "POST",
    )!;
    expect(JSON.parse(postCall[1].body as string)).toEqual({
      content: "看看这张图",
      attachment_ids: ["as_1"],
    });
    const uploadCall = fetchCalls(fetchMock).find(
      ([url, init]) => url.endsWith("/assets") && init.method === "POST",
    )!;
    expect(uploadCall[0]).toBe(`/api/projects/${PROJECT_ID}/assets`);
    expect(uploadCall[1].body).toBeInstanceOf(FormData);
    expect((uploadCall[1].body as FormData).get("purpose")).toBe("message");
    expect((uploadCall[1].body as FormData).get("place_on_canvas")).toBe("false");

    await waitFor(() => expect(screen.queryByTestId("attachment-chip")).not.toBeInTheDocument());
    expect(screen.getByTestId("message-attachment")).toHaveTextContent("storefront.png");
  });

  it("waits for a pending asset to become ready before enabling send", async () => {
    let polls = 0;
    const fetchMock = installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
      onUploadAsset: () =>
        jsonResponse(
          {
            asset: {
              id: "as_slow",
              project_id: PROJECT_ID,
              kind: "image",
              status: "pending",
              original_filename: "slow.png",
              mime: "image/png",
              thumbnail_url: "/api/assets/as_slow/thumbnail",
            },
            job_id: "aj_slow",
          },
          202,
        ),
      onGetAsset: (assetId) => {
        polls += 1;
        return jsonResponse({
          id: assetId,
          project_id: PROJECT_ID,
          kind: "image",
          status: polls >= 2 ? "ready" : "processing",
          original_filename: "slow.png",
          mime: "image/png",
          thumbnail_url: "/api/assets/as_slow/thumbnail",
        });
      },
    });
    renderChat();
    await screen.findByTestId("chat-empty");
    fireEvent.change(screen.getByTestId("composer-attachment-input"), {
      target: { files: [new File(["x"], "slow.png", { type: "image/png" })] },
    });
    const chip = await screen.findByTestId("attachment-chip");
    expect(chip).toHaveAttribute("data-attachment-status", "processing");
    fireEvent.change(screen.getByLabelText("继续和 Milo 说"), { target: { value: "等图片就绪" } });
    expect(screen.getByRole("button", { name: "发送消息" })).toBeDisabled();

    await waitFor(() => expect(chip).toHaveAttribute("data-attachment-status", "ready"), { timeout: 3000 });
    expect(screen.getByRole("button", { name: "发送消息" })).toBeEnabled();
    expect(fetchCalls(fetchMock).some(([url, init]) => url === "/api/assets/as_slow" && init.method === "GET")).toBe(true);
  });

  it("rejects unsupported types and caps attachments at four", async () => {
    installChatApi({ conversations: [CONVERSATION], messages: { [CONVERSATION_ID]: [] }, cards: [] });
    renderChat();
    await screen.findByTestId("chat-empty");
    const input = screen.getByTestId("composer-attachment-input");

    fireEvent.change(input, {
      target: { files: [new File(["<svg/>"], "bad.svg", { type: "image/svg+xml" })] },
    });
    expect(await screen.findByText(/不支持的附件类型/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("attachment-chip")).toHaveLength(0);

    const files = Array.from({ length: 5 }, (_, index) =>
      new File(["x"], `img${index}.png`, { type: "image/png" }),
    );
    fireEvent.change(input, { target: { files } });
    expect(await screen.findAllByTestId("attachment-chip")).toHaveLength(4);
    expect(screen.getByTestId("attachment-count")).toHaveTextContent("4/4");
    expect(screen.getByText(/最多只能附加 4 个附件/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "添加附件" })).toBeDisabled();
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

  it("filters decision cards created via SSE cache updates out of the timeline", async () => {
    installChatApi({ conversations: [CONVERSATION], messages: { [CONVERSATION_ID]: [] }, cards: [] });
    const { queryClient } = renderChat();
    await screen.findByTestId("chat-empty");
    act(() => {
      applyProjectEventToCache(queryClient, {
        seq: 1,
        type: "card.created",
        project_id: PROJECT_ID,
        conversation_id: CONVERSATION_ID,
        ticket_id: "t_live",
        issue_id: null,
        created_at: "2026-12-28T04:10:00Z",
        data: {
          card: {
            id: "card_live_decision",
            conversation_id: CONVERSATION_ID,
            kind: "decision",
            state: "completed",
            payload: { outcome: "ignore", reason: "仅闲聊，不创建工单" },
            created_at: "2026-12-28T04:10:00Z",
          },
        },
      });
    });
    expect(screen.queryByTestId("card-decision")).not.toBeInTheDocument();
    expect(screen.queryByText(/仅闲聊，不创建工单/)).not.toBeInTheDocument();
    expect(screen.queryByText(/准入决策/)).not.toBeInTheDocument();
  });

  it("hydrates run steps from overview, humanizes tools, omits raw JSON and keeps the latest 6 while working", async () => {
    const runSteps: NonNullable<ProjectOverview["run_steps"]> = [
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 0, title: "file_read", status: "done", detail: "README.md", created_at: "2026-12-28T04:10:00Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 1, title: "file_list", status: "done", detail: "src/", created_at: "2026-12-28T04:10:01Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 2, title: "步骤 3", status: "done", detail: "检查配置", created_at: "2026-12-28T04:10:02Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 3, title: "步骤 4", status: "done", detail: "检查配置", created_at: "2026-12-28T04:10:03Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 4, title: "步骤 5", status: "done", detail: "检查配置", created_at: "2026-12-28T04:10:04Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 5, title: "步骤 6", status: "done", detail: "检查配置", created_at: "2026-12-28T04:10:05Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 6, title: "file_list", status: "done", detail: "src/components", created_at: "2026-12-28T04:10:06Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 7, title: "file_write", status: "working", detail: JSON.stringify({ path: "src/App.tsx", content: "SECRET_FILE_CONTENT".repeat(30) }), created_at: "2026-12-28T04:10:07Z" },
      { ticket_id: "t_act", assignment_id: "a_act", agent_key: "nova", step_index: 8, title: "构建版本", status: "working", detail: "vite build", created_at: "2026-12-28T04:10:08Z" },
    ];
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
      overview: { ...OVERVIEW, run_steps: runSteps },
    });
    renderChat();

    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveTextContent("Nova 正在工作");
    expect(card).toHaveTextContent("已处理 9 步");
    expect(card).toHaveAttribute("data-activity-status", "working");
    expect(card).toHaveTextContent("写入文件");
    expect(card).toHaveTextContent("src/App.tsx");
    expect(card).toHaveTextContent("构建版本");
    expect(card).not.toHaveTextContent("SECRET_FILE_CONTENT");
    expect(card).not.toHaveTextContent('"content"');
    expect(card).not.toHaveTextContent("{");

    // Working groups show the latest 6 steps and offer an explicit expand-all action.
    let steps = within(card).getAllByTestId("activity-step");
    expect(steps).toHaveLength(6);
    expect(steps[0]).toHaveAttribute("data-step-index", "4");
    expect(steps[5]).toHaveAttribute("data-step-index", "9");
    expect(within(card).getByTestId("activity-progress")).toHaveAttribute("data-progress", "indeterminate");
    expect(screen.queryByTestId("activity-placeholder")).not.toBeInTheDocument();

    expect(within(card).getByTestId("activity-toggle-all")).toHaveTextContent("展开全部 9 步");
    fireEvent.click(within(card).getByTestId("activity-toggle-all"));
    steps = within(card).getAllByTestId("activity-step");
    expect(steps).toHaveLength(9);
    expect(within(card).getByTestId("activity-toggle-all")).toHaveTextContent("收起步骤");

    // Newer SSE steps merge by key and move the group to completed.
    act(() => {
      useProjectEvents.getState().applyEvent({
        seq: 1,
        type: "run.step",
        project_id: PROJECT_ID,
        conversation_id: CONVERSATION_ID,
        ticket_id: "t_act",
        issue_id: null,
        created_at: "2026-12-28T04:11:00Z",
        data: {
          ticket_id: "t_act",
          assignment_id: "a_act",
          agent_key: "nova",
          step_index: 7,
          title: "file_write",
          status: "done",
          detail: JSON.stringify({ path: "src/App.tsx" }),
        },
      });
      useProjectEvents.getState().applyEvent({
        seq: 2,
        type: "run.step",
        project_id: PROJECT_ID,
        conversation_id: CONVERSATION_ID,
        ticket_id: "t_act",
        issue_id: null,
        created_at: "2026-12-28T04:11:01Z",
        data: {
          ticket_id: "t_act",
          assignment_id: "a_act",
          agent_key: "nova",
          step_index: 8,
          title: "构建版本",
          status: "done",
          detail: "vite build",
        },
      });
    });
    await waitFor(() =>
      expect(screen.getByTestId("activity-card")).toHaveAttribute("data-activity-status", "done"),
    );
    expect(screen.getByTestId("activity-card")).toHaveTextContent("Nova 已完成");
    expect(screen.getByTestId("activity-progress")).toHaveAttribute("data-progress", "complete");
  });

  it("renders completed groups collapsed by default and expands on click", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
      overview: {
        ...OVERVIEW,
        run_steps: [
          { ticket_id: "t_done", assignment_id: "a_done", agent_key: "nova", step_index: 0, title: "file_read", status: "done", detail: "src/App.tsx", created_at: "2026-12-28T04:10:00Z" },
          { ticket_id: "t_done", assignment_id: "a_done", agent_key: "nova", step_index: 1, title: "验收检查", status: "done", detail: "5/5 通过", created_at: "2026-12-28T04:10:01Z" },
        ],
      },
    });
    renderChat();
    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveTextContent("Nova 已完成");
    expect(card).toHaveTextContent("已处理 2 步");
    expect(card).toHaveAttribute("data-activity-status", "done");
    expect(within(card).queryByTestId("activity-step")).not.toBeInTheDocument();
    expect(within(card).getByTestId("activity-card-header")).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(within(card).getByTestId("activity-card-header"));
    expect(within(card).getByTestId("activity-card-header")).toHaveAttribute("aria-expanded", "true");
    const steps = within(card).getAllByTestId("activity-step");
    expect(steps).toHaveLength(2);
    expect(within(card).getByText("读取文件")).toBeInTheDocument();
    expect(within(card).getByText("src/App.tsx")).toBeInTheDocument();
    expect(within(card).getByTestId("activity-progress")).toHaveAttribute("data-progress", "complete");
    expect(within(card).getByTestId("activity-duration")).toHaveTextContent("耗时 1s");
  });

  it("shows a placeholder activity card while a processing message has no steps yet", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_proc", content: "帮我做一个网站", status: "processing", queue_order: 1 }),
        ],
      },
      cards: [],
    });
    renderChat();
    await screen.findByTestId("message-m_proc");
    const placeholder = await screen.findByTestId("activity-placeholder");
    expect(placeholder).toHaveTextContent("Milo 正在处理…");

    act(() => {
      useProjectEvents.getState().applyEvent({
        seq: 1,
        type: "bot.status",
        project_id: PROJECT_ID,
        conversation_id: CONVERSATION_ID,
        ticket_id: null,
        issue_id: null,
        created_at: "2026-12-28T04:10:00Z",
        data: { agent_key: "nova", status: "thinking" },
      });
    });
    await waitFor(() =>
      expect(screen.getByTestId("activity-placeholder")).toHaveTextContent("Nova 正在准备…"),
    );
  });

  it("removes the footer divider, queue hints/counts, char counters and simplifies the placeholder", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    renderChat();
    await screen.findByTestId("chat-empty");
    const pane = screen.getByTestId("chat-pane");
    const footer = pane.querySelector("footer");
    expect(footer).not.toBeNull();
    expect(footer?.className).not.toContain("border-t");
    const composer = screen.getByLabelText("继续和 Milo 说") as HTMLTextAreaElement;
    expect(composer).toHaveAttribute("placeholder", "继续和 Milo 说…");
    await waitFor(() => expect(composer.maxLength).toBe(SESSION.limits.message_chars));
    expect(screen.queryByTestId("queue-hint")).not.toBeInTheDocument();
    expect(screen.queryByText(/排队/)).not.toBeInTheDocument();
    expect(screen.queryByText(/\/\s*\d+/)).not.toBeInTheDocument();
  });

  it("falls back to a 32000-char hidden limit when session limits are unavailable", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
      session: null,
    });
    renderChat();
    await screen.findByTestId("chat-empty");
    const composer = screen.getByLabelText("继续和 Milo 说") as HTMLTextAreaElement;
    expect(composer.maxLength).toBe(32000);
    expect(screen.queryByText(/32000/)).not.toBeInTheDocument();
  });

  it("renders live run.step progress in the prototype activity card", async () => {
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

    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveTextContent("Nova 正在工作");
    expect(card).toHaveTextContent("已处理 2 步");
    expect(card).toHaveAttribute("data-activity-status", "working");
    const steps = within(card).getAllByTestId("activity-step");
    expect(steps).toHaveLength(2);
    expect(steps[0]).toHaveAttribute("data-step-status", "done");
    expect(within(steps[0]).getByText(/写入预约表单/)).toBeInTheDocument();
    expect(within(card).getByText("Nova 正在工作")).toBeInTheDocument();
    expect(steps[1]).toHaveAttribute("data-step-status", "working");
    expect(within(card).getByTestId("activity-progress")).toHaveAttribute("data-progress", "indeterminate");
    expect(screen.getByTestId("running-indicator")).toHaveTextContent("运行中");
  });

  it("does not show running or STOP for a terminal ticket with an orphan working step", async () => {
    const store = useProjectEvents.getState();
    store.resetForProject(PROJECT_ID);
    store.applyEvent({
      seq: 1,
      type: "ticket.updated",
      project_id: PROJECT_ID,
      conversation_id: CONVERSATION_ID,
      ticket_id: "t_failed",
      issue_id: null,
      created_at: "2026-12-28T04:10:00Z",
      data: { ticket: { id: "t_failed", stage: "failed", outcome: "failed", agent_key: "nova" } },
    });
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_failed", content: "做一个待办清单", status: "failed" }),
        ],
      },
      cards: [],
      overview: {
        ...OVERVIEW,
        run_steps: [
          {
            ticket_id: "t_failed",
            assignment_id: "a_shared",
            agent_key: "pip",
            run_id: "pip_round_3",
            round_index: 2,
            step_index: 4,
            title: "Pip 清单判断（第 3 轮）",
            status: "working",
            detail: null,
            created_at: "2026-12-28T04:10:02Z",
          },
        ],
      },
    });
    renderChat();

    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveAttribute("data-activity-status", "failed");
    expect(card).not.toHaveTextContent("正在工作");
    expect(card).toHaveTextContent("Pip 执行失败");
    fireEvent.click(within(card).getByTestId("activity-card-header"));
    expect(within(card).getByTestId("activity-step")).toHaveAttribute("data-step-status", "failed");
    expect(screen.queryByTestId("running-indicator")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "停止当前运行" }),
    ).not.toBeInTheDocument();
  });

  it("shows Pip completed for a successful ticket despite an earlier failed round", async () => {
    const store = useProjectEvents.getState();
    store.applyEvent({
      seq: 1,
      type: "ticket.updated",
      project_id: PROJECT_ID,
      conversation_id: CONVERSATION_ID,
      ticket_id: "t_done",
      issue_id: null,
      created_at: "2026-12-28T04:10:10Z",
      data: { ticket: { id: "t_done", stage: "done", outcome: "delivered", agent_key: "pip" } },
    });
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_done", content: "做一个待办清单", status: "completed" }),
        ],
      },
      cards: [],
      overview: {
        ...OVERVIEW,
        run_steps: [
          { ticket_id: "t_done", assignment_id: "a_shared", agent_key: "pip", run_id: "pip_r0", round_index: 0, step_index: 0, title: "构建版本（第 1 轮）", status: "failed", detail: "verify_failed", created_at: "2026-12-28T04:10:00Z" },
          { ticket_id: "t_done", assignment_id: "a_shared", agent_key: "pip", run_id: "pip_r0", round_index: 0, step_index: 1, title: "验收未通过", status: "failed", detail: "verdict=fail", created_at: "2026-12-28T04:10:01Z" },
          { ticket_id: "t_done", assignment_id: "a_shared", agent_key: "pip", run_id: "pip_r1", round_index: 1, step_index: 0, title: "构建版本（第 2 轮）", status: "done", detail: null, created_at: "2026-12-28T04:11:00Z" },
          { ticket_id: "t_done", assignment_id: "a_shared", agent_key: "pip", run_id: "pip_r1", round_index: 1, step_index: 1, title: "验收完成", status: "done", detail: "verdict=pass eval_score=10/10", created_at: "2026-12-28T04:11:01Z" },
        ],
      },
    });
    renderChat();

    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveAttribute("data-activity-status", "done");
    expect(card).toHaveTextContent("Pip 已完成");
    expect(card).not.toHaveTextContent("执行失败");
    expect(card).not.toHaveTextContent("正在工作");
    expect(within(card).getByTestId("activity-status")).toHaveTextContent("已完成");
    fireEvent.click(within(card).getByTestId("activity-card-header"));
    const steps = within(card).getAllByTestId("activity-step");
    expect(steps).toHaveLength(4);
    expect(steps[0]).toHaveAttribute("data-step-status", "failed");
    expect(steps[1]).toHaveAttribute("data-step-status", "failed");
    expect(steps[2]).toHaveAttribute("data-step-status", "done");
    expect(steps[3]).toHaveAttribute("data-step-status", "done");
  });

  it("shows Nova as working while the run is active even when its steps are all done", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: {
        [CONVERSATION_ID]: [
          makeMessage({ id: "m_proc", content: "做一个待办清单", status: "processing" }),
        ],
      },
      cards: [],
      overview: {
        ...OVERVIEW,
        run_steps: [
          { ticket_id: "t_active", assignment_id: "a_active", agent_key: "nova", run_id: "nova_r0", round_index: 0, step_index: 0, title: "写入文件", status: "done", detail: "src/App.tsx", created_at: "2026-12-28T04:10:00Z" },
          { ticket_id: "t_active", assignment_id: "a_active", agent_key: "nova", run_id: "nova_r0", round_index: 0, step_index: 1, title: "运行完成", status: "done", detail: null, created_at: "2026-12-28T04:10:01Z" },
        ],
      },
    });
    renderChat();

    const card = await screen.findByTestId("activity-card");
    expect(card).toHaveAttribute("data-activity-status", "working");
    expect(card).toHaveTextContent("Nova 正在工作");
    expect(card).not.toHaveTextContent("Nova 已完成");
    expect(within(card).getByTestId("activity-progress")).toHaveAttribute("data-progress", "indeterminate");
    expect(
      within(card)
        .getAllByTestId("activity-step")
        .map((item) => item.getAttribute("data-step-status")),
    ).toEqual(["done", "done"]);
    expect(screen.getByTestId("running-indicator")).toHaveTextContent("运行中");

    act(() => {
      useProjectEvents.getState().applyEvent({
        seq: 1,
        type: "ticket.updated",
        project_id: PROJECT_ID,
        conversation_id: CONVERSATION_ID,
        ticket_id: "t_active",
        issue_id: null,
        created_at: "2026-12-28T04:10:10Z",
        data: { ticket: { id: "t_active", stage: "done", outcome: "delivered", agent_key: "nova" } },
      });
    });
    await waitFor(() =>
      expect(screen.getByTestId("activity-card")).toHaveAttribute("data-activity-status", "done"),
    );
    expect(screen.getByTestId("activity-card")).toHaveTextContent("Nova 已完成");
  });
});

describe("ChatPane streaming display", () => {
  function dispatchEvent(
    queryClient: QueryClient,
    seq: number,
    type: string,
    data: Record<string, unknown>,
  ) {
    const event = {
      seq,
      type,
      project_id: PROJECT_ID,
      conversation_id: CONVERSATION_ID,
      ticket_id: null,
      issue_id: null,
      created_at: `2026-12-28T04:10:${String(seq).padStart(2, "0")}Z`,
      data,
    };
    act(() => {
      applyProjectEventToCache(queryClient, event);
      useProjectEvents.getState().applyEvent(event);
    });
  }

  it("shows thinking → deltas → completed, updates avatar state, and refetch keeps final content", async () => {
    const userMessage = makeMessage({
      id: "m_user",
      content: "介绍下这个项目",
      status: "completed",
      created_at: "2026-12-28T04:05:00Z",
    });
    const apiState: MockState = {
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [userMessage] },
      cards: [],
    };
    installChatApi(apiState);
    const { queryClient } = renderChat();

    expect(await screen.findByText("介绍下这个项目")).toBeInTheDocument();

    // message.created(processing, empty) -> thinking placeholder + thinking avatar.
    dispatchEvent(queryClient, 1, "message.created", {
      message: {
        id: "m_stream",
        conversation_id: CONVERSATION_ID,
        role: "bot",
        agent_key: "milo",
        status: "processing",
        content: "",
        created_at: "2026-12-28T04:10:00Z",
      },
    });
    const streamMessage = await screen.findByTestId("message-m_stream");
    expect(streamMessage).toHaveAttribute("data-message-status", "processing");
    expect(streamMessage).toHaveAttribute("data-streaming", "true");
    expect(within(streamMessage).getByTestId("message-thinking")).toHaveTextContent("思考中…");
    expect(within(streamMessage).getByTestId("typing-dots")).toBeInTheDocument();
    expect(within(streamMessage).getByTestId("bot-avatar")).toHaveAttribute("data-state", "thinking");
    expect(within(streamMessage).queryByTestId("streaming-caret")).not.toBeInTheDocument();

    // Live bot.status drives the message avatar (working) while deltas arrive.
    dispatchEvent(queryClient, 2, "bot.status", { agent_key: "milo", status: "working" });
    await waitFor(() =>
      expect(within(streamMessage).getByTestId("bot-avatar")).toHaveAttribute("data-state", "working"),
    );

    dispatchEvent(queryClient, 3, "message.delta", {
      message_id: "m_stream",
      conversation_id: CONVERSATION_ID,
      delta: "**你好**",
    });
    await waitFor(() => expect(within(streamMessage).getByText("你好").tagName).toBe("STRONG"));
    expect(within(streamMessage).queryByTestId("message-thinking")).not.toBeInTheDocument();
    expect(within(streamMessage).getByTestId("streaming-caret")).toBeInTheDocument();

    dispatchEvent(queryClient, 4, "message.delta", {
      message_id: "m_stream",
      conversation_id: CONVERSATION_ID,
      delta: "，世界",
    });
    await waitFor(() => expect(streamMessage).toHaveTextContent("你好，世界"));
    expect(streamMessage).toHaveAttribute("data-streaming", "true");

    // completed replaces text with authoritative full content and stops the streaming UI.
    dispatchEvent(queryClient, 5, "message.updated", {
      message: {
        id: "m_stream",
        status: "completed",
        content: "**你好**，世界！最终版",
      },
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_stream")).toHaveAttribute("data-message-status", "completed"),
    );
    const completedMessage = screen.getByTestId("message-m_stream");
    expect(completedMessage).toHaveTextContent("你好，世界！最终版");
    expect(completedMessage).not.toHaveAttribute("data-streaming");
    expect(within(completedMessage).queryByTestId("streaming-caret")).not.toBeInTheDocument();
    expect(within(completedMessage).queryByTestId("message-thinking")).not.toBeInTheDocument();

    dispatchEvent(queryClient, 6, "bot.status", { agent_key: "milo", status: "done" });
    await waitFor(() =>
      expect(within(screen.getByTestId("message-m_stream")).getByTestId("bot-avatar")).toHaveAttribute(
        "data-state",
        "done",
      ),
    );

    // Refetching the conversation keeps the final content (server snapshot).
    apiState.messages[CONVERSATION_ID] = [
      userMessage,
      makeMessage({
        id: "m_stream",
        role: "bot",
        agent_key: "milo",
        status: "completed",
        content: "**你好**，世界！最终版",
        created_at: "2026-12-28T04:10:00Z",
      }),
    ];
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: qk.messages(CONVERSATION_ID) });
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_stream")).toHaveTextContent("你好，世界！最终版"),
    );
    expect(screen.getAllByTestId("message-m_stream")).toHaveLength(1);
  });

  it("shows a failed state instead of a stuck streaming indicator", async () => {
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [] },
      cards: [],
    });
    const { queryClient } = renderChat();
    expect(await screen.findByTestId("chat-empty")).toBeInTheDocument();

    dispatchEvent(queryClient, 1, "message.created", {
      message: {
        id: "m_fail",
        conversation_id: CONVERSATION_ID,
        role: "bot",
        agent_key: "milo",
        status: "processing",
        content: "",
        created_at: "2026-12-28T04:10:00Z",
      },
    });
    expect(await screen.findByTestId("message-thinking")).toBeInTheDocument();

    dispatchEvent(queryClient, 2, "message.delta", {
      message_id: "m_fail",
      conversation_id: CONVERSATION_ID,
      delta: "部分回复",
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_fail")).toHaveTextContent("部分回复"),
    );

    dispatchEvent(queryClient, 3, "message.updated", {
      message: {
        id: "m_fail",
        status: "failed",
        error: { code: "upstream_error", message: "模型调用失败" },
      },
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_fail")).toHaveAttribute("data-message-status", "failed"),
    );
    const failedMessage = screen.getByTestId("message-m_fail");
    expect(failedMessage).not.toHaveAttribute("data-streaming");
    expect(within(failedMessage).queryByTestId("streaming-caret")).not.toBeInTheDocument();
    expect(within(failedMessage).queryByTestId("message-thinking")).not.toBeInTheDocument();
    expect(within(failedMessage).getByTestId("message-failed")).toHaveTextContent("模型调用失败");
    expect(within(failedMessage).getByTestId("message-failed")).toHaveTextContent("upstream_error");
    expect(within(failedMessage).getByTestId("bot-avatar")).toHaveAttribute("data-state", "blocked");
  });

  it("follows streaming growth near the bottom and stops after scrolling up", async () => {
    const userMessage = makeMessage({
      id: "m_user",
      content: "写个长回复",
      status: "completed",
      created_at: "2026-12-28T04:05:00Z",
    });
    installChatApi({
      conversations: [CONVERSATION],
      messages: { [CONVERSATION_ID]: [userMessage] },
      cards: [],
    });
    const { queryClient } = renderChat();
    expect(await screen.findByText("写个长回复")).toBeInTheDocument();

    const timeline = screen.getByTestId("chat-timeline");
    let height = 1000;
    Object.defineProperty(timeline, "scrollHeight", {
      configurable: true,
      get: () => height,
    });
    Object.defineProperty(timeline, "clientHeight", { configurable: true, value: 300 });
    timeline.scrollTop = height;
    fireEvent.scroll(timeline);

    dispatchEvent(queryClient, 1, "message.created", {
      message: {
        id: "m_scroll",
        conversation_id: CONVERSATION_ID,
        role: "bot",
        agent_key: "milo",
        status: "processing",
        content: "",
        created_at: "2026-12-28T04:10:00Z",
      },
    });
    await screen.findByTestId("message-m_scroll");
    expect(timeline.scrollTop).toBe(1000);

    height = 1200;
    dispatchEvent(queryClient, 2, "message.delta", {
      message_id: "m_scroll",
      conversation_id: CONVERSATION_ID,
      delta: "第一段流式内容",
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_scroll")).toHaveTextContent("第一段流式内容"),
    );
    expect(timeline.scrollTop).toBe(1200);

    // User scrolls up: further growth must not yank the viewport back to the bottom.
    timeline.scrollTop = 400;
    fireEvent.scroll(timeline);
    height = 1400;
    dispatchEvent(queryClient, 3, "message.delta", {
      message_id: "m_scroll",
      conversation_id: CONVERSATION_ID,
      delta: "，第二段继续增长",
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_scroll")).toHaveTextContent("第二段继续增长"),
    );
    expect(timeline.scrollTop).toBe(400);

    // Returning near the bottom resumes following later growth.
    timeline.scrollTop = 1100;
    fireEvent.scroll(timeline);
    height = 1700;
    dispatchEvent(queryClient, 4, "message.delta", {
      message_id: "m_scroll",
      conversation_id: CONVERSATION_ID,
      delta: "，回到近底后恢复跟随",
    });
    await waitFor(() =>
      expect(screen.getByTestId("message-m_scroll")).toHaveTextContent("回到近底后恢复跟随"),
    );
    expect(timeline.scrollTop).toBe(1700);
  });

  it("scrolls to the bottom when switching conversations even after scrolling up", async () => {
    installChatApi({
      conversations: [CONVERSATION, C2],
      messages: {
        [CONVERSATION_ID]: [makeMessage({ id: "m_c1", content: "会话一" })],
        c_2: [makeMessage({ id: "m_c2", conversation_id: "c_2", content: "会话二" })],
      },
      cards: [],
    });
    const { queryClient, rerender } = renderChat();
    expect(await screen.findByText("会话一")).toBeInTheDocument();
    const timeline = screen.getByTestId("chat-timeline");
    let height = 1000;
    Object.defineProperty(timeline, "scrollHeight", {
      configurable: true,
      get: () => height,
    });
    Object.defineProperty(timeline, "clientHeight", { configurable: true, value: 300 });
    timeline.scrollTop = 100;
    fireEvent.scroll(timeline);

    height = 1500;
    rerender(
      <QueryClientProvider client={queryClient}>
        <ChatPane
          projectId={PROJECT_ID}
          conversationId="c_2"
          onSelectConversation={vi.fn()}
          onOpenPreview={vi.fn()}
        />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("会话二")).toBeInTheDocument();
    await waitFor(() => expect(timeline.scrollTop).toBe(1500));
  });
});
