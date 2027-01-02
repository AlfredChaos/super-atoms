# 12 · 公共 Schema、枚举与错误码

> 所有 API 共用；路径/端点定义见各分册。响应字段以本文件枚举为准；新增值必须更新本文档与 OpenAPI 契约。

## 1. 公共 Schema

### 标识与时间

- 资源 ID：UUID 字符串（带前缀便于调试，如 `prj_`/`i_`/`m_`/`v_`/`as_` 等；客户端不得解析前缀）；`projects.key`（`SA`/`P01`）与 `issues.key`（`SA-98`）为人类可读 key。
- 时间：RFC 3339 UTC 字符串（`2026-12-28T04:12:00Z`）；服务端写入使用数据库时钟。
- 用户输入字符串做 trim/长度校验；不允许 embed HTML（卡片/消息文本按纯文本展示，前端不直接 `innerHTML`）。

### 分页信封

```json
{"items": [], "next_cursor": "opaque-or-null"}
```

查询参数：`limit`（默认 50，最大 200，部分端点有单独默认/上限）、`cursor`（不透明字符串）。返回顺序各端点说明；不解析 cursor 内容。

### 错误信封

```json
{
  "error": {"code": "validation_error", "message": "human readable", "details": {}},
  "request_id": "req_..."
}
```

- HTTP 状态与 `error.code` 见 §2；`details` 为可选结构化信息（字段名、冲突对象 ID 等），不包含密钥/内部堆栈。
- `X-Request-Id` 响应头与 body `request_id` 一致；上游错误透传 `upstream_error` 时不得泄露 provider 密钥/完整响应体。

### 幂等

- 请求头 `Idempotency-Key`（≤128 字符）对副作用 POST 生效 24h；同 owner + 路由 + key 且同一请求体返回首次响应（包括状态码/body；并发同 key 阻塞/串行）；同 key 配不同请求体返回 **409 `idempotency_key_conflict`**。
- 领域去重：消息 `dedupe_key=chat:{message_id}`、Inbox `dedupe_key`、请求回答按 `request_id`、构建/产物按 `(version_id, build_id)`；同一业务对象不因重复投递产生多个。

### 乐观并发

- 画布写操作必须带 `base_revision`；版本/发布指针通过状态校验与事务保护（`version_not_verified` 等）；本地 `PATCH` 不做 ETag/If-Match（P0 单 owner 足够），以领域状态机校验为准。

## 2. 错误码表

