# 后端质量工程：静态分析、TLA+ 与边界测试（W7-FORMAL）

基线：工作树 `w7-formal` @ `61613ce`（`origin/main` 的 W6 部署记录提交）；W7 follow-up 基于 `main@7db493d` 修复了发现 #1/#2。本报告记录工具与规则、发现与处置、TLA+ 结论、新增测试清单与未做事项。

## 1. 结论摘要

- **TLA+**：交付 3 个可运行 TLC 模型（`ConversationQueue`、`HitlResume`、`PublishPointer`），共 17 条状态不变量（另含 3 个 `TypeOK`）+ 4 条活性属性，全部通过（总耗时 <4s，状态数 477 / 80 / 7,761）。4 组变异检查确认模型能报反例。
- **真实场景/边界测试**：新增 22 个测试（16 个真实 PostgreSQL 集成 + 6 个 cron/时区边界；W7 初始 19 + follow-up 3），全部通过，耗时约 7s；全量 522 个测试（`main@7db493d` 基线 519）。
- **静态分析**：`ruff` 默认规则保持 0 违规；在 `pyproject.toml` 追加 6 组零既有违规规则（`DTZ/T10/TID/LOG/PLE/ICN`）；更严格规则面（`C4/PTH/RET/ARG/BLE`）共 98 条 app 级问题已列清单但未批量改 app（避免与并发 worker 冲突）。`bandit` 19 条（2 medium，均为 `urlopen` 风险提示），`mypy` 63 条（17 文件），`pyright` 109 条。
- **发现 2 个真实边界问题（W7 follow-up 已修复）**：
  1. HITL resume 在“认领已提交、`continue_run` 未完成”时崩溃后，重复任务返回 `idempotent`，工单停在 `awaiting_answer`。修复：watchdog 检测无 pending 请求且 resume 窗口（claim `at`，否则 `answered_at`）超过 `queue_timeout` 的 `awaiting_answer` 工单，转为 `failed` + 可重试 `system_problem` 卡（`watchdog_resume_stuck`/标题“恢复超时”）；重复 resume 仍因 `worker_resume_claimed` 不执行第二次 `continue_run`；正常等待用户、进行中的恢复、STOP 中工单不受影响（`tests/test_w7_quality_edges.py::test_resume_after_committed_claim_stale_is_recovered_by_watchdog` 等）。
  2. 秋季 DST 回拨日的每日 01:30 计划会被 croniter 展开为两个 UTC 时刻，当天触发两次。修复：`next_run_after`/`preview_next_runs` 按本地墙钟 key 去重（回拨重复时刻只保留第一次），`scan_due_schedules` 的 dedupe key 将重复 fold 归一到首次出现时刻，并在延迟扫描落在重复小时时跳过同一墙钟的第二次（`tests/test_w7_quality_cron.py::test_cron_dst_fall_back_emits_one_local_wall_time`、`tests/test_w7_quality_edges.py::test_schedule_scan_dst_fall_back_triggers_once`）。

## 2. 工具与规则

环境：Python 3.13.7（uv）、ruff 0.17.8、mypy 2.5.0、pyright 1.1.414、bandit 1.9.4、TLC2 2026.12.27（OpenJDK 21.0.12.1）。未调用真实 LLM、未写密钥、未部署。

### ruff

`pyproject.toml` 当前选择：

```toml
select = [
  "E", "F", "I", "UP", "B", "SIM", "ASYNC", "RUF",
  "DTZ", "T10", "TID", "LOG", "PLE", "ICN",
]
ignore = ["B008"]  # FastAPI Depends(...) 作为默认参数是框架惯用法
```

本次新增的 6 组规则在当前仓库（`app/ tests/ scripts/`）均为 0 违规，`uv run ruff check .` 通过；新测试文件与 `formal/run-tlc.sh` 也通过 ruff。

更严格审计命令（不改默认配置）：

```bash
uv run ruff check --select E,F,I,UP,B,SIM,ASYNC,RUF,C4,PTH,RET,ARG,BLE,DTZ --ignore B008 app
```

