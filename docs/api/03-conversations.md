# 03 · 会话、消息队列、停止、附件、卡片与 HITL 请求

> 相关：ADR-0014、ADR-0015、04 §6.11 / §6.3、架构 §5.5.5。所有路径需要 `sa_owner` Cookie。

## 1. 通用对象

### Conversation

```json
{
  "id": "c_...",
  "project_id": "9d1e...",
  "title": "主聊天",
  "thread_key": "c_...",
  "status": "active",
  "current_branch": "feat/booking-form",
  "current_version_id": "v_...",
  "team": [
    {"agent_id": "a_milo", "key": "milo", "name": "Milo", "role": "管家 / 接待、调度、汇总", "avatar": "open-bot-avatar:id", "schedulable": true}
  ],
  "queued_count": 0,
  "last_message_at": "2026-12-28T04:12:00Z",
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:12:00Z"
}
```

- `status ∈ {active, archived}`（P0 无归档接口，保留字段）；`thread_key` 默认等于会话 id（聊天线程）；`current_version_id` 必须为空或同项目 `verified` 版本；`current_branch` 默认项目 `default_branch`（`main`）。
- **自动命名**：会话首次创建草稿版本后，Worker 异步生成 `title`（≤20 字符）；仅当 `title` 仍为占位（空、`新会话`、`新会话 N`）时替换，手动设置的标题不会被覆盖；保存后广播 `conversation.updated`（`conversation` 为完整对象）。
- `team` 为当前会话可调度 Agent（`conversation_agents`）；Milo 始终包含且 `schedulable=true`；`GET /conversations` 列表返回 team 摘要。

### Message

```json
{
  "id": "m_...",
  "project_id": "9d1e...",
  "conversation_id": "c_...",
  "role": "user",
  "agent_key": null,
  "status": "queued",
  "queue_order": 7,
  "reply_to_message_id": null,
  "content": "把主色换成陶土橙，预约按钮文案改成「预约到店」",
  "attachments": [
    {
      "asset_id": "as_...",
      "position": 0,
      "kind": "image",
      "mime": "image/jpeg",
      "filename": "storefront.jpg",
      "width": 1280,
      "height": 960,
      "thumbnail_url": "/api/assets/as_.../thumbnail"
    }
  ],
  "card_id": null,
  "error": null,
  "created_at": "2026-12-28T04:15:00Z",
  "updated_at": "2026-12-28T04:15:00Z"
}
```

- `role ∈ {user, bot, system}`；`agent_key ∈ {milo, nova, pip, scout}`（Bot/系统消息可空）；`status ∈ {queued, processing, completed, failed, cancelled}`。Bot/系统消息通常创建即 `completed`；Milo 的流式回复例外：先创建 `status=processing, content=""`（`message.created`），期间通过 SSE `message.delta` 推送增量并更新 `content`，完成置 `completed`（`message.updated` 携带最终完整内容），失败置 `failed` 并附脱敏 `error`（见 [10-events-sse.md](10-events-sse.md) §3.2.1）。
- `queue_order`：同一会话内严格递增（正整数）；仅 `role=user` 需要排队状态。`reply_to_message_id`：Bot 回复对应的用户消息。
- `attachments` 只读展开自 `message_attachments` + `assets`；`thumbnail_url` 仅图片/视频；`content_url` 由 `GET /api/assets/{aid}/content` 获取（需 owner Cookie）。
- `error`：失败时 `{code, message, retryable?}`（如 Milo 回复生成失败时的 `run_error`/`milo_failed` 等，已脱敏），否则 null。`retryable` 缺省为 true；`fail_attempt` 写入时由后端统一计算（当前不可恢复码为 `dependency_not_allowed`、`source_limits_exceeded`）；前端失败条只读取 `retryable === false`，不显示「重试」并提示调整需求或更换技术栈。
- Milo 在显式 chat/home 对话中可通过系统工具操作 owner 的项目（全部按 owner/项目作用域校验）：只读工具包括项目列表/详情/概览、Issue 列表（可按 `status` 过滤）/详情/依赖 DAG、版本列表/详情（含自检 pass/total 与文件清单，不含文件正文）、定时任务、会话、Agent、已安装技能和已连接连接器；低风险写工具包括创建/更新项目、创建/更新 Issue、添加/移除依赖、创建/更新/启停定时任务、切换默认项目、以及 `remember` 追加项目记忆 notes。高风险操作（发布/下线、连接器 OAuth、Provider/密钥、Webhook 密钥轮换、运行 Eval）与破坏性/外部操作（删除、对外发消息、成员/计费、文件读写与执行代码）不暴露为 Milo 工具，需用户在对应页面操作或用卡片确认。`list_agents`/`list_skills`/`list_connectors` 只返回已授权/已连接元数据，不返回任何 secret/token 或完整密钥。工具调用审计记录在 `tool_calls`（`run_id`/`project_id`/`tool_name`/`tool_kind` read/write/`ok`/参数与结果摘要），相关项目/Issue/依赖/定时变化照常通过 `project.updated`、`issue.created`、`issue.updated`、`issue.dependencies.updated`、`schedule.*` 事件推送。

