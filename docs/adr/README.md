# 架构决策记录（ADR）

每份 ADR 记录一个已定的架构判断：背景、决定、后果。新的重大取舍在此之前先写 ADR；若推翻旧判断，新 ADR 的 Status 标注 `Supersedes ADR-XXXX`，旧文件状态改为 `Superseded by ADR-XXXX`。完整背景与方案见 [`../proposal.md`](../proposal.md)。

| ADR | 标题 | 状态 |
|---|---|---|
| [ADR-0001](0001-python-single-service.md) | 后端采用 Python 单服务 | Accepted — 2026-12-27 |
| [ADR-0002](0002-agno-adoption-boundary.md) | Agno 采用 SDK + AgentOS 机制，不引入 CompanyOS / Super Agent | Accepted — 2026-12-27 |
| [ADR-0003](0003-multifile-builder-pipeline.md) | Builder 交付多文件工程 + 沙箱构建 + 页面验证 | Accepted — 2026-12-27 |
| [ADR-0004](0004-publish-url-subdomains.md) | 已发布应用使用单级短子域，不使用主域 path | Accepted — 2026-12-27 |
| [ADR-0005](0005-open-source-stack.md) | 开源栈与复用边界（前端 / 后端 / 沙箱） | Accepted — 2026-12-27；MinIO 行由 ADR-0007 修订 |
| [ADR-0006](0006-provider-registry.md) | 模型供应商走 Agno 原生适配 + Provider Registry，不引入 Pi | Accepted — 2026-12-28 |
| [ADR-0007](0007-world-canvas-assets.md) | World Canvas 保留为唯一画布；资产节点并入；文件与画布同级，聊天独立窗口；画布分组/视口与派生边补齐 | Accepted — 2026-12-28；存储实现由 ADR-0010 修订 |
| [ADR-0008](0008-connector-grants.md) | 连接器归 owner 账号，按 Agent 授权；Scout 保留为调研 Bot（移除 Connector Bot 身份） | Accepted — 2026-12-28 |
| [ADR-0009](0009-a2a-boundary.md) | 内部 Agent 通信走领域事件，不经过 A2A；Agno A2A 仅作跨边界可选接口 | Accepted — 2026-12-28 |
| [ADR-0010](0010-p0-asset-storage.md) | P0 资产存储本地优先（本地目录/共享 PVC），对象存储延后 P1 | Accepted — 2026-12-28；修订 ADR-0007 存储实现 |
| [ADR-0011](0011-project-issues.md) | 项目与 Issues 用自建领域模型；**Issue 是项目工作项，Ticket 保留为任意触发事件的执行订单**；复用 dnd-kit + dagre + @xyflow/react，不引完整 tracker | Accepted — 2026-12-28 |
| [ADR-0012](0012-skills-marketplace.md) | 技能市场只存 GitHub 链接；安装时快照技能目录入 DB；Agno Skills + LocalSkills 负责渐进加载 | Accepted — 2026-12-28 |
| [ADR-0013](0013-preview-files-open-source.md) | 预览用 iframe + 纯 CSS 手机框；文件用 CodeMirror 6 只读 + merge diff，不引 Monaco | Accepted — 2026-12-28 |
| [ADR-0014](0014-conversation-queue-stop-attachments.md) | 会话消息队列、停止与附件语义；保留停止前的 draft 工作；附件复用资产管线 | Accepted — 2026-12-28 |
| [ADR-0015](0015-version-preview-publish.md) | 版本谱系/逻辑分支/恢复；Preview 与 Share 是预览链接，Publish 是稳定短域；版本指针与会话/项目 head | Accepted — 2026-12-28 |
| [ADR-0016](0016-anonymous-owner-bootstrap.md) | 首访匿名 owner 初始化 + 系统默认 Provider；无自动种子项目；DEMO_TOOLS_ENABLED 仅开发开关 | Accepted — 2026-12-28 |
| [ADR-0017](0017-demo-shared-owner-mode.md) | 演示共享身份模式（`DEMO_SHARED_OWNER`）：默认保持每设备匿名隔离，开启时所有访客共享一个演示 owner | Accepted — 2026-12-28 |
| [ADR-0018](0018-milo-clarify-and-acceptance.md) | Milo 先澄清后开工（triage `clarify`；不接单不建 Issue/Ticket）+ Issue 状态机与人工验收闸门（`in_review → done` 仅 owner；Milo 不得写 done） | Accepted — 2026-12-29；`clarify` 已合入（`9cc8b56`） |
| [ADR-0019](0019-super-agent-framework.md) | Super-agent 框架落地边界与演进（Router/Worker、事件驱动、Watchdog、与 DeepSeek Harness 的取舍；3 阶段路线） | Accepted — 2026-12-29 |
| [ADR-0020](0020-canvas-aigc-control-plane.md) | World Canvas 作为 AIGC 工作台控制面（P0 展示/素材现状；P1 联动/P2 AI 原生路线与验收） | Accepted — 2026-12-29（方向；P1/P2 未实现） |
| [ADR-0021](0021-capability-profiles.md) | 能力档位 L0–L4 与 profile 契约（同一 profile 驱动 Nova/Pip/沙箱/验收；入口先能力路由）；配额与生命周期见 [`../engineering/capability-lifecycle.md`](../engineering/capability-lifecycle.md) | Accepted — 2027-01-01（方向；已实现 L0 纯静态 `l0-static`、L1 React `l1-react-vite-ts`、L1 Vue 3 `l1-vue-vite-ts`、L2 PWA `l2-pwa` 与入口能力路由 CAP-2；L3/L4 未实现） |

> **实现核对（2026-12-28 W7-DOCS）**：既有 16 份 ADR 已与当前实现核对；决策已变更/实现有差异的 ADR 在文末追加了「实现状态补充（2026-12-28 W7 核对）」，不改写原始决策历史。核对记录见 [`../engineering/docs-audit.md`](../engineering/docs-audit.md)。ADR-0017 为本轮新增。
>
> **W9-D #93（2026-12-29）**：新增 ADR-0018（Milo 澄清 + 人机验收）、ADR-0019（Super-agent 落地边界与演进）、ADR-0020（World Canvas 作为 AIGC 工作台控制面）；三篇文末均有「实现状态补充（2026-12-29 W9-D 核对）」说明已落地与未落地部分。