实测 `app/` 98 条（不含已忽略的 141 条 `B008`）：

| 规则 | 数量 | 处置 |
|---|---|---|
| `BLE001` blind except | 69 | 列清单；多数是边界隔离/降级路径，建议按模块逐批收窄到具体异常并记录日志（不宜机械替换） |
| `ARG001/ARG002` 未用参数 | 19 | 列清单；多为回调签名/固定接口/测试依赖，建议 `_` 前缀或 `del`，不是运行时缺陷 |
| `RET504` | 3 | 可直接简化，但位于 `app/domain/providers.py`、`app/worker/attempt.py`、`app/worker/sandbox.py`，留给对应模块 owner |
| `C416/C420` | 3 | `dict()` / `dict.fromkeys()` 机械替换，低风险，同上避免并发冲突 |
| `PTH101/105/108` | 5 | `Path` 替换 `os.*`，低风险，涉及 `app/domain/assets.py`、`app/agent_runtime/tools.py` |

说明：`ruff` 的 `--select` 会覆盖配置中的选择集，因此审计命令显式加 `--ignore B008` 才能复现 98 条。

### bandit

```bash
uvx bandit -r app
```

结果：19 条（High 0 / Medium 2 / Low 17；38,000+ 行）。

| 位置 | 规则 | 判断与建议 |
|---|---|---|
| `app/domain/skills.py:766, 774` | B310 urlopen | **Medium**。`_default_get_json/_default_get_text` 对 GitHub API URL 调用 `urlopen`，未显式限制 scheme/host。建议在函数入口校验 `urlparse(url).scheme == "https"` 且 host 在 GitHub 允许列表（或改用带 base URL 的客户端），防 `file://` 等 scheme 注入。 |
| `app/agent_runtime/mcp.py:93`、`app/agent_runtime/runtime.py:1480`、`app/core/logging.py:162`、`app/worker/sandbox.py:103` | B110 try/except/pass | 静默吞异常；建议至少 `logger.debug(..., exc_info=True)`（日志脱敏路径保留）。 |
| `app/api/app_host.py:125`、`app/worker/version_pipeline.py:184, 266` | B112 try/except/continue | 建议收窄异常类型（如 `ValueError`/`binascii.Error`）并丢弃告警计数/日志。 |
| `app/domain/pip.py:354`、`app/domain/workspace.py:58`、`app/worker/attempt.py:397`、`app/worker/inbox_processor.py:476`、`app/worker/sandbox.py:532` | B101 assert | 生产代码中的 `assert` 在 `-O` 下会被移除；这些是内部不变量检查，建议改为显式 `if ...: raise` 或类型收窄。 |
| `app/agent_runtime/milo_tools.py:284`、`app/domain/providers.py:153`、`app/eval/suites.py:88-90` | B105 hardcoded password | 误报（数字/阈值/`None` 被识别为密码）。无需处理。 |

### mypy / pyright 基线（仅报告，未纳入 CI 门禁）

```bash
uvx mypy app --ignore-missing-imports      # 63 errors in 17 files
uvx pyright app --pythonpath .venv/bin/python --pythonversion 3.13   # 109 errors
```

- mypy 类型码分布：`union-attr` 32、`arg-type` 15、`attr-defined` 5、`no-redef` 3、`assignment` 3、`func-returns-value` 2、`call-overload` 2、`index` 1。集中在 `app/eval/runner.py`(13)、`app/eval/metrics.py`(10)、`app/agent_runtime/runtime.py`(8)、`app/worker/sandbox.py`(7)。
- pyright 类型码分布：`reportArgumentType` 39、`reportOptionalMemberAccess` 34、`reportPossiblyUnboundVariable` 21、`reportAttributeAccessIssue` 10，其余 5。
- 主要根因是 `dict[str, Any] | None` 未收窄就 `.get()`，以及动态 JSON/Agno 结构缺少 TypedDict/模型。建议按模块补 `if payload is None: ...` 与小 dataclass/TypedDict 后再把 mypy 子集纳入 CI；本次不批量改 app。

### 密钥扫描

