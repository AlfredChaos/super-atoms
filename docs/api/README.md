# Super Atoms API 契约

> **契约版本**：v1.0 · 2026-12-28（已按实现核对，W7-DOCS）  
> **对应架构**：[ARC42 + C4](../architecture/README.md) v1.7、ADR-0001–0021  
> **状态**：已实现并与代码对齐（2026-12-28 W7-DOCS 核对，范围与方法见 [`../engineering/docs-audit.md`](../engineering/docs-audit.md)）；路径统一用 `/api` 前缀（无 `/v1` 路径段；破坏性变更走新路径/字段弃用流程）。OpenAPI 由 FastAPI 生成（`app.main:app`），与本文档集保持一致。

## 1. 服务地址与 Host 路由

| 用途 | 地址 | 说明 |
|---|---|---|
| 工作台 / API / SSE | `https://super-atoms.example.com` | `/api/*`、`/health/*`；`sa_owner` Cookie 仅在此域 |
| 预览 | `https://pv-<preview_slug>.example.com` | 按版本 dist 返回；`/api/apps/{namespace}/state`；`preview_slug` 随机不可枚举 |
| 已发布应用 | `https://<slug>.example.com` | 按项目 `published_version_id` 返回；`/api/apps/{namespace}/state` |
| 应用数据 | `/api/apps/{namespace}/state` | **Host 必须匹配 namespace**（`pv-*` 或 slug）；无 owner Cookie |
| 预览/发布页面 | `GET /{path}`（应用 Host） | SPA fallback 到 `index.html`；index `Cache-Control: no-store`；PWA manifest/SW `no-cache`（见 [09](09-apps-runtime.md)） |
| 内部沙箱 | `http://builder-sandbox:PORT/internal/build-and-verify` | 仅集群内 NetworkPolicy 可达，不公网暴露（见 [11-internal-sandbox.md](11-internal-sandbox.md)） |

**开发/联调**：默认同 Host 路由；本地可用 `Host` 头或 `PUBLIC_BASE_URL` 配置；`/api/apps/{namespace}/state` 要求 Host 对应 namespace（避免工作台域跨应用读写）。

## 2. 认证与信任边界

| 调用方 | 认证方式 | 说明 |
|---|---|---|
| Owner API（`/api/*` 除公开项） | `sa_owner` Cookie | `HttpOnly; Secure; SameSite=Lax; Path=/`，**不设 Domain（host-only）**；`POST /api/session/bootstrap` 首访下发；服务端只存 SHA-256 hash；页面 JS 不可读；应用子域收不到 |
| 修改类 Owner 请求 | Cookie + `Origin`/`Referer` 校验 | `POST/PUT/PATCH/DELETE` 校验来源为工作台 origin（与 SameSite=Lax 共同防 CSRF）；不满足 403 `invalid_origin` |
| 公开应用数据 API | 无 Cookie；`namespace` + `client_id` | namespace 由 Host 决定；`client_id` 由应用 SDK 生成并保存在应用 localStorage；无 owner 权限 |
| 入站 Webhook | 端点 HMAC 签名 | `X-Super-Atoms-Timestamp` + `X-Super-Atoms-Signature`；secret 创建时显示一次（见 07） |
| 内部沙箱 | 集群内 NetworkPolicy（无公网入站） | 不挂业务 Secret、不连 DB；只接受 worker 调用；见 11 |
| 健康检查 | 无认证 | `GET /health/live`、`GET /health/ready`；ready 失败返回 503 |

**首访顺序**：浏览器加载 → `POST /api/session/bootstrap`（幂等）→ 设置 Cookie 并返回默认项目/内置技能/系统 Provider 状态 → 后续所有请求带 Cookie。无痕窗口每次获得全新 owner，不继承其他浏览器的数据。具体规范见 [ADR-0016](../adr/0016-anonymous-owner-bootstrap.md)。

## 3. 通用约定

### 3.1 请求与响应

