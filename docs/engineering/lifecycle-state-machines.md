# 生命周期与状态机（Lifecycle & State Machines）

> **状态**：2026-12-29（W9-D #93）；2027-01-02 增补 CAP-10c 运行实例状态机（#188 / #202 / #204）。以当前 `main` 代码与 `app/domain/models.py` 的 CheckConstraint 为准；枚举汇总另见 [`../api/12-errors-enums-schemas.md`](../api/12-errors-enums-schemas.md)。
> **相关**：[架构 §5.5 状态模型](../architecture/03-building-blocks.md)、[架构 §6 运行时视图](../architecture/04-runtime-views.md)、[ADR-0011](../adr/0011-project-issues.md)、[ADR-0014](../adr/0014-conversation-queue-stop-attachments.md)、[ADR-0015](../adr/0015-version-preview-publish.md)、[ADR-0018](../adr/0018-milo-clarify-and-acceptance.md)。  
> **口径**：`Ticket.stage` 等没有 `building`、`cancelled` 这类枚举时，按代码写实并说明“用哪两个字段表达”。

## 0. 一张总图：一个事件的一生

```mermaid
flowchart LR
  S["来源<br/>home / chat / schedule / webhook / connector / issue / dependency / manual / watchdog"] --> I["inbox_events<br/>received → processing → processed / ignored / failed"]
  I -->|"Fast Path（零 LLM）"| F{"来源/暂停/去重/状态"}
  F -->|"issue / dependency / manual"| T["Ticket（确定性创建）"]
  F -->|"显式 chat/home"| M["Milo triage（LLM，结构化）"]
  F -->|"同 thread 活跃 Ticket"| FU["follow_up 直通 Nova"]
  M --> D{"Decision outcome"}
  D -->|accept| T
  D -->|ignore / stop / would_accept| A["只留审计 / 回复，不建 Ticket"]
  T --> W["Assignment / Worker attempt"]
  W --> V["Version + Build + Pip"]
  V --> C["Card / Request（HITL）"]
  C --> W
  W --> O["Outbox / project_events / SSE"]
```

*读图：所有输入先落到 Inbox；Fast Path 不做 LLM；Issue 来源确定性建 Ticket；Milo 只决定是否接与怎么回；执行状态在 Ticket/Assignment，交付状态在 Version/Build；对人与通知走 Card/Request 与 Outbox。*

---

## 1. 会话与消息

- `conversations.status ∈ {active, archived}`（`app/domain/models.py`）；实际业务里未提供归档接口（简化）。
- `messages.status ∈ {queued, processing, completed, failed, cancelled}`；`role ∈ {user, bot, system}`。

```mermaid
stateDiagram-v2
  [*] --> queued: 用户发送（事务写 queue_order）
  queued --> processing: Worker 持会话锁处理
  queued --> cancelled: 编辑/删除/STOP 取消（仅 queued）
  queued --> queued: 运行中追问（队列上限 20）
  processing --> completed: Bot 回复 / Milo 流式回复完成
  processing --> failed: 运行错误 / 超时 / 模型失败
  processing --> cancelled: STOP 请求
  completed --> [*]
  failed --> [*]
  cancelled --> [*]
```

| 规则 | 代码事实 |
|---|---|
| 入队 | `enqueue_message`（`app/domain/messages.py`）：会话 advisory lock + 幂等键（如提供）+ 活跃消息数 < 20，写 `messages(queued)`、`inbox_events(source=chat|home, dedupe_key=chat:{message_id})` 与 `project_events`，同一事务；再入队 `process_inbox` |
| 队列满 | `MAX_QUEUE = 20`，超限 `409 message_queue_full` |
| 编辑/取消 | 仅 `queued` 消息可 PATCH/DELETE；否则 `409 message_not_editable / message_not_cancellable` |
| 顺序 | Worker 按 `queue_order ASC, created_at ASC` 取最早 queued 用户消息；同一会话由 advisory lock 串行 |
| STOP | `POST /api/conversations/{cid}/stop`：设置活跃 Ticket 的 `cancel_requested_at`、取消 `processing` 消息、默认取消排队消息（`cancel_queued` 参数可保留）、保留草稿、不改变 current/published；返回 `{stopped, ticket_id, cancelled_message_ids, preserved_draft_version_id}` |
| 流式例外 | Milo 对话回复先建 `processing` + 空 content，经 `message.delta` 增量更新，最终 `completed` 或 `failed`。若 Worker 在流式期间崩溃：`start_milo_reply` 仅当旧 `processing` 行 `updated_at` 超过 `MILO_REPLY_STALE_SECONDS`（默认 1800s）时回收（清空旧 content 重新生成）；否则跳过。Watchdog 也会把超过 `WATCHDOG_PROCESSING_TIMEOUT_SECONDS`（默认 1800s）的 Bot `processing` 消息和 `processing` Inbox 事件收敛为 `failed`（事件附带可重试 `inbox:<id>` 卡片），不再永远显示「正在输入」 |