```
scripts/security-check.sh   # ruff + W3 安全回归 + 聚焦历史套件（85 个测试）
```

- 在隔离工作树复跑：**85 passed**（w7-formal 分支）。
- 观察记录：首次在共享主工作树上运行（其他 worker 正在改 `main`）时，`test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted` 失败一次（期望 401 实际 202），随后隔离重跑与单测均通过，未复现；按共享工作树并发改动/时序异常记录，不列为已确认缺陷。

## 3. 静态分析发现清单（app，严格规则面，不含 B008）

逐条输出（`app/` 下 98 条）按规则分组如下。建议：先修 `RET504/C416/C420/PTH*`（低风险），`ARG` 随模块清理，`BLE001` 按模块评估是否需要收窄异常，不要全局替换。

### ARG001

- `app/api/connectors.py` L48 — Unused function parameter: `owner_token_hash`（FastAPI 依赖注入占位，可加 `_` 前缀或 `del`）
- `app/api/eval.py` L76 — Unused function parameter: `owner_token_hash`（同上）
- `app/api/home.py` L171 — Unused function parameter: `response`（同上）
- `app/api/schedules.py` L106 — Unused function parameter: `owner_token_hash`（同上）
- `app/core/alembic_filters.py` L39, 40 — `compare_to`; `reflected`（Alembic 回调固定签名，可 `del` 或加下划线）
- `app/domain/issues.py` L1195, 1209 — `project`; `session`（检查是否遗留参数）
- `app/domain/versions.py` L353, 539 — `assignment`; `message`（统一签名占位）
- `app/eval/metrics.py` L184 — `metric`（统一回调签名）
- `app/worker/attempt.py` L303, 538, 1234 — `card_id_str`; `persister`; `runtime`（签名兼容/未用上下文，建议删除或下划线）
- `app/worker/inbox_processor.py` L851 — `decision`（统一签名）
- `app/worker/version_pipeline.py` L470 — `assignment_id`（统一签名）

### ARG002

- `app/agent_runtime/runtime.py` L449, 706 — `callback`; `user_id`（协议方法固定签名）
- `app/domain/skills.py` L800 — `commit`（协议方法固定签名）

### BLE001

- `app/agent_runtime/hitl.py` L460, 500 — 捕获 `Exception`（Agno/DB 边界；第 460 行是 resume 失败降级，建议记录 `logger.exception` 后再转错误）
- `app/agent_runtime/mcp.py` L93, 298 — 捕获 `Exception`（第 93 行读取配置失败静默跳过：见 bandit B110，建议 debug 日志）
- `app/agent_runtime/milo_tools.py` L451, 527, 567, 606, 632, 651, 676, 720, 793, 816, 852, 919, 943, 993, 1052, 1083, 1112, 1242, 1321, 1365, 1423, 1471, 1517 — 工具入口统一兜底；建议抽出 `@tool_guard` 收窄记录，避免 23 处重复宽捕获
- `app/agent_runtime/models.py` L317, 705 — 捕获 `Exception`（序列化/模型边界）
- `app/agent_runtime/recording.py` L172, 208 — 捕获 `Exception`（事件持久化降级）
- `app/agent_runtime/runtime.py` L346, 783, 832, 1054, 1112, 1480 — 捕获 `Exception`（运行时边界）
- `app/agent_runtime/skills.py` L35 — 捕获 `Exception`
- `app/api/app_host.py` L125, 347, 404 — 捕获 `Exception`（L125 同时命中 bandit B112）
- `app/api/middleware.py` L82 — 捕获 `Exception`（中间件兜底，保留但记录 request id）
- `app/connector_probe.py` L44 — 捕获 `Exception`
- `app/core/logging.py` L162 — 捕获 `Exception`（日志处理器兜底，避免递归）
- `app/domain/assets.py` L639 — 捕获 `Exception`
- `app/domain/eval.py` L137 — 捕获 `Exception`
- `app/domain/skills.py` L390, 803 — 捕获 `Exception`
- `app/eval/cli.py` L121, 136, 187 — 捕获 `Exception`
- `app/eval/runner.py` L281, 350 — 捕获 `Exception`
- `app/eval/service.py` L212 — 捕获 `Exception`
- `app/services/provider_probe.py` L135 — 捕获 `Exception`
- `app/worker/attempt.py` L108, 288, 298 — 捕获 `Exception`
- `app/worker/inbox_processor.py` L115, 723, 1004 — 捕获 `Exception`
- `app/worker/naming.py` L245, 261 — 捕获 `Exception`
- `app/worker/sandbox.py` L103 — 捕获 `Exception`
- `app/worker/version_pipeline.py` L184, 266, 612, 825, 965 — 捕获 `Exception`

