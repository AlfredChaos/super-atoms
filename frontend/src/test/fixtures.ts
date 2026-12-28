import type {
  Card,
  Conversation,
  HomeData,
  Message,
  Project,
  ProjectOverview,
  PublishState,
  RequestSummary,
  SessionResponse,
  VersionDetail,
  VersionSummary,
} from "@/lib/types";

export const PROJECT_ID = "demo";
export const CONVERSATION_ID = "c_1";

export const SESSION: SessionResponse = {
  authenticated: true,
  default_project_id: PROJECT_ID,
  project_count: 1,
  system_provider_ok: true,
  features: { demo_tools: false, aigc: "mock", custom_agents: false },
  limits: {
    message_chars: 16000,
    conversation_queue: 20,
    message_attachments: 4,
    quota_enforcement: "placeholder",
  },
  model_capabilities: { vision: false },
};

export const BOOTSTRAP = {
  owner_created: true,
  authenticated: true,
  default_project: { id: PROJECT_ID, key: "SA", name: "山野咖啡 · 品牌官网", is_default: true },
  projects: [{ id: PROJECT_ID, key: "SA", name: "山野咖啡 · 品牌官网", is_default: true }],
  system_provider_ok: true,
  features: SESSION.features,
  limits: SESSION.limits,
};

export const PROJECT: Project = {
  id: PROJECT_ID,
  key: "SA",
  name: "山野咖啡 · 品牌官网",
  description: "菜单展示与到店预约",
  status: "in_progress",
  priority: "P1",
  tags: ["官网"],
  is_default: true,
  default_branch: "main",
  slug: "shanye-coffee",
  head_version_id: "v_1",
  published_version_id: null,
  published_entry_route: null,
  published_at: null,
  published_url: null,
  issue_progress: { total: 2, done: 1, todo: 1, in_progress: 1, in_review: 0 },
  created_at: "2026-12-28T04:00:00Z",
  updated_at: "2026-12-28T04:12:00Z",
  last_activity_at: "2026-12-28T04:12:00Z",
};

export const CONVERSATION: Conversation = {
  id: CONVERSATION_ID,
  project_id: PROJECT_ID,
  title: "主聊天",
  thread_key: CONVERSATION_ID,
  status: "active",
  current_branch: "main",
  current_version_id: "v_1",
  team: [
    { agent_id: "a_milo", key: "milo", name: "Milo", role: "管家 · 默认接待", schedulable: true },
  ],
  queued_count: 0,
  last_message_at: "2026-12-28T04:12:00Z",
  created_at: "2026-12-28T04:00:00Z",
  updated_at: "2026-12-28T04:12:00Z",
};

export const HOME: HomeData = {
  default_project: { id: PROJECT_ID, key: "SA", name: "山野咖啡 · 品牌官网", is_default: true },
  projects: [
    {
      id: PROJECT_ID,
      key: "SA",
      name: "山野咖啡 · 品牌官网",
      is_default: true,
      status: "in_progress",
      priority: "P1",
      issue_progress: { done: 0, total: 0 },
    },
  ],
  needs_you_count: 0,
  recent_conversations: [{ id: CONVERSATION_ID, project_id: PROJECT_ID, title: "主聊天" }],
  suggestions: [
    {
      id: "booking-site",
      title: "做一个咖啡店预约页",
      prompt: "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
    },
    {
      id: "todo-app",
      title: "做一个可添加和勾选待办的网页",
      prompt: "帮我做一个待办清单网页，数据刷新后还在",
    },
  ],
};

export const VERSION: VersionSummary = {
  id: "v_1",
  project_id: PROJECT_ID,
  number: 1,
  status: "verified",
  branch: "main",
  parent_version_id: null,
  restored_from_version_id: null,
  source_type: "chat",
  summary: "初始化山野咖啡官网与预约表单",
  entry_file: "index.html",
  pages: [{ path: "/", title: "首页" }],
  eval_score: "5/5",
  preview_url: "https://pv-abc123.alfred-develop.online",
  preview_enabled: true,
  preview_slug: "abc123",
  created_at: "2026-12-28T04:10:00Z",
  verified_at: "2026-12-28T04:12:00Z",
};

export const VERSION_DETAIL: VersionDetail = {
  ...VERSION,
  file_count: 6,
  total_bytes: 12000,
  build: { id: "b_1", status: "passed", duration_ms: 8000, error: null },
  eval_detail: {
    verdict: "pass",
    hard_checks: { console_errors: 0, page_errors: 0, failed_requests: 0 },
    checks: [
      { item: "首页可访问", result: "pass", evidence: "GET / 返回 200" },
      { item: "移动端布局", result: "uncertain", evidence: "仅验证桌面视口" },
    ],
  },
};

