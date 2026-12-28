import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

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

describe("BotAvatar prototype glyphs", () => {
  it.each(BOT_IDS)("renders the exact prototype %s glyph as a bare SVG", (agent) => {
    const glyph = PROTOTYPE_GLYPHS[agent];
    render(<BotAvatar agent={agent} state="working" size={30} label={`${agent} avatar`} />);

    const svg = screen.getByTestId("bot-avatar");
    expect(svg.tagName.toLowerCase()).toBe("svg");
    expect(svg).toHaveAttribute("viewBox", "0 0 100 100");
    expect(svg).toHaveAttribute("width", "30");
    expect(svg).toHaveAttribute("height", "30");
    expect(svg).toHaveAttribute("data-agent", agent);
    expect(svg).toHaveAttribute("data-state", "working");
    expect(svg).toHaveAttribute("aria-label", `${agent} avatar`);
    expect(svg.getAttribute("class")).toBe("bot-avatar");

    const path = svg.querySelector("path");
    expect(path).not.toBeNull();
    expect(path?.getAttribute("fill")).toBe(glyph.color);
    expect(path?.getAttribute("d")).toBe(glyph.d);

    const eyes = [...svg.querySelectorAll("ellipse")];
    expect(eyes).toHaveLength(2);
    eyes.forEach((eye, index) => {
      const expected = glyph.eyes[index];
      expect(eye.getAttribute("cx")).toBe(String(expected.cx));
      expect(eye.getAttribute("cy")).toBe(String(expected.cy));
      expect(eye.getAttribute("rx")).toBe(String(expected.rx));
      expect(eye.getAttribute("ry")).toBe(String(expected.ry));
      expect(eye.getAttribute("fill")).toBe("#151515");
    });
  });

  it("defaults the accessible label from the agent profile and falls back to Milo for unknown keys", () => {
    const { rerender } = render(<BotAvatar agent="nova" />);
    expect(screen.getByTestId("bot-avatar")).toHaveAttribute("aria-label", "Nova avatar");

    rerender(<BotAvatar agent="someone_else" state="idle" />);
    const svg = screen.getByTestId("bot-avatar");
    expect(svg).toHaveAttribute("data-agent", "milo");
    expect(svg).toHaveAttribute("aria-label", "Milo avatar");
    expect(svg.querySelector("path")?.getAttribute("fill")).toBe("#f8a01c");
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
