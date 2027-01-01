import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type SubmitEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CheckIcon,
  PaperclipIcon,
  PencilIcon,
  PlusIcon,
  RefreshCwIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { cn } from "cn";

import { BotAvatar } from "@/components/BotAvatar";
import { CardView } from "@/components/cards/CardView";
import type { CardActions } from "@/components/cards/types";
import { ChatThreadSkeleton } from "@/components/states";
import { ActivityCard, ActivityPlaceholder } from "@/components/chat/ActivityCard";
import {
  DraftAttachmentChips,
  MessageAttachmentChips,
} from "@/components/chat/AttachmentChips";
import { Markdown } from "@/components/chat/Markdown";
import { StatusToast } from "@/components/status-ui";
import { Button } from "@/components/ui/button";
import { agentDisplayName, botProfileFor } from "@/lib/agent";
import { ApiError } from "@/lib/api";
import type { AvatarState } from "@/lib/avatar-state";
import {
  CHAT_ATTACHMENT_ACCEPT,
  draftFromMessageAttachments,
  isAcceptedAttachment,
  kindForMime,
  MAX_MESSAGE_ATTACHMENTS,
  type DraftAttachment,
} from "@/lib/attachments";
import { upsertRequestInCache } from "@/lib/cache-updates";
import { isHiddenChatCardKind } from "@/lib/card-filters";
import {
  getRequest,
  getVersion,
  newIdempotencyKey,
  uploadAsset,
  waitForAssetReady,
} from "@/lib/contract";
import { describeError, describeMessageError, isMessageRetryable } from "@/lib/error-text";
import { formatTime, MESSAGE_STATUS_LABELS } from "@/lib/format";
import { qk } from "@/lib/query-keys";
import {
  useCardAction,
  useCards,
  useConversations,
  useCreateConversation,
  useDeleteMessage,
  useEditMessage,
  useMessages,
  useOverview,
  usePatchConversation,
  useProjectRequests,
  usePublishProject,
  useRespondRequest,
  useSendMessage,
  useSession,
  useStopConversation,
  useVersions,
} from "@/lib/queries";
import { groupRunSteps, isActiveRunStep, type ActivityGroup } from "@/lib/run-activity";
import { useProjectEvents } from "@/lib/sse-store";
import { usePrefersReducedMotion } from "@/lib/use-prefers-reduced-motion";
import type { Card, Conversation, Message, VersionSummary } from "@/lib/types";

const CHAT_POLL_INTERVAL_MS = 4000;
// When SSE has fully stopped (resync loop / manual stop), poll slower to avoid
// hammering REST endpoints until the stream reconnects or the page reloads.
const DEGRADED_POLL_INTERVAL_MS = 12000;
const MAX_SESSION_TABS = 4;
/** Keep following streaming output while the viewport is within this distance of the bottom. */
const SCROLL_FOLLOW_THRESHOLD_PX = 80;

function closedTabsStorageKey(projectId: string): string {
  return `sa.chat.closedTabs.${projectId}`;
}

