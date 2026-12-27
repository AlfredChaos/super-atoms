# ADR-0001: 后端采用 Python 单服务

## Status

Accepted — 2026-12-27

## Context

Super Atoms 是 24 小时墙钟（48 小时提交窗口内）完成的全栈笔试项目，由 AI coding 并行施工。核心能力包括生成应用、预览/发布、常驻事件运行时、工单/卡片/版本/Eval 2.0 等，Agent 执行层决定引入 Agno（见 ADR-0002）。

- Agno 只有 Python 实现（v3.3.6，Apache-2.0）。
- 本产品的瓶颈在 LLM 延迟与构建/页面验证，不在 HTTP 框架吞吐。
- HITL（暂停 run → 用户回答 → `continue_run`）、卡片状态、版本发布等状态推进必须与领域表保持强一致。
- 负责人主力栈是 Go，但团队为 Python/Agent 方向（DeepWisdom/MetaGPT 为 Python），且设计目标为 150 分而非保守 demo。

可选方案：

1. **Go 控制面 + Python Agno 执行面**（两服务）：吞吐与独立扩缩最好，但 HITL/事件/事务要跨进程（幂等、重试、对账、双写、重启顺序），24 小时内正确性风险最高。
2. **全 Go 自研 Agent loop**：语言统一，但工具循环、MCP、Skills、HITL 持久化、hooks/guardrails、tracing 等全部自建并自证正确。
3. **单一 Python 服务（FastAPI + Agno SDK/AgentOS 机制）**：同一进程内完成领域状态与 Agent 执行的组合；代码内保留可拆模块边界。

## Decision

采用方案 3：

- 单一 Python 服务：FastAPI 提供产品 API/SSE 与静态资源；同代码库的 `app/worker/` 作为独立进程运行（同镜像，`python -m app.worker`），由 **Procrastinate**（Postgres 队列）承载 Inbox、工单 attempt、构建、Eval、Outbox、Watchdog 与周期扫描（ADR-0005）。
- 模块边界固定为 `app/api/`、`app/domain/`、`app/agent_runtime/`、`app/worker/`；`agent_runtime` 只暴露 dispatch/continue/cancel/events 等接口。未来若需拆分服务，只替换传输层。
- 构建/页面验证使用独立的 `builder-sandbox` Deployment（Node + 离线依赖 + Chromium/Playwright），**无数据库权限的 stateless HTTP 内部服务**：worker 提交文件树，沙箱返回 dist 与验证报告，无业务密钥、不访问业务 API（ADR-0005）。
- 存储统一为 PostgreSQL（领域表 + Agno 的 `agno_*` 运行表），预览/发布使用隔离子域（ADR-0004）。
- 不保留 Go 服务，也不做 Go+Python 双服务。
- 引入 Agno 的范围与领域层归属见 ADR-0002；Agent 共享运行池按 `user_id/project_id/agent_id/session_id` 隔离。

## Consequences

**更容易**

- 用户回答审批 → 更新 `requests` → `continue_run` → 回写卡片/版本是一次进程内编排与数据库事务，不需要跨服务分布式状态机。
- Agno SDK/AgentOS 能力（Skills、MCPTools、HITL、tracing、eval runner）原生可用，无 BFF/转发层。
- 单一语言、单一迁移体系、一套 CI 与 OpenAPI 契约，并行施工时接口漂移更少。

**更难 / 需承担**

- 放弃 Go 的吞吐优势与负责人的既有代码资产；对高并发 API 需依赖 FastAPI 异步 + 横向扩展。
- 依赖 Python Agno 的版本演进：需要 pin `agno>=3.3.6,<3.4`、关闭遥测、用 `agent_runtime` 隔离 API。
- web 与 worker 同库部署，任务重复执行靠 Procrastinate 锁 + 任务幂等键/领域唯一约束防止；worker 仍要控制并发与副本数，避免压垮 LLM 或数据库。
- 若后续独立拆分 `agent_runtime`，需补齐跨服务 HITL 与事件一致性机制。

**后续动作**：T0 spike 验证 AgentOS 与自定义 FastAPI 路由共存、HITL 跨重启 `continue_run`、动态 Agent 定义实例化；失败则退回 SDK-only（契约不变）。
