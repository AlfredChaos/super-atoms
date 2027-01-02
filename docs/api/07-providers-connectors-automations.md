# 07 · Provider Registry、连接器、定时、Webhook 与控制台

> 相关：ADR-0006、ADR-0008、ADR-0016、04 §6.4 / §6.5 / §6.13。Provider、连接器账号、定时任务与 Webhook 只对 owner 生效；已发布应用/匿名访客不可调用。

## 1. Provider Registry（LLM / 媒体）

### ProviderConfig

```json
{
  "id": "pc_...",
  "kind": "llm",
  "scope": "owner",
  "is_default": true,
  "adapter": "openai_like",
  "label": "DeepSeek",
  "base_url": "https://api.deepseek.com",
  "api_key_ref": "SYSTEM_LLM_API_KEY",
  "default_model": "deepseek-flash",
  "params": {},
  "capabilities": {"tool_calling": true, "structured_output": true, "streaming": true, "vision": false},
  "enabled": true,
  "read_only": false,
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:00:00Z"
}
```

- `kind ∈ {llm, media}`；`scope ∈ {system, owner}`；`system` 配置只读（`read_only:true`），由启动/迁移从环境变量 seed（ADR-0016）；`media` 的 capabilities 示例 `{"image": true, "video": true}`。
- `api_key_ref` 是**Secret 引用名**，不是 key 本身；API 不返回明文 key，也不接受 `api_key` 字段（P0）。owner scope 只能引用 owner 可见的引用名（见 `GET /api/providers/secret-refs`），不能引用 `SYSTEM_LLM_API_KEY`、配置的系统 ref 或任何当前由环境提供的运维 Secret；system scope（seed 行）仍可使用运维 Secret。`adapter`：LLM 用 Agno 原生适配名或 `openai_like`（OpenAI-compatible；需 `base_url`）；媒体用 `mock`/验收阶段真实 adapter。`kind=media` 且 `adapter=mock` 时 `api_key_ref` 可省略或为空字符串（mock 不调用任何 Provider secret，响应返回 `""`）；LLM 与真实媒体 adapter 仍必须提供白名单内的引用名。
- owner scope 的 `base_url` 只接受公网目标：校验拒绝 loopback、私网（`10/8`、`172.16/12`、`192.168/16`）、链路本地/云元数据（`169.254.169.254`、`fe80::/10`）、保留/多播/未指定地址（`0.0.0.0`、`::1`、`fc00::/7` 等）以及解析后落入这些地址的主机名；非本地 `http` 仍被拒绝（仅 https）。私网/loopback/元数据等拒绝返回 **422 `invalid_base_url`**。运行时构建模型前会再次校验 owner Provider 的目标地址与密钥引用。
- 解析顺序（服务端 `agent_runtime/models.py`）：Agent `model_config.provider_config_id` → owner 该 kind 默认 → system 该 kind 默认 → 错误 `provider_not_configured`。`GET /api/providers` 中 system 条目对 owner 只读可见。
- `params` 可包含 `extra_headers` 或 `default_headers`（值均为字符串的对象），构建模型时传给 Agno 适配器；字符串值 `"!uuidgen"` 会替换为每进程复用的 UUID4（数据库/响应中仍是字面量，进程重启后变化）。敏感头（`Authorization`、`API-Key`、`Cookie` 等）被拒绝，密钥只能通过 `api_key_ref`/Secret 提供；system 默认 Provider 的 `extra_headers` 来自 `SYSTEM_LLM_EXTRA_HEADERS`（JSON 对象，详见 `docs/implementation/deploy.md` §3.1）。

### `GET /api/providers`

查询：`kind=llm|media`（默认 `llm`）。返回当前可用的 system + owner 配置：

```json
{
  "kind": "llm",
  "items": [ProviderConfig],
  "system_default_provider_id": "sys_deepseek",
  "owner_default_provider_id": null
}
```

### `GET /api/providers/secret-refs`

返回 owner scope 允许引用的 Secret 名称（不返回值）。owner 视角**不暴露**系统/运维 Secret：`SYSTEM_LLM_API_KEY`、配置的系统 ref 以及任何当前由环境提供的 `BASE_SECRET_REFS` 均被排除：

```json
{"items":[{"ref":"OPENAI_API_KEY","configured":false,"kind":"llm"},{"ref":"DEEPSEEK_API_KEY","configured":false,"kind":"llm"}]}
```

`configured:false` 的 ref 可用于创建配置但运行会失败（不推荐）；owner 不可读取服务端环境中的运维密钥，系统默认 Provider 仍由 system scope 使用运维 Secret。

### `POST /api/providers`

创建 owner 级 Provider 配置。

```json
{
  "kind": "llm",
  "label": "My OpenAI-compatible",
  "adapter": "openai_like",
  "base_url": "https://api.example.com/v1",
  "api_key_ref": "OPENAI_API_KEY",
  "default_model": "gpt-4.1-mini",
  "params": {},
  "capabilities": {"tool_calling": true, "structured_output": true, "streaming": true, "vision": false},
  "enabled": true
}
```

