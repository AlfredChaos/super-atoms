# Super-agent 架构：DeepSeek Harness 设计的落地与演进

> **状态**：2026-12-29（W9-D #93）。以 `app/domain/{inbox,tickets,issues,watchdog,outbox,schedules}.py`、`app/worker/{inbox_processor,attempt,always_on}.py`、`app/agent_runtime/{milo_tools,prompts,mcp}.py` 为准。  
> **相关**：[提案 §4.4 DeepSeek Harness 调研](../proposal.md)、[ADR-0009 A2A 边界](../adr/0009-a2a-boundary.md)、[ADR-0011 Issues](../adr/0011-project-issues.md)、[ADR-0018](../adr/0018-milo-clarify-and-acceptance.md)、[ADR-0019](../adr/0019-super-agent-framework.md)、[ADR-0020](../adr/0020-canvas-aigc-control-plane.md)、[生命周期与状态机](lifecycle-state-machines.md)、[World Canvas](world-canvas-and-aigc.md)。  
> **口径**：本文逐项对照 DeepSeek Harness 的五模块与 14 个领域对象，明确哪些已落地、哪些只做了简化版、哪些未做。

## 0. 一句话结论

我们用“**常驻 Milo（Router）+ 隔离的 Nova/Pip Worker + Inbox 事件驱动 + Postgres 持久化 + 时间窗 Watchdog**”落地了 Super-agent 的主干；但没有投机执行、没有多 Worker 并行（每 Ticket 顺序执行）、没有 LLM 判断跑偏、没有跨边界 A2A；**画布尚未成为控制面**。我们主张 AIGC 通用 Agent 的控制面应是以画布为中心的空间工作台，而不是线性聊天——这是下一步演进的论点，不是现状。

---

## 1. 五模块逐项对照

### 1.1 双层 Router / Worker

| 设计 | 我们的落地 | 状态 |
|---|---|---|
| 常驻 Router（承接人类交互、跨任务协调、全局记忆；可不配 Bash；轻量模型） | **Milo**：`inbox_events` 的结构化 triage（`MiloDecision`，无工具）+ 显式 chat/home 的流式对话轮（24 个系统工具：13 只读 + 11 低风险写）；默认轻量/默认模型由 Provider Registry 解析 | **已实现**（Milo 有低风险写工具，不是零写权限；无文件/shell 权限） |
| 上下文隔离的 Worker（完整执行工具、强模型；不直接与人交互，通过报告汇报） | **Nova**（文件工具 `file.list/read/write/delete` + `asset.use` + Skills）与 **Pip**（硬规则 + 页面验证 + LLM 清单 judge）；Worker 在独立 run 中执行，提示词不共享对话史，只拿 Ticket mandate/版本/报告 | **已实现**（Nova/Pip 通过 Worker 任务内管道衔接，不直接与 owner 对话） |
| Worker 通过 Ticket/事件汇报 | `tickets/assignments`、`cards`（`eval_report`/`preview`/`system_problem`）、`messages`、`versions`、`project_events`/SSE | **已实现**；没有独立 `reports` 表（见 §2） |
| **Scout** 作为第四个 Worker | 模板（调研角色、`research.search` 工具白名单、默认无连接器 grant）已创建并可在 Agent/Issue 中选择；**但没有独立的 Scout 执行链路**——Issue 指派给 Scout 时 `run_ticket_attempt` 仍走 Nova 的生成流水线（`_invoke_nova` 固定 `key="nova"`） | **部分实现**：只有定义/授权/头像，未接入独立 run |
| Router 同时是对话界面 | Milo 对话在 `inbox_processor._stream_milo_reply` 中作为同一事件的第二轮执行，工具调用写审计 | **已实现**（两轮 = triage + reply；一次事件内顺序执行） |

**默认权限边界**：Milo 不拥有文件工具与 shell；Nova/Pip 不拥有发布/连接器授权/OAuth/Provider 管理工具。Milo 的 11 个低风险写工具可通过对话直接操作项目/Issue/定时/记忆，这是有意的产品选择（“管家能办事”），不是安全漏洞，但需要审计与提示词约束。

### 1.2 事件驱动

