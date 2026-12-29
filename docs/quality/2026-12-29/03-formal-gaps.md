# W10-3 TLA+ 形式化验证：覆盖评估 + 缺口补充

> 日期：2026-12-29（issue #98，W10-3）
> 基线：`main@f69bf9f`（工作树 `w10-formal`）；产品代码未改动。
> 关联文档：[`docs/engineering/lifecycle-state-machines.md`](../../engineering/lifecycle-state-machines.md)、[`formal/README.md`](../../../formal/README.md)、[`docs/engineering/idempotency.md`](../../engineering/idempotency.md)、[`docs/engineering/quality.md`](../../engineering/quality.md)。

## 0. 结论先行

| 问题 | 结论 |
|---|---|
| 现有 3 个 TLA 规格还能跑吗？ | 能。`./formal/run-tlc.sh` 退出码 0，3 个都 `No error has been found`（见 §1）。 |
| 与当前代码一致吗？ | **核心协议一致，但有陈旧/遗漏**（见 §3）：`ConversationQueue` 一致（少量抽象外新增）；`HitlResume` 缺少 W7 之后的 watchdog `awaiting_answer → failed` 与两步 STOP，且 README 映射路径写错；`PublishPointer` 缺少 `failed` 版本状态与 preview link 状态。 |
| 最大缺口在哪里？ | ① Ticket/Assignment 生命周期（原无 TLA，STOP/watchdog/重试/澄清门）；② Issue DAG 与 `done` 人工闸门（原无 TLA）；③ Version/Build 管线（`PublishPointer` 只覆盖指针，未覆盖 `failed`/build/manual_edit）。 |
| 新增了什么？ | 2 个规格：`formal/TicketLifecycle.tla` + `.cfg`、`formal/IssueDag.tla` + `.cfg`，均通过 TLC，共 5 组变异检查确认能报反例（见 §5、§6）。 |

**给没看过前文的读者**：TLA+ 规格把系统里「状态 + 允许的迁移」写成数学描述，TLC 会穷举所有交错执行（不是抽样测试），检查声明的不变量是否在**每个可达状态**成立。下面表格里的「states generated / distinct states」是 TLC 探索的状态总数 / 去重后的状态数；它们只证明**有界参数下模型**的性质，不证明 SQL 约束、锁或外部服务。

---

## 1. 本次 TLC 运行结果

环境：macOS arm64，OpenJDK 21.0.12.1，TLC 2026.12.27.014309，8 workers，`tla2tools.jar` 自动下载到 `formal/tools/`（gitignored）。

命令与结果（最后一次完整运行 `./formal/run-tlc.sh`，退出码 0，总耗时约 14s）：

| Spec | 参数 | 状态生成 / 去重 | 深度 | 耗时 | 结果 |
|---|---|---|---|---|---|
| `ConversationQueue` | Capacity=2, MaxMsgs=4 | 477 / 210 | 14 | <1s | No error（含 2 条活性） |
| `HitlResume` | — | 80 / 16 | 3 | <1s | No error（含 1 条活性） |
| `PublishPointer` | — | 7,761 / 1,055 | 7 | <1s | No error（含 1 条活性） |
| `TicketLifecycle`（新增） | MaxAttempts=2 | 119 / 47 | 8 | <1s | No error（仅安全性） |
| `IssueDag`（新增） | Issues={i1,i2,i3} + `SYMMETRY` | 6,499,047 / 313,713 | 17 | 11–24s | No error（仅安全性） |

> `IssueDag` 未加对称性时同配置为 38,702,999 / 1,868,929、深度 17、约 1m46s；加 `SYMMETRY Permutations(Issues)` 后状态数约 6 倍下降。`SYMMETRY` 对 3 个 Issue 对称模型是可靠的（不变量对 Issue 重命名不变）。

---

## 2. 系统状态机全量清单与覆盖表

优先级口径：**P1** = 一致性/数据正确性风险高且可形式化或已有明确缺口；**P2** = 有测试兜底、缺口属边界或模型刷新；**P3** = 低风险/占位功能。「现有测试」列只列关键文件，不代表全部。

