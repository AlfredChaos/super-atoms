# Super Atoms 架构文档

> **版本**：v1.6 · 2026-12-29（W9-D #93：补设计深潜索引与 ADR-0018–0020 引用；架构章节未改，实现补充以深潜文档与 ADR 文末为准）  
> **方法**：ARC42（章节结构）+ C4 Model（L1 系统上下文 / L2 容器 / L3 组件）  
> **基线**：[`docs/proposal.md`](../proposal.md) v0.5、[`docs/adr/`](../adr/) ADR-0001–0020（全部 Accepted）、[`docs/api/`](../api/README.md) API 契约  
> **状态**：架构基线与当前实现已核对（2026-12-28 W7-DOCS）；未验证/仍为计划的内容逐处标注。**2026-12-28 已补齐原型复核中列出的 10 类缺口（附录 A.7），实现后差异见附录 A.8。**

## 1. 文档地图

### 1.1 章节索引

| 文件 | ARC42 章节 | 主要内容 | 关键图 |
|---|---|---|---|
| [`01-introduction-constraints.md`](01-introduction-constraints.md) | §1 引言与目标、§2 约束 | 目标、质量目标、利益相关者、时间/技术/业务约束 | 质量目标表、约束→架构响应表 |
| [`02-context-strategy.md`](02-context-strategy.md) | §3 上下文与范围、§4 解决方案策略 | 系统边界、外部接口、范围、架构风格与技术选型 | C4 L1 SVG、主链路 Mermaid |
| [`03-building-blocks.md`](03-building-blocks.md) | §5 构建块视图 | C4 L2 容器、C4 L3 组件、数据模型、状态模型、依赖规则 | C4 L2 SVG、模块 Mermaid、ER、状态图 |
| [`04-runtime-views.md`](04-runtime-views.md) | §6 运行时视图 | 生成主链路、HITL 暂停恢复、定时/Webhook、连接器、发布、Eval、资产/AIGC、故障恢复 | 8 张 Mermaid 时序/流程图 |
| [`05-deployment-crosscutting.md`](05-deployment-crosscutting.md) | §7 部署视图、§8 横切概念 | K8s 拓扑、域名/证书、CI/CD、多租户隔离、安全、可观测性、一致性、性能、许可 | 部署 SVG、信任边界 Mermaid、CI/CD Mermaid |
| [`06-decisions-quality.md`](06-decisions-quality.md) | §9 架构决策、§10 质量要求 | ADR 索引、被否决方案、质量树、质量场景与指标 | 质量树 Mermaid、质量场景表 |
| [`07-risks-glossary.md`](07-risks-glossary.md) | §11 风险与技术债、§12 术语表 | 风险登记、技术债与待验证项、演进路线、术语 | 风险矩阵、演进路线表、术语表 |
| [`08-prototype-v03-review.md`](08-prototype-v03-review.md) | 附录 A：原型 v03/v04 对齐复核与缺口关闭 | 原型新增面、Issues、Skills、预览手机框、CodeMirror、对象存储 P1、10 类缺口关闭清单、实现后补充（A.8） | 复核表、Issues ER、Skills 流程、G1–G10 清单 |
| [`../api/README.md`](../api/README.md) | API 契约（独立文档集） | 认证/bootstrap、项目/Issue、会话/队列/附件、Agent/技能/Provider、版本/预览/发布、画布/资产、定时/连接器/Eval、公开应用/atomsdb、SSE/错误/内部沙箱 | API 索引、端点矩阵、Schema/错误/SSE |
| [`../engineering/`](../engineering/README.md) | 设计深潜（W9-D #93，与本章交叉引用而非重复） | [上下文与记忆](../engineering/context-and-memory.md)、[生命周期状态机](../engineering/lifecycle-state-machines.md)、[幂等与一致性](../engineering/idempotency.md)、[提示词/Skills/连接器](../engineering/prompting-skills-connectors.md)、[World Canvas 与 AIGC](../engineering/world-canvas-and-aigc.md)、[Super-agent 架构](../engineering/super-agent-architecture.md) | 状态机/对照表/路线表 |