| HTTP | code | 触发 / 说明 |
|---|---|---|
| 400 | `bad_request` | 非法 JSON/缺必要字段/格式错误（先于 422 的粗粒度） |
| 400 | `invalid_client_id` | app state API 缺/非法 client_id |
| 400 | `invalid_key` | app state key 非法 |
| 400 | `invalid_oauth_state` | OAuth 回调 state 失效/被篡改 |
| 400 | `invalid_oauth_callback` | OAuth JSON 回调缺少 code（`Accept: application/json` 时 `{ok:false,status:"error",error}`，非统一错误信封） |
| 200 | `oauth_denied` / `oauth_failed` | OAuth 回调失败（非统一错误信封）：`{"ok":false,"status":"error","error":{"code":...}}`；Composio 回调 `status=failed`/缺 `connected_account_id`/账号非 `ACTIVE`/toolkit 不匹配返回 `oauth_failed`（W9-C） |
| 401 | `unauthenticated` | 缺/无效 `sa_owner` Cookie（Owner API） |
| 401 | `webhook_timestamp_invalid` | Webhook 时间戳缺失/非数字/超长（>20 位）/偏差 >300s |
| 401 | `webhook_signature_invalid` | Webhook HMAC 签名不匹配 |
| 403 | `forbidden` | 跨 owner / 无权访问（部分场景统一 404 避免枚举） |
| 403 | `invalid_origin` | 修改请求 Origin/Referer 不是工作台 |
| 403 | `system_provider_read_only` | 试图修改/删除 system scope Provider |
| 404 | `not_found` | 通用不存在 |
| 404 | `project_not_found` / `conversation_not_found` / `message_not_found` / `issue_not_found` / `dependency_not_found` / `card_not_found` / `request_not_found` / `agent_not_found` / `version_not_found` / `file_not_found` / `asset_not_found` / `canvas_node_not_found` / `canvas_group_not_found` / `schedule_not_found` / `webhook_not_found` / `provider_not_found` / `connector_account_not_found` / `ticket_not_found` / `decision_not_found` / `eval_run_not_found` / `disagreement_not_found` / `skill_not_found` / `owner_skill_not_found` | 具体资源不存在或不属于当前 owner（两者不区分） |
| 404 | `state_not_found` | app state 单 key 不存在（GET） |
| 404 | `app_not_found` / `namespace_host_mismatch` | 应用/namespace 不可用，或 Host 与 namespace 不匹配 |
| 404 | `thumbnail_not_available` | 资产无缩略图/首帧 |
| 409 | `conflict` | 通用状态冲突 |
| 409 | `canvas_revision_conflict` | 画布 `base_revision` 过期 |
| 409 | `message_queue_full` | 会话排队消息达到 20 条 |
| 409 | `message_not_editable` / `message_not_cancellable` | 非 queued 消息不可改/取消 |
| 409 | `conversation_busy` | 会话有活跃 Ticket 时切换版本/分支 |
| 409 | `version_not_verified` | 预览/发布/恢复非 verified 版本 |
| 409 | `missing_artifact` | 恢复的目标 verified 版本缺 artifact |
| 409 | `version_building` | 手动编辑保存的源版本正在构建（或源版本本身是进行中的 manual_edit draft） |
| 409 | `edit_in_progress` | 同一项目已有进行中的手动编辑构建（`source_type=manual_edit` 且 `status=draft`） |
| 409 | `slug_locked` / `slug_taken` | 首次发布后改 slug；slug 已被占用 |
| 409 | `entry_route_not_found` | 发布入口不在版本 pages 中 |
| 409 | `issue_blocked` / `issue_has_active_ticket` / `project_paused` | Issue 派发前置条件不满足 |
| 409 | `issue_dependency_exists` | 依赖边已存在 |
| 409 | `idempotency_key_conflict` | 同一 owner + 路由 + `Idempotency-Key` 在 24h 内被不同请求体复用 |
| 409 | `request_already_answered` / `request_cancelled` | 请求已回答（不同答案）或已取消 |
| 409 | `provider_in_use` | 删除仍被 Agent/默认引用的 Provider |
| 409 | `ticket_not_retryable` | 非 failed/blocked Ticket 重试，或 `mandate.error.retryable=false`（当前为 `dependency_not_allowed`、`source_limits_exceeded`；`details.reason=error_not_retryable`） |
| 409 | `job_not_retryable` / `job_not_cancellable` / `asset_not_retryable` | 资产/任务状态不允许 |
| 409 | `asset_not_ready` / `asset_checksum_mismatch` | `use_asset` 引用非 ready/archived 资产；资产内容与记录 sha256 不一致 |
| 409 | `media_provider_unavailable` | 未找到可用/启用的 media Provider（AIGC 生成） |
| 409 | `schedule_disabled` | 对 disabled schedule 调 run-now |
| 409 | `suite_not_ready` | 运行 planned 的 Eval 套件 |
| 409 | `eval_run_not_cancellable` | 对终态 Eval run 取消 |
| 409 | `disagreement_already_resolved` | 分歧已裁决为不同值 |
| 410 | `request_expired` | 请求已过期 |
| 410 | `preview_expired` | 预览链接超过 `RETENTION_PREVIEW_TTL_DAYS`（默认 7 天）：`pv-*` 静态路径、`/sdk.js`、`/api/apps/pv-*` 均返回；已发布 `<slug>` 不受影响。`details={expired_at, hint:"regenerate_preview_link_or_republish"}`，`message` 提示重新生成预览链接或重新发布；重新调用 `preview-link` 续期/轮换即可恢复 |
| 413 | `payload_too_large` / `file_too_large` / `skill_too_large` / `app_state_quota_exceeded` | 请求/文件/技能/应用状态超限 |
| 413 | `storage_quota_exceeded` | owner/应用存储配额超限（CAP-10a）；同步请求（上传/生成、手动编辑、恢复、Nova 草稿、构建预检）返回本错误；资产任务完成时同步检查并写入 `asset_jobs.error`（`{code, message, details}`）且资产置 `failed`。`details` 含 `scope`（`owner`/`app`）、`phase`、`limit_bytes`、`used_bytes`、`requested_bytes`、`retry_hint`；中文可操作提示 |
| `builds.error`（仅 worker 拒因，非 HTTP API 响应） | `source_limits_exceeded` | 构建前预检源码超限（文件数/单文件/总大小）；写入 `builds.error`（不调用沙箱、不消耗每日额度），不作为 API HTTP 413 错误信封返回；`details` 含 `scope=build_preflight`、`phase=source`、`field`、`limit`、`actual`（单文件超限带 `path`）、`retryable=false`；`failure_is_retryable` 视为不可原样重试 |
| 415 | `unsupported_media_type` / `binary_file` | 上传 MIME 不在白名单；版本文件为非文本 |
| 416 | `range_not_satisfiable` | `GET /api/assets/{id}/content` 的 `Range` 不合法/越界 |
| 422 | `validation_error` / `empty_message` / `message_too_long` | 字段校验失败；内容为空/超长 |
| 422 | `invalid_slug` / `slug_reserved` | slug 格式不合法 / 命中保留词 |
| 422 | `invalid_attachment` / `invalid_assignee` / `invalid_grant` / `invalid_action` / `invalid_schedule` / `invalid_slug` / `invalid_skill` / `invalid_api_key_ref` / `invalid_agent` / `tool_not_allowed` / `skill_not_installed` | 领域参数/授权/技能/模型配置不合法 |
| 422 | `invalid_base_url` | Provider `base_url` 不合法：需要 https、含凭据、超长，或 owner scope 指向 loopback/私网/链路本地/云元数据/保留地址（含解析后的主机名） |
| 422 | `path_invalid` / `asset_not_bakeable` | 版本/Skills/资产目标路径不合法；资产类型不能烘焙进版本构建（`use_asset`） |
| 422 | `invalid_file_path` / `invalid_file_content` | 手动编辑文件路径不安全（遍历/绝对路径/反斜杠/NUL）；文件内容非字符串/含 NUL/非法 UTF-8 |
| 422 | `issue_not_assigned` / `issue_self_dependency` / `issue_not_in_project` / `issue_dependency_cycle` | Issue 派发/依赖不合法 |
| 422 | `branch_version_mismatch` / `readonly_field` / `card_action_not_supported` / `item_type_not_supported` | 分支与版本不一致/只读字段/卡片不支持动作/画布类型不支持 |
| 422 | `connector_account_not_connected` / `unsupported_toolkit` | 连接器账号未连接/未知 toolkit；W9-C 起 Composio 卡片「已完成」时找不到 ACTIVE connected account 也返回 `connector_account_not_connected`（不伪造 connected） |
| 422 | `invalid_schedule` | cron/timezone 非法 |
| 422 | `validation_error` | webhook / eval / 通用字段校验（同上，按端点 `details` 指明字段） |
| 429 | `rate_limited` | 工程性限流：`/api/*` 通用 API、发消息、Webhook 入站、SSE 并发连接数超限；`details.scope ∈ {api_owner, api_ip, messages_owner, messages_conversation, webhook_endpoint, webhook_ip, sse_connections}`，`details` 含 `limit`、`window_seconds`、`retry_after_seconds`；响应头 `Retry-After`、`X-RateLimit-Limit/Remaining/Reset`（见 `docs/engineering/limits.md`） |
| 429 | `token_budget_exceeded` | owner 当日（UTC）token 预算耗尽（项目 `policy.daily_token_budget` 或默认 `DEMO_DAILY_TOKEN_BUDGET`）；`details.scope=owner_daily_tokens`，含 `limit`、`used`、`tokens_in`、`tokens_out`、`budget_source`、`day`、`resets_at`、`retry_after_seconds`；响应头 `Retry-After` |
| 429 | `global_token_budget_exceeded` | 全站当日（UTC）token 上限耗尽（`DEMO_GLOBAL_DAILY_TOKEN_BUDGET`）；`details.scope=global_daily_tokens`，含 `limit`、`used`、`tokens_in`、`tokens_out`、`day`、`resets_at`、`retry_after_seconds`；响应头 `Retry-After` |
| 429 | `count_quota_exceeded` | 数量配额超限（CAP-10a）；`details` 含 `scope`（`projects`/`apps`/`versions`/`assets`）、`limit`、`used`、`retry_hint`；中文可操作提示 |
| 429 | `build_quota_exceeded` | 每日构建次数/并发构建/排队草稿超限（CAP-10a）；`details` 含 `scope`（`daily_builds`/`active_builds`/`queue_full`）、`limit`、`used`、`retryable=true`、`retry_after_seconds`（`daily_builds` 另有 `reset_at`）；API 预检响应头 `Retry-After`（手动编辑按将新增一个草稿 `used+1` 判 queue_full）；worker 侧写入 `builds.error` / `tickets.mandate.error` |
| 429 | `runtime_quota_exceeded` | 运行时 owner 每日 UTC CPU-秒配额耗尽（CAP-10c 服务层已实现；`QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER`，0 关闭）；`details` 含 `scope=owner_daily_cpu_seconds`、`limit`、`used`、`reset_at`、`retryable=true`、`retry_after_seconds`；响应头 `Retry-After`；拒绝前写 `quota_rejected` warning（HTTP 路由待 #166 接入） |
| 500 | `internal_error` | 未预期服务端错误 |
| 502 | `upstream_error` / `skill_fetch_failed` / `connector_auth_failed` | 外部 LLM/MCP/AIGC/GitHub/连接器调用失败（有结构化细节时降级为领域错误/卡片） |
| 503 | `provider_not_configured` / `connector_unavailable` / `service_unavailable` | 系统默认 Provider 缺失、连接器未配置（Composio 缺 `COMPOSIO_API_KEY` 或 Composio REST 网络/非 2xx 失败，W9-C）、依赖不可用（含 `/health/ready` 503） |