export const PUBLISH_STATE: PublishState = {
  project_id: PROJECT_ID,
  slug: "shanye-coffee",
  published_version_id: null,
  published_url: null,
  published_entry_route: null,
  published_at: null,
  head_version_id: "v_1",
  latest_verified_version_id: "v_1",
  update_available: true,
};

export const PUBLISHED_STATE: PublishState = {
  ...PUBLISH_STATE,
  published_version_id: "v_1",
  published_url: "https://shanye-coffee.alfred-develop.online",
  published_entry_route: "/",
  published_at: "2026-12-28T04:30:00Z",
  update_available: false,
};

export const MESSAGES: Message[] = [
  {
    id: "m_1",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    role: "user",
    agent_key: null,
    status: "completed",
    queue_order: 1,
    reply_to_message_id: null,
    content: "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
    attachments: [],
    card_id: null,
    error: null,
    created_at: "2026-12-28T04:05:00Z",
    updated_at: "2026-12-28T04:05:00Z",
  },
  {
    id: "m_2",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    role: "bot",
    agent_key: "milo",
    status: "completed",
    queue_order: 2,
    reply_to_message_id: "m_1",
    content: "收到，已接收为交付任务，Nova 开始搭建页面。",
    attachments: [],
    card_id: null,
    error: null,
    created_at: "2026-12-28T04:05:02Z",
    updated_at: "2026-12-28T04:05:02Z",
  },
];

export const CARDS: Card[] = [
  {
    id: "card_decision",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    ticket_id: "t_1",
    request_id: null,
    kind: "decision",
    state: "completed",
    payload: {
      decision_id: "d_1",
      outcome: "accept",
      reason: "用户显式提出交付请求，创建工单并交给 Nova。",
      matched_rule: "explicit_delivery",
    },
    created_at: "2026-12-28T04:05:01Z",
    completed_at: "2026-12-28T04:05:01Z",
  },
  {
    id: "card_preview",
    project_id: PROJECT_ID,
    conversation_id: CONVERSATION_ID,
    ticket_id: "t_1",
    request_id: null,
    kind: "preview",
    state: "pending",
    payload: {
      version_id: "v_1",
      preview_url: VERSION.preview_url,
      summary: VERSION.summary,
      eval_score: "5/5",
    },
    created_at: "2026-12-28T04:12:01Z",
    completed_at: null,
  },
];

export const APPROVAL_REQUEST: RequestSummary = {
  id: "r_1",
  project_id: PROJECT_ID,
  ticket_id: "t_1",
  card_id: "card_approval",
  conversation_id: CONVERSATION_ID,
  kind: "approval",
  status: "pending",
  payload: {},
  created_at: "2026-12-28T04:13:00Z",
  answered_at: null,
  expires_at: "2026-12-29T04:13:00Z",
};

export const APPROVAL_CARD: Card = {
  id: "card_approval",
  project_id: PROJECT_ID,
  conversation_id: CONVERSATION_ID,
  ticket_id: "t_1",
  request_id: "r_1",
  kind: "approval",
  state: "pending",
  payload: {
    title: "把预约表单接入项目数据",
    blast_radius: "影响范围：新增 bookings 集合；访客提交后写入一条记录。",
    actions: [
      { id: "approve", label: "批准", style: "primary" },
      { id: "always_allow", label: "总是允许" },
      { id: "deny", label: "拒绝", style: "danger" },
    ],
    evidence: ["来自工单「到店预约表单」"],
  },
  created_at: "2026-12-28T04:13:00Z",
  completed_at: null,
};

export const OVERVIEW: ProjectOverview = {
  project: {
    id: PROJECT_ID,
    name: PROJECT.name,
    status: "in_progress",
    priority: "P1",
    slug: "shanye-coffee",
  },
  head_version: {
    id: "v_1",
    number: 1,
    status: "verified",
    branch: "main",
    summary: VERSION.summary,
    eval_score: "5/5",
  },
  published: { version_id: null, url: null, published_at: null },
  current: { branch: "main", version_id: "v_1", conversation_id: CONVERSATION_ID },
  team: [
    { id: "a_milo", key: "milo", name: "Milo", role: "管家 · 默认接待", status: "idle", schedulable: true },
    { id: "a_nova", key: "nova", name: "Nova", role: "编码", status: "working", schedulable: true },
    { id: "a_pip", key: "pip", name: "Pip", role: "质检 · 验收与部署", status: "idle", schedulable: true },
    { id: "a_scout", key: "scout", name: "Scout", role: "调研", status: "idle", schedulable: true },
  ],
  version_tree: {
    nodes: [{ id: "v_1", number: 1, status: "verified", branch: "main", summary: VERSION.summary ?? undefined, created_at: VERSION.created_at }],
    edges: [],
  },
  needs_you: [],
  recent_activity: [
    { seq: 42, type: "version.created", created_at: "2026-12-28T04:12:00Z", summary: "版本 1 通过自检 5/5" },
  ],
};