### 1.2 阅读路径

| 读者 | 推荐顺序 | 先掌握什么 |
|---|---|---|
| 架构评审 / 面试官 | §1 → §3.1 C4 L1 → §5.1 C4 L2 → §6.1–6.3 → §9 | 为什么这样拆、主链路怎么跑 |
| 后端实现者 | §3 → §4 → §5.2 → §5.4 → §6 → §8 | 模块边界、表、接口、幂等与状态机 |
| 前端实现者 | §4 → §5.2.3 → §5.5 → §6.2–6.3 → §7.3 | 三栏工作区、卡片协议、SSE、子域 |
| SRE / 上线负责人 | §2 → §5.1 → §7 → §8.6 → §11 | 部署拓扑、域名、密钥、对象存储、风险与回落 |
| Reviewer | §6.3（HITL）→ §6.5（连接器 grants）→ §6.11（队列/停止）→ §6.13（首访/Provider）→ §8.2（安全）→ §8.4（一致性）→ §10 | 暂停恢复、权限边界、越权与失败路径、首访可用性 |
| API 实现者 | [`../api/README.md`](../api/README.md) → §5.4 → §6 → §8.4 | 端点/字段/错误/幂等/事件 seq；与 FastAPI OpenAPI 对齐 |

### 1.3 图表与静态资产

静态 SVG 位于 [`assets/`](assets/)，均随仓库版本化；时间/序列图使用 Markdown 内嵌 Mermaid，便于评审时直接改。

| 资产 | 内容 | 使用位置 |
|---|---|---|
| [`assets/c4-l1-system-context.svg`](assets/c4-l1-system-context.svg) | 系统上下文：Owner / 访客 / LLM / Composio | 本文、§3.1 |
| [`assets/c4-l2-container.svg`](assets/c4-l2-container.svg) | 容器视图：Browser SPA / FastAPI Web / Worker / PostgreSQL / builder-sandbox / 资产存储（P0 本地，P1 对象存储） | §2.1、§5.1；见附录 A.5 / ADR-0010（SVG 为基线拓扑；新增 `project_events`、`canvas_groups` 等表以 §5.4 为准） |
| [`assets/deployment-kubernetes.svg`](assets/deployment-kubernetes.svg) | 部署视图：Ingress + 单级子域 + K8s Deployment + 外部依赖 | §7.1 |

## 2. 系统速览

### 2.1 C4 Level 2 容器总览

![Super Atoms C4 Level 2 容器视图](assets/c4-l2-container.svg)

*读图：浏览器 SPA 只通过 HTTPS/SSE 访问 FastAPI Web；Web 写数据库并入队任务；Worker 执行 Agent、工具与资产任务；Worker 通过内部 HTTP 调用无数据库权限的 builder-sandbox；PostgreSQL 同时存领域表、Agno 运行表和 Procrastinate 队列；媒体文件 P0 进本地目录/共享 PVC，P1 进对象存储（ADR-0010）。*

### 2.2 六个容器与职责边界