---

## 2. InboxEvent 与 Milo Decision

`inbox_events.status ∈ {received, processing, processed, ignored, failed}`；`source ∈ {home, chat, schedule, webhook, connector, issue, dependency, manual, watchdog}`。

```mermaid
stateDiagram-v2
  [*] --> received: API/Worker 写入（dedupe_key 唯一）
  received --> processing: Worker 领取（加锁）
  processing --> processed: 已决策 / 已派发 / 已回复
  processing --> ignored: 来源不允许 / 策略暂停 / 消息已取消 / 重复
  processing --> failed: Milo 调用或结构化输出失败（写 system_problem 卡）
  processed --> [*]
  ignored --> [*]
  failed --> [*]
```

Fast Path（`app/worker/inbox_processor.py`，零 LLM）：

1. 事件已在终态 → `idempotent`；
2. 消息非 user / 已取消 / 已处理 → ignore 或幂等；
3. 项目无 owner → ignore；`source ∉ policy.allowed_sources` 或 `policy.paused` → ignore；
4. 已存在 decision / ticket → 幂等返回（除非 payload `retry_requested` 且 ticket 仍 `queued` 的重试重置）；
5. **Issue 来源**（`source ∈ {issue, dependency, manual}`）→ `_process_issue_event`：校验 assignee/依赖/活跃 Ticket/策略后**确定性创建或更新 Ticket**（`issue_id` 关联），不调用 Milo；依赖未完成则阻塞；
6. 显式 chat/home 且同 `thread_key` 有活跃 Ticket → **订阅直通**：能力路由命中拒绝/澄清时不追加；命中受支持的显式新栈时同步更新 `mandate.profile_id` 与 `capability_route`；否则记录 `mandate.follow_ups`，不调用 Milo；若 Ticket 已请求取消则 `deferred`；
7. 其余进入 Milo triage（LLM，`output_schema=MiloDecision`）。

`decisions.outcome`（`MiloOutcome`）：

| outcome | 语义 | 后续 |
|---|---|---|
| `accept` | 接为交付任务 | 创建/重置 Ticket + Assignment（Nova）、决定卡；显式 chat/home 若尚无 Issue 则 `ensure_issue_for_accepted_ticket` 建 Issue 并关联 |
| `ignore` | 闲聊/反馈/问题/Milo 可直接用工具处理的请求 | 不建 Ticket；写 decision + 决定卡；显式消息触发 Milo 对话轮（可调工具）并完成消息 |
| `stop` | owner 要求停止当前工作 | 不建 Ticket；消息 `cancelled`；写 decision/卡 |
| `would_accept` | 仅 `observe` 模式：自动模式下本会接受 | 只留审计与卡，不建 Ticket |
| `clarify` | **W9-A（`9cc8b56`）已合入**：信息不足先澄清，不接单、不建 Issue/Ticket | `prompts.MiloOutcome` 含 `clarify`；`decisions.outcome` 的 CHECK 约束 `ck_decisions_outcome_valid` 含 `clarify`（迁移 `0007_milo_clarify_outcome`）；`build_milo_decision_prompt` 与 `build_milo_chat_instructions` 已更新 clarify 语义；`finalize_decision` 对 clarify 不建 Ticket/Issue、写 decision 与决定卡、消息置 `completed`，显式消息进入 Milo 对话轮提问（流式失败回退 `DEFAULT_CLARIFY_REPLY`）。`triage-20` 未新增 clarify 标答，mock eval 仍 exit 0 |

**模式换算**（`_effective_outcome`）：显式 chat/home 事件把 `would_accept` 归为 `accept`；非显式事件在 `observe` 模式下把 `accept` 归为 `would_accept`。`auto` 模式才允许推断事件真正建 Ticket。显式请求在 `observe`/`auto` 下都有效。

---

## 3. Ticket / Assignment（执行订单）

`tickets.stage ∈ {queued, working, awaiting_answer, awaiting_review, blocked, failed, done}`；`tickets.outcome ∈ {delivered, stopped, failed, null}`；`assignments.status ∈ {queued, running, done, failed, cancelled}`。**没有 `cancelled` stage**：停止 = `stage=done` + `outcome=stopped`。

