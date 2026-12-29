import {
  useMutation,
  useQuery,
  useQueryClient,
  type Query,
  type QueryClient,
} from "@tanstack/react-query";

import {
  compareMessages,
  patchCardInCaches,
  patchProjectInCache,
  updateVersionPreviewInCache,
  upsertCardInCache,
  upsertConversationInCache,
  upsertMessageInCache,
  upsertRequestInCache,
} from "@/lib/cache-updates";
import {
  addIssueDependency,
  createConversation,
  createIssue,
  createPreviewLink,
  createProject,
  deleteMessage,
  dispatchIssue,
  getCards,
  getConversations,
  getHome,
  getIssue,
  getMessages,
  getProject,
  getProjectAgents,
  getProjectIssueDag,
  getProjectIssues,
  getProjectOverview,
  getProjects,
  getPublishState,
  getSession,
  getVersion,
  getVersions,
  newIdempotencyKey,
  patchConversation,
  patchIssue,
  patchMessage,
  patchProject,
  postCardAction,
  postHomeMessage,
  postMessage,
  publishProject,
  putConversationTeam,
  removeIssueDependency,
  respondRequest,
  setDefaultProject,
  stopConversation,
  unpublishProject,
} from "@/lib/contract";
import {
  invalidateIssueQueries,
  patchIssueInCaches,
  restoreIssueCaches,
  snapshotIssueCaches,
  upsertIssueInCaches,
  type IssueCacheSnapshot,
} from "@/lib/issue-cache";
import { qk } from "@/lib/query-keys";
import type {
  AgentSummary,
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
  IssueStatus,
  Message,
  MessageStatus,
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

export { qk };

async function fetchAllMessages(conversationId: string): Promise<Message[]> {
  const seen = new Map<string, Message>();
  let cursor: string | undefined;
  for (let page = 0; page < 5; page += 1) {
    const response = await getMessages(conversationId, { limit: 200, cursor });
    for (const message of response.items) seen.set(message.id, message);
    if (!response.next_cursor) break;
    cursor = response.next_cursor;
  }
  return [...seen.values()].sort(compareMessages);
}

/* ------------------------------------------------------------------ */
/* Queries                                                              */
/* ------------------------------------------------------------------ */

export function useSession() {
  return useQuery<SessionResponse>({
    queryKey: qk.session,
    queryFn: getSession,
    staleTime: Infinity,
    retry: false,
  });
}

export function useHome() {
  return useQuery<HomeData>({
    queryKey: qk.home,
    queryFn: getHome,
  });
}

export function useProjects() {
  return useQuery<Project[]>({
    queryKey: qk.projects,
    queryFn: async () => (await getProjects()).items,
  });
}

export function useProject(projectId: string | undefined) {
  return useQuery<Project>({
    queryKey: qk.projectDetail(projectId ?? ""),
    queryFn: () => getProject(projectId as string),
    enabled: Boolean(projectId),
  });
}

export type RefetchIntervalOption<TData> =
  | number
  | false
  | ((query: Query<TData, Error, TData>) => number | false | undefined);

export function useOverview(
  projectId: string | undefined,
  conversationId?: string | null,
  options?: { refetchInterval?: RefetchIntervalOption<ProjectOverview> },
) {
  return useQuery<ProjectOverview>({
    queryKey: qk.overview(projectId ?? "", conversationId ?? null),
    queryFn: () => getProjectOverview(projectId as string, conversationId),
    enabled: Boolean(projectId),
    refetchInterval: options?.refetchInterval,
  });
}

export function useConversations(projectId: string | undefined) {
  return useQuery<Conversation[]>({
    queryKey: qk.conversations(projectId ?? ""),
    queryFn: async () => (await getConversations(projectId as string)).items,
    enabled: Boolean(projectId),
  });
}

export function useMessages(
  conversationId: string | null | undefined,
  options?: { refetchInterval?: RefetchIntervalOption<Message[]> },
) {
  return useQuery<Message[]>({
    queryKey: qk.messages(conversationId ?? ""),
    queryFn: () => fetchAllMessages(conversationId as string),
    enabled: Boolean(conversationId),
    refetchInterval: options?.refetchInterval,
  });
}

export function useCards(projectId: string | undefined, conversationId?: string | null) {
  return useQuery<Card[]>({
    queryKey: qk.cards(projectId ?? "", conversationId ?? null),
    queryFn: async () =>
      (
        await getCards(projectId as string, {
          conversation_id: conversationId ?? undefined,
          limit: 200,
        })
      ).items,
    enabled: Boolean(projectId),
  });
}

/** Request state map is seeded from SSE `request.*` and respond responses. */
export function useProjectRequests(projectId: string | undefined) {
  return useQuery<Record<string, RequestSummary>>({
    queryKey: qk.requests(projectId ?? ""),
    queryFn: () => ({}),
    initialData: {},
    enabled: Boolean(projectId),
    staleTime: Infinity,
  });
}

export function useVersions(projectId: string | undefined) {
  return useQuery<VersionSummary[]>({
    queryKey: qk.versions(projectId ?? ""),
    queryFn: async () => (await getVersions(projectId as string, { limit: 200 })).items,
    enabled: Boolean(projectId),
  });
}

export function useVersion(versionId: string | null | undefined, enabled = true) {
  return useQuery<VersionDetail>({
    queryKey: qk.version(versionId ?? ""),
    queryFn: () => getVersion(versionId as string),
    enabled: Boolean(versionId) && enabled,
  });
}

export function usePublishState(projectId: string | undefined) {
  return useQuery<PublishState>({
    queryKey: qk.publish(projectId ?? ""),
    queryFn: () => getPublishState(projectId as string),
    enabled: Boolean(projectId),
  });
}

export function useProjectIssues(projectId: string | undefined) {
  return useQuery<Issue[]>({
    queryKey: qk.issueBoard(projectId ?? ""),
    queryFn: async () => (await getProjectIssues(projectId as string)).items,
    enabled: Boolean(projectId),
  });
}

export function useProjectIssueDag(projectId: string | undefined, enabled = true) {
  return useQuery<IssueDagResponse>({
    queryKey: qk.issueDag(projectId ?? ""),
    queryFn: () => getProjectIssueDag(projectId as string),
    enabled: Boolean(projectId) && enabled,
  });
}

export function useIssueDetail(projectId: string | undefined, issueId: string | undefined) {
  return useQuery<IssueDetail>({
    queryKey: qk.issue(projectId ?? "", issueId ?? ""),
    queryFn: () => getIssue(issueId as string),
    enabled: Boolean(projectId && issueId),
  });
}

export function useProjectAgents(projectId: string | undefined) {
  return useQuery<AgentSummary[]>({
    queryKey: qk.agents(projectId ?? ""),
    queryFn: () => getProjectAgents(projectId as string),
    enabled: Boolean(projectId),
  });
}

/* ------------------------------------------------------------------ */
/* Mutations                                                            */
/* ------------------------------------------------------------------ */

export function useSendHomeMessage() {
  const queryClient = useQueryClient();
  return useMutation<
    HomeMessageResponse,
    Error,
    { content: string; attachment_ids?: string[]; conversation_id?: string | null; idempotencyKey?: string }
  >({
    mutationFn: ({ idempotencyKey, ...body }) => postHomeMessage(body, idempotencyKey),
    onSuccess: (response, variables) => {
      upsertMessageInCache(queryClient, response.conversation_id, response.message);
      void queryClient.invalidateQueries({ queryKey: qk.home });
      void queryClient.invalidateQueries({ queryKey: qk.conversations(response.project_id) });
      if (variables.conversation_id) {
        void queryClient.invalidateQueries({ queryKey: qk.conversations(response.project_id) });
      }
    },
  });
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation<Project, Error, CreateProjectBody & { idempotencyKey?: string }>({
    mutationFn: ({ idempotencyKey, ...body }) => createProject(body, idempotencyKey),
    onSuccess: (project) => {
      queryClient.setQueryData<Project[]>(qk.projects, (previous) =>
        previous ? [...previous.filter((item) => item.id !== project.id), project] : previous,
      );
      void queryClient.invalidateQueries({ queryKey: qk.projects });
      void queryClient.invalidateQueries({ queryKey: qk.home });
    },
  });
}

export function useUpdateProject(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Project, Error, Partial<Pick<Project, "description">>>({
    mutationFn: (body) => patchProject(projectId, body),
    onSuccess: (project) => {
      queryClient.setQueryData<Project>(qk.projectDetail(projectId), project);
      queryClient.setQueryData<Project[]>(qk.projects, (previous) =>
        previous
          ? previous.map((item) => (item.id === project.id ? { ...item, ...project } : item))
          : previous,
      );
      void queryClient.invalidateQueries({ queryKey: qk.projects });
    },
  });
}

export function useSetDefaultProject() {
  const queryClient = useQueryClient();
  return useMutation<Project, Error, { projectId: string }>({
    mutationFn: ({ projectId }) => setDefaultProject(projectId),
    onSuccess: (project) => {
      queryClient.setQueryData<Project[]>(qk.projects, (previous) =>
        previous
          ? previous.map((item) =>
              item.id === project.id
                ? { ...item, ...project, is_default: true }
                : { ...item, is_default: false },
            )
          : previous,
      );
      patchProjectInCache(queryClient, project.id, project);
      void queryClient.invalidateQueries({ queryKey: qk.projects });
      void queryClient.invalidateQueries({ queryKey: qk.home });
      void queryClient.invalidateQueries({ queryKey: qk.session });
    },
  });
}

/* Issues -------------------------------------------------------------- */

export function useCreateIssue(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Issue, Error, IssueCreateBody>({
    mutationFn: (body) => createIssue(projectId, body),
    onSuccess: (issue) => {
      upsertIssueInCaches(queryClient, projectId, issue);
      invalidateIssueQueries(queryClient, projectId);
    },
  });
}

export function usePatchIssue(projectId: string, issueId: string) {
  const queryClient = useQueryClient();
  return useMutation<Issue, Error, IssuePatchBody>({
    mutationFn: (body) => patchIssue(issueId, body),
    onSuccess: (issue) => {
      upsertIssueInCaches(queryClient, projectId, issue);
      invalidateIssueQueries(queryClient, projectId);
    },
  });
}

export function useMoveIssueStatus(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    Issue,
    Error,
    { issueId: string; status: IssueStatus },
    IssueCacheSnapshot
  >({
    mutationFn: ({ issueId, status }) => patchIssue(issueId, { status }),
    onMutate: async ({ issueId, status }) => {
      await queryClient.cancelQueries({ queryKey: qk.issues(projectId) });
      await queryClient.cancelQueries({ queryKey: qk.issuePrefix(projectId) });
      const snapshot = snapshotIssueCaches(queryClient, projectId, issueId);
      patchIssueInCaches(queryClient, projectId, issueId, { status });
      return snapshot;
    },
    onError: (_error, variables, snapshot) => {
      if (snapshot) {
        restoreIssueCaches(queryClient, projectId, variables.issueId, snapshot);
      }
    },
    onSuccess: (issue) => {
      upsertIssueInCaches(queryClient, projectId, issue);
    },
    onSettled: (_data, _error, variables) => {
      invalidateIssueQueries(queryClient, projectId, variables.issueId);
    },
  });
}

export function useAddIssueDependency(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Issue, Error, { issueId: string; dependsOnIssueId: string }>({
    mutationFn: ({ issueId, dependsOnIssueId }) => addIssueDependency(issueId, dependsOnIssueId),
    onSuccess: (issue) => {
      upsertIssueInCaches(queryClient, projectId, issue);
      invalidateIssueQueries(queryClient, projectId);
    },
  });
}

export function useRemoveIssueDependency(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Issue, Error, { issueId: string; dependsOnIssueId: string }>({
    mutationFn: ({ issueId, dependsOnIssueId }) => removeIssueDependency(issueId, dependsOnIssueId),
    onSuccess: (issue) => {
      upsertIssueInCaches(queryClient, projectId, issue);
      invalidateIssueQueries(queryClient, projectId);
    },
  });
}

export function useDispatchIssue(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    DispatchResponse,
    Error,
    { issueId: string; instruction?: string; idempotencyKey?: string }
  >({
    mutationFn: ({ issueId, instruction, idempotencyKey }) =>
      dispatchIssue(issueId, instruction ? { instruction } : {}, idempotencyKey),
    onSuccess: (_response, variables) => {
      invalidateIssueQueries(queryClient, projectId, variables.issueId);
    },
  });
}

export function useCreateConversation(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Conversation, Error, { title?: string; agent_ids?: string[]; idempotencyKey?: string }>({
    mutationFn: ({ idempotencyKey, ...body }) => createConversation(projectId, body, idempotencyKey),
    onSuccess: (conversation) => {
      upsertConversationInCache(queryClient, projectId, conversation);
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
    },
  });
}

export function useSendMessage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    Message,
    Error,
    PostMessageBody & { conversationId: string; idempotencyKey?: string }
  >({
    mutationFn: ({ conversationId, idempotencyKey, ...body }) =>
      postMessage(conversationId, body, idempotencyKey),
    onSuccess: (message, variables) => {
      const conversationId = message.conversation_id ?? variables.conversationId;
      if (queryClient.getQueryData<Message[]>(qk.messages(conversationId))) {
        upsertMessageInCache(queryClient, conversationId, message);
      } else {
        queryClient.setQueryData<Message[]>(qk.messages(conversationId), [message]);
        void queryClient.invalidateQueries({ queryKey: qk.messages(conversationId) });
      }
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    },
  });
}

