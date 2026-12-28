import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderAvatarSvg, validateAvatar } from "open-bot-avatar";
import type { AvatarOptions } from "open-bot-avatar/dom";

const avatarMocks = vi.hoisted(() => {
  const update = vi.fn();
  const destroy = vi.fn();
  const mount = vi.fn((_host: HTMLElement, _options: unknown) => ({ update, destroy }));
  return { mount, update, destroy };
});

vi.mock("open-bot-avatar/dom", () => ({
  mountAvatar: avatarMocks.mount,
}));

import { BotAvatar } from "@/components/BotAvatar";
import { ActivityCard } from "@/components/chat/ActivityCard";
import {
  AVATAR_STATES,
  avatarState,
  BOT_IDS,
  BOT_PROFILES,
  BOT_STATUS_TO_AVATAR,
} from "@/lib/avatar-state";
import { BOT_AVATAR_DEFINITIONS } from "@/lib/bot-avatar-definitions";
import type { ActivityGroup } from "@/lib/run-activity";
import { useProjectEvents } from "@/lib/sse-store";
import type { ProjectEventEnvelope } from "@/lib/sse";
import { REDUCED_MOTION_QUERY } from "@/lib/use-prefers-reduced-motion";

const PROTOTYPE_GLYPHS: Record<
  string,
  { color: string; d: string; eyes: Array<{ cx: number; cy: number; rx: number; ry: number }> }
> = {
  milo: {
    color: "#f8a01c",
    d: "M50 23C68 23 82 30 82 45C82 58 68 65 50 65C32 65 18 58 18 45C18 30 32 23 50 23ZM24 42C21 32 20 22 22 15C23 11 26 10 29 12C34 16 39 21 44 28L36 42ZM64 42L56 28C61 21 66 16 71 12C74 10 77 11 78 15C80 22 79 32 76 42ZM38 56L62 56C70 56 74 66 74 76C74 83 70 86 63 86L37 86C30 86 26 83 26 76C26 66 30 56 38 56ZM70 72C77 74 81 70 80 64C79 60 81 57 84 58C87 59 88.5 63 88 68C87 77 80 83 70 81Z",
    eyes: [
      { cx: 41.5, cy: 43, rx: 2.4, ry: 6.6 },
      { cx: 58.5, cy: 43, rx: 2.4, ry: 6.6 },
    ],
  },
  nova: {
    color: "#1f7cf2",
    d: "M46 10C48 8.5 52 8.5 54 10C64 17 71 29 71 44V69C71 74 68 77 63 77H37C32 77 29 74 29 69V44C29 29 36 17 46 10ZM65 50L70.5 52C79 57 87 68 87 81C87 85.5 84 88 80.5 86.5L65 76ZM35 76L19.5 86.5C16 88 13 85.5 13 81C13 68 21 57 29.5 52L35 50ZM41 74H59C60 82 56 88 50 91C44 88 40 82 41 74Z",
    eyes: [
      { cx: 42.5, cy: 46, rx: 2.3, ry: 6.3 },
      { cx: 57.5, cy: 46, rx: 2.3, ry: 6.3 },
    ],
  },
  pip: {
    color: "#1fbf68",
    d: "M50 14C60 18 72 18 82 16Q86 16 86 20L86 46C86 64 72 78 54 86.5Q50 88.5 46 86.5C28 78 14 64 14 46L14 20Q14 16 18 16C28 18 40 18 50 14Z",
    eyes: [
      { cx: 41.5, cy: 42, rx: 2.5, ry: 7 },
      { cx: 58.5, cy: 42, rx: 2.5, ry: 7 },
    ],
  },
  scout: {
    color: "#8b5cf6",
    d: "M41 12A29 29 0 0 1 64.44 58.08L68.50 62.13A8 8 0 0 1 75.65 64.33L87.67 76.36A8 8 0 1 1 76.36 87.67L64.33 75.65A8 8 0 0 1 62.13 68.50L58.08 64.44A29 29 0 1 1 41 12Z",
    eyes: [
      { cx: 32.5, cy: 40, rx: 2.5, ry: 7 },
      { cx: 49.5, cy: 40, rx: 2.5, ry: 7 },
    ],
  },
};

