# 工程文档索引

| 文档 | 内容 |
|---|---|
| [limits.md](limits.md) | 限流与限额设计：HTTP/消息/Webhook/SSE/Agent run 并发、owner 与全站每日 token 预算、算法选择、配置项、错误码、失败模式与多副本路径 |
| [observability.md](observability.md) | 可观测性设计：SLI/SLO、指标清单（已实现/设计）、JSON 日志与脱敏、request_id/trace 传播、告警阈值与 runbook 摘要 |
| [identity-and-isolation.md](identity-and-isolation.md) | 身份、隔离与演示共享身份模式（`DEMO_SHARED_OWNER`）：匿名 owner、跨 owner 404、演示模式边界与未来鉴权设计 |
| [docs-audit.md](docs-audit.md) | 文档一致性核对（W7-DOCS #72）：API/架构/ADR/实现文档与代码对照结果与修复清单 |
| [quality.md](quality.md) | 质量工程与形式化验证报告：静态分析（ruff/bandit/mypy/pyright）、TLA+ 结论摘要、W7 新增边界/并发测试清单、已发现缺口与未做事项 |
| [TLA+ 规格与运行说明](../../formal/README.md) | `ConversationQueue`、`HitlResume`、`PublishPointer` 三个可运行 TLC 模型 |

相关文档：

- [部署手册](../implementation/deploy.md)
- [API 契约：错误码/枚举/限制](../api/12-errors-enums-schemas.md)
- [API 契约：会话与健康检查](../api/01-auth-session.md)
