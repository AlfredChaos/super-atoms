# TLA+ 形式化验证

针对 Super Atoms 后端三个并发/一致性协议，用 TLA+ 建模并用 TLC 全状态空间模型检查（不是抽样测试）：

| Spec | 建模对象 | 实现位置 | 实测（TLC 2026.12.27） |
|---|---|---|---|
| `ConversationQueue.tla` | 会话消息队列串行化、FIFO、容量上限、STOP 与在途消息 | `app/domain/messages.py`、`app/worker/inbox_processor.py`、`app/worker/attempt.py` | 477 states generated / 210 distinct / depth 14 / 1s，通过（含 2 条活性） |
| `HitlResume.tla` | HITL 回答幂等 + 重复 resume 任务下的至多一次认领 | `app/domain/requests.py`、`app/worker/attempt.py`、`app/domain/tickets.py`、`app/worker/watchdog.py` | 80 / 16 / depth 3 / <1s，通过（含 1 条活性） |
| `PublishPointer.tla` | 发布指针、slug 首次发布后锁定、下线审计字段、restore 不改 published | `app/domain/publishing.py`、`app/domain/versions.py` | 7,761 / 1,055 / depth 7 / <1s，通过（含 1 条活性） |

源码核对基线：工作树 commit `61613ce`（`w7-formal` 分支）；W7 follow-up（`main@7db493d`）修复了发现 #1/#2，模型本身未改动。

## 运行

```bash
./formal/run-tlc.sh                # 跑全部 3 个 spec
./formal/run-tlc.sh HitlResume     # 只跑一个
```

- Java：`JAVA_BIN` 默认 `/opt/homebrew/opt/openjdk@21/bin/java`，找不到时回退 `PATH` 上的 `java`。
- `tla2tools.jar`：首次运行自动下载到 `formal/tools/`（已被 `formal/.gitignore` 排除，不进仓库）。
- TLC 元数据写到临时目录，结束后清理；失败时的 trace 文件形如 `*_TTrace*` 也被忽略。

## 1. ConversationQueue

**建模对象**

- 一个会话、一张活跃工单；消息按 `queue_order`（1..MaxMsgs）标识，状态为 `empty/queued/processing/completed/cancelled`。
- `Capacity` 对应生产值 `LIMITS["conversation_queue"] = 20`；模型配置取 `Capacity = 2, MaxMsgs = 4` 以压小状态空间，同时覆盖“满队列 → 释放 → 再入队”和多次 STOP。
- 动作映射：
  - `Enqueue` = `enqueue_message`：会话锁内检查 active（queued+processing）< Capacity，写入 `max(queue_order)+1`。
  - `StartNext` = `_process_conversation_queue_locked`：只在非 stopping 时启动当前最小 `queue_order` 的 queued 消息。
  - `Complete` = `run_ticket_attempt` 正常完成路径。
  - `CancelQueued` = `cancel_message`。
  - `RequestStop` = `stop_conversation`：取消所有 queued，标记工单 `cancel_requested_at`；正在 processing 的消息此刻不动。
  - `AckStop` = `cancel_ticket`：worker 收尾时取消 processing 消息并结束 stopping。

**抽象掉的内容**

- 消息正文、附件、Inbox/Project 事件、Idempotency-Key、多会话、多工单。
- PostgreSQL 事务与 advisory lock 的实际获取顺序（实现约定 idempotency lock → conversation lock；模型假定动作是原子的）。
- 消息总数上界 `MaxMsgs` 是模型检查边界，不是业务限制。

**验证的不变量**

- `QueueBounded`：active 消息数（queued + processing）≤ Capacity。
- `AtMostOneProcessing`：同一会话至多一条 processing，且指针与状态一致。
- `FIFO`：正在 processing 的消息之前不存在仍为 queued 的更小 `queue_order`。
- `NoSlotReuse`：`queue_order` 单调递增，不覆盖旧槽位。

**活性（`PROPERTY`）**