export function useEditMessage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    Message,
    Error,
    { conversationId: string; messageId: string; content: string; attachment_ids?: string[] }
  >({
    mutationFn: ({ messageId, content, attachment_ids }) =>
      patchMessage(messageId, attachment_ids ? { content, attachment_ids } : { content }),
    onSuccess: (message, variables) => {
      upsertMessageInCache(queryClient, message.conversation_id ?? variables.conversationId, message);
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
    },
  });
}

export function useDeleteMessage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<{ id: string; status: string }, Error, { conversationId: string; messageId: string }>({
    mutationFn: ({ messageId }) => deleteMessage(messageId),
    onSuccess: (response, variables) => {
      upsertMessageInCache(queryClient, variables.conversationId, {
        id: response.id,
        status: response.status as MessageStatus,
      });
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
    },
  });
}

export function useStopConversation(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<StopResponse, Error, { conversationId: string; cancel_queued?: boolean }>({
    mutationFn: ({ conversationId, cancel_queued }) =>
      stopConversation(conversationId, { cancel_queued: cancel_queued ?? true }),
    onSuccess: (response, variables) => {
      for (const messageId of response.cancelled_message_ids ?? []) {
        upsertMessageInCache(queryClient, variables.conversationId, {
          id: messageId,
          status: "cancelled",
        });
      }
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      if (response.preserved_draft_version_id) {
        void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
      }
    },
  });
}