| 状态机 / 对象 | 现有 TLA / 测试 | 关键不变量 | 缺口 | 优先级 |
|---|---|---|---|---|
| 1. 会话/消息队列（`messages.status ∈ queued/processing/completed/failed/cancelled`；`queue_order`；`MAX_QUEUE=20`；编辑/取消；STOP + `cancel_queued`） | `ConversationQueue.tla`；`test_w7_quality_edges.py`（容量/并发入队/idempotency）、`test_conversations_api.py` | active ∈ queued+processing ≤ Capacity；至多 1 条 processing；FIFO 取最小 `queue_order`；`queue_order` 不复用 | `stop_conversation(cancel_queued=False)` 保留队列未建模；worker 错误使消息 `failed`（模型只分 completed/cancelled）；STOP 同事务取消 pending request/card 在模型外；`queue_order` 并发在测试覆盖 | P2 |
| 2. InboxEvent（`received/processing/processed/ignored/failed`；`dedupe_key` 唯一；Fast Path → Milo triage → Decision） | 无 TLA；`test_w2_01_issue_flow.py`、`test_w9_clarify_issue_lifecycle.py`、`test_w7_quality_edges.py` | 终态事件幂等；每个事件至多一个 Decision/Ticket；`policy.paused`/`allowed_sources` 拒绝；同 thread 活跃 Ticket → follow_up 不新建 | 事件状态机与 Milo 决策分支（`accept/ignore/stop/would_accept/clarify`）无形式化；`processing` 超时/重领未建模（依赖任务重投）；模式换算 `_effective_outcome` 只有单测 | P2 |
| 3. Decision 门（`decisions.outcome ∈ accept/ignore/stop/would_accept/clarify`，W9-A 新增 clarify） | **新增 `TicketLifecycle.tla`** 覆盖 clarify 不建 Ticket；`test_w9_clarify_issue_lifecycle.py`（3 个测试） | 非 accept 不建 Ticket/Issue；clarify 消息 completed 并进入对话轮；accept 建 Ticket+Assignment attempt=1 并确保 Issue | 只有单事件模型；`retry` 重决策对已有 Ticket 的影响（`finalize_decision` 把非终态孤儿 Ticket 置 failed）未纳入模型 | P2 |
| 4. Ticket / Assignment / attempt 生命周期（stage ∈ queued/working/awaiting_answer/awaiting_review/blocked/failed/done；outcome delivered/stopped/failed；`cancel_requested_at`；retry；watchdog） | **新增 `TicketLifecycle.tla`**；`test_pipeline_s1_04.py`、`test_cards_requests_api.py`、`test_w7_quality_edges.py`（watchdog stale 恢复） | done 吸收；`delivered` 不得在 STOP 未确认时出现；retry 仅 failed/blocked 且清 outcome/cancel；attempt 单调；clarify/ignore 不建 Ticket | `awaiting_review` 枚举存在但无代码写；生产 retry **无尝试上限**（模型 MaxAttempts 只是边界）；`_block_or_fail_stale_tickets` 不跳过 `cancel_requested` 且会清该字段（STOP 在超时竞态下丢失，见 §4）；`_fail_timed_out_assignments` 也可在 STOP 待确认时失败 Ticket；run 并发准入是进程内信号量（多副本无效） | P1（核心已建模，剩余竞态 P2） |
| 5. Issue 生命周期 + 依赖 DAG（`todo/in_progress/in_review/done`；`blocked` 派生；成环检测；派发；验收） | **新增 `IssueDag.tla`**；`test_w2_01_issue_flow.py`、`test_w9_clarify_issue_lifecycle.py`（失败回退 todo、DAG 字段/blocked 刷新） | 依赖图无环；依赖未完成不得派发；投影只写 `in_progress/in_review/todo` 不写 `done`；失败/停止回退 `todo`；已交付/`in_review` 不降级；`done` 不被投影改动 | `add_dependency` 无 project 锁：并发反向加边可能都过环检测（[未验证] 需并发测试）；手动 `dispatch_issue` 不检查 Issue 状态，可对 `done/in_review` 建 Ticket；**Milo `update_issue` 可直接 status=done**（与「只有 owner 验收」口径冲突）；Issue `done` 后仍可有活跃 Ticket | P1 |
| 6. Version / Build（`versions.status ∈ draft/verified/failed`；`source_type`；`builds ∈ pending/running/passed/failed`；`MAX_REPAIR_ROUNDS=2`；manual_edit；restore） | `PublishPointer.tla` 仅覆盖 verified 指针/restore；`test_versions_s1_09.py`、`test_pipeline_s1_05.py`、`test_w8_manual_edit.py`、`test_s1_06_preview_publish.py` | verified 不可变；指针只在 finalize 改；manual_edit 单飞（同项目仅一 draft）；修复轮 ≤2 后 failed；STOP 后不写 verified | `PublishPointer` 未含 `failed` 状态；Build 状态机与修复轮上限无 TLA；manual_edit 并发唯一性、STOP 与 `finalize_verified` 竞态（代码有守卫但未模型化） | P1 |
| 7. Publish 指针 / preview link / publish 状态（`published_version_id`、`published_at`、`slug`、`preview_slug/enabled`、`update_available`） | `PublishPointer.tla`；`test_s1_06_preview_publish.py`、`test_w7_quality_edges.py` | 只有 verified 可 publish/preview/restore；首次发布后 slug 锁定；`published_at` 不回退；restore 不改 published；preview 仅 verified | preview link 启用/轮换/禁用状态完全未建模；slug 跨项目唯一（`_slug_taken`）未建模；`update_available` 派生未建模 | P2 |
| 8. Request / Card（HITL；`pending/answered/expired/cancelled`；`card pending/answered/completed/dismissed/expired/cancelled`；`always_allow`；OAuth；跨进程 resume 幂等） | `HitlResume.tla`；`test_cards_requests_api.py`、`test_w7_quality_edges.py`、`test_w9_composio.py` | 首次回答唯一；重复相同幂等/不同 409；每回答最多入队 1 个 resume；resume 至多认领一次；STOP 后不 resume；card 不孤儿 | **模型陈旧**：缺 watchdog `awaiting_answer → failed`（W7 follow-up）；STOP 拆成「先取消 request、后停止 ticket」两步未建模；OAuth `finalize_connector_oauth_request`、`always_allow` 规则写入、请求内惰性过期未建模；README 映射 `app/worker/tickets.py` 应为 `app/domain/tickets.py` | P1（刷新现有模型） |
| 9. Schedule（cron/时区 `next_run_at/last_run_at`、启停、DST 折叠、重复触发） | 无 TLA；`test_w7_quality_cron.py`、`test_w2_03_schedules.py`、`test_w7_quality_edges.py`（DST 至多一次） | 每个本地墙钟至多一个事件；`dedupe_key` 唯一；`next_run_at` 单调推进；损坏 cron 自动 disabled 防热循环；due 行 `FOR UPDATE SKIP LOCKED` | 「多 worker 并发扫描同一 schedule 只产生一事件」仅靠锁/唯一约束与单测，无形式化；delayed scan 的 fold 跳过逻辑边界未形式化 | P2 |
| 10. Webhook（HMAC-SHA256、±300s、64KB、`X-Idempotency-Key` / body-hash+时间桶去重、不可信输入） | 无 TLA；`test_w2_03_webhooks.py`、`test_w3_security_webhooks_injection.py` | 签名/时间窗/大小不过即拒绝；同 key 重放返回已有事件不新建；内容只进 Inbox | 时间桶边界（同一 body 跨 300s 桶会新建事件，属设计）；并发去重在 project advisory lock 下实现但无模型；无「任何写动作不因 webhook 直接触发」的形式化 | P3 |
| 11. Outbox（channel ui/email/composio；status pending/sent/failed） | 无 TLA；`test_w2_03_always_on.py`（任务注册/调度）、`test_w2_03_always_on_logging.py` | `ui` 写入即 `sent` 并同事务写 `system.notice`；`dispatch_outbox` 只取 pending 且 SKIP LOCKED；重放不重复 | `failed` 状态存在于常量但无代码写入；`email/composio` 永远 `pending`（占位，无投递者）；无 outbox 死信/重试；「至少一次投递不丢」对非 ui 通道不成立（设计如此，需文档明示） | P2 |
| 12. Idempotency-Key（`idempotency_keys` PK owner+route+key；24h TTL；`request_hash`） | 无 TLA；`test_w7_quality_edges.py`（并发同 key 只建一条消息）、`test_w8_manual_edit.py`、测试 `test_w2_03_webhooks.py` | 同 key 24h 内返回首次响应，不重复副作用；并发同 key 串行化 | **`request_hash` 只存不比**：同 key 不同 body 会静默返回旧响应；过期行被新请求覆写（无冲突提示）；覆盖路由有限（publish/respond/schedule/webhook 等不支持 Idempotency-Key） | P2 |
| 13. Memory / 上下文（memory_files、skill 快照、eval） | 无 TLA；`tests/agent_runtime/*`、`test_w2_05_skills.py` | 内容长度/数量上限；owner 隔离；技能按 owner 快照 | 无强一致性状态机（主要是 CRUD + 上限），形式化价值低 | P3 |
| 14. Eval run / EvalDisagreement（`queued/running/succeeded/failed/cancelled`；`open/resolved`） | 无 TLA；`test_w2_06_runner.py`、`test_w2_06_api.py`、`test_w3_security_cross_owner.py` | 终态幂等；owner 过滤（全局 CLI run 例外）；disagreement 状态单向 | 并发 runner 抢同一 run、取消与完成竞态未建模；优先级低 | P3 |
| 15. Connector account / OAuth（`connected/pending/error/disconnected`；`is_mock`） | 无 TLA；`test_w2_04_connectors_api.py`、`test_w9_composio.py` | 回调校验 ACTIVE + slug 匹配；mock/真实严格区分；写工具审批 | 真实 OAuth 同意往返未实测；状态机仅 CRUD 级；无形式化 | P3 |
| 16. Demo 共享 owner / 匿名 owner bootstrap（ADR-0017） | 无 TLA；`test_demo_shared_owner.py`、`test_session_api.py`、`test_w3_security_*` | 并发首次 bootstrap 只创建 1 行 owner（`ON CONFLICT DO NOTHING` + 行锁）；共享模式下所有访客映射同一 owner；跨 owner 一律 404 | 共享模式公开可读可写、无逐用户限流（已知取舍，有文档）；`ensure_owner` 并发由测试覆盖，无需 TLA | P3 |
| 17. Asset / AssetJob（`queued/running/succeeded/failed/cancelled`；`pending/processing/ready/failed/archived`） | 无 TLA；`test_w2_02_assets.py`、`test_w3_security_sandbox_upload.py` | 取消先于提交则取消胜出（不写 ready、不留孤儿文件）；job 终态幂等 | 取消与完成竞态只由单测覆盖；与主链一致性弱相关 | P3 |
| 18. Agent 定义 revision / 缓存失效 | 无 TLA；`test_w2_05_agents.py`、`test_w8_soul.py` | 修改 instructions/soul/model/tools/skills 使 `revision++` 并使 factory 缓存键失效 | 纯派生缓存，无持久状态机风险 | P3 |

