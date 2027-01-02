# 10 · 项目事件流（SSE）

> 相关：ADR-0014、ADR-0015、04 §6.8、05 §8.4。SSE 是领域状态变化的**实时投影**，不替代 API 快照；断线/刷新后以服务端快照 + 事件重放为准。

## 1. 订阅

### `GET /api/projects/{project_id}/events`

需要 `sa_owner` Cookie；`Accept: text/event-stream`。只推送该 owner 的项目事件；跨 owner 404。

**重放参数**

- `Last-Event-ID` 请求头（浏览器 `EventSource` 自动带）或查询参数 `after_seq=<int>`：只重放 `seq > after_seq` 的事件；两者同时存在时优先 `Last-Event-ID`。
- 两者都缺失：从当前 `latest_seq` 之后开始（只接收新事件，不重放历史）；先发 `hello` 事件告知 `latest_seq`。
- 若游标早于服务端保留窗口（`seq < retained_from_seq - 1`）：发送一次 `event: resync`（`data: {project_id, latest_seq, retained_from_seq, reason:"cursor_expired"}`）然后关闭连接；客户端应重新获取快照（project/overview、messages、canvas、cards 等）后再重连，不尝试补齐过期事件。

**响应头**

```
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no
```

OpenAPI 将本端点 200 声明为 `text/event-stream`（不再是 `application/json`），并声明 429（SSE 并发连接超限 `rate_limited`）与公共 401/403/404/409。

**帧格式**：每条事件 `id: <seq>`、`event: <type>`、`data: <JSON envelope>`；事件之间空行；心跳为注释行 `: ping`（每 15s）。

```
id: 1234
event: message.updated
data: {"seq":1234,"type":"message.updated","project_id":"9d1e...","conversation_id":"c_...","ticket_id":"t_...","issue_id":null,"created_at":"2026-12-28T04:20:00Z","data":{"message":{"id":"m_...","status":"completed"}}}

```

**连接控制事件**

| event | data | 说明 |
|---|---|---|
| `hello` | `{project_id, latest_seq, retained_from_seq, replayed:false}` | 连接建立后第一条（不设置 `id`，避免干扰 Last-Event-ID）；`latest_seq` 为连接时最新序号 |
| `resync` | `{project_id, latest_seq, retained_from_seq, reason}` | 游标过期，要求客户端重取快照；发送后服务端关闭连接 |
| `: ping` 注释 | — | 心跳，不产生事件 |

> 建议流程：客户端先用 REST 拉取项目/会话/消息/卡片/画布快照（得到 `latest_seq`，可由 `GET /overview`/SSE hello），然后订阅 SSE；断线自动重连带 `Last-Event-ID`；收到 `resync` 则重新拉取快照。

`run.step` 的持久快照由 `GET /api/projects/{project_id}/overview?conversation_id=<id>` 的 `run_steps` 字段提供（见 [02-projects-issues.md](02-projects-issues.md)）；刷新或晚加入时先用该快照恢复运行进度，再衔接后续 `run.step` SSE 增量。

## 2. 事件信封

所有事件 `data` 为同一 JSON 信封：

```json
{
  "seq": 1234,
  "type": "message.updated",
  "project_id": "9d1e...",
  "conversation_id": "c_...",
  "ticket_id": null,
  "issue_id": null,
  "created_at": "2026-12-28T04:20:00Z",
  "data": {}
}
```

- `seq` 项目内单调递增（`bigserial`），同时作为 SSE `id`；同一项目不会重复/乱序（并行写入以 DB 提交顺序为准；客户端按 `seq` 去重/排序，忽略 `seq <= 已处理最大 seq`）。
- 通用上下文字段可空：`conversation_id`、`ticket_id`、`issue_id`。
- 事件 `data` 中的对象摘要不保证包含全部字段（尤其大内容）；需要完整对象时按 ID 调 REST 读取。**所有写入以 DB 为准**，不要仅凭 SSE 推进状态机。
- 没有敏感内容：不推送 API key、OAuth token、完整 system prompt、二进制文件；用户消息正文可出现（属 owner 自己项目）；附件只给引用摘要。

