import { useState } from "react";
import { Link } from "react-router-dom";
import { GitBranchIcon } from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import { ErrorState, ListSkeleton } from "@/components/states";
import { TeamConfigDialog } from "@/components/workspace/TeamConfigDialog";
import { botProfileFor, normalizedBotId } from "@/lib/agent";
import {
  avatarState,
  AVATAR_STATE_LABELS,
  BOT_IDS,
  BOT_PROFILES,
  type BotProfile,
} from "@/lib/avatar-state";
import { describeError } from "@/lib/error-text";
import {
  formatDateTime,
  formatTime,
  PROJECT_STATUS_LABELS,
  projectOwnerName,
  VERSION_STATUS_LABELS,
} from "@/lib/format";
import { useOverview, useProject } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";
import type { OverviewTeamMember, VersionTreeNode } from "@/lib/types";

interface RosterEntry {
  key: string;
  name: string;
  role: string;
  profile: BotProfile;
  baseStatus: string;
  schedulable?: boolean;
  fixed: boolean;
}

const PRIORITY_LABELS: Record<string, string> = {
  P0: "紧急",
  P1: "高",
  P2: "中",
  P3: "低",
};

const PRIORITY_POWER: Record<string, number> = {
  P0: 3,
  P1: 3,
  P2: 2,
  P3: 1,
};

const PROJECT_STATUS_TONES: Record<string, string> = {
  in_progress: "bg-[#FBEDE1] text-[#95400F]",
  awaiting_confirm: "bg-warning-soft text-warning",
  completed: "bg-success-soft text-success",
  draft: "bg-[#F4EEE7] text-muted-foreground",
};

function normalizeBotKey(key: string | undefined): string {
  const lower = (key ?? "").toLowerCase();
  return (BOT_IDS as readonly string[]).includes(lower) ? lower : lower || "bot";
}

function rosterFromOverview(
  team: OverviewTeamMember[] | undefined,
  bots: Record<string, string>,
): RosterEntry[] {
  const entries = new Map<string, RosterEntry>();
  for (const member of team ?? []) {
    const profile = botProfileFor(member.key);
    const key = normalizeBotKey(member.key ?? profile.id);
    const known = normalizedBotId(member.key) !== null;
    entries.set(key, {
      key,
      name: member.name || profile.name,
      role: known ? profile.role : member.role ?? profile.role,
      profile: { ...profile, name: member.name || profile.name },
      baseStatus: bots[key] ?? member.status ?? "idle",
      schedulable: member.schedulable,
      fixed: key === "milo",
    });
  }
  // Milo is always part of the conversation team (docs/api/03 §2, ADR-0014).
  if (!entries.has("milo")) {
    const milo = BOT_PROFILES.milo;
    entries.set("milo", {
      key: "milo",
      name: milo.name,
      role: milo.role,
      profile: milo,
      baseStatus: bots.milo ?? "idle",
      schedulable: true,
      fixed: true,
    });
  }
  if (entries.size === 1 && (team ?? []).length === 0) {
    for (const id of BOT_IDS) {
      if (entries.has(id)) continue;
      const profile = BOT_PROFILES[id];
      entries.set(id, {
        key: id,
        name: profile.name,
        role: profile.role,
        profile,
        baseStatus: bots[id] ?? "idle",
        schedulable: true,
        fixed: false,
      });
    }
  }
  const order = new Map<string, number>(BOT_IDS.map((id, index) => [id, index]));
  return [...entries.values()].sort((a, b) => {
    const byIndex = (order.get(a.key) ?? 99) - (order.get(b.key) ?? 99);
    if (byIndex !== 0) return byIndex;
    return a.name.localeCompare(b.name);
  });
}

const HUMAN_ACTIVITY_SUMMARIES: Record<string, string> = {
  "version.created": "新版本已创建",
  "version.verified": "版本通过自检",
  "version.published": "新版本已发布",
  "canvas.updated": "画布已更新",
  "card.created": "收到新的待确认卡片",
  "request.created": "收到新的待确认卡片",
  "message.created": "收到新消息",
  "issue.created": "新增 Issue",
  "issue.updated": "Issue 已更新",
  "issue.moved": "Issue 状态已更新",
  "bot.status": "智能体状态已更新",
  "run.step": "智能体执行进展",
};

