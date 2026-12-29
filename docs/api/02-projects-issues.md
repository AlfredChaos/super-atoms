# 02 · 项目、工作项（Issues）、策略与记忆

> 相关：ADR-0011、ADR-0015、ADR-0016、04 §6.12、架构 §5.4.6。

## 1. 通用对象

### Project

```json
{
  "id": "9d1e4c6a-...",
  "key": "SA",
  "name": "未命名项目",
  "description": "",
  "status": "in_progress",
  "priority": "P1",
  "tags": [],
  "is_default": true,
  "default_branch": "main",
  "slug": "shanye-coffee",
  "head_version_id": "v_...",
  "published_version_id": null,
  "published_entry_route": null,
  "published_at": null,
  "published_url": null,
  "issue_progress": {"total": 0, "done": 0, "todo": 0, "in_progress": 0, "in_review": 0},
  "created_at": "2026-12-28T04:00:00Z",
  "updated_at": "2026-12-28T04:00:00Z",
  "last_activity_at": "2026-12-28T04:00:00Z"
}
```

枚举：`status ∈ {in_progress, awaiting_confirm, completed, draft}`；`priority ∈ {P0, P1, P2, P3}`；`key` 2–4 位大写字母/数字、项目内唯一；`slug` 见 [05](05-versions-preview-publish.md)；`published_url` 仅在 `published_version_id` 非空时返回 `https://<slug>.example.com`。

- **自动命名**：项目首次创建草稿版本后，Worker 异步基于会话/工单上下文生成 `name`（≤30 字符）与可选 `description`（≤120 字符，仅当 `description` 为空时）；仅当 `name` 仍为占位（`未命名项目` / `未命名项目 N`）时替换，手动设置的名称不会被覆盖，`key`/`slug` 不变；保存后广播 `project.updated`（含 `name`/`description`）。

### Issue

```json
{
  "id": "i_...",
  "project_id": "9d1e...",
  "number": 98,
  "key": "SA-98",
  "title": "到店预约表单与校验",
  "description": "增加表单字段、校验与提交反馈",
  "status": "in_progress",
  "priority": "high",
  "assignee_type": "agent",
  "assignee_agent_id": "a_nova",
  "assignee_agent_key": "nova",
  "labels": ["前端", "表单"],
  "estimate": 3,
  "branch": "feat/booking-form",
  "acceptance_checklist": [
    {"id": "c1", "text": "必填项缺失时提示错误", "done": false}
  ],
  "source_ticket_id": null,
  "depends_on": ["i_...", "i_..."],
  "dependents": [],
  "blocked": false,
  "blocked_by": [],
  "active_ticket_id": "t_...",
  "created_at": "2026-12-28T04:10:00Z",
  "updated_at": "2026-12-28T04:12:00Z",
  "completed_at": null
}
```

- `priority ∈ {low, medium, high}`；`status ∈ {todo, in_progress, in_review, done}`。
- `assignee_type ∈ {agent, owner, none}`；`agent` 时 `assignee_agent_id` 必填且属于同项目 Agent；`owner`/`none` 时为空。
- `depends_on` / `dependents` 为 Issue id 数组；`blocked` 为派生值（存在未完成依赖或阻塞）；`blocked_by` 列出未完成的依赖 id；不写入 `issues.status`（ADR-0011）。
- `active_ticket_id`（只读）为当前关联的活跃 Ticket（无则 null）；`key = <project.key>-<number>`。
- **Issue ≠ Ticket**：Issue 是项目工作项（看板/DAG）；实际执行单是 Ticket（`GET /api/tickets/{id}`），一个 Issue 可关联多个 Ticket；定时/Webhook/聊天 Ticket 可没有 Issue。

## 2. 项目

### `GET /api/projects`

查询参数：`status`、`priority`、`q`（名称搜索）、`limit`、`cursor`。返回 `{items: Project[], next_cursor}`，默认按 `updated_at DESC`；只返回当前 owner 的项目。新 owner 只有一个默认项目（`is_default=true`）。

### `POST /api/projects`