- `Drain`：每条 queued 消息最终变为 completed 或 cancelled。
- `StopSettles`：stopping 状态最终被 worker 确认结束。
- 在 `WF_vars(StartNext) ∧ WF_vars(Complete) ∧ WF_vars(AckStop)` 下通过。注意活性假设执行器公平；生产环境由 Procrastinate 至少一次投递保证任务会被再执行。

## 2. HitlResume

**建模对象**

- 一个 HITL request（`pending/answered/cancelled/expired`）、对应 card、ticket（`awaiting_answer/done/stopped`）、取消/过期路径。
- 关键持久标记：`claimed` 对应 `request.payload._runtime.worker_resume_claimed`（`resume_requirement` 在 `resume_from_request` 前写入）。
- 动作映射：
  - `Respond(a, v)` = `respond_to_request`：仅 pending 可接受；首次接受写 answered、同步 card、入队 1 个 resume 任务。
  - `DuplicateSame` / `DuplicateDifferent` = 已 answered 后相同回答幂等成功 / 不同回答 409（状态不变）。
  - `Cancel` / `Expire` / `StopTicket` = 取消、惰性过期与 watchdog 过期、`stop_ticket`。
  - `Resume` = `resume_requirement` + `resume_from_request`：只有 answered、未 claimed、工单 awaiting_answer 才可认领；认领后 `runs` 最多 +1，结果可能是 `done` 或再次 `awaiting_answer`（暂停产生新请求）。
  - `ResumeAfterStop` 建模 STOP 已结束后的迟到 resume 任务，不改变状态。

**抽象掉的内容**

- Agno `continue_run` 的网络/模型调用与耗时；一次 resume 在模型里是一个原子步。
- 多 request 并发、真实 session 事务、事件与 card payload 字段（只保留状态）。
- 未把“认领提交后 worker 崩溃”建成可继续动作 —— 见下方已知缺口。

**验证的不变量**

- `OneAcceptedAnswer`：接受的回答数 ≤1；answered 才允许有 action。
- `AtMostOnceResume`：`runs ≤ 1`，重复 resume 任务不会二次执行。
- `ResumeNeedsAnswer` / `AtMostOneEnqueue`：resume 必须来自已回答请求；每个被接受的回答最多入队一个 resume。
- `StoppedNeverResumes`：stopped 工单不会 resume。
- `CardTracksRequest`：pending card ⇒ pending request，不留孤儿等待卡。
- `DoneMeansResumed`：工单 done 必有一次成功认领。

**活性（`PROPERTY`）**

- `AnsweredEventuallyResolved`：answered + awaiting_answer 的请求最终被认领（claimed），在 `WF_vars(Resume)` 下通过。认领后允许再次进入 awaiting_answer（新 request），本请求的 claim 不变。

## 3. PublishPointer

**建模对象**

- 三个版本槽位 `v1..v3`（`absent/draft/verified`）、`head`、`published`、`publishedAt`、`slug`，以及两个 ghost 变量 `firstSlug`、`lastAction`/`publishedBefore` 用来检查“首次发布后 slug 不变”和“restore 不碰 published”。
- 动作映射：
  - `CreateVerified` / `CreateDraft` / `MoveHead`：生成版本与会话/项目指针移动。
  - `Publish(v, s)` = `publish_project`：仅 verified 可发布；`published_at` 已设置时请求 slug 必须等于当前 slug（`slug_locked`）。
  - `Unpublish` = `unpublish_project`：仅清 `published_version_id`，保留 `slug` 与 `published_at`；对未发布项目无可变状态（幂等）。
  - `Restore(src, dst)` = `restore_version`：仅 verified 可恢复，新建 verified 版本并移动 head，`published/publishedAt/slug` 原样不动。

**抽象掉的内容**

- pages/entry_route 校验、artifact 复制、canvas 节点、事件 payload、真实自增版本号（用槽位表示）。
- 只有 3 个版本槽位，足够覆盖“发布 v1 → 下线 → 改 slug 失败 → 重发 v2 → restore v1”。