> 契约：任何新错误码先在本表登记，再进入代码；错误文案不泄露密钥、内部路径/堆栈、其他租户信息。
>
> **CAP-10c 运行时说明**：`runtime_waking` / `runtime_unavailable`（503 + `Retry-After`）是 #166 HTTP 路由的计划映射，当前服务层返回 `RuntimeRequestResult(state, ready, retryable, retry_after_seconds)` 而不抛 HTTP 错误；`runtime_quota_exceeded` 已由服务层 `AppError` 抛出（HTTP 接入 #166）。运行实例状态机、锁序、watchdog 与清理钩子见 [`../engineering/limits.md`](../engineering/limits.md) §11。

## 3. 枚举汇总

### 项目与 Issue

| 枚举 | 取值 |
|---|---|
| `Project.status` | `in_progress` / `awaiting_confirm` / `completed` / `draft` |
| `Project.priority` | `P0` / `P1` / `P2` / `P3` |
| `Issue.status` | `todo` / `in_progress` / `in_review` / `done`（blocked 为派生字段） |
| `Issue.priority` | `low` / `medium` / `high` |
| `Issue.assignee_type` | `agent` / `owner` / `none` |
| `Issue.source`/事件来源 | `home` / `chat` / `schedule` / `webhook` / `connector` / `issue` / `dependency` / `manual` / `watchdog` |
| `AcceptMode` | `observe` / `auto` |
| `MemoryFile` | `instructions` / `notes` / `progress` / `reported` |