## 3. 事件目录

### 3.1 项目与 Issue

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `project.updated` | `project_id`, `name`, `description`, `status`, `priority`, `slug`, `head_version_id`, `published_version_id` | 项目 PATCH / head/publish 指针变化 / 自动命名 |
| `issue.created` | `issue`（Issue 摘要：id/key/title/status/assignee_type/assignee_agent_id） | 创建 Issue |
| `issue.updated` | `issue`（可含 `changed_fields[]`） | PATCH、依赖变化、状态汇总变化 |
| `issue.dispatched` | `issue_id`, `event_id` | `POST /issues/{id}/dispatch` 或自动分配入队 |
| `issue.dependencies.updated` | `issue_id`, `depends_on[]`, `dependents[]`, `blocked` | 依赖增删/状态变化导致 blocked 变化 |

### 3.2 会话、消息与团队

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `conversation.created` | `conversation`（Conversation 摘要） | 创建会话 / 首页首次创建「主聊天」 |
| `conversation.updated` | `conversation`（含 `title`/`current_branch`/`current_version_id`/`status`） | PATCH 会话/版本指针切换 / 自动命名 |
| `conversation.team.updated` | `conversation_id`, `agent_ids[]` | PUT team |
| `message.created` | `message`（完整 Message：id/conversation_id/role/agent_key/status/queue_order/content/error/时间戳） | 用户消息入队 / Bot 回复创建 |
| `message.delta` | `message_id`, `conversation_id`, `delta` | Milo 流式回复增量（`delta` 为本次新增文本，按 `seq` 顺序拼接；仅在该 bot 消息 `status=processing` 期间发出） |
| `message.updated` | `message`（完整 Message：状态变化、内容编辑/最终内容、取消、失败 `error`） | 队列推进、编辑、STOP、流式回复完成/失败 |

#### 3.2.1 Milo 流式回复契约

显式 `chat`/`home` 消息由 Milo 的真实 LLM 对话轮生成；服务端按以下顺序落库并发 SSE（每条事件 `seq` 单调递增，最终内容以 DB/`message.updated` 为准）：

1. `message.created`：创建 `role=bot, agent_key=milo, status=processing, content=""` 的回复消息（`reply_to_message_id` 指向用户消息）。
2. `bot.status`：`agent_key=milo, status=thinking`，随后 `status=working`（工具调用期间保持 `working`）。
3. `message.delta`（0..N 次）：`data: {"message_id","conversation_id","delta"}`；`delta` 为该次增量，完整内容等于同一 `message_id` 所有 delta 的拼接。增量同时追加到 DB 的 `messages.content`（重试/重复事件不会向已 `completed`/`failed` 的消息追写 delta）。
4. 完成：`message.updated`（完整 `message_dict`，`status=completed`，`content` 为最终全文，`error=null`），随后 `bot.status` `status=done`。
5. 失败（LLM/工具真实失败）：`message.updated`（`status=failed`，`content` 为诚实的失败提示，`error={code,message}` 已脱敏），随后 `bot.status` `status=blocked`。inbox 事件与用户消息置 `failed` 并创建可重试的 `system_problem` 卡片（`retry_target=inbox:<event_id>`）；重试复用同一 bot 消息行（不重复创建）。
6. 幂等：重复投递同一 inbox 事件不创建第二条 Milo 回复、不重复推送 delta；`message.created` 的 bot 回复以 `(conversation_id, role=bot, agent_key=milo, reply_to_message_id)` 唯一约束应用层幂等。

Milo 在显式 `chat` / `home` 消息的对话轮中可调用 24 个系统工具（`MILO_TOOL_NAMES`；只在该 thread 暴露，不改变项目 Agent 默认 `tools_whitelist=[]`，也不出现在结构化 triage 调用中）：

