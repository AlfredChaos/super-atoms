import {
  apiFetch,
  deleteJson,
  getJson,
  patchJson,
  postJson,
  putJson,
  type ApiRequestOptions,
} from "@/lib/api";
import type {
  AgentSummary,
  Asset,
  AssetUploadResponse,
  BootstrapResponse,
  Card,
  Conversation,
  CreateProjectBody,
  Decision,
  DispatchResponse,
  EvalDisagreement,
  EvalRun,
  EvalRunDetail,
  EvalSuite,
  EvalSummary,
  Feedback,
  HealthReadyResponse,
  HomeData,
  HomeMessageResponse,
  InboxEvent,
  Issue,
  IssueCreateBody,
  IssueDagResponse,
  IssueDetail,
  IssuePatchBody,
  MemoryFile,
  Message,
  NeedsYouResponse,
  Page,
  Policy,
  PolicyPatch,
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
  Ticket,
  TicketDetail,
  TicketStopResult,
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

function abortableDelay(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) return Promise.reject(new DOMException("aborted", "AbortError"));
  const { promise, resolve, reject } = Promise.withResolvers<void>();
  const onAbort = () => {
    clearTimeout(timer);
    reject(new DOMException("aborted", "AbortError"));
  };
  const timer = setTimeout(() => {
    signal?.removeEventListener("abort", onAbort);
    resolve();
  }, ms);
  signal?.addEventListener("abort", onAbort, { once: true });
  return promise;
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

export function getConversationTeam(conversationId: string): Promise<AgentSummary[]> {
  return getJson<{ items: AgentSummary[] }>(
    `/api/conversations/${encodeURIComponent(conversationId)}/team`,
  ).then((response) => response.items);
}

export function putConversationTeam(
  conversationId: string,
  agentIds: string[],
): Promise<AgentSummary[]> {
  return putJson<{ items: AgentSummary[] }>(
    `/api/conversations/${encodeURIComponent(conversationId)}/team`,
    { agent_ids: agentIds },
  ).then((response) => response.items);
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

/* Assets -------------------------------------------------------------- */

export function uploadAsset(
  projectId: string,
  file: File,
  options: { purpose?: "message" | "canvas"; placeOnCanvas?: boolean } = {},
): Promise<AssetUploadResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("purpose", options.purpose ?? "message");
  form.append("place_on_canvas", String(options.placeOnCanvas ?? false));
  return apiFetch<AssetUploadResponse>(`/api/projects/${encodeURIComponent(projectId)}/assets`, {
    method: "POST",
    body: form,
  });
}

export function getAsset(assetId: string): Promise<Asset> {
  return getJson<Asset>(`/api/assets/${encodeURIComponent(assetId)}`);
}

/**
 * Upload returns 202 with a `pending` asset; wait until the asset job marks it
 * ready (docs/api/06 §3). Polling is bounded and SSE `asset.updated` remains
 * the cross-tab source of truth.
 */
export async function waitForAssetReady(
  assetId: string,
  options: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<Asset> {
  const intervalMs = options.intervalMs ?? 350;
  const timeoutMs = options.timeoutMs ?? 25_000;
  const deadline = Date.now() + timeoutMs;
  let asset = await getAsset(assetId);
  while (asset.status === "pending" || asset.status === "processing") {
    if (options.signal?.aborted) throw new DOMException("aborted", "AbortError");
    if (Date.now() >= deadline) throw new Error("附件处理超时，请重试。");
    await abortableDelay(intervalMs, options.signal);
    asset = await getAsset(assetId);
  }
  if (asset.status !== "ready") throw new Error("附件处理失败，请重试。");
  return asset;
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

/* Console: policy, memory, needs-you, inbox, tickets, decisions ------ */

export function getHealthReady(): Promise<HealthReadyResponse> {
  // `/health/ready` answers 503 with `{status:"not_ready", checks, error}`;
  // both branches are valid health payloads, so bypass the error-envelope path.
  return fetch("/health/ready", {
    credentials: "include",
    headers: { Accept: "application/json" },
  })
    .then(async (response) => {
      const payload = (await response.json().catch(() => null)) as HealthReadyResponse | null;
      if (payload && typeof payload.status === "string") return payload;
      throw new Error(`健康检查返回异常（HTTP ${response.status}）`);
    })
    .catch((cause) => {
      if (cause instanceof Error && cause.message.startsWith("健康检查")) throw cause;
      throw new Error("无法连接健康检查接口，请检查网络后重试");
    });
}

export function getProjectPolicy(projectId: string): Promise<Policy> {
  return getJson<Policy>(`/api/projects/${encodeURIComponent(projectId)}/policy`);
}

export function patchProjectPolicy(projectId: string, body: PolicyPatch): Promise<Policy> {
  return patchJson<Policy>(`/api/projects/${encodeURIComponent(projectId)}/policy`, body);
}

export function getProjectMemory(projectId: string): Promise<{ files: MemoryFile[] }> {
  return getJson<{ files: MemoryFile[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/memory`,
  );
}

export function putProjectMemoryFile(
  projectId: string,
  file: string,
  content: string,
): Promise<MemoryFile> {
  return putJson<MemoryFile>(
    `/api/projects/${encodeURIComponent(projectId)}/memory/${encodeURIComponent(file)}`,
    { content },
  );
}

export function getProjectNeedsYou(projectId: string): Promise<NeedsYouResponse> {
  return getJson<NeedsYouResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/needs-you`,
  );
}

export function getProjectInboxEvents(
  projectId: string,
  params: { source?: string; status?: string; limit?: number; cursor?: string } = {},
): Promise<Page<InboxEvent>> {
  return getJson<Page<InboxEvent>>(
    `/api/projects/${encodeURIComponent(projectId)}/inbox-events${query({
      ...params,
      limit: params.limit ?? 50,
    })}`,
  );
}

export function getProjectTickets(
  projectId: string,
  params: { stage?: string; outcome?: string; issue_id?: string; limit?: number; cursor?: string } = {},
): Promise<Page<Ticket>> {
  return getJson<Page<Ticket>>(
    `/api/projects/${encodeURIComponent(projectId)}/tickets${query({
      ...params,
      limit: params.limit ?? 50,
    })}`,
  );
}

export function getTicket(ticketId: string): Promise<TicketDetail> {
  return getJson<TicketDetail>(`/api/tickets/${encodeURIComponent(ticketId)}`);
}

export function stopTicket(
  ticketId: string,
  body: { cancel_queued?: boolean } = { cancel_queued: true },
): Promise<TicketStopResult> {
  return postJson<TicketStopResult>(`/api/tickets/${encodeURIComponent(ticketId)}/stop`, body);
}

export function retryTicket(ticketId: string): Promise<Ticket> {
  return postJson<Ticket>(`/api/tickets/${encodeURIComponent(ticketId)}/retry`, {});
}

export function getProjectDecisions(
  projectId: string,
  params: { limit?: number; cursor?: string } = {},
): Promise<Page<Decision>> {
  return getJson<Page<Decision>>(
    `/api/projects/${encodeURIComponent(projectId)}/decisions${query({
      ...params,
      limit: params.limit ?? 50,
    })}`,
  );
}

/* Eval 2.0, disagreements, feedback ---------------------------------- */

export function getEvalSuites(): Promise<{ items: EvalSuite[] }> {
  return getJson<{ items: EvalSuite[] }>("/api/eval/suites");
}

export function getEvalRuns(
  params: { suite?: string; status?: string; project_id?: string; limit?: number; cursor?: string } = {},
): Promise<Page<EvalRun>> {
  return getJson<Page<EvalRun>>(
    `/api/eval/runs${query({ ...params, limit: params.limit ?? 50 })}`,
  );
}

export function createEvalRun(body: {
  suite: string;
  project_id?: string | null;
  provider_config_id?: string | null;
  model?: string | null;
  version_id?: string | null;
  sample_ids?: string[] | null;
  mock?: boolean;
}): Promise<{ run: EvalRun }> {
  return postJson<{ run: EvalRun }>("/api/eval/runs", body);
}

export function getEvalRun(runId: string): Promise<EvalRunDetail> {
  return getJson<EvalRunDetail>(`/api/eval/runs/${encodeURIComponent(runId)}`);
}

export function getEvalRunReportMarkdown(runId: string): Promise<string> {
  return apiFetch<string>(
    `/api/eval/runs/${encodeURIComponent(runId)}/report${query({ format: "markdown" })}`,
    { headers: { Accept: "text/markdown" } },
  );
}

export function cancelEvalRun(runId: string): Promise<{ run: EvalRun }> {
  return postJson<{ run: EvalRun }>(
    `/api/eval/runs/${encodeURIComponent(runId)}/cancel`,
    {},
  );
}

export function getEvalSummary(projectId?: string | null): Promise<EvalSummary> {
  return getJson<EvalSummary>(`/api/eval/summary${query({ project_id: projectId })}`);
}

export function getEvalDisagreements(
  params: { status?: string; suite?: string; limit?: number; cursor?: string } = {},
): Promise<Page<EvalDisagreement>> {
  return getJson<Page<EvalDisagreement>>(
    `/api/eval/disagreements${query({ ...params, limit: params.limit ?? 50 })}`,
  );
}

export function resolveEvalDisagreement(
  disagreementId: string,
  body: { resolved_label: string; note?: string | null },
): Promise<EvalDisagreement> {
  return postJson<EvalDisagreement>(
    `/api/eval/disagreements/${encodeURIComponent(disagreementId)}/resolve`,
    body,
  );
}

export function getProjectFeedback(
  projectId: string,
  params: { target_type?: string; target_id?: string; limit?: number; cursor?: string } = {},
): Promise<Page<Feedback>> {
  return getJson<Page<Feedback>>(
    `/api/projects/${encodeURIComponent(projectId)}/feedback${query({
      ...params,
      limit: params.limit ?? 50,
    })}`,
  );
}

export function createProjectFeedback(
  projectId: string,
  body: {
    target_type: string;
    target_id: string;
    verdict: string;
    correction?: Record<string, unknown> | null;
    note?: string | null;
  },
): Promise<Feedback> {
  return postJson<Feedback>(`/api/projects/${encodeURIComponent(projectId)}/feedback`, body);
}

export function createDecisionFeedback(
  projectId: string,
  decisionId: string,
  body: { verdict: string; correction?: Record<string, unknown> | null; note?: string | null },
): Promise<Feedback> {
  return postJson<Feedback>(
    `/api/projects/${encodeURIComponent(projectId)}/decisions/${encodeURIComponent(decisionId)}/feedback`,
    body,
  );
}
