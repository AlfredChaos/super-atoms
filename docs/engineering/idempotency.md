# 幂等与一致性设计（Idempotency & Consistency）

> **状态**：2026-12-29（W9-D #93）。以当前 `main` 代码为准：`app/domain/idempotency.py`、`app/domain/locks.py`、`app/domain/messages.py`、`app/domain/webhooks.py`、`app/domain/issues.py`、`app/domain/schedules.py`、`app/worker/version_pipeline.py`、`app/worker/asset_jobs.py`、`app/api/events.py`、`alembic/versions/*`。  
> **相关**：[架构 §6.8 故障恢复](../architecture/04-runtime-views.md)、[限流与限额](limits.md)、[生命周期与状态机](lifecycle-state-machines.md)、[API 错误与枚举](../api/12-errors-enums-schemas.md)。  
> **口径**：这不是一份“已保证 exactly-once”的声明。系统的基本模型是**至少一次投递（Procrastinate）+ 领域状态机 + 唯一约束 / 幂等键**，失败重放要么无副作用、要么返回同一结果；已知缺口列在 §6。

## 0. 一句话结论

一致性靠四层：① **入口幂等**（`Idempotency-Key` + 24h 重放，目前仅 home/messages/手动编辑/restore/issues dispatch 支持）；② **入站去重**（`inbox_events(project_id, dedupe_key)` 唯一约束 + webhook HMAC/64KB/±300s）；③ **状态机 + 行锁/唯一约束**（会话 advisory lock、project advisory lock、版本号、Issue 编号、`build_id`、`request.id` 一次性回答、`canvas_revision` 乐观锁）；④ **原子提交 + 提交后入队**（Web 只写库与任务表，Worker 任务可重放）。**没有**全局 exactly-once；同 key 复用不同请求体会返回 `409 idempotency_key_conflict`（§1）。

```mermaid
flowchart LR
  R["请求 / 事件"] --> L1["① 入口幂等<br/>Idempotency-Key · 24h 重放"]
  L1 --> L2["② 入站去重<br/>inbox_events(project_id, dedupe_key)"]
  L2 --> L3["③ 状态机 + 锁 / 唯一约束<br/>advisory lock · 版本号 · request.id · canvas_revision"]
  L3 --> L4["④ 提交事务 → 提交后入队<br/>Worker 任务可重放"]
```

---

## 1. Idempotency-Key 服务

**位置**：`app/domain/idempotency.py`；表 `idempotency_keys`（迁移 `0002_idempotency_keys`）。

| 属性 | 实现 |
|---|---|
| 主键 | `(owner_token_hash, route, key)`；即同 owner + 同路由 + 同 key 才互换 |
| 字段 | `request_hash`（SHA-256 指纹）、`status_code`、`response_body` (JSONB)、`created_at` |
| 键校验 | `Idempotency-Key` 去空白后非空参与；长度 > `MAX_IDEMPOTENCY_KEY_LENGTH = 128` → `422 validation_error`；缺省则不做入口幂等（领域去重仍生效） |
| TTL | `IDEMPOTENCY_TTL_HOURS = 24`；`is_fresh(created_at, now)` 判断 |
| 并发 | 先取 `pg_advisory_xact_lock`（namespace `2`：`owner + route + key`），再 `SELECT ... FOR UPDATE` 行；同 key 并发请求串行化 |
| 重放 | **24h 内**命中行 → 先比较 `request_hash`：一致则返回首次保存的 `status_code` 与 `response_body`，不重复执行业务；不一致返回 `409 idempotency_key_conflict` |
| 过期 | 超过 24h 的行视为不存在；新的成功响应会覆盖旧行（`existing.request_hash/status_code/response_body/created_at` 更新），**不返回 409** |
| 锁顺序 | 必须**先取幂等锁、再取会话锁**（`locks.py` 文档约定），避免死锁 |

> **指纹校验（W10-FIX-C）**：`find_replayed_response()` 与 `enqueue_message()` 共用 `ensure_idempotency_match()`；24h 内命中行时若 `existing.request_hash != idempotency.request_hash` 抛 `AppError("idempotency_key_conflict", status_code=409)`。`request_hash` 为空字符串的历史行按旧行为放行（迁移 `0002` 列为 `NOT NULL`，正常写入总有指纹）。