**覆盖率一句话**：核心路径 4 个并发协议（消息队列、HITL 恢复、发布指针、Ticket 生命周期）+ Issue DAG 已有 TLC 模型；剩余高风险缺口集中在 **Version/Build 管线**、**HITL 模型刷新**、**Idempotency-Key request_hash** 和 **并发依赖成环 / 手动派发状态检查 / Milo 写 done** 这类代码本身的边界。

---

## 3. 现有 3 个规格与当前代码的新鲜度评估

对照方式：以 `main@f69bf9f` 读 `app/domain/*`、`app/worker/*`、`app/api/*`，并重跑 TLC；基线模型写于 `w7-formal@61613ce`，其间相关改动见 `git diff 61613ce HEAD -- app/domain app/worker`（`watchdog.py` +125、`attempt.py` +252、`messages.py` +43/-?、`inbox_processor.py` +104、`issues.py` 少量、`schedules.py` +95、`publish/versions` 多处）。

### 3.1 `ConversationQueue.tla` — **一致**

| 模型元素 | 当前代码事实 | 判定 |
|---|---|---|
| `Enqueue`：会话锁内 active < Capacity，`queue_order = max+1` | `enqueue_message` → `_queue_state` 单查询同时返回 `(active, next_order)`，仍只计 `role=user` 且 `status ∈ queued/processing`；`MAX_QUEUE=20` | 一致（语义等价重构） |
| `StartNext`：取最小 `queue_order` 的 queued | `_process_conversation_queue_locked` 按 `queue_order ASC, created_at ASC` 取最早 queued 消息并处理 | 一致 |
| `Complete` / `CancelQueued` / `RequestStop` / `AckStop` | `stop_conversation` 置 `cancel_requested_at`、取消 queued（默认）、同事务取消 pending requests/cards；`cancel_ticket` → `stop_ticket` 取消 processing 消息 | 一致；request/card 取消在模型外（抽象） |
| 抽象外新增 | `cancel_queued=False` 保留队列；消息 `failed` 状态（worker 错误）；Follow-up 直通（同 thread 活跃 Ticket 写 `mandate.follow_ups`） | 不破坏现有 4 个安全不变量；建议在 README 抽象说明补一句 |

