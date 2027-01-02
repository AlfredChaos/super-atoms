# 工程文档索引

> 面向实现细节的深潜文档（**以代码为准**）；架构视图见 [`../architecture/`](../architecture/README.md)，接口契约见 [`../api/`](../api/README.md)。

## 1. 按主题

| 主题 | 文档 | 回答什么问题 |
|---|---|---|
| 状态机与人工闸门 | [`lifecycle-state-machines.md`](lifecycle-state-machines.md) | 一个事件从入队到版本/发布经历哪些状态？哪里需要人？ |
| 上下文与记忆 | [`context-and-memory.md`](context-and-memory.md) | 每个 Agent 看到什么？记忆分几层、哪些已实现？ |
| 幂等与一致性 | [`idempotency.md`](idempotency.md) | 重复请求/重试/并发下如何不重复建对象？锁与唯一约束在哪里？ |
| 提示词 · Skills · 连接器 | [`prompting-skills-connectors.md`](prompting-skills-connectors.md) | 提示词如何分层？技能如何安装/加载？连接器授权与审批怎么做？ |
| World Canvas 与 AIGC | [`world-canvas-and-aigc.md`](world-canvas-and-aigc.md) | 画布现状、联动深度、AIGC 工作台路线与验收 |
| Super-agent 架构对照 | [`super-agent-architecture.md`](super-agent-architecture.md) | 与 DeepSeek Harness 的五模块 / 14 领域对象逐项对照；差异与演进 |
| 限流与预算 | [`limits.md`](limits.md) | 哪些限流/预算已实现？阈值、算法、失败模式、多副本路径 |
| 能力档位与资源生命周期 | [`capability-lifecycle.md`](capability-lifecycle.md) | L0–L4 各档运行时生命周期、配额、构建清理、版本/资产/预览 GC 与落地顺序（设计，对应 ADR-0021） |
| PWA 安装与离线壳 | [`pwa.md`](pwa.md) | L2 PWA 如何安装到主屏、离线壳与缓存头/更新策略、限制、故障排查与下线 |
| 身份与隔离 | [`identity-and-isolation.md`](identity-and-isolation.md) | 匿名 owner、跨 owner 404、`DEMO_SHARED_OWNER` 与未来鉴权 |
| 可观测性 | [`observability.md`](observability.md) | SLI/SLO、指标、日志脱敏、告警与落地路线 |
| 质量与形式化 | [`quality.md`](quality.md) · [`../../formal/README.md`](../../formal/README.md) | 静态分析、边界测试、TLA+ 三个模型、缺口与未做 |
| 性能 | [`performance.md`](performance.md) | 基线数据、瓶颈定位、优化前后对比、未优化项 |
| 文档一致性（记录） | [`docs-audit.md`](docs-audit.md) | 文档与实现核对的方法、修复项与遗留 |

## 2. 阅读路径

- **后端 / 平台新人**：`lifecycle-state-machines` → `idempotency` → `context-and-memory` → `limits` → `capability-lifecycle` → `identity-and-isolation`
- **做能力扩展 / 对接外部**：`prompting-skills-connectors` → `world-canvas-and-aigc` → `super-agent-architecture`
- **Reviewer / QA**：`quality` → `performance` → `limits` → `docs-audit`
- **运维**：`limits` → `capability-lifecycle` → `observability` → `identity-and-isolation`（配合 [`../implementation/deploy.md`](../implementation/deploy.md)）

## 3. 相关文档

- [部署手册](../implementation/deploy.md) · [部署日志](../implementation/deploy-log.md)
- [API 契约：错误码 / 枚举 / 限制](../api/12-errors-enums-schemas.md) · [API 契约：会话与健康检查](../api/01-auth-session.md)
- [复盘](../retrospective.md) · [演示视频提案](../video-proposal.md)