- JSON UTF-8；请求 `Content-Type: application/json`（上传为 `multipart/form-data`）；响应为 JSON（SSE / 应用静态文件 / 二进制媒体除外）。
- ID 为 UUID 字符串（`projects.key`、`issues.key` 除外）；时间为 RFC 3339 UTC（如 `2026-12-28T04:15:00Z`）。
- 分页列表响应统一 `{"items": [...], "next_cursor": "..." | null}`；查询参数 `limit`（默认 50，最大 200）、`cursor`（上一页 `next_cursor`）。少数枚举型列表（如 `AgentListResponse`、`WebhookListResponse`、`OwnerSkillListResponse`、`ProviderListResponse`、`NeedsYouResponse` 等）只返回 `{"items": [...]}`（部分附带 `count`/`kind` 等元数据），不提供 `next_cursor`；具体字段以各端点与 OpenAPI 为准。
- 单个资源直接返回对象；创建返回 201 + 资源（异步返回 202 + `job_id`/`event_id` 等）。
- 路径参数写作 `{project_id}` 等；实际 URL 用真实 UUID/字符串。所有项目作用域资源都要校验 owner；跨租户返回 404（避免枚举）或 403（明确权限拒绝）。
- 所有响应带 `X-Request-Id`；错误响应 JSON 包含 `error.code`、`error.message`、`error.details?`、`request_id`。

### 3.2 错误格式

```json
{
  "error": {
    "code": "validation_error",
    "message": "attachment_ids[0] is not ready",
    "details": {"field": "attachment_ids[0]", "asset_status": "pending"}
  },
  "request_id": "req_01J..."
}
```

错误码 / HTTP 状态全集见 [12-errors-enums-schemas.md](12-errors-enums-schemas.md)。OpenAPI 为全部 `/api/*` 路由统一声明公共错误响应 `401/403/404/409`（`ErrorEnvelope`），并按端点补充 `400/413/415/416/422/429/503` 与动态成功码（`201/202/302`、资产下载 `206/304/416`）；二进制响应声明为 `*/*`（下载）/ `image/*`（缩略图），SSE 声明为 `text/event-stream`。常见：

| HTTP | code | 场景 |
|---|---|---|
| 400 | `bad_request` | 参数格式错误 |
| 401 | `unauthenticated` | 无有效 owner Cookie |
| 403 | `forbidden` / `invalid_origin` | 越权 / 修改请求 Origin 不匹配 |
| 404 | `not_found` | 资源不存在或跨 owner |
| 409 | `conflict` / `canvas_revision_conflict` | 已存在、状态冲突、幂等冲突、画布乐观锁冲突 |
| 413 | `payload_too_large` | 请求体或上传超限 |
| 415 | `unsupported_media_type` | 上传类型不在白名单 |
| 422 | `validation_error` | 字段校验失败 |
| 429 | `rate_limited` | API / 消息 / Webhook / SSE 限流 |
| 429 | `token_budget_exceeded` / `global_token_budget_exceeded` | 每日 token 预算耗尽 |
| 500 | `internal_error` | 未预期错误 |
| 502 | `upstream_error` | 上游服务（模型 / MCP / 沙箱）失败 |
| 503 | `provider_not_configured` / `service_unavailable` | 系统 Provider 未配置 / 依赖不可用 |

### 3.3 幂等与并发

- 副作用 POST 支持 `Idempotency-Key` 请求头（同一 owner + 路由 + key 在 24h 内返回同一响应）；同时领域层有自己的去重键（如消息 `chat:{message_id}`、Inbox `dedupe_key`、请求回答按 `request.id`）。
- 画布写入必须带 `base_revision`（乐观锁）；不匹配返回 `409 canvas_revision_conflict`，客户端重取 `GET /canvas` 后重试。
- 请求回答（`POST /requests/{id}/respond`）幂等：同请求同一回答返回 200（`idempotent: true`）；已回答后不同答案返回 409 `request_already_answered`；过期 410 `request_expired`。
- 消息/版本/发布状态只能通过领域命令推进；客户端不得通过 PATCH 直接改内部状态字段。

### 3.4 分页、过滤与排序

- 列表默认按 `created_at DESC`（时间线/消息可按 `queue_order`/`seq ASC`，文档逐项说明）。
- 游标不透明；不要解析 `cursor`。
- 时间过滤用 `since`/`until`（RFC3339）；资源过滤参数逐端点列出。

### 3.5 工程性限制（配置项可调；非产品配额）