### Card

```json
{
  "id": "card_...",
  "project_id": "9d1e...",
  "conversation_id": "c_...",
  "ticket_id": "t_...",
  "request_id": "r_...",
  "kind": "approval",
  "state": "pending",
  "payload": {
    "title": "把预约表单接入项目数据",
    "blast_radius": "影响范围：新增 bookings 集合；访客提交后写入一条记录，并显示「已收到，我们会在 24 小时内回电」。",
    "actions": [{"id": "approve", "label": "批准", "style": "primary"}, {"id": "always_allow", "label": "总是允许"}, {"id": "deny", "label": "拒绝", "style": "danger"}],
    "evidence": ["来自工单「到店预约表单」"]
  },
  "created_at": "2026-12-28T04:12:00Z",
  "completed_at": null
}
```

- `state ∈ {pending, answered, completed, dismissed, expired, cancelled}`；`kind` 为有界 10 类：`approval`、`question`、`preview`、`eval_report`、`connector_auth`、`tool_result`、`schedule_created`、`system_problem`、`suggestion_chips`、`decision`；未知 kind 前端降级系统卡。
- 卡片 payload 为有界 schema，不接受任意 HTML；各 kind 的关键 payload：
  - `approval`：`title, blast_radius, actions[], evidence[]`（需 `request_id`）；
  - `question`：`title, questions[]`（需 `request_id`）；
  - `connector_auth`：`toolkit, display_name, connect_url?, status`（可带 `request_id`）；
  - `preview`：`version_id, preview_url, summary, eval_score`；
  - `eval_report`：`version_id, verdict(pass/fail/uncertain), checks[], evidence[]`；
  - `tool_result`：`tool, ok, summary`；
  - `schedule_created`：`schedule_id, title, next_run_at`；
  - `system_problem`：`title, detail, retryable, retry_target?`；
  - `suggestion_chips`：`suggestions: [{label, prompt}]`；
  - `decision`：`decision_id, outcome, reason, matched_rule?`。

### Milo 决策（decisions）

