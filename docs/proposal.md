# Super Atoms — 项目提案（Proposal）

> **状态**：v1.0 收敛版（2026-12-29）· **产品与范围基线**。项目已实现并上线（Bangkok K8s；GATE-FINAL 结论 GO 带残余风险；真实 LLM 主链 E2E 通过 1 次）。
> **本文职责**：产品提案——为什么做、做什么、范围与取舍。架构、契约、决策、实施证据以 [文档地图](README.md) 指向的权威文档为准。
> **仓库**：<https://github.com/AlfredChaos/super-atoms>（public） · **笔试副本**：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>

## 0. TL;DR

- **一句话定位**：**Super Atoms — 一个不关机的 Atoms 式应用团队**。你说一句话它做出应用；你不在时，它按计划或外部事件醒来继续干活；每一步可审计、可评测。
- **名字来源**：**Super**-agent 架构（Anthropic always-on 五原语 × DeepSeek Harness 的常驻 Router + 隔离 Worker）× **Atoms** 式「一句话 → 预览 → 发布」体验。
- **五个支柱**：**Build**（生成闭环）· **Alive**（常驻运行时）· **Team**（Bot 名册与动态头像）· **Trust**（Eval 2.0）· **Connect**（owner 账号 + 每 Agent 授权）。
- **产品记忆点**：三栏工作区（左导航 / 中聊天 / 右 `概要·预览·画布·文件`）、**World Canvas**（版本、卡片、Bot、资产节点同图）、服务端驱动的动态卡片。
- **工程记忆点**：Python 单服务（FastAPI + Agno SDK/AgentOS 机制）+ PostgreSQL + Procrastinate + stateless `builder-sandbox` + 单级短子域隔离；领域模型自建（见 [ADR 索引](adr/README.md)）。
- **进度**：核心主链、Always-on、Issues 看板/DAG、World Canvas + 资产、Skills 市场、Eval 2.0、限流/预算、部署与门禁证据均已落地。未验证项见 [`retrospective.md`](retrospective.md) §5 与 [`implementation/gate-final.md`](implementation/gate-final.md)。

---

## 1. 背景与目标

### 1.1 笔试要求（要点）

完整描述以 [飞书副本](https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink) 为准。

| 项 | 要求 |
|---|---|
| 时间窗口 | 48 小时内提交；建议投入 6–8 小时专注开发（本项目实际 24h 墙钟 + AI coding 并行） |
| 交付形态 | 可运行的网页应用：由智能体驱动完成代码/应用生成，并以可视化网页展示生成结果 |
| 功能要求 | 真实交互（非静态页）；数据持久化；完成核心主流程 + 至少一个延展能力；无需注册 |
| 交付物 | ① 线上可测试链接 ② GitHub public 源码 ③ 简明说明文档（思路取舍、完成度、后续扩展优先级） |
| 评分维度 | 完成度、工程思维、用户体验、创新性、可交付性 |
| 工具政策 | 鼓励使用 AI 工具；可选 AI 账单截图加分 |

### 1.2 岗位要求（摘要）

全栈工程师：React/Vue 前端；Go/Python/Java 至少一种后端（微服务/分布式经验）；MySQL/PostgreSQL/Redis 与 API 设计；Docker/K8s/CI-CD 优先；Critical thinking、闭环解决问题；对 AI/LLM/Agent 有兴趣。

<details><summary>完整 JD 原文（节选）</summary>

- **公司**：DeepWisdom，基础智能体（Coding）方向，累计融资 3100 万美元；创始人吴承霖（MetaGPT 作者）。
- **开源**：Foundation Agents 组织，GitHub Star 超 15 万（MetaGPT、OpenManus 等）。
- **日常工作**：核心 vibe coding 产品全栈研发；Web 前端体验与性能；后端架构/性能/扩展/安全；与产品、算法快速迭代。
- 完整原文见[飞书副本](https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink)。

</details>

### 1.3 本项目要回答的问题

| 维度 | 我们的回答 |
|---|---|
| 完成度 | 主链真实可跑：生成 → 构建 → 页面验证 → 预览 → 发布 → 数据持久化 |
| 工程思维 | 用 ADR、ARC42/C4、API 契约与门禁证据讲清“做了什么、砍了什么、为什么” |
| 创新性 | 不做 Atoms 仿品：Always-on 运行时 / Super-agent / Eval 2.0 + World Canvas / 动态卡片 / 动态头像 |
| 用户体验 | 状态可见（Bot 在做什么、等什么、为什么）、关键操作零学习成本 |
| 可交付性 | 公网可用、源码可读、文档可评审、Eval 可复现 |

