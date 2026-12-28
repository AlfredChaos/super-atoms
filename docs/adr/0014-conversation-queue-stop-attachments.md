# ADR-0014: 会话消息队列、停止与附件语义

## Status

Accepted — 2026-12-28（补完原型 v03/v04 的会话输入缺口）

## Context

- 原型中间聊天窗口有输入框、附件、STOP；运行中提示「消息会排队」；控制台与提案也记录了 Atoms 的 Prompt Queue / 停止能力。
- 补齐前的架构只有 `messages`、`inbox_events`、`tickets` 与 `dispatch.cancel`，没有定义：
  - 用户消息在「queued → 处理中 → 完成/失败/取消」中的状态与先后顺序；
  - 运行中再发消息是排队、被吞掉，还是触发新工单；
  - 停止当前 run 时，已完成文件、待审批请求与排队消息如何处理；
  - 聊天里的图片/文本附件如何进入 `assets`，以及模型不支持视觉时如何降级。
- 这是浏览器主链路（用户输入 → Inbox → Agent）的入口契约；没有它，前端和 Worker 会各自猜，重复投递/丢消息风险高。

## Decision

### 1. 数据模型

- `messages` 增补：
  - `status`：`queued | processing | completed | failed | cancelled`（用户消息以队列状态为主；Bot/系统消息创建即 `completed`）；
  - `queue_order`：会话内单调递增序号（数据库序列或事务内取号），决定 FIFO 顺序；
  - `reply_to_message_id`：Bot 回复/卡片消息关联触发它的用户消息（可空）；
  - `agent_key`、`card_id` 保留。
- 新增 `message_attachments`：`message_id, asset_id, position, created_at`，`PRIMARY KEY(message_id, asset_id)`；资产必须属于同项目、`status=ready`、未归档。
- `assets.kind` 扩展为 `image | video | audio | text | other`；文本/Markdown 文件以 UTF-8 文本快照存 `assets.meta.text`（大小上限内），二进制仍走 AssetStore。
- `tickets` 增补 `cancel_requested_at`（可空），不新增阶段名；停止后以 `tickets.outcome = stopped` 区分。

### 2. 入队、顺序与直通

1. `POST /api/conversations/{cid}/messages` 在一个事务里写 `messages(status=queued, queue_order)`、`message_attachments` 与 `inbox_events(source=chat, source_id=message_id, dedupe_key=chat:{message_id})`；响应 202，立即返回已入队消息，不等待模型。
2. Worker `process_inbox` 以 **会话级 advisory lock** 串行处理；同一会话在同一时刻只允许一个活跃 Ticket/run（防止两个 Nova 同时写同一文件树）。
3. 有活跃 Ticket 且 `thread_key` 相同 → Fast Path **直通**该 Ticket：消息被记录为 follow-up，在 Agent 下一个安全轮次边界（工具调用结束后、下一轮模型调用前）注入上下文；不新建 Ticket。无活跃 Ticket → 按队列顺序交给 Milo。
4. 会话队列上限 20 条（配置项）；入队超过上限返回 429/409（明确错误）。用户消息 `content` 最长 16,000 字符（配置项）。
5. 只有 `status=queued` 的消息可 `PATCH` 编辑内容/附件或 `DELETE` 取消；`processing` 之后不可改写，只能 STOP 或等完成。取消的消息写 `cancelled`，其 `inbox_events` 因 `dedupe_key` 不再被处理。
6. Worker 处理完一条用户消息后在同一个 `ids` 事务中写 Bot 回复消息并更新状态；SSE 事件携带 `message_id`、`status`、`queue_order`，前端按序号排序。

### 3. 停止（STOP）

- `POST /api/conversations/{cid}/stop`，幂等；默认 `cancel_queued=true`（同时取消该会话所有 `queued` 消息；传 `false` 时保留队列，待停止完成后继续处理）。
- 服务端设置活跃 Ticket `cancel_requested_at`，由 Worker 调 `dispatch.cancel` 中断 Agno run；该 Ticket 所有 pending `requests` 标 `cancelled`，对应卡片 `cancelled`。
- **保留已完成工作**：已写入的文件保留为 `versions.status=draft`，不丢弃、不覆盖已通过的 `current_version_id`，也不改变 `projects.published_version_id`。停止完成时 Ticket 进入现有终态 `done` 且 `outcome=stopped`（不新增阶段名；Issue 状态汇总遇到 `stopped` 不自动标 done）。下一轮默认仍以会话当前已通过版本为基线；草稿版本可在版本列表查看，后续可作为显式 `base_version_id` 继续（P0 前端可只展示，P1 再做一键续写）。
- 没有活跃 run 时返回 200 `{stopped:false}`；Worker 收到重复停止信号只生效一次；Watchdog 继续兜底超时工单。