### 会话、消息与卡片

| 枚举 | 取值 |
|---|---|
| `Conversation.status` | `active` / `archived` |
| `Message.role` | `user` / `bot` / `system` |
| `Message.status` | `queued` / `processing` / `completed` / `failed` / `cancelled`（Bot 流式回复：`processing` → `completed` 或 `failed`；其余 Bot/系统消息创建即 `completed`） |
| `Decision.outcome`（Milo 决策） | `accept` / `ignore` / `stop` / `would_accept` / `clarify`（`clarify` 不接单、不建 Issue/Ticket，回复 1–3 个澄清问题；反馈 `correction.outcome` 同枚举） |
| `Decision.mode` | `observe` / `auto` |
| `Card.kind` | `approval` / `question` / `preview` / `eval_report` / `connector_auth` / `tool_result` / `schedule_created` / `system_problem` / `suggestion_chips` / `decision` |
| `Card.state` | `pending` / `answered` / `completed` / `dismissed` / `expired` / `cancelled` |
| `Request.kind` | `approval` / `question` / `oauth` |
| `Request.status` | `pending` / `answered` / `expired` / `cancelled` |
| `Request action`（respond） | `approve` / `deny` / `always_allow` / `answer` / `complete` / `cancel` |

### 工单与版本

| 枚举 | 取值 |
|---|---|
| `Ticket.stage` | `queued` / `working` / `awaiting_answer` / `awaiting_review` / `blocked` / `failed` / `done` |
| `Ticket.outcome` | `delivered` / `stopped` / `failed` / `null` |
| `Ticket.source_type` | `home` / `chat` / `schedule` / `webhook` / `connector` / `issue` / `dependency` / `manual` / `watchdog` |
| `Version.status` | `draft` / `verified` / `failed` |
| `Version.source_type` | `chat` / `issue` / `restore` / `system` / `manual_edit` |
| `Version.branch` 正则 | `^[a-z0-9][a-z0-9._/-]{0,63}$` |
| `Build.status` | `pending` / `running` / `passed` / `failed` |
| `RuntimeInstance.state`（CAP-10c） | `sleeping` / `waking` / `running` / `stopping` / `failed` / `wake_failed`；`tier` ∈ `L3` / `L4`（迁移 `0010_runtime_lifecycle`；状态迁移/重试语义见 `limits.md` §11） |
| `RuntimeInstance` 约束（CAP-10c） | 一应用一行（`uq_runtime_instances_project_id`，每应用最多 1 副本）；持久化 `idle_deadline`、`last_active_at`、`wake_started_at`、`wake_attempts`、`failure_reason`、`started_at`、`stopped_at`、`max_run_seconds`、`cpu_seconds_used`、`usage_day`、`version_id` |

