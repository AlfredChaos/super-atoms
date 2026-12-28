import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  mountAvatar: vi.fn(),
  update: vi.fn(),
  destroy: vi.fn(),
}));

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: mocks.mountAvatar,
}));

import { BotAvatar } from "@/components/BotAvatar";
import {
  AVATAR_STATES,
  avatarState,
  BOT_IDS,
  BOT_PROFILES,
  BOT_STATUS_TO_AVATAR,
} from "@/lib/avatar-state";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";

interface FakeMediaQueryList {
  matches: boolean;
  media: string;
  listeners: Array<(event: { matches: boolean }) => void>;
  addEventListener: (type: string, listener: (event: { matches: boolean }) => void) => void;
  removeEventListener: (type: string, listener: (event: { matches: boolean }) => void) => void;
}

function installMatchMedia(matches: boolean): FakeMediaQueryList {
  const media: FakeMediaQueryList = {
    matches,
    media: "(prefers-reduced-motion: reduce)",
    listeners: [],
    addEventListener: (_type, listener) => {
      media.listeners.push(listener);
    },
    removeEventListener: (_type, listener) => {
      media.listeners = media.listeners.filter((item) => item !== listener);
    },
  };
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: vi.fn().mockReturnValue(media),
  });
  return media;
}

beforeEach(() => {
  mocks.update.mockReset();
  mocks.destroy.mockReset();
  mocks.mountAvatar.mockReset();
  mocks.mountAvatar.mockReturnValue({ update: mocks.update, destroy: mocks.destroy });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("avatarState mapping", () => {
  it("keeps the six canonical states and folds product statuses", () => {
    expect([...AVATAR_STATES]).toEqual([
      "idle",
      "thinking",
      "working",
      "waiting",
      "blocked",
      "done",
    ]);
    for (const state of AVATAR_STATES) {
      expect(BOT_STATUS_TO_AVATAR[state]).toBe(state);
      expect(avatarState(state)).toBe(state);
    }
    expect(avatarState("queued")).toBe("idle");
    expect(avatarState("assigned")).toBe("thinking");
    expect(avatarState("running")).toBe("working");
    expect(avatarState("awaiting_approval")).toBe("waiting");
    expect(avatarState("failed")).toBe("blocked");
    expect(avatarState("completed")).toBe("done");
    expect(avatarState("cancelled")).toBe("idle");
    expect(avatarState("unknown-status")).toBe("idle");
    expect(avatarState(null)).toBe("idle");
  });

  it("defines the four bots with CONCEPT brand colors and built-in examples", () => {
    expect([...BOT_IDS]).toEqual(["milo", "nova", "pip", "scout"]);
    expect(BOT_PROFILES.milo).toMatchObject({ color: "#f8a01c", exampleId: "chat" });
    expect(BOT_PROFILES.nova).toMatchObject({ color: "#1f7cf2", exampleId: "lightbulb" });
    expect(BOT_PROFILES.pip).toMatchObject({ color: "#1fbf68", exampleId: "barbell" });
    expect(BOT_PROFILES.scout).toMatchObject({ color: "#8b5cf6", exampleId: "sprout" });
  });
});

describe("BotAvatar React wrapper", () => {
  it("mounts once, updates on state change, and destroys on unmount", () => {
    installMatchMedia(false);
    const { rerender, unmount } = render(
      <BotAvatar exampleId="chat" color="#f8a01c" state="working" label="Milo" />,
    );

    expect(mocks.mountAvatar).toHaveBeenCalledTimes(1);
    const [host, initialOptions] = mocks.mountAvatar.mock.calls[0] as [HTMLDivElement, Record<string, unknown>];
    expect(host).toBeInstanceOf(HTMLDivElement);
    expect(initialOptions).toMatchObject({
      color: "#f8a01c",
      state: "working",
      still: false,
      reducedMotion: false,
      followPointer: false,
      label: "Milo",
    });
    expect(host).toHaveAttribute("data-state", "working");
    expect(host).toHaveAttribute("data-still", "false");

    rerender(<BotAvatar exampleId="chat" color="#f8a01c" state="blocked" label="Milo" />);
    expect(mocks.mountAvatar).toHaveBeenCalledTimes(1);
    expect(mocks.update).toHaveBeenLastCalledWith(
      expect.objectContaining({ state: "blocked", still: false }),
    );
    expect(screen.getByTestId("bot-avatar")).toHaveAttribute("data-state", "blocked");

    unmount();
    expect(mocks.destroy).toHaveBeenCalledTimes(1);
  });

  it("switches to static SVG fallback under prefers-reduced-motion and reacts to changes", () => {
    const media = installMatchMedia(false);
    render(
      <BotAvatar exampleId="chat" color="#f8a01c" state="working" followPointer label="Milo" />,
    );
    expect(mocks.mountAvatar.mock.calls[0][1]).toMatchObject({
      still: false,
      reducedMotion: false,
      followPointer: true,
    });

    act(() => {
      media.matches = true;
      for (const listener of media.listeners) listener({ matches: true });
    });

    expect(mocks.update).toHaveBeenLastCalledWith(
      expect.objectContaining({
        still: true,
        reducedMotion: true,
        followPointer: false,
        state: "working",
      }),
    );
    expect(screen.getByTestId("bot-avatar")).toHaveAttribute("data-still", "true");

    act(() => {
      media.matches = false;
      for (const listener of media.listeners) listener({ matches: false });
    });
    expect(mocks.update).toHaveBeenLastCalledWith(
      expect.objectContaining({ still: false, reducedMotion: false, followPointer: true }),
    );
  });

  it("mounts straight into the static fallback when reduced motion is already active", () => {
    installMatchMedia(true);
    render(<BotAvatar exampleId="chat" color="#f8a01c" state="idle" />);
    expect(mocks.mountAvatar.mock.calls[0][1]).toMatchObject({
      still: true,
      reducedMotion: true,
      followPointer: false,
    });
    expect(screen.getByTestId("bot-avatar")).toHaveAttribute("data-still", "true");
  });
});

describe("avatar states driven by project SSE", () => {
  function envelope(seq: number, type: string, data: Record<string, unknown>): ProjectEventEnvelope {
    return {
      seq,
      type,
      project_id: "p_demo",
      conversation_id: "c_1",
      ticket_id: null,
      issue_id: null,
      created_at: `2026-12-28T04:00:${String(seq).padStart(2, "0")}Z`,
      data,
    };
  }

  it("moves idle → thinking → working → waiting → done and ignores duplicate seq", () => {
    const store = useProjectEvents.getState();
    store.resetForProject("p_demo");
    expect(store.applyEvent(envelope(1, "bot.status", { agent_key: "nova", status: "thinking" })).status).toBe("applied");
    expect(useProjectEvents.getState().bots.nova).toBe("thinking");
    store.applyEvent(envelope(2, "bot.status", { agent_key: "nova", status: "working" }));
    expect(useProjectEvents.getState().bots.nova).toBe("working");

    store.applyEvent(envelope(3, "run.step", {
      ticket_id: "t_1",
      assignment_id: "a_1",
      agent_key: "nova",
      step_index: 0,
      title: "写入页面",
      status: "working",
    }));
    expect(useProjectEvents.getState().bots.nova).toBe("working");

    store.applyEvent(envelope(4, "request.created", {
      request: { id: "r_1", kind: "approval", status: "pending", ticket_id: "t_1", card_id: "card_1" },
    }));
    expect(useProjectEvents.getState().bots.nova).toBe("waiting");
    store.applyEvent(envelope(5, "bot.status", { agent_key: "nova", status: "done" }));
    expect(useProjectEvents.getState().bots.nova).toBe("done");

    // Duplicate/replayed seq is ignored by the store (no avatar flicker/duplicate render).
    expect(store.applyEvent(envelope(5, "bot.status", { agent_key: "nova", status: "idle" }))).toEqual({
      status: "duplicate",
      seq: 5,
    });
    expect(useProjectEvents.getState().bots.nova).toBe("done");
    store.resetForProject("p_demo");
  });
});
