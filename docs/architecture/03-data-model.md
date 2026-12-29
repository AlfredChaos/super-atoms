# 5.4 数据模型（Data Model）

> **对应 ARC42 §5.4** · 构建块与组件视图见 [`03-building-blocks.md`](03-building-blocks.md) · 运行流程见 [`04-runtime-views.md`](04-runtime-views.md) · API 契约见 [`../api/`](../api/README.md)。

> **原型 v03/v04 增补（ADR-0011/0012/0014/0015/0016 Accepted）**：项目工作项 `issues`/`issue_dependencies`、会话级团队 `conversation_agents`、消息队列/附件、技能目录/快照/绑定表、`canvas_groups`、`project_events`、`message_attachments`、`webhook_endpoints`、`eval_disagreements`；**`tickets` 保留为通用执行订单**（`issue_id` 可空）；完整新增关系见 §5.4.6 与 [附录 A.7](08-prototype-v03-review.md)。

### 5.4.1 事件—工单—交付 ER

```mermaid
erDiagram
  INBOX_EVENTS ||--o| DECISIONS : "evaluated_by"
  DECISIONS ||--o{ TICKETS : "accepts_into"
  TICKETS ||--o{ ASSIGNMENTS : "attempts"
  TICKETS ||--o{ REQUESTS : "asks"
  REQUESTS ||--o| CARDS : "renders_as"
  TICKETS ||--o{ VERSIONS : "produces"
  VERSIONS ||--o{ BUILDS : "builds"
  VERSIONS ||--o| ARTIFACTS : "artifact"
  ASSIGNMENTS ||--o{ TOOL_CALLS : "audits"
  ASSIGNMENTS ||--o{ LLM_CALLS : "costs"

  INBOX_EVENTS {
    uuid id PK
    uuid project_id FK
    string source
    string dedupe_key
    string status
    jsonb payload
  }
  DECISIONS {
    uuid id PK
    uuid event_id FK
    string mode
    string outcome
    string matched_rule
    float confidence
  }
  TICKETS {
    uuid id PK
    uuid project_id FK
    uuid decision_id FK
    string stage
    string outcome
    jsonb mandate
  }
  ASSIGNMENTS {
    uuid id PK
    uuid ticket_id FK
    string worker
    string status
    int attempt
    string run_id
    string session_id
  }
  REQUESTS {
    uuid id PK
    uuid ticket_id FK
    string kind
    string status
    string run_id
    string requirement_id
  }
  CARDS {
    uuid id PK
    uuid project_id FK
    string kind
    string state
    uuid request_id FK
  }
  VERSIONS {
    uuid id PK
    uuid project_id FK
    uuid ticket_id FK
    int number
    jsonb files
    uuid build_id
    uuid artifact_id
  }
  BUILDS {
    uuid id PK
    uuid version_id FK
    string status
    jsonb error
  }
  ARTIFACTS {
    uuid id PK
    uuid version_id FK
    jsonb files
    int total_bytes
  }
  TOOL_CALLS {
    uuid id PK
    uuid project_id FK
    uuid ticket_id FK
    string run_id
    string tool
    bool ok
  }
  LLM_CALLS {
    uuid id PK
    uuid project_id FK
    string run_id
    string provider
    string model
    int tokens_in
    int tokens_out
  }
```

### 5.4.2 项目—配置—应用数据 ER