**结论**：无需修改模型；若要更忠实，可在后续把 `cancel_queued` 参数化和 `message failed` 纳入（低优先级）。

### 3.2 `HitlResume.tla` — **核心一致，但已陈旧（建议刷新）**

| 模型元素 | 当前代码事实 | 判定 |
|---|---|---|
| `Respond`/`DuplicateSame`/`DuplicateDifferent`/`Cancel`/`Expire` | `respond_to_request` 行锁 + 状态守卫；相同答案 `idempotent`；不同答案 409；`expired` 410；`cancelled` 409；pending 且 `expires_at` 过期会先标 expired 再抛 410 | 一致；惰性过期新增了一条 `pending→expired` 路径（模型已有 `Expire` 动作，可视为同类） |
| `Resume`：answered + ~claimed + awaiting_answer → claim，runs≤1 | `resume_requirement` 行锁检查 `worker_resume_claimed`、ticket `cancel_requested_at/outcome`、stage 终态；写入 claim；`resume_from_request` 认领并 `continue_run` | 一致（认领事务内短暂置 pending 后立刻回 answered，提交后对外仍是 answered+claimed） |
| `StopTicket`：awaiting_answer + pending → ticket stopped + request cancelled | 代码分两步：`stop_conversation` 先取消 pending requests/cards（ticket 仍 `awaiting_answer`、`cancel_requested_at` 已置），随后 `cancel_ticket`/`stop_ticket` 把 ticket 置 `done+stopped`；两步之间 `resume_requirement` 看到 `cancel_requested_at` 返回 `stopped` | 模型把两步合并为原子动作；未覆盖中间态（但该中间态下也没有 resume 能成功，语义上不产生假阴性） |
| **缺失：watchdog `awaiting_answer → failed`** | W7 follow-up `app/domain/watchdog.py:_fail_stale_awaiting_answer`：answered+claimed 且超过 queue timeout 的 `awaiting_answer` → ticket `failed` + 可重试 system_problem 卡（request 保持 answered/claimed） | **陈旧/遗漏**：模型 `ticketStage` 只有 awaiting_answer/done/stopped，没有 `failed`；README 也注明「covered by tests, not modelled as a TLA action」 |
| **文档路径错误** | README 写 `app/worker/tickets.py: stop_ticket`，实际是 `app/domain/tickets.py`（`app/worker/` 无 `tickets.py`） | 文档错误 |
| 新增能力未建模 | `always_allow` 规则追加（`policies.rules`）；OAuth `complete/cancel` → `finalize_connector_oauth_request` | 抽象外，不违背现有不变式 |

