# ADR-0002: Agno 采用 SDK + AgentOS 机制，不引入 CompanyOS / Super Agent

## Status

Accepted — 2026-12-27

## Context

Agent loop 是本项目的核心能力（目标 150 分），必须真实具备：

- 工具调用：MCP、function calling、Skills（Anthropic Agent Skills 规范）；
- 安全护栏：hooks、guardrails，以及业务策略（observe/auto、审批、白名单）；
- HITL：工具需要确认/输入时暂停 run，用户回答后恢复同一个 run；
- 可观测性：sessions/runs/traces、token 与延迟记账；
- 多租户共享运行池：Agent 是定义，事件到达才实例化 run，用命名空间隔离不同用户的数据。

对 Agno v3.3.6（2026-12-27，GitHub main）的评估：

- **SDK**：Agent / Team / Workflow、tools / MCPTools、Skills（含 LocalSkills）、hooks / guardrails、`output_schema`、HITL（`requires_confirmation` / `requires_user_input` / `approval` + `continue_run`）、sessions/runs 存储、Evaluation 套件。
- **AgentOS**：FastAPI 运行时（run/session API、SSE、approvals 生命周期、tracing、durable queue、MCP server、user isolation、Control Plane 调试台）。
- **CompanyOS**：Goal → Source（`git/github/markdown/website/slack`）→ Routine（`scan-sources/report-finding/propose-task`、auto_accept）→ Project → Task（固定 6 状态：backlog/ready/in_progress/in_review/done/cancelled），带 attempts、needs_input、failure recovery、archive/replication。2026-12-27 读取 `agno` main：`agno/company/` 及其路由、DB、tools 约 48 个核心文件、约 2.7 万行（按字节估算，仅作量级），另有 68 个 company 相关测试文件；3.2→3.3 仍在改字段与迁移。
- **Super Agent（OSManager）**：AgentOS 平台的运维型 Agent（检查组件、Platform Builder 建 Agent、管理 CompanyOS 任务、主动汇报），不是产品里的 Milo。

取舍分析：

1. 自研薄 loop 能覆盖快乐路径，但暂停/恢复跨重启、多工具轮次、hook 阻断、流式事件分型、MCP 会话生命周期等边界需要大量验证；AI coding 放大产出但不放大验证。
2. CompanyOS 的任务模型与我们的产品领域（Inbox → Milo 决策 → Ticket → Cards/Requests → Version/Artifacts → Eval）只部分重叠：缺 chat / webhook / schedule tick / Composio 输入源；Task 无卡片、版本、构建产物、Eval 决策；身份依赖 AgentOS 用户目录/服务账号（我们用匿名 owner token）。二开要改 schema、路由、鉴权并维护两套任务状态，且仍要自己写卡片、版本、Eval、atomsdb。
3. AgentOS 的运行时机制（持久化、SSE、approvals、tracing、eval runner）价值明确，且官方支持与自定义 FastAPI 路由共存。

## Decision

- **采用** Agno **SDK 执行层 + AgentOS 运行时机制**（任务调度与普通后台队列不交给 Agno：普通任务由 Procrastinate 承担，用户 Routine 由我方 `schedules` + croniter 驱动；见 ADR-0005）：
  - Agent/Team/Workflow、tools/MCPTools、Skills、hooks/guardrails、structured output；
  - HITL：requirements 持久化、`continue_run`、审批/提问与 `requests`/`cards` 映射；
  - sessions/runs/traces 持久化、eval runner、可选 AgentOS 路由与调试控制台。