const CARD_KIND_ACTIVITY_LABELS: Record<string, string> = {
  preview: "版本卡片",
  approval: "审批卡片",
  question: "提问卡片",
  connector_auth: "连接器授权卡片",
  eval_report: "验收报告",
  decision: "决策卡片",
  system_problem: "系统问题卡片",
  suggestion_chips: "建议卡片",
};

/** Turn raw event types/summary strings into human text; unknown events return null. */
function humanActivityLabel(item: { type?: string; summary?: string }): string | null {
  const summary = item.summary?.trim() ?? "";
  if (summary) {
    const rawCard = summary.match(/^(?:新卡片|卡片)[：:]\s*([a-z0-9_]+)$/i);
    if (rawCard) {
      return `新增${CARD_KIND_ACTIVITY_LABELS[rawCard[1].toLowerCase()] ?? "卡片"}`;
    }
    const rawLike =
      summary === item.type || /^[a-z0-9_]+(?:\.[a-z0-9_]+)+$/i.test(summary);
    if (!rawLike) return summary;
  }
  const mapped = item.type ? HUMAN_ACTIVITY_SUMMARIES[item.type] : undefined;
  return mapped ?? null;
}

function relativeUpdatedLabel(value: string | null | undefined): string | null {
  if (!value) return null;
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return value;
  const minutes = Math.floor((Date.now() - time) / 60000);
  if (minutes < 1) return "刚刚更新";
  if (minutes < 60) return `${minutes} 分钟前更新`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前更新`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} 天前更新`;
  return `${formatDateTime(value)} 更新`;
}

type GitLane = "main" | "side";

function gitLaneFor(node: VersionTreeNode, currentBranch: string): GitLane {
  return node.branch && node.branch !== "main" && currentBranch !== "—" ? "side" : "main";
}

/** Prototype git row lane SVG (34×26): main x=10, side/current-branch x=24, curved fork. */
function GitLaneSvg({
  lane,
  prevLane,
  nextLane,
  current,
}: {
  lane: GitLane;
  prevLane: GitLane | null;
  nextLane: GitLane | null;
  current: boolean;
}) {
  const x = lane === "side" ? 24 : 10;
  const nextX = nextLane === "side" ? 24 : 10;
  const hex = lane === "side" ? "#B04619" : "#CBBBA9";
  const opacity = lane === "side" ? 0.55 : 0.9;
  return (
    <svg
      viewBox="0 0 34 26"
      className="block h-[26px] w-[34px] shrink-0"
      aria-hidden="true"
    >
      {prevLane === lane ? (
        <path d={`M${x} 0V26`} stroke={hex} strokeWidth="1.5" opacity={opacity} />
      ) : prevLane ? (
        <path d={`M${x} 0V13`} stroke={hex} strokeWidth="1.5" opacity={opacity} />
      ) : null}
      {nextLane === lane ? (
        <path d={`M${x} 13V26`} stroke={hex} strokeWidth="1.5" opacity={opacity} />
      ) : nextLane ? (
        <path
          d={`M${x} 13C${x} 20 ${nextX} 19 ${nextX} 26`}
          stroke={hex}
          strokeWidth="1.5"
          fill="none"
          opacity={opacity}
        />
      ) : null}
      {current ? (
        <>
          <circle cx={x} cy="13" r="6.2" fill="none" stroke="#B04619" strokeWidth="1" opacity="0.4" />
          <circle cx={x} cy="13" r="3.6" fill="#B04619" />
        </>
      ) : (
        <circle
          cx={x}
          cy="13"
          r="2.8"
          fill="#FFFFFF"
          stroke={lane === "side" ? "#C9A58F" : "#B9A895"}
          strokeWidth="1.6"
        />
      )}
    </svg>
  );
}