### C416

- `app/agent_runtime/tools.py` L274 — Unnecessary dict comprehension → `dict(...)`

### C420

- `app/domain/overview.py` L358 — Unnecessary dict comprehension → `dict.fromkeys(...)`
- `app/domain/serialize.py` L238 — Unnecessary dict comprehension → `dict.fromkeys(...)`

### PTH101

- `app/domain/assets.py` L415 — `os.chmod()` → `Path.chmod()`

### PTH105

- `app/agent_runtime/tools.py` L297 — `os.replace()` → `Path.replace()`
- `app/domain/assets.py` L416 — `os.replace()` → `Path.replace()`

### PTH108

- `app/domain/assets.py` L419 — `os.unlink()` → `Path.unlink()`

### RET504

- `app/domain/providers.py` L513 — unnecessary assignment to `rows` before `return`
- `app/worker/attempt.py` L1214 — unnecessary assignment to `action` before `return`
- `app/worker/sandbox.py` L399 — unnecessary assignment to `outcome` before `return`

## 4. TLA+ 结论摘要

详见 [formal/README.md](../../formal/README.md)。要点：

- `ConversationQueue`：队列容量上界、会话内至多一个 processing、FIFO（总选最小 `queue_order`）、`queue_order` 不复用，以及 STOP 后队列最终排空 / stop 最终确认。模型覆盖“STOP 在途时 enqueue → 被 guarded 到 AckStop 之后才启动”的真实行为。
- `HitlResume`：首次回答唯一、重复相同回答幂等且不重复入队 resume、不同回答拒绝、重复 resume 任务至多一次认领、STOP/取消后不 resume、card 与 request 状态同步。
- `PublishPointer`：publish/unpublish 只改 verified 指针；`published_at` 只置位不清除，slug 首次发布后永久锁定（含 unpublish 之后）；`restore_version` 不改变 `published_version_id`。
- 变异测试：破坏 FIFO、重复认领、restore 改 published、发布后改 slug 四种变异均被 TLC 报错捕获。
- 缺口（见 §5）：模型不覆盖 HITL 认领提交后的 worker 崩溃恢复；活性仅在公平调度假设下成立；参数有界（队列容量 2 / 消息 4 / 版本 3）。

## 5. 发现的问题与处置（#1/#2 已在 W7 follow-up 修复）

| # | 严重度 | 位置 | 现象 | 证据 | 处置 / 建议 |
|---|---|---|---|---|---|
| 1 | 中 | `app/worker/attempt.py:resume_requirement` + `app/domain/watchdog.py` | 认领 `worker_resume_claimed` 提交后、`continue_run` 完成前崩溃：重复 resume 返回 `idempotent`，工单永久停在 `awaiting_answer`；watchdog 只处理 queued/working | `tests/test_w7_quality_edges.py::test_resume_after_committed_claim_stale_is_recovered_by_watchdog` | **已修复**：`_fail_stale_awaiting_answer` 覆盖无 pending 请求且 resume 窗口超时的 `awaiting_answer` 工单（含已认领崩溃与未认领 resume 丢失），fail ticket + 可重试 system_problem 卡；不重跑 `continue_run`，重复 resume 仍幂等 |
| 2 | 低 | `app/domain/schedules.py:next_run_after/preview_next_runs/scan_due_schedules` | 秋季 DST 回拨日，每日 01:30 计划生成两个不同 UTC 触发点，当天触发两次 | `tests/test_w7_quality_cron.py::test_cron_dst_fall_back_emits_one_local_wall_time`、`tests/test_w7_quality_edges.py::test_schedule_scan_dst_fall_back_triggers_once` | **已修复**：按本地墙钟 key 去重（next/preview + 扫描 dedupe key 归一 fold + 延迟扫描守卫）；spring-forward 与跨时区行为保持不变 |
| 3 | 提示 | `app/domain/skills.py:766, 774` | `urlopen` 未限制 scheme/host（bandit B310 Medium） | bandit 输出 | 入口校验 https + GitHub 允许 host |
| 4 | 提示 | 5 处生产 `assert` | `assert` 在 `python -O` 下被移除，关键检查失效 | bandit B101 清单 | 改为显式异常或类型收窄 |

