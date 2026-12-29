# ADR-0019: Super-agent 框架落地边界与演进

## Status

Accepted — 2026-12-29（记录已落地的 Super-agent 架构边界与演进方向；详细对照见 [`../engineering/super-agent-architecture.md`](../engineering/super-agent-architecture.md)）。部分能力（投机执行、多 Worker 并行、LLM Watchdog、Eval 运行时准入、Scout 独立 run）**未实现**，属于本文明确记录的差距而非隐含承诺。

## Context

- DeepSeek Harness 的 Super-agent 设计（2026-10-31）提出五个模块：双层 Router/Worker、事件驱动（Fast/Slow Path + Thread 订阅 + Inline/Spill）、面向人交互（全双工非阻塞 + 按渠道输出）、计算/状态/环境分离、Watchdog（外部控制回路 + LLM 判断跑偏），以及 Source/Trigger/Thread/Eval/Decision/Ticket/Mandate/Assignment/Report/Attention/Subscription/Outbox/Policy/Watchdog 等领域对象（[`../proposal.md`](../proposal.md) §4.4）。
- 我们的产品是“一句话生成应用 + 常驻运行时”，需要把该设计落到一个真实可运行的 App Studio 中；但 24h 墙钟 + 单人 + 单机单副本部署，不可能完整实现所有概念。
- 需要在“架构叙事”与“代码事实”之间画清边界：哪些是已落地的核心，哪些是简化版，哪些留待演进；并且不能让文档暗示未实现的能力（例如 LLM Watchdog、多 Worker 并行）已经具备。

## Decision

### 1. 落地哪些（核心主干，已实现）

| 模块 | 决策 | 代码归属 |
|---|---|---|
| 双层 Router / Worker | **Milo = Router**：结构化 triage（无工具）+ 显式对话轮（24 工具，含 11 低风险写）；**Nova = 编码 Worker**（文件工具 + Skills）；**Pip = 验收 Worker**（硬规则 + 页面验证 + LLM 清单）；Worker 不直接与 owner 对话，通过 Ticket/卡片/版本/事件汇报 | `prompts.py`、`inbox_processor.py`、`attempt.py`、`version_pipeline.py`、`milo_tools.py` |
| 事件驱动 | 所有输入写 `inbox_events`；**Fast Path（零 LLM）** 做来源/暂停/去重/Issue 确定性派发/同线程直通；**Slow Path** 走 Milo triage；`observe/auto` 由 `policies.accept_mode` 控制；同 `thread_key` 活跃 Ticket 直通（`mandate.follow_ups`） | `app/domain/inbox.py`、`app/worker/inbox_processor.py`、`app/domain/issues.py` |
| 面向人交互 | 消息队列（上限 20）+ 运行中追问 + STOP；服务端驱动卡片/请求（审批/提问/OAuth/确认）；SSE 事件流按 `seq` 重放；Outbox（UI 通道真实，email/composio 占位）；Milo 非阻塞提示词规则 | `messages.py`、`cards.py`、`requests.py`、`events.py`、`outbox.py`、`app/api/events.py` |
| 计算/状态/环境分离 | Web 只做控制面/写库/入队；Worker 无状态执行 Procrastinate 任务；领域表是产品真相，Agno 表是执行真相；`builder-sandbox` stateless、无 DB、无密钥、无外网；Worker 崩溃靠任务重试 + DB 状态恢复 | `app/api/`、`app/worker/`、`builder_sandbox/`、`app/agent_runtime/` |
| Watchdog（基础） | `watchdog_tick` 每 5 分钟：过期请求、1800s run 超时、900s 排队超时、缺 assignment/无 pending request 的卡住状态 → 失败/阻塞 + 可重试 `system_problem` 卡；幂等 | `app/domain/watchdog.py`、`app/worker/always_on.py` |
| 领域对象 | `decisions`、`tickets`（`mandate` JSONB）、`assignments`、`issues`、`policies`、`outbox_messages`、`project_events`；`thread_key` 作为会话/Issue 线程；卡片承担报告载体；Needs you 承担注意力入口 | `app/domain/models.py`、`overview.py`、`console.py` |

