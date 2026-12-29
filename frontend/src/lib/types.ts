/**
 * Frozen API domain types (docs/api/01, 02, 03, 05, 09, 10, 12).
 * Pure types only — keep runtime code out so this module stays entry-safe.
 */

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface ErrorBody {
  code: string;
  message: string;
  details?: unknown;
}

/* ------------------------------------------------------------------ */
/* Session / Home (docs/api/01-auth-session.md)                        */
/* ------------------------------------------------------------------ */

export interface SessionProject {
  id: string;
  key: string;
  name: string;
  is_default: boolean;
  default_branch?: string;
  status?: string;
  priority?: string;
}

export interface SessionFeatures {
  demo_tools: boolean;
  aigc: string;
  custom_agents: boolean;
  /** Shared demo identity (all visitors see the same public demo content). */
  demo_shared_owner?: boolean;
}

export interface SessionLimits {
  message_chars: number;
  conversation_queue: number;
  message_attachments: number;
  quota_enforcement: string;
}

export interface BootstrapResponse {
  owner_created: boolean;
  authenticated: boolean;
  default_project: SessionProject;
  projects: SessionProject[];
  system_provider_ok: boolean;
  features: SessionFeatures;
  limits: SessionLimits;
}

export interface SessionResponse {
  authenticated: boolean;
  default_project_id: string;
  project_count: number;
  system_provider_ok: boolean;
  features: SessionFeatures;
  limits: SessionLimits;
  /** Optional model capability summary (defaults to text-only when absent). */
  model_capabilities?: { vision?: boolean };
}

export interface HomeSuggestion {
  id: string;
  title?: string;
  prompt: string;
}

export interface IssueProgress {
  total: number;
  done: number;
  todo?: number;
  in_progress?: number;
  in_review?: number;
}

export interface HomeProject extends SessionProject {
  issue_progress?: IssueProgress;
}

export interface HomeConversationSummary {
  id: string;
  project_id?: string;
  title?: string;
  last_message_at?: string | null;
}

export interface HomeData {
  default_project?: SessionProject | null;
  projects?: HomeProject[];
  needs_you_count?: number;
  recent_conversations?: HomeConversationSummary[];
  suggestions?: HomeSuggestion[];
}

/* ------------------------------------------------------------------ */
/* Projects / Overview (docs/api/02-projects-issues.md)                */
/* ------------------------------------------------------------------ */

export type ProjectStatus = "in_progress" | "awaiting_confirm" | "completed" | "draft";
export type ProjectPriority = "P0" | "P1" | "P2" | "P3";

export interface Project {
  id: string;
  key: string;
  name: string;
  description?: string;
  status: ProjectStatus;
  priority: ProjectPriority;
  tags?: string[];
  is_default: boolean;
  /** Optional owner display values from API payloads; UI falls back to 匿名 Owner. */
  owner_name?: string | null;
  owner?: string | null;
  default_branch?: string;
  slug?: string | null;
  head_version_id?: string | null;
  published_version_id?: string | null;
  published_entry_route?: string | null;
  published_at?: string | null;
  published_url?: string | null;
  issue_progress?: IssueProgress & { todo?: number; in_progress?: number; in_review?: number };
  created_at?: string;
  updated_at?: string;
  last_activity_at?: string;
}

export interface CreateProjectBody {
  name?: string;
  description?: string;
  priority?: ProjectPriority;
  tags?: string[];
}

export interface OverviewTeamMember {
  id: string;
  key: string;
  name: string;
  role?: string;
  avatar?: string;
  status?: string;
  schedulable?: boolean;
}

export interface OverviewHeadVersion {
  id: string;
  number?: number;
  status?: string;
  branch?: string | null;
  summary?: string | null;
  eval_score?: string | null;
}

export interface OverviewPublished {
  version_id?: string | null;
  url?: string | null;
  published_at?: string | null;
}

export interface OverviewCurrent {
  branch?: string | null;
  version_id?: string | null;
  conversation_id?: string | null;
}

export interface VersionTreeNode {
  id: string;
  number: number;
  status?: string;
  branch?: string;
  parent_version_id?: string | null;
  summary?: string;
  created_at?: string;
}