创建空项目；不自动克隆示例数据。

**请求**

```json
{"name": "春山烘焙 · 新品页", "description": "新品展示与预订", "priority": "P1", "tags": ["烘焙", "官网"]}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | string | 否 | 空则生成「未命名项目 N」；≤120 字符 |
| `description` | string | 否 | ≤4000 字符（项目背景长文本，Agent 会读取） |
| `priority` | enum | 否 | 默认 `P1` |
| `tags` | string[] | 否 | 每项 ≤32 字符，≤20 个 |

**201**：Project（`is_default=false`、`key` 服务端自动生成且 owner 内唯一、`default_branch="main"`、`head_version_id=null`）。创建时克隆 Milo/Nova/Pip/Scout 项目级 Agent 与默认 policies；返回后前端跳转 `GET /projects/{id}`。无初始会话/版本。

### `GET /api/projects/{project_id}`

返回 Project；没有 `?include=` 时只返回上述 Project 字段。404 `project_not_found`（也用于跨 owner）。

### `PATCH /api/projects/{project_id}`

请求可含 `name`、`description`、`status`、`priority`、`tags`、`slug`（`description` ≤4000 字符）。不允许改 `key`、`is_default`、`head_version_id`、`published_version_id`。
`slug` 规则：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`，保留词 `www,app,api,admin,super-atoms,auth,docs,help,status,assets,static,cdn,mail,preview,pv`，全局唯一；**一旦项目 `published_at` 非空（曾发布）则不可改 slug**，返回 `409 slug_locked`。首次发布前的 slug 修改不迁移任何应用数据（当前无发布数据）。
返回更新后的 Project。

### `POST /api/projects/{project_id}/set-default`

把该项目设为当前 owner 默认项目（事务清除旧默认标记并设置新标记）；返回 Project。默认项目不可直接删除（本版无项目删除接口）。

### `GET /api/projects/{project_id}/overview`

项目工作区概要聚合；可用查询 `conversation_id` 指定当前会话（用于会话级 team 与当前分支/版本）。

```json
{
  "project": {"id": "...", "name": "山野咖啡 · 品牌官网", "status": "in_progress", "priority": "P1", "slug": "shanye-coffee"},
  "head_version": {"id": "v_...", "number": 2, "status": "verified", "branch": "feat/booking-form", "summary": "更新预约按钮文案", "eval_score": "4/4"},
  "published": {"version_id": null, "url": null, "published_at": null},
  "current": {"branch": "feat/booking-form", "version_id": "v_...", "conversation_id": "c_..."},
  "team": [
    {"id": "a_milo", "key": "milo", "name": "Milo", "role": "管家 / 接待、调度、汇总", "avatar": "open-bot-avatar:id", "status": "idle", "schedulable": true}
  ],
  "version_tree": {
    "nodes": [
      {"id": "v_1", "number": 1, "status": "verified", "branch": "feat/booking-form", "summary": "初始化项目与 Vite 模板", "parent_version_id": null}
    ],
    "edges": [{"from": "v_1", "to": "v_2", "edge_type": "parent"}]
  },
  "issue_progress": {"total": 2, "done": 1, "todo": 0, "in_progress": 1, "in_review": 0},
  "needs_you": [{"request_id": "r_...", "card_id": "card_...", "conversation_id": "c_...", "kind": "approval", "title": "把预约表单接入项目数据", "created_at": "..."}],
  "recent_activity": [
    {"seq": 42, "type": "version.created", "created_at": "2026-12-28T04:12:00Z", "summary": "版本 1 通过自检 5/5"}
  ],
  "run_steps": [
    {"ticket_id": "t_...", "assignment_id": "a_...", "agent_key": "nova", "run_id": "run_...", "round_index": 0, "step_index": 1, "title": "读取项目文件", "status": "done", "detail": null, "created_at": "2026-12-28T04:11:30Z"}
  ]
}
```

