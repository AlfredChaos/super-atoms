import type { QueryClient } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import type {
  Card,
  Conversation,
  Message,
  Project,
  PublishState,
  RequestSummary,
  VersionSummary,
} from "@/lib/types";

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Merge defined fields from `patch` over `base`; objects merge one level deep. */
export function mergeDefined<T extends object>(base: T, patch: Partial<T> | undefined): T {
  if (!patch) return base;
  const result: Record<string, unknown> = { ...(base as Record<string, unknown>) };
  for (const [key, value] of Object.entries(patch as Record<string, unknown>)) {
    if (value === undefined) continue;
    const previous = result[key];
    if (isPlainObject(previous) && isPlainObject(value)) {
      result[key] = { ...previous, ...value };
    } else {
      result[key] = value;
    }
  }
  return result as T;
}

/** Card payload deltas from `card.updated` merge over the previous payload. */
export function mergeCardPayload(
  base: Record<string, unknown> | undefined,
  patch: Record<string, unknown> | undefined,
): Record<string, unknown> {
  const previous = base ?? {};
  if (!patch) return previous;
  const result: Record<string, unknown> = { ...previous };
  for (const [key, value] of Object.entries(patch)) {
    if (value === undefined) continue;
    const old = result[key];
    if (isPlainObject(old) && isPlainObject(value)) {
      result[key] = { ...old, ...value };
    } else {
      result[key] = value;
    }
  }
  return result;
}

export function compareMessages(a: Message, b: Message): number {
  const byCreated = (a.created_at ?? "").localeCompare(b.created_at ?? "");
  if (byCreated !== 0) return byCreated;
  const aOrder = a.queue_order ?? 0;
  const bOrder = b.queue_order ?? 0;
  if (aOrder !== bOrder) return aOrder - bOrder;
  return a.id.localeCompare(b.id);
}

export function upsertMessage(list: Message[], incoming: Partial<Message> & { id: string }): Message[] {
  const index = list.findIndex((item) => item.id === incoming.id);
  if (index === -1) {
    // A partial SSE summary without role/created_at still needs a safe shape.
    if (!incoming.role || !incoming.created_at) {
      const existing = list.find((item) => item.id === incoming.id);
      if (!existing) return list;
    }
    const created: Message = {
      conversation_id: "",
      role: "bot",
      status: "completed",
      content: "",
      created_at: new Date().toISOString(),
      ...incoming,
    } as Message;
    return [...list, created].sort(compareMessages);
  }
  const next = [...list];
  next[index] = mergeDefined(list[index], incoming);
  return next.sort(compareMessages);
}

export function upsertMessageInCache(
  queryClient: QueryClient,
  conversationId: string,
  incoming: Partial<Message> & { id: string },
): void {
  const key = qk.messages(conversationId);
  const existing = queryClient.getQueryData<Message[]>(key);
  if (!existing) return;
  queryClient.setQueryData<Message[]>(key, upsertMessage(existing, incoming));
}

/** Append a streamed `message.delta` to the cached message text (SSE `message.delta`). */
export function appendMessageDeltaInCache(
  queryClient: QueryClient,
  conversationId: string,
  messageId: string,
  delta: string,
  createdAt?: string,
): void {
  const key = qk.messages(conversationId);
  const existing = queryClient.getQueryData<Message[]>(key);
  if (!existing) return;
  const index = existing.findIndex((item) => item.id === messageId);
  if (index === -1) {
    const created: Message = {
      id: messageId,
      conversation_id: conversationId,
      role: "bot",
      status: "processing",
      content: delta,
      created_at: createdAt ?? new Date().toISOString(),
    };
    queryClient.setQueryData<Message[]>(key, [...existing, created].sort(compareMessages));
    return;
  }
  const current = existing[index];
  // Terminal content is authoritative; a late delta must not corrupt it.
  if (
    current.status === "completed" ||
    current.status === "failed" ||
    current.status === "cancelled"
  ) {
    return;
  }
  const next = [...existing];
  next[index] = {
    ...current,
    content: `${current.content ?? ""}${delta}`,
    status: "processing",
  };
  queryClient.setQueryData<Message[]>(key, next);
}