- `kind` 默认 `llm`；`label` 1–80；`adapter` 必填；`openai_like` 需要 `base_url`（owner scope 仅 https 公网目标；loopback/私网/链路本地/元数据/保留地址返回 **422 `invalid_base_url`**）；`api_key_ref` 必须在 `/secret-refs` 返回的 owner allowlist 中（不能引用 `SYSTEM_LLM_API_KEY` 或环境提供的运维 ref，否则 **422 `invalid_api_key_ref`**；`kind=media` 且 `adapter=mock` 可省略或传空字符串，其它情况必填）；`default_model` 必填；`capabilities` 缺省按 adapter 默认，但必须显式声明 `tool_calling` 与 `structured_output`（系统默认必须两者 true；owner 配置不满足则运行前拒绝）；`params` ≤4KB。
- **201** ProviderConfig（`scope:"owner"`, `read_only:false`, `is_default:false`）。

### `GET /api/providers/{provider_id}`

返回 ProviderConfig（own 或 system 只读）；404 `provider_not_found`、403/404 跨 owner 统一 404。

### `PATCH /api/providers/{provider_id}`

仅 owner scope；可改 `label`、`base_url`、`api_key_ref`、`default_model`、`params`、`capabilities`、`enabled`。系统配置返回 **403 `system_provider_read_only`**。不改变 `kind`/`scope`；修改后 `revision` 不适用（下次 run 重新解析）。返回更新后的 ProviderConfig。

### `DELETE /api/providers/{provider_id}`

仅 owner scope。若被任一 Agent `model_config.provider_config_id` 引用、或被 `agent_tool_grants(kind=media)` 引用、或是 owner 默认 → **409 `provider_in_use`**；否则删除并 **200** `{"deleted": true, "id": "pc_..."}`。system 配置 403。

### `POST /api/providers/{provider_id}/test`

发起最小模型测试（LLM：极短 completion/结构化测试；媒体：adapter 支持则测试，mock 恒成功）。可带 `{"model": "..."}` 覆盖默认模型。**200**：

```json
{"ok": true, "latency_ms": 1234, "adapter": "openai_like", "model": "deepseek-flash", "error": null}
```

测试失败也返回 200 `{ok:false, error:{code, message}}`（不抛 5xx，除非内部错误）；不记录完整 prompt/密钥。

### `POST /api/providers/{provider_id}/set-default`

仅 owner scope；把该 Provider 设为 owner 对应 `kind` 的默认；**200** ProviderConfig（`is_default:true`，同 kind 原默认置 false）。system scope 返回 403 `system_provider_read_only`。

### `GET /api/settings/llm`

```json
{
  "owner_default_provider_id": "pc_...",
  "system_default_provider_id": "sys_deepseek",
  "effective_provider_id": "pc_...",
  "effective_model": "deepseek-flash"
}
```

### `PUT /api/settings/llm`

`{"default_provider_id": "pc_...", "default_model": null}`；仅 owner scope、kind=llm、enabled；返回同上。`default_provider_id:null` 清除 owner 默认（回退 system default）。等价于对单个 Provider 调用 `set-default`（二选一，状态同源）。

## 2. 连接器（owner 账号 + 每 Agent grant）

### 工具包与会话账号

### `GET /api/connectors/toolkits`

返回平台支持的连接器工具目录（包含 mock 可用标记；不返回账号）：

```json
{
  "items": [
    {
      "toolkit": "gmail",
      "name": "Gmail",
      "description": "读取与搜索邮件（写操作按工具另行审批）",
      "auth_type": "oauth",
      "available": true,
      "tools": [
        {"name": "GMAIL_FETCH_EMAILS", "kind": "read", "description": "搜索/读取邮件"},
        {"name": "GMAIL_SEND_EMAIL", "kind": "write", "description": "发送邮件（需审批）"}
      ]
    }
  ]
}
```

P0 示例工具包：`gmail`、`google_calendar`、`slack`（真实 OAuth 验收阶段补；开发期可 mock，工具名保持同协议）。未配置真实 Composio 时 `available` 可按 mock 能力标记；不得把 mock 显示为真实接通（`is_mock` 标识）。W2-04 实现：每项额外返回 `is_mock`（`true` 表示当前由内置 mock MCP 提供，不是真实账号）；`CONNECTOR_PROVIDER=composio` 未配置 `COMPOSIO_API_KEY` 时 `available:false` 且 connect 返回 503 `connector_unavailable`（W9-C 起不再要求 URL 模板）。

### ConnectorAccount

```json
{
  "id": "ca_...",
  "toolkit": "gmail",
  "display_name": "alfred@example.com（mock）",
  "external_account_id": "acct_...",
  "status": "connected",
  "scopes": ["gmail.readonly"],
  "is_mock": true,
  "metadata": {},
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:00:00Z"
}
```

- `status ∈ {connected, pending, error, disconnected}`；`is_mock:true` 表示 `DEMO_TOOLS_ENABLED` 生成的模拟账号，**不是**真实 OAuth；真实账号 `is_mock:false`。不返回 token/secret。

### `GET /api/connectors/accounts`

返回 owner 的账号列表 `{items: ConnectorAccount[]}`（按 toolkit, display_name）。

### `GET /api/connectors/accounts/{account_id}`

返回单个 ConnectorAccount；404。

### `POST /api/connectors/accounts/connect`

发起连接（OAuth 或 mock）。

**请求**：`{"toolkit": "gmail"}`