**结论**：现有 8 条安全不变量 + 1 条活性仍成立；但模型已不能完整描述当前恢复路径。建议 W10+ 更新 `HitlResume`：增加 `failed` ticket 阶段与 `WatchdogFailStale` 动作，把 STOP 拆成 CancelRequest → StopTicket 两步并保留 `cancel_requested_at` 守卫，修正映射路径。

### 3.3 `PublishPointer.tla` — **核心一致，覆盖不全**

| 模型元素 | 当前代码事实 | 判定 |
|---|---|---|
| `Publish` 仅 verified、首发后 slug 锁定（`published_at` 已置必须等于当前 slug） | `publish_project` → `_select_publish_version` 检查 verified；`_resolve_publish_slug` 检查 `published_at` 后 `requested != project.slug → 409 slug_locked`；`published_at` 每次发布刷新但不清空 | 一致（模型把 `publishedAt` 当 boolean：语义等价于「是否首次发布过」） |
| `Unpublish` 只清 published，保留 slug/published_at | `unpublish_project` 仅当 `published_version_id is not None` 才清；slug 锁检查保持；幂等 | 一致 |
| `Restore` 新建 verified、移动 head、不动 published | `restore_version` 新建 verified（`source_type=restore`），更新会话 current / 项目 head，不写 `published_version_id` | 一致 |
| **遗漏：`versions.status=failed`** | `Version.status ∈ {draft,verified,failed}`；manual_edit/pipeline 失败写 failed | 模型 `VersionStates = absent/draft/verified` 无 failed；因 failed 不能成为 head/published，现有不变量仍成立，但模型不能表达「失败版本不推进指针」 |
| **遗漏：preview link 状态** | `version.preview_slug/preview_enabled`；`enable_preview_link`（仅 verified，幂等/轮换）、`disable_preview_link` | 完全未建模；「仅 verified 有 preview」的不变量无 TLC 保证（有 `test_s1_06_preview_publish.py`） |
| 遗漏：slug 跨项目唯一 | `_slug_taken` / `generate_slug` 全局唯一 | 单项目模型无法表达 |
| 新增：manual_edit | `create_manual_edit_version`（draft）→ `evaluate_manual_edit_version` → verified/failed；同项目仅一进行中 draft | 不改变指针规则；未建模 |

**结论**：已有 6 个安全不变量 + 1 条活性对当前代码仍成立；建议扩展 `VersionStates` 加入 `failed` 并新增 preview link 动作，或在 `TicketLifecycle`/Version 规格中补 Build 管线。

---

## 4. 按「风险 × 不变量价值 × 可验证性」排序的最大缺口

| 排名 | 缺口 | 风险 | 不变量价值 | 可验证性 | 处置 |
|---|---|---|---|---|---|
| 1 | Ticket/Assignment 生命周期（STOP、watchdog、retry、clarify 门）原无 TLA | 高：STOP 后误交付、终态被重试改写、澄清误建单 | 高 | 高 | **本次已补 `TicketLifecycle.tla`**；剩余竞态见下表 |
| 2 | Issue DAG 无环、blocked、`done` 人工闸门原无 TLA | 高：依赖环死锁、自动 done 越过 owner | 高 | 高 | **本次已补 `IssueDag.tla`**；剩余代码缺口见下 |
| 3 | Version/Build 管线（failed、修复轮上限、manual_edit 单飞、STOP 与 finalize） | 中高：失败版本被指针引用、并发编辑产生重复 draft | 高 | 中高 | 后续新增 `VersionPipeline.tla`（或扩 `PublishPointer`） |
| 4 | `HitlResume` 模型未覆盖 watchdog failed + 两步 STOP | 中：恢复超时后的可重试路径没有形式化保证 | 中高 | 高 | 刷新现有 `HitlResume.tla`（低成本） |
| 5 | `add_dependency` 无 project 锁的并发成环 | 中：并发反向加边可形成环，阻塞派发或校验只靠读快照 | 高 | 中（需并发测试/更细粒度模型） | 代码加 `lock_project` 或事务级 advisory lock；补并发测试 |
| 6 | 手动 `dispatch_issue` 不检查 Issue 状态；Milo `update_issue` 可直接 `done` | 中：已验收 Issue 又可被派发；Milo 越过 owner 验收 | 中高 | 高 | 领域层收紧：`dispatch_issue` 拒绝 `done`（及按产品决定 `in_review`）；Milo 工具层拒绝 `status=done`；补测试 |
| 7 | `Idempotency-Key` 不校验 `request_hash` | 中：同 key 不同 body 返回旧响应 | 中高 | 高 | `find_replayed_response` 比较 hash，不同返回 409（需 API 契约确认） |
| 8 | 预发布链接（preview link）状态无形式化 | 中低：未 verified 版本可被预览 | 中 | 高 | 扩展 `PublishPointer.tla` 或独立小规格 |
| 9 | 定时扫描并发 / DST 边界无形式化 | 中低：重复触发（已有 DST 修复与测试） | 中 | 中 | 保持测试为主；必要时加小状态机模型 |
| 10 | Outbox 非 ui 通道永远 pending；`failed` 未使用 | 低（显式占位） | 中 | 高 | README/API 明确占位；若接真实通道再加 `Outbox.tla` |