### 画布、资产与 Provider

| 枚举 | 取值 |
|---|---|
| `Canvas.item_type` | `version` / `preview` / `card` / `bot` / `signal`（P1，本版创建 422） / `asset` |
| `Canvas.edge_type`（派生） | `version_parent` / `preview_version` / `asset_version` / `card_ticket` / `bot_ticket` |
| `Asset.kind` | `image` / `video` / `audio` / `text` / `other` |
| `Asset.source` | `upload` / `aigc` / `app` |
| `Asset.status` | `pending` / `processing` / `ready` / `failed` / `archived` |
| `AssetJob.type` | `upload_process` / `generate_image` / `generate_video` |
| `AssetJob.status` | `queued` / `running` / `succeeded` / `failed` / `cancelled` |
| `Provider.kind` | `llm` / `media` |
| `Provider.scope` | `system` / `owner` |
| `Provider.adapter` | Agno 原生适配名（如 `deepseek`、`openai`、`anthropic`、`gemini`、`groq`、`mistral` 等）或 `openai_like`；media 为 `mock` / 验收阶段真实 adapter |
| `ConnectorAccount.status` | `connected` / `pending` / `error` / `disconnected` |
| `ToolGrant.kind` | `connector` / `media` |
| `ToolGrant.write_policy` | `approval` / `deny` |
| `Tool kind` | `read` / `write` |
| `Schedule` | `cron` 5 段；`timezone` IANA；无 executor 字段（默认 Milo） |

### Eval 与反馈