### 2. 明确简化 / 未实现（边界）

| 能力 | 决策 | 原因 |
|---|---|---|
| **投机执行** | 不做（P0/P1） | 需要预算上限、候选管理与“先做后交付”的产品语义；先保证 accept 后才执行的可控成本路径 |
| **多 Worker 并行 / DAG 并行调度** | 当前每 Ticket 顺序执行（会话串行 + run 并发上限 owner 2 / 全局 4，进程内）；依赖 DAG 只决定派发时机，不并行多个 Ticket | 单 worker 副本、单机资源；多副本与 DB 级准入列为演进阶段 1 |
| **Thread 订阅通用化** | 只做显式 chat/home 同线程直通；webhook/schedule/bot 事件仍走 Milo；没有通用 Subscription 注册表 | 避免在权限/策略快照未完善前让非显式事件绕过 triage |
| **Inline & Spill / 链式召回** | 只做 Inline 截断 + 结构化 ID 指针；无自动 spill 摘要/向量召回；项目记忆 `notes` 写入已实现但未注入提示词 | 规模小，先保证确定性与权限；记忆注入是 P0 修复项（见复盘 §5） |
| **Eval 运行时准入** | 不做：Eval 2.0 是离线套件/报告/门禁页，不阻断 accept/发布 | 真实 LLM 阈值未校准；先用于回归与展示，准入列为阶段 2 |
| **LLM Watchdog** | 不做：Watchdog 只看超时与状态一致性，不判断“跑偏/空转” | 需要轨迹理解与误杀控制；先做确定性兜底 |
| **Scout 独立 Worker** | 只有模板/工具白名单/授权；Issue 指派给 Scout 时 `run_ticket_attempt` 仍走 Nova 流水线（`_runtime.start_run({"key": "nova"})`） | P0 聚焦 Nova/Pip 主链；Scout 为产品名册与未来调研入口，文档如实标注 |
| **按渠道适配输出 / Attention 系统** | 只做 UI 聊天 + 卡片 + Needs you + UI Outbox；email/composio 占位；无优先级/安静时段/多端已读 | 匿名 owner 单端使用；渠道与注意力引擎留到阶段 2/3 |
| **A2A / 外部 Agent** | 不启用 `a2a_interface`；内部只走领域事件（ADR-0009） | 单一任务状态机与最小权限；跨边界列入阶段 3 |
| **多副本 / 高可用** | 当前 web=1、worker=1；周期任务去重具备跨副本设计（`procrastinate_periodic_defers`），限流/事件锁为进程内 | 单机演示部署；多副本需要 DB 级准入、共享限流与验证 |
| **记忆注入与自动 spill** | 未接线（`memory_notes` 参数存在但 Worker 未传） | P0 修复项，列入复盘 §5 与阶段 2 |

### 3. 与 DeepSeek Harness 的取舍原则

1. **保主干，不保术语**：Router/Worker、Fast/Slow Path、Ticket/Mandate/Assignment、Policy、Outbox、Watchdog 主干落地；不为了“对齐名词”造空表（如无独立 Report 表，报告落在卡片/版本/消息）。
2. **权限先于智能**：任何绕过权限/策略的“智能捷径”（如非显式事件直通 Worker、LLM Watchdog 直接改状态）先不做；自动化必须有审计与回滚。
3. **确定性优先，LLM 加在边界**：状态推进、幂等、超时收口用代码；LLM 只用于判断与生成，输出必须 schema 校验、失败显式。
4. **诚实披露差距**：产品/演示/文档同时呈现“已实现/简化/未实现”；未验证能力不写成已完成。

### 4. 演进路线（3 阶段，详见架构文档 §5）