function readClosedTabIds(projectId: string): Set<string> {
  try {
    const raw = window.sessionStorage.getItem(closedTabsStorageKey(projectId));
    if (!raw) return new Set();
    const parsed: unknown = JSON.parse(raw);
    return new Set(Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

function writeClosedTabIds(projectId: string, ids: Set<string>): void {
  try {
    const key = closedTabsStorageKey(projectId);
    if (ids.size === 0) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, JSON.stringify([...ids]));
  } catch {
    // sessionStorage may be unavailable; closing remains in-memory for this mount.
  }
}

export interface ChatPaneProps {
  projectId: string;
  conversationId: string | null;
  onSelectConversation: (conversationId: string) => void;
  onOpenPreview: (versionId?: string | null) => void;
  /** Right workspace pane collapsed: drop the 640px column cap and use full width. */
  fullWidth?: boolean;
}

type TimelineEntry =
  | { kind: "message"; key: string; at: string; order: number; message: Message; linkedCard?: Card }
  | { kind: "card"; key: string; at: string; order: number; card: Card }
  | { kind: "activity"; key: string; at: string; order: number; group: ActivityGroup };

function timelineKindRank(kind: TimelineEntry["kind"]): number {
  if (kind === "message") return 0;
  if (kind === "activity") return 1;
  return 2;
}

function chatPollInterval(messages: Message[] | undefined, connection: string): number | false {
  if (connection === "closed") return DEGRADED_POLL_INTERVAL_MS;
  if (connection !== "open") return CHAT_POLL_INTERVAL_MS;
  return (messages ?? []).some(
    (message) =>
      message.role === "user" &&
      (message.status === "queued" || message.status === "processing"),
  )
    ? CHAT_POLL_INTERVAL_MS
    : false;
}

const USER_STATUS_TONES: Record<string, string> = {
  queued: "bg-warning-soft text-warning",
  processing: "bg-warning-soft text-warning",
  completed: "bg-success-soft text-success",
  failed: "bg-destructive/10 text-destructive",
  cancelled: "bg-secondary text-muted-foreground",
};

const EMPTY_CONVERSATIONS: Conversation[] = [];
const EMPTY_MESSAGES: Message[] = [];
const EMPTY_CARDS: Card[] = [];
const EMPTY_VERSIONS: VersionSummary[] = [];

function messageAt(message: Message): string {
  return message.created_at ?? message.updated_at ?? "";
}

type RailKind = "user" | "bot" | "activity" | "version" | "card" | "system";

interface RailItem {
  key: string;
  kind: RailKind;
  label: string;
  summary: string;
}

const RAIL_CARD_LABELS: Record<string, string> = {
  approval: "审批",
  question: "提问",
  preview: "版本",
  eval_report: "验收报告",
  connector_auth: "授权",
  tool_result: "工具结果",
  schedule_created: "定时任务",
  system_problem: "系统问题",
  suggestion_chips: "建议",
};

/** Strip markdown syntax and collapse whitespace for compact rail tooltips. */
function summaryText(content: string, max = 40): string {
  const plain = content
    .replace(/```[\s\S]*?```/g, " 代码 ")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[#>*_`~|]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= max) return plain;
  return `${plain.slice(0, max)}…`;
}

function cardRailTitle(card: Card): string {
  const payload = card.payload ?? {};
  for (const key of ["title", "summary", "question", "verdict", "tool"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) return summaryText(value.trim());
  }
  return RAIL_CARD_LABELS[card.kind] ?? "卡片";
}

/** Display title for a conversation tab: untitled drafts borrow the first user message (≤8 chars). */
function conversationTabTitle(conversation: Conversation, messages: Message[]): string {
  const raw = conversation.title?.trim() || "主聊天";
  if (/^新会话(?:\s*\d+)?$/.test(raw)) {
    const first = messages.find(
      (message) =>
        message.role === "user" &&
        message.conversation_id === conversation.id &&
        message.content.trim().length > 0,
    );
    if (first) {
      const derived = summaryText(first.content, 8);
      if (derived) return derived;
    }
    return "新会话";
  }
  return raw;
}

/** Center chat column: conversation tabs, message flow, cards, run progress and composer. */
export function ChatPane({
  projectId,
  conversationId,
  onSelectConversation,
  onOpenPreview,
  fullWidth = false,
}: ChatPaneProps) {
  const queryClient = useQueryClient();
  const conversationsQuery = useConversations(projectId);
  const connection = useProjectEvents((state) => state.connection);
  const messagesQuery = useMessages(conversationId, {
    refetchInterval: (query) => chatPollInterval(query.state.data, connection),
  });
  const cardsQuery = useCards(projectId, conversationId);
  const versionsQuery = useVersions(projectId);
  const session = useSession().data;
  const bots = useProjectEvents((state) => state.bots);
  const runStepsMap = useProjectEvents((state) => state.runSteps);
  const tickets = useProjectEvents((state) => state.tickets);

  const messages = messagesQuery.data ?? EMPTY_MESSAGES;
  const activeUserMessages = messages.filter(
    (message) =>
      message.role === "user" && (message.status === "queued" || message.status === "processing"),
  );
  const overviewPollInterval =
    activeUserMessages.length > 0
      ? CHAT_POLL_INTERVAL_MS
      : connection === "closed"
        ? DEGRADED_POLL_INTERVAL_MS
        : connection !== "open"
          ? CHAT_POLL_INTERVAL_MS
          : false;
  const overview = useOverview(projectId, conversationId, {
    refetchInterval: overviewPollInterval,
  }).data;
  const requests = useProjectRequests(projectId).data ?? {};

  const sendMessageMutation = useSendMessage(projectId);
  const editMessageMutation = useEditMessage(projectId);
  const deleteMessageMutation = useDeleteMessage(projectId);
  const stopMutation = useStopConversation(projectId);
  const cardActionMutation = useCardAction(projectId);
  const respondMutation = useRespondRequest(projectId);
  const createConversationMutation = useCreateConversation(projectId);
  const patchConversationMutation = usePatchConversation(projectId);
  const publishMutation = usePublishProject(projectId);

  const conversations = conversationsQuery.data ?? EMPTY_CONVERSATIONS;
  const cards = cardsQuery.data ?? EMPTY_CARDS;
  const versions = versionsQuery.data ?? EMPTY_VERSIONS;

  const [closedTabIds, setClosedTabIds] = useState<Set<string>>(() =>
    readClosedTabIds(projectId),
  );
  const [draft, setDraft] = useState("");
  const [draftAttachments, setDraftAttachments] = useState<DraftAttachment[]>([]);
  const [composerError, setComposerError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editAttachments, setEditAttachments] = useState<DraftAttachment[]>([]);
  const [editInitialAssetIds, setEditInitialAssetIds] = useState<string[]>([]);
  const [messageError, setMessageError] = useState<{ id: string; text: string } | null>(null);
  const [busyMessageId, setBusyMessageId] = useState<string | null>(null);
  const [stopRequested, setStopRequested] = useState(false);
  const [stopConfirmed, setStopConfirmed] = useState(false);
  const [stoppedDraftVersionId, setStoppedDraftVersionId] = useState<string | null>(null);
  const submitKeyRef = useRef<string | null>(null);
  const timelineScrollRef = useRef<HTMLDivElement>(null);
  const followBottomRef = useRef(true);
  const [atLatest, setAtLatest] = useState(true);
  const scrollConversationRef = useRef<string | null>(null);
  const reducedMotion = usePrefersReducedMotion();
  const [activeRailKey, setActiveRailKey] = useState<string | null>(null);
  const [railTipKey, setRailTipKey] = useState<string | null>(null);
  const composerFileInputRef = useRef<HTMLInputElement>(null);
  const editFileInputRef = useRef<HTMLInputElement>(null);
  const uploadCounterRef = useRef(0);
  const attachmentControllersRef = useRef<Map<string, AbortController>>(new Map());
  const previewUrlsRef = useRef<Set<string>>(new Set());

  const maxChars = session?.limits?.message_chars ?? 32000;
  const maxAttachments = Math.min(
    session?.limits?.message_attachments ?? MAX_MESSAGE_ATTACHMENTS,
    MAX_MESSAGE_ATTACHMENTS,
  );
  const visionSupported = session?.model_capabilities?.vision === true;

  const conversationSteps = useMemo(
    () =>
      Object.values(runStepsMap)
        .filter((step) => !conversationId || step.conversation_id === conversationId)
        .sort(
          (a, b) =>
            (a.ticket_id ?? "").localeCompare(b.ticket_id ?? "") ||
            (a.agent_key ?? "").localeCompare(b.agent_key ?? "") ||
            a.started_at - b.started_at ||
            a.step_index - b.step_index,
        ),
    [runStepsMap, conversationId],
  );
  const runtimeRunning =
    activeUserMessages.length > 0 ||
    conversationSteps.some((step) => isActiveRunStep(step, tickets));

  useEffect(() => {
    if (!runtimeRunning) return;
    const previous = document.title;
    document.title = "● 运行中 · Super Atoms";
    return () => {
      document.title = previous;
    };
  }, [runtimeRunning]);
  const activityGroups = useMemo(
    () => groupRunSteps(conversationSteps, tickets, { runActive: runtimeRunning }),
    [conversationSteps, tickets, runtimeRunning],
  );

  const visibleCards = useMemo(
    () =>
      cards.filter(
        (card) =>
          !isHiddenChatCardKind(card.kind) &&
          (!conversationId || !card.conversation_id || card.conversation_id === conversationId),
      ),
    [cards, conversationId],
  );

  const timeline = useMemo<TimelineEntry[]>(() => {
    const cardsByMessage = new Map<string, Card>();
    for (const card of visibleCards) {
      const owner = messages.find((message) => message.card_id === card.id);
      if (owner) cardsByMessage.set(owner.id, card);
    }
    const linkedCardIds = new Set([...cardsByMessage.values()].map((card) => card.id));
    const entries: TimelineEntry[] = [];
    for (const message of messages) {
      entries.push({
        kind: "message",
        key: `m:${message.id}`,
        at: messageAt(message),
        order: message.queue_order ?? 0,
        message,
        linkedCard: cardsByMessage.get(message.id),
      });
    }
    for (const card of visibleCards) {
      if (linkedCardIds.has(card.id)) continue;
      entries.push({
        kind: "card",
        key: `c:${card.id}`,
        at: card.created_at ?? "",
        order: 0,
        card,
      });
    }
    for (const group of activityGroups) {
      entries.push({
        kind: "activity",
        key: `a:${group.key}`,
        at: new Date(group.startedAt).toISOString(),
        order: 0,
        group,
      });
    }
    return entries.sort((a, b) => {
      const byTime = a.at.localeCompare(b.at);
      if (byTime !== 0) return byTime;
      const kindOrder = timelineKindRank(a.kind) - timelineKindRank(b.kind);
      if (kindOrder !== 0) return kindOrder;
      if (a.kind === "message" && b.kind === "message") {
        const byQueue = (a.message.queue_order ?? 0) - (b.message.queue_order ?? 0);
        if (byQueue !== 0) return byQueue;
      }
      return a.key.localeCompare(b.key);
    });
  }, [visibleCards, messages, activityGroups]);

  const scrollSignature = useMemo(() => {
    const parts: string[] = [];
    for (const message of messages) {
      parts.push(
        `m:${message.id}:${message.status}:${message.content.length}:${message.updated_at ?? ""}:${message.card_id ?? ""}`,
      );
    }
    for (const card of visibleCards) {
      parts.push(
        `c:${card.id}:${card.state}:${card.completed_at ?? ""}:${JSON.stringify(card.payload ?? {})}`,
      );
    }
    for (const group of activityGroups) {
      parts.push(
        `a:${group.key}:${group.status}:${group.finishedAt ?? ""}:${group.steps.length}:${group.steps
          .map((step) => `${step.key}:${step.phase}:${step.title}`)
          .join(",")}`,
      );
    }
    return parts.join("|");
  }, [messages, visibleCards, activityGroups]);

  function handleTimelineScroll() {
    const container = timelineScrollRef.current;
    if (!container) return;
    const distance =
      container.scrollHeight - container.scrollTop - container.clientHeight;
    const next = distance <= SCROLL_FOLLOW_THRESHOLD_PX;
    followBottomRef.current = next;
    setAtLatest((previous) => (previous === next ? previous : next));
  }

  useEffect(() => {
    const container = timelineScrollRef.current;
    if (!container) return;
    if (scrollConversationRef.current !== conversationId) {
      scrollConversationRef.current = conversationId;
      followBottomRef.current = true;
      setAtLatest(true);
    }
    if (!followBottomRef.current) return;
    container.scrollTop = container.scrollHeight;
  }, [scrollSignature, conversationId]);

  function scrollToLatest() {
    const container = timelineScrollRef.current;
    if (!container) return;
    followBottomRef.current = true;
    setAtLatest(true);
    if (typeof container.scrollTo === "function") {
      container.scrollTo({
        top: container.scrollHeight,
        behavior: reducedMotion ? "auto" : "smooth",
      });
    } else {
      container.scrollTop = container.scrollHeight;
    }
  }

  const railItems = useMemo<RailItem[]>(() => {
    const items: RailItem[] = [];
    for (const entry of timeline) {
      if (entry.kind === "message") {
        const message = entry.message;
        if (message.role === "user") {
          items.push({
            key: entry.key,
            kind: "user",
            label: "你",
            summary: summaryText(message.content, 40) || "用户消息",
          });
        } else if (message.role === "system") {
          items.push({
            key: entry.key,
            kind: "system",
            label: "系统",
            summary: summaryText(message.content, 40) || "系统消息",
          });
        } else {
          const profile = botProfileFor(message.agent_key);
          const content = message.content.trim();
          items.push({
            key: entry.key,
            kind: entry.linkedCard?.kind === "preview" ? "version" : "bot",
            label: profile.name,
            summary:
              summaryText(content, 40) ||
              (message.status === "processing" ? "正在处理…" : "助手消息"),
          });
        }
      } else if (entry.kind === "card") {
        items.push({
          key: entry.key,
          kind: entry.card.kind === "preview" ? "version" : "card",
          label: RAIL_CARD_LABELS[entry.card.kind] ?? "卡片",
          summary: cardRailTitle(entry.card),
        });
      } else {
        const group = entry.group;
        const firstStep = group.steps[0]?.title;
        items.push({
          key: entry.key,
          kind: "activity",
          label: `${agentDisplayName(group.agentKey)} · 执行`,
          summary:
            group.status === "working"
              ? `${firstStep ?? "执行中"} · 已处理 ${group.steps.length} 步`
              : `${firstStep ?? "执行步骤"} · 共 ${group.steps.length} 步`,
        });
      }
    }
    return items;
  }, [timeline]);

  useEffect(() => {
    const container = timelineScrollRef.current;
    if (!container || railItems.length === 0) {
      setActiveRailKey(null);
      return;
    }
    let frame = 0;
    const update = () => {
      frame = 0;
      const anchors = Array.from(
        container.querySelectorAll<HTMLElement>("[data-rail-key]"),
      );
      if (anchors.length === 0) return;
      const atBottom =
        container.scrollHeight > container.clientHeight &&
        container.scrollHeight - container.scrollTop - container.clientHeight < 4;
      let current = anchors[0]?.dataset.railKey ?? null;
      if (atBottom) {
        current = anchors[anchors.length - 1]?.dataset.railKey ?? current;
      } else {
        const rect = container.getBoundingClientRect();
        const probe = rect.top + container.clientHeight * 0.4;
        for (const anchor of anchors) {
          if (anchor.getBoundingClientRect().top <= probe) {
            current = anchor.dataset.railKey ?? current;
          } else {
            break;
          }
        }
      }
      setActiveRailKey((previous) => (previous === current ? previous : current));
    };
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(update);
    };
    update();
    container.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      container.removeEventListener("scroll", onScroll);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [railItems, conversationId]);

  function jumpToRail(key: string) {
    setActiveRailKey(key);
    const container = timelineScrollRef.current;
    if (!container) return;
    const anchors = Array.from(container.querySelectorAll<HTMLElement>("[data-rail-key]"));
    const target = anchors.find((anchor) => anchor.dataset.railKey === key);
    if (!target) return;
    const top =
      target.getBoundingClientRect().top -
      container.getBoundingClientRect().top +
      container.scrollTop -
      12;
    const nextTop = Math.max(0, top);
    if (typeof container.scrollTo === "function") {
      container.scrollTo({
        top: nextTop,
        behavior: reducedMotion ? "auto" : "smooth",
      });
    } else {
      container.scrollTop = nextTop;
    }
  }

  function handleRailKeyDown(
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    const ticks = Array.from(
      event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
        ".chat-rail-tick",
      ) ?? [],
    );
    if (ticks.length === 0) return;
    let next = index;
    if (event.key === "ArrowDown") next = Math.min(ticks.length - 1, index + 1);
    else if (event.key === "ArrowUp") next = Math.max(0, index - 1);
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = ticks.length - 1;
    else return;
    event.preventDefault();
    ticks[next]?.focus();
  }

  const hasProcessingMessage = messages.some(
    (message) => message.role === "user" && message.status === "processing",
  );
  const hasWorkingActivity = activityGroups.some((group) => group.status === "working");
  const showActivityPlaceholder = hasProcessingMessage && !hasWorkingActivity;
  const activeAgentEntry = Object.entries(bots).find(
    ([, state]) => state === "working" || state === "thinking",
  );
  const placeholderAgentKey = activeAgentEntry?.[0] ?? "milo";
  const placeholderAgentProfile = botProfileFor(placeholderAgentKey);
  const placeholderLabel =
    placeholderAgentKey === "milo"
      ? "Milo 正在处理…"
      : `${placeholderAgentProfile.name} 正在准备…`;
  // 正在停止 intermediate state: stays visible from STOP until the server
  // confirms (response + cancelled messages) or the run is no longer active.
  const stopping = stopRequested && (runtimeRunning || !stopConfirmed);

  useEffect(() => {
    const rows = overview?.run_steps;
    if (!rows || rows.length === 0) return;
    useProjectEvents.getState().hydrateRunSteps(projectId, conversationId ?? null, rows);
  }, [overview, projectId, conversationId]);

  useEffect(() => {
    const controllers = attachmentControllersRef.current;
    const previews = previewUrlsRef.current;
    return () => {
      for (const controller of controllers.values()) controller.abort();
      controllers.clear();
      for (const url of previews) {
        if (!url.startsWith("blob:")) continue;
        try {
          URL.revokeObjectURL?.(url);
        } catch {
          // ignore blob URL cleanup failures in constrained environments
        }
      }
      previews.clear();
    };
  }, []);

  useEffect(() => {
    if (!conversationId) return;
    setClosedTabIds((current) => {
      if (!current.has(conversationId)) return current;
      const next = new Set(current);
      next.delete(conversationId);
      writeClosedTabIds(projectId, next);
      return next;
    });
  }, [conversationId, projectId]);

  function releasePreview(url?: string | null) {
    if (!url || !url.startsWith("blob:")) return;
    try {
      URL.revokeObjectURL?.(url);
    } catch {
      // jsdom/Vitest may not support blob URL revocation; previews are optional.
    }
    previewUrlsRef.current.delete(url);
  }

  function abortAttachmentUpload(localId: string) {
    const controller = attachmentControllersRef.current.get(localId);
    if (controller) {
      controller.abort();
      attachmentControllersRef.current.delete(localId);
    }
  }

  function clearDraftAttachments() {
    for (const attachment of draftAttachments) {
      abortAttachmentUpload(attachment.localId);
      releasePreview(attachment.previewUrl);
    }
    setDraftAttachments([]);
  }

  function removeDraftAttachment(target: "composer" | "edit", localId: string) {
    abortAttachmentUpload(localId);
    const update = (current: DraftAttachment[]) => {
      const item = current.find((attachment) => attachment.localId === localId);
      releasePreview(item?.previewUrl);
      return current.filter((attachment) => attachment.localId !== localId);
    };
    if (target === "edit") setEditAttachments(update);
    else setDraftAttachments(update);
  }

  function readyAttachmentIds(items: DraftAttachment[]): string[] {
    return items
      .filter((attachment) => attachment.status === "ready" && attachment.assetId)
      .map((attachment) => attachment.assetId as string);
  }

  async function addFiles(target: "composer" | "edit", fileList: FileList | File[] | null) {
    const files = Array.from(fileList ?? []);
    if (files.length === 0) return;
    setComposerError(null);
    const current = target === "edit" ? editAttachments : draftAttachments;
    const remaining = maxAttachments - current.length;
    if (remaining <= 0) {
      setComposerError(`最多只能附加 ${maxAttachments} 个附件。`);
      return;
    }
    const accepted: File[] = [];
    let rejectedNote: string | null = null;
    for (const file of files) {
      if (!isAcceptedAttachment(file)) {
        rejectedNote = `不支持的附件类型：${file.name}（仅支持图片 PNG/JPEG/WebP/GIF 与文本/Markdown）`;
        continue;
      }
      if (file.size > 25 * 1024 * 1024) {
        rejectedNote = `附件过大：${file.name}（单个上限 25MB）`;
        continue;
      }
      accepted.push(file);
    }
    if (rejectedNote) setComposerError(rejectedNote);
    const batch = accepted.slice(0, remaining);
    if (accepted.length > remaining) {
      setComposerError(`最多只能附加 ${maxAttachments} 个附件，多余的 ${accepted.length - remaining} 个已忽略。`);
    }
    const setter = target === "edit" ? setEditAttachments : setDraftAttachments;
    for (const file of batch) {
      const localId = `att_${Date.now().toString(36)}_${uploadCounterRef.current++}`;
      const mime = (file.type || (file.name.toLowerCase().endsWith(".md") ? "text/markdown" : file.name.toLowerCase().endsWith(".txt") ? "text/plain" : "")).toLowerCase();
      const kind = kindForMime(mime);
      let previewUrl: string | null = null;
      if (kind === "image" && typeof URL.createObjectURL === "function") {
        try {
          previewUrl = URL.createObjectURL(file);
        } catch {
          previewUrl = null;
        }
      }
      if (previewUrl) previewUrlsRef.current.add(previewUrl);
      const controller = new AbortController();
      attachmentControllersRef.current.set(localId, controller);
      const draftItem: DraftAttachment = {
        localId,
        filename: file.name,
        mime,
        kind: kind === "other" ? "text" : kind,
        status: "uploading",
        previewUrl,
      };
      setter((items) => (items.length >= maxAttachments ? items : [...items, draftItem]));
      void (async () => {
        const patch = (update: Partial<DraftAttachment>) => {
          if (controller.signal.aborted) return;
          setter((items) =>
            items.map((item) => (item.localId === localId ? { ...item, ...update } : item)),
          );
        };
        try {
          const uploaded = await uploadAsset(projectId, file, {
            purpose: "message",
            placeOnCanvas: false,
          });
          if (controller.signal.aborted) return;
          const initial = uploaded.asset;
          patch({
            assetId: initial.id,
            kind: initial.kind || draftItem.kind,
            mime: initial.mime || mime,
            status: initial.status === "ready" ? "ready" : "processing",
            thumbnailUrl: initial.thumbnail_url ?? null,
            contentUrl: initial.content_url ?? `/api/assets/${encodeURIComponent(initial.id)}/content`,
            width: initial.width,
            height: initial.height,
            textPreview: typeof initial.meta?.text === "string" ? initial.meta.text.slice(0, 280) : null,
          });
          if (initial.status === "ready") return;
          const ready = await waitForAssetReady(initial.id, { signal: controller.signal });
          patch({
            assetId: ready.id,
            kind: ready.kind || draftItem.kind,
            mime: ready.mime || mime,
            status: "ready",
            thumbnailUrl: ready.thumbnail_url ?? null,
            contentUrl: ready.content_url ?? `/api/assets/${encodeURIComponent(ready.id)}/content`,
            width: ready.width,
            height: ready.height,
            textPreview: typeof ready.meta?.text === "string" ? ready.meta.text.slice(0, 280) : null,
          });
        } catch (cause) {
          if (controller.signal.aborted || (cause instanceof DOMException && cause.name === "AbortError")) return;
          patch({ status: "failed", error: describeError(cause) });
        } finally {
          attachmentControllersRef.current.delete(localId);
        }
      })();
    }
  }

  function versionLabelFor(versionId: string): string | null {
    const version = versions.find((item) => item.id === versionId);
    return version ? `V${version.number}` : null;
  }

  async function sendMessage(content: string, idempotencyKey?: string, attachmentIds?: string[]) {
    const trimmed = content.trim();
    if (!trimmed) throw new Error("消息内容不能为空");
    setStopRequested(false);
    setStopConfirmed(false);
    let cid = conversationId;
    if (!cid) {
      const created = await createConversationMutation.mutateAsync({ title: "主聊天" });
      cid = created.id;
      onSelectConversation(created.id);
    }
    await sendMessageMutation.mutateAsync({
      conversationId: cid,
      content: trimmed,
      ...(attachmentIds && attachmentIds.length > 0 ? { attachment_ids: attachmentIds } : {}),
      idempotencyKey: idempotencyKey ?? newIdempotencyKey(),
    });
  }

  async function submitDraft() {
    if (sending) return;
    const content = draft.trim();
    if (!content) return;
    if (draftAttachments.some((attachment) => attachment.status !== "ready")) {
      setComposerError("附件尚未就绪，请稍候或移除失败附件后再发送。");
      return;
    }
    setSending(true);
    setComposerError(null);
    setNotice(null);
    submitKeyRef.current ??= newIdempotencyKey();
    try {
      await sendMessage(content, submitKeyRef.current, readyAttachmentIds(draftAttachments));
      setDraft("");
      clearDraftAttachments();
      setStoppedDraftVersionId(null);
      submitKeyRef.current = null;
    } catch (cause) {
      setComposerError(describeError(cause));
    } finally {
      setSending(false);
    }
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitDraft();
    }
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitDraft();
  }

  async function stopRun() {
    if (!conversationId || stopping) return;
    setComposerError(null);
    setNotice(null);
    setStopRequested(true);
    setStopConfirmed(false);
    try {
      const response = await stopMutation.mutateAsync({ conversationId, cancel_queued: true });
      if (!response.stopped) {
        setStopRequested(false);
        setStopConfirmed(false);
        setNotice({ tone: "success", text: "当前没有运行中的任务。" });
        return;
      }
      setStopRequested(true);
      setStopConfirmed(true);
      const draftId = response.preserved_draft_version_id ?? null;
      setStoppedDraftVersionId(draftId);
      const draftNumber = draftId ? versionLabelFor(draftId) : null;
      const draftSuffix = draftId
        ? ` 草稿版本${draftNumber ? ` ${draftNumber} ` : " "}已保留（${draftId}），可在版本列表中查看。`
        : "";
      if (response.cancelled_message_ids.length > 0) {
        setNotice({
          tone: "success",
          text: `已请求停止，并取消 ${response.cancelled_message_ids.length} 条排队消息。${draftSuffix}`,
        });
      } else {
        setNotice({
          tone: "success",
          text: `已请求停止，正在收尾并保留已生成内容…${draftSuffix}`,
        });
      }
    } catch (cause) {
      setStopRequested(false);
      setStopConfirmed(false);
      setComposerError(describeError(cause));
    }
  }

  async function beginEdit(message: Message) {
    setEditingId(message.id);
    setEditText(message.content);
    const initial = draftFromMessageAttachments(message.attachments);
    setEditAttachments(initial);
    setEditInitialAssetIds(initial.map((item) => item.assetId ?? ""));
    setMessageError(null);
  }

  function cancelEdit() {
    for (const attachment of editAttachments) {
      abortAttachmentUpload(attachment.localId);
      releasePreview(attachment.previewUrl);
    }
    setEditingId(null);
    setEditText("");
    setEditAttachments([]);
    setEditInitialAssetIds([]);
  }

  async function saveEdit(message: Message) {
    if (!conversationId) return;
    const content = editText.trim();
    if (!content) {
      setMessageError({ id: message.id, text: "消息内容不能为空。" });
      return;
    }
    if (editAttachments.some((attachment) => attachment.status !== "ready")) {
      setMessageError({ id: message.id, text: "附件尚未就绪，请稍候或移除失败附件后再保存。" });
      return;
    }
    const assetIds = readyAttachmentIds(editAttachments);
    const attachmentsChanged =
      assetIds.length !== editInitialAssetIds.length ||
      assetIds.some((id, index) => id !== editInitialAssetIds[index]);
    setBusyMessageId(message.id);
    setMessageError(null);
    try {
      await editMessageMutation.mutateAsync({
        conversationId,
        messageId: message.id,
        content,
        ...(attachmentsChanged || editInitialAssetIds.length > 0 || assetIds.length > 0
          ? { attachment_ids: assetIds }
          : {}),
      });
      cancelEdit();
    } catch (cause) {
      setMessageError({ id: message.id, text: describeError(cause) });
    } finally {
      setBusyMessageId(null);
    }
  }

  async function cancelQueued(message: Message) {
    if (!conversationId) return;
    setBusyMessageId(message.id);
    setMessageError(null);
    try {
      await deleteMessageMutation.mutateAsync({
        conversationId,
        messageId: message.id,
      });
    } catch (cause) {
      setMessageError({ id: message.id, text: describeError(cause) });
    } finally {
      setBusyMessageId(null);
    }
  }

  async function retryMessage(message: Message) {
    setSending(true);
    setComposerError(null);
    setNotice(null);
    try {
      const attachmentIds = (message.attachments ?? []).map((attachment) => attachment.asset_id);
      await sendMessage(message.content, undefined, attachmentIds);
      setNotice({ tone: "success", text: "已重新发送该消息。" });
    } catch (cause) {
      setComposerError(describeError(cause));
    } finally {
      setSending(false);
    }
  }

  async function createNewConversation() {
    setNotice(null);
    try {
      const created = await createConversationMutation.mutateAsync({
        title: `新会话 ${conversations.length + 1}`,
      });
      onSelectConversation(created.id);
    } catch (cause) {
      setNotice({ tone: "error", text: describeError(cause) });
    }
  }

  // No DELETE /api/conversations/{id} endpoint exists (docs/api/03), so closing
  // a tab is a local, session-scoped hide; the conversation stays in the project.
  function closeConversationTab(target: Conversation) {
    if (target.id === "__pending__" || tabConversations.length <= 1) return;
    const index = tabConversations.findIndex((item) => item.id === target.id);
    const next = new Set(closedTabIds);
    next.add(target.id);
    setClosedTabIds(next);
    writeClosedTabIds(projectId, next);
    if (target.id === conversationId) {
      const fallback = tabConversations[index + 1] ?? tabConversations[index - 1];
      if (fallback && fallback.id !== "__pending__") onSelectConversation(fallback.id);
    }
  }

  const cardActions: CardActions = {
    respond: (requestId, action, value) =>
      respondMutation.mutateAsync({
        requestId,
        action,
        value,
        idempotencyKey: newIdempotencyKey(),
      }),
    cardAction: (cardId, action, payload) =>
      cardActionMutation.mutateAsync({ cardId, action, payload }),
    refreshRequest: async (requestId) => {
      const request = await getRequest(requestId);
      upsertRequestInCache(queryClient, projectId, request);
      return request;
    },
    sendMessage: async (content) => {
      await sendMessage(content);
    },
    openPreview: (versionId) => onOpenPreview(versionId),
    setCurrentVersion: conversationId
      ? async (versionId) => {
          await patchConversationMutation.mutateAsync({
            conversationId,
            body: { current_version_id: versionId },
          });
        }
      : undefined,
    publishVersion: async (versionId) =>
      publishMutation.mutateAsync({ version_id: versionId, idempotencyKey: newIdempotencyKey() }),
    fetchVersion: (versionId) =>
      queryClient.fetchQuery({ queryKey: qk.version(versionId), queryFn: () => getVersion(versionId) }),
  };

  const versionById = useMemo(() => {
    const map = new Map<string, VersionSummary>();
    for (const version of versions) map.set(version.id, version);
    return map;
  }, [versions]);

  const pendingByConversation = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of overview?.needs_you ?? []) {
      if (item.conversation_id) {
        counts.set(item.conversation_id, (counts.get(item.conversation_id) ?? 0) + 1);
      }
    }
    return counts;
  }, [overview]);

  const tabConversations = useMemo<Conversation[]>(() => {
    let all: Conversation[];
    if (conversations.length === 0) {
      all = [
        {
          id: conversationId ?? "__pending__",
          title: "主聊天",
          status: "active",
        },
      ];
    } else if (
      conversationId &&
      !conversations.some((conversation) => conversation.id === conversationId)
    ) {
      all = [{ id: conversationId, title: "主聊天", status: "active" }, ...conversations];
    } else {
      all = conversations;
    }
    const open = all.filter(
      (conversation) => conversation.id === conversationId || !closedTabIds.has(conversation.id),
    );
    if (open.length <= MAX_SESSION_TABS) return open;
    const activeIndex = open.findIndex((conversation) => conversation.id === conversationId);
    if (activeIndex >= 0 && activeIndex >= MAX_SESSION_TABS) {
      return [...open.slice(0, MAX_SESSION_TABS - 1), open[activeIndex]];
    }
    return open.slice(0, MAX_SESSION_TABS);
  }, [conversations, conversationId, closedTabIds]);

  function renderMessage(message: Message) {
    const failure = describeMessageError(message.error);
    const retryableFailure = isMessageRetryable(message.error);
    const isUser = message.role === "user";
    const isSystem = message.role === "system";
    const statusLabel = MESSAGE_STATUS_LABELS[message.status] ?? message.status;
    const statusTone = USER_STATUS_TONES[message.status] ?? "bg-secondary text-muted-foreground";
    const canEdit = isUser && message.status === "queued";
    const editing = editingId === message.id;
    const rowError = messageError?.id === message.id ? messageError.text : null;
    const profile = botProfileFor(message.agent_key);
    const isProcessing = message.status === "processing";
    const isStreaming = !isUser && !isSystem && isProcessing;
    const showThinking = isStreaming && message.content.trim().length === 0;
    const liveAgentState: AvatarState | undefined = bots[profile.id];
    const messageAvatarState: AvatarState = isStreaming
      ? liveAgentState === "working" ||
        liveAgentState === "waiting" ||
        liveAgentState === "blocked"
        ? liveAgentState
        : "thinking"
      : message.status === "failed"
        ? "blocked"
        : liveAgentState ?? "idle";

    if (isSystem) {
      return (
        <div key={message.id} data-testid={`message-${message.id}`} data-message-role="system" className="ux-step-enter min-w-0">
          <div className="rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs leading-relaxed text-body">
            <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
              <span>系统</span>
              <span className={cn("rounded-full px-1.5 py-0.5 text-[10px] font-medium", statusTone)}>
                {statusLabel}
              </span>
              <span className="ml-auto tabular-nums">{formatTime(message.created_at)}</span>
            </div>
            <p className="whitespace-pre-wrap break-words">{message.content}</p>
            {message.error && (
              <p className="mt-1.5 text-[11px] text-destructive">
                <span>{failure.text}</span>
                {failure.code && (
                  <span className="ml-1.5 rounded bg-destructive/10 px-1.5 py-px font-mono text-[10px]">
                    {failure.code}
                  </span>
                )}
              </p>
            )}
          </div>
          {rowError && <p role="alert" className="mt-1 text-[11px] text-destructive">{rowError}</p>}
        </div>
      );
    }

    if (isUser) {
      return (
        <div
          key={message.id}
          data-testid={`message-${message.id}`}
          data-message-role="user"
          data-message-status={message.status}
          className="ux-step-enter flex min-w-0 flex-col items-end gap-1"
        >
          <div
            className={cn(
              "flex flex-col items-end gap-1",
              editing ? "w-full max-w-[88%] min-w-[260px]" : "max-w-[76%]",
            )}
          >
            {editing ? (
              <div className="w-full min-w-[260px] rounded-2xl border border-[#EDE4DA] bg-background p-2">
                <textarea
                  aria-label="编辑排队消息"
                  value={editText}
                  onChange={(event) => setEditText(event.target.value)}
                  rows={2}
                  maxLength={maxChars}
                  className="w-full resize-none bg-transparent text-sm leading-relaxed text-foreground outline-none"
                />
                {editAttachments.length > 0 && (
                  <div className="mt-1">
                    <DraftAttachmentChips
                      items={editAttachments}
                      onRemove={(localId) => removeDraftAttachment("edit", localId)}
                      disabled={busyMessageId === message.id}
                      label="编辑消息附件"
                    />
                  </div>
                )}
                <input
                  ref={editFileInputRef}
                  data-testid="edit-attachment-input"
                  type="file"
                  multiple
                  accept={CHAT_ATTACHMENT_ACCEPT}
                  className="hidden"
                  aria-label="为排队消息添加附件"
                  onChange={(event) => {
                    void addFiles("edit", event.currentTarget.files);
                    event.currentTarget.value = "";
                  }}
                />
                <div className="mt-1 flex items-center justify-between gap-1.5">
                  <button
                    type="button"
                    disabled={busyMessageId === message.id || editAttachments.length >= maxAttachments}
                    onClick={() => editFileInputRef.current?.click()}
                    className="inline-flex items-center gap-1 rounded px-1 py-0.5 text-[11px] text-body hover:bg-muted disabled:opacity-50"
                  >
                    <PaperclipIcon className="size-3" aria-hidden="true" />
                    添加附件（{editAttachments.length}/{maxAttachments}）
                  </button>
                  <div className="flex items-center gap-1.5">
                    <Button size="xs" variant="ghost" onClick={cancelEdit}>
                      取消
                    </Button>
                    <Button
                      size="xs"
                      disabled={busyMessageId === message.id}
                      onClick={() => void saveEdit(message)}
                    >
                      <CheckIcon className="size-3" aria-hidden="true" />
                      保存
                    </Button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="max-w-full rounded-[18px_18px_6px_18px] bg-[#F8ECE2] px-3.5 py-[9px] text-[13.5px] leading-[1.6] text-foreground">
                <Markdown
                  content={message.content}
                  className="text-[13.5px] leading-[1.6] text-foreground"
                />
                <MessageAttachmentChips attachments={message.attachments} />
              </div>
            )}
            <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px] text-muted-foreground">
              <span className="tabular-nums">{formatTime(message.created_at)}</span>
              {canEdit && !editing && (
                <>
                  <button
                    type="button"
                    aria-label="编辑消息"
                    title="编辑排队消息"
                    disabled={busyMessageId === message.id}
                    onClick={() => void beginEdit(message)}
                    className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-body hover:bg-muted disabled:opacity-50"
                  >
                    <PencilIcon className="size-3" aria-hidden="true" />
                    编辑
                  </button>
                  <button
                    type="button"
                    aria-label="删除排队消息"
                    title="取消该排队消息"
                    disabled={busyMessageId === message.id}
                    onClick={() => void cancelQueued(message)}
                    className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-destructive hover:bg-destructive/10 disabled:opacity-50"
                  >
                    <Trash2Icon className="size-3" aria-hidden="true" />
                    删除
                  </button>
                </>
              )}
            </div>
            {message.status === "failed" && (
              <div className="flex max-w-full flex-wrap items-center justify-end gap-2 rounded-lg bg-destructive/8 px-2.5 py-1.5 text-[11px] text-destructive">
                <span className="flex flex-wrap items-center gap-1.5">
                  <span className="break-words">{failure.text}</span>
                  {failure.code && (
                    <span className="rounded bg-destructive/10 px-1.5 py-px font-mono text-[10px]">
                      {failure.code}
                    </span>
                  )}
                </span>
                {retryableFailure ? (
                  <button
                    type="button"
                    disabled={sending}
                    onClick={() => void retryMessage(message)}
                    className="inline-flex items-center gap-1 rounded-full border border-destructive/30 px-2 py-0.5 font-medium hover:bg-destructive/10 disabled:opacity-50"
                  >
                    <RefreshCwIcon className="size-3" aria-hidden="true" />
                    重试
                  </button>
                ) : (
                  <span className="text-[10.5px] text-destructive/80">
                    请修改需求或更换技术栈后重新发送。
                  </span>
                )}
              </div>
            )}
            {rowError && <p role="alert" className="text-[11px] text-destructive">{rowError}</p>}
          </div>
        </div>
      );
    }

    // Bot / assistant message
    return (
      <div
        key={message.id}
        data-testid={`message-${message.id}`}
        data-message-role="bot"
        data-message-status={message.status}
        data-streaming={isStreaming ? "true" : undefined}
        className="ux-step-enter flex min-w-0 items-start gap-2.5"
      >
        <BotAvatar
          agent={profile.id}
          state={messageAvatarState}
          size={30}
          label={`${profile.name} avatar`}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[12px] font-bold text-foreground">{profile.name}</span>
            {profile.role && (
              <span className="text-[11px] font-medium text-muted-foreground">
                {profile.role.split(" · ")[0]}
              </span>
            )}
            {message.status !== "completed" && (
              <span className={cn("rounded-full px-1.5 py-0.5 text-[10px] font-medium", statusTone)}>
                {statusLabel}
              </span>
            )}
            <span className="ml-auto text-[10px] tabular-nums text-muted-foreground">
              {formatTime(message.created_at)}
            </span>
          </div>
          {showThinking ? (
            <div
              data-testid="message-thinking"
              role="status"
              aria-live="polite"
              className="flex items-center gap-2 py-0.5 text-[13.5px] leading-[1.7] text-muted-foreground"
            >
              <span>思考中…</span>
              <span data-testid="typing-dots" className="inline-flex items-center gap-1" aria-hidden="true">
                {[0, 1, 2].map((index) => (
                  <span
                    key={index}
                    className="ux-typing-dot size-1 rounded-full bg-primary"
                    style={{ animationDelay: `${index * 140}ms` }}
                  />
                ))}
              </span>
            </div>
          ) : (
            <div className="max-w-[62ch]" aria-busy={isStreaming || undefined}>
              <Markdown content={message.content} streaming={isStreaming} />
            </div>
          )}
          {message.status === "failed" ? (
            <div
              data-testid="message-failed"
              className="mt-1.5 flex max-w-full flex-col items-start gap-1 rounded-lg bg-destructive/8 px-2.5 py-1.5 text-[11px] text-destructive"
            >
              <span className="flex flex-wrap items-center gap-1.5">
                <span className="break-words font-medium">{failure.text}</span>
                {failure.code && (
                  <span className="rounded bg-destructive/10 px-1.5 py-px font-mono text-[10px]">
                    {failure.code}
                  </span>
                )}
              </span>
              {failure.raw && (
                <details className="text-[10.5px] text-destructive/80">
                  <summary className="cursor-pointer select-none">技术详情</summary>
                  <p className="mt-1 whitespace-pre-wrap break-words font-mono">{failure.raw}</p>
                </details>
              )}
            </div>
          ) : (
            message.error && (
              <p className="mt-1 text-[11px] text-destructive">
                <span>{failure.text}</span>
                {failure.code && (
                  <span className="ml-1.5 rounded bg-destructive/10 px-1.5 py-px font-mono text-[10px]">
                    {failure.code}
                  </span>
                )}
              </p>
            )
          )}
          {rowError && <p role="alert" className="mt-1 text-[11px] text-destructive">{rowError}</p>}
        </div>
      </div>
    );
  }

  const messagesLoading = Boolean(conversationId) && messagesQuery.isLoading;
  const hasContent =
    messages.length > 0 || visibleCards.length > 0 || conversationSteps.length > 0;

  return (
    <section
      aria-label="聊天窗口"
      data-testid="chat-pane"
      data-chat-width={fullWidth ? "full" : "contained"}
      className="relative flex min-h-0 min-w-0 flex-1 flex-col bg-card"
    >
      <header className="flex h-12 shrink-0 items-center gap-1 border-b border-[#EDE4DA] bg-card px-3">
        <div
          role="tablist"
          aria-label="会话标签"
          className="scrollbar-thin flex min-h-0 min-w-0 items-center gap-1 overflow-x-auto"
          data-testid="conversation-tabs"
        >
          {tabConversations.map((conversation) => {
            const active =
              conversation.id === "__pending__"
                ? conversationId === null
                : conversation.id === conversationId;
            const pendingCount = pendingByConversation.get(conversation.id) ?? 0;
            const title = conversationTabTitle(conversation, messages);
            const closable = conversation.id !== "__pending__" && tabConversations.length > 1;
            return (
              <div
                key={conversation.id}
                className={cn(
                  "group/stab flex h-8 max-w-[200px] min-w-0 shrink items-center rounded-[9px] pl-[11px] pr-2 text-[12.5px] transition-colors",
                  active
                    ? "bg-[#EEE9E3] font-semibold text-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-conversation-id={conversation.id}
                  onClick={() => {
                    if (conversation.id !== "__pending__" && conversation.id !== conversationId) {
                      onSelectConversation(conversation.id);
                    }
                  }}
                  className="ux-press flex min-w-0 flex-1 items-center gap-[7px] rounded-[6px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="truncate">{title}</span>
                  {pendingCount > 0 && (
                    <span
                      className="flex size-4 shrink-0 items-center justify-center rounded-full bg-warning-soft font-mono text-[10px] font-semibold leading-none text-warning"
                      title={`${pendingCount} 个待处理请求`}
                      aria-label={`${pendingCount} 个待处理请求`}
                    >
                      ?
                    </span>
                  )}
                </button>
                {closable && (
                  <button
                    type="button"
                    aria-label={`关闭会话 ${title}`}
                    title="关闭会话"
                    data-testid={`close-conversation-${conversation.id}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      closeConversationTab(conversation);
                    }}
                    className="ux-press ml-1 flex size-[18px] shrink-0 items-center justify-center rounded-[5px] text-muted-foreground opacity-60 transition-colors hover:bg-muted hover:text-foreground group-hover/stab:opacity-95"
                  >
                    <XIcon className="size-3" aria-hidden="true" />
                  </button>
                )}
              </div>
            );
          })}
        </div>
        <button
          type="button"
          aria-label="新建会话"
          title="新建会话"
          disabled={createConversationMutation.isPending}
          onClick={() => void createNewConversation()}
          className="ux-press ml-1 flex size-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
        >
          <PlusIcon className="size-4" aria-hidden="true" />
        </button>
        {(runtimeRunning || stopping) && (
          <span
            data-testid={stopping ? "stopping-indicator" : "running-indicator"}
            aria-label={stopping ? "正在停止" : "运行中"}
            title={stopping ? "正在停止…" : "运行中"}
            className="ml-2 inline-flex shrink-0 items-center gap-1 text-[11px] text-warning"
          >
            <span className="ux-breathe-dot size-1.5 rounded-full bg-warning" aria-hidden="true" />
            <span className="hidden sm:inline">{stopping ? "正在停止…" : "运行中"}</span>
          </span>
        )}
      </header>

      <div
        ref={timelineScrollRef}
        data-testid="chat-timeline"
        onScroll={handleTimelineScroll}
        className="scrollbar-thin min-h-0 flex-1 overflow-y-auto pb-1.5 pl-[26px] pr-[48px] pt-[18px]"
      >
        <div
          data-testid="chat-timeline-inner"
          className={cn(
            "flex w-full flex-col gap-4",
            !fullWidth && "mx-auto max-w-[640px]",
          )}
        >
          {messagesQuery.error && (
            <div
              role="alert"
              className="ux-toast flex flex-wrap items-center gap-2 rounded-xl border border-destructive/25 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
            >
              <span className="break-words">
                消息加载失败：{describeError(messagesQuery.error)}
                {messagesQuery.error instanceof ApiError && messagesQuery.error.requestId
                  ? ` · ${messagesQuery.error.requestId}`
                  : ""}
              </span>
              <Button size="xs" variant="outline" onClick={() => void messagesQuery.refetch()}>
                重试
              </Button>
            </div>
          )}
          {cardsQuery.error && (
            <div role="alert" className="ux-toast rounded-xl border border-destructive/25 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive">
              卡片加载失败：{describeError(cardsQuery.error)}
            </div>
          )}
          {messagesLoading && !hasContent && <ChatThreadSkeleton label="正在加载消息…" />}
          {!messagesLoading && !messagesQuery.error && !hasContent && (
            <div
              data-testid="chat-empty"
              className="ux-panel-enter rounded-2xl border border-dashed border-border bg-background px-5 py-8 text-center"
            >
              <p className="text-sm font-medium text-foreground">
                {conversationId ? "这个会话还没有消息" : "描述你想做的产品，Milo 会开始接待"}
              </p>
            </div>
          )}

          {timeline.map((entry) => {
            if (entry.kind === "message") {
              return (
                <div
                  key={entry.key}
                  data-rail-key={entry.key}
                  className="ux-step-enter flex min-w-0 flex-col gap-2"
                >
                  {renderMessage(entry.message)}
                  {entry.linkedCard && (
                    <CardView
                      card={entry.linkedCard}
                      actions={cardActions}
                      projectId={projectId}
                      conversationId={conversationId}
                      request={entry.linkedCard.request_id ? requests[entry.linkedCard.request_id] : null}
                      version={entry.linkedCard.payload?.version_id ? versionById.get(String(entry.linkedCard.payload.version_id)) : null}
                    />
                  )}
                </div>
              );
            }
            if (entry.kind === "activity") {
              return (
                <div key={entry.key} data-rail-key={entry.key} className="ux-step-enter min-w-0">
                  <ActivityCard group={entry.group} />
                </div>
              );
            }
            return (
              <div key={entry.key} data-rail-key={entry.key} className="ux-step-enter min-w-0">
                <CardView
                  card={entry.card}
                  actions={cardActions}
                  projectId={projectId}
                  conversationId={conversationId}
                  request={entry.card.request_id ? requests[entry.card.request_id] : null}
                  version={entry.card.payload?.version_id ? versionById.get(String(entry.card.payload.version_id)) : null}
                />
              </div>
            );
          })}

          {showActivityPlaceholder && (
            <ActivityPlaceholder agentKey={placeholderAgentKey} label={placeholderLabel} />
          )}
        </div>
      </div>

      {!atLatest && (runtimeRunning || stopping) && (
        <div className="pointer-events-none absolute inset-x-0 bottom-[128px] z-10 flex justify-center">
          <button
            type="button"
            data-testid="chat-jump-latest"
            onClick={scrollToLatest}
            className="ux-toast pointer-events-auto inline-flex items-center gap-1 rounded-full border border-[#EDE4DA] bg-card px-3 py-1.5 text-[11px] font-medium text-foreground shadow-[0_8px_20px_rgba(104,62,38,0.12)] transition-colors hover:border-[#E2D0BE] hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
          >
            <ArrowDownIcon className="size-3" aria-hidden="true" />
            回到最新
          </button>
        </div>
      )}

      {railItems.length > 0 && (
        <aside
          className="chat-rail"
          aria-label="聊天历史定位"
          data-testid="chat-rail"
        >
          <div className="chat-rail-ticks" role="navigation" aria-label="消息导航">
            {railItems.map((item, index) => (
              <button
                key={item.key}
                type="button"
                className="chat-rail-tick"
                data-kind={item.kind}
                data-rail-target={item.key}
                data-active={activeRailKey === item.key ? "true" : undefined}
                data-testid={`chat-rail-tick-${index}`}
                aria-label={`${item.label}：${item.summary}`}
                aria-current={activeRailKey === item.key ? "true" : undefined}
                onClick={() => jumpToRail(item.key)}
                onMouseEnter={() => setRailTipKey(item.key)}
                onMouseLeave={() =>
                  setRailTipKey((previous) => (previous === item.key ? null : previous))
                }
                onFocus={() => setRailTipKey(item.key)}
                onBlur={() =>
                  setRailTipKey((previous) => (previous === item.key ? null : previous))
                }
                onKeyDown={(event) => handleRailKeyDown(event, index)}
              >
                <span className="chat-rail-mark" aria-hidden="true" />
                {railTipKey === item.key && (
                  <span
                    className="chat-rail-tip"
                    role="tooltip"
                    data-testid={`chat-rail-tooltip-${index}`}
                  >
                    <b>{item.label}</b>
                    <span>{item.summary}</span>
                  </span>
                )}
              </button>
            ))}
          </div>
        </aside>
      )}

      <footer className="shrink-0 px-[22px] pb-4 pt-1">
        <div data-testid="chat-composer-inner" className={cn(!fullWidth && "mx-auto max-w-[640px]")}>
          {notice && (
            <StatusToast
              tone={notice.tone}
              onDismiss={() => setNotice(null)}
              className={cn(
                "mb-2 px-3 py-2",
                notice.tone === "success"
                  ? "border-transparent bg-success-soft text-success"
                  : "border-transparent bg-destructive/8 text-destructive",
              )}
            >
              {notice.text}
            </StatusToast>
          )}
          {stoppedDraftVersionId && (
            <p
              data-testid="stopped-draft"
              className="mb-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-warning"
            >
              已停止：草稿版本
              {versionLabelFor(stoppedDraftVersionId) ? ` ${versionLabelFor(stoppedDraftVersionId)} ` : " "}
              已保留（{stoppedDraftVersionId}），可在版本列表或画布中查看。
            </p>
          )}
          {composerError && (
            <p role="alert" className="ux-toast mb-2 rounded-lg bg-destructive/8 px-3 py-2 text-xs text-destructive">
              {composerError}
            </p>
          )}
          <form onSubmit={handleSubmit}>
            <div className="rounded-[20px] border border-[#EDE4DA] bg-card px-[15px] pb-[11px] pt-[14px] shadow-[0_10px_28px_rgba(104,62,38,0.07)] transition-colors focus-within:border-primary/55">
              <label htmlFor="chat-composer" className="sr-only">
                继续和 Milo 说
              </label>
              {draftAttachments.length > 0 && (
                <div className="mb-1.5 px-1">
                  <DraftAttachmentChips
                    items={draftAttachments}
                    onRemove={(localId) => removeDraftAttachment("composer", localId)}
                    disabled={sending}
                  />
                </div>
              )}
              {!visionSupported && draftAttachments.some((attachment) => attachment.kind === "image") && (
                <p
                  data-testid="vision-warning"
                  className="mb-1.5 rounded-lg bg-warning-soft px-2.5 py-1.5 text-[11px] leading-relaxed text-warning"
                >
                  当前模型不支持图片理解（vision=false）：图片会作为素材引用并附带文件名/尺寸等元数据，不会被当作图像理解结果。
                </p>
              )}
              <textarea
                id="chat-composer"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleComposerKeyDown}
                rows={2}
                maxLength={maxChars}
                placeholder="继续和 Milo 说…"
                className="min-h-[46px] w-full resize-none bg-transparent px-0.5 py-0.5 text-[13.5px] leading-[1.6] text-foreground outline-none placeholder:text-muted-foreground"
              />
              <input
                ref={composerFileInputRef}
                data-testid="composer-attachment-input"
                type="file"
                multiple
                accept={CHAT_ATTACHMENT_ACCEPT}
                className="hidden"
                aria-label="选择附件文件"
                onChange={(event) => {
                  void addFiles("composer", event.currentTarget.files);
                  event.currentTarget.value = "";
                }}
              />
              <div className="flex items-center gap-2 px-0.5 pt-1">
                <button
                  type="button"
                  aria-label="添加附件"
                  title={`上传图片或文本附件（最多 ${maxAttachments} 个）`}
                  disabled={sending || draftAttachments.length >= maxAttachments}
                  onClick={() => composerFileInputRef.current?.click()}
                  className="ux-press flex size-[29px] items-center justify-center rounded-full border border-[#EDE4DA] text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50"
                >
                  <PaperclipIcon className="size-[15px]" aria-hidden="true" />
                </button>
                {draftAttachments.length > 0 && (
                  <span data-testid="attachment-count" className="text-[11px] tabular-nums text-muted-foreground">
                    {draftAttachments.length}/{maxAttachments}
                  </span>
                )}
                <div className="ml-auto flex items-center gap-[7px]">
                  {(runtimeRunning || stopping) && (
                    <button
                      type="button"
                      aria-label="停止当前运行"
                      disabled={!conversationId || stopMutation.isPending || stopping}
                      onClick={() => void stopRun()}
                      className="ux-press inline-flex h-[29px] items-center gap-1.5 rounded-full border border-[#EDE4DA] bg-white px-2.5 font-mono text-[10px] tracking-[0.06em] text-body transition-colors hover:text-foreground disabled:opacity-50"
                    >
                      <span className="size-[7px] rounded-[2px] bg-muted-foreground" aria-hidden="true" />
                      {stopping || stopMutation.isPending ? "正在停止…" : "STOP"}
                    </button>
                  )}
                  <Button
                    type="submit"
                    size="icon-sm"
                    aria-label="发送消息"
                    disabled={
                      !draft.trim() ||
                      sending ||
                      draftAttachments.some((attachment) => attachment.status !== "ready")
                    }
                    className="size-[31px] rounded-full bg-[#2A2320] text-[#FFF8F2] hover:bg-[#2A2320]/90"
                  >
                    <ArrowUpIcon className="size-4" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            </div>
          </form>
        </div>
      </footer>
    </section>
  );
}