- **不采用** CompanyOS（不使用其 Goal/Source/Routine/Task 作为产品领域，不启用其 scheduler 替代我们的 Inbox/worker）。
- **不采用** Super Agent 作为产品层；可作后续可选彩蛋，不作为依赖。
- **自建领域真相**（产品契约）：`projects`、`agent_definitions`（系统模板 + 项目级 Agent + 用户自定义定义/ACL/版本）、`provider_configs`（模型供应商注册表，见 ADR-0006）、`inbox/decisions`、`tickets/assignments`、`cards/requests`、`versions/builds/artifacts/publish`、`assets/asset_jobs/canvas_items`（见 ADR-0007）、`connector_accounts/agent_tool_grants`（见 ADR-0008）、`policies`、memory 四文件、`schedules/outbox`、`conversations/messages`、Eval 2.0、`atomsdb`、画布/名册/头像。
- 对接方式：`agent_definitions` 定义 → 共享运行池按 `(agent_id, revision, model_config)` 实例化 Agno Agent；每次工单 attempt 是一次 Agno run，`assignments`/`requests`/`tool_calls`/`llm_calls` 保存 `run_id` / `session_id` / `requirement_id`。
- 隔离：按 `(user_id, project_id, agent_id, session_id)` 构建上下文；禁用 `namespace="global"` 等共享记忆命名空间；工具白名单、MCP headers、预算/并发按 run 或租户生效；必须有跨租户越权测试。
- 版本与配置：pin `agno>=3.3.6,<3.4`，设置 `AGNO_TELEMETRY=false`，所有框架调用收口在 `app/agent_runtime/`。
- 用户自定义 Agent 最小形态（创建/克隆 + instructions/模型/工具白名单/触发 + owner 隔离）**放 P1**（负责人 2026-12-27 决定，本轮不阻塞主线）；系统模板为 **Milo/Nova/Pip/Scout**（Scout 保留为调研 Bot，不拥有连接器特权，见 ADR-0008）。

**T0 spike（必须先过）**：① `AgentOS(...).get_app()` 与自定义 FastAPI 路由/SSE 共存；② `requires_confirmation` 暂停 → 杀进程 → 新进程 `continue_run` 成功；③ `Skills + LocalSkills` 在 DeepSeek 下目录注入与 `get_skill_instructions` 可用；④ `MCPTools(streamable-http)` 接 mock MCP（真实 Composio 验收阶段补）；⑤ 动态实例化用户自定义 Agent 的路径；⑥ `agno_*` 表迁移与我们的迁移互不干扰。

## Consequences

**更容易**

- 直接获得经实战验证的 agent loop、HITL 暂停/恢复、工具与 MCP 会话管理、Skills 渐进披露、hooks/guardrails、tracing 与 eval runner，避免在 24 小时内自证这些边界。
- 产品领域状态与 UI 契约不被通用任务模型绑死；Milo 的 observe/auto 决策、卡片、版本、发布、Eval 2.0 可围绕领域自由演进。
- 更换/退出成本可控：领域层只通过 `agent_runtime` 接口使用 Agno，未来可回退 SDK-only 或替换执行引擎。

**更难 / 需承担**

- 需要理解并跟踪 Agno 的 session/run/requirement 语义、数据库迁移与框架版本变化；AgentOS 路由与匿名 token 模式可能有冲突。
- HITL 需要维护 `active_requirements ↔ requests/cards` 映射与幂等回答，重启恢复依赖同一数据库与 session_id。
- 共享运行池的多租户隔离要靠纪律与测试保证（命名空间、工具白名单、连接器 session、记忆读写、越权测试）。
- 若 AgentOS 鉴权/路由无法兼容，退回 SDK-only：保留同一模块边界与数据模型，但需要自管 approval 持久化与流式事件（见 6.8 回退）。
- 不使用 CompanyOS 意味着任务调度、routine、任务状态机要自建（规模小于 CompanyOS 的 2.7 万行），这是有意的取舍。

**风险与验证**：T0 spike 决定 AgentOS 是否全量启用；若 HITL 跨进程恢复失败，按 `agent_runtime` 契约退回 SDK-only。参考文献：`docs/proposal.md` 6.8、6.3；Agno 文档 <https://docs.agno.com/>。