/** 概要 tab: conversation team, current project + Git tree, and recent activity. */
export default function OverviewTab({
  projectId,
  conversationId,
  onOpenPreview,
}: {
  projectId: string;
  conversationId?: string | null;
  onOpenPreview?: () => void;
}) {
  const overviewQuery = useOverview(projectId, conversationId);
  const projectQuery = useProject(projectId);
  const bots = useProjectEvents((state) => state.bots);
  const [teamDialogOpen, setTeamDialogOpen] = useState(false);

  if (overviewQuery.isLoading) {
    return <ListSkeleton rows={3} label="正在加载项目概要…" className="min-h-60" />;
  }
  if (overviewQuery.error) {
    return (
      <div data-testid="overview-tab" className="flex flex-col gap-3">
        <ErrorState
          title="概要加载失败"
          message={describeError(overviewQuery.error)}
          onRetry={() => void overviewQuery.refetch()}
        />
      </div>
    );
  }
  const overview = overviewQuery.data;
  if (!overview) {
    return (
      <div data-testid="overview-tab" className="flex flex-col gap-3">
        <ErrorState
          title="暂无概要数据"
          message="服务端未返回项目概要。"
          onRetry={() => void overviewQuery.refetch()}
        />
      </div>
    );
  }

  const project = projectQuery.data;
  const status = overview.project.status ?? project?.status;
  const priority = overview.project.priority ?? project?.priority;
  const head = overview.head_version;
  const current = overview.current;
  const recentRaw = overview.recent_activity ?? [];
  const mergedActivity = new Map<
    string,
    { text: string; count: number; createdAt?: string }
  >();
  for (const item of recentRaw) {
    const text = humanActivityLabel(item);
    if (!text) continue;
    const existing = mergedActivity.get(text);
    if (existing) {
      existing.count += 1;
      if (item.created_at && (!existing.createdAt || item.created_at > existing.createdAt)) {
        existing.createdAt = item.created_at;
      }
    } else {
      mergedActivity.set(text, { text, count: 1, createdAt: item.created_at });
    }
  }
  const recent = [...mergedActivity.values()];
  const roster = rosterFromOverview(overview.team, bots);
  const versionNodes = [...(overview.version_tree?.nodes ?? [])].sort(
    (a, b) => b.number - a.number || a.id.localeCompare(b.id),
  );
  const nodeById = new Map<string, VersionTreeNode>(
    versionNodes.map((node) => [node.id, node]),
  );
  const currentVersionNode = current?.version_id ? nodeById.get(current.version_id) ?? null : null;
  const currentBranch = current?.branch ?? project?.default_branch ?? "—";
  const versionValue = currentVersionNode
    ? `V${currentVersionNode.number} · ${VERSION_STATUS_LABELS[currentVersionNode.status ?? ""] ?? currentVersionNode.status}`
    : head
      ? `V${head.number ?? "?"} · ${VERSION_STATUS_LABELS[head.status ?? ""] ?? head.status ?? "—"}`
      : current?.version_id
        ? current.version_id
        : "尚未生成版本";
  const evalScore = currentVersionNode
    ? head?.id === currentVersionNode.id
      ? head.eval_score
      : null
    : head?.eval_score;
  const priorityPower = priority ? (PRIORITY_POWER[priority] ?? 2) : 0;
  const updatedLabel = relativeUpdatedLabel(project?.updated_at ?? project?.last_activity_at);
  const issueProgress = project?.issue_progress;

  return (
    <div className="flex flex-col gap-3" data-testid="overview-tab">
      <section
        className="rounded-[16px] border border-[#EDE4DA] bg-card p-3.5 shadow-[0_10px_28px_rgba(104,62,38,0.07)]"
        data-testid="bot-roster"
        aria-label="团队"
      >
        <div className="mb-2 flex items-center justify-between gap-2.5">
          <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
            团队
          </span>
          <button
            type="button"
            data-testid="team-config-link"
            aria-haspopup="dialog"
            aria-expanded={teamDialogOpen}
            disabled={!conversationId}
            title={conversationId ? "配置本会话团队" : "当前没有可配置的会话"}
            onClick={() => setTeamDialogOpen(true)}
            className="inline-flex h-6 shrink-0 items-center rounded-full border border-[#EDE4DA] bg-white px-2.5 text-[11px] font-semibold text-foreground transition-colors hover:border-[#E2D0BE] hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
          >
            配置
          </button>
        </div>
        <ul className="flex flex-col gap-0.5">
          {roster.map((entry) => {
            const state = bots[entry.key] ?? avatarState(entry.baseStatus);
            const label = AVATAR_STATE_LABELS[state] ?? state;
            const detailId = `bot-detail-${entry.key}`;
            const flag = entry.fixed ? "当前对话" : "按需调度";
            return (
              <li key={entry.key} className="group relative">
                <Link
                  to={`/agents?agent=${encodeURIComponent(entry.key)}`}
                  data-testid={`bot-${entry.key}`}
                  data-bot-state={state}
                  aria-label={`${entry.name} 状态：${label}，点击进入配置`}
                  aria-describedby={detailId}
                  title={`${entry.name} · ${entry.role} · ${label}`}
                  className="flex items-center gap-2.5 rounded-xl px-2 py-2 outline-none transition-colors hover:bg-[#F6F2ED] focus-visible:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring/40"
                >
                  <BotAvatar
                    agent={entry.key}
                    state={state}
                    size={30}
                    label={`${entry.name} avatar`}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12.5px] font-bold leading-tight text-foreground">
                      {entry.name}
                    </span>
                    <span className="block truncate text-[11px] leading-tight text-muted-foreground">
                      {entry.role}
                    </span>
                  </span>
                  <span
                    data-testid={`bot-flag-${entry.key}`}
                    className={cn(
                      "shrink-0 font-mono text-[9.5px] tracking-[0.04em]",
                      entry.fixed ? "text-primary" : "text-muted-foreground",
                    )}
                  >
                    {flag}
                  </span>
                </Link>
                <div
                  id={detailId}
                  role="tooltip"
                  data-testid="bot-detail"
                  className="pointer-events-none absolute top-full left-2 z-20 hidden w-64 rounded-lg border border-[#EDE4DA] bg-card p-2.5 text-[11px] text-body shadow-lg group-hover:block group-focus-within:block"
                >
                  <div className="font-medium text-foreground">
                    {entry.name}
                    {entry.fixed ? " · 固定成员" : ""}
                  </div>
                  <div className="mt-0.5">{entry.role}</div>
                  <div className="mt-1 text-muted-foreground">
                    状态：{label}（{state}）
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section
        className="rounded-[16px] border border-[#EDE4DA] bg-card p-3.5 shadow-[0_10px_28px_rgba(104,62,38,0.07)]"
        aria-label="当前项目"
      >
        <div className="mb-2.5 flex items-start justify-between gap-2.5">
          <div className="min-w-0">
            <span className="block font-mono text-[10px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
              当前项目
            </span>
            <p className="mt-0.5 break-words font-heading text-[15px] font-bold leading-snug tracking-[-0.01em] text-foreground">
              {overview.project.name || project?.name || "未命名项目"}
            </p>
          </div>
          <button
            type="button"
            onClick={() => onOpenPreview?.()}
            className="inline-flex h-[27px] shrink-0 items-center rounded-full border border-[#EDE4DA] bg-white px-2.5 text-[11.5px] font-semibold text-foreground transition-colors hover:border-[#E2D0BE] hover:bg-muted"
          >
            打开预览
          </button>
        </div>

        {project?.description ? (
          <p
            className="my-2 line-clamp-2 whitespace-pre-wrap break-words text-[11.5px] leading-[1.55] text-body"
            title={project.description}
          >
            {project.description}
          </p>
        ) : (
          <p className="my-2 text-[11.5px] text-muted-foreground">暂无项目简介</p>
        )}

        <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          {status && (
            <span
              className={cn(
                "inline-flex h-5 w-max items-center gap-1.5 rounded-full px-2 text-[10px] font-semibold",
                PROJECT_STATUS_TONES[status] ?? "bg-[#F4EEE7] text-muted-foreground",
              )}
            >
              <span className="size-[5px] rounded-full bg-current" aria-hidden="true" />
              {PROJECT_STATUS_LABELS[status] ?? status}
            </span>
          )}
          {priority && (
            <span className="inline-flex items-center gap-1.5 font-mono text-[9.5px] text-body">
              <span className="inline-flex h-[10px] items-end gap-[1.5px]" aria-hidden="true">
                {[0, 1, 2].map((index) => (
                  <span
                    key={index}
                    className={cn(
                      "w-[2px] rounded-[1px]",
                      index < priorityPower
                        ? priority === "P0"
                          ? "bg-primary"
                          : "bg-body"
                        : "bg-muted-foreground/30",
                    )}
                    style={{ height: `${[4, 7, 10][index]}px` }}
                  />
                ))}
              </span>
              {priority} · {PRIORITY_LABELS[priority] ?? "中"}
            </span>
          )}
          <span className="inline-flex items-center gap-1 whitespace-nowrap text-[10.5px] text-muted-foreground">
            {projectOwnerName(project ?? {})}
          </span>
          {updatedLabel && (
            <span className="inline-flex items-center gap-1 whitespace-nowrap text-[10.5px] text-muted-foreground">
              {updatedLabel}
            </span>
          )}
          <span className="inline-flex items-center gap-1 whitespace-nowrap text-[10.5px] text-muted-foreground">
            <code className="font-mono text-[10px] text-body">
              {issueProgress?.done ?? 0}/{issueProgress?.total ?? 0}
            </code>{" "}
            Issues
          </span>
        </div>

        <div className="mt-2.5 grid grid-cols-2 gap-2">
          <div
            className="flex min-w-0 flex-col gap-0.5 rounded-[10px] bg-[#F6F2ED] px-2.5 py-2"
            data-testid="overview-current-branch"
          >
            <span className="text-[10.5px] text-muted-foreground">当前分支</span>
            <code
              title={currentBranch}
              className="block truncate font-mono text-[11px] font-medium text-primary"
            >
              {currentBranch}
            </code>
          </div>
          <div
            className="flex min-w-0 flex-col gap-0.5 rounded-[10px] bg-[#F6F2ED] px-2.5 py-2"
            data-testid="overview-current-version"
          >
            <span className="text-[10.5px] text-muted-foreground">当前版本</span>
            <span className="truncate font-heading text-[15px] font-extrabold leading-tight text-foreground">
              {versionValue}
            </span>
            {evalScore && (
              <span className="text-[10.5px] text-muted-foreground">自检 {evalScore}</span>
            )}
          </div>
        </div>

        <div className="mt-2.5 border-t border-[#EDE4DA] pt-2.5">
          <div className="mb-1 flex items-center justify-between gap-2 font-mono text-[9.5px] uppercase tracking-[0.07em] text-muted-foreground">
            <span>GIT 树 · 附近提交</span>
            {currentBranch !== "—" && (
              <code className="font-mono text-[9.5px] normal-case tracking-normal text-body">
                {currentBranch}
              </code>
            )}
          </div>
          {versionNodes.length === 0 ? (
            <div className="mt-2 flex items-center gap-1.5 border-t border-[#EDE4DA] pt-2.5 text-[11px] text-muted-foreground">
              <GitBranchIcon className="size-3 shrink-0" aria-hidden="true" />
              暂无版本
            </div>
          ) : (
            <>
              <ul
                className="flex flex-col"
                data-testid="version-tree"
                aria-label={`Git 树，当前分支 ${currentBranch}`}
              >
                {versionNodes.map((node, index) => {
                  const isCurrent =
                    node.id === current?.version_id ||
                    (!current?.version_id && node.id === head?.id);
                  const statusLabel = VERSION_STATUS_LABELS[node.status ?? ""] ?? node.status ?? "—";
                  const parent = node.parent_version_id
                    ? nodeById.get(node.parent_version_id)
                    : null;
                  const lane = gitLaneFor(node, currentBranch);
                  const prevLane =
                    index > 0 ? gitLaneFor(versionNodes[index - 1], currentBranch) : null;
                  const nextLane =
                    index < versionNodes.length - 1
                      ? gitLaneFor(versionNodes[index + 1], currentBranch)
                      : null;
                  const message = `V${node.number} · ${node.summary ?? statusLabel}`;
                  return (
                    <li
                      key={node.id}
                      data-testid="version-node"
                      data-version-id={node.id}
                      data-current={isCurrent ? "true" : "false"}
                      data-lane={lane}
                      className={cn(
                        "flex min-h-[30px] items-center gap-2 rounded-[8px] px-1 text-[11px] transition-colors hover:bg-[rgba(130,75,50,0.05)]",
                        isCurrent ? "text-foreground" : "text-body",
                      )}
                    >
                      <GitLaneSvg
                        lane={lane}
                        prevLane={prevLane}
                        nextLane={nextLane}
                        current={isCurrent}
                      />
                      <div className="flex min-w-0 flex-1 items-center gap-1.5">
                        <span
                          className={cn(
                            "min-w-0 truncate text-[11px]",
                            isCurrent && "font-semibold text-foreground",
                          )}
                          title={`${message}${parent ? ` · 父版本 V${parent.number}` : ""}`}
                        >
                          {message}
                        </span>
                        <span className="hidden shrink-0 items-center gap-1 text-[10px] text-muted-foreground sm:inline-flex">
                          <i
                            className={cn(
                              "size-[6px] rounded-full",
                              node.status === "verified"
                                ? "bg-success"
                                : node.status === "failed"
                                  ? "bg-[#B04619]"
                                  : "bg-[#855800]",
                            )}
                            aria-hidden="true"
                          />
                          {statusLabel}
                        </span>
                        {parent && (
                          <span className="hidden shrink-0 text-[10px] text-muted-foreground md:inline">
                            父版本 V{parent.number}
                          </span>
                        )}
                        {isCurrent && (
                          <span className="shrink-0 rounded-[4px] bg-[#FBEDE1] px-1.5 py-px font-mono text-[8px] uppercase tracking-[0.04em] text-primary">
                            HEAD
                          </span>
                        )}
                      </div>
                      <time className="shrink-0 font-mono text-[9px] tabular-nums text-muted-foreground">
                        {formatTime(node.created_at)}
                      </time>
                    </li>
                  );
                })}
              </ul>
              <div className="mt-1.5 flex items-center gap-2.5 border-t border-dashed border-[#EDE4DA] pt-[7px] font-mono text-[9.5px] text-muted-foreground">
                <span>
                  <i
                    className="mr-1 inline-block size-[7px] rounded-full bg-[#CBBBA9]"
                    aria-hidden="true"
                  />
                  main{currentBranch === "main" ? "（当前）" : ""}
                </span>
                {currentBranch !== "—" && currentBranch !== "main" && (
                  <span className="font-medium text-primary">
                    <i
                      className="mr-1 inline-block size-[7px] rounded-full bg-[#B04619]"
                      aria-hidden="true"
                    />
                    {currentBranch}
                  </span>
                )}
              </div>
            </>
          )}
        </div>
      </section>

      <section
        className="flex flex-col gap-2"
        data-testid="recent-activity"
        aria-label="最近动态"
      >
        <div className="flex items-baseline justify-between gap-2.5 px-0.5">
          <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
            最近动态
          </span>
        </div>
        <div className="rounded-[16px] border border-[#EDE4DA] bg-card px-[13px] py-1 shadow-[0_10px_28px_rgba(104,62,38,0.07)]">
          {recent.length === 0 ? (
            <p className="py-2 text-xs text-muted-foreground">暂无动态</p>
          ) : (
            <ul className="flex flex-col">
              {recent.slice(0, 8).map((item, index) => (
                <li
                  key={item.text}
                  className={cn(
                    "ux-step-enter flex items-baseline justify-between gap-2.5 py-2 text-[12px] text-body",
                    index > 0 && "border-t border-[#EDE4DA]",
                  )}
                >
                  <span className="min-w-0 flex-1 break-words">
                    {item.text}
                    {item.count > 1 && (
                      <span
                        data-testid="activity-count"
                        className="ml-1.5 rounded-full bg-secondary px-1.5 py-0.5 font-mono text-[9.5px] text-muted-foreground"
                      >
                        ×{item.count}
                      </span>
                    )}
                  </span>
                  {item.createdAt && (
                    <time className="shrink-0 font-mono text-[10px] text-muted-foreground">
                      {formatDateTime(item.createdAt)}
                    </time>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {teamDialogOpen && conversationId && (
        <TeamConfigDialog
          projectId={projectId}
          conversationId={conversationId}
          currentTeam={overview.team}
          onClose={() => setTeamDialogOpen(false)}
        />
      )}
    </div>
  );
}
