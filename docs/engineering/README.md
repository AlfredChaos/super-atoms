# 工程文档索引

| 文档 | 内容 |
|---|---|
| [limits.md](limits.md) | 限流与限额设计：HTTP/消息/Webhook/SSE/Agent run 并发、owner 与全站每日 token 预算、算法选择、配置项、错误码、失败模式与多副本路径 |
| [observability.md](observability.md) | 可观测性设计：SLI/SLO、指标清单（已实现/设计）、JSON 日志与脱敏、request_id/trace 传播、告警阈值与 runbook 摘要 |

相关文档：

- [部署手册](../implementation/deploy.md)
- [API 契约：错误码/枚举/限制](../api/12-errors-enums-schemas.md)
- [API 契约：会话与健康检查](../api/01-auth-session.md)
