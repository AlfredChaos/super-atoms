import type { ReactElement } from "react";

import { normalizedBotId } from "@/lib/agent";
import { BOT_PROFILES, type AvatarState, type BotId } from "@/lib/avatar-state";

export interface BotAvatarProps {
  /** Agent key (`milo` / `nova` / `pip` / `scout`); unknown keys fall back to the Milo glyph. */
  agent: string;
  state?: AvatarState;
  size?: number;
  label?: string;
  className?: string;
}

interface Glyph {
  color: string;
  path: string;
  eyes: Array<{ cx: number; cy: number; rx: number; ry: number }>;
}

/**
 * Exact flat glyphs from prototype/direction-g.html (`#av-cat|av-rocket|av-shield|av-magnifier`).
 * Bare SVG, no border/background/rounded container.
 */
const GLYPHS: Record<BotId, Glyph> = {
  milo: {
    color: "#f8a01c",
    path: "M50 23C68 23 82 30 82 45C82 58 68 65 50 65C32 65 18 58 18 45C18 30 32 23 50 23ZM24 42C21 32 20 22 22 15C23 11 26 10 29 12C34 16 39 21 44 28L36 42ZM64 42L56 28C61 21 66 16 71 12C74 10 77 11 78 15C80 22 79 32 76 42ZM38 56L62 56C70 56 74 66 74 76C74 83 70 86 63 86L37 86C30 86 26 83 26 76C26 66 30 56 38 56ZM70 72C77 74 81 70 80 64C79 60 81 57 84 58C87 59 88.5 63 88 68C87 77 80 83 70 81Z",
    eyes: [
      { cx: 41.5, cy: 43, rx: 2.4, ry: 6.6 },
      { cx: 58.5, cy: 43, rx: 2.4, ry: 6.6 },
    ],
  },
  nova: {
    color: "#1f7cf2",
    path: "M46 10C48 8.5 52 8.5 54 10C64 17 71 29 71 44V69C71 74 68 77 63 77H37C32 77 29 74 29 69V44C29 29 36 17 46 10ZM65 50L70.5 52C79 57 87 68 87 81C87 85.5 84 88 80.5 86.5L65 76ZM35 76L19.5 86.5C16 88 13 85.5 13 81C13 68 21 57 29.5 52L35 50ZM41 74H59C60 82 56 88 50 91C44 88 40 82 41 74Z",
    eyes: [
      { cx: 42.5, cy: 46, rx: 2.3, ry: 6.3 },
      { cx: 57.5, cy: 46, rx: 2.3, ry: 6.3 },
    ],
  },
  pip: {
    color: "#1fbf68",
    path: "M50 14C60 18 72 18 82 16Q86 16 86 20L86 46C86 64 72 78 54 86.5Q50 88.5 46 86.5C28 78 14 64 14 46L14 20Q14 16 18 16C28 18 40 18 50 14Z",
    eyes: [
      { cx: 41.5, cy: 42, rx: 2.5, ry: 7 },
      { cx: 58.5, cy: 42, rx: 2.5, ry: 7 },
    ],
  },
  scout: {
    color: "#8b5cf6",
    path: "M41 12A29 29 0 0 1 64.44 58.08L68.50 62.13A8 8 0 0 1 75.65 64.33L87.67 76.36A8 8 0 1 1 76.36 87.67L64.33 75.65A8 8 0 0 1 62.13 68.50L58.08 64.44A29 29 0 1 1 41 12Z",
    eyes: [
      { cx: 32.5, cy: 40, rx: 2.5, ry: 7 },
      { cx: 49.5, cy: 40, rx: 2.5, ry: 7 },
    ],
  },
};

/** Flat prototype avatar glyph; state is exposed via `data-state` for subtle CSS motion. */
export function BotAvatar({
  agent,
  state = "idle",
  size = 96,
  label,
  className,
}: BotAvatarProps): ReactElement {
  const id = normalizedBotId(agent) ?? "milo";
  const glyph = GLYPHS[id];
  const accessibleLabel = label ?? `${BOT_PROFILES[id].name} avatar`;
  return (
    <svg
      data-testid="bot-avatar"
      data-agent={id}
      data-state={state}
      viewBox="0 0 100 100"
      width={size}
      height={size}
      role="img"
      aria-label={accessibleLabel}
      className={className ? `bot-avatar ${className}` : "bot-avatar"}
      style={{ flex: "none" }}
    >
      <path d={glyph.path} fill={glyph.color} />
      {glyph.eyes.map((eye) => (
        <ellipse
          key={eye.cx}
          cx={eye.cx}
          cy={eye.cy}
          rx={eye.rx}
          ry={eye.ry}
          fill="#151515"
        />
      ))}
    </svg>
  );
}