```mermaid
erDiagram
  PROJECTS ||--o{ SCHEDULES : "schedules"
  PROJECTS ||--o{ MEMORY_FILES : "remembers"
  PROJECTS ||--o| POLICIES : "governs"
  PROJECTS ||--o{ CONVERSATIONS : "threads"
  PROJECTS ||--o{ AGENT_DEFINITIONS : "clones project agents"
  AGENT_DEFINITIONS ||--o{ AGENT_TOOL_GRANTS : "grants"
  CONNECTOR_ACCOUNTS ||--o{ AGENT_TOOL_GRANTS : "authorizes"
  PROVIDER_CONFIGS ||--o{ AGENT_DEFINITIONS : "serves model_config"
  PROJECTS ||--o{ APP_STATE : "stores"
  PROJECTS ||--o{ FEEDBACK : "receives"

  PROJECTS {
    uuid id PK
    string owner_token_hash
    string name
    string slug UK
    string key
    bool is_default
    string description
    string status
    string priority
    jsonb tags
    string default_branch
    uuid head_version_id
    uuid published_version_id
    string published_entry_route
    timestamptz published_at
    jsonb canvas_viewport
    int canvas_revision
  }
  AGENT_DEFINITIONS {
    uuid id PK
    string owner_token_hash
    uuid project_id FK
    bool is_template
    string template_key
    string name
    string role
    jsonb model_config
    jsonb tools_whitelist
    jsonb triggers
    int revision
  }
  PROVIDER_CONFIGS {
    uuid id PK
    string kind
    string scope
    string owner_token_hash
    bool is_default
    string adapter
    string label
    string base_url
    string api_key_ref
    string default_model
    jsonb params
    jsonb capabilities
    bool enabled
  }
  AGENT_TOOL_GRANTS {
    uuid id PK
    uuid agent_definition_id FK
    string kind
    uuid connector_account_id FK
    uuid provider_config_id FK
    string toolkit
    jsonb tools
    string write_policy
    bool enabled
  }
  CONVERSATIONS {
    uuid id PK
    uuid project_id FK
    string title
    string thread_key
    string status
    string current_branch
    uuid current_version_id
    timestamptz last_message_at
  }
  SCHEDULES {
    uuid id PK
    uuid project_id FK
    string cron
    string timezone
    bool enabled
    timestamptz next_run_at
  }
  MEMORY_FILES {
    uuid project_id FK
    string bot
    string name
    text content
    timestamptz updated_at
  }
  POLICIES {
    uuid id PK
    uuid project_id FK
    string accept_mode
    jsonb allowed_sources
    jsonb rules
    bool paused
  }
  CONNECTOR_ACCOUNTS {
    uuid id PK
    string owner_token_hash
    string toolkit
    string external_account_id
    string status
    string display_name
    jsonb scopes
    jsonb metadata
    bool is_mock
  }
  APP_STATE {
    uuid id PK
    string namespace
    string client_id
    string key
    jsonb value
    timestamptz updated_at
  }
  FEEDBACK {
    uuid id PK
    uuid project_id FK
    string target_type
    uuid target_id
    string verdict
    text note
  }
```

> 注：`agent_definitions` 有两层：`is_template=true` 的系统模板（Milo/Nova/Pip/Scout，只读共享）与创建项目时克隆的 `project_id` 非空项目级 Agent（可覆盖模型、记忆、连接器授权）；用户自定义 Agent（P1）使用同一张表。`provider_configs` 与 `connector_accounts` 都按 `owner_token_hash` 归属，不挂项目；`agent_tool_grants` 指向项目级 Agent 与 owner 账号。`eval_runs` 是全局评测运行记录，不为每个项目复制一份。

### 5.4.3 资产与画布 ER

```mermaid
erDiagram
  PROJECTS ||--o{ ASSETS : "owns"
  PROJECTS ||--o{ CANVAS_ITEMS : "lays out"
  PROJECTS ||--o{ ASSET_JOBS : "queues"
  ASSETS ||--o{ ASSET_JOBS : "generated_by"
  ASSETS ||--o{ CANVAS_ITEMS : "rendered_as"
  VERSIONS ||--o{ VERSION_ASSETS : "pins"
  ASSETS ||--o{ VERSION_ASSETS : "referenced"
  PROJECTS ||--o{ CANVAS_GROUPS : "groups"
  CANVAS_GROUPS ||--o{ CANVAS_ITEMS : "contains"

  ASSETS {
    uuid id PK
    uuid project_id FK
    string kind
    string source
    string status
    string storage_key
    string mime
    int bytes
    string sha256
    int width
    int height
    int duration_ms
    jsonb meta
    string created_by
    uuid created_by_agent_id
    uuid ticket_id
    string run_id
    timestamptz archived_at
  }
  ASSET_JOBS {
    uuid id PK
    uuid project_id FK
    uuid asset_id FK
    uuid provider_config_id
    string kind
    text prompt
    jsonb params
    string status
    text error
    int attempts
  }
  CANVAS_GROUPS {
    uuid id PK
    uuid project_id FK
    string label
    float x
    float y
    float width
    float height
    int z_index
    timestamptz created_at
    timestamptz updated_at
  }
  CANVAS_ITEMS {
    uuid id PK
    uuid project_id FK
    string item_type
    uuid ref_id
    float x
    float y
    float width
    float height
    int z_index
    uuid group_id FK
    jsonb data
  }
  VERSION_ASSETS {
    uuid version_id FK
    uuid asset_id FK
    string path
    string sha256
  }
```