**验证的不变量**

- `PointersVerified`：head 和 published 只能是 verified 版本。
- `SlugLockedAfterPublish`：`published_at` 一旦设置，slug 恒等于首次发布 slug（包含下线之后）。
- `PublishedAtSticky` / `UnpublishKeepsSlug`：`published_at` 不回落；下线后仍保留 slug 审计字段。
- `RestoreKeepsPublished` / `OnlyPublishChangesPointer`：restore 以及 create/head 动作不改变 `published_version_id`；只有 publish/unpublish 会改。

**活性（`PROPERTY`）**

- `CanUnpublish`：已发布的指向最终可以下线（`WF_vars(Unpublish)` 下通过）。

## 模型能失败的证据（mutation check）

在临时副本上破坏对应保护后重跑 TLC，确认不变式真的会报反例（不是空检查）：

| 变异 | 结果 |
|---|---|
| `StartNext` 改成选最大 `queue_order`（破坏 FIFO） | `Error: Invariant FIFO is violated`（10 states generated / 9 distinct） |
| `Resume` 去掉 `~claimed` 守卫（允许重复认领） | `Error: Invariant TypeOK is violated`（`runs=2` 越界；45 / 17） |
| `Restore` 同时改写 `published` | `Error: Invariant RestoreKeepsPublished is violated`（16 / 15） |
| `Publish` 去掉 `publishedAt => s = slug` 守卫 | `Error: Invariant SlugLockedAfterPublish is violated`（106 / 73） |

## 发现与限制

1. **HITL at-most-once resume 的崩溃窗口（已由 watchdog 恢复机制修复）**
   - 代码：`app/worker/attempt.py:resume_requirement` 先把 `request.status = "pending"` 与 `payload._runtime.worker_resume_claimed` 写入并随 `resume_from_request` 认领一起提交，再调用 Agno `continue_run`。若进程在认领提交后、`continue_run` 完成前崩溃，request 停在被认领状态，重复 resume 任务命中 `worker_resume_claimed` 直接返回 `idempotent`；ticket 停在 `awaiting_answer`。
   - 修复：`app/domain/watchdog.py:_fail_stale_awaiting_answer` 扫描无 pending 请求、answered 请求的 resume 窗口（claim `at`，否则 `answered_at`）超过 `queue_timeout_seconds` 的 `awaiting_answer` 工单，置 ticket `failed` + 可重试 `system_problem` 卡（`watchdog_resume_stuck` / 标题“恢复超时”），不重跑 `continue_run`；owner 通过 retry 走新 attempt。等待用户回答、正在恢复、STOP 中工单不受影响。
   - 证据：`tests/test_w7_quality_edges.py::test_resume_after_committed_claim_stale_is_recovered_by_watchdog`、`test_watchdog_awaiting_answer_pending_or_fresh_resume_survives`、`test_watchdog_recovers_stale_unclaimed_answered_request`。
2. **TLA 模型的边界**：验证的是模型内所有交错与有界参数（队列容量 2、消息数 4、版本 3、单会话/单工单/单请求），不是 SQL 约束、advisory lock 哈希冲突或事件投递；实现若改变上述状态机需要同步改 spec（见基线 commit）。
3. **DST 回拨的重复触发（已修复）**：`America/New_York` 秋季回拨日 `30 1 * * *` 曾被 croniter 展开为两个 UTC 时刻（05:30Z、06:30Z）；现在 `next_run_after`/`preview_next_runs` 按本地墙钟 key 去重（只保留第一 fold），`scan_due_schedules` 的 dedupe key 将重复 fold 归一并在延迟扫描时跳过第二 fold。证据：`tests/test_w7_quality_cron.py::test_cron_dst_fall_back_emits_one_local_wall_time`、`tests/test_w7_quality_edges.py::test_schedule_scan_dst_fall_back_triggers_once`。