## 6. 新增测试清单（22 个）

文件：`tests/test_w7_quality_edges.py`（16，真实 PostgreSQL + FastAPI/domain）与 `tests/test_w7_quality_cron.py`（6，纯函数）。

| 测试 | 覆盖的真实场景/边界 |
|---|---|
| `test_enqueue_capacity_counts_only_active_user_messages` | 容量只统计 `role=user` 的 queued/processing；terminal/cancelled/bot 不占位；取消一条释放一个槽位；`queue_order = max(user)+1` |
| `test_concurrent_enqueue_same_idempotency_key_creates_one_message` | 两线程同时带同一 `Idempotency-Key` 入队：只创建 1 条消息/Inbox 事件/Project 事件/幂等记录，两次返回同 id |
| `test_concurrent_enqueue_without_key_assigns_unique_queue_orders` | 四线程无幂等键并发入队：`queue_order` 为 1..4 无重复（会话锁串行化） |
| `test_empty_conversation_message_list_and_invalid_cursor` | 空会话列表、各状态过滤空结果、非法 cursor 422、仅 bot 消息也可列出 |
| `test_concurrent_conflicting_request_answers_only_first_wins` | 两个并发相反回答（approve/deny）：仅一个成功并产生一次事件/resume；另一个 409 `request_already_answered` |
| `test_resume_after_committed_claim_stale_is_recovered_by_watchdog` | 认领标记已存在时 resume 任务幂等不调用 `continue_run`；claim 超时后 watchdog 置 failed + `watchdog_resume_stuck` + 可重试卡；重复 tick/resume 幂等；owner retry 生成第 2 次 assignment 并关闭卡片 |
| `test_watchdog_awaiting_answer_pending_or_fresh_resume_survives` | 等待用户回答（pending request）、刚回答未认领、恢复进行中（新鲜 claim）、STOP 中工单均不被误判卡死 |
| `test_watchdog_recovers_stale_unclaimed_answered_request` | 已回答但未写 claim 且 resume 任务丢失超过超时窗口 → watchdog 同样回收为可重试失败 |
| `test_watchdog_working_ticket_without_running_assignment_fails_stuck` | working 工单无 running assignment → failed + `watchdog_stuck` + system_problem 卡；二次 tick 幂等 |
| `test_watchdog_stale_ticket_with_fresh_running_assignment_survives` | 工单 `updated_at` 超时但存在新鲜 running assignment 时不被误判卡住 |
| `test_watchdog_multiple_running_assignments_fail_all_once` | 同一工单两个 running assignment（一个超时一个新鲜）：两个都 failed，但只生成 1 张卡/1 次 ticket/assignment 事件 |
| `test_watchdog_scope_and_request_expiry_boundaries` | `project_id` 过滤不影响其他项目；过期请求是否过期只取决于 `expires_at`（未来/NULL 不动），对应 card 同步 expired |
| `test_watchdog_request_expiry_exact_boundary` | `expires_at == now` 触发过期（`<=` 边界），晚 1 秒不触发，NULL 不触发 |
| `test_unpublish_keeps_slug_lock_and_restore_preserves_published` | 下线后 `published_at` 保留 → 换 slug 重新发布 409 `slug_locked`；无 slug 重发沿用旧 slug；restore 只改 head，不改 published/slug |
| `test_concurrent_restore_same_idempotency_key_creates_one_version` | 两请求并发 restore 同一 `Idempotency-Key`：都返回 201 同一版本，仅新增 1 个版本/1 个事件/1 条幂等记录 |
| `test_next_run_shanghai_cross_year_conversion` | `Asia/Shanghai` 08:30 跨年换算 UTC（2027-01-01 00:30Z） |
| `test_next_run_naive_after_is_treated_as_utc` | 无时区 `after` 按 UTC 解释，不抛 naive/aware 比较错 |
| `test_cron_dst_spring_forward_clamps_nonexistent_local_time` | 春季 DST 跳变日 02:30 不存在 → croniter 钳到 03:00 EDT，之后恢复 02:30 |
| `test_cron_dst_fall_back_emits_one_local_wall_time` | 秋季 DST 回拨日 01:30 只触发一次（保留 05:30Z）；第一 fold 后跳过第二 fold；folds 之间创建调度仍触发一次 06:30Z EST |
| `test_cron_leap_day_and_preview_count_clamping` | 2 月 29 日下一条为 2028-02-29；preview 次数 0→1、100→50（上限 50） |
| `test_cron_validation_rejects_unknown_timezone_and_bad_cron` | 未知时区与 6 字段 cron 均抛 `invalid_schedule` |
| `test_schedule_scan_dst_fall_back_triggers_once` | 回拨重复小时内延迟扫描只写 1 个 Inbox 事件且 next_run 跳到次日；遗留指向第二 fold 的 next_run 被墙钟 dedupe 抑制 |