### 1.1 哪些入口支持 `Idempotency-Key`

| 路由 | 支持 | 保存时机 | 备注 |
|---|---|---|---|
| `POST /api/home/messages` | ✅ | `enqueue_message` 事务内（`202` + body） | 重放返回首次消息响应 |
| `POST /api/conversations/{cid}/messages` | ✅ | 同上 | 同上；`route` 含具体 conversation id |
| `POST /api/issues/{id}/dispatch` | ✅ | 不用 `idempotency_keys`；用 `dedupe_key = manual:{issue_id}:{key}` 查/建 InboxEvent | 先校验归属与 `instruction` 形状，再按 `dedupe_key` 重放（早于活跃 Ticket/依赖/策略检查）：同 key 即使已建活跃 Ticket 仍返回首次 `event_id`；不同 key 仍按前置条件报 409（如 `issue_has_active_ticket`） |
| `PUT /api/versions/{vid}/files/{path}`（手动编辑） | ✅ | 创建 manual_edit 版本后保存 `201` | `route` 含 version id 与 path |
| `POST /api/projects/{pid}/versions/{vid}/restore` | ✅ | 创建 restore 版本后保存 `201` | 同一 key 不重复建版本 |
| 其余写接口（创建项目、Issue、Schedule、Webhook、资产上传、publish/unpublish、respond、skill 安装、connector 授权、eval 运行、canvas 写） | ❌ | — | 依赖资源约束/状态机/自然幂等（如 `respond` 按 `request.id`、`publish` 重复切同一指针、canvas `base_revision`）；说明见下方与 §6 |

**自然幂等的写接口**（没有 `Idempotency-Key` 但不该/不会重复产生副作用）：

- `POST /api/requests/{id}/respond`：已回答且答案相同 → 200 + `idempotent=true`；不同答案 → `409 request_already_answered`；`expired` → `410`；`cancelled` → `409`；不会重复 `continue_run`。
- `GET /api/connectors/oauth/callback`：`requests.status` 一次性；callback 重放返回同一终态（mock 路径）或失败态。
- `POST /api/projects/{pid}/publish` / `unpublish`：切指针是幂等的；重复发布同一版本不产生新版本。
- Issue 创建/分配/依赖就绪：`inbox_events` 的 `dedupe_key=issue:{id}:created` / `dependency:...` 等 + 活跃 Ticket 检查（`issue_has_active_ticket`）。
- `POST /api/projects/{pid}/canvas/nodes`：同一 `(project_id, item_type, ref_id)` 已存在时返回已有节点（`created=false`），但仍需通过 `base_revision` 检查。
- `POST /api/projects/{pid}/versions/{vid}/preview-link`：幂等（已有 slug 直接返回；`rotate=true` 才轮换）。

---

## 2. 入站事件去重

### 2.1 InboxEvent 唯一约束

- 表：`inbox_events`，唯一约束 **`uq_inbox_events_project_dedupe (project_id, dedupe_key)`**（迁移 `0001_p0_schema.py`）。
- 键的生成：

| 来源 | `dedupe_key` |
|---|---|
| chat / home 消息 | `chat:{message_id}` |
| Issue 创建自动派发 | `issue:{issue_id}:created` |
| 手动派发（带 `Idempotency-Key`） | `manual:{issue_id}:{key}`；不带 key 用随机 hex |
| 定时到点 | `schedule:tick:{schedule.id}:{dedupe_instant.isoformat()}`（夏令时回拨按同一瞬间折叠） |
| 定时「立即运行」 | `schedule:manual:{schedule.id}:{uuid4}`（每次新事件，有意不去重） |
| Webhook | `X-Idempotency-Key` → `webhook:{endpoint.id}:{key}`；缺省 `webhook:{endpoint.id}:{body_sha256}:{timestamp // 300}` |