### 4.1 代码层发现（[未验证] 指静态阅读推断，未写测试复现）

1. **Watchdog 与 STOP 竞态**（`app/domain/watchdog.py`）：
   - `_block_or_fail_stale_tickets` 对 `stage ∈ {queued, working}` 不检查 `cancel_requested_at`，且置 `blocked` 时执行 `ticket.cancel_requested_at = None`。若 `stop_conversation` 已请求 STOP 但 `cancel_ticket` 任务延迟超过 `WATCHDOG_QUEUE_TIMEOUT_SECONDS=900`，Ticket 会被标 `blocked` 且清除 STOP 标志；之后 retry 会清空取消并重新执行。[未验证]
   - `_fail_timed_out_assignments` 对 running assignment 超时（默认 1800s）调用 `fail_attempt`，同样不检查 `cancel_requested_at`：STOP 待确认期间可能先变 `failed`（outcome=failed 而非 stopped）。`TicketLifecycle.tla` 的 `Fail` 动作按代码保留此可能；`DoneNeverUndone`/`DeliveredOnlyWhenNotCancelled` 仍成立，但「STOP 必达」不是当前模型承诺。
2. **`add_dependency` 并发成环**（`app/domain/issues.py:989`、`app/api/issues.py:316`）：`_would_create_cycle` 读当前全部边后插入，新边插入前没有 `lock_project`；两个并发请求 A→B、B→A 在 READ COMMITTED 下可能都读到无环快照并提交，产生环。[未验证；建议并发测试 + 加项目锁]
3. **手动派发不校验 Issue 状态**（`app/domain/issues.py:1088`）：`dispatch_issue` 检查 assignee/依赖/活跃 Ticket/暂停，不检查 `issue.status`；`process_issue_inbox_event` 同样不检查。因此 `done` 或 `in_review` 的 Issue 可被手动派发；`sync_issue_status_for_ticket` 对 `done` 提前返回，导致「done Issue 挂活跃 Ticket」；`in_review` 会被新活跃 Ticket 拉回 `in_progress`。`IssueDag.tla` 按代码允许 `StartTicket` 对任意状态启用（`done` 保持 `done`）。
4. **Milo 可写 `done`**（`app/agent_runtime/milo_tools.py:1274` → `patch_issue`）：没有角色限制；与 `lifecycle-state-machines.md` §4 记录的已知口径缺口一致。
5. **`reset_ticket_for_retry` 无重试上限**（`app/domain/tickets.py:623`）：每次 retry 新建 `Assignment(attempt=max+1)`，仅受 owner 手动点击与 system_problem 卡约束；无自动上限/退避。`TicketLifecycle` 的 `MaxAttempts` 是模型边界。
6. **`awaiting_review` 不可达**：`tickets.stage` 枚举与 `ACTIVE_TICKET_STAGES` 含 `awaiting_review`，全仓库没有任何写入它的代码路径；仅 `attempt.py` 对已处于该阶段的 Ticket 返回 `waiting`。
7. **Idempotency-Key 同 key 不同 body**：`find_replayed_response` / `save_idempotent_response` 只按 `(owner, route, key)` 查，`request_hash` 仅记录不校验（与 `idempotency.md` §1 一致）。
8. **Outbox**：`OUTBOX_STATUSES` 含 `failed` 但无任何代码写入；`email/composio` 永远 `pending`（占位）。

---

## 5. 新增规格说明

### 5.1 `formal/TicketLifecycle.tla`

**状态变量（非 ghost）**：`stage`（`none` + 7 个 stage）、`outcome`、`attempt`、`cancelRequested`、`decision`；**ghost**：`doneSeen`、`prev`、`lastAction`。

**动作映射**：

| 动作 | 代码位置 | 迁移 |
|---|---|---|
| `Decide(d)` | `app/domain/inbox.py:finalize_decision` | `decision=none` → `accept` 建 Ticket（`queued`, attempt=1）；`ignore/clarify/stop/would_accept` 不建 Ticket，`stage` 保持 `none` |
| `StartAttempt` | `tickets.py:start_attempt` | `queued → working`（要求 `~cancelRequested`） |
| `Pause` | `tickets.py:record_pause` / `attempt.py:_apply_nova_result(paused)` | `working → awaiting_answer` |
| `Resume(r)` | `attempt.py:resume_requirement` + `_run_generation_pipeline` | `awaiting_answer → done(delivered) / awaiting_answer / failed` |
| `Complete` | `tickets.py:mark_attempt_done` / `versions.py:finalize_verified_in_session` | `working → done(delivered)` |
| `Fail` | `tickets.py:fail_attempt`（含 watchdog 超时） | active → `failed(failed)` |
| `RequestStop` | `messages.py:stop_conversation` | active 上置 `cancelRequested` |
| `FinalizeStop` | `attempt.py:cancel_ticket` / `tickets.py:stop_ticket` | active/blocked + `cancelRequested` → `done(stopped)` |
| `WatchdogBlock` | `watchdog.py:_block_or_fail_stale_tickets` | `queued → blocked`，同时清 `cancelRequested` |
| `Retry` | `tickets.py:reset_ticket_for_retry` / `attempt.py:retry_card_action` | `failed/blocked → queued`，`outcome=none`，`cancelRequested=FALSE`，`attempt+1` |