| 设计 | 我们的落地 | 状态 |
|---|---|---|
| 环境事件叫 Trigger / Source | `inbox_events.source ∈ {home, chat, schedule, webhook, connector, issue, dependency, manual, watchdog}`；来源写入方：API（home/chat/webhook 管理）、`schedule_scan`、`maybe_dispatch_issue`、`dispatch_issue`、watchdog（间接） | **已实现** |
| Fast Path（代码过滤）/ Slow Path（LLM） | Fast Path：来源白名单 / `policy.paused` / 消息状态 / 去重 / Issue 来源确定性建 Ticket / 同线程直通；Slow Path：Milo triage（LLM） | **已实现** |
| Thread 订阅：同主题后续事件直通 Worker | `thread_key`：会话 = `str(conversation_id)`；Issue = `issue:{issue_id}`；显式 chat/home 消息遇到同 `thread_key` 活跃 Ticket → 写 `mandate.follow_ups`，不再调 Milo | **已实现**（仅显式 chat/home 路径；非显式 webhook/schedule 仍走 Milo） |
| Inline & Spill + 链式召回（ID 指针） | Inline：固定字段截断（800/1200/2000/4000/6000/8000）；ID 指针：Ticket/Issue/Version/Run ID + Milo 查询工具 + Nova 文件工具；无自动 spill 摘要、无向量召回 | **部分实现**（见 [context-and-memory](context-and-memory.md) §5） |
| 投机执行（先做后交付） | 无 | **未实现** |
| 并发 Worker | 每 Ticket 一个 Assignment；同一会话 advisory lock 串行；`run_ticket_attempt` 一次处理一个 ticket；run 并发上限 owner 2 / 全局 4（进程内信号量），不足则延迟重投 | **简化**：无多 Worker 并行处理同一任务的不同分支；无 DAG 依赖并行调度 |
| Eval 准入（accept 前） | Eval 2.0 有 `triage-20` / `judge-12` 套件、门禁阈值与报告（mock 运行）；但不拦截 `finalize_decision`，也没有“候选版本先过 Eval 再 accept”的准入 | **未实现**（Eval 是离线/设置页能力，不是运行时门禁） |

### 1.3 面向人的交互

| 设计 | 我们的落地 | 状态 |
|---|---|---|
| 全双工/非阻塞（工具调用 start/stop，结果作为新事件回来） | 消息先入队后处理（队列上限 20）；运行中追问写 `follow_ups`；STOP 异步取消并保留 draft；Milo 对话流式 delta（SSE）；“非阻塞规则”写进 Milo 提示词 | **已实现**（生成主链的 run 本身仍是同步长任务，长时由 SSE 活动卡展示） |
| 按渠道适配输出 | UI 为主：卡片（approval/question/preview/eval_report/connector_auth/tool_result/schedule_created/system_problem/suggestion_chips/decision）+ 聊天气泡；Outbox `ui` 通道即时送达 | **已实现（仅 UI）**；`email`/`composio` 渠道在 Outbox 中为占位，不调用外部服务 |
| 服务端驱动卡片与暂停（Codex App Server 式） | `requests/cards` + `POST /api/requests/{id}/respond`（幂等）+ Agno `requires_confirmation` + `continue_run`；`always_allow` 规则 | **已实现**；真实暂停 run 的浏览器恢复未验证（集成测试覆盖） |
| 安静默认 / 三个问题 | 首页与项目概要展示 Bot 状态/版本/Needs you/最近动态；`suggestion_chips` 与 `look_around` 只读巡检；健康状态不打扰 | **部分实现**：没有全局“安静默认”策略引擎或通知预算 |
| 注意力（Attention） | Needs you（pending requests 聚合，`overview.needs_you` / `GET /api/projects/{project_id}/needs-you`）；Outbox UI 通知 | **简化**：无优先级/去重/静默时段/多端已读 |

### 1.4 计算、状态与环境分离

| 设计 | 我们的落地 | 状态 |
|---|---|---|
| Agent Loop 在无状态容器，会话状态进 DB | Web（FastAPI）只做控制面/API/SSE/写库/入队；Worker（Procrastinate）无状态执行；领域表是产品真相，Agno `agno_*` 是执行真相，经 `run_id/session_id/requirement_id` 关联 | **已实现** |
| 执行环境隔离、断线恢复 | `builder-sandbox` 是无 DB/无密钥/无外网的 stateless HTTP 服务，临时目录一次构建即清；Worker 崩溃后任务重试，从 DB 的 run/session/root 恢复（暂停 run 走 `resume_requirement`） | **已实现**（真实暂停恢复未验证）；“执行环境在用户机器（BYOM）”未做，沙箱是集中服务 |
| 多副本 / 弹性 | 当前部署 web=1、worker=1（进程内并发 2）；代码支持多副本周期任务去重（`procrastinate_periodic_defers`），但限流/事件锁是进程内 | **简化**：未做多副本运行验证；`lock_run_admission` 预留未启用 |

### 1.5 Watchdog

