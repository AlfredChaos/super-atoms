import { deleteJson, getJson, patchJson, postJson, type ApiRequestOptions } from "@/lib/api";
import type {
  AgentSummary,
  BootstrapResponse,
  Card,
  Conversation,
  CreateProjectBody,
  DispatchResponse,
  HomeData,
  HomeMessageResponse,
  Issue,
  IssueCreateBody,
  IssueDagResponse,
  IssueDetail,
  IssuePatchBody,
  Message,
  Page,
  PostMessageBody,
  PreviewLinkResponse,
  Project,
  ProjectOverview,
  PublishRequestBody,
  PublishState,
  RequestSummary,
  RespondResponse,
  SessionResponse,
  StopResponse,
  VersionDetail,
  VersionSummary,
} from "@/lib/types";

/**
 * Typed client for the frozen `/api` contract (docs/api/*). Every function
 * delegates to `apiFetch` (credentials: include, JSON, error envelope → ApiError).
 */

function idempotent(key?: string): Pick<ApiRequestOptions, "headers"> | undefined {
  if (!key) return undefined;
  return { headers: { "Idempotency-Key": key.slice(0, 128) } };
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 12)}`;
}

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/* Session ------------------------------------------------------------- */

export function bootstrapSession(): Promise<BootstrapResponse> {
  return postJson<BootstrapResponse>("/api/session/bootstrap", {});
}

export function getSession(): Promise<SessionResponse> {
  return getJson<SessionResponse>("/api/session");
}

/* Home ---------------------------------------------------------------- */

export function getHome(): Promise<HomeData> {
  return getJson<HomeData>("/api/home");
}

export function postHomeMessage(
  body: { content: string; attachment_ids?: string[]; conversation_id?: string | null },
  idempotencyKey?: string,
): Promise<HomeMessageResponse> {
  return postJson<HomeMessageResponse>("/api/home/messages", body, idempotent(idempotencyKey));
}

/* Projects ------------------------------------------------------------ */

export function getProjects(): Promise<Page<Project>> {
  return getJson<Page<Project>>(`/api/projects${query({ limit: 100 })}`);
}

export function createProject(body: CreateProjectBody, idempotencyKey?: string): Promise<Project> {
  return postJson<Project>("/api/projects", body, idempotent(idempotencyKey));
}

export function getProject(projectId: string): Promise<Project> {
  return getJson<Project>(`/api/projects/${encodeURIComponent(projectId)}`);
}

export function patchProject(projectId: string, body: Partial<Project>): Promise<Project> {
  return patchJson<Project>(`/api/projects/${encodeURIComponent(projectId)}`, body);
}

export function getProjectOverview(projectId: string, conversationId?: string | null): Promise<ProjectOverview> {
  return getJson<ProjectOverview>(
    `/api/projects/${encodeURIComponent(projectId)}/overview${query({ conversation_id: conversationId })}`,
  );
}

export function setDefaultProject(projectId: string): Promise<Project> {
  return postJson<Project>(`/api/projects/${encodeURIComponent(projectId)}/set-default`, {});
}

export function getProjectAgents(projectId: string): Promise<AgentSummary[]> {
  return getJson<{ items: AgentSummary[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/agents`,
  ).then((response) => response.items);
}

/* Issues -------------------------------------------------------------- */

export interface IssueListParams {
  status?: string;
  priority?: string;
  assignee_type?: string;
  assignee_agent_id?: string;
  label?: string;
  limit?: number;
  cursor?: string;
}

export function getProjectIssues(
  projectId: string,
  params: IssueListParams = {},
): Promise<Page<Issue>> {
  return getJson<Page<Issue>>(
    `/api/projects/${encodeURIComponent(projectId)}/issues${query({
      ...params,
      view: "board",
      limit: params.limit ?? 200,
    })}`,
  );
}