| 类别 | 数量 | 工具 |
|---|---|---|
| 只读 | 13 | `list_projects` · `get_project` · `get_project_overview` · `list_issues` · `get_issue` · `get_issue_dag` · `list_versions` · `get_version` · `list_schedules` · `list_conversations` · `list_agents` · `list_skills` · `list_connectors` |
| 低风险写 | 11 | `create_project` · `update_project` · `create_issue` · `update_issue` · `add_issue_dependency` · `remove_issue_dependency` · `create_schedule` · `update_schedule` · `toggle_schedule` · `set_default_project` · `remember` |

- **不在白名单内**：高风险（发布/下线、连接器 OAuth/授权、Provider/密钥、Webhook 轮换、Eval）与破坏性/外部操作（删除、对外发消息、文件读写/执行代码）。
- **副作用**：立即提交并发出既有领域事件——创建项目发 `project.updated`（在**新项目**的事件流）；Issue 走既有 `create_issue` 发 `issue.created`；依赖变更发 `issue.updated` / `issue.dependencies.updated`；定时变更发 `schedule.created` / `schedule.updated`；项目/Issue 更新发 `project.updated` / `issue.updated`。非法、跨 owner、循环依赖返回工具错误，不写库。
- **审计**：写入 `tool_calls`（`run_id`、`project_id`、`tool_name`、`tool_kind` read/write、`ok`、`arguments_summary`、`result_summary`/`error_summary`，脱敏截断）。
- **`run.step`**：Milo 对话轮不写 ticket 作用域的 `run.step`（该事件只属于 Nova/Pip 工单流水线）；Milo 工具调用映射的 `run.step` 在对话轮被忽略，只落 `tool_calls`。

### 3.3 工单、运行与 Bot

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `ticket.created` | `ticket`（Ticket 摘要） | 创建工单 |
| `ticket.updated` | `ticket`（`stage/outcome/issue_id/issue` 等摘要变化） | 状态机推进、stop/retry、完成 |
| `assignment.created` | `assignment`（`id,ticket_id,worker,attempt,status`） | 创建 attempt |
| `assignment.updated` | `assignment`（状态/`run_id`/`finished_at`） | Worker 开始/结束 attempt |
| `run.step` | `ticket_id`, `assignment_id`, `agent_key`, `run_id?`, `round_index?`, `step_index`, `title`, `status(working/done/failed)`, `detail?` | Nova/Pip 步骤列表（工具执行/构建/验收）增量；步骤身份含 `agent_key` 与 `run_id`/`round_index`，同一步骤 `working→done/failed` 使用相同 `step_index`；持久快照见 `overview.run_steps` |
| `bot.status` | `agent_key`, `status(idle/thinking/working/waiting/blocked/done)`, `ticket_id?` | 头像/状态行更新（映射到 open-bot-avatar）；Milo 对话轮：`thinking → working → done/blocked`（无 ticket_id） |

### 3.4 卡片与请求

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `card.created` | `card`（Card 摘要/状态） | Worker 创建卡片（审批/预览/评测/系统问题等） |
| `card.updated` | `card`（`state` 或 payload 增量；可多次流式） | 回答、流式 delta、动作、过期 |
| `request.created` | `request`（Request 摘要：id/kind/status/card_id） | HITL 请求创建（审批/提问/OAuth） |
| `request.updated` | `request`（`status/answered_at/card_id`） | 回答、过期、取消 |

### 3.5 版本、构建与发布

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `version.created` | `version`（Version 摘要：id/number/status/branch/parent/summary） | 新版本草稿或恢复产生 |
| `version.updated` | `version`（status/verified_at/eval_score/preview 状态/pinned/preview_expires_at） | 构建/验证推进、失败、preview 变更 |
| `version.restored` | `version`（含 `restored_from_version_id`、`conversation_id`） | restore 成功 |
| `preview.updated` | `version_id`, `preview_slug`, `preview_url`, `preview_enabled`, `preview_expires_at` | preview-link 生成/轮换/关闭/过期后续期、发布时刷新预览到期时间、项目清理撤销预览（TTL 见 [05](05-versions-preview-publish.md) 与 [limits §10](../engineering/limits.md)） |
| `build.updated` | `version_id`, `build_id`, `status(pending/running/passed/failed)`, `error?` | 构建开始/结束 |
| `publish.updated` | `project_id`, `published_version_id`, `published_url`, `published_entry_route`, `published_at`, `slug` | publish/unpublish 成功 |

