import { useMemo } from "react";
import { Link } from "react-router-dom";
import { ChevronRightIcon, GitBranchIcon, UsersIcon } from "lucide-react";

import { BotAvatar } from "@/components/BotAvatar";
import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { botProfileFor } from "@/lib/agent";
import {
  avatarState,
  AVATAR_STATE_LABELS,
  BOT_IDS,
  BOT_PROFILES,
  type BotProfile,
} from "@/lib/avatar-state";
import { describeError } from "@/lib/error-text";
import { formatDateTime, PROJECT_STATUS_LABELS, VERSION_STATUS_LABELS } from "@/lib/format";
import { useOverview, useProject } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";
import type { NeedsYouItem, OverviewTeamMember, VersionTreeNode } from "@/lib/types";

interface RosterEntry {
  key: string;
  name: string;
  role: string;
  profile: BotProfile;
  baseStatus: string;
  schedulable?: boolean;
  fixed: boolean;
}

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
    entries.set(key, {
      key,
      name: member.name || profile.name,
      role: member.role ?? profile.role,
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

function nodeDepth(node: VersionTreeNode, byId: Map<string, VersionTreeNode>): number {
  let depth = 0;
  let current: VersionTreeNode | undefined = node;
  const seen = new Set<string>();
  while (current?.parent_version_id && !seen.has(current.id)) {
    seen.add(current.id);
    const parent = byId.get(current.parent_version_id);
    if (!parent) break;
    depth += 1;
    current = parent;
  }
  return depth;
}

/** 概要 tab: current project/version summary, conversation team with six live states, version tree, needs-you and recent activity. */
export default function OverviewTab({
  projectId,
  conversationId,
}: {
  projectId: string;
  conversationId?: string | null;
}) {
  const overviewQuery = useOverview(projectId, conversationId);
  const projectQuery = useProject(projectId);
  const bots = useProjectEvents((state) => state.bots);
  const tickets = useProjectEvents((state) => state.tickets);
  const runSteps = useProjectEvents((state) => state.runSteps);
  const storeRequests = useProjectEvents((state) => state.requests);

  const needsByAgent = useMemo(() => {
    const counts = new Map<string, number>();
    const items = overviewQuery.data?.needs_you ?? [];
    for (const item of items) {
      const storeRequest = storeRequests[item.request_id];
      const ticketId = storeRequest?.ticket_id ?? item.ticket_id ?? null;
      let agentKey = ticketId ? tickets[ticketId]?.agent_key ?? null : null;
      if (!agentKey && ticketId) {
        const steps = Object.values(runSteps)
          .filter((step) => step.ticket_id === ticketId)
          .sort((a, b) => b.updated_at - a.updated_at);
        agentKey = steps[0]?.agent_key ?? null;
      }
      // When SSE history is unavailable (e.g. reload), Milo (host/triage) owns the badge.
      const key = normalizeBotKey(agentKey ?? "milo");
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [overviewQuery.data?.needs_you, storeRequests, tickets, runSteps]);

  if (overviewQuery.isLoading) {
    return <LoadingState label="正在加载项目概要…" className="min-h-60" />;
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
        <ErrorState title="暂无概要数据" message="服务端未返回项目概要。" onRetry={() => void overviewQuery.refetch()} />
      </div>
    );
  }

  const project = projectQuery.data;
  const status = overview.project.status ?? project?.status;
  const priority = overview.project.priority ?? project?.priority;
  const slug = overview.project.slug ?? project?.slug;
  const head = overview.head_version;
  const published = overview.published;
  const current = overview.current;
  const needsYou = overview.needs_you ?? [];
  const recent = overview.recent_activity ?? [];
  const roster = rosterFromOverview(overview.team, bots);
  const versionNodes = [...(overview.version_tree?.nodes ?? [])].sort(
    (a, b) => a.number - b.number || a.id.localeCompare(b.id),
  );
  const nodeById = new Map<string, VersionTreeNode>(
    versionNodes.map((node) => [node.id, node]),
  );
  const currentVersionNode = current?.version_id ? nodeById.get(current.version_id) ?? null : null;
  const currentBranch = current?.branch ?? project?.default_branch ?? "—";

  return (
    <div className="flex flex-col gap-3" data-testid="overview-tab">
      <section className="rounded-xl border border-border bg-card p-4">
        <div className="mb-2 flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 className="text-[13px] font-semibold">当前项目</h2>
            <p className="mt-0.5 break-words text-sm font-medium text-foreground">
              {overview.project.name || project?.name || "未命名项目"}
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap justify-end gap-1">
            {status && (
              <Badge variant="secondary">{PROJECT_STATUS_LABELS[status] ?? status}</Badge>
            )}
            {priority && <Badge variant="outline">{priority}</Badge>}
          </div>
        </div>
        {project?.description ? (
          <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-body">
            {project.description}
          </p>
        ) : (
          <p className="text-xs text-muted-foreground">暂无项目简介</p>
        )}
        {slug && (
          <p className="mt-2 break-all font-mono text-[11px] text-muted-foreground">slug: {slug}</p>
        )}
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className="min-w-0 rounded-lg bg-background p-2.5" data-testid="overview-current-branch">
            <div className="flex items-center gap-1 text-[11px] text-muted-foreground">
              <GitBranchIcon className="size-3" aria-hidden="true" />
              当前分支
            </div>
            <div className="mt-0.5 truncate font-mono text-[12px] text-foreground">{currentBranch}</div>
          </div>
          <div className="min-w-0 rounded-lg bg-background p-2.5" data-testid="overview-current-version">
            <div className="text-[11px] text-muted-foreground">当前版本</div>
            <div className="mt-0.5 truncate text-[12px] text-foreground">
              {currentVersionNode
                ? `V${currentVersionNode.number} · ${VERSION_STATUS_LABELS[currentVersionNode.status ?? ""] ?? currentVersionNode.status}`
                : head
                  ? `V${head.number ?? "?"} · ${VERSION_STATUS_LABELS[head.status ?? ""] ?? head.status ?? "—"}${head.eval_score ? ` · 自检 ${head.eval_score}` : ""}`
                  : current?.version_id
                    ? current.version_id
                    : "尚未生成版本"}
            </div>
          </div>
        </div>
        {head?.summary && (
          <p className="mt-2 break-words text-xs leading-relaxed text-body">
            版本摘要：{head.summary}
          </p>
        )}
        <div className="mt-3 rounded-lg border border-dashed border-border p-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-muted-foreground">发布状态</span>
            {published?.version_id ? (
              <span className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success">
                已发布
              </span>
            ) : (
              <span className="rounded-full bg-secondary px-2 py-0.5 text-[11px] text-muted-foreground">
                未发布
              </span>
            )}
          </div>
          {published?.url ? (
            <a
              href={published.url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-1 block break-all text-[11px] text-primary underline-offset-2 hover:underline"
            >
              {published.url}
            </a>
          ) : (
            <p className="mt-1 text-[11px] text-muted-foreground">在「预览」tab 发布已验证版本后生成公网链接。</p>
          )}
          {published?.published_at && (
            <p className="mt-1 text-[11px] text-muted-foreground">
              最近发布：{formatDateTime(published.published_at)}
            </p>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card p-4" data-testid="bot-roster">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-1.5 text-[13px] font-semibold">
              <UsersIcon className="size-3.5" aria-hidden="true" />
              会话团队
            </h2>
            <p className="text-[11px] text-muted-foreground">
              本会话可调度 · Milo 固定 · 状态随 SSE 实时更新 · 点击进入配置
            </p>
          </div>
          <Badge variant="outline">{roster.length} 个 Bot</Badge>
        </div>
        <ul className="flex flex-col gap-1.5">
          {roster.map((entry) => {
            const state = bots[entry.key] ?? avatarState(entry.baseStatus);
            const label = AVATAR_STATE_LABELS[state] ?? state;
            const needsCount = needsByAgent.get(entry.key) ?? 0;
            const detailId = `bot-detail-${entry.key}`;
            return (
              <li key={entry.key} className="group relative">
                <Link
                  to={`/agents?agent=${encodeURIComponent(entry.key)}`}
                  data-testid={`bot-${entry.key}`}
                  data-bot-state={state}
                  data-bot-needs-you={needsCount > 0 ? "true" : "false"}
                  aria-label={`${entry.name} 状态：${label}${needsCount > 0 ? `，${needsCount} 个待你处理` : ""}，点击进入配置`}
                  aria-describedby={detailId}
                  title={`${entry.name} · ${entry.role} · ${label}`}
                  className="flex items-center gap-3 rounded-lg px-1 py-1.5 outline-none transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring/40"
                >
                  <span className="relative shrink-0">
                    <BotAvatar
                      exampleId={entry.profile.exampleId}
                      color={entry.profile.color}
                      state={state}
                      size={34}
                      label={`${entry.name} avatar`}
                    />
                    {needsCount > 0 && (
                      <span
                        data-testid="bot-needs-you"
                        className="absolute -top-1 -right-1 flex min-w-4 items-center justify-center rounded-full bg-warning px-1 text-[9px] font-semibold text-primary-foreground"
                        title={`${needsCount} 个待你处理`}
                      >
                        {needsCount}
                      </span>
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-1.5 text-[13px] font-medium">
                      <span className="truncate">{entry.name}</span>
                      <span
                        className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                          state === "working"
                            ? "bg-warning-soft text-warning"
                            : state === "blocked"
                              ? "bg-destructive/10 text-destructive"
                              : state === "done"
                                ? "bg-success-soft text-success"
                                : state === "waiting"
                                  ? "bg-warning-soft text-warning"
                                  : state === "thinking"
                                    ? "bg-secondary text-foreground"
                                    : "bg-secondary text-muted-foreground"
                        }`}
                      >
                        {label}
                      </span>
                      {entry.fixed && (
                        <span className="rounded-full border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">
                          固定
                        </span>
                      )}
                      {needsCount > 0 && (
                        <span
                          data-testid="bot-needs-you-label"
                          className="rounded-full bg-warning-soft px-1.5 py-0.5 text-[10px] font-medium text-warning"
                        >
                          Needs you
                        </span>
                      )}
                    </span>
                    <span className="block truncate text-[11px] text-muted-foreground">{entry.role}</span>
                  </span>
                  <ChevronRightIcon className="size-3.5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
                </Link>
                <div
                  id={detailId}
                  role="tooltip"
                  data-testid="bot-detail"
                  className="pointer-events-none absolute top-full left-2 z-20 hidden w-64 rounded-lg border border-border bg-card p-2.5 text-[11px] text-body shadow-lg group-hover:block group-focus-within:block"
                >
                  <div className="font-medium text-foreground">
                    {entry.name}
                    {entry.fixed ? " · 固定成员" : ""}
                  </div>
                  <div className="mt-0.5">{entry.role}</div>
                  <div className="mt-1 text-muted-foreground">
                    状态：{label}（{state}） · {entry.schedulable === false ? "本会话不可调度" : "本会话可调度"}
                  </div>
                  <div className="mt-0.5 text-muted-foreground">
                    待你处理：{needsCount} 个 · 点击进入智能体配置
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="rounded-xl border border-border bg-card p-4" data-testid="version-tree">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h2 className="text-[13px] font-semibold">逻辑版本树</h2>
          <Badge variant="outline">{versionNodes.length} 个版本</Badge>
        </div>
        {versionNodes.length === 0 ? (
          <p className="text-xs text-muted-foreground">还没有版本；完成一次交付后会在这里显示版本分支。</p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {versionNodes.map((node) => {
              const depth = nodeDepth(node, nodeById);
              const isCurrent =
                node.id === current?.version_id || (!current?.version_id && node.id === head?.id);
              const statusLabel = VERSION_STATUS_LABELS[node.status ?? ""] ?? node.status ?? "—";
              const parent = node.parent_version_id ? nodeById.get(node.parent_version_id) : null;
              return (
                <li
                  key={node.id}
                  data-testid="version-node"
                  data-version-id={node.id}
                  data-current={isCurrent ? "true" : "false"}
                  style={{ marginLeft: depth * 14 }}
                  className={`rounded-lg border px-2.5 py-2 text-xs ${
                    isCurrent ? "border-primary/40 bg-primary/5" : "border-border bg-background"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-medium text-foreground">V{node.number}</span>
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                        node.status === "verified"
                          ? "bg-success-soft text-success"
                          : node.status === "failed"
                            ? "bg-destructive/10 text-destructive"
                            : "bg-secondary text-muted-foreground"
                      }`}
                    >
                      {statusLabel}
                    </span>
                    {node.branch && (
                      <span className="font-mono text-[10px] text-muted-foreground">{node.branch}</span>
                    )}
                    {isCurrent && (
                      <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                        当前基线
                      </span>
                    )}
                    {parent && (
                      <span className="ml-auto text-[10px] text-muted-foreground">父版本 V{parent.number}</span>
                    )}
                  </div>
                  {node.summary && (
                    <p className="mt-1 break-words text-[11px] leading-relaxed text-muted-foreground">
                      {node.summary}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-border bg-card p-4" data-testid="overview-needs-you">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h2 className="text-[13px] font-semibold">Needs you</h2>
          <Badge variant={needsYou.length > 0 ? "secondary" : "outline"}>{needsYou.length}</Badge>
        </div>
        {needsYou.length === 0 ? (
          <p className="text-xs text-muted-foreground">暂无待处理请求；审批/提问会出现在聊天卡片中。</p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {needsYou.map((item) => (
              <NeedsYouRow key={`${item.request_id}-${item.card_id ?? ""}`} item={item} projectId={projectId} />
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-dashed border-border p-4" data-testid="recent-activity">
        <h2 className="text-[13px] font-semibold">最近动态</h2>
        {recent.length === 0 ? (
          <p className="mt-1 text-xs text-muted-foreground">暂无动态</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-1.5">
            {recent.slice(0, 8).map((item, index) => (
              <li key={`${item.seq ?? index}-${item.type ?? ""}`} className="text-xs">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="min-w-0 flex-1 break-words text-body">
                    {item.summary ?? item.type ?? "更新"}
                  </span>
                  <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
                    {formatDateTime(item.created_at)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function NeedsYouRow({ item, projectId }: { item: NeedsYouItem; projectId: string }) {
  const body = (
    <>
      <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full bg-warning-soft text-[10px] font-semibold text-warning">
        ?
      </span>
      <span className="min-w-0 flex-1">
        <span className="block break-words font-medium text-foreground">
          {item.title ?? item.kind ?? "待处理请求"}
        </span>
        <span className="block text-[11px] text-muted-foreground">
          {item.kind ?? "request"} · {formatDateTime(item.created_at)}
        </span>
      </span>
    </>
  );
  const classes =
    "flex items-start gap-2 rounded-lg bg-background px-2.5 py-2 text-xs transition-colors hover:bg-muted/60";
  if (!item.conversation_id) {
    return (
      <li data-testid="needs-you-item" className={classes}>
        {body}
      </li>
    );
  }
  return (
    <li>
      <Link
        data-testid="needs-you-item"
        to={`/projects/${encodeURIComponent(projectId)}?conversation=${encodeURIComponent(item.conversation_id)}`}
        className={classes}
      >
        {body}
      </Link>
    </li>
  );
}