| 设计 | 我们的落地 | 状态 |
|---|---|---|
| 独立外部控制回路（定时消息驱动） | `watchdog_tick` 每 5 分钟（`app/worker/always_on.py` + `app/domain/watchdog.py`） | **已实现** |
| 处理基础设施故障 | ① 过期 pending request → `expired`；② running assignment 超过 `run_timeout_seconds`（默认 1800s）→ Ticket `failed` + 可重试 `system_problem` 卡；③ 排队超过 `queue_timeout_seconds`（默认 900s）→ Ticket `blocked` + 可重试卡；④ `working` 无 running assignment / `awaiting_answer` 无 pending request 超时 → 收敛；⑤ 每步幂等，终态跳过 | **已实现** |
| 用 LLM 判断 Worker 是在推进还是跑偏 | 无。Watchdog 只看时间窗与状态一致性（是否超时、是否缺 assignment、请求是否过期），不读日志/不调模型 | **未实现**（明确差距） |
| 租约/心跳 | 没有单独心跳表；以 `assignments.status=running` + `started_at`/`updated_at` 与 Ticket 状态推断；“租约”语义由任务锁与状态机近似 | **简化** |

---

## 2. 领域对象对照

| DeepSeek 概念 | 我们的表/模块 | 落地程度 |
|---|---|---|
| **Source** | `inbox_events.source`；`schedules`、`webhook_endpoints`、`conversations` 等来源对象 | ✅ 基本对应 |
| **Trigger** | `inbox_events`（事件=触发器）+ Fast Path/Slow Path | ✅ |
| **Thread** | `conversations.thread_key`、`tickets.thread_key`、`inbox_events.thread_key`；Issue 线程 `issue:{id}` | ✅（会话级；不是通用主题订阅注册表） |
| **Eval** | `eval_suites`（triage-20 / judge-12 ready；build-5 / concierge-8 / connector-6 planned）、`eval_runs`、`feedback`、`eval_disagreements` | ⚠️ 离线评测已有，**运行时准入未接** |
| **Decision** | `decisions`（mode/outcome/reason/matched_rule/confidence/needs_approval/tokens/latency） | ✅ |
| **Ticket** | `tickets`（stage/outcome/source_type/source_id/issue_id/thread_key/mandate） | ✅ |
| **Mandate** | `tickets.mandate` JSONB：`inbox_event_id/message_id/conversation_id/goal/source/source_id/thread_key/decision/follow_ups/runtime`（Nova 的 run/session/root/version/build_id/repair_round/assessment） | ✅（无独立表，足够审计） |
| **Assignment** | `assignments`（worker/attempt/status/run_id/session_id）；Agno `agno_*` | ✅ |
| **Report** | 无独立 `reports` 表；结果投影为 `cards`（eval_report/preview/system_problem）、`messages`、`versions`、`tickets.outcome`、`project_events` | ⚠️ 简化（语义分散，按卡片/版本读） |
| **Attention** | Needs you 聚合（`overview`/`console.needs_you`）、Outbox UI、`suggestion_chips` | ⚠️ 简化（无优先级/安静时段/多端已读） |
| **Subscription** | 同线程活跃 Ticket 直通（隐式订阅）；webhook 端点=入站订阅 | ⚠️ 部分（无通用订阅 API；非显式事件仍走 Milo） |
| **Outbox** | `outbox_messages`（ui/email/composio 占位）+ `project_events` SSE | ⚠️ 仅 UI 通道真实投递；外部渠道占位 |
| **Policy** | `policies`：accept_mode(observe/auto)、allowed_sources、paused、rules(always_allow，≤100/32KB)、daily_token_budget | ✅（observe/auto 是核心准入；无复杂规则引擎） |
| **Watchdog** | `app/domain/watchdog.py` + `watchdog_tick` 周期任务 | ⚠️ 时间/状态一致性，无 LLM 判断 |
| **User 自定义 Agent** | P1，`features.custom_agents=false` | ❌ |
| **A2A / 跨边界** | ADR-0009 预留，P0 不启用 `a2a_interface`；内部只走领域事件 | ❌（有意暂缓） |

---

## 3. 与 DeepSeek Harness 的关键差异（不粉饰）