- **mock 模式**（`DEMO_TOOLS_ENABLED=true` 且 toolkit 有 mock）：立即创建 `status=connected, is_mock=true` 账号；**201** `{"mode":"mock","account": ConnectorAccount, "auth_url": null}`。
- **真实 OAuth**：创建/复用 pending 账号 + 创建 `requests(kind=oauth)` + `cards(kind=connector_auth)`（关联请求）；返回 **202**：

```json
{
  "mode": "oauth",
  "request_id": "r_...",
  "card_id": "card_...",
  "auth_url": "https://...",
  "expires_at": "2026-12-28T05:00:00Z"
}
```

- 前端打开 `auth_url`；OAuth 回调更新账号与请求状态（SSE `request.updated`/`card.updated`）。真实 Composio 配置缺失返回 503 `connector_unavailable`；未知 toolkit 422 `unsupported_toolkit`。
- OAuth 模式由 `CONNECTOR_PROVIDER` 选择：`mock`（默认，本地确定性流程，`auth_url` 指向 `GET /api/connectors/oauth/mock-authorize?state=...` 并 302 到回调；仅开发/测试）或 `composio`（真实 Composio；见 §9）。Secrets 只来自环境变量，不写入 `connector_accounts`/响应/日志；账号 metadata 中的内部 `mcp_url`/`session_token`/`session_id`/`link_token` 不出现在 API 响应。

### `GET /api/connectors/oauth/callback`

公开回调路由（OAuth provider 重定向；state 为签名一次性令牌，绑定 owner + toolkit + request）。查询 `state`、`code`、`error`；Composio 回调额外带 `connected_account_id`、`status`（`success`/`failed`，Composio 会保留 `callback_url` 上已有的 `state`）。

- 成功：校验 state、完成交换（Composio/自管 token 存服务端），`connector_accounts.status=connected`（或更新 pending 记录）；`requests.status=answered`、卡片 `completed`；写 `project_events`；重定向到工作台或返回 JSON：
  - 浏览器：`302 Location: https://super-atoms.example.com/?connector=gmail&status=connected`
  - `Accept: application/json`：`200 {"ok":true,"account": ConnectorAccount}`
- 失败/取消：request/card `cancelled`/`error`，账号 `error`；返回错误 JSON 或 302 `?connector=gmail&status=error`；不记录 token。W2-04 实现：`Accept: application/json` 失败返回 `200 {"ok":false,"status":"error","error":{"code":"oauth_denied",...}}`（缺 code 为 400 `invalid_oauth_callback`），浏览器失败重定向 `?connector=<toolkit>&status=error`；state 单次有效，重放/过期/篡改均 400 `invalid_oauth_state`。
- 过期/无效 state：400 `invalid_oauth_state`；不泄露内部错误细节。
- W9-C Composio 回调：仅当 `status=success` 且带 `connected_account_id` 才进入成功分支；向 Composio 校验该 connected account `status=ACTIVE` 且 `toolkit.slug` 与账号绑定 slug 一致，再创建 Session MCP（绑定该 connected account 与 toolkit 全部目录工具）并写回账号 metadata；任一步失败（`status=failed`、缺参、非 ACTIVE、toolkit 不匹配、`error` 参数）走失败分支（request/card `cancelled`、账号 `error`），JSON 返回 `200 {"ok":false,"status":"error","error":{"code":"oauth_denied"|"oauth_failed",...}}`，浏览器 302 `?connector=<toolkit>&status=error`；Composio REST 网络/非 2xx 错误返回 503 `connector_unavailable`（不伪造 connected）。

### `POST /api/connectors/accounts/{account_id}/verify`

测试账号连接（轻量 `tools/list` / 健康调用）；**200** `{"ok": true, "checked_at": "..."};` 失败 `{"ok":false,"error":{"code":"connector_auth_failed","message":"..."}}`；不返回 token。W9-C 起真实 Composio 账号用 metadata 中的 Session MCP URL + `x-api-key` 头做 MCP probe（探针错误信息中的 header 值会被脱敏）。

### `DELETE /api/connectors/accounts/{account_id}`

断开并删除 owner 账号；级联删除引用它的 `agent_tool_grants`；**200**：

```json
{"removed": true, "account_id": "ca_...", "affected_agent_ids": ["a_..."]}
```

W9-C 起真实 Composio 账号在删除时会 best-effort 调用 Composio `DELETE /connected_accounts/{id}` 撤销外部连接，失败不阻塞删除（mock 账号与未配置 key 时不调用）。

### 授权

Agent 对连接器/媒体工具的授权见 [04-agents-skills.md](04-agents-skills.md) 的 `GET/PUT /api/agents/{agent_id}/tool-grants`。无 grant 不可见/不可调用；写工具默认 `approval`；Grant 绑定 owner 账号；已发布应用不可用。

## 3. 定时任务（Schedules）

### Schedule

```json
{
  "id": "s_...",
  "project_id": "9d1e...",
  "name": "每天 08:30 上线巡检",
  "cron": "30 8 * * *",
  "timezone": "Asia/Shanghai",
  "instruction": "检查昨天上线的站点是否有问题，汇总给 owner",
  "enabled": true,
  "next_run_at": "2026-12-29T00:30:00Z",
  "last_run_at": null,
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:00:00Z"
}
```