**不变量（13 条，全部通过）**：

1. `TypeOK` — 值域/类型。
2. `NoTicketUnlessAccepted` — 非 `accept` 决策不会产生 Ticket。
3. `AcceptedCreatesTicket` — `accept` 必然产生 Ticket。
4. `ClarifyCreatesNoTicket` — `ignore/clarify/stop/would_accept` 下 `stage=none`。
5. `OutcomeMatchesStage` — `done` ⇒ outcome ∈ {delivered, stopped}；`failed` ⇔ outcome=failed；active/blocked/none ⇒ outcome=none。
6. `DoneNeverUndone` — 一旦到过 `done` 永远是 `done`（迟到结果/重试/STOP/watchdog 都不能改）。
7. `DeliveredOnlyWhenNotCancelled` — `outcome=delivered` ⇒ 无 `cancelRequested` 且 `stage=done`。
8. `CancelRequestedNotDelivered` — `cancelRequested` 存在时 outcome 不会是 delivered。
9. `RetryOnlyFromFailedOrBlocked` — retry 只能来自 `failed/blocked`。
10. `RetryIncrementsAttemptAndClearsStop` — retry 后 `attempt=prev+1`、`outcome=none`、`cancelRequested=FALSE`。
11. `AttemptMonotonic` — `attempt` 不下降；非 retry 不改变已有 attempt。
12. `DoneRequiresAttempt` — `done` 时 attempt ≥ 1。
13. `StopRequestOnlyFromActive` — STOP 请求只从 active 阶段发起。

**边界与未建模**：单 Ticket 单事件；不含 Assignment/Request/Card/Version；watchdog 时间窗抽象为可启用动作；`MaxAttempts=2` 是探索边界；无活性属性（原因见 `.tla` 头注）。

### 5.2 `formal/IssueDag.tla`

**状态变量**：`status`（每个 Issue 映射到 `todo/in_progress/in_review/done`）、`dep`（每个 Issue 的依赖集合）、`activeTicket`、**ghost** `delivered`（是否曾交付）、`prevStatus`、`lastAction`、`lastIssue`、`Symmetry == Permutations(Issues)`。

**动作映射**：

| 动作 | 代码位置 | 效果 |
|---|---|---|
| `StartTicket(i)` | `issues.py:maybe_dispatch_issue`/`process_issue_inbox_event` + `sync_issue_status_for_ticket` | 依赖全 done 且无活跃 Ticket → active=TRUE；`status[i]` 若不为 `done` 则置 `in_progress`（含从 `in_review` 拉回） |
| `DeliverTicket(i)` | `tickets.py:mark_attempt_done` + sync | active=FALSE，delivered=TRUE；非 `done` → `in_review` |
| `CancelTicket(i)` | fail/stop + sync | active=FALSE；非 `done` 时：有历史交付 → `in_review`；否则 `in_progress` → `todo`；`todo/in_review` 不变 |
| `PatchStatus(i,s)` | `issues.py:patch_issue`（owner PATCH 或 Milo `update_issue`） | 任意状态 → 任意状态（唯一能写 `done` 的动作） |
| `AddDep(i,j)` | `issues.py:add_dependency` | 禁止自依赖、重复边、`WouldCycle`（j 经现有依赖边可达 i） |
| `RemoveDep(i,j)` | `issues.py:remove_dependency` | 删除边 |

**不变量（10 条，全部通过）**：

1. `TypeOK`。
2. `Acyclic` — 依赖图无环（含自环）；`Closure` 递归求传递闭包。
3. `StartOnlyWhenDepsDone` — 派发/建 Ticket 时该 Issue 所有依赖 `done`。
4. `SyncNeverCreatesDone` — Ticket 投影不得把非 `done` 写成 `done`（结合只有 `patch` 能写状态 ⇒ `done` 只能显式 patch）。
5. `SyncPreservesDone` — 投影不改 `done`。
6. `StartSetsInProgress` — 活跃 Ticket 投影到非 `done` Issue ⇒ `in_progress`。
7. `DeliverSetsInReview` — 交付投影到非 `done` Issue ⇒ `in_review`（不是 `done`）。
8. `FailureReleasesToTodo` — 失败/停止且无历史交付：`in_progress → todo`。
9. `PriorDeliveryKeepsInReview` — 有历史交付时，后续失败/停止保持 `in_review`。
10. `InReviewKeptOnCancel` — 取消/失败不把 `in_review` 降级（无历史交付时也保持）。

**边界与未建模**：单项目 3 个 Issue、原子事务假设；不建模 Ticket 内部重试、assignee/policy 检查、Inbox 事件去重；不建模 `add_dependency` 的并发读写竞态（见 §4.1-2）；不建模 Milo 与 owner 的角色差异（`PatchStatus` 两者都可用，这正是 §4.1-4 的缺口）；无活性属性。

---

