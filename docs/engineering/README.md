# 工程文档索引

| 文档 | 内容 |
|---|---|
| [limits.md](limits.md) | 限流与限额设计：HTTP/消息/Webhook/SSE/Agent run 并发、owner 与全站每日 token 预算、算法选择、配置项、错误码、失败模式与多副本路径 |
| [observability.md](observability.md) | 可观测性设计：SLI/SLO、指标清单（已实现/设计）、JSON 日志与脱敏、request_id/trace 传播、告警阈值与 runbook 摘要 |
| [identity-and-isolation.md](identity-and-isolation.md) | 身份、隔离与演示共享身份模式（`DEMO_SHARED_OWNER`）：匿名 owner、跨 owner 404、演示模式边界与未来鉴权设计 |
| [docs-audit.md](docs-audit.md) | 文档一致性核对（W7-DOCS #72）：API/架构/ADR/实现文档与代码对照结果与修复清单 |
| [quality.md](quality.md) | 质量工程与形式化验证报告：静态分析（ruff/bandit/mypy/pyright）、TLA+ 结论摘要、W7 新增边界/并发测试清单、已发现缺口与未做事项 |
| [TLA+ 规格与运行说明](../../formal/README.md) | `ConversationQueue`、`HitlResume`、`PublishPointer` 三个可运行 TLC 模型 |
| [context-and-memory.md](context-and-memory.md) | 上下文组装与截断、提示词注入边界、队列/thread_key、记忆分层（项目四文件 / 会话记录 / 草稿产物 / 隔离）、与 DeepSeek Harness Inline & Spill 的对照（W9-D #93） |
| [lifecycle-state-machines.md](lifecycle-state-machines.md) | 会话/消息、Inbox/Decision、Ticket/Assignment、Issue、Version/Build、Request/Card、Agent/HITL、Always-on 调度与 Watchdog 的状态机与人工闸门（W9-D #93） |
| [idempotency.md](idempotency.md) | Idempotency-Key 服务、入口覆盖、Inbox/Webhook/定时去重、build/request/canvas 幂等、并发锁/唯一约束/乐观锁、失败语义与已知缺口（W9-D #93） |
| [prompting-skills-connectors.md](prompting-skills-connectors.md) | 提示词分层与可配置面、Skills 内置/市场/渐进式加载与脚本禁用、连接器 owner 账号 + 每 Agent grant、审批审计、mock 与 Composio 设计目标（W9-D #93） |
| [world-canvas-and-aigc.md](world-canvas-and-aigc.md) | World Canvas 现状（节点/派生边/分组/乐观锁/上传/AIGC mock）、联动深度评估、AIGC 工作台 3 阶段路线与验收（W9-D #93） |
| [super-agent-architecture.md](super-agent-architecture.md) | DeepSeek Harness 五模块与领域对象逐项对照、差异与未做、AIGC 控制面论点、3 阶段演进与缺口清单（W9-D #93） |
| [复盘](../retrospective.md) / [演示视频提案](../video-proposal.md) | 笔试要求核对、五维自评、时间线复盘、再给 8 小时的优先级、风险与待负责人确认项；视频方案/分镜/录制清单 |

相关文档：

- [部署手册](../implementation/deploy.md)
- [API 契约：错误码/枚举/限制](../api/12-errors-enums-schemas.md)
- [API 契约：会话与健康检查](../api/01-auth-session.md)