- `team` 的 `schedulable` / `status` 为当前会话（未传 `conversation_id` 时取项目级模板，`idle`）；`current` 未传会话时设为 `head_version`/默认分支或 null。
- `needs_you[].conversation_id` 为请求归属会话（用于会话 tab 待处理徽标聚合）；无会话归属时为 `null`，有归属时为对应会话 id。
- `issue_progress` 与 Project 对象同口径（按 `issues.status` 聚合）；`recent_activity` 最近 20 条；`version_tree` 最多 100 个版本节点。详情分别用版本/会话端点。
- `run_steps` 仅在传 `conversation_id` 时返回（否则为 `[]`）：它是该会话 `run.step` 事件的持久快照，供刷新/晚加入后恢复运行进度。步骤身份为 `(ticket_id, assignment_id, agent_key, run_id, round_index, step_index)`：同一逻辑步骤的 `working→done/failed` 更新折叠为最新状态，不同 Agent（Nova/Pip）或不同修复轮次（`run_id`/`round_index` 不同）即使共用 assignment 且 `step_index` 相同也互不覆盖；最多回溯最近 300 条 `run.step` 事件，按各步骤首次出现的 `seq` 升序返回；`detail` 截断至 300 字符。
- 终态归一化：若步骤所属 ticket 已终态（`stage ∈ {done, failed}`）或其 assignment 已终态（`done/failed/cancelled`），快照中的未完成步骤（`working/pending` 等）会按结果归一为 `done`（ticket `done/delivered` 或 assignment `done`）或 `failed`（其余终态），避免遗留孤儿 working 步骤锁住运行中 UI。旧数据行同样适用。

## 3. 策略与记忆

### `GET /api/projects/{project_id}/policy`

```json
{
  "accept_mode": "observe",
  "allowed_sources": ["chat", "home", "schedule", "webhook", "connector", "issue", "dependency", "manual", "watchdog"],
  "paused": false,
  "rules": [],
  "daily_token_budget": null,
  "quota_enforcement": "enforced"
}
```

- `accept_mode ∈ {observe, auto}`；推断事件（schedule/webhook/connector）只在 `auto` 执行，`observe` 记录 `would_accept`；显式请求（owner 聊天/首页/Issue/手动）始终有效。
- `daily_token_budget`：项目级 owner 每日（UTC）token 预算；`null` 时使用默认 `DEMO_DAILY_TOKEN_BUDGET`。非空时在每次 run 启动前与子调用前检查 owner 当日累计 `tokens_in+tokens_out`，耗尽返回 429 `token_budget_exceeded`（worker 内失败 message/ticket）；计数器为 owner 级（跨项目共享）。`quota_enforcement` 现为 `enforced`。详见 `docs/engineering/limits.md`。

### `PATCH /api/projects/{project_id}/policy`

可改 `accept_mode`、`allowed_sources`、`paused`、`rules`（合法规则见卡片/审批文档；如 always_allow 追加到 `rules`）、`daily_token_budget`（非负整数或 `null`；`0` 表示不限预算；非法值 422 `validation_error`）。修改不追溯已发生事件；返回更新后的 policy。无效来源/规则返回 422。

### `GET /api/projects/{project_id}/memory`

返回四文件摘要（`instructions`、`notes`、`progress`、`reported`）：

```json
{"files": [{"name": "instructions", "content": "...", "bytes": 120, "updated_at": "..."}]}
```

### `GET /api/projects/{project_id}/memory/{file}`

`file ∈ {instructions, notes, progress, reported}`；返回 `{name, content, bytes, updated_at}`；其他 404。

### `PUT /api/projects/{project_id}/memory/{file}`

Body `{"content": "..."}`；≤64 KB；返回更新后的文件；记录事件 `project.updated`（可选）与 `project_events` 审计。Bot 级记忆为 P1，不在本版。

### `GET /api/projects/{project_id}/needs-you`

聚合待 owner 处理的请求（审批/提问/OAuth）与卡住卡片：

```json
{
  "count": 1,
  "items": [
    {
      "request_id": "r_...",
      "card_id": "card_...",
      "kind": "approval",
      "title": "把预约表单接入项目数据",
      "conversation_id": "c_...",
      "ticket_id": "t_...",
      "issue_id": "i_...",
      "auth_url": null,
      "created_at": "2026-12-28T04:12:00Z"
    }
  ]
}
```