## 6. 变异检查（确认不是空检查）

在临时副本上破坏保护后重跑 TLC（与正式测试同版本 TLC），全部报出反例：

| 规格 | 变异 | TLC 结果 | 状态数 |
|---|---|---|---|
| `TicketLifecycle` | `Complete` 去掉 `~cancelRequested` 守卫 | `Error: Invariant DeliveredOnlyWhenNotCancelled is violated` | 110 generated / 45 distinct |
| `TicketLifecycle` | `Retry` 允许从 `done` 出发 | `Error: Invariant DoneNeverUndone is violated` | 122 / 49 |
| `IssueDag` | `AddDep` 去掉 `~WouldCycle` 守卫 | `Error: Invariant Acyclic is violated` | 686 / 292 |
| `IssueDag` | `DeliverTicket` 写 `done` 而非 `in_review` | `Error: Invariant SyncNeverCreatesDone is violated` | 136 / 69 |
| `IssueDag` | `CancelTicket` 去掉回退 `todo` 的分支 | `Error: Invariant FailureReleasesToTodo is violated` | 172 / 84 |

（前两个变异在 `MaxAttempts=2` 下约 1s；后三个在 `Issues={i1,i2,i3}` + 对称性下 <2s。）

---

## 7. 未形式化不变量的最小可执行测试思路

按价值排序，均为「可直接写 pytest，跑真实 Postgres + FastAPI/Worker 入口」的短测试；本次**未实现**（约束不改 `tests/`）：

1. **并发反向加依赖不能成环**（`tests/test_w10_formal_edges.py` 建议）：
   - 建 2 个 Issue A、B；用两个线程/连接在 barrier 后同时 `POST /api/issues/A/dependencies {B}` 与 `POST /api/issues/B/dependencies {A}`；
   - 断言：至多一个 201、另一个 422 `issue_dependency_cycle`（或 409）；随后查 `issue_dependencies` 无环、GET 列表 `blocked` 正确。
   - 当前静态推断可能两个都成功（无 project 锁）→ 失败即证实缺口。
2. **手动派发已验收 Issue**：`PATCH /api/issues/{id} {status: done}` 后 `POST /api/issues/{id}/dispatch`；断言期望行为（建议 409；当前代码会 201 创建 InboxEvent/Ticket）。
3. **Milo 不能写 done**：直接调用 `milo_tools.update_issue(issue_id, status="done")`，断言拒绝（403/422）或需要 owner 明确标记；当前会成功。
4. **STOP 与 watchdog 队列超时竞态**：Ticket `queued` + `cancel_requested_at` 置位，然后 `run_watchdog_tick(queue_timeout_seconds=0)`；断言 ticket 仍走 `done+stopped` 或至少 `cancel_requested_at` 不丢；当前会变 `blocked` 且清空取消标志。
5. **`Idempotency-Key` 同 key 不同 body**：同一 owner+route+key 以不同 body 发两次 `POST /api/home/messages`；断言第二次 409 `idempotency_key_conflict`（当前返回第一次的 202 响应）。
6. **preview link 只对 verified 开放**：对 `draft`/`failed` version 调 `POST /api/projects/{pid}/versions/{vid}/preview-link`，断言 409 `version_not_verified`（`test_s1_06_preview_publish.py` 可能已有，补全 failed 版本分支）。
7. **IssueDag 无环性质随机化**：在领域层随机生成加边/删边序列，每步用 DFS 断言无环（可作为属性测试，补充 `IssueDag.tla` 的有限穷举）。
8. **Outbox 占位通道**：写 `email/composio` outbox 后跑 `dispatch_outbox_once`，断言保持 `pending` 且 `placeholder=true`（锁定「不投递」是显式契约）。

---

## 8. 交付物与后续建议

**本次改动**
- 新增 `formal/TicketLifecycle.tla`、`formal/TicketLifecycle.cfg`。
- 新增 `formal/IssueDag.tla`、`formal/IssueDag.cfg`。
- 更新 `formal/run-tlc.sh` 默认 SPECS（加入 2 个新规格，注释同步）。
- `formal/README.md` 末尾追加 W10-3 章节（原内容未改）。
- 新增本报告 `docs/quality/2026-12-29/03-formal-gaps.md`。
- 未改 `app/`、`tests/`、`frontend/`、`deploy/`。

**后续（按优先级）**
1. 刷新 `HitlResume.tla`（watchdog failed、两步 STOP、映射路径修正）。
2. 代码收紧：`dispatch_issue` 状态检查、Milo `update_issue` 禁 `done`、`add_dependency` 加 project 锁、watchdog 跳过/保留 `cancel_requested`。
3. 新增 `VersionPipeline.tla`（versions draft/verified/failed + builds + 修复轮 ≤2 + manual_edit 单飞 + STOP 与 finalize 的竞态），并把 preview link 纳入 `PublishPointer`。
4. 决定 `Idempotency-Key` 是否比较 `request_hash` 并落 409 冲突。
5. 把 §7 的 1–4 落为回归测试后，同步更新 `lifecycle-state-machines.md` / `idempotency.md` 的已知缺口条目。
