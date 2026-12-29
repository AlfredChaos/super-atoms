# Super Atoms 文档地图

> **这是什么**：Super Atoms 全部文档的入口与阅读路径。先读这一页，再按问题进入对应文档。  
> **项目入口**：[`../README.md`](../README.md)（定位、快速开始、已知限制、路线图）。  
> **更新时间**：2026-12-29（文档可读性整理）。

## 1. 文档结构一览

```mermaid
flowchart TD
  R["README.md<br/>项目是什么 · 怎么跑 · 已知限制"] --> M["docs/README.md<br/>文档地图（本页）"]
  M --> P["proposal.md<br/>产品提案：背景 · 定位 · 范围 · 取舍"]
  M --> A["architecture/<br/>ARC42 + C4 架构基线"]
  M --> C["api/<br/>API 契约：端点 · 字段 · 错误 · SSE"]
  M --> D["adr/<br/>ADR-0001…0020：为什么这样选"]
  M --> E["engineering/<br/>工程深潜：状态机 · 幂等 · 上下文 · 质量"]
  M --> I["implementation/<br/>计划 · 切片 · 门禁 · 部署 · 证据"]
  M --> X["交付材料<br/>retrospective · eval-report · demo-script · video-proposal · submission-checklist"]
```

## 2. 按问题找文档

| 我想知道…… | 读这里 |
|---|---|
| 这个项目解决什么问题、做到什么程度、边界在哪 | [`proposal.md`](proposal.md) · [`retrospective.md`](retrospective.md) |
| 系统怎么拆的、模块边界、运行时流程、数据模型 | [`architecture/README.md`](architecture/README.md) |
| 某个接口的路径、字段、错误码、上报机制 | [`api/README.md`](api/README.md) |
| 为什么这样选（Python 单服务 / 不引 CompanyOS / 短子域 …） | [`adr/README.md`](adr/README.md) |
| 状态机、幂等、上下文与记忆、限流、质量与性能 | [`engineering/README.md`](engineering/README.md) |
| 计划、切片、spike、门禁、部署与历史记录 | [`implementation/README.md`](implementation/README.md) |
| 部署与回滚（运行手册 / 部署日志） | [`implementation/deploy.md`](implementation/deploy.md) · [`implementation/deploy-log.md`](implementation/deploy-log.md) |
| W10 质量审计报告索引（代码评审 / 形式化 / pstack / 性能 / UX / 文档漂移） | [`quality/2026-12-29/README.md`](quality/2026-12-29/README.md) |
| Eval 结果、演示脚本、视频方案、提交清单 | [`eval-report.md`](eval-report.md) · [`demo-script.md`](demo-script.md) · [`video-proposal.md`](video-proposal.md) · [`submission-checklist.md`](submission-checklist.md) |

## 3. 每份文档的职责边界

| 主题 | 唯一事实来源 | 其他文档应该 | 不应该 |
|---|---|---|---|
| 产品定位 / 范围 / 取舍 | [`proposal.md`](proposal.md) | 摘要 + 链接 | 复制架构图或数据表 |
| 架构、模块、数据表、运行时 | [`architecture/`](architecture/README.md) | 引用章节号 | 在别处重画同一张表 |
| 接口契约 | [`api/`](api/README.md) | 链接到端点 | 手写第二份端点清单 |
| 架构决策与理由 | [`adr/`](adr/README.md) | 引用 ADR 编号 | 重述整段决策 |
| 工程机制细节（状态机 / 幂等 / 吞吐） | [`engineering/`](engineering/README.md) | 引用现象与结论 | 抄录完整状态表 |
| 实施历史、门禁结论、部署记录 | [`implementation/`](implementation/README.md) | 链接到证据路径 | 把历史流水混进运行手册 |

## 4. 阅读路径

| 读者 | 推荐顺序 | 约需时间 |
|---|---|---|
| 面试官 / 快速评审 | [根 README](../README.md) → [proposal §0–3](proposal.md#0-tldr) → [architecture 系统速览](architecture/README.md#2-系统速览) → [ADR 索引](adr/README.md) → [retrospective §0–2](retrospective.md#0-结论先行) | 15–20 分钟 |
| 后端工程师入门 | [architecture 03 构建块](architecture/03-building-blocks.md) → [03-data-model](architecture/03-data-model.md) → [04 运行时视图](architecture/04-runtime-views.md) → [api/README](api/README.md) → [engineering/lifecycle-state-machines](engineering/lifecycle-state-machines.md) | 60 分钟 |
| 前端工程师入门 | [architecture 03 §5.2.3 前端模块](architecture/03-building-blocks.md) → [proposal §3.3 信息架构](proposal.md) → [api/10 SSE](api/10-events-sse.md) → [engineering/world-canvas-and-aigc](engineering/world-canvas-and-aigc.md) | 45 分钟 |
| SRE / 上线负责人 | [implementation/deploy.md](implementation/deploy.md) → [architecture 05 部署与横切](architecture/05-deployment-crosscutting.md) → [engineering/limits](engineering/limits.md) → [engineering/observability](engineering/observability.md) | 45 分钟 |
| Reviewer / QA | [architecture 06 决策与质量](architecture/06-decisions-quality.md) → [engineering/quality](engineering/quality.md) → [implementation/gate-final.md](implementation/gate-final.md) → [retrospective §5](retrospective.md) | 40 分钟 |

## 5. 文档状态与维护约定

| 类型 | 位于 | 含义 | 修改策略 |
|---|---|---|---|
| **活文档** | `proposal.md`、`architecture/`、`api/`、`engineering/`、`README.md` | 描述当前设计或当前实现 | 设计/实现变更时同步更新；以代码为准 |
| **决策记录** | `adr/` | 当时的决策与理由 | 不改写历史；推翻时新写 ADR 并标 `Supersedes` |
| **记录** | `implementation/plan.md`、`issues.md`、`spike-report.md`、`gate-*.md`、`deploy-log.md`、`retrospective.md` | 历史事实 | 只追加，不重写 |
| **证据** | `implementation/evidence/`、`implementation/spikes/` | 命令输出、截图、测试结果 | 原样保留 |

**写作约定**：

- **图/表优先**：能用一张图或一张表说清的，不写长段落；每张图配一句“读图”。
- **一处事实，多处链接**：同一个事实只在一个权威文档里详细写，其他位置引用链接。
- **现状与计划分开**：已实现、部分实现、未实现必须写清楚；未验证内容标 `[未验证]`。
- **不要重复版本历史**：修订过程留在 git 与门禁记录里，正文只写当前结论。