```mermaid
stateDiagram-v2
  [*] --> queued: 创建 Ticket + Assignment(queued)
  queued --> working: Worker 开始 attempt（start_attempt）
  working --> awaiting_answer: Agno 暂停（requires_confirmation / user_input / OAuth）
  awaiting_answer --> working: 回答到达（幂等，continue_run）
  working --> done: 交付成功（outcome=delivered）
  working --> done: STOP（outcome=stopped，草稿保留）
  working --> failed: 不可恢复错误 / 重试耗尽 / watchdog 超时
  queued --> blocked: watchdog 排队超时
  blocked --> queued: owner 重试（retry）
  failed --> queued: owner 重试（retry）
  awaiting_answer --> failed: watchdog 恢复超时 / 请求过期
  done --> [*]
  failed --> [*]
```

| 概念 | 代码事实 |
|---|---|
| 活跃阶段 | `app/domain/tickets.py` 的权威定义 `ACTIVE_TICKET_STAGES = (queued, working, awaiting_answer, awaiting_review)`；终态 = `done, failed`。仓库里另有同名局部常量：`app/domain/canvas.py` 为 `bot_ticket` 派生边多含 `blocked`（`("queued","working","awaiting_answer","awaiting_review","blocked")`，blocked 工单仍等 owner 重试，保留 bot→ticket 连线）；`app/domain/conversations.py`（`find_active_ticket`）与 `app/domain/messages.py` 各自复制的元组不含 `blocked`（与 tickets.py 一致）。W10 未统一引用，改语义时需同时核对这三处（D14） |
| `awaiting_review` | 枚举存在，但当前主链的交付确认由 Pip/owner 发布 API 承担；代码中未把它作为生成主链的必经阶段（简化） |
| Assignment attempt | 一次 Ticket 可有多次 attempt；失败重试创建新 Assignment 或复用 queued；暂停时 assignment 保持 `running`，`run_id/session_id/root` 写入 ticket mandate，`requests` 行是恢复锚点（`app/domain/tickets.py` 文件头） |
| 暂停 / 恢复 | HITL：Agno requirement → `requests(pending)` + `cards` → `POST /api/requests/{id}/respond`（幂等）→ 事务标记 answered → 入队 `resume_requirement` → `continue_run`；跨重启恢复由集成测试覆盖（真实浏览器暂停 run 未验证，见 [`../implementation/gate-final.md`](../implementation/gate-final.md)）；惰性过期分支由 `respond_to_request` 只 `flush`，API 层在 `request_expired` 时提交后再返回 410（W10-FIX-C）。**运行超时计时**：`_fail_timed_out_assignments` 跳过 `awaiting_answer`/`awaiting_review`（等待用户不是卡住；恢复超时由 `_fail_stale_awaiting_answer` 按 claim/answered 时间单独收敛）；`resume_requirement` 认领请求时在 `ticket.mandate.runtime.resumed_at` 记录恢复时间，watchdog 以 `max(assignment.started_at, resumed_at)` 作为运行超时基准；`runtime.active_run` 记录 run claim/租约（见下） |
| 重试 | 只允许 `failed/blocked` 且 `mandate.error.retryable` 不为 `false`（当前不可恢复码为 `dependency_not_allowed`、`source_limits_exceeded`）的 Ticket 重试（否则 `409 ticket_not_retryable`）；把 stage 置回 `queued`；`cancelled` 的 ticket 不存在于枚举而是 `done+stopped` |
| 并发 run claim | `_run_ticket_attempt` 在会话/项目锁内重新加载 Ticket 后检查 `mandate.runtime.active_run`（`run_id/assignment_id/started_at/expires_at`，租约默认取 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`）：租约有效时重复投递返回 `already_running`，不启动第二个 Nova run；租约过期（Worker 崩溃）允许回收。暂停/失败/完成/停止/重试都会清除 claim。立即入队的 `run_ticket_attempt` 带 per-ticket `queueing_lock`；`create_requests_from_requirements` 按 `(project_id, run_id, requirement_id, ticket_id)` 幂等去重（重复暂停回调不重复建 request/card） |
| 追问 | `mandate.follow_ups` 记录同线程追加消息；命中受支持的显式新栈时更新 `mandate.profile_id`/`capability_route`，后续草稿按新 profile 生成；Ticket 收尾时 `_drain_followups_and_finalize` 处理 |
| System problem | 失败/超时/卡住写 `system_problem` 卡（同 ticket 只保留一张 pending，可重试），不把失败伪装成成功 |

---

## 4. Issue（项目工作项）

`issues.status ∈ {todo, in_progress, in_review, done}`；`priority ∈ {low, medium, high}`；`assignee_type ∈ {agent, owner, none}`；`blocked` 是派生字段（不落列）。

```mermaid
stateDiagram-v2
  [*] --> todo: 创建（owner 或 Milo create_issue）
  todo --> in_progress: 活跃 Ticket（queued/working/awaiting_*）
  in_progress --> in_review: 关联 Ticket done + outcome=delivered
  in_review --> done: owner 验收（PATCH status=done）
  in_review --> todo: owner 改回 / 重新派发条件满足
  in_progress --> todo: owner 改回（Ticket 停止/失败不自动推进）
  todo --> todo: 依赖未完成（blocked 派生）/ 策略暂停
  done --> [*]
