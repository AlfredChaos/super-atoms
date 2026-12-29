import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { XIcon } from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import { Button } from "@/components/ui/button";
import { botProfileFor, normalizedBotId } from "@/lib/agent";
import { BOT_IDS, BOT_PROFILES } from "@/lib/avatar-state";
import { describeError } from "@/lib/error-text";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { useProjectAgents, usePutConversationTeam } from "@/lib/queries";
import type { OverviewTeamMember } from "@/lib/types";

interface TeamConfigDialogProps {
  projectId: string;
  conversationId: string;
  currentTeam: OverviewTeamMember[] | undefined;
  onClose: () => void;
}

interface TeamOption {
  key: string;
  agentId: string;
  name: string;
  role: string;
}

function normalizeKey(value: string | undefined): string {
  return (value ?? "").toLowerCase();
}

/**
 * Per-conversation team picker (docs/api/03 §2): four project agents, Milo is
 * always included and locked. Saving PUTs `{agent_ids}` and refreshes the
 * conversation + overview queries.
 */
export function TeamConfigDialog({
  projectId,
  conversationId,
  currentTeam,
  onClose,
}: TeamConfigDialogProps) {
  const agentsQuery = useProjectAgents(projectId);
  const putTeam = usePutConversationTeam(projectId);
  const [error, setError] = useState<string | null>(null);

  const teamMembers = currentTeam ?? [];
  const selectedInitially = (() => {
    if (teamMembers.length === 0) return new Set<string>(BOT_IDS);
    const next = new Set(teamMembers.map((member) => normalizeKey(member.key)));
    next.add("milo");
    return next;
  })();
  const [selected, setSelected] = useState<Set<string>>(selectedInitially);
  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogFocus(dialogRef, true);

  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const projectAgents = agentsQuery.data ?? [];
  const options: TeamOption[] = BOT_IDS.map((key) => {
    const agent = projectAgents.find((item) => normalizedBotId(item.key) === key);
    const member = teamMembers.find((item) => normalizeKey(item.key) === key);
    const profile = BOT_PROFILES[key] ?? botProfileFor(key);
    return {
      key,
      agentId: agent?.id ?? member?.id ?? `a_${key}`,
      name: agent?.name ?? member?.name ?? profile.name,
      role: profile.role,
    };
  });

  function toggle(key: string) {
    if (key === "milo") return;
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
    if (error) setError(null);
  }

  async function save() {
    if (putTeam.isPending) return;
    setError(null);
    const agentIds = options
      .filter((option) => option.key === "milo" || selected.has(option.key))
      .map((option) => option.agentId);
    try {
      await putTeam.mutateAsync({ conversationId, agentIds });
      onClose();
    } catch (cause) {
      setError(describeError(cause));
    }
  }

  return createPortal(
    <div
      className="ux-scrim-enter fixed inset-0 z-[80] flex items-center justify-center bg-[rgba(42,35,32,0.32)] p-4"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="团队配置"
        data-testid="team-config-dialog"
        className="ux-dialog-enter w-full max-w-[360px] rounded-[20px] border border-[#EDE4DA] bg-card p-5 shadow-[0_18px_44px_rgba(104,62,38,0.18)]"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="font-heading text-[15px] font-bold tracking-[-0.01em] text-foreground">
              团队配置
            </h2>
            <p className="mt-0.5 text-[11.5px] leading-[1.5] text-muted-foreground">
              选择参与本会话的智能体；Milo 固定参与，不可取消。
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭团队配置"
            onClick={onClose}
            className="flex size-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <XIcon className="size-4" aria-hidden="true" />
          </button>
        </div>

        <ul className="mt-3.5 flex flex-col gap-1">
          {options.map((option) => {
            const locked = option.key === "milo";
            const checked = locked || selected.has(option.key);
            return (
              <li key={option.key}>
                <label
                  className={cn(
                    "flex items-center gap-2.5 rounded-[12px] px-2 py-2 transition-colors",
                    locked ? "cursor-default" : "cursor-pointer hover:bg-[#F6F2ED]",
                  )}
                >
                  <BotAvatar
                    agent={option.key}
                    state="idle"
                    size={30}
                    label={`${option.name} avatar`}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12.5px] font-bold leading-tight text-foreground">
                      {option.name}
                    </span>
                    <span className="block truncate text-[11px] leading-tight text-muted-foreground">
                      {option.role}
                    </span>
                  </span>
                  {locked && (
                    <span className="shrink-0 font-mono text-[9.5px] tracking-[0.04em] text-primary">
                      固定
                    </span>
                  )}
                  <input
                    type="checkbox"
                    data-testid={`team-agent-${option.key}`}
                    checked={checked}
                    disabled={locked}
                    onChange={() => toggle(option.key)}
                    className="size-4 shrink-0 cursor-pointer accent-[var(--accent)] disabled:cursor-not-allowed disabled:opacity-70"
                    aria-label={`${option.name}${locked ? "（固定）" : ""}`}
                  />
                </label>
              </li>
            );
          })}
        </ul>

        {error && (
          <p
            role="alert"
            data-testid="team-config-error"
            className="mt-3 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive"
          >
            {error}
          </p>
        )}

        <div className="mt-4 flex items-center justify-end gap-2">
          <Button type="button" size="sm" variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button
            type="button"
            size="sm"
            data-testid="team-config-save"
            disabled={putTeam.isPending}
            onClick={() => void save()}
          >
            {putTeam.isPending ? "保存中…" : "保存"}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