| 阶段 | 主题 | 核心 |
|---|---|---|
| 阶段 1 | 画布控制面 + 多 Worker 并行 / 依赖驱动 DAG | `canvas_ref` 选区作为上下文；画布派单；DB 级 run 准入；同项目多 Ticket 并行与候选分支 |
| 阶段 2 | 投机执行 + 通用订阅 + Eval 准入 + LLM Watchdog + 记忆接线 | 低风险先做后交付；Thread 订阅注册表；accept 前 Eval gate（off/observe/auto）；Watchdog 基于轨迹给证据；`memory_notes` 注入与自动 spill 摘要 |
| 阶段 3 | 多用户/团队 + A2A 外部 Agent + 自进化 Skills | 真实身份与共享画布（多人光标）；显式白名单的跨边界 Agent；从成功任务提炼技能并回归后发布 |

每阶段带验收标准，且必须可配置关闭、可回滚；不破坏现有主链。

## Consequences

**更容易**

- 主干设计与代码一一对应，评审可沿文档追到表/函数/测试；ADR 记录“没做什么”可防止过度承诺。
- Router/Worker 隔离 + 事件驱动让我们在单机上获得清晰的成本与权限边界：Milo 不碰文件，Nova/Pip 不直接面向用户，所有副作用有审计。
- Watchdog 与幂等/锁/唯一约束组合出“至少一次投递但状态收敛”的可预测失败语义（代价见下）。

**更难 / 需承担**

- 与 DeepSeek Harness 的差距是真实存在的（无投机、无并行、无 LLM Watchdog、Eval 不 gate、Scout 未接 run、记忆未注入）；对外讲述必须准确，否则演示一问即穿。
- 把“Router 能办事”作为产品选择（Milo 11 个写工具）会持续带来权限/验收闸口的设计压力（如 ADR-0018 的 Issue done 禁写）。
- 阶段 1 的并行调度与 DB 级准入会改动 Worker 核心路径，需要先补多副本/锁/幂等测试，时间成本高。

**验证**

- 已有：`tests/test_s1_04*`、`tests/test_w2_01_issue_flow.py`、`tests/test_w2_03_always_on.py`、`tests/test_w6_4_milo_tools.py`、`tests/test_w4` 系列、`docs/implementation/gate-*.md`、`evidence/w7/live-e2e`（真实模型端到端一次）。
- 待补（阶段 1 前）：多副本 Worker 并发/重复投递测试、DB 级 run 准入、`canvas_ref` 权限测试、`Scout` 是否独立路由的决策（或明确维持“模板未启用 run”）。

**参考**：[`../engineering/super-agent-architecture.md`](../engineering/super-agent-architecture.md)、[`../engineering/lifecycle-state-machines.md`](../engineering/lifecycle-state-machines.md)、[`../engineering/context-and-memory.md`](../engineering/context-and-memory.md)、[`../engineering/limits.md`](../engineering/limits.md)、[ADR-0008](0008-connector-grants.md)、[ADR-0009](0009-a2a-boundary.md)、[ADR-0011](0011-project-issues.md)、[ADR-0018](0018-milo-clarify-and-acceptance.md)、[ADR-0020](0020-canvas-aigc-control-plane.md)。

## 实现状态补充（2026-12-29 W9-D 核对 `main@fc26d17`）

- 五模块中 Router/Worker、事件驱动、面向人交互、计算/状态/环境分离、基础 Watchdog 已实现并测试；简化/未实现项见 §2，与 [`../engineering/super-agent-architecture.md`](../engineering/super-agent-architecture.md) §3 一致。
- 特别核对：`run_ticket_attempt` 固定调用 `key="nova"`，`assignment.worker` 暂不影响执行 Agent；`memory_notes` 未传；Eval 不参与 accept；Watchdog 无 LLM 判断；无多副本验证。以上均作为差距记录，不在本 ADR 宣称已实现。