```

| 规则 | 代码事实（`app/domain/issues.py`） |
|---|---|
| 投影 | `sync_issue_status_for_ticket`：有关联活跃 Ticket → `in_progress`；无活跃但有 `done + delivered` → `in_review`；Issue 已 `done` 不回头改；`stopped/failed` **不自动推进** |
| 人工验收闸门 | `done` 只由 owner 在 Issue 抽屉点「验收通过」或 PATCH `/api/issues/{id}` 写入；`in_review` 时抽屉显示「任务已交付，等待你验收；通过后状态变为已完成」 |
| Milo 是否能改 done | **不能**：Milo 的低风险写工具 `update_issue` 对 `status=done` 返回 `validation_error`（提示 owner 走验收），Issue 保持不变；owner `PATCH /api/issues/{id}` 仍可直接写 `done`（W10-FIX-C；测试 `tests/regressions/test_w10_known_gaps.py::test_milo_update_issue_cannot_mark_issue_done`、`tests/test_w6_4_milo_tools.py`） |
| 自动派发 | `maybe_dispatch_issue`：必须 `assignee_type=agent`、Issue 为 `todo`、无未完成依赖、无活跃 Ticket、项目未暂停 → 写 `inbox_events(source=issue|dependency|manual, dedupe_key=...)`；Milo `create_issue` 工具走同一 `create_issue(auto_dispatch=True)` |
| 依赖就绪 | `notify_dependents_ready`：Issue 变 `done` 后，对所有依赖它且 `todo` + 已分配 Agent 的 Issue 写 `source=dependency` 事件 |
| 禁环 | 写入依赖时先 `lock_project(session, project_id)`（项目 advisory lock）串行化环检测与插入，再由 `_would_create_cycle` 拒绝环；重复边 `409 issue_dependency_exists`；并发反向加边由项目锁保证最多一条成功（W10-FIX-C；测试 `tests/test_w7_quality_edges.py::test_concurrent_reverse_dependencies_do_not_create_cycle`） |
| 编号 | 项目内 `number` 唯一约束 + 项目行锁分配（`allocate_issue_number`）；`key` 如 `SA-12` |
| 删除/评论 | 本版无 Issue 删除/评论接口（ADR-0011 补充） |

---

## 5. Version / Build

`versions.status ∈ {draft, verified, failed}`；`source_type ∈ {chat, issue, restore, system, manual_edit}`；`builds.status ∈ {pending, running, passed, failed}`。**没有 `building` 版本状态**——“构建中”由 `builds(pending/running)` 与前端活动卡表达。CAP-10b 新增 `versions.pinned`（置顶保护）、`versions.deleted_at`（软删/回收站，不在 `status` 枚举内）与 `versions.preview_expires_at`（预览 TTL，过期由 Host 返回 410 `preview_expired`）。

```mermaid
stateDiagram-v2
  [*] --> draft: Nova 写入草稿（ensure_draft_version）
  draft --> verified: 构建通过 + Pip 判定 pass（硬规则不可被推翻）
  draft --> failed: 构建/验证失败或修复轮耗尽（≤2 轮）
  draft --> draft: STOP 后保留草稿（不推进 current/head/published）
  verified --> [*]: 历史不可变
  failed --> [*]