export function getProjectIssueDag(projectId: string): Promise<IssueDagResponse> {
  return getJson<IssueDagResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/issues${query({ view: "dag", limit: 200 })}`,
  );
}

export function getIssue(issueId: string): Promise<IssueDetail> {
  return getJson<IssueDetail>(`/api/issues/${encodeURIComponent(issueId)}`);
}

export function createIssue(projectId: string, body: IssueCreateBody): Promise<Issue> {
  return postJson<Issue>(`/api/projects/${encodeURIComponent(projectId)}/issues`, body);
}

export function patchIssue(issueId: string, body: IssuePatchBody): Promise<Issue> {
  return patchJson<Issue>(`/api/issues/${encodeURIComponent(issueId)}`, body);
}

export function addIssueDependency(issueId: string, dependsOnIssueId: string): Promise<Issue> {
  return postJson<Issue>(`/api/issues/${encodeURIComponent(issueId)}/dependencies`, {
    depends_on_issue_id: dependsOnIssueId,
  });
}

export function removeIssueDependency(issueId: string, dependsOnIssueId: string): Promise<Issue> {
  return deleteJson<Issue>(
    `/api/issues/${encodeURIComponent(issueId)}/dependencies/${encodeURIComponent(dependsOnIssueId)}`,
  );
}

export function dispatchIssue(
  issueId: string,
  body: { conversation_id?: string | null; instruction?: string } = {},
  idempotencyKey?: string,
): Promise<DispatchResponse> {
  return postJson<DispatchResponse>(
    `/api/issues/${encodeURIComponent(issueId)}/dispatch`,
    body,
    idempotent(idempotencyKey),
  );
}

/* Conversations & messages -------------------------------------------- */

export function getConversations(projectId: string): Promise<Page<Conversation>> {
  return getJson<Page<Conversation>>(
    `/api/projects/${encodeURIComponent(projectId)}/conversations${query({ limit: 100 })}`,
  );
}

export function createConversation(
  projectId: string,
  body: { title?: string; agent_ids?: string[] } = {},
  idempotencyKey?: string,
): Promise<Conversation> {
  return postJson<Conversation>(
    `/api/projects/${encodeURIComponent(projectId)}/conversations`,
    body,
    idempotent(idempotencyKey),
  );
}

export function getConversation(conversationId: string): Promise<Conversation> {
  return getJson<Conversation>(`/api/conversations/${encodeURIComponent(conversationId)}`);
}

export function patchConversation(
  conversationId: string,
  body: { title?: string; current_branch?: string; current_version_id?: string | null },
): Promise<Conversation> {
  return patchJson<Conversation>(`/api/conversations/${encodeURIComponent(conversationId)}`, body);
}

export function getMessages(
  conversationId: string,
  params: { status?: string; cursor?: string; limit?: number } = {},
): Promise<Page<Message>> {
  return getJson<Page<Message>>(
    `/api/conversations/${encodeURIComponent(conversationId)}/messages${query({
      ...params,
      limit: params.limit ?? 200,
    })}`,
  );
}

export function postMessage(
  conversationId: string,
  body: PostMessageBody,
  idempotencyKey?: string,
): Promise<Message> {
  return postJson<Message>(
    `/api/conversations/${encodeURIComponent(conversationId)}/messages`,
    body,
    idempotent(idempotencyKey),
  );
}

export function patchMessage(
  messageId: string,
  body: { content: string; attachment_ids?: string[] },
): Promise<Message> {
  return patchJson<Message>(`/api/messages/${encodeURIComponent(messageId)}`, body);
}

export function deleteMessage(messageId: string): Promise<{ id: string; status: string }> {
  return deleteJson<{ id: string; status: string }>(`/api/messages/${encodeURIComponent(messageId)}`);
}

export function stopConversation(
  conversationId: string,
  body: { cancel_queued?: boolean } = { cancel_queued: true },
): Promise<StopResponse> {
  return postJson<StopResponse>(`/api/conversations/${encodeURIComponent(conversationId)}/stop`, body);
}

/* Cards & requests ---------------------------------------------------- */

export function getCards(
  projectId: string,
  params: { state?: string; kind?: string; conversation_id?: string | null; ticket_id?: string; cursor?: string; limit?: number } = {},
): Promise<Page<Card>> {
  return getJson<Page<Card>>(
    `/api/projects/${encodeURIComponent(projectId)}/cards${query({
      ...params,
      limit: params.limit ?? 200,
    })}`,
  );
}

export function getCard(cardId: string): Promise<Card> {
  return getJson<Card>(`/api/cards/${encodeURIComponent(cardId)}`);
}

export function postCardAction(
  cardId: string,
  body: { action: string; payload?: Record<string, unknown> },
  idempotencyKey?: string,
): Promise<Card> {
  return postJson<Card>(
    `/api/cards/${encodeURIComponent(cardId)}/actions`,
    body,
    idempotent(idempotencyKey),
  );
}

export function getRequest(requestId: string): Promise<RequestSummary> {
  return getJson<RequestSummary>(`/api/requests/${encodeURIComponent(requestId)}`);
}

export function respondRequest(
  requestId: string,
  body: { action: string; value?: unknown },
  idempotencyKey?: string,
): Promise<RespondResponse> {
  return postJson<RespondResponse>(
    `/api/requests/${encodeURIComponent(requestId)}/respond`,
    body,
    idempotent(idempotencyKey),
  );
}

/* Versions, preview, publish ------------------------------------------ */

export function getVersions(
  projectId: string,
  params: { status?: string; branch?: string; cursor?: string; limit?: number } = {},
): Promise<Page<VersionSummary>> {
  return getJson<Page<VersionSummary>>(
    `/api/projects/${encodeURIComponent(projectId)}/versions${query({
      ...params,
      limit: params.limit ?? 200,
    })}`,
  );
}

export function getVersion(versionId: string): Promise<VersionDetail> {
  return getJson<VersionDetail>(`/api/versions/${encodeURIComponent(versionId)}`);
}

export function createPreviewLink(
  projectId: string,
  versionId: string,
  body: { rotate?: boolean } = { rotate: false },
): Promise<PreviewLinkResponse> {
  return postJson<PreviewLinkResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/versions/${encodeURIComponent(versionId)}/preview-link`,
    body,
  );
}

export function deletePreviewLink(
  projectId: string,
  versionId: string,
): Promise<{ version_id: string; preview_enabled: boolean }> {
  return deleteJson(`/api/projects/${encodeURIComponent(projectId)}/versions/${encodeURIComponent(versionId)}/preview-link`);
}

export function getPublishState(projectId: string): Promise<PublishState> {
  return getJson<PublishState>(`/api/projects/${encodeURIComponent(projectId)}/publish`);
}

export function publishProject(
  projectId: string,
  body: PublishRequestBody,
  idempotencyKey?: string,
): Promise<PublishState> {
  return postJson<PublishState>(
    `/api/projects/${encodeURIComponent(projectId)}/publish`,
    body,
    idempotent(idempotencyKey),
  );
}

export function unpublishProject(projectId: string, idempotencyKey?: string): Promise<PublishState> {
  return postJson<PublishState>(
    `/api/projects/${encodeURIComponent(projectId)}/unpublish`,
    {},
    idempotent(idempotencyKey),
  );
}