缺口判断依据：已有套件已充分覆盖并发同答案 HITL（`test_request_respond_concurrent_same_answer_only_one_claim`）、并发 publish（`test_concurrent_publish_keeps_pointer_and_events_consistent`）、restore 不改 published 的成功路径、跨 owner 404 矩阵（`test_w3_security_cross_owner.py`）、SSE `Last-Event-ID`/保留窗口/断线恢复（`test_events_sse.py`）、消息基础分页、32000 字符上限与基础满队列；本次只补上述未覆盖的并发冲突、容量计数边界、watchdog 分支、下线后 slug 锁、restore 并发幂等和 cron/DST 边界。

## 7. 验证记录

- `uv run ruff check .`：通过（0 违规，含新增规则与新增测试文件）。
- `uv run pytest --collect-only -q`：522 tests collected（`main@7db493d`）。
- `uv run pytest -q`：`521 passed, 1 skipped in 202.20s`（全量；skip 为既有环境相关用例）。新增 22 测试单独运行为 `22 passed in 6.90s`。
- `./formal/run-tlc.sh`：3 个 spec 全部 `Model checking completed. No error has been found.`，退出码 0。
- `uvx bandit -r app`：19 条（见 §2）。
- `uvx mypy app --ignore-missing-imports`：63 errors / 17 files（基线，未设门禁）。
- `uvx pyright app --pythonpath .venv/bin/python --pythonversion 3.13`：109 errors / 1 warning。
- `scripts/security-check.sh`：隔离工作树上 `85 passed in 55.85s`，ruff 通过。

## 8. 未做事项

- W7 follow-up 已修改 `app/domain/watchdog.py` 与 `app/domain/schedules.py` 修复发现 #1/#2；bandit B310/B101 与严格 ruff 的 98 条 app 清单仍未批量修复（避免与并行修改 `app/domain/*`、`app/main.py`、`app/core/config.py` 的 worker 冲突）。
- 未把 mypy/pyright 纳入 CI 门禁（当前基线噪声大，需先补类型收窄）。
- 未建模 token 预算/平台限额（由 W7-platform-limits worker 负责）与 `app/main.py` 中间件。
- TLA 未覆盖 PostgreSQL 隔离级别、advisory lock 61-bit 哈希碰撞、Procrastinate 重试语义与多会话/多工单并发；模型参数有界（见 `formal/README.md`）。
- 未配置前端 lint/测试（本任务范围仅后端）。