- 写入路径在 `lock_project` / 会话锁 / `FOR UPDATE` 行锁内先查后插；数据库唯一约束是最后防线。
- 处理幂等：Worker 对终态事件直接 `idempotent`；已有 decision/ticket 时不再重复创建（`existing_decision_for_event` / `existing_ticket_for_event`）。

### 2.2 Webhook 入站（`app/domain/webhooks.py`、`app/api/webhooks.py`）

| 防护 | 行为 |
|---|---|
| HMAC-SHA256 | 签名 = HMAC(secret, `f"{timestamp}.".encode() + raw_body`)，常量时间比较；secret 由 master key 派生（`whsec_` 前缀），**列表 API 不返回 secret** |
| 时间戳窗口 | `X-Super-Atoms-Timestamp` 必须为整数且与当前时间差 ≤ `WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS = 300`；缺失/非法/过期 → `401 webhook_timestamp_invalid`；签名错 → `401 webhook_signature_invalid` |
| 流式大小限制 | body 上限 `MAX_WEBHOOK_BODY_BYTES = 64 * 1024`，超限 `413 payload_too_large`（先限流再读 body，见 [limits.md](limits.md)） |
| 幂等 | `X-Idempotency-Key`（≤128）或 body hash + 300s 时间桶去重；重复返回已有事件（`duplicate=true`，200/202 语义见 API） |
| 不可信输入 | payload 带 `untrusted: true`；只进 Inbox，按数据交给 Milo/Worker，不直接触发写工具 |

---

## 3. 队列、任务与调度的幂等

| 机制 | 实现 | 说明 |
|---|---|---|
| 消息入队 | 可选 `Idempotency-Key` + 会话锁 + 队列元数据 | 同一 key 重放不新建消息/Inbox 事件 |
| 异常重试 | 幂等任务（`process_inbox`/`run_ticket_attempt`/`resume_requirement`/`cancel_ticket`/`build_version`/`retry_card_action`/`run_eval`/`asset_job`）配置 `RetryStrategy(max_attempts=3, wait=2, linear_wait=2)`（有界线性退避）；`auto_name` 显式 `retry=0` | 未知异常最多重试 3 次（2s/4s/6s），之后 job `failed`；任务重放读取 DB 当前状态 |
| 停滞 job 回收 | `recover_stalled_jobs` 周期任务（每分钟）：Procrastinate `doing` job 的 worker 缺失或心跳超过 `WORKER_STALLED_JOB_TIMEOUT_SECONDS`（默认 60s）→ 重置 `todo` 并 `attempts+1`；超过 `WORKER_STALLED_JOB_MAX_ATTEMPTS`（默认 3）→ `failed` | 解决 SIGKILL 后 job 永停 `doing`；同 `queueing_lock` 已有 `todo` job 时跳过（不重复堆积） |
| `process_inbox` | 事件锁（进程内）+ 会话/项目 advisory lock + `FOR UPDATE` + 终态检查；Milo 流式 `processing` 行超过 `MILO_REPLY_STALE_SECONDS`（默认 1800s）可被 `start_milo_reply` 重置重新生成 | 重复投递返回 `idempotent`；同 thread 有活跃 Ticket 时写 `follow_ups` 而非新建；崩溃遗留的 Bot `processing` 消息 / `processing` Inbox 事件由 watchdog 收敛为 `failed`（事件可重试） |
| `run_ticket_attempt` | 只处理 `ticket.stage='queued'` 且存在 `queued/running` assignment；active-run 准入限流不足时**延迟重投**（不改状态、不出失败卡）；`working` 恢复路径同样先通过准入；DB run claim（`ticket.mandate.runtime.active_run` 含 `expires_at` 租约）有效时重复投递返回 `already_running`；立即入队带 per-ticket `queueing_lock` | 重复 job 在终态/已运行时返回；暂停时 assignment 保持 `running`，恢复锚点是 `requests`；`resume_requirement` 记录 `resumed_at` 刷新运行超时基准；`awaiting_answer/awaiting_review` 不被运行超时 watchdog 误杀 |
| `resume_requirement` | 先事务性 claim 已回答请求（`resume_claim`），重复任务为空操作 | 过期的 `awaiting_answer` 由 watchdog 收敛 |
| `cancel_ticket` | 幂等：终态直接返回；设置 `cancel_requested_at` + 取消 pending requests | — |
| `build_version` | `build_id` 幂等（`pipeline.build_id` 写入 ticket mandate；重复调用同一 build 复用/返回已记录结果）；`builds.status` 只前进 pending→running→passed/failed | `MAX_REPAIR_ROUNDS = 2`；STOP 后不写 verified |
| `manual_edit` 构建 | `versions.source_type=manual_edit` 且 `status=draft` 唯一进行中（`409 edit_in_progress`）；重复入队由 `version_is_building`/状态检查拦截 | 结果 `verified` 或 `failed`，不自动发布 |
| `auto_name` | Procrastinate `retry=0` + per-project/conversation `queueing_lock` | 只在仍是占位名时写回；失败保留占位名，不覆盖手动改名 |
| `asset_job` | 只领取 `queued` job；`running` job 有租约（`ASSET_JOB_STALE_SECONDS` 默认 900s）：新鲜租约返回 `idempotent`，过期租约可回收重跑，超过 `ASSET_JOB_MAX_ATTEMPTS`（默认 3）标记 `failed`（`asset_job_abandoned`）；watchdog 扫描过期 `running` job 重新入队；取消先于提交则取消胜出（不写 ready 资产、不留孤儿文件）；重试创建新 job（旧 job 保留 failed） | 上传处理与 AIGC 共用 `asset_jobs`；phase 1 提交后崩溃不再永停 `running` |
| 定时扫描 | `schedule:tick:{id}:{instant}` 唯一键 + 锁定 due 行 + 推进 `next_run_at` | 多 worker 并发只有一个成功写事件 |
| 周期任务 | Procrastinate `procrastinate_periodic_defers` 唯一约束 `(task_name, periodic_id, defer_timestamp)` + `ON CONFLICT DO NOTHING` | 无需选主，多副本安全（`docs/implementation/spikes/T0-02.md`） |
| Outbox | 只处理 `pending`；`ui` 消息提交即 `sent` 并写 `system.notice` 事件；`email/composio` 占位保持 `pending` | 重放 dispatch 不会二次发送 `ui` 通知 |
| SSE 重放 | `project_events` 按 `(project_id, seq)` 递增；`GET /api/projects/{pid}/events` 读 `Last-Event-ID` 或 `after_seq`；超期发 `resync` 事件让客户端重取快照 | 事件是投影，DB 状态是真相；重复连接不推进业务 |