```

| 规则 | 代码事实 |
|---|---|
| 修复轮 | `MAX_REPAIR_ROUNDS = 2`（`app/worker/version_pipeline.py`）；构建失败/Pip 不通过把失败清单回喂 Nova 重跑，耗尽后版本 `failed` + `system_problem`/warning 卡 |
| 指针 | 只有 `finalize_verified_in_session` 等 domain 函数更新 `conversations.current_version_id/current_branch` 与默认分支 `projects.head_version_id`；`projects.published_version_id` **只由发布 API 改** |
| 恢复 | `restore_version(target)`：只允许 `verified` 且 artifact 存在；新建 `verified` 版本（`source_type=restore`、`restored_from_version_id=target`、复制 files/artifact/eval），更新会话 current 与默认分支 head；**不覆盖历史、不自动发布** |
| 手动编辑 | `source_type=manual_edit`：`create_manual_edit_version` 从源版本复制文件树创建新 `draft` → `evaluate_manual_edit_version` 构建 + 硬规则 + Pip → `verified` / `failed`；同项目已有进行中 manual_edit draft 返回 `409 edit_in_progress`；源版本正在构建返回 `409 version_building` |
| 编号 | 项目级 advisory lock（`version_pipeline.py` 创建草稿）+ `unique(project_id, number)`；恢复也取 `max(number)+1` |
| 预览 / 发布 | 只有 `verified` 可生成预览链接（`POST .../preview-link`，幂等/可轮换，写 `preview_expires_at=now+RETENTION_PREVIEW_TTL_DAYS`）或发布（`POST /api/projects/{pid}/publish`）；`slug` 首次发布后锁定；预览过期 Host 返回 410 `preview_expired`，重新调用 preview-link 续期/轮换，重新发布启用了预览的版本也会刷新 `preview_expires_at`（不自动开启已禁用预览），已发布 `<slug>` 不受影响；详见 [架构 §6.6](../architecture/04-runtime-views.md) |
| 版本保留 / 回收站（CAP-10b） | 每项目保留最近 `RETENTION_VERSION_KEEP_COUNT`（默认 20）个 verified + `published_version_id` + `pinned` + `head_version_id`/`conversations.current_version_id`；超出集合的 verified 与超过 `RETENTION_DRAFT_TTL_DAYS`（默认 7）的 draft/failed（跳过构建中/活跃 Ticket）软删：`deleted_at=now`、关预览、删 `DATA_DIR/drafts/<id>`，移除 version/preview 画布节点（`canvas_revision`+1、`canvas.updated`），读取路径排除已软删版本（默认 diff 对软删父版本按空基线，资产 `referenced_by_versions`/`restored_from` 隐藏软删版本）；`restore_deleted_version` 可在回收站期恢复（verified 版本重建缺失 version 节点，preview 仅不存在或恢复版本即 head 时更新，写 `version_restored`）；`deleted_at` 超过 `RETENTION_TRASH_DAYS`（默认 7）后物理删除版本行并级联 artifacts/builds/version_assets，删除 version/preview 画布节点（revision+1、`canvas.updated`）；published/head/current/pinned 再次检查后不删；GC/清理行锁顺序 `versions → projects → canvas_items` |

### 5.1 RuntimeInstance（L3/L4 运行实例，CAP-10c #188/#202/#204）

`runtime_instances` 一应用一行（`uq_runtime_instances_project_id` 保证每应用 1 副本）；`state ∈ {sleeping, waking, running, stopping, failed, wake_failed}`，`tier ∈ {L3, L4}`。服务层 `app/domain/runtime.py`（模型/迁移 `alembic/versions/0010_runtime_lifecycle.py`）实现状态机与适配接口，真实 L3/L4 运行时仍属 #165/#166（当前仅 `StubRuntimeAdapter`）。

```mermaid
stateDiagram-v2
  [*] --> sleeping: 创建 runtime 行 / 停止完成
  sleeping --> waking: 首个请求（wake_attempts+1）
  waking --> running: adapter.wake/status 成功
  waking --> wake_failed: 超时/失败（可重试）
  waking --> stopping: 清理钩子停止
  running --> stopping: 空闲/最大运行时长到期或清理钩子
  running --> failed: invoke 失败（可重试）
  stopping --> sleeping: adapter.stop 成功
  stopping --> failed: 状态机保留边（当前无自动路径）
  failed --> waking: 下一请求重试
  wake_failed --> waking: 下一请求重试