| 维度 | DeepSeek Harness | Super Atoms 现状 |
|---|---|---|
| Router 权限 | Router 可不配 Bash，强调协调与记忆 | Milo 有 24 个系统工具（含 11 低风险写），能直接建项目/Issue/定时；这是“管家型 Router”的设计选择 |
| Worker 能力 | 完整执行工具 + 最强模型 | Nova 只写文件+用素材；构建/验证在 sandbox；Pip 只判断；Scout 未接 run |
| 投机执行 | 先做后交付 | 无；每次必须先 accept 再跑 |
| Thread 订阅 | 通用主题（PR/邮件链）注册与订阅 | 仅会话/Issue thread_key 的隐式直通；webhook/schedule 不订阅 |
| 上下文召回 | Inline & Spill + ID 指针 + 链式召回 | Inline 截断 + 结构化 ID；无自动 spill、无记忆注入（`memory_notes` 未接线）、无向量召回 |
| Eval 准入 | 三种 accept 模式（off/observe/auto）在准入时评测 | observe/auto 只控制是否接；Eval 套件离线运行，不阻断 accept |
| 注意力系统 | 面板“三个问题 + 安静默认” | Needs you + 卡片 + Outbox；没有统一注意力模型 |
| 多 Worker 并发 | 并行执行/多任务 | 单会话串行，每 Ticket 顺序，run 并发限 2/owner、4/全局（进程内） |
| Watchdog | 外部控制回路 + LLM 判断跑偏 | 时间窗与状态一致性检查；无 LLM 判断 |
| 计算环境 | 无状态容器 + BYOM | Worker 无状态 + 集中 builder-sandbox；无 BYOM |
| 跨边界协作 | 有外部 agent/A2A 概念 | ADR-0009 预留未启用 |
| 记忆 | Router 全局记忆、Worker 任务上下文 | 项目级记忆四文件（写入/编辑已实现，提示词注入未接线）；无跨项目全局记忆 |

---

## 4. 为什么 AIGC 通用 Agent 的控制面是画布，不是聊天

> 这一节是把第 5 篇（[World Canvas](world-canvas-and-aigc.md)）的 AIGC 工作台愿景与本篇的 Super-agent 架构合并后的论点；它是**设计主张**，不是已实现能力。

1. **聊天是线性的，产物不是**：一次 AIGC 任务天然产生多个分支（不同提示词、不同种子、不同风格、不同页面变体）。聊天里只能把候选堆在同一条时间线上，比较靠来回滚动；画布可以并列、分组、连线。
2. **聊天里的对象不可寻址**：“把刚才那张图改成暖色”依赖指代消解；画布节点有稳定 ID（`asset_id`、`version_id`、`card_id`），人和 Agent 都能精确引用，选区/注释可以直接变成 `canvas_ref` 传给 Worker。
3. **画布是共享工作记忆**：版本谱系、卡片与工单、Bot 状态、素材引用都以派生边呈现，读一眼就知道“项目现在有什么、谁在做什么、卡在哪”——这正对应 Super-agent 的 Attention 与 Report，而聊天需要把状态重新叙述一遍。
4. **并行分支是可看见的**：同一选题的两个候选版本、两套视觉方案、两条技能路线可以并排存在，由人/Eval 选一个进入主链；这比“另开一个会话”更接近真实团队工作台。
5. **控制面需要“对象 + 关系 + 动作”**：画布上选中对象 → 发任务（Issue/Ticket）→ 结果回到画布 → 验收/发布。聊天适合表达意图，画布适合承载对象、关系与验收。

因此，我们的目标是：**聊天是入口，画布是控制面**——Milo 接住人说的一句话，把它变成画布上的对象与任务；Worker 的产出回到画布；人（以及未来的 Eval gate）在画布上选择、比较与验收。

---

## 5. 演进路线（3 阶段）

| 阶段 | 主题 | 关键能力 | 验收 |
|---|---|---|---|
| **阶段 1：画布控制面 + 并行执行** | 把画布从视图变成控制面；把 Worker 从顺序变成 DAG 并行 | ① `canvas_ref` 选区 → Agent 上下文（见 [canvas 文档](world-canvas-and-aigc.md) §3）；② 从画布创建 Issue/派发 Ticket；③ 依赖 DAG 驱动并行 Worker（同项目多 Ticket 并行、按依赖调度；DB 级 run 准入替代进程内信号量）；④ 每 Ticket 可并行多个候选分支（父子版本/素材候选） | ① 跨项目选区拒绝；② 两个无依赖 Issue 可并行产出两个 verified 版本；③ 依赖未完成不启动；④ 多 worker 副本下并发/锁安全测试通过；⑤ 真实浏览器留证 |
| **阶段 2：投机执行 + 订阅 + Eval 准入** | 让系统“主动多做一点”，并在接纳前把关 | ① 投机执行：低风险任务先做后交付，候选结果进画布待选；② 通用 Thread 订阅（webhook/Issue/PR 主题直通 Worker）；③ Eval gate：accept 前跑准入评分（off/observe/auto 三档），失败阻断或降级为建议；④ 事件回放/评测准入门/LLM Watchdog 判断跑偏；⑤ 记忆注入与自动 spill 摘要接线 | ① 投机任务有预算上限与取消；② 订阅直通不绕过权限；③ Eval 失败样本可阻断 accept 或进入人工复核；④ Watchdog 能识别“长时间无进展/重复循环”并给出证据（非只超时）；⑤ 记忆 notes 进入提示词且可回归测试 |
| **阶段 3：多用户/团队 + 外部 Agent + 自进化** | 从单人工作台到协作平台 | ① 真实用户/团队/权限与共享画布（多人光标）；② A2A/外部 Agent 接入（ADR-0009 的显式白名单 + 鉴权适配）作为画布上的外部 Worker；③ 自进化 Skills（从成功任务提炼技能、评测后发布到技能库）；④ 计费/配额与审计产品化 | ① 多用户隔离与共享对象 ACL 通过安全评审；② 外部 Agent 只能经授权接口操作项目对象；③ 技能演进有回归评测与人工确认；④ 计费/限流不再依赖外部网关 |