| 项 | 默认 | 说明 |
|---|---|---|
| JSON 请求体 | 未统一强制 | 应用层未设全局 1 MB 上限；各端点自有上限（Webhook 64KB、app state 单值 64KB、资产上传默认 25MB、画布/skills 各自限制） |
| 用户消息内容 | 32,000 字符 | 超过 422 `message_too_long` |
| 单会话队列 | 20 条 | 超过 409 `message_queue_full` |
| 单消息附件 | 4 个 | 仅同项目 ready 资产；见 03 |
| 上传单文件 | 25 MB（T0 校准） | 图片 PNG/JPEG/WebP/GIF、视频 MP4/WebM、音频 MP3/WAV、文本/Markdown；拒绝 SVG/HTML/JS |
| 构建/验证 | 文件 ≤200 / ≤2 MB；dist ≤10 MB / ≤500 文件；120s | 见 11 |
| 应用数据 | 单 key ≤64 KB；单 app/client 256 keys；batch ≤50 ops | 见 09；超限 413 |
| SSE 保留 | 每项目至少 1,000 条/7 天 | 超期重连发 `resync`（见 10） |
| HTTP 限流 | owner 300 次/60s；IP 600 次/60s（`RATE_LIMIT_*` 可调） | 只计 `/api/*`；超限 429 `rate_limited` + `Retry-After`；进程内实现（单 web 副本），多副本需共享存储 |
| 发消息限流 | owner 30 次/60s；会话 20 次/60s | 在通用 API 之外叠加；另受单会话队列 20 条（409 `message_queue_full`）约束 |
| Webhook 入站限流 | 端点 60 次/60s；IP 120 次/60s | 先限流后读 body |
| SSE 并发连接 | 每 owner 10 条 | 超额 429 `rate_limited`（`scope=sse_connections`） |
| Agent run 并发 | owner 2 个；全局 worker 进程 4 个 | 超限不失败：ticket 保持 queued，5s 后延迟重投（`RATE_LIMIT_MAX_ACTIVE_RUNS_*`） |
| 每日 token 预算 | owner 5,000,000；全站 50,000,000（UTC 日，`tokens_in+tokens_out`） | `policy.daily_token_budget` 可覆盖 owner 默认值；运行前检查返回 429 `token_budget_exceeded` / `global_token_budget_exceeded`；完成后 `token_usage_daily` 原子累加；详见 `docs/engineering/limits.md`（`quota_enforcement="enforced"`） |

## 4. 文档目录与端点索引

| 文件 | 范围 | 主要端点（前缀） |
|---|---|---|
| [01-auth-session.md](01-auth-session.md) | 健康检查、首访 bootstrap、会话、首页 | `/health/live`、`/health/ready`、`/api/session/bootstrap`、`/api/session`、`/api/home`、`/api/home/messages` |
| [02-projects-issues.md](02-projects-issues.md) | 项目、项目概要、策略/记忆、Issue/依赖/派发 | `/api/projects`、`/api/projects/{pid}/issues`、`/api/issues/{iid}`、`/api/projects/{pid}/policy`、`/api/projects/{pid}/memory`、`/api/projects/{pid}/needs-you` |
| [03-conversations.md](03-conversations.md) | 会话、消息队列、停止、附件、团队、卡片/请求 | `/api/projects/{pid}/conversations`、`/api/conversations/{cid}`、`/api/conversations/{cid}/messages`、`/api/messages/{mid}`、`/api/conversations/{cid}/stop`、`/api/cards/{card_id}`、`/api/requests/{rid}` |
| [04-agents-skills.md](04-agents-skills.md) | Agent 配置、技能市场/安装/绑定、工具授权 | `/api/projects/{pid}/agents`、`/api/agents/{aid}`、`/api/skills/*`、`/api/agents/{aid}/tool-grants` |
| [05-versions-preview-publish.md](05-versions-preview-publish.md) | 版本、文件/差异、恢复、预览链接、发布/下线 | `/api/projects/{pid}/versions`、`/api/versions/{vid}`、`/api/projects/{pid}/versions/{vid}/restore`、`/api/projects/{pid}/publish` |
| [06-canvas-assets.md](06-canvas-assets.md) | World Canvas、画布分组/视口、资产、AIGC job | `/api/projects/{pid}/canvas`、`/api/projects/{pid}/assets`、`/api/assets/{aid}`、`/api/asset-jobs/{jid}` |
| [07-providers-connectors-automations.md](07-providers-connectors-automations.md) | Provider Registry、连接器账号/OAuth、定时、Webhook 管理/入站、Inbox/Ticket/Decision 控制台、Outbox、Look around | `/api/providers/*`（`kind=llm` 或 `kind=media`）、`/api/settings/llm`、`/api/connectors/*`、`/api/projects/{pid}/schedules`、`/api/webhooks/{wid}`、`/api/projects/{pid}/tickets`、`/api/projects/{pid}/outbox-messages`、`/api/projects/{pid}/look-around` |
| [08-eval-feedback.md](08-eval-feedback.md) | Eval 2.0 套件/运行/报告/分歧、反馈 | `/api/eval/*`、`/api/projects/{pid}/feedback` |
| [09-apps-runtime.md](09-apps-runtime.md) | 公开应用 Host 路由、atomsdb API/SDK、持久化 | `/api/apps/{namespace}/state*`、`/sdk.js` |
| [10-events-sse.md](10-events-sse.md) | 项目 SSE 事件流、事件目录、重放/重同步 | `/api/projects/{pid}/events` |
| [11-internal-sandbox.md](11-internal-sandbox.md) | Worker → builder-sandbox 内部 HTTP 契约 | `/internal/build-and-verify` |
| [12-errors-enums-schemas.md](12-errors-enums-schemas.md) | 错误码、枚举、公共 Schema、字段约束 | 全部 |