function compareCards(a: Card, b: Card): number {
  return (a.created_at ?? "").localeCompare(b.created_at ?? "") || a.id.localeCompare(b.id);
}

export function upsertCard(
  list: Card[],
  incoming: Partial<Card> & { id: string },
  conversationId: string | null,
): Card[] {
  const index = list.findIndex((item) => item.id === incoming.id);
  if (index === -1) {
    // Partial updates cannot create a card: creation needs kind + conversation_id.
    if (!incoming.kind || incoming.conversation_id === undefined) return list;
    const cardConversation = incoming.conversation_id ?? conversationId;
    if (conversationId !== null && cardConversation !== conversationId) return list;
    if (conversationId === null && incoming.conversation_id) return list;
    const created: Card = {
      state: "pending",
      created_at: new Date().toISOString(),
      ...incoming,
      payload: mergeCardPayload(undefined, incoming.payload),
    } as Card;
    return [...list, created].sort(compareCards);
  }
  const previous = list[index];
  const next = [...list];
  next[index] = {
    ...mergeDefined(previous, incoming),
    payload: mergeCardPayload(previous.payload, incoming.payload),
  };
  return next.sort(compareCards);
}

function cardsQueryEntries(queryClient: QueryClient, projectId: string) {
  return queryClient
    .getQueryCache()
    .getAll()
    .filter(
      (query) =>
        query.queryKey[0] === "project" &&
        query.queryKey[1] === projectId &&
        query.queryKey[2] === "cards",
    );
}

/** Upsert a card (partial SSE payload allowed) into every loaded card list that should contain it. */
export function upsertCardInCache(
  queryClient: QueryClient,
  projectId: string,
  incoming: Partial<Card> & { id: string },
): void {
  for (const query of cardsQueryEntries(queryClient, projectId)) {
    const key = query.queryKey as readonly ["project", string, "cards", string | null];
    const conversationId = key[3] ?? null;
    const existing = query.state.data as Card[] | undefined;
    if (!existing) continue;
    const next = upsertCard(existing, incoming, conversationId);
    if (next !== existing) queryClient.setQueryData<Card[]>(query.queryKey, next);
  }
}

export function patchCardInCaches(
  queryClient: QueryClient,
  projectId: string,
  cardId: string,
  patch: Partial<Card>,
): void {
  for (const query of cardsQueryEntries(queryClient, projectId)) {
    const existing = query.state.data as Card[] | undefined;
    if (!existing) continue;
    const index = existing.findIndex((card) => card.id === cardId);
    if (index === -1) continue;
    const next = [...existing];
    next[index] = {
      ...mergeDefined(existing[index], patch),
      payload: mergeCardPayload(existing[index].payload, patch.payload),
    };
    queryClient.setQueryData<Card[]>(query.queryKey, next);
  }
}

function cardStateForRequest(request: Partial<RequestSummary>): Card["state"] | null {
  switch (request.status) {
    case "answered":
      return "answered";
    case "expired":
      return "expired";
    case "cancelled":
      return "cancelled";
    case "pending":
      return "pending";
    default:
      return null;
  }
}

/** Upsert request state into the project's local request map and mirror terminal states onto cards. */
export function upsertRequestInCache(
  queryClient: QueryClient,
  projectId: string,
  incoming: Partial<RequestSummary> & { id: string },
): void {
  const key = qk.requests(projectId);
  const existing = queryClient.getQueryData<Record<string, RequestSummary>>(key) ?? {};
  const previous = existing[incoming.id];
  const next = {
    ...(previous ?? { kind: "approval", status: "pending" }),
    ...incoming,
  } as RequestSummary;
  queryClient.setQueryData<Record<string, RequestSummary>>(key, { ...existing, [incoming.id]: next });

  const cardState = cardStateForRequest(incoming);
  if (!cardState) return;
  for (const query of cardsQueryEntries(queryClient, projectId)) {
    const cards = query.state.data as Card[] | undefined;
    if (!cards) continue;
    let changed = false;
    const updated = cards.map((card) => {
      const matches =
        (incoming.card_id && card.id === incoming.card_id) || card.request_id === incoming.id;
      if (!matches) return card;
      if (cardState === "pending" || card.state === cardState) return card;
      // Preserve the more specific "completed" state if a card update already set it.
      if (card.state === "completed" && cardState === "answered") return card;
      changed = true;
      return { ...card, state: cardState };
    });
    if (changed) queryClient.setQueryData<Card[]>(query.queryKey, updated);
  }
}