> 每个阶段都必须是“现网可回滚的增量”：阶段 1 不改现有主链行为，只增加画布入口与并行调度；阶段 2 的投机/Eval gate 可配置关闭；阶段 3 的身份体系与匿名 owner 并存迁移（参考 [`identity-and-isolation.md`](identity-and-isolation.md) §4 草案，未实现）。

---

## 6. 当前缺口清单（按优先级）

| 优先级 | 缺口 | 影响 | 建议 |
|---|---|---|---|
| P0 | 项目记忆 `notes` 未注入提示词 | `remember` 写入后模型看不到；记忆功能名不副实 | 在 Milo triage/chat 快照读 `memory_files` 并传 `memory_notes`；补测试 |
| ~~P0~~ 已合入 | `clarify` 已合入（W9-A `9cc8b56`） | 信息不足时可先澄清；不建 Ticket/Issue、消息 `completed`、Milo 对话轮提问 | 遗留：`triage-20` 未新增 clarify 标答，mock eval 仍 exit 0 |
| P0 | Milo `update_issue` 可写 `done` | 人工验收闸门只在 UI 约定，无代码禁止 | 工具层拒绝 `status=done`（或仅 owner 明确指示才允许）并补测试 |
| P1 | Eval 运行时准入未接 | 准入质量无门禁 | 阶段 2 |
| P1 | Watchdog 无 LLM 判断 | 只能发现超时，发现不了“跑偏/空转” | 阶段 2 引入只读分析事件，不直接改状态 |
| P1 | 无 DB 级 run 准入/多副本验证 | 扩展 worker 副本有限制 | 启用 `lock_run_admission` 或令牌表 |
| P1 | 真实 Composio 浏览器 OAuth 同意往返 / 真实 AIGC / 暂停 HITL 浏览器恢复 | 真实 Composio（W9-C `fc27a49`）已合入：`COMPOSIO_API_KEY`（URL 模板已废弃）+ connect link → 回调校验 ACTIVE → `POST /api/v3.1/tool_router/session`（direct-tools 预设 + connected_accounts）拿 MCP URL → MCPTools + `x-api-key`；真实 API 冒烟通过（auth config 解析 / connect link / Session MCP probe / GMAIL_FETCH_EMAILS 真实调用） | 未验证：浏览器 OAuth 同意往返、真实 AIGC、暂停 HITL 浏览器恢复；真实写工具审批端到端未验证 |
| P2 | 无 Scout 执行链路、无投机执行、无 A2A | 与 DeepSeek Harness 的差距 | 按阶段 2/3 推进 |

---

## 7. 证据与引用

- 代码：`app/worker/inbox_processor.py`（Fast Path/直通/Milo 两轮）、`app/domain/inbox.py`（`finalize_decision`）、`app/domain/tickets.py`、`app/domain/issues.py`、`app/domain/watchdog.py`、`app/worker/always_on.py`、`app/agent_runtime/milo_tools.py`。
- 文档：[提案 §4.3/§4.4](../proposal.md)（Anthropic always-on 五件套与 DeepSeek Harness 原始要点）、[架构 §2.3 主链路](../architecture/README.md)、[运行时视图 §6.1/§6.4/§6.8](../architecture/04-runtime-views.md)、[Eval 报告](../eval-report.md)、[GATE-FINAL](../implementation/gate-final.md)。
- 测试：`tests/test_s1_04*`（Inbox/Milo/Ticket）、`tests/test_w2_01_issue_flow.py`、`tests/test_w2_03_always_on.py`、`tests/test_w6_4_milo_tools.py`、`tests/test_w4`（活动卡/流式）等（以仓库实际文件为准；本文未新增测试）。