### 3.6 资产、画布与生成任务

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `asset.created` | `asset`（Asset 摘要：id/kind/source/status） | 上传 / AIGC 创建占位资产 |
| `asset.updated` | `asset`（status：pending/processing/ready/failed/archived，尺寸/缩略图/引用） | 处理/AIGC 完成、失败、重试、归档 |
| `asset_job.created` | `job`（AssetJob 摘要） | 队列任务创建 |
| `asset_job.updated` | `job`（status/error/attempts/finished_at） | 任务开始/成功/失败/取消 |
| `canvas.updated` | `revision`, `changed`（`node_ids[]` / `group_ids[]` / `viewport_changed` 等摘要） | 节点自动创建/更新、分组/视口变化、资产放置 |

> 画布拖拽/缩放保存通常由本客户端乐观更新并 PATCH；`canvas.updated` 用于其它设备/自动节点变化与冲突重取。收到 `canvas.updated` 后如本地 revision 落后，重新 `GET /canvas`。

### 3.7 Agent、定时、控制台与 Eval

| type | `data` 关键字段 | 触发 |
|---|---|---|
| `agent.updated` | `agent_id`, `revision`, `changed`（`instructions/soul/model_config/skills/tool_grants` 等） | PATCH Agent / PUT skills / PUT tool-grants |
| `schedule.created` | `schedule`（摘要） | POST schedule |
| `schedule.updated` | `schedule`（enabled/next_run_at 等） | PATCH schedule（含 run-now 不改变计划） |
| `schedule.deleted` | `schedule_id` | DELETE schedule |
| `inbox.created` | `inbox_event`（id/source/status） | 事件进入 Inbox（控制台/调试） |
| `decision.created` | `decision`（id/outcome/mode/reason/confidence/capability_route） | Milo 决策写入（含 CAP-2 入口能力路由结果） |
| `eval.updated` | `eval_run`（id/suite/status/metrics 摘要） | 项目关联的 eval run 创建/状态变化 |
| `feedback.created` | `feedback`（id/target_type/target_id/verdict） | 项目反馈创建 |
| `system.notice` | `level`, `message`, `target?` | 系统级提示（例如系统 Provider 缺失；可降级为卡片 `system_problem`） |

## 4. 客户端示例

```js
const es = new EventSource(`/api/projects/${projectId}/events`);

es.addEventListener('hello', (e) => {
  const hello = JSON.parse(e.data); // {latest_seq, retained_from_seq, ...}
  console.log('stream ready at', hello.latest_seq);
});

es.addEventListener('message.updated', (e) => {
  const evt = JSON.parse(e.data);
  upsertMessage(evt.data.message); // 完整对象按需再 GET
});

es.addEventListener('resync', () => {
  es.close();
  await reloadSnapshots(projectId); // REST 快照
  reconnect(); // 之后重新订阅
});

es.addEventListener('canvas.updated', () => {
  reloadCanvasThrottled();
});

es.onerror = () => {
  // EventSource 自动重连并带 Last-Event-ID；不要手动追加 after_seq
};
```

使用 `fetch` 流读取时，自定义 `Last-Event-ID` 或 `after_seq` 均可；遵循相同信封。

## 5. 保留与限制

- 每个项目 `project_events` 至少保留最近 **1,000 条且 7 天**（部署可配置更高）；清理只影响旧事件重放，不影响领域表/快照。
- 重放超出保留窗口 → `resync`；客户端必须重取快照后重连，禁止空转重连。
- 连接只允许 owner；SSE 不跨项目广播；同一个 owner 多标签页各自独立订阅，事件按 `seq` 去重。
- 心跳间隔 15s；反向代理需禁用缓冲/长超时；服务端重启/断线由客户端指数退避重连。
- 事件不是业务命令：不得从事件 payload 推导出新的写操作/审批结果；写操作走对应 REST API，幂等与状态机在服务端。