`auth_url` 仅当 `kind="oauth"` 且请求/卡片 payload 带授权链接时为字符串（例如 Connectors 发起的 OAuth），其他项为 `null`；前端可据此直接显示授权按钮。

## 4. Issues

### `GET /api/projects/{project_id}/issues`

查询：`status`、`priority`、`assignee_type`、`assignee_agent_id`、`label`、`view=board|dag`（默认 `board`）、`limit`、`cursor`。
- `board`：返回 `{items: Issue[], next_cursor}`，按 `number ASC`（或 `updated_at` 可选）；看板分列由前端按 `status` 分组。
- `dag`：返回 `{items: Issue[], layers: [[issue_id...]], edges: [{issue_id, depends_on_issue_id}], next_cursor: null}`；`items` 仍含完整 Issue 字段；层为拓扑分层；依赖未完成不报错。
- 单页 `limit` 默认 50 最大 200；项目 Issue 通常小（<200）。

### `POST /api/projects/{project_id}/issues`

创建项目工作项。

**请求**

```json
{
  "title": "到店预约表单与校验",
  "description": "实现表单、校验和提交反馈",
  "priority": "high",
  "assignee_type": "agent",
  "assignee_agent_id": "a_nova",
  "labels": ["前端", "表单"],
  "estimate": 3,
  "branch": "feat/booking-form",
  "acceptance_checklist": [{"text": "必填项缺失时提示错误", "done": false}],
  "depends_on": []
}
```

校验：`title` 1–200 字符；`description` ≤20,000 字符；`priority` 默认 `medium`；`assignee_type` 默认 `none`；`agent` 时 `assignee_agent_id` 必填且属于同项目；`branch` 可选，符合 ADR-0015 分支正则；`labels` ≤20 项（每项 ≤32 字符）；`estimate` 0–1000；`depends_on` 中的 id 必须属于同项目且不能自指/成环；`acceptance_checklist` ≤50 项、每项 ≤500 字符。
**副作用**：分配 `number`（`UNIQUE(project_id, number)`）并生成 `key`；若分配了 agent 且依赖全部完成且项目未暂停，写 `inbox_events(source=issue)`；依赖未完成则 `blocked=true`，不创建 Ticket，稍后依赖完成时派发。
**201**：Issue（`status:"todo"`，`blocked` 按依赖计算，`active_ticket_id` 可能为 null——Ticket 异步创建）。
**错误**：404 `project_not_found`、422 `issue_dependency_cycle`/`validation_error`、409? 无。

### `GET /api/issues/{issue_id}`

返回 Issue 详情（字段同上）+ `tickets`、`dependencies` 浅摘要数组；响应直接是 Issue 对象并加这两个字段，无额外包装（列表端点不返回 `tickets` 全量）：

```json
{
  "id": "i_...", "project_id": "9d1e...", "number": 98, "key": "SA-98",
  "title": "到店预约表单与校验", "status": "in_progress", "blocked": false,
  "...": "其余 Issue 字段同上",
  "tickets": [{"id": "t_...", "stage": "working", "outcome": null, "source_type": "issue", "created_at": "..."}],
  "dependencies": [{"id": "i_...", "key": "SA-97", "title": "...", "status": "done"}]
}
```

### `PATCH /api/issues/{issue_id}`

> 人类验收确认：工单交付后 Issue 为 `in_review`；owner 明确验收后通过 `PATCH /api/issues/{id} {"status":"done"}` 置 `done`（写 `completed_at` 与 `issue.updated` 事件）。