---

## 4. 并发控制总表

| 层 | 机制 | 代码位置 | 保护对象 |
|---|---|---|---|
| 数据库行锁 | `SELECT ... FOR UPDATE` / `SKIP LOCKED` | `inbox.py`、`tickets.py`、`issues.py`、`webhooks.py`、`watchdog.py` | Ticket/Issue/Request/Inbox/卡片状态迁移 |
| 事务级 advisory lock（namespace 0） | `lock_quota_owner` | `locks.py` | CAP-10a owner 级配额写串行；在项目 advisory 之后、任何 `owners`/`projects` 行锁、owner 外键子表或项目子表 FK 写入之前获取（advisory，不是 `owners` 行锁；`create_project`/`set_default_project` 只用它串行） |
| 事务级 advisory lock（namespace 1） | `pg_advisory_xact_lock(conversation_hash)` | `app/domain/locks.py:lock_conversation` | 会话消息入队/编辑/取消/STOP 与 Worker 处理串行 |
| 事务级 advisory lock（namespace 2） | `lock_idempotency` | `locks.py` | 同 owner+route+key 的并发重放 |
| 事务级 advisory lock（namespace 3） | `lock_project` | `locks.py` | 项目级一次性初始化/agent 修复、Issue 派发、webhook 去重、画布/版本创建、CAP-10a 项目配额/资产完成串行 |
| 事务级 advisory lock（namespace 4） | `lock_run_admission` | `locks.py` | **保留**用于未来多副本 DB 级 run 准入；当前 run 并发用进程内信号量（[limits.md](limits.md)） |
| 数据库唯一约束 | `uq_inbox_events_project_dedupe`、`uq_issues_project_number`、`uq_versions_project_number`、`uq_projects_owner_key`、`uq_projects_slug`、`uq_projects_owner_default`（默认项目唯一）、`uq_canvas_items_project_type_ref`、`idempotency_keys` PK、`message_attachments` 等 | `alembic/versions/0001_p0_schema.py`、`0002_idempotency_keys.py` | 重复实体兜底 |
| 乐观锁 | 画布写入必须带 `base_revision`，与 `projects.canvas_revision` 不等 → `409 canvas_revision_conflict` | `app/domain/canvas.py:_require_revision` | 画布节点/分组/视口并发写 |
| 应用层互斥（进程内） | `_EVENT_LOCKS` 按事件/会话 ID 的线程锁；`_WORKER_RUN_LIMITER` 信号量 | `inbox_processor.py`、`attempt.py` | 同进程重复任务/并发 run 准入；**单 worker 进程假设**（当前部署 1 副本 + 并发 2） |
| 状态前置条件 | 只允许 `queued` 消息编辑/取消；只允许 `failed/blocked` Ticket 重试；只允许 `verified` 发布/恢复；请求一次性回答；工单终态不可写 | 各 domain 模块 | 防止迟到重放覆盖结果 |