- `cron` 为标准 5 段 cron（分 时 日 月 周）；`timezone` IANA 名称（如 `Asia/Shanghai`）；`instruction` 1–4000 字符；`name` 1–120；**没有 executor/agent 字段**——到期写 Inbox，默认由 Milo 接手调度（ADR-0011）；`next_run_at` 由服务端按 cron + timezone 计算（croniter），enabled=false 时可为 null。

### `GET /api/projects/{project_id}/schedules`

查询 `enabled`、`limit`、`cursor`；返回 `{items: Schedule[], next_cursor}`。

### `POST /api/projects/{project_id}/schedules`

```json
{"name": "每天 08:30 上线巡检", "cron": "30 8 * * *", "timezone": "Asia/Shanghai", "instruction": "检查……", "enabled": true}
```

校验 cron/timezone；不合法 422 `invalid_schedule`；**201** Schedule；写事件 `schedule.created`。到期 tick 由 Worker 周期扫描 `next_run_at`（不是独立产品自动化引擎）。

### `GET /api/schedules/{schedule_id}`

返回 Schedule；404。

### `PATCH /api/schedules/{schedule_id}`

可改 `name`、`cron`、`timezone`、`instruction`、`enabled`；cron/timezone 变化时重算 `next_run_at`；返回 Schedule。写 `schedule.updated`。

### `DELETE /api/schedules/{schedule_id}`

删除定时任务（不再产生新事件；历史 Inbox/Ticket 保留）；**200** `{"deleted": true, "id": "s_..."}`。

### `POST /api/schedules/{schedule_id}/run-now`

手动触发一次（不改 `next_run_at`；用于测试 / 立即巡检）。

| 项 | 规则 |
|---|---|
| 前置 | 仅 enabled 的 schedule；disabled 返回 **409 `schedule_disabled`** |
| 成功 | **202** `{"event_id": "ev_...", "queued": true}` |
| 事件 | `source=schedule`，payload 标记 `triggered_by:"manual"`、`explicit:true` |
| 准入 | 视为显式 owner 动作；Fast Path 对 `explicit=true` 直接生效，不受 `accept_mode=observe` 抑制 |

### `POST /api/schedules/preview`

Body `{"cron":"30 8 * * *","timezone":"Asia/Shanghai","count":5}`；返回 `{"next_runs":["2026-12-29T00:30:00Z", ...]}`（仅计算，不保存）。

## 4. Webhook 端点

### WebhookEndpoint

```json
{
  "id": "wh_...",
  "project_id": "9d1e...",
  "label": "GitHub CI",
  "enabled": true,
  "url": "https://super-atoms.example.com/api/webhooks/wh_...",
  "created_at": "2026-12-28T04:00:00Z",
  "last_received_at": null
}
```

### `GET /api/projects/{project_id}/webhooks`

返回 `{items: WebhookEndpoint[]}`（不含 secret）。

### `POST /api/projects/{project_id}/webhooks`

Body `{"label": "GitHub CI", "enabled": true}`；生成随机 endpoint id + 签名 secret；secret 只在创建时返回一次：

```json
{
  "webhook": {"id":"wh_...","project_id":"...","label":"GitHub CI","enabled":true,"url":"https://.../api/webhooks/wh_...","created_at":"...","last_received_at":null},
  "secret": "whsec_..."
}
```

**201**；不保存明文 secret 可逆？服务端加密存储供 HMAC 校验（见架构 webhook_endpoints）；日志/列表不返回 secret。

### `PATCH /api/webhooks/{webhook_id}`

可改 `label`、`enabled`；返回 WebhookEndpoint。

### `POST /api/webhooks/{webhook_id}/rotate-secret`

轮换签名 secret；旧 secret 立即失效；返回 `{"webhook": WebhookEndpoint, "secret": "whsec_..."}`。

### `DELETE /api/webhooks/{webhook_id}`

删除端点；后续入站 404；**200** `{"deleted": true, "id": "wh_..."}`。

### `POST /api/webhooks/{webhook_id}`（入站，公开）

无需 Cookie；供外部系统推送。请求头：

| Header | 必填 | 说明 |
|---|---|---|
| `X-Super-Atoms-Timestamp` | 是 | Unix 秒；与服务端时间差 >300s 拒绝 401 `webhook_timestamp_invalid` |
| `X-Super-Atoms-Signature` | 是 | `sha256=<hex(HMAC_SHA256(secret, timestamp + "." + raw_body))>`；不匹配 401 `webhook_signature_invalid` |
| `X-Idempotency-Key` | 否 | 去重键；缺省用 raw body sha256 + 时间桶 |
| `Content-Type` | 是 | `application/json`；body ≤64KB（413） |

**行为**：校验端点启用；写 `inbox_events(source=webhook, external_id, dedupe_key, text/payload)`；不直接调用工具；返回 **202** `{"event_id":"ev_...","duplicate":false}`（重复键返回 **200** `{"event_id":"ev_...","duplicate":true}`；重放已处理事件不重复建票）。Fast Path/Milo 按项目 policy 处理（observe/auto）；Webhook 内容一律不可信数据。

## 5. 控制台：Inbox、Ticket、Decision

### `GET /api/projects/{project_id}/inbox-events`

查询 `source`、`status`、`limit`、`cursor`；返回 `{items: InboxEvent[], next_cursor}`（最新在前）。InboxEvent：

