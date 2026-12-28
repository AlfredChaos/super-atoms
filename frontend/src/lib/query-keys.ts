/** TanStack Query key factory shared by hooks, cache updaters and the SSE bridge. */
export const qk = {
  session: ["session"] as const,
  home: ["home"] as const,
  projects: ["projects"] as const,
  project: (projectId: string) => ["project", projectId] as const,
  projectDetail: (projectId: string) => ["project", projectId, "detail"] as const,
  overview: (projectId: string, conversationId?: string | null) =>
    ["project", projectId, "overview", conversationId ?? null] as const,
  overviewPrefix: (projectId: string) => ["project", projectId, "overview"] as const,
  conversations: (projectId: string) => ["project", projectId, "conversations"] as const,
  cards: (projectId: string, conversationId?: string | null) =>
    ["project", projectId, "cards", conversationId ?? null] as const,
  cardsPrefix: (projectId: string) => ["project", projectId, "cards"] as const,
  requests: (projectId: string) => ["project", projectId, "requests"] as const,
  versions: (projectId: string) => ["project", projectId, "versions"] as const,
  version: (versionId: string) => ["version", versionId] as const,
  publish: (projectId: string) => ["project", projectId, "publish"] as const,
  issues: (projectId: string) => ["project", projectId, "issues"] as const,
  issueBoard: (projectId: string) => ["project", projectId, "issues", "board"] as const,
  issueDag: (projectId: string) => ["project", projectId, "issues", "dag"] as const,
  issue: (projectId: string, issueId: string) =>
    ["project", projectId, "issue", issueId] as const,
  issuePrefix: (projectId: string) => ["project", projectId, "issue"] as const,
  agents: (projectId: string) => ["project", projectId, "agents"] as const,
  messages: (conversationId: string) => ["conversation", conversationId, "messages"] as const,
  messagesPrefix: () => ["conversation"] as const,
  allConversationMessages: ["conversation"] as const,
  projectAll: (projectId: string) => ["project", projectId] as const,
} as const;