| 枚举 | 取值 |
|---|---|
| `EvalSuite.kind` | `triage` / `judge` / `build` / `concierge` / `connector` |
| `EvalSuite.status` | `ready` / `planned` |
| `EvalRun.status` | `queued` / `running` / `succeeded` / `failed` / `cancelled` |
| `EvalCase.result` | `pass` / `fail` / `uncertain` |
| `EvalDisagreement.status` | `open` / `resolved` |
| `Feedback.target_type` | `version` / `decision` / `message` / `card` |
| `Feedback.verdict` | `up` / `down` / `override` / `resolved` |

### SSE 事件类型

| 分组 | 事件 |
|---|---|
| 连接与控制 | `hello` · `resync` · `system.notice` |
| 项目 | `project.updated` |
| Issue | `issue.created` · `issue.updated` · `issue.dispatched` · `issue.dependencies.updated` |
| 会话与消息 | `conversation.created` · `conversation.updated` · `conversation.team.updated` · `message.created` · `message.delta` · `message.updated` |
| 工单与运行 | `ticket.created` · `ticket.updated` · `assignment.created` · `assignment.updated` · `run.step` · `bot.status` |
| 卡片与请求 | `card.created` · `card.updated` · `request.created` · `request.updated` |
| 版本 / 预览 / 发布 | `version.created` · `version.updated` · `version.restored` · `preview.updated` · `build.updated` · `publish.updated` |
| 资产与画布 | `asset.created` · `asset.updated` · `asset_job.created` · `asset_job.updated` · `canvas.updated` |
| Agent / 定时 | `agent.updated` · `schedule.created` · `schedule.updated` · `schedule.deleted` |
| 收件箱 / 决策 / Eval | `inbox.created` · `decision.created` · `eval.updated` · `feedback.created` |

payload 见 [10-events-sse.md](10-events-sse.md)。

## 4. 校验与权限速查

| 资源/操作 | 规则 |
|---|---|
| 所有 Owner API | Cookie 必须有效；修改请求 Origin 必须为工作台 origin；资源必须属于 owner；跨 owner 返回 404/403（不得泄露存在性） |
| 应用数据 API | Host 必须匹配 namespace；无 Cookie；`client_id`/key 校验；每 client 256 key/64KB value；单次 batch ≤50 |
| 文件路径 | 沙箱/版本文件均为相对路径，禁止 `..`/绝对路径/空/反斜杠；URL 路径参数要 encode |
| 请求体大小 | 应用层未统一强制 1MB JSON 请求体上限；各端点自有上限（webhook 64KB、app state 单值 64KB、资产上传默认 25MB、画布/skills 各自限制） |
| 文本长度 | 消息 32,000 字符；项目 description 4000；Issue title 200 / description 20,000 / checklist 项 500 / 标签 ≤20×32 / estimate ≤1000；Agent instructions 32,000；schedule instruction 4000；memory 64KB；`note` 4000；AIGC prompt 4000；反馈 `correction` ≤4KB |
| 上传 | MIME 白名单；50MB 上限按部署（默认 25MB）；拒绝 SVG/HTML/JS；图片重编码/去 EXIF；媒体不入 PostgreSQL |
| 画布 | `base_revision` 必填；item_type P0 5 种；node `(project_id,item_type,ref_id)` 唯一；坐标/宽高/缩放范围见 06 |
| 版本/发布 | 只有 verified 版本可预览/发布/恢复/成为 head/current；发布要求 entry_route ∈ pages；slug 全局唯一且首次发布后锁定 |
| 连接器/Provider | owner 账号 + 工具白名单；默认拒绝；写/付费工具默认审批；`api_key_ref` 仅引用 owner 可见 Secret（禁止 `SYSTEM_LLM_API_KEY` 与环境提供的运维 ref）；owner `base_url` 拒绝 loopback/私网/链路本地/元数据（`invalid_base_url`）；system provider 只读；无明文 key |
| 定时/Webhook | 仅 owner 可管理；Webhook 入站 HMAC + 时间戳 + 幂等；内容按不可信数据处理；不直接执行工具 |
| Eval/反馈 | 目标必须属于项目/owner；suite 必须 ready；门禁阈值未实测前不得声称已达标 |