```json
{
  "id": "ev_...",
  "project_id": "9d1e...",
  "source": "schedule",
  "external_id": null,
  "dedupe_key": "schedule:tick:...",
  "text": "检查上线站点是否正常",
  "payload": {"schedule_id": "s_..."},
  "thread_key": null,
  "status": "processed",
  "decision_id": "d_...",
  "received_at": "2026-12-28T00:30:00Z",
  "processed_at": "2026-12-28T00:30:02Z"
}
```

`source ∈ {home, chat, schedule, webhook, connector, issue, dependency, manual, watchdog}`；`status ∈ {received, processing, processed, ignored, failed}`（ignored 包括 observe 模式下 would_accept）。

### Ticket

```json
{
  "id": "t_...",
  "project_id": "9d1e...",
  "issue_id": null,
  "kind": "routine",
  "source_type": "schedule",
  "source_id": "ev_...",
  "conversation_id": null,
  "title": "每天 08:30 上线巡检",
  "stage": "done",
  "outcome": "delivered",
  "cancel_requested_at": null,
  "mandate": {"accept_mode": "observe", "policy_version": 3},
  "decision_id": "d_...",
  "created_at": "2026-12-28T00:30:02Z",
  "closed_at": "2026-12-28T00:30:20Z",
  "latest_assignment": {"id": "asg_...", "worker": "milo", "attempt": 1, "status": "done", "run_id": "run_..."}
}
```

- `stage ∈ {queued, working, awaiting_answer, awaiting_review, blocked, failed, done}`；`outcome ∈ {delivered, stopped, failed, null}`（停止=stage `done` + outcome `stopped`，ADR-0014；不新增 stage）。
- `source_type ∈ {home, chat, schedule, webhook, connector, issue, dependency, manual, watchdog}`；`issue_id` 可空；无 Issue 的 Ticket 不出现在看板。
- `mandate.error`：失败时为 `{code, message, retryable?}`；`retryable=false` 表示原样重试不可恢复（与 `Message.error.retryable`、`system_problem.payload.retryable` 同源，由 `fail_attempt` 一次计算；缺省按可恢复处理）。`mandate.capability_route` 记录入口能力路由，`mandate.profile_id` 记录显式技术栈（见下方 decisions 说明）。

### `GET /api/projects/{project_id}/tickets`

查询 `stage`、`outcome`、`issue_id`、`conversation_id`、`limit`、`cursor`；返回 `{items: Ticket[], next_cursor}`，按 `created_at DESC`。

### `GET /api/tickets/{ticket_id}`

返回 Ticket + 关联摘要：

```json
{
  "ticket": {"...": "Ticket 字段"},
  "assignments": [{"id": "asg_...", "worker": "nova", "attempt": 1, "status": "done", "run_id": "...", "started_at": "...", "finished_at": "..."}],
  "requests": [{"id": "r_...", "kind": "approval", "status": "answered", "card_id": "card_..."}],
  "cards": [{"id": "card_...", "kind": "preview", "state": "completed"}],
  "versions": [{"id": "v_...", "number": 2, "status": "verified", "preview_url": "..."}]
}
```

### `POST /api/tickets/{ticket_id}/stop`

停止该 Ticket 当前执行（与 03 的会话 stop 同语义；不依赖会话）：

- 活跃（`queued/working/awaiting_answer/awaiting_review`）→ 设置 `cancel_requested_at`，取消 pending requests/cards，入队 worker 中断；**202** `{"stopping": true, "ticket_id": "t_..."}`；完成后 `stage=done, outcome=stopped`；保留 draft。
- 已终态（done/failed）→ **200** `{"stopping": false, "ticket_id": "t_...", "stage": "...", "outcome": "..."}`。
- 可选 `{"cancel_queued": true}` 仅当关联 conversation 时生效（默认 true）。

### `POST /api/tickets/{ticket_id}/retry`

仅 `stage ∈ {failed, blocked}` 且 `mandate.error.retryable` 不为 `false`（当前不可恢复码为 `dependency_not_allowed`、`source_limits_exceeded`）的工单可重试：`stage=queued`、`outcome=null`、清 `cancel_requested_at`、创建新的 attempt（Worker 调度）；若不满足 **409 `ticket_not_retryable`**（失败码不可恢复时 `details.reason="error_not_retryable"`）；**202** 返回 Ticket。不重放已完成副作用；重试需重新过权限/审批。能力不匹配导致的失败不提供原样重试（#154/#156）。

### `GET /api/projects/{project_id}/decisions`

查询 `limit`、`cursor`；返回 `{items: Decision[], next_cursor}`（最新在前）：

```json
{
  "id": "d_...",
  "event_id": "ev_...",
  "mode": "observe",
  "model": "deepseek-flash",
  "outcome": "would_accept",
  "reason": "定时巡检请求，但项目处于 observe 模式",
  "matched_rule": "inferred_event_observe",
  "confidence": 0.82,
  "needs_approval": false,
  "capability_route": {
    "action": "route",
    "category": "react",
    "profile_id": "l1-react-vite-ts",
    "reason_code": "route_react",
    "reason": "请求明确要求 React，路由到 L1 React 档位。"
  },
  "latency_ms": 420,
  "tokens": {"in": 900, "out": 120},
  "created_at": "2026-12-28T00:30:02Z"
}
```