---

## 2. 命名与定位

**Super Atoms** · 副标题 **Always-on Super-agent App Studio**（中文：不关机的 Atoms 式应用团队）。

- **Super**：Super-agent 架构（常驻 Router + 隔离 Worker + 事件驱动 + 持久化）——落到 Inbox / 决策 / 工单 / 订阅直通 / 卡片。
- **Atoms**：致敬题目语境与「一句话生成应用 → 预览 → 迭代 → 发布」的产品体验，以及页面验证带来的信任机制。
- **独立声明**：个人笔试项目，与 DeepWisdom 及 Atoms 官方无关；不使用其 Logo、品牌图片或代码。文档如实区分 **已实现 / 简化 / 未实现**。

---

## 3. 已确认的关键决策

> 全部 21 篇 ADR 见 [`docs/adr/`](adr/README.md)。下表只列影响面最大的决定；完整决策与退出策略见 [architecture §9](architecture/06-decisions-quality.md)。

| 主题 | 决定 | ADR |
|---|---|---|
| 后端形态 | **Python 单服务**：FastAPI + Agno SDK/AgentOS 机制 + 同代码库 Procrastinate worker | [0001](adr/0001-python-single-service.md) |
| Agno 边界 | 用 SDK 执行层 + AgentOS 运行时机制；**不引 CompanyOS / Super Agent** | [0002](adr/0002-agno-adoption-boundary.md) |
| Builder | 多文件 Vite + React + TS 工程 + stateless 沙箱构建 + Playwright 页面验证 | [0003](adr/0003-multifile-builder-pipeline.md) |
| 发布 URL | 单级短子域 `<slug>.example.com` / `pv-<shortid>.example.com`，不用主域 path | [0004](adr/0004-publish-url-subdomains.md) |
| 模型供应商 | Provider Registry（Agno 原生 + `OpenAILike`），不引 Pi / LiteLLM | [0006](adr/0006-provider-registry.md) |
| 画布与资产 | World Canvas 唯一画布；资产节点并入；P0 本地/PVC 存储（P1 对象存储） | [0007](adr/0007-world-canvas-assets.md) · [0010](adr/0010-p0-asset-storage.md) |
| 连接器 | owner 账号 + 每 Agent 授权；Scout 做调研 Bot，不拥有连接器 | [0008](adr/0008-connector-grants.md) |
| Agent 间通信 | 内部走领域事件/工单/卡片，不经过 A2A；A2A 仅跨边界可选 | [0009](adr/0009-a2a-boundary.md) |
| Issue 模型 | Issue=项目工作项；Ticket=任意触发事件的执行订单（`issue_id` 可空） | [0011](adr/0011-project-issues.md) |
| 开源栈 | shadcn/ui + AI Elements + @xyflow/react + open-bot-avatar + CodeMirror 6；Procrastinate；Playwright | [0005](adr/0005-open-source-stack.md) |
| 首访身份 | 匿名 owner Cookie（bootstrap）；演示共享模式可开关 | [0016](adr/0016-anonymous-owner-bootstrap.md) · [0017](adr/0017-demo-shared-owner-mode.md) |

---

## 4. 调研与事实依据

### 4.1 Atoms 平台体验记录（2026-12-27，单次观察）

单次试用（15 积分，用掉 2.29）：一句话生成待办应用 → 追加迭代 → 预览；未发布。它给出的是「一句话 → 预览 → 迭代 → 发布」的产品感受，不是我们的基准数据。

### 4.2 Atoms 帮助中心

已读 Project Chat / Design & Preview / App Viewer / Overview / Message Timeline / Project History / Prompting Guide / Input Chat / Atoms Cloud / Database / Integrations / Jobs / Publishing 等文章；产品概念对照见 [prototype/CONCEPT.md](../prototype/CONCEPT.md)。

### 4.3 Anthropic — Building always-on agents

五原语：**Inbox / Timers / Memory / Permissions / Outbox**；Event-driven 会话让 Agent 在用户离开后继续工作。→ 落到 Always-on 运行时（[architecture §6.4](architecture/04-runtime-views.md)）。

### 4.4 DeepSeek Harness — Super-agent 设计探索