export function upsertConversationInCache(
  queryClient: QueryClient,
  projectId: string,
  incoming: Partial<Conversation> & { id: string },
): void {
  const key = qk.conversations(projectId);
  const existing = queryClient.getQueryData<Conversation[]>(key);
  if (!existing) return;
  const index = existing.findIndex((item) => item.id === incoming.id);
  if (index === -1) {
    const created = {
      title: "新会话",
      ...incoming,
    } as Conversation;
    queryClient.setQueryData<Conversation[]>(key, [created, ...existing]);
  } else {
    const next = [...existing];
    next[index] = mergeDefined(existing[index], incoming);
    queryClient.setQueryData<Conversation[]>(key, next);
  }
}

function compareVersions(a: VersionSummary, b: VersionSummary): number {
  return (b.number ?? 0) - (a.number ?? 0) || b.id.localeCompare(a.id);
}

export function upsertVersionInCache(
  queryClient: QueryClient,
  projectId: string,
  incoming: Partial<VersionSummary> & { id: string },
): void {
  const key = qk.versions(projectId);
  const existing = queryClient.getQueryData<VersionSummary[]>(key);
  if (!existing) return;
  const index = existing.findIndex((item) => item.id === incoming.id);
  if (index === -1) {
    const created = {
      number: 0,
      status: "draft",
      ...incoming,
    } as VersionSummary;
    queryClient.setQueryData<VersionSummary[]>(key, [...existing, created].sort(compareVersions));
  } else {
    const next = [...existing];
    next[index] = mergeDefined(existing[index], incoming);
    queryClient.setQueryData<VersionSummary[]>(key, next.sort(compareVersions));
  }
}

export function updateVersionPreviewInCache(
  queryClient: QueryClient,
  projectId: string,
  versionId: string,
  patch: Pick<VersionSummary, "preview_url" | "preview_enabled"> & { preview_slug?: string | null },
): void {
  const key = qk.versions(projectId);
  const existing = queryClient.getQueryData<VersionSummary[]>(key);
  if (existing) {
    const index = existing.findIndex((v) => v.id === versionId);
    if (index !== -1) {
      const next = [...existing];
      next[index] = { ...next[index], ...patch };
      queryClient.setQueryData<VersionSummary[]>(key, next);
    }
  }
  const detailKey = qk.version(versionId);
  const detail = queryClient.getQueryData<VersionSummary>(detailKey);
  if (detail) queryClient.setQueryData(detailKey, { ...detail, ...patch });
}

export function applyPublishStateToCache(
  queryClient: QueryClient,
  projectId: string,
  incoming: Partial<PublishState>,
): void {
  const key = qk.publish(projectId);
  const existing = queryClient.getQueryData<PublishState>(key);
  if (!existing) return;
  queryClient.setQueryData<PublishState>(key, mergeDefined(existing, incoming));
}

export function patchProjectInCache(
  queryClient: QueryClient,
  projectId: string,
  patch: Partial<Project>,
): void {
  const key = qk.projectDetail(projectId);
  const existing = queryClient.getQueryData<Project>(key);
  if (existing) queryClient.setQueryData<Project>(key, mergeDefined(existing, patch));
}

/** Invalidate every project-scoped snapshot (used after resync / gap). */
export async function invalidateProjectSnapshots(
  queryClient: QueryClient,
  projectId: string,
): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: qk.projectAll(projectId) }),
    queryClient.invalidateQueries({ queryKey: qk.project(projectId) }),
    queryClient.invalidateQueries({ queryKey: qk.allConversationMessages }),
    queryClient.invalidateQueries({ queryKey: qk.projects }),
    queryClient.invalidateQueries({ queryKey: qk.home }),
    queryClient.invalidateQueries({ queryKey: ["version"] }),
  ]);
}