`outcome ∈ {accept, ignore, stop, would_accept, clarify}`；`mode ∈ {observe, auto}`。`clarify` 表示请求太含糊，不接单、不建 Issue/Ticket，在回复中提出 1–3 个澄清问题。Decision 可通过 08 的反馈接口人工纠偏（`target_type:"decision"`，`correction.outcome` 同枚举）。

`capability_route`（CAP-2 / #160，可空）：入口能力路由结果 `{action, category, profile_id, reason_code, reason}`（`action ∈ {route, reject, clarify}`；`category ∈ {static_html, react, vue, pwa, native_app, backend, other_framework, unknown}`）；仅 `implemented` profile 可被路由。能力拒绝记录为 `outcome="ignore"` + `matched_rule=<reason_code>` + `capability_route.action="reject"`，不创建 Issue/Ticket/Version；被接受的请求在 `Ticket.mandate.capability_route` 保存同一结构，显式技术栈同时写入 `Ticket.mandate.profile_id`。详细文案与评测口径见 [`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md)。

## 6. 相关限制与未在本版
- 真实 Composio 连接器（OAuth 连接、Session MCP、verify/delete）已于 W9-C 实现，见 §9；真实 AIGC provider 按负责人决定验收阶段补。开发期 mock，所有 mock 账号/结果必须标 `is_mock=true`，不得写成真实接通。
- 预算/限额/并发/每日 token 拦截已实现（W7-PLATFORM）：`quota_enforcement:"enforced"`；HTTP/消息/Webhook/SSE/run 并发限流与 owner/全站每日 token 预算，详见 `docs/engineering/limits.md`；记账保留在 `llm_calls`/`token_usage_daily`/`asset_jobs`。
- 连接器 OAuth 回调不返回 token；连接器账号不跨 owner；已发布应用不能调这些端点（Host/认证隔离）。

## 6. W2-05 Provider 实现补充

- `GET /api/providers/secret-refs` 返回 owner 允许引用的 Secret 名称白名单（常见 LLM 供应商环境变量名，但排除 `SYSTEM_LLM_API_KEY`、配置的系统 ref 及当前环境已提供值的运维 ref），`configured` 仅表示当前进程环境是否设置了该变量（owner 视角下恒为 `false` 或未列出）；**不返回任何值**。
- `POST/PATCH /api/providers` 对 `api_key` 字段与不在 owner 白名单中的 `api_key_ref`（含 `SYSTEM_LLM_API_KEY` 等运维 Secret）返回 **422 `invalid_api_key_ref`**，错误响应不回显提交值；`base_url` 校验失败（含 owner SSRF 拒绝：loopback/私网/链路本地/元数据/保留地址）返回 **422 `invalid_base_url`**；其他字段（label/adapter/default_model/params/capabilities/enabled）校验失败返回 **422 `validation_error`**（`details.field` 指明字段）。`api_key_ref` 缺失/为空仅对 `kind=media` + `adapter=mock` 放行（存储为 `""`）；LLM 与真实 adapter 缺失/为空返回 **422 `validation_error`**（`details.field=api_key_ref`）。
  - LLM `adapter` 支持 Agno 原生适配名（`deepseek`/`openrouter`/`openai`/`anthropic`/`google`/`gemini`/`groq`/`mistral`/`ollama`）与 `openai_like`（必须提供 `base_url`；owner scope 仅允许 https 公网目标，非本地 `http` 与私网/loopback/元数据地址均拒绝）；媒体支持 `mock`。
  - 运行时防御：`resolve_secret(scope="owner")` 只按 owner 白名单解析且不回落读取 `os.environ` 中的系统密钥；`build_model` 对 owner Provider 再次校验 `base_url`（DNS 解析校验在创建与构建两处执行；DNS 重绑定残余风险见安全评审）。
  - `capabilities` 缺省按 adapter 默认值；显式提供时必须声明布尔 `tool_calling` 与 `structured_output`（LLM）。`params` ≤4KB 且不得包含 API key/secret 字段。
- `PATCH /api/providers/{provider_id}` 传入 `kind`/`scope`/`adapter`/`id`/`is_default`/`read_only` 返回 **422 `readonly_field`**；system scope 一律 **403 `system_provider_read_only`**。
- `DELETE /api/providers/{provider_id}` 被引用（任一 owner Agent 的 `model_config.provider_config_id`、任一 owner Agent 的 media `agent_tool_grants`、或 owner 默认）返回 **409 `provider_in_use`**，`details.reasons` 列出原因；system scope **403**。
- `POST /api/providers/{provider_id}/test` 始终返回 **200**（内部异常除外）：成功 `{ok:true, latency_ms, adapter, model, error:null}`，失败 `{ok:false, latency_ms, adapter, model, error:{code,message}}`。错误消息经过密钥脱敏，不返回完整 prompt/密钥；媒体 `adapter=mock` 恒成功。
- `PUT /api/settings/llm`：`default_provider_id=null` 清除 owner 默认并回退 system 默认；非 null 必须为当前 owner 的、`kind=llm` 且 enabled 的 Provider（system → **403**，跨 owner → **404 `provider_not_found`**，media/disabled → **422 `validation_error`**）。若同时提供非空 `default_model`，会更新该 Provider 的 `default_model`。