双层 Router/Worker、事件驱动（Fast/Slow Path、Thread 订阅、Inline & Spill）、面向人交互（服务端卡片与暂停）、计算/状态/环境分离、Watchdog；领域对象 Source/Trigger/Thread/Eval/Decision/Ticket/Mandate/Assignment/Report/Attention/Subscription/Outbox/Policy/Watchdog。→ 逐项落地与差距见 [engineering/super-agent-architecture.md](engineering/super-agent-architecture.md)。

### 4.5 OpenAI — Codex App Server & Intelligent UI

服务器发起的**双向请求 + 暂停/恢复** → 我们的 `requests` + `cards` + HITL；有界卡片优先、流式可用；任意 HTML 只用于真正的产物。

### 4.6 xAI Grok Bot 与 Orca Bots

Bot 是持久化定义（人格 + 记忆 + 触发器），不是常驻进程；事件来了才唤醒 run → 共享运行池模型（[architecture §6.8](architecture/04-runtime-views.md)）。

### 4.7 动态头像开源项目

[open-bot-avatar](https://github.com/DominikScholz/open-bot-avatar)（MIT）：六状态映射 thinking / working / waiting / blocked / done / idle；列表小尺寸关闭 `followPointer`。

### 4.8 Composio MCP

Session MCP（streamable HTTP）+ 工具路由 + 写操作 `requires_confirmation` → owner 账号 + 每 Agent grant + 写审批（[ADR-0008](adr/0008-connector-grants.md)）。

---

## 5. 产品设计

### 5.1 定位与设计原则

不是“又一个聊天生成页面”，而是**一张会自己干活的工作台**。

1. **安静默认**：健康状态不占空间；需要你时才出现。
2. **少打扰**：打扰消息数 / 完成任务数是产品指标。
3. **每一步可见**：思考用头像动作表达，细节悬停/展开；审批卡先写影响范围。
4. **可自证**：聊天、卡片、控制台、Eval 共用同一套数据源。
5. **可降级**：每个亮点都有更简单的退路。

### 5.2 五个支柱

| 支柱 | 用户看到什么 | 实现要点（详见架构/API） |
|---|---|---|
| **Build** | 一句话 → 流式步骤 → 预览 → 迭代 → 版本树 → 发布 | Nova 文件工具写多文件 Vite+React+TS 工程；沙箱构建 + Playwright 验证；隔离子域预览/发布；atomsdb 持久化 |
| **Alive** | 关掉浏览器后仍会醒来干活 | Inbox、定时任务、Webhook、四文件记忆、策略（observe/auto）、Outbox、Watchdog |
| **Team** | 四个 Bot 头像 + 状态 + Needs you | Milo（管家/路由）· Nova（构建）· Pip（验证）· Scout（调研）；工单与卡片协作；头像状态由事件驱动 |
| **Trust** | Eval 页：产物评测 + Agent 评分卡 | 硬规则 + 清单 + 页面验证 + 修复回路；triage/judge 套件；裁判分歧与反馈闭环；报告公开样本量与局限 |
| **Connect** | 连接器账号 + 每 Agent 授权 + 审批卡 | owner 级 `connector_accounts` + 项目 Agent 级 `agent_tool_grants`；默认拒绝、写操作审批、`tool_calls` 审计；Composio Session MCP |

### 5.3 演示脚本（约 5 分钟）

| 步 | 操作 | 要展示的点 |
|---|---|---|
| 1 | 打开工作台（概要/画布）：团队四个头像待机 | 这是一个四人应用团队 + 可授权连接器的 Agent |
| 2 | 输入“做一个极简待办清单：可添加、勾选、删除、筛选；数据持久化；中文界面” | Milo 决策 → Nova 开工 → 构建通过 → Pip 自检 n/n → 版本卡片 |
| 3 | 在画布上平移/缩放/拖动；上传素材 / 触发 AIGC mock | World Canvas：版本、卡片、Bot、预览、资产节点在一起 |
| 4 | 同线程追问“主题改绿色，并加「清除已完成」按钮” | 同线程直通（不再过 Milo 评估）→ 新版本 |
| 5 | 从控制台发一条噪音 Webhook：“谢谢，很不错” | Milo 判 `ignore` 并给理由，无 Worker 调用、无通知 |
| 6 | 给 Agent 授权 Gmail/Calendar 只读 + Slack 写；新建 Routine 并“立即运行” | 仅用 grant 内工具 → 简报卡 → 审批卡（先列影响范围）→ 批准 → 发送 → 审计 |
| 7 | 触发一个需要审批的结构性修改 | 头像 `waiting`；Needs you 出现；批准后同一工单恢复 |
| 8 | 发布 → 无痕窗口打开公开链接 → 交互并刷新 | 公网可用；应用数据通过 `atomsdb` 持久化 |
| 9 | 打开 Eval 页运行小评测集 | 同时展示产物通过率与 Agent 评分卡 |

### 5.4 信息架构

| 区域 | 内容 |
|---|---|
| 全局导航（左） | `首页 / 项目 / 定时 / 智能体 / 技能` + 底部设置入口（控制台 / Eval / 连接器） |
| 项目列表 / 项目详情 | 项目状态/优先级/负责人/标签/Issue 进度；Issues 看板 + 依赖 DAG + 抽屉 |
| 项目工作区（三栏） | 左导航 / 中聊天会话（多会话 tab，唯一聊天入口）/ 右 `概要 · 预览 · 画布 · 文件` |
| World Canvas | 版本、预览缩略图、动态卡片、Bot 停靠栏、信号（P1）、资产节点（上传/AIGC 图片视频）；拖拽/缩放/分组/持久化 |
| Agent / 技能 | 系统模板 Milo/Nova/Pip/Scout + 项目 Agent 配置；技能市场（GitHub 链接）+ 我的技能库；连接器 grants |
| 控制台 / Eval / 连接器 | 回答三问（要你做什么 / 系统健康吗 / 这件工作的来龙去脉）；两层 Eval 与裁判分歧；owner 账号与工具包 |
| 公开页 | 已发布应用直出 `https://<slug>.example.com`；预览 `https://pv-<shortid>.example.com`；无 owner Cookie |

> 原型、线框与设计 token 见 [`prototype/`](../prototype/)；前端模块与约束见 [architecture §5.2.3](architecture/03-building-blocks.md)。

---

## 6. 系统架构（摘要）

> 本章只保留结论。完整内容见 [architecture/](architecture/README.md)、[api/](api/README.md)、[adr/](adr/README.md)。

| 小节 | 结论 | 详见 |
|---|---|---|
| 6.1 架构总览 | Python 单服务（FastAPI + 同代码库 worker）+ PostgreSQL + stateless 沙箱 + 本地/PVC 资产 + 单级子域；共享运行池，Agent=定义，run=执行单元 | [architecture 03 §5.1](architecture/03-building-blocks.md) |
| 6.2 核心对象与数据模型 | 领域表（projects / issues / tickets / cards / requests / versions / assets …）为产品真相；Agno `agno_*` 为执行真相，经 `run_id/session_id/requirement_id` 关联 | [architecture 03 §5.4](architecture/03-data-model.md) |
| 6.3 事件生命周期与卡片协议 | Inbox → Fast Path / Milo → Ticket → Nova → 构建 → Pip → Version；服务器驱动卡片与 HITL 暂停/恢复；十类有界卡片 | [architecture 04 §6.1–6.3](architecture/04-runtime-views.md) · [ADR-0014](adr/0014-conversation-queue-stop-attachments.md) |
| 6.4 Agent 团队 | 系统模板 **Milo / Nova / Pip / Scout**（项目创建时克隆为项目 Agent）；内部协作走领域事件，不走 A2A | [architecture §5.2.2](architecture/03-building-blocks.md) · [engineering/super-agent-architecture.md](engineering/super-agent-architecture.md) |
| 6.5 策略、记忆、权限与安全 | 策略 observe/auto；四文件记忆；外部输入不可信；无 grant 不可看不到工具；沙箱无 DB/密钥/外网；子域隔离 | [architecture 05 §8](architecture/05-deployment-crosscutting.md) |
| 6.6 模型供应商 | Provider Registry：`provider_configs`（system/owner）+ Agno 原生 / `OpenAILike`；解析顺序 Agent → owner → system | [ADR-0006](adr/0006-provider-registry.md) |
| 6.7 连接器 | owner 级 `connector_accounts` + 项目 Agent 级 `agent_tool_grants`；写工具默认审批 | [ADR-0008](adr/0008-connector-grants.md) |
| 6.8 Agno 边界 | 用 SDK + AgentOS 机制；不引 CompanyOS / Super Agent；`app/agent_runtime/` 收口所有 Agno 调用 | [ADR-0002](adr/0002-agno-adoption-boundary.md) |
| 6.9 Builder 生成与预览 | Vite+React+TS 模板 + 依赖白名单；离线 npm install → build → Chromium 验证；修复 ≤2 轮；slug 规则与三种域名 | [ADR-0003](adr/0003-multifile-builder-pipeline.md) · [ADR-0004](adr/0004-publish-url-subdomains.md) |
| 6.10 World Canvas、资产与 AIGC | 唯一画布；`assets` / `asset_jobs` / `canvas_items` / `version_assets`；AIGC 作为 Agent 工具（开发期 mock） | [ADR-0007](adr/0007-world-canvas-assets.md) · [ADR-0010](adr/0010-p0-asset-storage.md) |

---

## 7. 前端设计（摘要）

**布局**：三栏——左全局导航 / 中聊天会话（唯一聊天入口）/ 右项目工作区 `概要 / 预览 / 画布 / 文件`；没有独立时间线 tab，画布内不聊天、不放代码。

| 区域 | 关键约束 |
|---|---|
| 概要 tab | 本会话团队、当前分支/版本/自检、逻辑版本树、Needs you、最近动态 |
| 预览 tab | `pv-*` iframe；桌面/手机切换（390×844 + 纯 CSS 手机框）；版本选择；Share ≠ Publish |
| 画布 tab | World Canvas（@xyflow/react）：版本 / 预览 / 卡片 / Bot / 信号 / 资产节点；节点内不放活 iframe；P0 无 minimap |
| 文件 tab | CodeMirror 6 + `@codemirror/merge` diff；与画布同级；不引 Monaco/Shiki；版本文件不可变 |
| 卡片与头像 | 十类有界卡片 schema；Bot 六状态由事件驱动（open-bot-avatar）；reduced-motion 静态 |

> 前端模块、组件与约束见 [architecture §5.2.3](architecture/03-building-blocks.md)；视觉规范与原型见 [`prototype/`](../prototype/)；决策见 [ADR-0005](adr/0005-open-source-stack.md)、[ADR-0007](adr/0007-world-canvas-assets.md)、[ADR-0013](adr/0013-preview-files-open-source.md)。

---

## 8. Eval 2.0 — 对产物负责，也对 Agent 负责

**双层**：**产物 Eval**（硬规则 → 页面验证 → 清单/证据 → 修复回路 → 人工反馈）与 **Agent Eval**（Milo / Nova / Pip / 连接器 / 系统评分卡）。硬规则不可被 LLM 推翻；不确定标 `uncertain`；用户 👎 进入裁判分歧队列。

| 套件 | 评测对象 | 指标 |
|---|---|---|
| `triage-20` | Milo 准入决策 | 精确率/召回率/F1；显式请求遵守率 = 100% |
| `judge-12` | Pip 裁判 | 与人工一致率；误放率 |
| `build-5` / `concierge-8` / `connector-6` | Nova / 对话 / 连接器能力 | 首次通过率；越权/未批准写入 = 0（当前为 planned） |

**门禁**：prompt / policy / rubric / 模型 / 连接器变更需跑回归并过阈值。当前运行结果、样本量与局限见 [`eval-report.md`](eval-report.md)，机制细节见 [architecture §6.7 / §10](architecture/06-decisions-quality.md) 与 [engineering/quality.md](engineering/quality.md)。

---

## 9. 范围与优先级

| 级别 | 内容 |
|---|---|
| **P0（不交不行）** | 生成闭环（多文件工程 → 沙箱构建 → 页面验证 → 预览/发布 → atomsdb）；Always-on（Inbox/定时/Webhook/记忆四文件/策略/Outbox）；Agent 运行时（Agno SDK/AgentOS 机制、Provider Registry）；Bot 名册与动态头像；卡片协议；World Canvas + 资产管线（上传/mock AIGC）；Issues 看板/DAG；Skills 市场；连接器 grants + mock MCP；Eval 2.0（triage-20、judge-12、裁判分歧）；控制台；公网子域部署；README/架构/API/ADR/复盘 |
| **P1（拉开差距）** | 用户自定义 Agent 最小形态；真实 AIGC provider；画布小地图/信号节点；交互冒烟与截图对比；`build-5` / `concierge-8` / `connector-6` 全量；记忆编辑与 Chain of Recall；Bot 群聊；页面点选修改 |
| **P2（只写文档，不做）** | 任意 npm 依赖与 shell；自定义 Agent 任意代码执行；每 build microVM；外部入站通道；投机执行 / LLM Watchdog；登录/团队/计费；自定义域名；真实第三方计费账号 |

> 当前真实完成度与未验证项以 [retrospective §1–2](retrospective.md) 与 [gate-final](implementation/gate-final.md) 为准。限额/预算最初为占位，W7 已实现工程性限流与 token 预算（见 [engineering/limits.md](engineering/limits.md)）。

---

## 10. 交付计划

24h 墙钟硬上限：`T0 spikes（2h）→ S0 脚手架（2h）→ S1 唯一纵向主链（6h）→ W2 并行铺开（8h）→ W3 加固与交付（6h）`，每个阶段末尾有门禁。详细阶段、38 个切片、DAG、并行波次与砍单线见 [`implementation/plan.md`](implementation/plan.md) 与 [`implementation/issues.md`](implementation/issues.md)；执行结果见 [`implementation/gate-final.md`](implementation/gate-final.md) 与 [`retrospective.md`](retrospective.md)。

---

## 11. 风险与对策（摘要）

| 风险 / 边界 | 处理 |
|---|---|
| 亮点太多导致主线失衡 | 所有功能挂在“事件 → Bot → 卡片 → 版本 → Eval”一条链上；关键能力均有降级路径 |
| Agno / HITL 跨重启不确定 | T0 spike 先验证；失败退回 SDK-only 自管 requirement（契约不变） |
| 生成代码执行安全 | stateless 沙箱：无 DB、无密钥、无外网、非 root、超时与大小上限；预览/发布独立 origin |
| 多租户串数据 | `owner_token_hash` + 项目维度校验；跨 owner 一律 404；连接器按 grant 构造；跨租户测试 |
| 提示词注入 | 外部输入当数据不当指令；写操作审批；Milo 不直接执行 shell/发布 |
| 匿名 owner 无登录 | 明确产品边界；`DEMO_SHARED_OWNER` 仅演示用；备份纪律见部署手册 |
| 真实外部依赖 | Composio 已接真实 API（浏览器 OAuth 同意往返未验证）；真实 AIGC / GitHub 技能安装 / 暂停 HITL 浏览器恢复为已知未验证项，文档如实标注 |
| 单副本 / 单 Postgres | 当前部署限制；多副本演进与 SRE 待办登记于 [architecture/07](architecture/07-risks-glossary.md) 与部署手册 |

> 完整风险登记（R1–R23、D1–D18）见 [architecture §11](architecture/07-risks-glossary.md)。

---

## 12. 决策状态与后置事项

- **已确认**：见 [ADR 索引](adr/README.md)（ADR-0001–0021 全部 Accepted）与上表 §3。
- **后置配置**（不阻塞交付）：真实 AIGC provider / 真实 GitHub 技能安装 / 浏览器 OAuth 同意往返 / 暂停 run 的浏览器内 HITL 恢复——均已标注 `[未验证]`；Composio 已接真实 API 并通过真实调用冒烟。
- **公开边界**：连接器、定时器、owner 设置只对 owner 生效；已发布应用/匿名访客不可用；匿名访客可创建、预览、发布自己的项目。
- **演示开关**：`DEMO_SHARED_OWNER` 用于演示期共享身份，结束后关闭（[ADR-0017](adr/0017-demo-shared-owner-mode.md)）。

---

## 13. 参考来源

- 笔试文档（飞书副本）：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink> · DeepWisdom / Foundation Agents：<https://foundationagents.org/>
- Atoms 帮助中心：<https://help.atoms.dev/zh/articles/12129550-project-chat>
- Anthropic — *Building always-on agents*：<https://claude.com/resources/articles/building-always-on-agents>
- DeepSeek Harness — *Super-agent 设计探索*：<https://mp.weixin.qq.com/s/zoS7GlReWPhfCjENGxXCdg> · 原型：<https://github.com/deepseek-ai/dsh-superagent-prototype>
- OpenAI — *Codex App Server*：<https://openai.com/index/unlocking-the-codex-harness/> · *Intelligent UI*：<https://openai.com/index/how-we-built-intelligent-ui/>
- xAI — *Designing Grok Bot*：<https://x.ai/news/designing-grok-bot> · Orca Bots：<https://orca.dev/docs/bots>
- open-bot-avatar：<https://github.com/DominikScholz/open-bot-avatar> · Composio：<https://docs.composio.dev/docs/sessions-via-mcp>
- Agno：<https://github.com/agno-agi/agno>（v3.3.6，Apache-2.0）· 其余开源组件见 [ADR-0005](adr/0005-open-source-stack.md) 与 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)