```

| 规则 | 代码事实 |
|---|---|
| 状态迁移 | `ALLOWED_TRANSITIONS`：`sleeping→waking`；`waking→running/wake_failed/stopping`；`running→stopping/failed`；`stopping→sleeping/failed`；`failed/wake_failed→waking`；其余 `RuntimeTransitionError`。PR2a 删除 4 条直达 `sleeping` 边；`running → stopping → sleeping` 必须经 `stopping` 且 `adapter.stop` 成功；`stopping → failed` 仅保留边，stop 失败保持 `stopping` + `failure_reason=stop_failed: ...`（可重试） |
| 服务/适配契约 | `RuntimeAdapter` Protocol（`wake/stop/status/invoke`，受 `timeout_seconds` 约束、不得回调 DB）；`StubRuntimeAdapter` 内存 fake；`ensure_runtime_ready`/`execute_runtime_request`：首个请求置 `waking` 后锁外 `wake`，返回 `ready=false/retryable=true/retry_after_seconds=1` 加载态；后续请求 `status` 推进，`running` 后锁外 `invoke`；`invoke` 只有 `outcome.state == "running"` 才标记 `executed` |
| 并发/幂等 | 短事务 `lock_project →（需要时）lock_quota_owner → runtime 行 FOR UPDATE`；adapter 调用全部在事务/锁外；`wake_attempts` 代次栅栏只允许匹配当前 attempt 的 `_finalize_wake` 落库（旧 attempt 忽略并写 `runtime_wake_stale_ignored`）；`wake_timeout` 以 `wake_started_at + RUNTIME_WAKE_TIMEOUT_SECONDS + 5s` 宽限判定；真实 adapter 须按 `runtime_id` 幂等/单飞；`uq_runtime_instances_project_id` 单副本 |
| 配额 | CPU-秒按 `owner_token_hash + usage_day`（UTC）汇总，跨日重置；超限 429 `runtime_quota_exceeded`（`scope=owner_daily_cpu_seconds`、`limit/used/reset_at/retry_after_seconds`、`Retry-After`）并写 `quota_rejected` warning；在途并发可超发为已知局限（接 #166 前预留额度） |
| 周期收敛 | `runtime_watchdog`（Procrastinate cron `* * * * *`；`RUNTIME_WATCHDOG_INTERVAL_SECONDS=60` 仅作 stale stopping 宽限、`RUNTIME_WATCHDOG_BATCH_LIMIT=200` 限批）：`running` 超空闲/`max_run_seconds` → `stopping→adapter.stop→sleeping`；`waking` 超时（+5s）→ `wake_failed`；stale `stopping` 重试 stop；stop 失败保持 `stopping` 并计 `stop_failed`；逐行短事务 `SKIP LOCKED`，重复执行幂等 |
| 清理钩子 | `cleanup_project(mode="archive"/"delete")` 进入自身事务前先经独立短事务停止 runtime（`runtime_stopped`）；`run_retention_gc` 回收站版本物理清理命中 runtime `version_id` 时在项目事务提交后停止（`runtimes_stopped`）；stop 失败保留 `stopping`/`failure_reason` 并记 `runtime_stop` failure；owner 隔离、幂等；不持长事务、adapter.stop 锁外；调用方 session 不得带未提交写/行锁 |
| 已知局限 | 无 HTTP 路由/503 映射（#166）、无 `/metrics`、单节点无 HA；CPU-秒来自 adapter 返回值非 cgroup；`failed/wake_failed` 无直达 `stopping` 边，清理钩子不停止这两态；cleanup 后并发请求仍可再次唤醒直到 #166 项目状态门禁；详见 [`limits.md`](limits.md) §11 |

---

## 6. Request / Card（人对 Agent 的闸门）

`requests.status ∈ {pending, answered, expired, cancelled}`；`requests.kind ∈ {approval, question, oauth}`；`cards.state ∈ {pending, answered, completed, dismissed, expired, cancelled}`。

```mermaid
stateDiagram-v2
  [*] --> pending: Agent 暂停 / 需要审批或信息 / OAuth 请求
  pending --> answered: owner 提交（approve/deny/always_allow/answer/complete）
  pending --> expired: TTL 到期（watchdog） / 工单关闭
  pending --> cancelled: 工单停止 / 撤回请求
  answered --> [*]: 重复提交返回同一结果（幂等）
  expired --> [*]
  cancelled --> [*]