允许修改：`title`、`description`、`priority`、`status`、`assignee_type`、`assignee_agent_id`、`labels`、`estimate`、`branch`、`acceptance_checklist`。不允许直接改 `project_id`、`number`、`key`、`source_ticket_id`。
- 分配/改派给 Agent：若依赖完成且无活跃 Ticket 且未暂停 → 写 `inbox_events(source=issue)`；若已有活跃 Ticket → 不重复派发（更新字段，等待当前完成或由 owner 后续派发）。
- 状态改为 `done`：设置 `completed_at`；触发所有以它为依赖的 Issue 的依赖就绪检查（满足则写 `inbox_events(source=dependency)`）。
- `blocked` 不通过 PATCH 设置（派生）。
返回更新后的 Issue。404/422/409（如 assignee 不是项目 Agent → 422 `invalid_assignee`）。

### `POST /api/issues/{issue_id}/dependencies`

Body `{"depends_on_issue_id": "i_..."}`；校验同项目、非自环、加入后无环（DFS/递归 CTE）；写边；若依赖未完成则 Issue 派生 blocked。**201** 返回更新后的 Issue（含 `depends_on`/`dependents`/`blocked`/`blocked_by`）。错误：422 `issue_dependency_cycle` / `issue_self_dependency` / `issue_not_in_project`；409 `issue_dependency_exists`。

### `DELETE /api/issues/{issue_id}/dependencies/{depends_on_issue_id}`

删除依赖边（幂等：不存在返回 404？决定：不存在返回 404 `dependency_not_found`）。返回更新后的 Issue（200）。

### `POST /api/issues/{issue_id}/dispatch`

手动派发 Issue（owner 明确触发）。

**请求**：`{"conversation_id": null, "instruction": "优先修复移动端布局"}`（都可选；`instruction` ≤2000 字符；若传 `conversation_id` 必须同项目）。可带请求头 `Idempotency-Key`（≤128 字符）：同 key 重复调用返回同一 `event_id`，不重复建事件。
**校验**：Issue 必须 `assignee_type=agent`（否则 422 `issue_not_assigned`）；依赖必须全部完成（否则 409 `issue_blocked`）；若已有活跃 Ticket 则 409 `issue_has_active_ticket`（不重复并发跑）；项目暂停则 409 `project_paused`。
**行为**：写 `inbox_events(source=manual, source_id=issue_id, dedupe_key=manual:{issue_id}:{idempotency_key})`；Fast Path（非 Milo）创建 Ticket（`issue_id`）；返回 **202** `{"event_id": "ev_...", "issue_id": "i_...", "queued": true}`；客户端通过 SSE `ticket.created` 看到 Ticket。
**说明**：Issue 的创建/分配给 Agent 会自动走同一事件通道，不需要调用本接口；本接口用于重新触发或补充指令。

### 边界说明

- **自动派发事件**：创建 Issue 分配 Agent 且依赖全部完成、项目未暂停时写 `inbox_events(source=issue)` 并发 `issue.dispatched`；PATCH 改派给 Agent 同样自动派发（已有活跃 Ticket 不重复）；Milo 的 `create_issue` 工具在 `assignee` 为 Agent 且无未完成依赖时同样自动派发并触发 `process_inbox`；依赖变为 `done` 时，若依赖方为 `todo`、已分配 Agent、全部依赖完成且无活跃 Ticket，写 `inbox_events(source=dependency)`；删除最后一条未完成依赖同样触发 `source=dependency`。以上事件由 Fast Path 确定性建 Ticket（`ticket.issue_id`），不经 Milo LLM。
- **状态汇总**：关联 Ticket 活跃（queued/working/awaiting_answer/awaiting_review）→ Issue `in_progress`；关联 Ticket `stage=done` 且 `outcome=delivered` → `in_review`；`failed`/`stopped` 且无其他活跃/交付工单时，若 Issue 当前为 `in_progress` 则回退 `todo` 并记 `issue.updated`（`done` 永不降级，`in_review` 不回退）；只有 owner PATCH `status=done` 或领域服务验收才写 `done` 与 `completed_at`。
- **没有 Issue 删除接口**（P0）；工作项通过状态流转到 `done` 保留审计；需要归档可作为 P1。
- **没有 Issue 评论 API**（P1）；`issue comments` 不在原型/本轮范围。
- Issue 的 `branch` 用于新版本生成（ADR-0015）；若为空，版本落在会话当前分支。