export function useCardAction(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<Card, Error, { cardId: string; action: string; payload?: Record<string, unknown> }>({
    mutationFn: ({ cardId, action, payload }) => postCardAction(cardId, { action, payload }),
    onSuccess: (card) => {
      upsertCardInCache(queryClient, projectId, card);
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.needsYouPrefix(projectId) });
    },
  });
}

export function useRespondRequest(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    RespondResponse,
    Error,
    { requestId: string; action: string; value?: unknown; idempotencyKey?: string }
  >({
    mutationFn: ({ requestId, action, value, idempotencyKey }) =>
      respondRequest(requestId, { action, value }, idempotencyKey ?? newIdempotencyKey()),
    onSuccess: (response) => {
      const request = response.request as Partial<RequestSummary> & { id: string };
      upsertRequestInCache(queryClient, projectId, request);
      if (response.card?.id) {
        patchCardInCaches(queryClient, projectId, response.card.id, {
          state: (response.card.state as Card["state"]) ?? "answered",
        });
      }
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.needsYouPrefix(projectId) });
    },
  });
}

export function usePatchConversation(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<
    Conversation,
    Error,
    { conversationId: string; body: { title?: string; current_branch?: string; current_version_id?: string | null } }
  >({
    mutationFn: ({ conversationId, body }) => patchConversation(conversationId, body),
    onSuccess: (conversation) => {
      upsertConversationInCache(queryClient, projectId, conversation);
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    },
  });
}