- `outcome ∈ {accept, ignore, stop, would_accept, clarify}`（`mode ∈ {observe, auto}`）。
- `accept`：创建/唤醒 Ticket 与 Assignment 进入交付流程（显式 chat/home 同时创建 Issue）。
- `ignore` / `would_accept`：不创建 Ticket/Assignment；显式对话由 Milo 正常回复。
- `stop`：停止当前工作，不新建交付任务。
- `clarify`：请求太含糊（缺核心目标/范围/关键信息，无法确定做什么）时 Milo 不接单、不建 Issue/Ticket/Assignment，用户消息置 `completed`，并用 1–3 个具体澄清问题在 Milo 回复里询问用户；`decision` 卡片仍记录 `outcome="clarify"`，历史 decision 可在反馈纠偏（`correction.outcome`）中使用 `clarify`。
- **入口能力路由（CAP-2 / #160）**：Milo 在接单前对 chat/home 与项目会话（含同线程活跃工单追问）运行确定性能力路由，覆盖当前已实现的 `l0-static`（纯静态 HTML/CSS/JS）、`l1-react-vite-ts`（React + Vite + TypeScript）、`l1-vue-vite-ts`（Vue 3 + Vite + TypeScript）与 `l2-pwa`（纯静态 PWA 可安装应用）；独立后端（Python/FastAPI 等）、原生手机 App、不支持框架与显式框架 + PWA 等未开放档位不会创建 Issue/Ticket/Assignment/Version，也不进入 2 轮自动修复。拒绝记录为 `outcome="ignore"`、`matched_rule` 为拒绝原因码，用户消息置 `completed`（无 `error`、无失败重试条），Milo 用中文回复支持范围与最近替代方案；模糊请求强制走 `clarify`。每条 decision 新增可空字段 `capability_route: {action, category, profile_id, reason_code, reason} | null`（`action ∈ {route, reject, clarify}`），被接受的请求同步写入 `Ticket.mandate.capability_route`，显式技术栈写入 `Ticket.mandate.profile_id`；活跃工单同线程追问命中受支持的显式新栈时同步覆盖这两个字段（后续 draft 使用新 profile），不支持栈仍只回拒绝、不改工单。拒绝/替代文案清单与字段契约见 [`../engineering/capability-entry-routing.md`](../engineering/capability-entry-routing.md)。

### Request

```json
{
  "id": "r_...",
  "project_id": "9d1e...",
  "ticket_id": "t_...",
  "card_id": "card_...",
  "conversation_id": "c_...",
  "kind": "approval",
  "status": "pending",
  "payload": {"title": "把预约表单接入项目数据", "blast_radius": "...", "actions": []},
  "created_at": "2026-12-28T04:12:00Z",
  "answered_at": null,
  "expires_at": "2026-12-29T04:12:00Z"
}
```

- `kind ∈ {approval, question, oauth}`；`status ∈ {pending, answered, expired, cancelled}`。`requirement_id` 为内部 Agno 映射，不在公开响应中返回。
- 审批/提问回答后由 Worker 调用 Agno `continue_run`，同一 Ticket 恢复；卡片状态与请求状态在同一事务更新。

## 2. 会话

### `GET /api/projects/{project_id}/conversations`

查询：`status`、`limit`、`cursor`。返回该项目的会话列表（含 `team` 摘要），按 `last_message_at DESC NULLS LAST, created_at DESC`；新项目默认没有会话（首页提交会创建「主聊天」）。

### `POST /api/projects/{project_id}/conversations`

创建新会话（中间聊天多 tab）。

```json
{"title": "菜单改版", "agent_ids": ["a_milo", "a_nova", "a_pip"]}
```

- `title` 可选默认「新会话」；`agent_ids` 可选，默认项目全部 Agent（Milo/Nova/Pip/Scout）；必须都是同项目 Agent；Milo 若未提供会自动加入。
- **201** Conversation：新会话 `current_branch = project.default_branch`、`current_version_id = project.head_version_id`（若有）以继承当前基线。
- 404 项目不存在；422 Agent 无效。

### `GET /api/conversations/{conversation_id}`

返回 Conversation（含 team 与版本指针）。404 `conversation_not_found`。

### `PATCH /api/conversations/{conversation_id}`

可修改 `title`、`current_branch`、`current_version_id`（用于切换工作基线；ADR-0015）。