## 5. 数据所有权与安全边界（API 视角）

- **Owner 资源**：`projects`、`issues`、`conversations`、`messages`、`cards`、`requests`、`versions`、`assets`、`canvas`、`schedules`、`webhooks`、`eval` 等全部以 `owner_token_hash` 校验；查询必须项目/owner 过滤。
- **Owner 级配置**：`provider_configs`（owner 可加但 `api_key_ref` 只能引用运维 Secret）、`connector_accounts`、`owner_skills`、默认项目。`provider_configs.scope=system` 对 owner 只读。
- **项目级 Agent**：创建项目时克隆 Milo/Nova/Pip/Scout；`conversation_agents` 只是会话可调度子集；自定义 Agent 为 P1（不在本版端点内，见 §6）。
- **应用访客**：只可访问匹配 Host 的 `/api/apps/{namespace}/state*` 和静态 dist；不可访问任何 `/api/projects/*`、连接器、定时器、设置；应用响应无 `sa_owner` Cookie。
- **Agent 工具**：路线 A：项目 Agent × `agent_tool_grants`（`connector`/`media`）；无 grant 即不可见；写/付费工具默认 `approval`；审计 `tool_calls`。路线 B：无（P0 不支持任意代码/自定义工具）。
- **上传文件**：`POST /projects/{pid}/assets` 后进入 `assets`；消息附件只可引用同项目 `ready` 资产；画布节点删除不影响资产本体；被 `version_assets` 引用的资产只能归档。

## 6. 本版范围与后续接口

**本版（P0）**：上表全部端点 + SSE + 公开应用数据 + 内部沙箱。  
**P1（预留，不保证本版实现）**：`POST/PATCH/DELETE /api/projects/{pid}/agents`（用户自定义 Agent 最小形态，需 feature flag）、自定义域名、真实 AIGC provider 配置/额度、页面交互冒烟、外部 A2A 适配、connector 单项同步等。P1 端点发布时会单独以 `x-feature: p1` 标记；当前客户端不得依赖。

## 7. 契约验证清单（实现后）

- FastAPI OpenAPI 与本目录端点/字段/枚举比较，无未记录差异。
- 所有修改型 API 带 Cookie + Origin 校验；越权测试（A 访问 B）全部 404/403。
- 公开应用 `/api/apps/{namespace}/state` 仅在匹配 Host 可访问；无 `sa_owner` Cookie；预览/发布命名空间隔离。
- SSE 断线重放/`resync`、消息队列顺序、STOP、版本恢复/发布、首访 bootstrap 的测试通过（见架构质量场景 Q11–Q14）。

## 8. 原型/架构功能覆盖核对