| 容器 / 运行单元 | 技术 | 负责 | 明确不负责 |
|---|---|---|---|
| Browser SPA | React 19 + Vite + TypeScript + Tailwind + shadcn/ui + AI Elements + @xyflow/react + open-bot-avatar + CodeMirror 6 + dnd-kit/dagre + TanStack Query/Zustand/Zod | 左导航（首页/项目/定时/智能体/技能 + 设置页）、聊天会话（多会话 tab）、项目详情/Issues、项目工作区（概要/预览/画布/文件）、World Canvas（含资产节点）、卡片、设置页（控制台/Eval/连接器）、SSE 展示 | 不直接访问数据库或模型；不执行用户代码；不做时间线 tab |
| FastAPI Web 容器 | Python + FastAPI + sse-starlette | REST API、SSE、Host 路由、匿名 owner Cookie（bootstrap）、写领域表、入队任务、资产元数据与签名访问 | 不执行长时 Agent run / 构建 / 页面验证 |
| Worker 容器 | 同镜像进程 + Procrastinate + Agno（SDK 执行层） | Inbox（含 Milo 结构化决策与流式对话轮）、Nova/Pip/Scout run、HITL 暂停/恢复、按 Agent grants 构造 MCPTools、构建编排、AIGC/资产 job、Eval、自动命名、Outbox、Watchdog/定时扫描/Look around | 不对外提供业务 HTTP；不执行 `npm`（交给沙箱） |
| builder-sandbox | Node + Vite 模板 + Chromium/Playwright；**stateless HTTP** | 离线构建、无头浏览器页面验证、返回 dist 与报告 | 不连接数据库、不持密钥、不访问业务 API、不出外网 |
| PostgreSQL | PostgreSQL + SQLAlchemy/Alembic；Agno 自有 `agno_*` 表 | 领域真相（含 `assets` 元数据/`canvas_items`/`provider_configs`/`agent_tool_grants`；v0.5 增补 issues/skills 表）、Agno 执行真相、Procrastinate 队列、`app_state` | 不存媒体二进制（P0 本地/PVC、P1 对象存储）；技能文本快照例外；不存构建临时文件（dist 存 `artifacts`） |
| 资产存储 | P0 本地目录/共享 PVC；P1 S3-compatible（MinIO/平台 bucket） | 图片/视频等媒体资产与缩略图/首帧；按项目前缀隔离 | P0 跨 Pod 必须共享卷或单副本；P1 不暴露公网桶；不直接给匿名访客；不存业务元数据（ADR-0010） |

### 2.3 一次完整交付的主干流程

```mermaid
flowchart LR
  U["Owner / 事件源"] --> W["FastAPI Web"]
  W --> I[("Inbox / 领域表")]
  I --> F{"Fast Path<br/>去重 / 来源 / 暂停"}
  F -->|已有活跃 Ticket| T
  F -->|需要评估| M["Milo: Agent run"]
  M -->|accept / needs_approval| T["Ticket"]
  T --> N["Nova: 文件工具写草稿<br/>可引用 assets"]
  N --> B["builder-sandbox<br/>构建 + 页面验证"]
  B --> P["Pip: 硬规则 + 清单"]
  P -->|失败≤2轮| N
  P -->|通过| V["Version / Artifact<br/>version_assets"]
  V --> H["Host 路由<br/>预览 / 发布子域"]
  H --> U
  P -. 需要确认 .-> C["Card / Request<br/>HITL"]
  C --> W
  ASSET["上传 / AIGC / asset_jobs"] --> OBJ[("本地/PVC 资产存储（P0）<br/>对象存储（P1）")]
  OBJ --> N
  ASSET --> CANVAS["World Canvas<br/>资产节点"]
  CANVAS --> U
```

*读图：所有输入先到 Inbox；Fast Path 不做 LLM 调用；Milo 只决定是否接；Nova/Pip 是 Worker 里的 Agno run；构建/验证在无 DB 的 stateless 沙箱；P0 媒体资产存本地/PVC（P1 对象存储）并可在 World Canvas 上作为节点展示；World 状态回到浏览器由 SSE 驱动。*

### 2.4 文档维护规则

- **架构优先于提案**：本目录是架构基线；产品需求变化先改 [`docs/proposal.md`](../proposal.md)，架构变更先写 ADR，再改本目录对应章节。
- **T0 前口径**：章节中的“T0 验证”表示尚未实测，不得在实现说明/演示中写成已完成；环境细节（K8s namespace、IngressClass、密钥名、P0 共享卷/P1 对象存储）以 T0 实测为准。
- **API 契约同步**：所有对外 REST/SSE/公开应用接口以 [`docs/api/`](../api/README.md) 为准（已按 2026-12-28 W7-DOCS 与实现核对）；OpenAPI 由 FastAPI 生成（`app.main:app`）；文档中的路径示例统一使用 `/api` 前缀。差异与待确认项记录在 [`../engineering/docs-audit.md`](../engineering/docs-audit.md)。
- **图与表优先**：新增设计先补图/表；正文只写图表达不了的取舍、风险与例外。