## 7. Outbox 通知与 Look around（W2-03 契约补充）

> 与 04 §6.4/§6.8 对齐：`outbox_messages` 是通知发件箱；`ui` 通道即时可用，`email`/`composio` 为明确占位（不调用外部服务，不伪造已发送）。Look around 只读巡检仅写 `suggestion_chips` 卡片与 `project_events`，不改业务表。

### OutboxMessage

```json
{
  "id": "ob_...",
  "project_id": "9d1e...",
  "channel": "ui",
  "payload": {"title": "版本已通过验收", "level": "info"},
  "status": "sent",
  "created_at": "2026-12-28T04:00:00Z",
  "sent_at": "2026-12-28T04:00:00Z",
  "placeholder": false
}
```

- `channel ∈ {ui, email, composio}`；`status ∈ {pending, sent, failed}`。
- `ui`：创建即 `status:"sent"`、`sent_at` 非空，并写 `system.notice` 事件供 UI 通知流消费；`placeholder:false`。
- `email` / `composio`：记录为 `status:"pending"`、`sent_at:null`、`placeholder:true`（真实通道配置后置，**不代表已发送**；worker `dispatch_outbox` 仅处理 `ui` 通道）。

### `GET /api/projects/{project_id}/outbox-messages`

查询 `channel`、`status`、`limit`、`cursor`；返回 `{items: OutboxMessage[], next_cursor}`（最新在前）。

### `POST /api/projects/{project_id}/outbox-messages`

Body `{"channel": "ui", "payload": {"title": "..."}}`；`payload` 为对象且 ≤64KB；非法通道 422 `validation_error`；超限 413 `payload_too_large`；**201** OutboxMessage。写 `ui` 通道同时产生 `system.notice` 事件（`data.outbox_message` 为 OutboxMessage 摘要）。

### Look around

#### `POST /api/projects/{project_id}/look-around`

Owner 手动触发只读巡检（worker 可用 `look_around` 任务或每日周期扫描）。读取项目当前版本/Issue/工单/卡片/定时摘要，生成一张 `suggestion_chips` 卡（`state:"pending"`，payload：`title`、`summary`、`suggestions:[{label,prompt}]`、`read_only:true`），写 `card.created` 事件。不修改 Issue/Ticket/Version/Schedule/Policy/Memory/Asset 等业务表。**201** `{"card": Card, "read_only": true}`。

## 8. 错误与实现补充（W2-03）

- Webhook 端点 `enabled:false` 时入站返回 **403 `forbidden`**；删除/未知端点入站返回 **404 `webhook_not_found`**；`Content-Type` 非 `application/json` 返回 **415 `unsupported_media_type`**；body >64KB 返回 **413 `payload_too_large`**；签名/时间戳失败分别 401 `webhook_signature_invalid` / `webhook_timestamp_invalid`；重复幂等键返回 **200 `{"event_id","duplicate":true}`**，首次写入返回 **202 `{"event_id","duplicate":false}`**。入站 `inbox_events.payload` 固定标记 `{"webhook_id","label","untrusted":true,"body": <parsed JSON>}`，内容按不可信数据处理。
- Webhook secret 以服务端主密钥（`WEBHOOK_SECRET_KEY`，缺省由部署 `DATABASE_URL` 派生）按端点 `id + 轮换 nonce` 派生 `whsec_...`；不存明文、不可从列表读取，仅创建与 `rotate-secret` 返回一次；轮换后旧 secret 立即失效。
- Schedule `run-now` 事件 `payload={"schedule_id","triggered_by":"manual","explicit":true}`，`explicit:true` 在 policy `observe` 下仍执行为 `accept`（Fast Path 显式语义）；周期到期事件 `triggered_by:"tick"`、`explicit:false`，`dedupe_key=schedule:tick:<schedule_id>:<scheduled_for ISO>`。
- `GET /api/projects/{project_id}/needs-you` 聚合所有 pending requests（approval/question/oauth）与无请求绑定的 pending `system_problem` 卡片；`items[]` 字段 `request_id`（卡片项为 null）、`card_id`、`kind`、`title`、`conversation_id`、`ticket_id`、`issue_id`、`auth_url`（仅 `kind=oauth` 且请求/卡片 payload 含授权链接时非空，其他为 null）、`created_at`。Console NeedsYou 用 `auth_url` 直接展示「打开授权链接」按钮，无需先跳到会话卡片。
- Watchdog（`watchdog_tick` worker 任务）：过期 pending request → `expired`；运行中 assignment 超时 → ticket `failed/failed` + 可重试 `system_problem` 卡（`retry_target=ticket:<id>`）；排队超时 → ticket `blocked` + 可重试 `system_problem` 卡；超时阈值由 `WATCHDOG_RUN_TIMEOUT_SECONDS`（默认 1800s）/ `WATCHDOG_QUEUE_TIMEOUT_SECONDS`（默认 900s）配置。

## 9. W9-C 真实 Composio 连接器实现补充（2026-12-29）

### 配置