```

| 规则 | 代码事实 |
|---|---|
| 幂等回答 | `respond_to_request`：同一 request 已 `answered` 且答案相同 → `idempotent=true`；不同答案 → `409 request_already_answered`；`expired` → `410 request_expired`；`cancelled` → `409 request_cancelled` |
| `always_allow` | `_append_always_allow_rule` 向 `policies.rules` 追加 `type=always_allow` 规则（上限 100 条 / 32KB），可撤销；只在 owner 项目生效 |
| 写工具审批 | 连接器写工具（`write_policy=approval`）构造为 Agno `requires_confirmation_tools`；未批准不执行；`write_policy=deny` 直接不构造该工具 |
| 请求过期 | Watchdog `_expire_requests` 把过期 pending 请求标记 `expired` 并把卡片标 `expired` |
| OAuth | `CONNECTOR_PROVIDER=composio`（W9-C `fc27a49`）：Composio connect link → 回调校验 connected account `ACTIVE` + slug 匹配 → 创建 Session MCP（`POST /api/v3.1/tool_router/session`）并置 `connected`、`is_mock=false`；mock 授权回调保留用于开发/测试（账号 `is_mock=true`）。真实 API 冒烟通过；**浏览器 OAuth 同意往返未实测**，见 [连接器文档](prompting-skills-connectors.md) |

---

## 7. Agent 定义与 HITL 暂停/恢复

| 对象 | 状态 / 规则 | 代码事实 |
|---|---|---|
| Agent 定义 | `agent_definitions`（`is_template`、项目级克隆、`instructions`、`soul`、`model_config`、`tools_whitelist`、`triggers`、`revision`） | 项目创建时克隆 Milo/Nova/Pip/Scout；修改 instructions/soul/model/skills/tool grants → `revision++` 并使 factory 缓存失效（`factory.cache_key` 含 revision、soul、模型、工具白名单、skills hash、schema） |
| 会话级团队 | `conversation_agents(conversation_id, agent_definition_id)`；Milo 始终包含且不可移除 | 未加入该会话的 Agent 不可被调度 |
| HITL 暂停 | Agno run 暂停 → `hitl.create_requests_from_requirements` 写 `requests` + `cards`；ticket `awaiting_answer`；assignment 保持 `running`；run/session/root 记在 mandate | 恢复由 `resume_requirement` 任务执行 `continue_run`；重复 answer 被幂等拦截 |
| 取消 | STOP 或 watchdog 触发 `cancel_ticket`；Agno run 中断；pending requests 置 `cancelled`；ticket `done + outcome=stopped`；草稿保留 | 真实浏览器内“暂停 run → 重启 worker → 恢复”仍未验证（集成测试覆盖） |

---

## 8. Always-on：同一套状态机的另一种入口

调度器不拥有第二套执行状态——`schedule_scan`、`webhook`、`look_around`、`dispatch_outbox` 只负责把事件写入既有表或修改既有状态：

| 任务 | 周期 | 行为 | 幂等/去重 |
|---|---|---|---|
| `schedule_scan`（`app/worker/always_on.py`） | 每分钟 `* * * * *` | 取到期 `schedules`，写 `inbox_events(source=schedule)`，推进 `next_run_at` | `dedupe_key = schedule:tick:{schedule.id}:{instant}`，唯一约束 `(project_id, dedupe_key)`；扫描对 due 行加锁；`schedule:manual` 用随机 UUID（每次手动运行都新建） |
| `watchdog_tick` | 每 5 分钟 `*/5 * * * *` | ① 过期 pending requests → `expired`；② 运行超时 assignment（默认 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`，跳过 `awaiting_answer/awaiting_review`，并按 `resumed_at` 刷新基准）→ ticket `failed` + `system_problem` 卡；③ 排队超时（默认 `WATCHDOG_QUEUE_TIMEOUT_SECONDS=900`）→ 若已有 `cancel_requested_at` 先走 `stop_ticket`（`done+stopped`，不清除 STOP 标记），否则 ticket `blocked` + 可重试卡；④ `working` 但无 running assignment、以及 `awaiting_answer` 且无 pending request 超时 → 清理/失败；⑤ 超时 `processing` 的 Bot Milo 消息与 Inbox 事件 → `failed`（事件附可重试卡）；⑥ 超过 `ASSET_JOB_STALE_SECONDS`（默认 900s）仍 `running` 的 `asset_jobs` → 重新入队 `asset_job` | 全部幂等；终态/blocked 跳过；使用 `SELECT ... FOR UPDATE SKIP LOCKED`；**不是 LLM 判断跑偏**，只检查时间窗与状态一致性 |
| `retention_gc`（CAP-10b + CAP-10c 钩子） | 每小时第 17 分钟 `17 * * * *` | `app/domain/retention.py:run_retention_gc`：版本软删与回收站到期物理清理、草稿/失败 TTL、无引用资产超 TTL 物理删除（published/pinned 引用只归档，不物理删除）、`builds.log` TTL 置 NULL、`DATA_DIR/assets` 孤儿文件与 `DATA_DIR/drafts` 临时目录扫描；物理清理命中运行中 runtime 版本时提交后经 `stop_runtime_for_project` 停止（`runtimes_stopped`） | 每个项目只取项目 advisory 串行（纯删除路径，不取 owner advisory）且逐项目独立事务提交（孤儿/临时目录各自独立事务）；runtime 停止用独立短事务（project advisory → owner advisory → runtime 行锁，adapter.stop 锁外，stop 失败记 `runtime_stop` 并保留 `stopping`）；单项目每阶段 `RETENTION_BATCH_LIMIT`（回收站与资产候选先 SQL 过滤受保护/已归档行再 LIMIT）；资产文件在 DB 删除提交后 unlink；重复执行幂等；savepoint 隔离单条失败并写 `gc_item_failed`，下周期重试 |
| `runtime_watchdog`（CAP-10c PR2a/PR2b） | 每分钟 `* * * * *` | `app/worker/always_on.py:runtime_watchdog` → `run_runtime_watchdog`：超空闲/`max_run_seconds` 的 `running` → `stopping → adapter.stop → sleeping`；超时 `waking` → `wake_failed`；stale `stopping` 重试 stop；owner 作用域可选 | 逐行短事务 `lock_project → runtime 行 SKIP LOCKED`，adapter.stop 锁外；逐行取当前时间（测试可注入 `now`），重复执行幂等；`RUNTIME_WATCHDOG_INTERVAL_SECONDS=60` 仅作 stale stopping 宽限（cron 固定每分钟），`RUNTIME_WATCHDOG_BATCH_LIMIT=200`；结构化日志 `runtime_watchdog_completed` |
| `recover_stalled_jobs` | 每分钟 `* * * * *` | 扫描 Procrastinate `doing` job：worker 缺失或心跳超过 `WORKER_STALLED_JOB_TIMEOUT_SECONDS`（默认 60s）→ 重置为 `todo` 并 `attempts+1` 重新入队；达到 `WORKER_STALLED_JOB_MAX_ATTEMPTS`（默认 3）→ 标记 `failed` | 不依赖 `get_stalled_jobs`（3.12 为 async manager API）；同一 `queueing_lock` 已有 `todo` job 时跳过；在 `procrastinate_jobs` 行锁 `SKIP LOCKED` 内执行 |
| `dispatch_outbox` | 每分钟 | `ui` 通道消息写入即 `sent` 并广播 `system.notice`；`email` / `composio` 保持 `pending` 占位（不调外部服务） | 只处理 pending；每次最多 100 条 |
| `look_around` | 每天 09:00（另有项目级按需） | 确定性只读巡检：读当前版本/Issue/工单/卡片/定时摘要，出 `suggestion_chips` 卡；不改业务状态、不调 LLM | 结果幂等由卡片/事件路径保证 |
| Procrastinate 周期任务 | 各任务 `periodic_id` | 跨副本只需启动多个 worker | 依赖 `procrastinate_periodic_defers` 唯一约束 `(task_name, periodic_id, defer_timestamp)` + `ON CONFLICT DO NOTHING`（T0 证据：`docs/implementation/spikes/T0-02.md`） |