- `current_version_id` 非空时必须同项目且 `status=verified`；设置后 `current_branch` 自动取该版本 branch（若同时传 `current_branch` 且不一致 → 422 `branch_version_mismatch`）。
- 只改 `current_branch`：分支标签必须符合 `^[a-z0-9][a-z0-9._/-]{0,63}$`，允许尚不存在的逻辑分支（新建版本时生效）。
- 会话有活跃 Ticket（`queued/working/awaiting_answer/awaiting_review`）时不允许改 `current_branch/current_version_id` → 409 `conversation_busy`；`title` 可随时改。
- 返回更新后的 Conversation。

### `GET /api/conversations/{conversation_id}/team`

返回 `{items: AgentSummary[]}`；Milo 固定第一；`schedulable=true`。

### `PUT /api/conversations/{conversation_id}/team`

Body `{"agent_ids": ["a_milo", "a_nova", "a_pip"]}`。整体替换会话可调度团队；Milo 自动包含且不可移除；未知/跨项目 Agent → 422 `invalid_agent`。返回 `{items: AgentSummary[]}`。只影响后续调度，不复制 Agent 定义，不取消已运行 Ticket。

## 3. 消息、队列与附件

### `GET /api/conversations/{conversation_id}/messages`

查询：`status`（按消息状态过滤）、`cursor`、`limit`（默认 50，最大 200）。返回 `{items: Message[], next_cursor}`。时间顺序：返回页内按 `created_at ASC, queue_order ASC`；`next_cursor` 指向更早一页（缺省返回最新一页）；无更多则 `next_cursor:null`。Bot 消息与用户消息同列；卡片通过 `card_id` 引用。

### `POST /api/conversations/{conversation_id}/messages`

发送用户消息（入队）。

**请求**（支持 `Idempotency-Key`）：