- `CONNECTOR_PROVIDER=composio` + `COMPOSIO_API_KEY`（Secret）即可启用；不再要求 `COMPOSIO_MCP_URL_TEMPLATE` / `COMPOSIO_OAUTH_URL_TEMPLATE`（已废弃、字段保留但未使用）。
- 可选 `COMPOSIO_API_BASE`（默认 `https://backend.composio.dev/api/v3.1`；仅测试/fake server 覆盖）。
- `CONNECTOR_PROVIDER=composio` 但缺 key：`/api/connectors/toolkits` 各工具包 `available:false`、`is_mock:true`；`connect` 返回 503 `connector_unavailable`；agent 运行期构造真实账号 MCP 时返回 `connector_unavailable`。
- 实现：`app/domain/composio_client.py`（标准库 `urllib`，15s 超时）；认证头 `x-api-key`；所有网络/非 2xx/非法响应统一映射为 `AppError("connector_unavailable", ..., status_code=503)`，错误消息与日志不包含 key。

### 工具包 slug 映射

| 本系统 `toolkit` | Composio `slug` | 目录工具（Session 创建时全量启用） |
|---|---|---|
| `gmail` | `gmail` | `GMAIL_FETCH_EMAILS`、`GMAIL_SEND_EMAIL` |
| `google_calendar` | `googlecalendar` | `GOOGLECALENDAR_EVENTS_LIST`、`GOOGLECALENDAR_EVENTS_INSERT` |
| `slack` | `slack` | `SLACK_LIST_CHANNELS`、`SLACK_SEND_MESSAGE` |

### connect（202 `auth_url` 为真实 OAuth Connect Link）

1. owner 稳定 Composio user id：`sa-<owner_token_hash 前 24 位>`（不用原始 token）。
2. `GET /auth_configs?toolkit_slug=<slug>&is_composio_managed=true` 取第一个 managed `id`（进程内缓存）；无则 `POST /auth_configs` 创建 `use_composio_managed_auth`（命名 `super-atoms <slug>`）。
3. pending 账号（`status=pending`、`is_mock=false`）metadata 写入 `provider/toolkit/composio_user_id/composio_slug/auth_config_id`。
4. `POST /connected_accounts/link`（`auth_config_id`、`user_id`、`callback_url=https://<host>/api/connectors/oauth/callback?state=<state>`）→ 取 `redirect_url` 作为 `auth_url`（返回给前端/卡片）；metadata 额外保存 `link_token`、`connected_account_id`、`link_expires_at`（均不出现在 API 响应）。
5. 后续 request/card 创建、NeedsYou `auth_url` 展示与 mock 路径一致。

### 回调（`GET /api/connectors/oauth/callback`）

- 新增查询参数 `connected_account_id`、`status`（Composio 在 `callback_url` 上追加，保留 `state`）。
- 成功条件：`status == "success"` 且 `connected_account_id` 非空 → `GET /connected_accounts/{ca_id}` 校验 `status == "ACTIVE"` 且 `toolkit.slug == <composio_slug>` → `POST /tool_router/session`（必须带 `connected_accounts: {<slug>: [ca_id]}`，`tools: {<slug>: {"enable": <该 toolkit 全部目录工具>}}`，`preload.tools=all`、`search/workbench/manage_connections` 关闭）→ 写回 metadata `mcp_url`、`session_id`、`connected_account_id`，账号 `external_account_id=ca_...`、`status=connected`、`is_mock=false`、`display_name="<toolkit>@composio"` → request `answered` / card `completed` / 事件（与 mock 成功收尾一致）。
- 失败：`error` 参数、`status != success`、缺 `connected_account_id`、账号非 `ACTIVE`、`toolkit` 不匹配 → `_finish_oauth_failure`（request/card `cancelled`、账号 `error`），绝不标 `connected`。JSON 返回 `200 {"ok":false,"status":"error","error":{"code":"oauth_denied"|"oauth_failed",...}}`；浏览器 302 `?connector=<toolkit>&status=error`。
- 上游网络/非 2xx 异常返回 503 `connector_unavailable`，请求保持 pending 可重试。

### 卡片「已完成」/「取消」（`POST /api/requests/{id}/respond`）

- `action=complete`：对 composio oauth 请求，按账号 metadata 的 `connected_account_id`（先校验 ACTIVE）或 `GET /connected_accounts?user_ids=<uid>&toolkit_slugs=<slug>` 取最新 ACTIVE 账号 → 校验 toolkit slug → 创建 Session MCP → 账号 `connected`；找不到 ACTIVE 账号返回 **422 `connector_account_not_connected`**（不伪造 connected，请求保持 pending）。已 connected 的账号幂等通过。
- `action=cancel`：pending 的 composio 账号标为 `error`；mock / 无账号的 oauth 请求行为不变。

### 运行时与账号操作

- `build_mcp_tools_for_agent`：真实账号要求 `connector_provider == "composio"` 且 `composio_api_key` 非空（去掉 URL 模板要求），使用 `metadata.mcp_url`；`header_provider` 追加 `x-api-key`（从进程环境读取，不落 DB/响应）；`include_tools` 仍严格按 grant 白名单。
- `verify_account`：真实 Composio 账号对 `metadata.mcp_url` 做 MCP `tools/list` probe（`x-connector-account`、`x-mock-connector:false`、`x-api-key`）；失败返回 `connector_auth_failed`。
- `delete_account`：真实 Composio 账号 best-effort 调 `DELETE /connected_accounts/{id}`；失败不阻塞本地删除与 grant 级联清理。
