import { useEffect, useRef, type ReactElement } from "react";
import { mountAvatar, type MountedAvatar } from "open-bot-avatar/dom";

import { normalizedBotId } from "@/lib/agent";
import { BOT_PROFILES, type AvatarState } from "@/lib/avatar-state";
import { BOT_AVATAR_DEFINITIONS } from "@/lib/bot-avatar-definitions";
import { usePrefersReducedMotion } from "@/lib/use-prefers-reduced-motion";

export interface BotAvatarProps {
  /** Agent key (`milo` / `nova` / `pip` / `scout`); unknown keys fall back to the Milo glyph. */
  agent: string;
  state?: AvatarState;
  size?: number;
  label?: string;
  className?: string;
}

const EYE_COLOR = "#151515";

/**
 * Animated bot avatar (open-bot-avatar/dom). Mounts once per agent definition,
 * forwards state changes through `update({ state })`, honors
 * `prefers-reduced-motion` with a static render (`still: true`), and destroys
 * the animation on unmount. Bare glyph: no border/background container.
 */
export function BotAvatar({
  agent,
  state = "idle",
  size = 96,
  label,
  className,
}: BotAvatarProps): ReactElement {
  const id = normalizedBotId(agent) ?? "milo";
  const profile = BOT_PROFILES[id];
  const accessibleLabel = label ?? `${profile.name} avatar`;
  const reducedMotion = usePrefersReducedMotion();
  const hostRef = useRef<HTMLDivElement>(null);
  const mountedRef = useRef<MountedAvatar | null>(null);
  const appliedRef = useRef<{ state: AvatarState; still: boolean; label: string } | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const avatar = mountAvatar(host, {
      definition: BOT_AVATAR_DEFINITIONS[id],
      color: profile.color,
      eyeColor: EYE_COLOR,
      state,
      still: reducedMotion,
      reducedMotion,
      label: accessibleLabel,
    });
    mountedRef.current = avatar;
    appliedRef.current = { state, still: reducedMotion, label: accessibleLabel };
    return () => {
      avatar.destroy();
      if (mountedRef.current === avatar) mountedRef.current = null;
      appliedRef.current = null;
    };
    // Mount once per agent definition; option changes go through update().
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    const avatar = mountedRef.current;
    if (!avatar) return;
    const applied = appliedRef.current;
    if (
      applied &&
      applied.state === state &&
      applied.still === reducedMotion &&
      applied.label === accessibleLabel
    ) {
      return;
    }
    avatar.update({
      state,
      still: reducedMotion,
      reducedMotion,
      label: accessibleLabel,
    });
    appliedRef.current = { state, still: reducedMotion, label: accessibleLabel };
  }, [state, reducedMotion, accessibleLabel]);

  return (
    <div
      ref={hostRef}
      data-testid="bot-avatar"
      data-agent={id}
      data-state={state}
      role="img"
      aria-label={accessibleLabel}
      className={className ? `bot-avatar ${className}` : "bot-avatar"}
      style={{ width: size, height: size, flex: "none" }}
    />
  );
}