export interface NeedsYouItem {
  request_id: string;
  card_id?: string;
  kind?: string;
  title?: string;
  conversation_id?: string;
  ticket_id?: string;
  issue_id?: string;
  created_at?: string;
}

export interface RecentActivityItem {
  seq?: number;
  type?: string;
  created_at?: string;
  summary?: string;
}

/** Snapshot row returned by GET /overview?conversation_id=... (W4-1 `run_steps`). */
export interface OverviewRunStep {
  ticket_id?: string | null;
  assignment_id?: string | null;
  agent_key: string;
  run_id?: string | null;
  round_index?: number | null;
  step_index: number;
  title: string;
  status: string;
  detail?: string | null;
  created_at?: string | null;
}

export interface ProjectOverview {
  project: {
    id: string;
    name: string;
    status?: ProjectStatus;
    priority?: ProjectPriority;
    slug?: string | null;
  };
  head_version?: OverviewHeadVersion | null;
  published?: OverviewPublished;
  current?: OverviewCurrent;
  team?: OverviewTeamMember[];
  version_tree?: {
    nodes: VersionTreeNode[];
    edges: Array<{ from: string; to: string; edge_type?: string }>;
  };
  needs_you?: NeedsYouItem[];
  recent_activity?: RecentActivityItem[];
  run_steps?: OverviewRunStep[];
}

/* ------------------------------------------------------------------ */
/* Conversations, messages, cards, requests (docs/api/03)             */
/* ------------------------------------------------------------------ */

export interface ConversationTeamMember {
  agent_id?: string;
  key?: string;
  name?: string;
  role?: string;
  avatar?: string;
  schedulable?: boolean;
}