*读图：`assets` 是资产本体元数据（二进制 P0 在本地/PVC、P1 在对象存储），`canvas_items` 只保存画布摆放，`canvas_groups` 保存「素材」等分组框；`asset_jobs` 记录上传处理/AIGC 生成；`version_assets` 把版本钉到资产内容，发布后删除画布节点不影响已发布版本。画布连线为只读派生边，不存入表（ADR-0007 §4）。*

### 5.4.4 表清单

| 表 | 归属 | 用途 / 关键点 |
|---|---|---|
| `projects` | 领域 | 项目：`key`、`is_default`、描述/状态/优先级/标签、`default_branch`、`head_version_id`、`published_version_id`/`published_entry_route`/`published_at`、`canvas_viewport`/`canvas_revision`、owner token hash；匿名 owner 默认项目唯一约束 |
| `agent_definitions` | 领域 | 系统模板（Milo/Nova/Pip/Scout）+ 项目级 Agent（克隆）+ 用户自定义定义（P1）、模型/工具/触发器、revision、ACL |
| `versions` | 领域 | 文件树快照（`files` path→content）、`entry_file`、`status(draft|verified|failed)`、`branch`、`parent_version_id`、`restored_from_version_id`、`source_type/source_id`、`pages`、`preview_slug`/`preview_enabled`、build/artifact/eval 引用、`verified_at`；verified 后不可变 |
| `builds` | 领域 | 构建状态 pending/running/passed/failed、错误、日志、起止时间 |
| `artifacts` | 领域 | dist 文件/总字节；预览/发布由 Web 按 Host 读取 |
| `inbox_events` | 领域 | 统一收件箱；`dedupe_key` 去重；来源 `home/chat/schedule/webhook/connector/issue/dependency/manual/watchdog` |
| `decisions` | 领域 | Milo 决策审计：mode、outcome、reason、matched_rule、confidence、tokens |
| `tickets` | 领域 | 通用执行订单：`issue_id nullable`、`kind`、`source_type/source_id`、`conversation_id`、mandate、stage、outcome、`cancel_requested_at`、时间 |
| `assignments` | 领域 | 一次 Worker 尝试：worker、attempt、run_id/session_id/status |
| `cards` | 领域 | 持久化卡片：kind/state/payload/request_id；可重放 |
| `requests` | 领域 | 服务端请求：approval/question/oauth；`requirement_id` 对应 Agno 暂停态 |
| `messages` | 领域 | 会话消息：角色（user/bot/system）、`status(queued|processing|completed|failed|cancelled)`、`queue_order`、`reply_to_message_id`、`agent_key`、`card_id`、conversation_id |
| `outbox_messages` | 领域 | 通知/发件箱状态（UI、Composio/邮件占位） |
| `schedules` | 领域 | Routine：cron/timezone/instruction/next_run_at；由 worker 扫描写 Inbox |
| `memory_files` | 领域 | `instructions` / `notes` / `progress` / `reported` 四文件（项目级；Bot 级 P1） |
| `policies` | 领域 | accept_mode observe/auto、allowed_sources、规则、暂停；预算字段占位不执行 |
| `connector_accounts` | 领域 | **owner 级**连接器账号（toolkit/status/display_name/owner_token_hash/scopes/metadata）；不挂项目；不存明文 token |
| `agent_tool_grants` | 领域 | 项目 Agent × 工具授权：`kind(connector|media)`；连接器：`connector_account_id` + tools + write_policy；媒体：`provider_config_id` + tools；默认拒绝；写/付费工具默认 `approval` |
| `provider_configs` | 领域 | Provider Registry：`kind(llm|media)`、`scope(system|owner)`、`owner_token_hash nullable`、`is_default`、adapter/base_url/api_key_ref/default_model/params/capabilities/enabled；不存明文 key；system default 由 env seed |
| `conversations` | 领域 | 项目级会话（标题、thread_key、状态、`current_branch`、`current_version_id`、最后消息时间）；对应中间聊天多个 tab |
| `assets` | 领域 | 资产元数据（kind/source/status/storage_key/mime/bytes/sha256/宽高/时长/meta/来源 Agent/ticket/run） |
| `asset_jobs` | 领域 | AIGC/媒体处理任务（asset_id/provider_config_id/prompt/status/error/attempts） |
| `canvas_items` | 领域 | World Canvas 节点摆放（item_type/ref_id/x/y/width/height/z_index/group_id/data）；不存资产本体；删除节点只删摆放 |
| `version_assets` | 领域 | 版本与资产路径/哈希的钉住关系；发布后不因画布删除而失效 |
| `tool_calls` | 领域 + Agno hook | 工具调用审计：tool、args/result 摘要、approved_by、ok、run_id、ticket_id、agent_definition_id、connector_account_id、decision |
| `llm_calls` | 领域 | 模型调用记账：provider/adapter/model/tokens/latency/run_id/capability |
| `eval_runs` | 领域/评测 | 套件、状态、指标、provider/model、起止时间 |
| `feedback` | 领域 | 用户反馈：version/decision/message 的 up/down/override/note |
| `app_state` | 领域 | `atomsdb` 存储：`(namespace, client_id, key, value, updated_at)`；namespace = 发布 slug 或预览 `pv-<slug>` |
| `agno_sessions` / `agno_runs` / `agno_traces` / `agno_approvals` 等 | **Agno** | 执行真相；只通过 `agent_runtime` 与 `run_id/session_id/requirement_id` 关联；领域层不手写 |
| Procrastinate 任务表 | **Procrastinate** | `jobs`、周期任务、锁与重试；通过任务装饰器与 worker 访问；不手写业务状态 |
| `issues` | 领域 | 项目工作项：编号 `number`、key、标题/描述、状态、优先级、负责人、标签、estimate、branch、acceptance_checklist、source_ticket_id；看板只投影，状态由领域服务维护（ADR-0011） |
| `issue_dependencies` | 领域 | `(issue_id, depends_on_issue_id)` 有向边；写入拒绝自环/环；依赖未完成阻塞 |
| `conversation_agents` | 领域 | `(conversation_id, agent_definition_id)` 会话级可调度团队；Milo 固定不可移除 |
| `skill_catalog` / `owner_skills` / `skill_files` / `agent_skill_bindings` | 领域 | 技能市场链接、owner 安装快照、文本文件（path/content/sha256）、Agent 绑定（ADR-0012） |
| `message_attachments` | 领域 | `(message_id, asset_id, position, created_at)`；消息附件复用资产；仅 ready 资产绑定（ADR-0014） |
| `owners` | 领域 | 匿名 owner：主键为 `token_hash`（SHA-256），不存明文 token |
| `idempotency_keys` | 领域 | 副作用 POST 的 `Idempotency-Key` 去重记录（owner + 路由 + key，保存响应 24h） |
| `canvas_groups` | 领域 | 画布分组/素材框（label,x,y,width,height,z_index）；`canvas_items.group_id` 可空外键；删除分组不删节点/资产（ADR-0007 §4） |
| `project_events` | 领域 | SSE 事件日志：`seq bigserial`、project_id、type、payload、created_at；供断线重放/`resync` |
| `webhook_endpoints` | 领域 | 项目 webhook 端点：label、token hash、signing secret ref、enabled、last_received_at；入站签名校验 |
| `eval_disagreements` | 领域 | 裁判分歧/待确认样本：eval_run_id、case_id、labels jsonb、status、resolved_label、note、resolved_at |

