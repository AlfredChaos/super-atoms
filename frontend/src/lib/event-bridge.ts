import type { QueryClient } from "@tanstack/react-query";

import {
  appendMessageDeltaInCache,
  applyPublishStateToCache,
  invalidateProjectSnapshots,
  patchProjectInCache,
  updateVersionPreviewInCache,
  upsertCardInCache,
  upsertConversationInCache,
  upsertMessageInCache,
  upsertRequestInCache,
  upsertVersionInCache,
} from "@/lib/cache-updates";
import { invalidateIssueQueries, patchIssueInCaches } from "@/lib/issue-cache";
import { qk } from "@/lib/query-keys";
import type { ProjectEventEnvelope } from "@/lib/sse";
import type {
  Card,
  Conversation,
  Issue,
  Message,
  PreviewLinkResponse,
  Project,
  PublishState,
  RequestSummary,
  VersionBuild,
  VersionDetail,
  VersionSummary,
} from "@/lib/types";

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

/**
 * Map one SSE project event (docs/api/10-events-sse.md §3) to TanStack Query
 * cache updates / invalidations. Events are projections, not commands: writes
 * always go through REST; this only reflects server-confirmed state.
 */
export function applyProjectEventToCache(
  queryClient: QueryClient,
  event: ProjectEventEnvelope,
): void {
  const projectId = event.project_id;
  const data = asRecord(event.data);

  switch (event.type) {
    case "message.created":
    case "message.updated": {
      const rawMessage = data.message as
        | (Partial<Message> & { id?: string; text?: string })
        | undefined;
      if (!rawMessage?.id) return;
      const conversationId = rawMessage.conversation_id ?? event.conversation_id;
      if (!conversationId) return;
      const content =
        typeof rawMessage.content === "string"
          ? rawMessage.content
          : typeof rawMessage.text === "string"
            ? rawMessage.text
            : undefined;
      const existingList = queryClient.getQueryData<Message[]>(qk.messages(conversationId));
      const existing = existingList?.find((item) => item.id === rawMessage.id);
      const rest: Partial<Message> & { id: string; text?: string } = {
        ...rawMessage,
        id: rawMessage.id,
      };
      delete rest.text;
      const normalized: Partial<Message> & { id: string } = {
        ...rest,
        conversation_id: conversationId,
        ...(content !== undefined ? { content } : {}),
      };
      if (!existing) {
        normalized.role ??= "bot";
        normalized.status ??= event.type === "message.created" ? "processing" : "completed";
        normalized.content ??= "";
        normalized.created_at ??= event.created_at;
      }
      upsertMessageInCache(queryClient, conversationId, normalized);
      return;
    }
    case "message.delta": {
      const messageId = typeof data.message_id === "string" ? data.message_id : null;
      const delta = typeof data.delta === "string" ? data.delta : "";
      const conversationId =
        (typeof data.conversation_id === "string" ? data.conversation_id : null) ??
        event.conversation_id;
      if (!messageId || !delta || !conversationId) return;
      appendMessageDeltaInCache(queryClient, conversationId, messageId, delta, event.created_at);
      return;
    }
    case "card.created":
    case "card.updated": {
      const card = data.card as (Partial<Card> & { id?: string }) | undefined;
      if (card?.id) {
        upsertCardInCache(queryClient, projectId, {
          ...card,
          id: card.id,
          conversation_id: card.conversation_id ?? event.conversation_id ?? undefined,
        });
      }
      void queryClient.invalidateQueries({ queryKey: qk.needsYouPrefix(projectId) });
      return;
    }
    case "request.created":
    case "request.updated": {
      const request = data.request as (Partial<RequestSummary> & { id?: string }) | undefined;
      if (!request?.id) return;
      upsertRequestInCache(queryClient, projectId, { ...request, id: request.id });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.needsYouPrefix(projectId) });
      return;
    }
    case "conversation.created":
    case "conversation.updated": {
      const conversation = data.conversation as (Partial<Conversation> & { id?: string }) | undefined;
      if (conversation?.id) upsertConversationInCache(queryClient, projectId, { ...conversation, id: conversation.id });
      if (event.type === "conversation.created") {
        void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      }
      return;
    }
    case "conversation.team.updated": {
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      return;
    }
    case "version.created":
    case "version.updated":
    case "version.restored": {
      const version = data.version as (Partial<VersionSummary> & { id?: string }) | undefined;
      if (version?.id) {
        upsertVersionInCache(queryClient, projectId, { ...version, id: version.id });
        const detail = queryClient.getQueryData<VersionDetail>(qk.version(version.id));
        if (detail) {
          queryClient.setQueryData<VersionDetail>(qk.version(version.id), { ...detail, ...version });
        }
      }
      void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      return;
    }
    case "preview.updated": {
      const versionId = typeof data.version_id === "string" ? data.version_id : null;
      if (versionId) {
        const link = data as unknown as Partial<PreviewLinkResponse>;
        updateVersionPreviewInCache(queryClient, projectId, versionId, {
          preview_url: link.preview_url ?? null,
          preview_enabled: link.preview_enabled ?? false,
          preview_slug: link.preview_slug ?? null,
        });
        void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      } else {
        void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      }
      return;
    }
    case "asset.created":
    case "asset.updated":
    case "asset_job.created":
    case "asset_job.updated": {
      void queryClient.invalidateQueries({ queryKey: qk.assets(projectId) });
      return;
    }
    case "build.updated": {
      const versionId = typeof data.version_id === "string" ? data.version_id : null;
      if (versionId) {
        const detail = queryClient.getQueryData<VersionDetail>(qk.version(versionId));
        if (detail) {
          const rawError = data.error;
          const buildError: VersionBuild["error"] =
            typeof rawError === "string" ||
            (typeof rawError === "object" && rawError !== null)
              ? (rawError as VersionBuild["error"])
              : null;
          queryClient.setQueryData<VersionDetail>(qk.version(versionId), {
            ...detail,
            build: {
              id: typeof data.build_id === "string" ? data.build_id : detail.build?.id,
              status: typeof data.status === "string" ? data.status : detail.build?.status,
              error: buildError,
            },
          });
        }
      }
      void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      return;
    }
    case "publish.updated": {
      // The payload mirrors the publish state; merge it immediately, then let
      // active publish/project/overview queries refetch the authoritative copy.
      const patch: Partial<PublishState> = {
        project_id: projectId,
        slug: typeof data.slug === "string" ? data.slug : undefined,
        published_version_id:
          data.published_version_id === null || typeof data.published_version_id === "string"
            ? data.published_version_id
            : undefined,
        published_url:
          data.published_url === null || typeof data.published_url === "string"
            ? data.published_url
            : undefined,
        published_entry_route:
          typeof data.published_entry_route === "string" ? data.published_entry_route : undefined,
        published_at:
          data.published_at === null || typeof data.published_at === "string"
            ? data.published_at
            : undefined,
      };
      applyPublishStateToCache(queryClient, projectId, patch);
      patchProjectInCache(queryClient, projectId, {
        slug: patch.slug,
        published_version_id: patch.published_version_id,
        published_url: patch.published_url,
        published_at: patch.published_at,
      });
      void queryClient.invalidateQueries({ queryKey: qk.publish(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.projectDetail(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.projects });
      return;
    }
    case "issue.created":
    case "issue.updated": {
      const issue = data.issue as (Partial<Issue> & { id?: string }) | undefined;
      if (issue?.id) patchIssueInCaches(queryClient, projectId, issue.id, issue);
      invalidateIssueQueries(queryClient, projectId, issue?.id);
      return;
    }
    case "issue.dependencies.updated": {
      const issueId =
        typeof data.issue_id === "string" ? data.issue_id : event.issue_id ?? undefined;
      if (issueId) {
        const patch: Partial<Issue> = {};
        if (Array.isArray(data.depends_on)) patch.depends_on = data.depends_on as string[];
        if (Array.isArray(data.dependents)) patch.dependents = data.dependents as string[];
        if (Array.isArray(data.blocked_by)) patch.blocked_by = data.blocked_by as string[];
        if (typeof data.blocked === "boolean") patch.blocked = data.blocked;
        patchIssueInCaches(queryClient, projectId, issueId, patch);
      }
      invalidateIssueQueries(queryClient, projectId);
      return;
    }
    case "issue.dispatched": {
      const issueId =
        typeof data.issue_id === "string" ? data.issue_id : event.issue_id ?? undefined;
      invalidateIssueQueries(queryClient, projectId, issueId);
      return;
    }
    case "ticket.created":
    case "ticket.updated": {
      const ticket = data.ticket as Record<string, unknown> | undefined;
      const ticketId = typeof ticket?.id === "string" ? ticket.id : event.ticket_id;
      if (ticketId) {
        void queryClient.invalidateQueries({ queryKey: qk.ticket(ticketId) });
      }
      const issueId =
        (typeof event.issue_id === "string" && event.issue_id) ||
        (typeof ticket?.issue_id === "string" ? ticket.issue_id : undefined);
      if (issueId) invalidateIssueQueries(queryClient, projectId, issueId);
      void queryClient.invalidateQueries({ queryKey: qk.ticketsPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      return;
    }
    case "project.updated": {
      const patch: Partial<Project> = {};
      if (typeof data.name === "string") patch.name = data.name;
      if (typeof data.description === "string") patch.description = data.description;
      if (typeof data.status === "string") patch.status = data.status as Project["status"];
      if (typeof data.priority === "string") patch.priority = data.priority as Project["priority"];
      if (data.slug === null || typeof data.slug === "string") patch.slug = data.slug;
      if (data.head_version_id === null || typeof data.head_version_id === "string") {
        patch.head_version_id = data.head_version_id;
      }
      if (data.published_version_id === null || typeof data.published_version_id === "string") {
        patch.published_version_id = data.published_version_id;
      }
      patchProjectInCache(queryClient, projectId, patch);
      if (data.memory_file) {
        void queryClient.invalidateQueries({ queryKey: qk.memoryPrefix(projectId) });
      }
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.projects });
      void queryClient.invalidateQueries({ queryKey: qk.home });
      return;
    }
    case "inbox.created":
      void queryClient.invalidateQueries({ queryKey: qk.inboxPrefix(projectId) });
      return;
    case "decision.created":
      void queryClient.invalidateQueries({ queryKey: qk.decisions(projectId) });
      return;
    case "eval.updated": {
      const run = data.eval_run as { id?: string } | undefined;
      if (typeof run?.id === "string") {
        void queryClient.invalidateQueries({ queryKey: qk.evalRun(run.id) });
      }
      void queryClient.invalidateQueries({ queryKey: qk.evalRunsPrefix() });
      void queryClient.invalidateQueries({ queryKey: qk.evalSummaryAll() });
      return;
    }
    case "feedback.created":
      void queryClient.invalidateQueries({ queryKey: qk.feedbackPrefix(projectId) });
      return;
    default:
      return;
  }
}

/** Resync helper shared by the SSE hook and gap recovery. */
export async function resyncProjectSnapshots(
  queryClient: QueryClient,
  projectId: string,
): Promise<void> {
  await invalidateProjectSnapshots(queryClient, projectId);
}