> **owner 级 advisory lock 仅用于 CAP-10a 配额写**：`locks.py` 的 namespace 为 0（quota owner）/ 1（conversation）/ 2（idempotency）/ 3（project）/ 4（run_admission 预留）。全局顺序为幂等 → 会话 → 项目 → owner；需要等待 owner advisory 的路径不得先持有行锁、`owners` 行锁或写 owner 外键子表（`idempotency_keys` 等 FK 取父行 `KEY SHARE`）；`lock_owner` 也先 advisory 再 `owners FOR UPDATE`，`create_project`/`set_default_project` 不锁 `owners` 行（详见 [limits.md](limits.md) §9）。owner 级 run 并发限制仍是 `Ratelimit`/token 预算与进程内信号量（见 [limits.md](limits.md) §7）。

---

## 5. 失败语义与重试边界

| 场景 | 语义 | 结果 |
|---|---|---|
| Web 写入后入队失败 | Web 事务已提交；`_enqueue_process_inbox` 捕获异常记 warning | 消息/事件留在 `queued/received`，由重试/用户再次触发或周期扫描兜底（**存在不自动重投的窗口**，见 §6） |
| Worker 崩溃 | 有界异常重试（3 次）+ 每分钟 `recover_stalled_jobs` 回收心跳超时的 `doing` job；任务重新执行时读 DB 当前状态 | 已终态 → `idempotent`；未完成 → 继续/重跑；`run_ticket_attempt` 有 DB run claim/租约（有效时重复投递返回 `already_running`，过期可回收）；`asset_job` 过期 `running` 租约由重投或 watchdog 回收；Milo 流式 `processing` 行/事件与 `running` 资产任务由 watchdog 收敛；本地草稿文件在 `DATA_DIR`，状态以 `versions/builds` 为准 |
| Agno run 成功后 Worker 崩溃 | assignment 可能停在 `running` | Watchdog 1800s 超时 → Ticket `failed` + 可重试 `system_problem` 卡；**不会自动判定为 delivered** |
| 重复 STOP/取消 | 幂等，返回同一结果 | 消息/请求只取消一次 |
| 并发回答同一 request | 行锁 + `answered` 检查 | 首个成功，其余相同答案 `idempotent=true`，不同答案 409 |
| 发布与恢复并发 | 发布只改 `published_version_id`；恢复只改 `current_version_id`/`head_version_id` | 两者不互相覆盖；恢复不自动发布 |
| 发布指针切换 | 单事务更新 `published_version_id/published_entry_route/published_at` | 失败回滚，不出现半更新；Host 读指针即时生效 |

---

## 6. 已知取舍与缺口（必须如实披露）