| 原型 / 架构能力 | 对应 API 分册 | 覆盖端点示例 |
|---|---|---|
| 首访无痕 / 默认项目 / 首页输入 | 01 | `POST /session/bootstrap`、`GET /home`、`POST /home/messages` |
| 项目列表/新建/概要/默认项目；策略/记忆/Needs you | 02 | `GET/POST /projects`、`GET /projects/{id}/overview`、`GET /needs-you`、`GET/PATCH /policy`、`GET/PUT /memory/*` |
| Issue 看板/DAG/抽屉/新建/依赖/派发 | 02 | `GET/POST /projects/{id}/issues`（`view=board` / `view=dag`）、`PATCH /issues/{id}`、`POST/DELETE /issues/{id}/dependencies`、`POST /issues/{id}/dispatch` |
| 中间聊天多会话/团队/队列/停止/附件 | 03 | `GET/POST /projects/{id}/conversations`、`POST /conversations/{id}/messages`、`PATCH/DELETE /messages/{id}`、`POST /conversations/{id}/stop`、`GET/PUT /conversations/{id}/team` |
| 卡片/审批/提问/OAuth 请求 | 03 | `GET /projects/{id}/cards`、`POST /cards/{id}/actions`、`POST /requests/{id}/respond` |
| Agent 配置（提示词/模型/工具 grants/技能绑定） | 04 | `GET/PATCH /agents/{id}`、`GET/PUT /agents/{id}/tool-grants`、`PUT /agents/{id}/skills` |
| 技能市场/我的技能库/移除级联 | 04 | `GET /skills/catalog`、`POST /skills/catalog/{id}/install`、`GET/DELETE /skills/installed/*` |
| 版本卡/逻辑树/文件视图/diff/恢复 | 05 | `GET /projects/{id}/versions`、`GET /versions/{id}/files/*`、`GET /versions/{id}/diff`、`POST /projects/{id}/versions/{vid}/restore` |
| 预览/分享/页面选择/发布/更新线上/下线 | 05 | `POST/DELETE /versions/{vid}/preview-link`、`GET/POST /projects/{id}/publish`、`POST /projects/{id}/unpublish` |
| World Canvas 节点/派生边/分组/视口 | 06 | `GET /projects/{id}/canvas`、`PATCH /canvas/viewport`、`POST/PATCH/DELETE /canvas/nodes/*`、`POST/PATCH/DELETE /canvas/groups/*` |
| 上传/AIGC/资产节点/缩略图/引用/归档/任务重试 | 06 | `POST/GET /projects/{id}/assets`、`GET /assets/{id}/content`、`GET /assets/{id}/thumbnail`、`POST /projects/{id}/assets/generate`、`GET /asset-jobs/{id}`、`POST /asset-jobs/{id}/retry`、`POST /asset-jobs/{id}/cancel` |
| Provider Registry（LLM/媒体）、测试连接、默认 Provider | 07 | `GET/POST /providers`、`PATCH/DELETE /providers/{id}`、`POST /providers/{id}/test`、`POST /providers/{id}/set-default`、`GET/PUT /settings/llm` |
| 连接器账号 OAuth/verify/断开 + Agent grants | 07 + 04 | `GET /connectors/toolkits`、`GET/POST /connectors/accounts/*`、`GET /connectors/oauth/callback`、`/agents/{id}/tool-grants` |
| 定时/预览 cron/run-now；Webhook 管理/入站签名 | 07 | `/projects/{id}/schedules*`、`/schedules/{id}/run-now`、`/schedules/preview`、`/projects/{id}/webhooks*`、`POST /webhooks/{id}` |
| 控制台 Inbox/Ticket/Decision/停止/重试 | 07 | `GET /projects/{id}/inbox-events`、`GET /projects/{id}/tickets`、`GET /tickets/{id}`、`POST /tickets/{id}/stop`、`POST /tickets/{id}/retry`、`GET /projects/{id}/decisions` |
| Eval 2.0 套件/运行/报告/取消/分歧/门禁概览 | 08 | `/eval/suites`、`POST/GET /eval/runs*`、`GET /eval/runs/{id}/report`、`GET/POST /eval/disagreements*`、`GET /eval/summary` |
| 版本/消息/Decision 人工反馈 | 08 | `POST /projects/{id}/feedback`、`POST /projects/{id}/decisions/{did}/feedback` |
| 公开应用 + atomsdb 写入/刷新持久化 | 09 | `GET/PUT/DELETE /api/apps/{namespace}/state/*`、`POST .../state/batch`、`GET /sdk.js` |
| 实时状态/队列/卡片/画布/发布事件 | 10 | `GET /api/projects/{id}/events` + 事件目录 |
| 沙箱构建/页面验证内部契约 | 11 | `POST /internal/build-and-verify` |
| 通用错误/枚举/限制/权限校验 | 12 | 全部 |