```json
{
  "content": "把主色换成陶土橙，预约按钮文案改成「预约到店」",
  "attachment_ids": ["as_..."]
}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `content` | string | 是 | 去首尾空白后非空；≤32,000 字符；超长 422 `message_too_long` |
| `attachment_ids` | string[] | 否 | ≤4 个；均为同项目 `assets` 且 `status=ready`、未归档；不可重复；否则 422 `invalid_attachment` / 404 `asset_not_found` |

**行为**（ADR-0014）：事务内 `messages(status=queued, queue_order=next)`、`message_attachments`、`inbox_events(source=chat, source_id=message.id, dedupe_key=chat:{message.id})`；入队 Procrastinate `process_inbox`；返回 **202** Message（`status=queued`）。
- 队列上限 20 条（仅统计 `queued` + `processing` 的用户消息）→ 409 `message_queue_full`。
- 会话有活跃 Ticket 时不会创建第二个；消息在下一个安全轮次边界注入（由 Worker 处理）。

**错误**：401/403/404 `conversation_not_found`/409 `message_queue_full`/413/422。

### `PATCH /api/messages/{message_id}`

仅允许用户消息且 `status=queued`：修改 `content`（≤32,000 字符，校验同 POST）与 `attachment_ids`（传则整体替换；≤4 个 ready 资产）。**200** 返回更新后的 Message；非 queued → 409 `message_not_editable`；Bot/系统消息 → 403 `forbidden`。

### `DELETE /api/messages/{message_id}`

取消仅 `status=queued` 的用户消息（软删除：置 `cancelled`，相关 `inbox_events` 依靠 dedupe 不再处理）。**200** `{"id":"m_...","status":"cancelled"}`；已 cancelled 幂等返回 200；非 queued → 409 `message_not_cancellable`；Bot/系统消息 403。消息记录保留以便审计（不物理删除）。

### `POST /api/conversations/{conversation_id}/stop`

停止当前活跃 run（STOP 按钮）。

**请求**：`{"cancel_queued": true}`（可选，默认 true；false 时保留 queued 消息，待停止完成后继续处理）。

**行为**：
- 无活跃 Ticket：返回 **200** `{"stopped": false, "ticket_id": null, "cancelled_message_ids": []}`；
- 有活跃 Ticket：设置 `cancel_requested_at`；取消该 Ticket 的 pending requests/cards；按 `cancel_queued` 取消或保留 queued 消息；入队/唤醒 Worker 调 `dispatch.cancel`；返回 **202**：

```json
{
  "stopped": true,
  "ticket_id": "t_...",
  "cancelled_message_ids": ["m_..."],
  "preserved_draft_version_id": "v_..."
}
```

- `preserved_draft_version_id` 可能为 null（当前 attempt 尚未写文件时）；最终状态通过 SSE `ticket.updated` / `message.updated` / `version.updated` 送达。幂等：重复调用返回同一状态（200/202 取决于是否已停止）。
- 不改变 `projects.published_version_id`、`conversations.current_version_id` 或项目 head；draft 版本保留可查（ADR-0014/0015）。

## 4. 卡片

### `GET /api/projects/{project_id}/cards`

查询：`state`、`kind`、`conversation_id`、`ticket_id`、`limit`、`cursor`。返回 `{items: Card[], next_cursor}`，按 `created_at DESC`（可改为同会话）；卡片是持久化投影，以 DB 为准。

### `GET /api/cards/{card_id}`

返回 Card；404 `card_not_found`。

### `POST /api/cards/{card_id}/actions`

对**非请求型**卡片执行动作（请求型卡片请用 `/requests/{id}/respond`）：

```json
{"action": "retry", "payload": {}}
```

| 卡片 kind | 允许 action | 行为 |
|---|---|---|
| `system_problem` | `retry`（`payload.retry_target` 或卡片自带 `retry_target`）、`dismiss` | `retry` 写新的 Try 事件/任务（如重试构建/消息），`dismiss` 置 `dismissed` |
| 任意非请求卡（`preview`/`eval_report`/`tool_result`/`schedule_created`/`suggestion_chips`/`decision`） | `dismiss` | 卡片 `state=dismissed`；不影响业务对象 |
| `approval`/`question`/`connector_auth` | — | 422 `card_action_not_supported`（请走 requests） |

**200** 返回 Card；不支持/状态不符 → 422/409。

## 5. HITL 请求

### `GET /api/requests/{request_id}`

返回 Request；404 `request_not_found`。

### `POST /api/requests/{request_id}/respond`

回答审批/提问/OAuth 请求（幂等）。

**请求**

```json
{"action": "approve", "value": null}
```

| kind | action | value |
|---|---|---|
| `approval` | `approve` / `deny` / `always_allow` | 可选备注字符串；`always_allow` 写入 `policies.rules`（仅 owner 项目，可撤销） |
| `question` | `answer` | 必填，回答对象/字符串，按问题 schema（`value` 可为 string/object/array） |
| `oauth` | `complete` / `cancel` | 可选 `{account_id}`/说明；OAuth 主流程见 [07](07-providers-connectors-automations.md) |

**行为**：事务内检查请求属于 owner、`status=pending`；标记 `status=answered`、`answered_at`、`value`；同步卡片 `state=answered/completed`；入队 `resume_requirement`（Worker 调 `continue_run`）；写 `project_events`（`request.updated` / `card.updated`）。重复提交同 action/value → 200 且 `idempotent:true`，不重复触发 `continue_run`；不同值/已过期 → 409/410。

**200**

```json
{
  "request": {"id": "r_...", "status": "answered", "answered_at": "2026-12-28T04:20:00Z"},
  "card": {"id": "card_...", "state": "answered"},
  "accepted": true,
  "idempotent": false
}
```

**错误**：404、403 `forbidden`、409 `request_already_answered`（不同答案）/`request_cancelled`、410 `request_expired`、422 `invalid_action`。

### 边界说明

- 没有独立「消息撤回/编辑历史」API；已处理消息不可改，重新表达请发送新消息。
- 没有 `PATCH /cards/{id}`；卡片只能由服务端事件或上述动作改变状态。
- `suggestion_chips` 卡片仅是 UI 提示；点击后由前端调用 `POST /messages` 发起新消息，无需专门 API。