> 多 worker / 多副本的 run 并发准入（owner 2 / 全局 4，进程内信号量）见 [`limits.md`](limits.md)；失效重投靠 `queued` 状态与幂等任务。幂等任务配置有界异常重试（`RetryStrategy(max_attempts=3, wait=2, linear_wait=2)`，`auto_name` 保持 `retry=0`），SIGKILL 留下的 `doing` job 由 `recover_stalled_jobs` 周期回收。

---

## 9. 人类确认闸门与边界（汇总）

| 闸门 | 位置 | 已实现 | 缺口 |
|---|---|---|---|
| 人工验收 Issue | `issues.status` `in_review → done` | 领域投影 + Issue 抽屉按钮 + PATCH | Milo `update_issue` 未禁止 `done`（见 §4） |
| 写工具审批 | MCP 写工具 / `requires_confirmation_tools` | 卡片 + `/api/requests/{id}/respond` + `always_allow` 规则 | 真实 Composio 写工具审批未在真实环境端到端验证（真实只读调用冒烟通过；mock 路径已验证） |
| OAuth 授权 | `connector_auth` 卡 / OAuth 回调 | mock 完整；真实 Composio（`fc27a49`）connect link → 回调校验 ACTIVE → Session MCP 已实现，真实 API 冒烟通过 | 浏览器 OAuth 同意往返未实测 |
| 发布上线 | `POST /publish`（owner 显式） | verified 校验、slug 锁定、entry_route 校验 | 无审批卡，由 owner 直接按钮触发（有意设计） |
| 停止 | STOP | `cancel_requested_at` + 取消消息 + 保留 draft | 真实运行中 UI 停止已在 W4 验证，但极端竞态靠测试覆盖 |
| W9-A 澄清 | Milo triage `clarify` | 已合入（`9cc8b56`）：MiloOutcome/迁移 0007/提示词/对话轮；clarify 不建 Ticket/Issue | `triage-20` 未新增 clarify 标答 |