### 5.4.5 `run_id` / `session_id` / `requirement_id` 映射

| 领域对象 | 字段 | 对应的 Agno 概念 | 用途 |
|---|---|---|---|
| `assignments` | `run_id` / `session_id` | 一次 run / 会话 | 追踪一次 attempt 的执行与成本 |
| `requests` | `run_id` / `requirement_id` | 暂停的 run / active requirement | HITL 回答后继续同一个 run |
| `tickets` | 可查最近 assignment | 同线程订阅 / 多次 attempt | 同线程后续消息可直送 Nova（受权限/预算策略约束） |
| `tool_calls` / `llm_calls` | `run_id` | tool hook / model call 上下文 | 审计、成本、评测指标 |
| `decisions` | 不直接存 session | Milo 的一次结构化决策 | 进入审计与 `triage-20` / 线上指标 |

### 5.4.6 协作、消息队列与版本的新增关系（2026-12-28 补完）

```mermaid
erDiagram
  PROJECTS ||--o{ ISSUES : "contains"
  ISSUES ||--o{ ISSUE_DEPENDENCIES : "depends_on"
  ISSUES ||--o{ TICKETS : "executes"
  PROJECTS ||--o{ CONVERSATIONS : "threads"
  CONVERSATIONS ||--o{ CONVERSATION_AGENTS : "team"
  AGENT_DEFINITIONS ||--o{ CONVERSATION_AGENTS : "member"
  CONVERSATIONS ||--o{ MESSAGES : "messages"
  MESSAGES ||--o{ MESSAGE_ATTACHMENTS : "attachments"
  ASSETS ||--o{ MESSAGE_ATTACHMENTS : "reused"
  PROJECTS ||--o{ PROJECT_EVENTS : "event log"
  PROJECTS ||--o{ WEBHOOK_ENDPOINTS : "webhooks"
  VERSIONS ||--o{ MESSAGES : "reply_to / produced"
  CONVERSATIONS ||--o| VERSIONS : "current_version"
  PROJECTS ||--o| VERSIONS : "head / published"
  SKILL_CATALOG ||--o{ OWNER_SKILLS : "installed as"
  OWNER_SKILLS ||--o{ SKILL_FILES : "snapshot"
  OWNER_SKILLS ||--o{ AGENT_SKILL_BINDINGS : "bound to"
  AGENT_DEFINITIONS ||--o{ AGENT_SKILL_BINDINGS : "uses"

  ISSUES {
    uuid id PK
    uuid project_id FK
    int number
    string key
    string title
    string status
    string priority
    string assignee_type
    uuid assignee_agent_id FK
    jsonb labels
    int estimate
    string branch
    uuid source_ticket_id FK
  }
  MESSAGES {
    uuid id PK
    uuid conversation_id FK
    string role
    string agent_key
    string status
    bigint queue_order
    uuid reply_to_message_id FK
    uuid card_id FK
    text content
  }
  MESSAGE_ATTACHMENTS {
    uuid message_id FK
    uuid asset_id FK
    int position
  }
  PROJECT_EVENTS {
    bigserial seq PK
    uuid project_id FK
    string type
    jsonb payload
    timestamptz created_at
  }
  CONVERSATION_AGENTS {
    uuid conversation_id FK
    uuid agent_definition_id FK
    timestamptz added_at
  }
```