export interface Conversation {
  id: string;
  project_id?: string;
  title: string;
  thread_key?: string;
  status?: "active" | "archived";
  current_branch?: string | null;
  current_version_id?: string | null;
  team?: ConversationTeamMember[];
  queued_count?: number;
  last_message_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export type MessageRole = "user" | "bot" | "system";
export type MessageStatus = "queued" | "processing" | "completed" | "failed" | "cancelled";

export interface MessageAttachment {
  asset_id: string;
  position?: number;
  kind?: string;
  mime?: string;
  filename?: string;
  width?: number;
  height?: number;
  thumbnail_url?: string;
  content_url?: string;
}

export interface MessageError {
  code: string;
  message: string;
}

export interface Message {
  id: string;
  project_id?: string;
  conversation_id: string;
  role: MessageRole;
  agent_key?: string | null;
  status: MessageStatus;
  queue_order?: number | null;
  reply_to_message_id?: string | null;
  content: string;
  attachments?: MessageAttachment[];
  card_id?: string | null;
  error?: MessageError | null;
  created_at: string;
  updated_at?: string;
}

export type CardKind =
  | "approval"
  | "question"
  | "preview"
  | "eval_report"
  | "connector_auth"
  | "tool_result"
  | "schedule_created"
  | "system_problem"
  | "suggestion_chips"
  | "decision";

export type CardState =
  | "pending"
  | "answered"
  | "completed"
  | "dismissed"
  | "expired"
  | "cancelled";

export interface Card {
  id: string;
  project_id?: string;
  conversation_id?: string | null;
  ticket_id?: string | null;
  request_id?: string | null;
  kind: CardKind | string;
  state: CardState;
  payload: Record<string, unknown>;
  created_at: string;
  completed_at?: string | null;
}

export interface ApprovalAction {
  id: string;
  label?: string;
  style?: string;
}

export interface ApprovalPayload {
  title?: string;
  blast_radius?: string;
  actions?: ApprovalAction[];
  evidence?: string[];
}

export interface QuestionOption {
  value?: string;
  id?: string;
  label?: string;
}

export interface QuestionItem {
  id?: string;
  text?: string;
  question?: string;
  label?: string;
  title?: string;
  type?: string;
  options?: Array<string | QuestionOption>;
  required?: boolean;
  multiple?: boolean;
}

export interface QuestionPayload {
  title?: string;
  questions?: QuestionItem[];
}

export interface ConnectorAuthPayload {
  toolkit?: string;
  display_name?: string;
  connect_url?: string;
  status?: string;
  /** Optional expiry for the pending authorization request. */
  expires_at?: string;
}

/* ------------------------------------------------------------------ */
/* Assets (docs/api/06-canvas-assets.md §2–3)                          */
/* ------------------------------------------------------------------ */

export type AssetKind = "image" | "video" | "audio" | "text" | "other";
export type AssetStatus = "pending" | "processing" | "ready" | "failed" | "archived";

export interface Asset {
  id: string;
  project_id?: string;
  kind: AssetKind | string;
  source?: string;
  status: AssetStatus | string;
  original_filename?: string;
  mime?: string;
  bytes?: number;
  width?: number | null;
  height?: number | null;
  meta?: Record<string, unknown> & { text?: string; is_mock?: boolean };
  content_url?: string;
  thumbnail_url?: string | null;
  archived_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface AssetUploadResponse {
  asset: Asset;
  job_id?: string;
}

export interface PreviewPayload {
  version_id?: string;
  preview_url?: string | null;
  summary?: string;
  eval_score?: string | null;
  number?: number;
  version_number?: number;
  status?: string;
}

export interface EvalCheck {
  item?: string;
  name?: string;
  label?: string;
  result?: string;
  status?: string;
  verdict?: string;
  evidence?: string | string[];
  reason?: string;
  detail?: string;
}

export interface EvalReportPayload {
  version_id?: string;
  verdict?: string;
  checks?: EvalCheck[];
  evidence?: Array<string | { label?: string; text?: string; detail?: string }>;
  hard_checks?: Record<string, number | string>;
}

export interface SystemProblemPayload {
  title?: string;
  detail?: string;
  retryable?: boolean;
  retry_target?: string;
}

export interface SuggestionChip {
  label?: string;
  prompt?: string;
  action?: string;
}

export interface SuggestionChipsPayload {
  suggestions?: Array<string | SuggestionChip>;
}

export interface DecisionPayload {
  decision_id?: string;
  outcome?: string;
  reason?: string;
  matched_rule?: string;
  evidence?: string | string[];
  suggestions?: Array<string | SuggestionChip>;
}

export interface ToolResultPayload {
  tool?: string;
  ok?: boolean;
  summary?: string;
  detail?: string;
  error?: string | { code?: string; message?: string };
  duration_ms?: number;
}

export interface ScheduleCreatedPayload {
  schedule_id?: string;
  title?: string;
  next_run_at?: string;
  enabled?: boolean;
}

export interface RunStepPayload {
  ticket_id?: string | null;
  assignment_id?: string | null;
  agent_key?: string;
  step_index?: number;
  title?: string;
  status?: string;
  detail?: string | null;
}

export type RequestKind = "approval" | "question" | "oauth";
export type RequestStatus = "pending" | "answered" | "expired" | "cancelled";

export interface RequestSummary {
  id: string;
  project_id?: string;
  ticket_id?: string | null;
  card_id?: string | null;
  conversation_id?: string | null;
  kind: RequestKind | string;
  status: RequestStatus | string;
  payload?: Record<string, unknown>;
  created_at?: string;
  answered_at?: string | null;
  expires_at?: string | null;
}

export interface RespondResponse {
  request: { id: string; status: RequestStatus | string; answered_at?: string | null };
  card?: { id: string; state?: CardState | string } | null;
  accepted: boolean;
  idempotent?: boolean;
}

export interface StopResponse {
  stopped: boolean;
  ticket_id: string | null;
  cancelled_message_ids: string[];
  preserved_draft_version_id?: string | null;
}

/* ------------------------------------------------------------------ */
/* Versions, preview, publish (docs/api/05)                            */
/* ------------------------------------------------------------------ */

export type VersionStatus = "draft" | "building" | "verified" | "failed";

export interface VersionPage {
  path: string;
  title?: string;
}

export interface VersionSummary {
  id: string;
  project_id?: string;
  number: number;
  status: VersionStatus;
  branch?: string | null;
  parent_version_id?: string | null;
  restored_from_version_id?: string | null;
  source_type?: string;
  source_id?: string | null;
  ticket_id?: string | null;
  summary?: string | null;
  entry_file?: string;
  pages?: VersionPage[];
  eval_score?: string | null;
  preview_url?: string | null;
  preview_enabled?: boolean;
  preview_slug?: string | null;
  created_at?: string;
  verified_at?: string | null;
}

export interface EvalDetail {
  verdict?: string;
  hard_checks?: Record<string, number | string>;
  checks?: EvalCheck[];
}

export interface VersionBuildError {
  code?: string;
  message?: string;
  details?: unknown;
}

export interface VersionBuild {
  id?: string;
  status?: string;
  duration_ms?: number;
  error?: string | VersionBuildError | null;
}

export interface VersionDetail extends VersionSummary {
  file_count?: number;
  total_bytes?: number;
  build?: VersionBuild | null;
  eval_detail?: EvalDetail | null;
  restored_from?: unknown;
}

export interface PreviewLinkResponse {
  version_id: string;
  preview_slug?: string;
  preview_url: string;
  preview_enabled: boolean;
}

export interface PublishState {
  project_id: string;
  slug: string | null;
  published_version_id: string | null;
  published_url: string | null;
  published_entry_route?: string | null;
  published_at: string | null;
  head_version_id?: string | null;
  latest_verified_version_id?: string | null;
  update_available?: boolean;
}

export interface PublishRequestBody {
  version_id?: string;
  entry_route?: string;
  slug?: string;
}

export interface HomeMessageResponse {
  project_id: string;
  conversation_id: string;
  message: Message;
}

export interface PostMessageBody {
  content: string;
  attachment_ids?: string[];
}

/* ------------------------------------------------------------------ */
/* Agents & tool grants (docs/api/04-agents-skills.md)                 */
/* ------------------------------------------------------------------ */

export interface AgentSkillSummary {
  owner_skill_id: string;
  slug: string;
  name: string;
}

export interface AgentModelConfig {
  provider_config_id: string | null;
  model: string | null;
  params: Record<string, unknown>;
}

export interface EffectiveModel {
  provider_id: string;
  adapter: string;
  model: string;
  source: "agent_config" | "owner_default" | "system_default" | string;
}

export type ToolGrantKind = "connector" | "media";
export type WritePolicy = "approval" | "deny";

export interface ToolGrant {
  id?: string;
  agent_definition_id?: string;
  kind: ToolGrantKind;
  connector_account_id?: string | null;
  provider_config_id?: string | null;
  toolkit: string;
  tools: string[];
  write_policy: WritePolicy;
  enabled: boolean;
}

/* ------------------------------------------------------------------ */
/* Issues & project agents (docs/api/02 §4, 04 §2)                     */
/* ------------------------------------------------------------------ */

export type IssueStatus = "todo" | "in_progress" | "in_review" | "done";
export type IssuePriority = "low" | "medium" | "high";
export type IssueAssigneeType = "agent" | "owner" | "none";

export interface IssueChecklistItem {
  id: string;
  text: string;
  done: boolean;
}

export interface IssueChecklistInput {
  id?: string;
  text: string;
  done?: boolean;
}

export interface Issue {
  id: string;
  project_id: string;
  number: number;
  key: string;
  title: string;
  description: string;
  status: IssueStatus;
  priority: IssuePriority;
  assignee_type: IssueAssigneeType;
  assignee_agent_id?: string | null;
  assignee_agent_key?: string | null;
  labels: string[];
  estimate?: number | null;
  branch?: string | null;
  acceptance_checklist: IssueChecklistInput[];
  source_ticket_id?: string | null;
  depends_on: string[];
  dependents: string[];
  blocked: boolean;
  blocked_by: string[];
  active_ticket_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  completed_at?: string | null;
}

export interface IssueTicketSummary {
  id: string;
  stage: string;
  outcome?: string | null;
  source_type: string;
  created_at?: string | null;
}

export interface IssueDependencySummary {
  id: string;
  key: string;
  title: string;
  status: IssueStatus;
}

export interface IssueDetail extends Issue {
  tickets: IssueTicketSummary[];
  dependencies: IssueDependencySummary[];
}

export interface IssueDagEdge {
  issue_id: string;
  depends_on_issue_id: string;
}

export interface IssueDagResponse {
  items: Issue[];
  layers: string[][];
  edges: IssueDagEdge[];
  next_cursor: string | null;
}

export interface IssueCreateBody {
  title: string;
  description?: string;
  priority?: IssuePriority;
  assignee_type?: IssueAssigneeType;
  assignee_agent_id?: string | null;
  labels?: string[];
  estimate?: number | null;
  branch?: string | null;
  acceptance_checklist?: IssueChecklistInput[];
  depends_on?: string[];
}

export interface IssuePatchBody {
  title?: string;
  description?: string;
  priority?: IssuePriority;
  status?: IssueStatus;
  assignee_type?: IssueAssigneeType;
  assignee_agent_id?: string | null;
  labels?: string[];
  estimate?: number | null;
  branch?: string | null;
  acceptance_checklist?: IssueChecklistInput[];
}

export interface DispatchResponse {
  event_id: string;
  issue_id: string;
  queued: boolean;
}

export interface AgentSummary {
  id: string;
  project_id?: string | null;
  key: string;
  name: string;
  role?: string;
  description?: string;
  avatar?: string;
}

export interface AgentConfigSummary {
  id: string;
  project_id?: string | null;
  key: string;
  name: string;
  role: string;
  description: string;
  avatar: string;
  instructions: string;
  soul?: string;
  model_config: AgentModelConfig;
  effective_model: EffectiveModel | null;
  tools_whitelist: string[];
  revision: number;
  skills: AgentSkillSummary[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface Agent extends AgentConfigSummary {
  tool_grants: ToolGrant[];
}

export interface AgentListResponse {
  items: AgentConfigSummary[];
}

export interface AgentPatchBody {
  instructions?: string;
  soul?: string;
  model_config?: AgentModelConfig;
}

export interface AgentSkillsPutResponse {
  items: AgentSkillSummary[];
  revision: number;
}

export interface ToolGrantsPutResponse {
  items: ToolGrant[];
  revision: number;
}

/* ------------------------------------------------------------------ */
/* Providers (docs/api/07-providers-connectors-automations.md)         */
/* ------------------------------------------------------------------ */

export interface ProviderConfig {
  id: string;
  kind: "llm" | "media" | string;
  scope: "system" | "owner" | string;
  is_default: boolean;
  adapter: string;
  label: string;
  base_url?: string | null;
  api_key_ref?: string | null;
  default_model: string;
  params: Record<string, unknown>;
  capabilities: Record<string, unknown>;
  enabled: boolean;
  read_only: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ProviderListResponse {
  kind: string;
  items: ProviderConfig[];
  system_default_provider_id: string | null;
  owner_default_provider_id: string | null;
}

/* ------------------------------------------------------------------ */
/* Skills catalog & owner library (docs/api/04-agents-skills.md §4)    */
/* ------------------------------------------------------------------ */

export interface SkillCatalogItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  category: string;
  icon?: string | null;
  source_type: "official" | "community" | "builtin" | string;
  repo_url?: string | null;
  path: string;
  ref?: string | null;
  license?: string | null;
  verified?: boolean;
  installed: boolean;
  installed_skill_id?: string | null;
}

export interface SkillFileMeta {
  path: string;
  bytes: number;
  sha256: string;
}

export interface SkillCatalogDetail extends SkillCatalogItem {
  files_preview: SkillFileMeta[];
}

export interface SkillCatalogListResponse {
  items: SkillCatalogItem[];
  next_cursor: string | null;
}

export interface OwnerSkillSource {
  type?: string;
  repo_url?: string | null;
  path?: string | null;
  ref?: string | null;
  commit?: string | null;
}

export interface OwnerSkill {
  id: string;
  catalog_id?: string | null;
  slug: string;
  name: string;
  description: string;
  source_type?: string | null;
  source: OwnerSkillSource;
  content_sha256?: string | null;
  license?: string | null;
  file_count: number;
  total_bytes: number;
  files: Array<SkillFileMeta & { content?: string }>;
  installed_at?: string | null;
  updated_at?: string | null;
}

export interface OwnerSkillListResponse {
  items: OwnerSkill[];
}

export interface OwnerSkillDeleteResponse {
  removed: boolean;
  owner_skill_id: string;
  affected_agents: string[];
}

export interface SkillInstallResponse extends OwnerSkill {
  already_installed?: boolean;
}

export interface SkillFileContent {
  path: string;
  content: string;
  bytes: number;
  sha256: string;
}

/* ------------------------------------------------------------------ */
/* Schedules (docs/api/07-providers-connectors-automations.md §3)      */
/* ------------------------------------------------------------------ */

export interface Schedule {
  id: string;
  project_id: string;
  name: string;
  cron: string;
  timezone: string;
  instruction: string;
  enabled: boolean;
  next_run_at?: string | null;
  last_run_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ScheduleListResponse {
  items: Schedule[];
  next_cursor: string | null;
}

export interface ScheduleInput {
  name: string;
  cron: string;
  timezone: string;
  instruction: string;
  enabled: boolean;
}

export interface SchedulePatchBody {
  name?: string;
  cron?: string;
  timezone?: string;
  instruction?: string;
  enabled?: boolean;
}

export interface SchedulePreviewResponse {
  next_runs: string[];
}

export interface ScheduleRunNowResponse {
  event_id: string;
  queued: boolean;
}

export interface ScheduleDeleteResponse {
  deleted: boolean;
  id: string;
}

/* ------------------------------------------------------------------ */
/* Connectors (docs/api/07-providers-connectors-automations.md §2)     */
/* ------------------------------------------------------------------ */

export interface ConnectorTool {
  name: string;
  kind: "read" | "write" | string;
  description?: string;
}

export interface ConnectorToolkit {
  toolkit: string;
  name: string;
  description: string;
  auth_type: string;
  available: boolean;
  is_mock?: boolean;
  tools: ConnectorTool[];
}

export interface ToolkitListResponse {
  items: ConnectorToolkit[];
}

export type ConnectorAccountStatus = "connected" | "pending" | "error" | "disconnected" | string;

export interface ConnectorAccount {
  id: string;
  toolkit: string;
  display_name: string;
  external_account_id?: string | null;
  status: ConnectorAccountStatus;
  scopes: string[];
  is_mock: boolean;
  metadata?: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AccountListResponse {
  items: ConnectorAccount[];
}

export interface ConnectorConnectMockResponse {
  mode: "mock";
  account: ConnectorAccount;
  auth_url: null;
}

export interface ConnectorConnectOAuthResponse {
  mode: "oauth";
  request_id: string;
  card_id: string;
  auth_url: string;
  expires_at: string;
}

export type ConnectorConnectResponse = ConnectorConnectMockResponse | ConnectorConnectOAuthResponse;

export interface ConnectorVerifyResponse {
  ok: boolean;
  checked_at: string;
  error?: { code: string; message: string } | null;
}

export interface ConnectorDeleteResponse {
  removed: boolean;
  account_id: string;
  affected_agent_ids: string[];
}

/* ------------------------------------------------------------------ */
/* Console: policy, memory, inbox, tickets, decisions (docs/api/07)    */
/* ------------------------------------------------------------------ */

export interface Policy {
  accept_mode: "observe" | "auto" | string;
  allowed_sources: string[];
  paused: boolean;
  rules: Array<Record<string, unknown>>;
  daily_token_budget?: number | null;
  quota_enforcement?: string;
}

export interface PolicyPatch {
  accept_mode?: string;
  allowed_sources?: string[];
  paused?: boolean;
  rules?: Array<Record<string, unknown>>;
}

export interface MemoryFile {
  name: string;
  content: string;
  bytes: number;
  updated_at?: string | null;
}

export interface ConsoleNeedsYouItem {
  request_id?: string | null;
  card_id?: string | null;
  kind: string;
  title: string;
  conversation_id?: string | null;
  ticket_id?: string | null;
  issue_id?: string | null;
  auth_url?: string | null;
  created_at?: string | null;
}

export interface NeedsYouResponse {
  count: number;
  items: ConsoleNeedsYouItem[];
}

export interface InboxEvent {
  id: string;
  project_id: string;
  source: string;
  external_id?: string | null;
  dedupe_key: string;
  text?: string | null;
  payload: Record<string, unknown>;
  thread_key?: string | null;
  status: string;
  decision_id?: string | null;
  received_at?: string | null;
  processed_at?: string | null;
}

export interface TicketAssignment {
  id: string;
  worker: string;
  attempt: number;
  status: string;
  run_id?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface Ticket {
  id: string;
  project_id: string;
  issue_id?: string | null;
  kind: string;
  source_type: string;
  source_id?: string | null;
  conversation_id?: string | null;
  title?: string | null;
  stage: string;
  outcome?: string | null;
  cancel_requested_at?: string | null;
  mandate: Record<string, unknown>;
  decision_id?: string | null;
  created_at?: string | null;
  closed_at?: string | null;
  latest_assignment?: TicketAssignment | null;
}

export interface TicketDetail {
  ticket: Ticket;
  assignments: TicketAssignment[];
  requests: Array<{ id: string; kind: string; status: string; card_id?: string | null }>;
  cards: Array<{ id: string; kind: string; state: string }>;
  versions: Array<{ id: string; number: number; status: string; preview_url?: string | null }>;
}

export interface TicketStopResult {
  stopping: boolean;
  ticket_id: string;
  stage?: string | null;
  outcome?: string | null;
}

export interface Decision {
  id: string;
  project_id: string;
  event_id?: string | null;
  mode: string;
  model?: string | null;
  outcome: string;
  reason: string;
  matched_rule?: string | null;
  confidence?: number | null;
  needs_approval?: boolean;
  latency_ms?: number | null;
  tokens?: Record<string, unknown>;
  created_at?: string | null;
}

export interface HealthReadyResponse {
  status: "ready" | "not_ready" | string;
  checks: {
    database: string;
    migrations: string;
    system_provider: string;
    asset_store: string;
  };
  system_default?: {
    provider_id: string;
    adapter: string;
    default_model: string;
  } | null;
  error?: { code: string; message: string };
}

/* ------------------------------------------------------------------ */
/* Eval 2.0, disagreements, feedback (docs/api/08)                      */
/* ------------------------------------------------------------------ */

export interface EvalSuite {
  id: string;
  name: string;
  kind: string;
  description: string;
  case_count: number;
  status: string;
  metrics: string[];
  gate: { enabled: boolean; thresholds: Record<string, number> };
}

export interface EvalCase {
  id: string;
  input_summary: string;
  expected?: unknown;
  actual?: unknown;
  result: string;
  evidence?: unknown[];
  latency_ms?: number | null;
  tokens?: { in?: number; out?: number } | null;
  category?: string | null;
}

export interface EvalRun {
  id: string;
  suite: string;
  suite_kind: string;
  status: string;
  project_id?: string | null;
  provider_config_id?: string | null;
  provider?: string | null;
  model?: string | null;
  metrics: Record<string, unknown>;
  summary?: string | null;
  case_count: number;
  passed: number;
  failed: number;
  uncertain: number;
  limitations: string[];
  cancel_requested?: boolean;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
}

export interface EvalRunDetail extends EvalRun {
  cases: EvalCase[];
}

export interface EvalGate {
  name: string;
  status: string;
  run_id?: string | null;
  value?: number | null;
  suite?: string | null;
  metric?: string | null;
  op?: string | null;
  threshold?: number | null;
}

export interface EvalSummarySuite {
  suite: string;
  latest_run?: EvalRun | null;
  gate_status: string;
  metrics: Record<string, unknown>;
}

export interface EvalSummary {
  suites: EvalSummarySuite[];
  gates: EvalGate[];
  disagreements_open: number;
}

export interface EvalDisagreement {
  id: string;
  eval_run_id: string;
  suite: string;
  case_id: string;
  labels: Record<string, unknown>;
  reason?: string | null;
  status: string;
  resolved_label?: string | null;
  note?: string | null;
  created_at?: string | null;
  resolved_at?: string | null;
}

export interface Feedback {
  id: string;
  project_id: string;
  target_type: string;
  target_id: string;
  verdict: string;
  correction?: Record<string, unknown> | null;
  note?: string | null;
  created_at?: string | null;
}