### 4. 附件

- 聊天附件复用资产管线：用户先 `POST /api/projects/{pid}/assets` 上传并等待 `status=ready`（图片/文本），再在发送消息时传 `attachment_ids`（最多 4 个）；上传默认同时生成画布 `asset` 节点（`place_on_canvas=true`，按 `(project_id,item_type,ref_id)` 去重）。
- P0 可送入模型的附件：图片（`image/png|jpeg|webp|gif`）与文本/Markdown；视频/音频仅保存为资产并在消息中显示引用，不伪装为已理解内容。
- 模型能力校验：`provider_configs.capabilities.vision=true` 时图片可进入多模态上下文；否则 Worker 只在提示词中提供 `asset_id / filename / mime / 尺寸` 元数据并明确标注「当前模型不支持图片理解」，同时产出提示（不把它当图像理解结果）。
- 附件资产被归档/删除时保留消息历史引用；运行时读取不到原文件则返回结构化 `system_problem` 卡，不静默忽略。

## Consequences

**更容易**

- 前端只需乐观插入 `queued` 消息并按 SSE 更新状态；不担心运行中发送丢消息。
- Worker 以会话锁 + 队列顺序实现可重放、单写者；停止后不会把半成品写成已验证版本。
- 聊天图片与画布资产共用 `assets`/`storage_key`/版本钉住规则，不再有两套上传逻辑。

**更难 / 需承担**

- 新增 `message_attachments`、消息状态与队列顺序维护；会话级锁要避免长事务（锁仅覆盖取号/状态切换，不覆盖长时 LLM 调用）。
- 停止是异步的：STOP 接口返回 202，最终以 SSE `message.updated` / `ticket.updated` 为准；前端要显示「正在停止」中间态。
- 多模态能力因供应商而异，需要前端提示「模型不支持图片理解」；文本/视频附件语义要写清。
- 停止后的 draft 版本与 Issue 状态汇总需要显式规则，否则容易误标完成。

**T0 验证**

1. 并发/运行中发送：一条消息处理中再发送 2 条 → 顺序处理、无丢失、无并发双写。
2. 停止：运行中 STOP → run 取消、排队消息按参数取消、已完成文件成为 draft、current/published 不变。
3. 附件：图片上传→ready→消息引用→画布出现节点；vision=false 模型走元数据降级并给出提示。
4. 重复投递：同一 `dedupe_key` 重放不重复建 Ticket/消息。

**参考**：原型 v03/v04 的中间聊天窗口；`docs/proposal.md` §4.1、§6.3；API [`docs/api/03-conversations.md`](../api/03-conversations.md)。

## 实现状态补充（2026-12-28 W7 核对）

- 用户消息上限实际为 **32,000 字符**（`LIMITS.message_chars`，非草稿中的 16,000）；超长 422 `message_too_long`；队列上限 20 超过返回 **409 `message_queue_full`**（不是 429）。
- 会话锁/队列实现于 `app/domain/messages.py` + `app/worker/inbox_processor.py`；`POST /api/conversations/{cid}/stop` 返回 `{stopped, ticket_id, cancelled_message_ids, preserved_draft_version_id}`（无活跃 run 返回 200 `stopped:false`，有活跃 run 返回 202）。
- Bot 回复例外：Milo 在显式 chat/home 消息上使用流式回复，先创建 `role=bot, agent_key=milo, status=processing, content=""`，通过 SSE `message.delta` 增量更新 `content`，最终 `completed` 或 `failed`（附脱敏 `error`），详见 API 10 §3.2.1。
- Worker 任务：`process_inbox` / `run_ticket_attempt` / `resume_requirement` / `cancel_ticket`；消息编辑 `PATCH /api/messages/{id}` 同样限制 32,000 字符。
- 接口变化：Milo 对话轮对话（含工具调用）与工单流水线分开；`tool_calls` 审计覆盖两者，Milo 对话轮不产生 ticket 作用域 `run.step`。