| 关系 / 规则 | 约束 |
|---|---|
| Issue ↔ Ticket | `tickets.issue_id` 可空（0..1 主 Issue）；`issues.source_ticket_id` 记录拆出该 Issue 的 Ticket；Ticket 执行产物继续引用 `ticket_id` |
| Issue 状态汇总 | `todos/in_progress/in_review/done` 由领域服务按关联 Ticket 阶段、outcome、owner 操作维护；`stopped` Ticket 不自动把 Issue 标 done；依赖未完成派生 `blocked` 展示，不写入 Issue 状态列 |
| 消息顺序 | 同一会话 `queue_order` 唯一递增；处理中使用会话级锁；`message_attachments` 仅绑定同项目、`ready`、未归档资产 |
| 版本指针 | `conversations.current_version_id`（可为空）必须为同项目、`verified` 版本；`projects.head_version_id` 为默认分支最新 verified；`projects.published_version_id` 为当前线上版本（可为空，可不同于会话 current） |
| 版本恢复 | 新建 `versions` 行（`source_type=restore`、`restored_from_version_id=目标`、`parent_version_id=current_version_id`）；不修改历史行；不自动改 `published_version_id` |
| 技能 | owner 安装快照与 Agent 绑定分离；内置技能在 bootstrap 安装（ADR-0016）；删除 owner skill 级联移除 `agent_skill_bindings` |
| 首访幂等 | 同一 `owner_token_hash` 只存在一个默认项目（部分唯一索引 `WHERE is_default`）；`POST /api/session/bootstrap` 可重复调用 |