| 缺口 | 影响 | 现状 / 建议 |
|---|---|---|
| `Idempotency-Key` 覆盖面有限 | 创建项目/Issue/Schedule/Webhook/资产/上传/发布/Canvas/技能安装等无入口幂等 | 多数靠唯一约束/状态幂等；创建类接口（Issue/项目/Schedule）重复点击仍可能产生两条记录。客户端可依赖瞬时禁用按钮，但服务端无硬保证 |
| 过期键直接覆盖 | 24h 后同 key 复用旧请求的响应语义不是“拒绝”，而是“覆盖”；适合短期防重，不适合长期业务键 | 文档写明 TTL 语义；需要更强保证时用业务唯一键 |
| 入队失败无自动重投 | Web 写库成功但 `_enqueue_*` 异常时任务可能缺失；`schedule_scan` 只扫定时表，不扫孤儿 `received` 事件 | `processing` 事件/消息已由 watchdog 收敛，但 `received` 孤儿仍无自动重扫；可加周期“孤儿事件扫描”，当前依赖日志告警与手工重试 |
| 进程内限流/事件锁 | 多 worker 副本时 `_EVENT_LOCKS` 与并发信号量不共享；DB 级 `lock_run_admission` 仅保留未启用；每工单已有 DB run claim/cas 防重复 Nova run，但 owner/global 并发配额仍是进程内信号量 | 扩展副本前必须先落地 DB 级准入与去重（见 [limits.md](limits.md) §7） |
| `build_id` 幂等边界 | 同 `build_id` 重复调用依赖 `builds.status` 与 pipeline 字段；跨 version 误用 `build_id` 返回 400 | 由 `version_pipeline.build_version` 校验；无外部 `Idempotency-Key` 头 |
| Webhook 幂等口径 | 缺省 `X-Idempotency-Key` 时用 body hash + 300s 桶；相同 body 在相邻桶可能重复入站，在桶内会被吞 | 调用方应带 `X-Idempotency-Key` |
| Issue 编号分配 | 项目行锁 + 唯一约束；并发安全，但锁粒度是项目行 | 可接受；高并发项目需基准测试 |
| Canvas 乐观锁 | 所有写都带 `base_revision`；冲突 `409` 需客户端刷新 | 已实现，前端会提示刷新 |
| SSE `resync` | 事件保留窗口/批量限制触发 `resync` 时客户端必须重取快照 | 前端实现；不是 exactly-once 推送 |
| 无全局事务 outbox | Web 的“领域表 + Procrastinate 任务表”同库但不同事务设施；入队不是与领域写严格原子 | 失败窗口见上；可改为 transactional outbox |

---

## 7. 验证与证据

- 单元/集成：`tests/test_s1_02*`（消息队列/幂等/停止）；W10 可靠性回归：`tests/regressions/test_w10_reliability.py`（HITL 超时/恢复基准、任务重试与 stalled 回收、流式/资产崩溃恢复、run claim、准入与重试锁、STOP 收尾、记忆注入）、`tests/test_w2_01_issues_api.py`（编号并发、依赖、派发幂等）、`tests/test_w2_03_webhooks.py`（HMAC/时间戳/去重/轮换/64KB）、`tests/test_w2_03_schedules.py`（到期去重/立即运行）、`tests/test_w2_02_canvas.py`（409/节点幂等）、`tests/test_w2_02_assets.py`（上传/AIGC 状态机）、`tests/w2` 系列（API 冒烟 80 项，见 [`../implementation/gate-w2.md`](../implementation/gate-w2.md)）。
- 形式化：`formal/README.md` 的 `ConversationQueue`、`HitlResume`、`PublishPointer` 三个 TLC 模型覆盖队列串行、暂停恢复一次性、发布指针单写；状态空间与假设见 [`quality.md`](quality.md)。
- 生产/本地栈证据：[`../implementation/gate-final.md`](../implementation/gate-final.md)（publish-atomsdb 12/12、跨刷新持久、未批准写入=0 的相关测试）；未验证项：真实多 worker 副本并发、真实 HITL 浏览器恢复、真实 Composio 写操作重试。