function mockReducedMotion(reduced: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    matches: reduced && query === REDUCED_MOTION_QUERY,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

beforeEach(() => {
  useProjectEvents.getState().resetForProject("p_demo");
  avatarMocks.mount.mockClear();
  avatarMocks.update.mockClear();
  avatarMocks.destroy.mockClear();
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

  it("defines the four bots with CONCEPT/prototype colors and role labels", () => {
    expect([...BOT_IDS]).toEqual(["milo", "nova", "pip", "scout"]);
    expect(BOT_PROFILES.milo).toMatchObject({
      color: "#f8a01c",
      role: "管家 · 接待、调度、汇总",
    });
    expect(BOT_PROFILES.nova).toMatchObject({
      color: "#1f7cf2",
      role: "编码 · 页面与文件",
    });
    expect(BOT_PROFILES.pip).toMatchObject({
      color: "#1fbf68",
      role: "质检 · 验收与部署",
    });
    expect(BOT_PROFILES.scout).toMatchObject({
      color: "#8b5cf6",
      role: "调研 · 资料与参考",
    });
    for (const id of BOT_IDS) {
      expect(BOT_PROFILES[id]).not.toHaveProperty("exampleId");
    }
  });
});

describe("BotAvatar definitions (open-bot-avatar contract)", () => {
  it.each(BOT_IDS)("validates the exact prototype %s silhouette and renders distinct states", (agent) => {
    const glyph = PROTOTYPE_GLYPHS[agent];
    const definition = BOT_AVATAR_DEFINITIONS[agent];

    expect(definition.version).toBe(1);
    expect(definition.id).toBe(agent);
    expect(definition.body.path).toBe(glyph.d);

    const result = validateAvatar(definition);
    expect(result.ok).toBe(true);
    if (!result.ok) return;

    const idle = renderAvatarSvg(result.value, {
      color: glyph.color,
      eyeColor: "#151515",
      state: "idle",
      size: 64,
      reducedMotion: true,
    });
    const thinking = renderAvatarSvg(result.value, {
      color: glyph.color,
      eyeColor: "#151515",
      state: "thinking",
      size: 64,
      reducedMotion: true,
    });
    const working = renderAvatarSvg(result.value, {
      color: glyph.color,
      eyeColor: "#151515",
      state: "working",
      size: 64,
      time: 1.2,
    });

    expect(idle).toContain(glyph.color);
    expect(thinking).not.toBe(idle);
    expect(working).not.toBe(idle);
  });
});

describe("BotAvatar open-bot-avatar mounting", () => {
  it("mounts an animated bare glyph, updates state, and destroys on unmount", () => {
    const { rerender, unmount } = render(
      <BotAvatar agent="nova" state="idle" size={30} label="Nova avatar" />,
    );
    const host = screen.getByTestId("bot-avatar");

    expect(host.tagName.toLowerCase()).toBe("div");
    expect(host).toHaveAttribute("data-agent", "nova");
    expect(host).toHaveAttribute("data-state", "idle");
    expect(host).toHaveAttribute("aria-label", "Nova avatar");
    expect(host).toHaveClass("bot-avatar");
    expect(host.style.width).toBe("30px");
    expect(host.style.height).toBe("30px");

    expect(avatarMocks.mount).toHaveBeenCalledTimes(1);
    expect(avatarMocks.mount.mock.calls[0][0]).toBe(host);
    const options = avatarMocks.mount.mock.calls[0][1] as AvatarOptions;
    expect(options.definition).toBe(BOT_AVATAR_DEFINITIONS.nova);
    expect(options.color).toBe("#1f7cf2");
    expect(options.eyeColor).toBe("#151515");
    expect(options.state).toBe("idle");
    expect(options.still).toBe(false);
    expect(options.reducedMotion).toBe(false);
    expect(options.label).toBe("Nova avatar");

    // Mounting does not call update redundantly.
    expect(avatarMocks.update).not.toHaveBeenCalled();

    for (const state of ["thinking", "working", "waiting", "blocked", "done"] as const) {
      rerender(<BotAvatar agent="nova" state={state} size={30} label="Nova avatar" />);
      expect(avatarMocks.mount).toHaveBeenCalledTimes(1);
      expect(avatarMocks.update).toHaveBeenLastCalledWith(
        expect.objectContaining({
          state,
          still: false,
          reducedMotion: false,
          label: "Nova avatar",
        }),
      );
      expect(host).toHaveAttribute("data-state", state);
    }

    rerender(<BotAvatar agent="nova" state="working" size={44} label="Nova avatar" />);
    expect(avatarMocks.mount).toHaveBeenCalledTimes(1);

    unmount();
    expect(avatarMocks.destroy).toHaveBeenCalledTimes(1);
  });

  it("falls back to Milo for unknown agent keys and defaults the accessible label", () => {
    const { rerender } = render(<BotAvatar agent="nova" />);
    expect(screen.getByTestId("bot-avatar")).toHaveAttribute("aria-label", "Nova avatar");
    expect(avatarMocks.mount).toHaveBeenCalledTimes(1);

    rerender(<BotAvatar agent="someone_else" state="idle" />);
    const host = screen.getByTestId("bot-avatar");
    expect(host).toHaveAttribute("data-agent", "milo");
    expect(host).toHaveAttribute("aria-label", "Milo avatar");
    // Definition change remounts with Milo's definition/color and destroys the old mount.
    expect(avatarMocks.destroy).toHaveBeenCalledTimes(1);
    expect(avatarMocks.mount).toHaveBeenCalledTimes(2);
    const options = avatarMocks.mount.mock.calls[1][1] as AvatarOptions;
    expect(options.definition).toBe(BOT_AVATAR_DEFINITIONS.milo);
    expect(options.color).toBe("#f8a01c");
  });

  it("renders statically under prefers-reduced-motion (still: true)", () => {
    mockReducedMotion(true);
    const { rerender, unmount } = render(
      <BotAvatar agent="milo" state="working" size={30} label="Milo avatar" />,
    );

    expect(avatarMocks.mount).toHaveBeenCalledTimes(1);
    const mountedOptions = avatarMocks.mount.mock.calls[0][1] as AvatarOptions;
    expect(mountedOptions.still).toBe(true);
    expect(mountedOptions.reducedMotion).toBe(true);
    expect(mountedOptions.state).toBe("working");

    rerender(<BotAvatar agent="milo" state="thinking" size={30} label="Milo avatar" />);
    expect(avatarMocks.update).toHaveBeenLastCalledWith(
      expect.objectContaining({ state: "thinking", still: true, reducedMotion: true }),
    );

    unmount();
    expect(avatarMocks.destroy).toHaveBeenCalledTimes(1);
  });
});

describe("ActivityCard avatar states", () => {
  const workingStep = {
    key: "step_1",
    number: 1,
    phase: "working" as const,
    title: "写入文件",
    pillLabel: null,
    pillValue: null,
    startedAt: 1_700_000_000_000,
  };

  function group(overrides: Partial<ActivityGroup>): ActivityGroup {
    return {
      key: "g_1",
      ticketId: "t_1",
      assignmentId: "a_1",
      agentKey: "nova",
      status: "working",
      steps: [workingStep],
      startedAt: 1_700_000_000_000,
      finishedAt: null,
      ...overrides,
    };
  }

  it("uses working/thinking/done/blocked for activity groups", () => {
    const { rerender } = render(<ActivityCard group={group({})} />);
    expect(
      within(screen.getByTestId("activity-card")).getByTestId("bot-avatar"),
    ).toHaveAttribute("data-state", "working");

    rerender(
      <ActivityCard
        group={group({
          steps: [{ ...workingStep, phase: "pending" }],
        })}
      />,
    );
    expect(screen.getByTestId("activity-card").querySelector("[data-testid='bot-avatar']")).toHaveAttribute(
      "data-state",
      "thinking",
    );

    rerender(<ActivityCard group={group({ status: "done", steps: [{ ...workingStep, phase: "done" }] })} />);
    expect(screen.getByTestId("activity-card").querySelector("[data-testid='bot-avatar']")).toHaveAttribute(
      "data-state",
      "done",
    );

    rerender(<ActivityCard group={group({ status: "failed", steps: [{ ...workingStep, phase: "failed" }] })} />);
    expect(screen.getByTestId("activity-card").querySelector("[data-testid='bot-avatar']")).toHaveAttribute(
      "data-state",
      "blocked",
    );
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
