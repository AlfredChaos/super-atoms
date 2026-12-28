import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChatPane } from "@/components/ChatPane";
import { createQueryClient } from "@/lib/query-client";
import type { Conversation, Message } from "@/lib/types";
import { CONVERSATION_ID, OVERVIEW, PROJECT_ID, SESSION } from "./fixtures";
import { installFetch, jsonResponse, type MockRequest } from "./mock-api";

const CONVERSATION: Conversation = {
  id: CONVERSATION_ID,
  project_id: PROJECT_ID,
  title: "新会话 2",
  status: "active",
  current_branch: "main",
  current_version_id: null,
};

const LONG_USER_TEXT =
  "帮我把预约表单的主色换成陶土橙，预约按钮文字改成预约到店，同时检查手机端布局有没有溢出问题";

const MESSAGES: Message[] = [
  {
    id: "m_user",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    role: "user",
    agent_key: null,
    status: "completed",
    queue_order: 1,
    reply_to_message_id: null,
    content: LONG_USER_TEXT,
    attachments: [],
    card_id: null,
    error: null,
    created_at: "2026-12-28T04:05:00Z",
    updated_at: "2026-12-28T04:05:00Z",
  },
  {
    id: "m_bot",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    role: "bot",
    agent_key: "milo",
    status: "completed",
    queue_order: 2,
    reply_to_message_id: "m_user",
    content: "沿用上一版接着改，不重新拆。",
    attachments: [],
    card_id: null,
    error: null,
    created_at: "2026-12-28T04:05:02Z",
    updated_at: "2026-12-28T04:05:02Z",
  },
];

function installApi() {
  return installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === "/api/session") return jsonResponse(SESSION);
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/conversations`) {
      return jsonResponse({ items: [CONVERSATION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/conversations/${CONVERSATION_ID}/messages`) {
      return jsonResponse({ items: MESSAGES, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/cards`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    return undefined;
  });
}

function renderChat() {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <ChatPane
        projectId={PROJECT_ID}
        conversationId={CONVERSATION_ID}
        onSelectConversation={vi.fn()}
        onOpenPreview={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ChatPane right-edge history rail", () => {
  it("renders message ticks, shows a summary tooltip on hover, jumps on click and supports keyboard navigation", async () => {
    installApi();
    renderChat();

    expect(await screen.findByTestId("message-m_user")).toBeInTheDocument();
    const rail = await screen.findByTestId("chat-rail");
    expect(rail).toHaveAttribute("aria-label", "聊天历史定位");

    const tick0 = within(rail).getByTestId("chat-rail-tick-0");
    const tick1 = within(rail).getByTestId("chat-rail-tick-1");
    expect(tick0).toHaveAttribute("data-kind", "user");
    expect(tick1).toHaveAttribute("data-kind", "bot");
    expect(tick0).toHaveAccessibleName(/^你：/);
    expect(tick1).toHaveAccessibleName(/^Milo：/);

    // Tooltip is only rendered on hover/focus (no duplicate text nodes by default).
    expect(within(rail).queryByTestId("chat-rail-tooltip-0")).not.toBeInTheDocument();
    fireEvent.mouseEnter(tick0);
    const tip = within(rail).getByTestId("chat-rail-tooltip-0");
    expect(tip).toHaveTextContent("你");
    expect(tip).toHaveTextContent(LONG_USER_TEXT.slice(0, 40));
    expect(tip).toHaveTextContent("…");
    expect(tip).not.toHaveTextContent(LONG_USER_TEXT);
    fireEvent.mouseLeave(tick0);
    expect(within(rail).queryByTestId("chat-rail-tooltip-0")).not.toBeInTheDocument();

    // Focus also reveals the tooltip.
    fireEvent.focus(tick1);
    expect(within(rail).getByTestId("chat-rail-tooltip-1")).toHaveTextContent(
      "沿用上一版接着改",
    );

    // Keyboard arrow moves focus between ticks.
    tick1.focus();
    fireEvent.keyDown(tick1, { key: "ArrowUp" });
    expect(document.activeElement).toBe(tick0);

    // Click marks the tick active and scrolls the timeline to that anchor.
    const timeline = screen.getByTestId("chat-timeline");
    let scrolledTo: number | null = null;
    Object.defineProperty(timeline, "scrollTo", {
      configurable: true,
      value: (options: ScrollToOptions) => {
        scrolledTo = options.top ?? null;
      },
    });
    fireEvent.click(tick0);
    await waitFor(() => expect(tick0).toHaveAttribute("data-active", "true"));
    expect(tick0).toHaveAttribute("aria-current", "true");
    expect(scrolledTo).not.toBeNull();
  });

  it("derives a short conversation tab title from the first user message for untitled drafts", async () => {
    installApi();
    renderChat();

    const tabs = await screen.findByTestId("conversation-tabs");
    await waitFor(() =>
      expect(within(tabs).getByRole("tab").textContent ?? "").toMatch(/^帮我把预约表单/),
    );
    expect(within(tabs).getByRole("tab").textContent).not.toContain("新会话 2");
  });
});
