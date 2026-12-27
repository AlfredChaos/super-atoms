import { useEffect, useRef, useState } from "react";
import { getExample, type AvatarState } from "open-bot-avatar";
import { mountAvatar, type AvatarOptions, type MountedAvatar } from "open-bot-avatar/dom";
import { usePrefersReducedMotion } from "@/lib/use-prefers-reduced-motion";

export interface BotAvatarProps {
  /** Built-in open-bot-avatar definition id (swap for generated brand glyphs when available). */
  exampleId: string;
  color: string;
  state?: AvatarState;
  size?: number;
  followPointer?: boolean;
  /** `"system"` follows prefers-reduced-motion; `true` forces the static SVG fallback. */
  reducedMotion?: boolean | "system";
  label?: string;
  className?: string;
}

const FALLBACK_EXAMPLE = "mug";

/**
 * React wrapper around open-bot-avatar@0.5.2:
 * - mounts once per host element and destroys on unmount (stops tracking/animation, clears DOM)
 * - swaps the six states via `update()`, easing between poses
 * - under prefers-reduced-motion (or reducedMotion=true) passes both `reducedMotion: true`
 *   and `still: true` so the library renders a static SVG instead of a canvas frame loop,
 *   and forces `followPointer: false`
 * - `followPointer` defaults to false (lists/rosters must not each attach pointer tracking)
 */
export function BotAvatar({
  exampleId,
  color,
  state = "idle",
  size = 96,
  followPointer = false,
  reducedMotion = "system",
  label,
  className,
}: BotAvatarProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const mountedRef = useRef<MountedAvatar | null>(null);
  const systemReduced = usePrefersReducedMotion();
  const reduced = reducedMotion === true || (reducedMotion === "system" && systemReduced);
  const definition = getExample(exampleId) ?? getExample(FALLBACK_EXAMPLE);
  if (!definition) throw new Error(`open-bot-avatar example not found: ${exampleId}`);
  const accessibleLabel = label ?? `${definition.name} avatar`;

  const [initialOptions] = useState<AvatarOptions>(() => ({
    definition,
    color,
    state,
    followPointer: reduced ? false : followPointer,
    reducedMotion: reduced,
    still: reduced,
    label: accessibleLabel,
  }));

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const avatar = mountAvatar(host, initialOptions);
    mountedRef.current = avatar;
    return () => {
      avatar.destroy();
      if (mountedRef.current === avatar) mountedRef.current = null;
    };
  }, [initialOptions]);

  useEffect(() => {
    mountedRef.current?.update({
      definition,
      color,
      state,
      followPointer: reduced ? false : followPointer,
      reducedMotion: reduced,
      still: reduced,
      label: accessibleLabel,
    });
  }, [definition, color, state, followPointer, reduced, accessibleLabel]);

  return (
    <div
      ref={hostRef}
      data-testid="bot-avatar"
      data-state={state}
      data-still={reduced ? "true" : "false"}
      className={className}
      style={{ width: size, height: size, flex: "none" }}
    />
  );
}