export function usePutConversationTeam(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<AgentSummary[], Error, { conversationId: string; agentIds: string[] }>({
    mutationFn: ({ conversationId, agentIds }) => putConversationTeam(conversationId, agentIds),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.conversations(projectId) });
      void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
    },
  });
}

export function useCreatePreviewLink(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<PreviewLinkResponse, Error, { versionId: string; rotate?: boolean }>({
    mutationFn: ({ versionId, rotate }) => createPreviewLink(projectId, versionId, { rotate: rotate ?? false }),
    onSuccess: (response, variables) => {
      updateVersionPreviewInCache(queryClient, projectId, variables.versionId, {
        preview_url: response.preview_url,
        preview_enabled: response.preview_enabled,
        preview_slug: response.preview_slug ?? null,
      });
      void queryClient.invalidateQueries({ queryKey: qk.versions(projectId) });
    },
  });
}

function applyPublishResult(queryClient: QueryClient, projectId: string, state: PublishState) {
  queryClient.setQueryData<PublishState>(qk.publish(projectId), state);
  patchProjectInCache(queryClient, projectId, {
    slug: state.slug,
    published_version_id: state.published_version_id,
    published_url: state.published_url,
    published_entry_route: state.published_entry_route ?? null,
    published_at: state.published_at,
    head_version_id: state.head_version_id,
  });
  void queryClient.invalidateQueries({ queryKey: qk.projectDetail(projectId) });
  void queryClient.invalidateQueries({ queryKey: qk.overviewPrefix(projectId) });
  void queryClient.invalidateQueries({ queryKey: qk.projects });
  void queryClient.invalidateQueries({ queryKey: qk.home });
}

export function usePublishProject(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<PublishState, Error, PublishRequestBody & { idempotencyKey?: string }>({
    mutationFn: ({ idempotencyKey, ...body }) => publishProject(projectId, body, idempotencyKey),
    onSuccess: (state) => applyPublishResult(queryClient, projectId, state),
  });
}

export function useUnpublishProject(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation<PublishState, Error, { idempotencyKey?: string } | void>({
    mutationFn: (variables) => unpublishProject(projectId, variables?.idempotencyKey),
    onSuccess: (state) => applyPublishResult(queryClient, projectId, state),
  });
}

/* Re-export types used by callers that only import from queries. */
export type {
  AgentSummary,
  Card,
  Conversation,
  HomeData,
  Issue,
  IssueDagResponse,
  IssueDetail,
  Message,
  Project,
  ProjectOverview,
  PublishState,
  RequestSummary,
  SessionResponse,
  StopResponse,
  VersionDetail,
  VersionSummary,
};
