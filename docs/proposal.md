# Super Atoms — 项目提案（Proposal）

> **状态**：提案 v0.5 产品基线（2026-12-28）；架构缺口已补齐、完整 API 契约已完成、ADR-0001–0016 全部 Accepted；实现尚未开始（T0 spike 前）。产品需求看本文；运行时/数据/API 以 [`docs/architecture/`](architecture/README.md) 与 [`docs/api/`](api/README.md) 为准。  
> **v0.5 修订摘要**：对象存储降为 **P1**，P0 资产走 `LocalDirAssetStore`（本地目录/共享 PVC，ADR-0010）；按 Muse 原型 v03 补齐 **全局导航（首页/项目/定时/智能体/技能）**、**项目列表 + Issues 看板/依赖 DAG/抽屉**、**会话级团队**、**逻辑分支/版本谱系**、**技能市场 + 我的技能库**、**预览手机框**、**VS Code 风格只读文件视图**；ADR-0012/0013 已接受；ADR-0011（Issues 模型）已接受；架构复核与缺口关闭见 [`docs/architecture/08-prototype-v03-review.md`](architecture/08-prototype-v03-review.md)。  
> **v0.5.1 补完摘要（2026-12-28）**：新增 **ADR-0014（会话队列/停止/附件）**、**ADR-0015（版本谱系/恢复/预览发布）**、**ADR-0016（首访 bootstrap/系统默认 Provider）**；补齐 Issue 事件闭环、画布分组/视口/派生边、atomsdb 持久化验收；完整 API 见 [`docs/api/`](api/README.md)。  
> **v0.4.1 修订摘要**：ADR-0008 更正——**Scout 保留为调研 Bot**，只移除它的 Connector Bot 身份与连接器特权；连接器仍为 owner 账号 + 每 Agent 授权；右侧项目 tab 的「首页」改为「**概要**」（左侧全局导航的「首页」保持不变）；系统模板为 **Milo / Nova / Pip / Scout**；新增 **ADR-0009**：内部 Agent 通信走领域事件、不经过 A2A，Agno A2A 仅作跨边界可选接口。  
> **v0.4 修订摘要**：ADR-0006 模型供应商改 **Provider Registry（Agno 原生适配 + `OpenAILike`，不引 Pi/LiteLLM）**；ADR-0007 **World Canvas 保留为唯一画布，资产节点并入；时间线/代码不作为画布内视图，代码文件为右侧工作区同级 tab**；ADR-0008 **连接器归 owner 账号 + 每 Agent 授权**；工作区原型三栏落地（左导航 / 中聊天会话 / 右 `概要 / 预览 / 画布 / 文件`）；P0 纳入资产存储/上传与 AIGC mock。  
> **v0.2–v0.3 修订摘要**：v0.2 Python 单服务（FastAPI + Agno SDK + AgentOS 机制，不引 CompanyOS / Super Agent）；Builder 多文件 + 构建 + 预览；v0.2.1 沙箱/子域、依赖白名单、自定义 Agent 调 P1、MIT；v0.2.2 发布短子域；v0.2.3 ADR-0001~0004、配置后置、公开演示仅 owner、限额占位、演示视频后置；v0.3 开源栈（ADR-0005，shadcn/ui + AI Elements + @xyflow/react + open-bot-avatar + Procrastinate + Playwright、stateless 沙箱）。
> **文档分工**：本文保留产品背景、岗位 JD、决策、调研、范围与排期；架构基线与运行时契约见 [`docs/architecture/`](architecture/README.md)，API 契约见 [`docs/api/`](api/README.md)，关键决策见 [`docs/adr/`](adr/)（ADR-0001–0016 全部 Accepted）。  
> **仓库**：<https://github.com/AlfredChaos/super-atoms>（public）  
> **Linear**：<https://linear.app/alfred-office/project/super-atoms-b3e18eb79f38>  
> **笔试文档（负责人副本）**：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>

---

## 0. TL;DR

- **一句话定位**：**Super Atoms — 一个永远在线的 Atoms 式应用团队**。你说一句话它做出应用；你不在时，它按计划或外部事件醒来，只做值得做的事；每一步都有据可查、被评测、可演示。
- **命名**：**Super Atoms** = **Super-agent** 架构 × **Atoms 式**体验。不是缩小版复刻，而是把两篇前沿架构文章（Anthropic 的 always-on agent 五件套、DeepSeek Harness 的 Super-agent 设计）融入到 Atoms 的核心闭环里，再用一套 **Eval 2.0** 同时评测“产物”和“平台内部的 Agent”。
- **五个支柱**：Build（生成闭环）/ Alive（常驻运行时）/ Team（Bot 名册与动态头像）/ Trust（Eval 2.0）/ Connect（Composio MCP 连接器）。
- **前端记忆点**：**World Canvas**（版本树、Bot、动态卡片、预览、**图片/视频资产节点**组成的工作世界）+ **服务端驱动的动态卡片**（审批/提问/预览/评测报告/授权，参考 OpenAI Codex App Server 的双向请求与暂停机制）；三栏工作区（左导航 / 中聊天 / 右项目 `概要/预览/画布/文件`）。
- **后端与工程记忆点**：**Python 单服务（FastAPI）+ Agno SDK/AgentOS 机制** + PostgreSQL + 本地资产存储（P0；P1 对象存储）+ SSE；领域层自建（Inbox / Issues / Cards / Policy / Versions / Assets / Skills / Eval 2.0 / Agent 定义），Agent 执行交 Agno；不引 CompanyOS / Super Agent；Builder 走**多文件项目 + 构建 + 预览**（Vite + React + TS 模板、独立构建沙箱、隔离子域）；**Provider Registry（Agno 原生 + OpenAILike）**；连接器为 **owner 账号 + 每 Agent 授权**（Scout 保留为调研 Bot，非 Connector Bot）。
- **计划投入**：48 小时窗口内；本轮按 **24 小时墙钟** 排期，AI coding 并行施工（契约先冻结、spike 先行；见 10.1）。先交完整闭环，再叠亮点；每个亮点都有明确砍单线。
- **当前状态**：本提案待审阅；**尚未开始实现**。

---

## 1. 背景与目标

### 1.1 笔试背景

**来源**：DeepWisdom AI Coding 笔试飞书文档（负责人副本）— <https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>

以下为要点摘录（完整描述以飞书原文为准）：

| 项目 | 要求 |
|---|---|
| 时间窗口 | 48 小时内提交；建议投入 6–8 小时专注开发 |
| 交付形态 | 一个可运行的网页应用：由智能体驱动完成代码/应用生成，并以可视化网页展示生成结果 |
| 功能要求 | 真实的交互体验（非静态页面）；数据持久化（方案不限）；完成核心主流程 + 至少一个延展能力；无需注册流程 |
| 交付物 | ① 线上可测试链接 ② GitHub public 源码 ③ 简明说明文档（思路取舍、完成度、后续扩展优先级） |
| 提交方式 | 复制飞书文档（标题标注姓名），将各链接填入「4. 笔试结果回收通道」；可选附 AI 工具账单截图加分 |
| 评分维度 | 完成度、工程思维、用户体验、创新性、可交付性 |
| 工具政策 | 题目鼓励使用 AI 工具；可选 AI 账单作为加分材料 |

> 注意：笔试限个人作答；仓库与提交材料只放自己的实现与对外可引用的公开资料。

### 1.2 岗位 JD（原文照录）

```
公司简介
  - 介绍：DeepWisdom 是一家以基础智能体技术为核心，致力于解决 Coding 问题的公司。核心成员来自国内国外名校与一线大厂。2025 年先后获得蚂蚁集团及多家美元基金投资 3100 万美元，累计融资规模位居国内同领域第一。
  - 团队：核心团队来自 Google、字节、腾讯、CMU、Berkeley、清华 等头部机构。团队现有规模 100 人，计划在 2026 年持续扩张，快速构建全球开发者生态和商业闭环
  - 创始人：吴承霖，DeepWisdom 创始人兼 CEO。拥有在腾讯等公司的大规模复杂 AI 落地经验；开源多智能体框架 MetaGPT 作者；KDDCup / NeurIPS 上多个顶级竞赛世界冠军；论文发表于 ICLR / NeurIPS / CVPR / ACL / KDD / TPAMI 等顶会顶刊；曾获福布斯 30U30，腾讯、华为内部数十奖项
  - 开源：成立 Foundation Agents 组织，整体 GitHub Star 数超 15 万，位列多智能体开源框架第一，做出了 MetaGPT、OpenManus 等多个明星开源工程，引领智能体行业发展
  - 技术路线：提出了 Foundation Agents 路线（https://foundationagents.org/），与全球 40+ 顶尖机构、120+学者深度合作，包括 Stanford、Berkeley、DeepMind 等

职位描述
我们正在招募全栈开发工程师，你将成为全栈技术的开拓者——不仅能体验顶尖 AI Agent 的研发实践，还能和算法、产品团队一起，创造下一代智能应用生态。
1. 参与核心 vibe coding 产品的全栈研发，从需求分析、架构设计到前后端实现与上线全流程；
2. 负责 Web 应用的前端开发与优化，提升用户体验与性能表现；
3. 参与后端架构设计与实现，确保系统的高性能、可扩展与安全性；
4. 与产品、算法团队密切合作，快速迭代新功能，并推动工程质量与效率提升；

职位要求
1. 计算机相关专业背景，本科及以上学历；
2. 熟练掌握前端框架（React/Vue 等）；
3. 熟悉 Go/Python/Java 中至少一种后端语言，有微服务或分布式系统经验；
4. 熟悉数据库（MySQL/PostgreSQL/Redis 等）和 API 设计，有云原生（Docker/K8s）和 CI/CD 实践经验优先；
5. 具备Critical thinking，责任心强，热爱技术拥抱开源，有良好的协作能力和逻辑思维，善于分析和闭环解决问题；
6. 对 AI/LLM/Agent 等前沿技术有浓厚兴趣并具备基本认知，愿意在实践中不断探索与成长。
```

### 1.3 本项目要回答的问题

1. **完成度**：核心“生成应用 → 预览 → 迭代 → 发布”闭环必须真实可跑，而不是演示脚本。
2. **工程思维**：在 24 小时墙钟内做取舍（AI coding 并行施工），并用架构、代码与文档说清楚“做了什么、简化了什么、为什么”。
3. **创新性与全栈深度**：不止做一个 Atoms 仿品。用 Always-on Agent / Super-agent / Eval 2.0 三项架构亮点 + 无限画布/动态卡片/动态头像三项前端亮点，展示全栈工程师的“手艺 + 架构”双重能力。
4. **用户体验**：界面好看、动效自然、状态可见（Bot 在做什么、等待什么、为什么这么做），关键操作零学习成本。
5. **可交付性**：公网可用、源码可读、文档可评审、评测可复现。

---

## 2. 命名与定位

**名字**：**Super Atoms**
**副标题**：**Always-on Super-agent App Studio**（中文：不关机的 Atoms 式应用团队）

**Why this name**：
- **Super** 不是形容词，而是指 **Super-agent**：DeepSeek Harness 在 2026-10-31 提出的“常驻 Router + 隔离 Worker + 事件驱动 + 持久化”的 Agent 系统架构。我们用 MVP 形态落地它的核心：事件收件箱、Router 评估、工单、订阅直通、Eval 准入、观察/自动模式、人机卡片。
- **Atoms** 致敬目标岗位与题目语境：Atoms 提供了“一句话生成应用 → 预览 → 迭代 → 发布”的产品体验和“页面验证”的信任机制，是我们做大方向（vibe coding 应用生成）的参考产品。
- 合在一起：**用 Super-agent 的架构，重新组织 Atoms 式应用开发体验**——这既是名字，也是整条技术主张。

**风险与保护**：
1. 副标题与首屏文案固定，避免“噱头”印象；演示开场 30 秒先讲架构再展示功能。
2. README 与本文档声明：**独立笔试项目，与 DeepWisdom 及 Atoms 官方无关**；不使用 Atoms 的 Logo、图片素材或品牌视觉资产。
3. 网上存在一家印度公司 “Superatom AI（superatom.ai，企业决策分析）”，领域不同；README 中注明无关联即可。npm 包名 `super-atoms` / `superatoms` 当前未被占用（2026-12-27 实测）。
4. 文档如实区分 **已实现 / 简化 / 未实现**，避免“名字比内容大”。

---

## 3. 已确认的决策（2026-12-27）

| 事项 | 决定 |
|---|---|
| 项目名 | **Super Atoms**（副标题：Always-on Super-agent App Studio） |
| 仓库 | `AlfredChaos/super-atoms`，public；本地目录 `/Users/alfredchaos/home/code/super-atoms` |
| 部署 | Bangkok K8s + Ingress；主域名 **`super-atoms.alfred-develop.online`**；通配 DNS 与通配证书 `*.alfred-develop.online` 已就绪（**只覆盖单级子域**，见 6.9）；T0 实测各子域 TLS |
| Composio | **先按官方文档实现 Session MCP 接入**；Project key、OAuth、演示账号（Gmail / Google Calendar / Slack，Notion 可选）在最终验收阶段补；开发期用 mock MCP（同协议）验证；**owner 级账号 + 每 Agent 授权**（ADR-0008） |
| 模型供应商（v0.4） | **Provider Registry**（ADR-0006）：不写死三渠道；Agno 原生适配优先 + `OpenAILike` 兜底；`provider_configs` 保存 adapter/base_url/api_key_ref/capabilities；每个 Agent 用 `provider_config_id + model`；默认开发期 DeepSeek；**不引 Pi / LiteLLM** |
| 连接器 / Scout（v0.4.1） | **owner 级 `connector_accounts` + 项目 Agent 级 `agent_tool_grants`**；默认拒绝；写工具默认审批；**Scout 保留为调研 Bot**，只移除 Connector Bot 身份与连接器特权（ADR-0008） |
| World Canvas / 资产（v0.4） | **保留 World Canvas 为唯一无限画布**；图片/视频等**资产节点并入同一画布**，不做第二个资产画布；`assets` + `asset_jobs` + `canvas_items` + `version_assets`；媒体文件 P0 本地/PVC、P1 对象存储；AIGC 作为工具能力（开发期 mock）（ADR-0007 / ADR-0010） |
| 资产存储（v0.5 / ADR-0010） | **对象存储降为 P1**；P0 用 `LocalDirAssetStore` + `DATA_DIR`/共享 PVC（跨 Pod 必须共享卷，否则单副本）；P1 再接 S3-compatible，API/表不变 |
| 原型 v03 对齐（v0.5） | 左导航 `首页 / 项目 / 定时 / 智能体 / 技能`；项目列表 + Issues 看板/DAG/抽屉；会话级团队 + 逻辑分支/版本谱系；定时默认由 Milo 执行；技能市场/我的技能库；预览手机框；VS Code 风格只读文件视图（ADR-0012/0013 Accepted；Issues 模型见 ADR-0011） |
| 工作区布局（v0.4.1） | 三栏：左全局导航 / 中聊天会话（多会话 tab，唯一聊天入口）/ 右项目工作区 `概要 / 预览 / 画布 / 文件`；**没有独立时间线 tab；画布内不聊天、不放代码；文件与画布同级**；左侧全局导航 `首页` 与右侧 `概要` 区分（ADR-0007） |
| 后端形态（v0.2） | **Python 单一服务**（FastAPI）：`AgentOS` 运行时机制 + 领域路由/SSE + 同代码库 worker（Procrastinate 任务队列）；PostgreSQL；构建/页面验证沙箱为独立 Deployment（stateless HTTP，无 DB 权限、无业务密钥）。不引 Go、不引 CompanyOS、不引 Super Agent |
| Agno 边界（v0.2） | 引入 **SDK 执行层 + AgentOS 运行时机制**（Agent loop、tools、Skills、MCPTools、hooks/guardrails、HITL、sessions/runs、tracing、eval runner）；领域模型与产品契约自建（见 6.8） |
| Agent 间通信（v0.4.1 / ADR-0009） | 内部 Milo/Nova/Pip/Scout **不经过 A2A**，通过领域事件/工单/卡片协作；Agno 的 A2A（AgentOS A2A 接口、A2AClient、RemoteAgent）保留为**可选跨边界接口**，P0 不启用 `a2a_interface=True`；外部接入必须显式白名单 + 鉴权适配 |
| Builder 形态（v0.2） | **多文件项目 + 构建 + 预览**：Vite + React + TypeScript + Tailwind starter、依赖白名单、独立构建沙箱、隔离子域预览/发布；Pip 做构建门禁 + 无头浏览器页面验证 + LLM 清单（见 6.9） |
| 时间与施工（v0.2） | 24 小时墙钟（48 小时提交窗口内）；契约先冻结、spike 先行、AI coding 并行 bot 施工；砍单线见 10.2 |
| 用户自定义 Agent（v0.2.1） | 产品要支持用户创建自己的持久化 Agent（定义 + 记忆 + 触发器，归 owner 所有，共享 runtime 池隔离执行，见 6.8）；**最小形态列入 P1**（负责人 2026-12-27 定；本轮不阻塞主线） |
| 构建沙箱与子域（v0.2.1） | 已确认：允许新增 `builder-sandbox` Deployment；允许使用 `*.alfred-develop.online` 下的单级子域做预览与发布（通配证书已就绪） |
| Builder starter / 依赖白名单（v0.2.1） | 已确认：Vite + React + TypeScript + Tailwind + `lucide-react` 等；白名单外的依赖直接拒绝 |
| 许可（v0.2.1） | **MIT**（仓库根 `LICENSE`） |
| 发布 URL（v0.2.2 已确认） | 已发布应用用短子域 `https://<slug>.alfred-develop.online`；预览 `https://pv-<shortid>.alfred-develop.online`；不采用主域 path（理由与规则见 6.9） |
| 配置后置（v0.2.3 / v0.4） | Composio / 模型供应商 / AIGC **按接口与文档先实现**；真实 key、base URL、模型 ID、OAuth/演示账号等在**最终验收阶段**再由负责人提供并补全；开发期 mock MCP + 默认 DeepSeek + mock AIGC；不阻塞开发与排期 |
| 公开演示边界（v0.2.3） | **连接器 / Composio、定时器与 owner 设置只对 owner 生效；已发布应用 / 匿名访客不能使用**；匿名访客可创建、预览、发布自己的项目 |
| 预算与限额（v0.2.3） | **仅保留占位**（字段、设置页入口、文档写明）；本轮不实现限流、每日 token 预算拦截、并发/调用次数强制执行 |
| 演示视频（v0.2.3） | 暂不拍；验收阶段再决策是否补录 |
| 开源栈（v0.3） | 按 ADR-0005：前端 **shadcn/ui + shadcn AI Elements + @xyflow/react + open-bot-avatar + CodeMirror 6（`@codemirror/merge`）/Recharts/TanStack Query/Zustand/Zod + `@dnd-kit`/`@dagrejs/dagre`**；后端 **FastAPI + SQLAlchemy/Alembic + Agno + Procrastinate + croniter + Playwright + MCP SDK**；不引 LiteLLM / tldraw / Temporal / CompanyOS 等（见 ADR-0005 不引入表；ADR-0013 Accepted 不引 Monaco/Shiki） |
| 构建沙箱与子域（v0.2.1 / v0.3） | 已确认：允许新增 `builder-sandbox` Deployment；允许使用 `*.alfred-develop.online` 下的单级子域做预览与发布（通配证书已就绪）；**沙箱为无数据库权限的 stateless HTTP 内部服务**（worker 提交文件树，返回 dist 与验证报告） |
| 架构决策记录（v0.5） | [`docs/adr/`](adr/)：ADR-0001–0016（全部 Accepted），含 ADR-0009 A2A 边界、ADR-0010 P0 本地资产存储、ADR-0011 Issues 模型、ADR-0012 Skills、ADR-0013 预览/文件、ADR-0014 会话队列/停止/附件、ADR-0015 版本/恢复/发布、ADR-0016 首访/系统 Provider |
| 流程 | 先完成本地目录 → GitHub 仓库并关联 → Linear 项目 → 本提案；**细节未敲定前不派单、不写实现代码** |
| Atoms 试用 | 仅用于体验研究；已消耗 2.29 积分（余额 12.71），后续不再动用 |

---

## 4. 调研与事实依据

### 4.1 Atoms 平台体验记录（2026-12-27，单次观察，不是基准）

**账号**：Alfred Chaos 的 Atoms 工作区（初始 15 积分）。  
**项目**：<https://atoms.dev/zh/chat/eed3c070084d4991a82e3bedc3123522>（未发布）。

| 动作 | 观察到的行为 | 积分 |
|---|---|---|
| 新建「极简待办清单」 | 默认“构建”模式，只有 **Alex（工程师）** 一个角色；13 步：读模板 → 写 `DESIGN.md` → 写 React + Vite 多文件源码 → 跑 `eslint` / `vite build` → **可视化检查** → 调整按钮禁用态 → 交付。约 4 分钟 | 1.57 |
| 迭代「主题改绿色 + 加清除已完成按钮」 | 8 步；产出**版本 2**；再次可视化检查（界面校验显示“4 级”）；约 1–2 分钟 | 0.72 |
| 余额 | 15 → 12.71 | 共 2.29 |

**值得借鉴的交互**：
- 聊天中的**活动卡片**（“已处理 N 步”+ 终端/文件/可视化检查卡片）；
- 回复末尾的**版本卡片** + 3 个建议 chip（可一键继续迭代）；
- **Prompt Queue**（运行中可继续输入排队）与停止；
- 首页的“构建 / 计划”双模式、模板、工具连接；
- 预览工具栏：设备切换、页面选择、新标签打开、刷新；设计工具栏：**选择元素 / 修改文本 / 主题**；
- 版本历史（Restore / Remix）、发布与分享分离、发布安全扫描、**页面验证评分**；
- Atoms 云（数据库 / 身份验证 / 定时任务）、更新日志中的“长任务连续性”和“页面验证”改进。

**口径与限制**：仅一次首建 + 一次迭代；耗时按对话时间戳粗估；未查看所用模型型号；未点击发布。不能当作 Atoms 的性能或质量基准。

**关键差异（v0.2 修订）**：Atoms 默认形态是“单工程师 + 完整云端 IDE + 多文件构建 + 浏览器验证 + 云部署”。原提案的单文件 HTML 策略已废止：Builder 改为 **多文件项目 + 构建 + 预览**（Vite + React + TS starter、构建沙箱、页面验证，见 6.9），同时保留 always-on、Router/Worker、Eval 2.0 三条差异化主线。

### 4.2 Atoms 帮助中心（已读）

项目聊天 / 提示词指南 / 输入聊天 / 可视化编辑与预览 / 预览 / 概览 / 消息时间线 / 项目历史 / 数据库 / 任务 / 用它连接 / Atoms 云 / 在你的应用中使用 AI / 分享 / 发布 / 账户设置 / 更新日志（至 2026-12-25）等。要点：
- 页面验证可对按钮、表单、导航与核心交互打分（我们参考其“交付自检 + 评分”的设计）；
- 定时任务、数据库、连接器、团队模式（Mike / Emma / Bob / Alex 等角色）已经存在——因此我们的差异化不能只做“又一个生成器”。

### 4.3 Anthropic — Building always-on agents（2026-11-13，William Hu）

<https://claude.com/resources/articles/building-always-on-agents>

- 核心观点：**Agent 不是全天候“醒着”的**；一个好的 always-on agent 长时间休眠、短暂醒来、在预算内做事、然后睡回去。
- 五个原语：
  1. **Inbox（收件箱）**：所有事件源（聊天、邮件、定时器、Webhook 等）只*写入*一张表；后台循环是唯一读取者；
  2. **Timers（定时器）**：cron 和“X 小时后跟进”共用一个时间列；只能排在最近一次运行之前的时间；
  3. **Memory（记忆）**：四个小文件——`instructions.md`（长期偏好规则）、`notes.md`（持久事实）、`progress.md`（当前进展）、`reported.md`（已告知用户的摘要，避免重复打扰）；
  4. **Permissions（权限）**：自动执行 / 需要审批 / **延迟调用**（把“需要你批准”变成一条唤醒事件）；
  5. **Outbox（发件箱）**：运行、任务或定时器产生的所有结果都写入待投递表，由投递器发到确认过的渠道，避免 Agent 打电话/发消息打断人。
- 其他：每个事件有独立 session，空闲时零 token；token 预算；评估（evals）默认静默、可评估通知噪音；不要重复造“Agent 队列”（Inbox 本身就是队列）；从一个小用例起步。

**我们的落地**：Inbox、schedules、memory 四文件、policy（观察/自动 + 延迟批准）、outbox 通知中心；服务端常驻 worker，浏览器关掉也在跑。

### 4.4 DeepSeek Harness — Super-agent 设计探索（2026-10-31）

原文：<https://mp.weixin.qq.com/s/zoS7GlReWPhfCjENGxXCdg>  
开源原型：<https://github.com/deepseek-ai/dsh-superagent-prototype>（MIT，文档见 `docs/000-philosophy.md`、`001-domain.md`、`003-execution.md`、`005-panel.md`、`007-architecture.md`）

- 四个目标特征：**连续、高效、主动、持久**；核心原则：**“占用尽可能少的人类注意力，交付尽可能多的价值。”**
- 五个模块：
  1. **双层架构**：常驻 **Router**（承接人类交互、跨任务协调、全局记忆；可不配 Bash 工具；常用轻量模型）+ 上下文隔离的 **Worker**（完整执行工具、最强模型；不直接与人类交互，通过报告向 Router 汇报）；
  2. **事件驱动**：环境事件叫 **Trigger**；**Fast Path（代码）/ Slow Path（LLM）** 两级过滤；同一 PR/主题/邮件链的事件构成 **Thread**，首个事件经 Router 创建 Worker 后，Worker **订阅**该 Thread，后续事件直通 Worker；上下文用 **Inline & Spill + 链式召回（ID 指针）**；**投机执行**（先做后交付）；
  3. **面向人的交互**：**全双工/非阻塞**（工具调用 `start`/`stop`，结果作为新事件回来）；**按渠道适配输出**（IM 回复 <100 词，GitHub/邮件结构化交付）；
  4. **计算、状态与环境分离**：Agent Loop 在无状态云容器里跑，会话状态进数据库；执行环境留在用户机器（BYOM）；支持断线恢复；
  5. **Watchdog**：独立的外部控制回路（定时消息驱动），处理基础设施故障，并用 LLM 判断 Worker 是在推进还是跑偏。
- 领域对象（来自开源原型）：**Source / Trigger / Thread / Eval / Decision / Ticket / Mandate / Assignment / Report / Attention / Subscription / Outbox / Policy / Watchdog**；Ticket 阶段有 `needs_human`（待回答、待审阅、阻塞/失败）、`working / queued`、`idle`（等下一个 Trigger）；**准入 Eval 有三种 accept 模式：off / observe / auto**；面板遵循“三个问题 + 安静默认”。
- 实验结论（作者标注为合成负载、仅初步参考）：Super-agent 任务完成 p50/p95 为 12.4/15.7 分钟，对比单会话 + Subagent 的中性提示 20.4/29.5 分钟；代价是更多 cache token；Thread 订阅直通避免了约 30% 的额外路由决策。

**我们的落地**：Milo（Router）与 Nova（Worker）分离；Inbox→Fast Path→Milo 评估→Ticket→Nova→Pip 交付校验；同线程订阅直通；observe/auto 模式；Ticket 阶段与 Needs you；决策留痕；面板三问。

### 4.5 OpenAI — Codex App Server & Intelligent UI

**《Unlocking the Codex harness: how we built the App Server》**（2026-02-04，Celia Chen）：<https://openai.com/index/unlocking-the-codex-harness/>
- Codex 各端（CLI、IDE、Web、桌面）共用同一个 harness；App Server 是**双向 JSON-RPC**；
- 三个对话原语：**Item**（`item/started` → `item/*/delta` → `item/completed`）、**Turn**（一次用户输入驱动的 Agent 工作单元）、**Thread**（持久化容器，可创建/恢复/分叉/归档）；
- **服务器可在 Agent 需要输入时主动发起请求（例如审批），并暂停该 turn 直到客户端回复**；审批卡的典型选项：允许 / 允许且以后不再询问 / 拒绝；
- Codex Web：浏览器标签页是易失的，**状态和进度在服务端**，用 HTTP + SSE 流式推送，新会话可重连并补齐状态。

**《How we built Intelligent UI in ChatGPT》**（2026-12-18）：<https://openai.com/index/how-we-built-intelligent-ui/>
- 模型输出一种新的响应格式，经**服务端编译器**编译、**客户端运行时**执行、各平台原生渲染器渲染；
- 对比了 Markdown / 预制卡片 / 内联 HTML / Intelligent UI 的取舍：**任意 HTML 太慢、移动端 WebView 重、与聊天体验割裂**；预制卡片遇需求变化就失效。结论是“模型决定用文字还是结构化 UI，**答案在未完成时也可以先有用**”。

**我们的落地**：卡片协议（Item/Turn/Thread 的简化映射；服务器发起审批 `request` 并暂停；回答后恢复）；卡片是有界 schema 的注册表组件，而非任意 HTML；SSE + 服务端持久化 + 重放。

### 4.6 xAI Grok Bot 与 Orca Bots

**Grok Bot 设计（2026-09-03，xAI）**：<https://x.ai/news/designing-grok-bot>（摘要参考 <https://www.aib.vote/en/news/xai-grok-bot-persistent-agents-design>）
- 以 Bot 为第一对象，而非 chat session；**Bot 名册（roster）替代聊天历史侧栏**，快速回答三个问题：这是谁 / 在做什么 / 我需要知道多少；
- 五个可见原语：Bots（持久 Agent，有身份、记忆、运行时、工具）/ Chats / Prompts（可保存为 Skills，或按计划触发为 **Routines**）/ Tools / Artifacts；
- **头像状态承担状态表达**：idle / thinking / working / waiting / blocked / done，用动作而非独立徽标；细节悬停再看；
- **内联卡片与富组件**：对话、系统事件、可交互对象、可视化共享同一条时间线；能用文字就用文字，适合结构化就用卡片；
- **Routines** 可由计划、事件、Webhook、频道消息或另一个 Bot 触发；**工具与 Skills 归账号，记忆与 Routines 归 Bot**；
- Bot 的“电脑”分三层：状态（标题栏图标）、预览（侧栏固定面板，不离开对话）、接管（全屏操作再交还）。

**Orca Bots（orca.dev/docs/bots）**：
- Bot 有名字、目的、记忆、自动化；**Needs you** 聚合需要负责人决策的事项；**Look around** 定时只读巡检，产出建议但不执行写入；工作交给下属 Worker；Home Chat 处理零碎事务，独立 chat 处理长任务；连接器接入 Slack/GitHub/Linear；有 “Who can ask” 控制谁能让 Bot 干活；设置有“Keep computer awake”等边界提示。

**我们的落地**：Bot 名册（Milo / Nova / Pip / Scout）+ 动态头像（六状态映射）；Needs you；Look around（Milo 定时只读巡检收件箱与连接器）；Nova 是 Milo 调度的 Builder；Scout 是 Milo 按需调度的调研 Bot（不拥有连接器特权）；Routines = 定时任务 + Inbox 事件；每个 Bot 独立记忆；连接器按 Agent grants；来源白名单。**这些是设计参考，不复制其商标、文案与素材。**

### 4.7 动态头像开源项目

**首选：open-bot-avatar**（<https://github.com/DominikScholz/open-bot-avatar>，MIT，v0.5.2，约 1.1k stars）
- JSON 规范：一条 `0 0 100 100` 的 SVG 轮廓 + 眼睛位置/间距/大小；零依赖渲染包；
- **六个状态**：`idle / thinking / working / waiting / blocked / done`，另有 `mood: neutral | happy`、鼠标跟随、看向指定点、自定义旋转、体积深度、材质（flat / fluffy / glass）、`renderer: canvas | scene`、`still` 静态帧、`prefers-reduced-motion` 支持；
- 可直接 `mountAvatar(el, opts)`（React 里复制一个小组件）或 `renderAvatarSvg(def, opts)` 输出静态 SVG；图库有几十个造型（猫、兔子、幽灵、火箭、放大镜、咖啡杯、云、嫩芽等）；可生成新造型；
- 来源参考：Orca 的 issue #47808 明确提议用它替换静态 Bot 头像，并记录了六状态映射与体积（**直播渲染约 41 KB gzipped**；该数字来自 issue，我们未独立测量）。

**备选**：
- `zeeli-dev/agent-avatar`（MIT，v0.11.0）：74 个软绒角色、六状态、12 色、单 Web Component、WebGL2，全量约 108 KB gzip；适合列表/大尺寸展示；
- `BoopFace`（MIT，SVG Web Component，30+ 表情、188 皮肤，可被流事件驱动）。

**我们的落地**：锁定 `open-bot-avatar@0.5.2`（vendor 或 pin 版本）；只在名册、聊天头、画布停靠栏三处渲染 4 个头像；降级方案是 `renderAvatarSvg` 静态图 + 状态点。

### 4.8 Composio MCP

文档：<https://docs.composio.dev/docs/composio-connect>、<https://docs.composio.dev/docs/sessions-via-mcp>

- 两种方式：
  1. **Composio Connect**：共享 MCP 端点 `https://connect.composio.dev/mcp`（streamable HTTP），暴露 7 个元工具（`COMPOSIO_SEARCH_TOOLS`、`COMPOSIO_GET_TOOL_SCHEMAS`、`COMPOSIO_MULTI_EXECUTE_TOOL`、`COMPOSIO_MANAGE_CONNECTIONS`、`COMPOSIO_WAIT_FOR_CONNECTIONS`、`COMPOSIO_REMOTE_WORKBENCH`、`COMPOSIO_REMOTE_BASH_TOOL`），可访问 1,500+ 应用；按需 OAuth 授权；部分客户端用 `x-consumer-api-key` 请求头。
  2. **Session MCP（推荐给应用）**：后端用项目 API key 调 `POST https://backend.composio.dev/api/v3.1/tool_router/session`（或 SDK 的 `composio.create(user_id, { mcp: true })`），拿到**专属** `session.mcp.url` 与 `headers`；可用 **direct-tools preset** 只暴露固定工具（如 `GMAIL_FETCH_EMAILS`、`GOOGLECALENDAR_EVENTS_LIST`、`SLACK_SEND_MESSAGE`）；支持 per-user session；凭证通过 `x-api-key` 或 `x-user-api-key` 传递。
- 我们倾向 **Plan A：Session MCP + 固定工具白名单**；**Plan B：Composio Connect + 自建白名单 + 屏蔽 workbench/bash**；**兜底**：本机 mock MCP server（协议、审批、审计、错误路径全跑通），绝不伪造“已接通”。

---

## 5. 产品设计

### 5.1 定位与设计原则

- **定位**：Super Atoms 不是“又一个聊天生成页面”的产品，而是**一张会自己干活的工作台**：左侧导航、中间聊天会话、右侧项目工作区（概要/预览/画布/文件）协同；World Canvas 上有版本、卡片、Bot 和资产节点；连接器是 owner 账号 + 每 Agent 授权，不是某一个 Bot。
- **设计原则**：
  1. **安静默认**：健康状态不占空间；需要你时才出现。
  2. **少打扰**：给用户的消息数与完成任务数的比值是产品指标，而不是 KPI。
  3. **每一步可见**：思考用头像动作表达，细节悬停/展开；审批卡先写“影响范围”。
  4. **可自证**：从聊天、卡片、控制台到 Eval 页，同一套数据源。
  5. **可降级**：任何亮点都有更简单的退路（时间不够时降级而不是删掉核心链路）。

### 5.2 五个支柱

| 支柱 | 对应参考 | 用户看到什么 |
|---|---|---|
| **Build** | Atoms 核心闭环 | 一句话/模板 → 流式步骤（Nova 写文件工具循环）→ 沙箱构建 → 预览（隔离子域）→ 迭代 → 版本树 → 发布公开链接 |
| **Alive** | Anthropic always-on | Inbox、定时任务、Webhook、记忆、策略、发件箱；关闭浏览器后仍在处理事件 |
| **Team** | Super-agent + Grok Bot + Orca Bots | Bot 名册（Milo / Nova / Pip / Scout）+ 动态头像 + Needs you + 工单 + Look around；用户可定义自己的 Agent（6.8）；连接器按 Agent 授权 |
| **Trust** | DeepSeek Eval + 补充 | **Eval 2.0**：评测生成的应用，也评测平台内部的 Agent；评分卡、回归评测集、裁判审计 |
| **Connect** | Composio MCP | Gmail / Calendar / Slack / Notion 等真实工具；owner 连接账号、按 Agent 授权；读自动、写审批；调用可审计 |

### 5.3 演示脚本（约 5 分钟）

| 步 | 操作 | 要展示的点 |
|---|---|---|
| 1 | 打开项目工作台（概要/画布）：团队四个头像（Milo/Nova/Pip/Scout）待机 | 一眼看懂“这是一个四人应用团队 + 可授权连接器的 Agent” |
| 2 | 输入“做一个极简待办清单：可添加、勾选、删除、筛选；数据持久化；中文界面…” | Milo 决策卡（thinking）→ Nova 开工（working，文件工具）→ 构建通过 → Pip 交付自检 n/n（含页面验证）→ 版本 1 卡片；画布出现预览节点 |
| 3 | 在画布上平移/缩放/拖动/聚焦；上传一张素材/调用 AIGC mock | **World Canvas**：版本树、Bot、卡片、预览、资产节点在一起；素材进入画布 |
| 4 | 同一线程追问“主题改绿色，并添加「清除已完成」按钮” | 同线程**订阅直通**（不经过 Milo 评估）→ 版本 2 |
| 5 | 从控制台发送一条噪音 Webhook：“谢谢，很不错” | Milo 评估为 `ignore`，给出理由；没有 Worker 调用、没有通知 |
| 6 | 在团队配置里给 Milo（或任意 Agent）授予 Gmail/Calendar 只读 + Slack 写；新建 Routine：“每天 9:00 读 Gmail/Calendar 做早报并发到 Slack”，点“立即运行” | 该 Agent 仅用 grant 内工具经 **Composio MCP** 读取 → **简报卡片** → **审批卡片**（先列影响范围）→ 批准 → Slack 发送成功卡片 + 审计日志；未授权 Agent 看不到这些工具 |
| 7 | 触发一个需要审批的结构性修改 | Bot 头像变 `waiting`；Needs you 出现；批准后同一工单恢复，版本 3 |
| 8 | 发布 → 无痕窗口打开公开链接 → 交互并刷新 | 公网可用；生成应用数据持久化（按浏览器匿名 `client_id` 隔离，可选共享 code） |
| 9 | 打开 **Eval** 页并运行一个小评测集 | 同时展示产物通过率与 Agent 评分卡（Milo 决策 F1、Nova 首次通过率、Pip 裁判一致率、连接器 grants 硬指标）+ 运行前后 diff |

### 5.4 信息架构

| 页面 | 内容 |
|---|---|
| **全局导航（左）** | 品牌；`首页 / 项目 / 定时 / 智能体 / 技能`；项目列表（可展开会话）；Owner 信息；`智能体` 进入 Bot 配置（模型/工具/连接器 grants），`技能` 进入技能市场/我的技能库 |
| **项目列表 / 项目详情（v0.5）** | 参考 Linear：项目状态/优先级/负责人/标签/Issue 进度；项目详情有 Issue 看板（待办/进行中/待验收/已完成）、依赖 DAG、Issue 抽屉；默认项目 `is_default` |
| **项目工作区（三栏）** | 左：全局导航；中：**聊天会话窗口**（多会话 tab：主聊天/菜单改版/上线前检查，唯一聊天入口）；右：项目 tab **`概要 / 预览 / 画布 / 文件`**（与画布同级；无独立时间线 tab，画布内不聊天、不放代码） |
| **项目概要 tab** | 团队卡片与配置入口、当前项目摘要、Needs you、最近动态 |
| **画布 tab** | **World Canvas**：版本节点、预览缩略图、动态卡片、Bot 停靠栏、信号节点（P1）、**资产节点**（上传/AIGC 图片视频，素材分组）；平移/缩放/拖动/持久化 |
| **文件 tab** | 文件树 + 只读代码（CodeMirror 6 + `@codemirror/merge`，不引 Monaco/Shiki）+ 版本 diff + 构建/验收状态；与画布同级，按版本查看；VSCode 风格只读视图 |
| **预览 tab（v0.5）** | 桌面/手机切换：桌面 1440×900；手机 390×844 + 纯 CSS/SVG 手机模拟框（生产必需，原型 v03 仅切换宽度） |
| **技能（v0.5）** | `技能` 页：技能市场（GitHub 链接，不预下载）+ 我的技能库（安装快照）；Agent 配置勾选技能（ADR-0012 Accepted） |
| **Agent 控制台** | 回答三问：①现在要你做什么（Needs you / 批准 / 回答）②系统健康吗（当前工作、错误、队列、预算（占位））③一件工作的来龙去脉（事件→决策→工单→报告→版本→工具调用） |
| **Eval** | 产物评测 / Agent 评测 两个 tab；评分卡、运行历史与 diff、评测集管理、裁判分歧队列 |
| **连接器** | 工具包列表（Gmail / Calendar / Slack / Notion…）、连接状态、测试连接、授权入口、工具调用审计 |
| **公开页** | 已发布应用直出在短子域 `https://<slug>.alfred-develop.online`；数据持久化经由 `window.atomsdb` SDK；slug 规则见 6.9 |
| **设置 / 团队** | **Provider Registry**（`provider_configs`：adapter/base_url/api_key_ref/capabilities + 每 Agent 模型）；**连接器账号**（owner 级 OAuth）与 **Agent grants**；**Agent 定义与自定义 Bot**（P1）；额度与限额（**占位，不执行**）；AIGC provider 配置 |

---

## 6. 系统架构

### 6.1 架构总览（v0.4）

**形态**：**Python 单服务**（FastAPI：同一进程内挂载 Agno `AgentOS` 运行时机制 + 我们的领域路由/SSE；React 构建产物由同服务托管）+ **同代码库 worker 进程**（**Procrastinate** 任务队列：inbox / 调度 / 构建 / 资产任务 / Eval / outbox / watchdog）+ **构建/验证沙箱**（独立 Deployment：**无数据库权限的 stateless HTTP 内部服务**；Node + Vite 离线依赖 + Chromium + Playwright；无业务密钥）+ PostgreSQL + **本地资产存储（P0：本地目录/共享 PVC；P1 对象存储）**；预览/发布走**隔离子域**。**不引 CompanyOS、不引 Super Agent、不再使用 Go。** 开源栈选型见 ADR-0005、Provider Registry 见 ADR-0006、World Canvas/资产见 ADR-0007、连接器 grants 见 ADR-0008、P0 存储见 ADR-0010。

```
浏览器（React 三栏工作区：左导航 / 中聊天会话 / 右 概要·预览·画布·文件）
   │  HTTP + SSE — 唯一产品契约：/api/* · /api/projects/:id/events
   ▼
┌────────────── Python 单服务（主镜像：web 与 worker 两种进程）──────────────┐
│ api/         FastAPI 路由 · SSE · webhook · 按 Host 提供预览/发布静态产物     │
│              · 资产元数据/签名访问 · provider_configs · connector accounts/grants│
│ domain/      projects · agent_definitions(模板+项目 Agent) · provider_configs │
│              inbox/decisions · tickets · cards/requests · versions/builds/    │
│              artifacts · assets/asset_jobs/canvas_items/version_assets ·     │
│              connector_accounts/agent_tool_grants · conversations/messages ·  │
│              policies · eval 2.0                                              │
│ agent_runtime/  Agno：Agent/Team/Workflow · Skills · MCPTools（按 grant）·    │
│              hooks/guardrails · HITL · sessions/runs/tracing · 共享运行池      │
│ worker/      Procrastinate 任务：Inbox → Milo → Ticket → 构建/资产/Eval → Outbox│
└───────┬──────────────────────────────────┬───────────────────────────────┘
        │ Postgres                         │ worker 调沙箱（内部 HTTP）
        ▼                                  ▼
  PostgreSQL（领域表 + agno_* 运行表）   构建/验证沙箱 Deployment（stateless HTTP；
  + 本地/PVC 资产存储（P0；P1 对象存储）  Node + Vite 离线依赖 + Chromium + Playwright；
                                         无 DB 权限、无密钥、非 root、无外网、超时/配额）
                                          │ 返回 dist + 验证报告（worker 写 artifacts）
                                          ▼
       预览子域 pv-<shortid>.alfred-develop.online / 发布子域 <slug>.alfred-develop.online
       （主服务按 Host 路由提供 dist；独立 origin、CSP、无 owner cookie；见 6.9）
  模型：Provider Registry（Agno 原生 / OpenAILike） · 连接器：owner accounts + per-agent grants · AIGC：media adapter/mock
```

**数据与真相边界**：领域真相在我们的业务表；执行真相在 Agno 的 sessions / runs / traces 表（同库；`tickets` / `assignments` / `requests` 存 `run_id` / `session_id` / `requirement_id` 引用，见 6.8）。**共享运行池**：Agent 是定义（配置行），事件到达才实例化 run；所有用户共用一个 runtime 池，按 `user_id/project_id/agent_id/session_id` 隔离。**为什么是 Python 单服务**：本产品瓶颈在 LLM 与构建/验证，不在 Web 框架吞吐；跨服务的 HITL / 事件 / 事务一致性成本高于语言收益（2026-12-27 决策，见 3）。

### 6.2 核心对象与数据模型（草案）

| 表 | 关键字段 | 说明 |
|---|---|---|
| `projects` | id, name, slug, key, is_default, description, status, priority, tags, owner_token_hash, published_version_id, created_at, updated_at | 项目；匿名访客凭浏览器 token 认领；`key` 用于 Issue 编号（ADR-0011） |
| `issues`（v0.5 / ADR-0011） | id, project_id, number, key, title, description, acceptance_checklist jsonb, status, priority, assignee_type, assignee_agent_id, assignee_owner_token_hash, labels jsonb, estimate, branch, source_ticket_id, created_at, updated_at, completed_at | Linear 风格**项目工作项**；与 `tickets` 并存分工：Issue 回答“交付什么”，Ticket 回答“这次事件执行什么”；Issue 可有多个执行 Ticket，Ticket 的 `issue_id` 可空；`issues.status` 由领域服务按 Ticket/owner 操作汇总 |
| `tickets`（v0.5 / ADR-0011） | id, project_id, issue_id nullable, title, kind, source_type, source_id, decision_id, mandate jsonb, stage, outcome, priority, thread_key, conversation_id, created_at, closed_at | **通用执行订单**：定时/Webhook/聊天/Issue/审批/重试等任一触发都可有 Ticket；`issue_id` 可空；`source_type/source_id` 记录触发；`stage` 为执行阶段；执行产物继续引用 `ticket_id` |
| `issues` ... 详情 | 见 ADR-0011 | Issue 与 Ticket 不是替代关系；Ticket 可创建多个 Issue（`issues.source_ticket_id`），Issue 可派生多个 Ticket（`tickets.issue_id`） |
| `issue_dependencies`（v0.5 / ADR-0011） | issue_id, depends_on_issue_id | 依赖边（DAG）；拒绝环；依赖未完成时 Issue 被阻塞 |
| `conversation_agents`（v0.5） | conversation_id, agent_definition_id | 会话级可调度团队；Milo 固定；只影响该会话调度，不复制 Agent 定义 |
| `skill_catalog` / `owner_skills` / `skill_files` / `agent_skill_bindings`（v0.5 / ADR-0012 Accepted） | 市场链接元数据；owner 技能快照；文本文件（path/content/sha256）；Agent 绑定 | 市场只存 GitHub 链接；安装时抓取技能子目录快照到 DB；运行期 materialize 给 Agno `LocalSkills` |
| `agent_definitions` | id, owner_token_hash, project_id nullable, is_template, template_key, name, role, avatar, instructions, model_config jsonb, tools_whitelist jsonb, skills jsonb, triggers jsonb, revision, created_at | 系统模板（Milo/Nova/Pip/Scout）与项目级 Agent（项目创建时克隆）；用户自定义 P1；模型引用 `provider_configs` |
| `provider_configs` | id, owner_token_hash, adapter, label, base_url, api_key_ref, default_model, params jsonb, capabilities jsonb, enabled | 模型供应商注册表；不存明文 key；Agno 原生 / `OpenAILike` 解析（ADR-0006） |
| `connector_accounts` | id, owner_token_hash, toolkit, external_account_id, display_name, status, scopes jsonb, metadata jsonb | **owner 级**连接器账号；OAuth 一次；不挂项目 |
| `agent_tool_grants` | id, agent_definition_id, connector_account_id, toolkit, tools jsonb, write_policy(approval/deny), enabled | 项目 Agent × owner 账号 × 工具；默认拒绝；写工具默认审批（ADR-0008） |
| `conversations` | id, project_id, title, thread_key, status, last_message_at | 项目级聊天会话（中间多 tab）；消息属于会话 |
| `assets` | id, project_id, kind, source(upload/aigc/app), status, storage_key, mime, bytes, sha256, width, height, duration_ms, meta jsonb, created_by, created_by_agent_id, ticket_id, run_id, archived_at | 资产元数据；文件 P0 在本地/PVC、P1 在对象存储；画布节点只引用（ADR-0010） |
| `asset_jobs` | id, project_id, asset_id, provider_config_id, kind, prompt, params jsonb, status, error, attempts | AIGC/媒体处理异步任务 |
| `canvas_items` | id, project_id, item_type, ref_id, x, y, width, height, z_index, group_id, data jsonb | World Canvas 节点摆放；不存资产二进制 |
| `version_assets` | version_id, asset_id, path, sha256 | 版本资产钉住；发布不受画布删除影响 |
| `versions` | id, project_id, number, parent_version_id, files jsonb（path→content）, entry_file, build_id, artifact_id, summary, eval_score, eval_detail jsonb, ticket_id, created_at | 每个版本的文件树快照 + 构建结果；回滚 = 新版本指向旧内容 |
| `builds` | id, version_id, status(pending/running/passed/failed), error jsonb, log text, started_at, finished_at | 构建任务（worker 通过 Procrastinate 入队并调用沙箱；沙箱不写库，worker 写状态/日志） |
| `artifacts` | id, version_id, files jsonb（dist 路径→内容或对象存储 manifest）, total_bytes, created_at | 构建产物；预览/发布子域按 Host 读取 |
| `inbox_events` | id, project_id, source(chat/schedule/webhook/gmail), external_id, dedupe_key, text, payload, thread_key, status, received_at | 统一收件箱 |
| `decisions` | id, event_id, mode(observe/auto), model, outcome(accept/ignore/stop/would_accept), reason, matched_rule, confidence, needs_approval, latency_ms, tokens | Milo 的准入 Eval 结果 |
| `tickets` | id, project_id, issue_id nullable, title, kind, source_type, source_id, decision_id, mandate jsonb, stage, outcome, priority, thread_key, conversation_id, created_at, closed_at | 工单/通用执行订单；阶段见 6.3；执行产物 `assignments/requests/versions/assets/tool_calls` 继续引用 `ticket_id`（ADR-0011） |
| `assignments` | id, ticket_id, worker, status, attempt, run_id, session_id, started_at, finished_at | Nova 的一次执行；`run_id`/`session_id` 关联 Agno 运行 |
| `cards` | id, project_id, thread_key, kind, state, payload jsonb, request_id, created_at, completed_at | 持久化卡片（可重放） |
| `requests` | id, project_id, ticket_id, kind(approval/question/oauth), payload, status, answered_action, run_id, requirement_id, answered_at | 服务器发起的请求；回答后唤醒工单（`requirement_id` ↔ Agno 暂停态） |
| `messages` | id, project_id, conversation_id, role(user/bot/system), agent, content, card_id, created_at | 会话消息（含 Bot 汇报/卡片引用） |
| `outbox_messages` | id, project_id, channel(ui/composio/email), payload, status, sent_at | 发件箱/通知 |
| `schedules` | id, project_id, cron, timezone, instruction, enabled, next_run_at, last_run_at | 定时任务（Routines） |
| `memory_files` | project_id, bot, name(instructions/notes/progress/reported), content, updated_at | 记忆（项目级 + Bot 级） |
| `policies` | project_id, accept_mode(observe/auto), allowed_sources, daily_token_budget, rules jsonb, paused | 运行策略；“总是允许”规则 |
| `tool_calls`（审计补充） | id, project_id, ticket_id, run_id, agent_definition_id, connector_account_id, tool, args_summary, result_summary, decision, approved_by, ok, created_at | 工具调用审计（含哪条 grant/账号/决定） |
| `llm_calls`（审计补充） | id, project_id, run_id, agent, provider, adapter, model, tokens_in, tokens_out, latency_ms, created_at | 成本与供应商统计（Provider Registry 解析结果） |
| `eval_runs` | id, suite, status, metrics jsonb, provider, model, started_at, finished_at | 评测运行记录 |
| `feedback` | id, project_id, target_type(version/decision/message), target_id, verdict(up/down/override), note, created_at | 人工反馈 → 评测候选 |
| `app_state` | app_slug, client_id, key, value jsonb, updated_at | 生成应用的数据持久化（atomsdb） |

> 注：Agno 管理自己的运行表（sessions / runs / traces / spans / approvals / learning；同库内独立 schema 或前缀 `agno_*`，表名以 Agno 迁移为准）。领域表只保存 `run_id` / `session_id` / `requirement_id` 引用，不手写 Agno 表。

### 6.3 事件生命周期与卡片协议

**事件 → 决策 → 工单 → 交付**

1. 任意来源写入 `inbox_events`（聊天消息、定时任务 tick、Webhook、Composio 轮询）。
2. **Fast Path（代码，零 LLM）**：去重、来源白名单、项目暂停、超长截断、显式/推断标记（来自聊天输入 = 显式；来自计划/事件 = 推断）。日额度/预算字段仅占位，不执行拦截（v0.2.3）。
3. 若 `thread_key` 已有活跃 Ticket → 不经过 Milo，**直送 Nova 下一轮**（订阅直通）。
4. 否则进入 **Milo Eval**（Slow Path）：一次批量评估（可合并多条积压事件）；输出 JSON：`outcome`、`reason`、`matched_rule`、`confidence`、`needs_approval`、`scope`。**显式请求在任何模式下都有效；推断工作只有 `auto` 模式才执行，`observe` 只记 `would_accept`。**
5. `accept` → 建/更新 Ticket（阶段：`queued → working → awaiting_answer / awaiting_review / blocked / failed / done`）；`needs_approval` → 生成 `approval` 请求卡；`ignore` → 记录，不打扰。
6. **Nova（Builder / Agno Agent）** 读取：工单目标 + 验收清单 + 记忆 + 当前版本文件树（必要时截断；Vite starter 模板已预置入口文件）+ 触发事件；用**文件工具**（list / read / write / delete）在草稿区写多文件（token / 工具调用预算仅占位不执行；工程性超时仍生效）；不执行 shell。
7. **构建 + 验证**：草稿落 `versions.files` → worker 通过 Procrastinate 执行 `build_version` → 调用 stateless 沙箱 HTTP（依赖白名单 + 离线 `npm install --ignore-scripts` + `npm run build` + 无头 Chromium 页面验证）→ 沙箱返回 dist 与验证报告；worker 写 `artifacts` / `verifications` 并更新 `builds`，失败写结构化 `error`。**Pip** 跑交付验证：硬规则（8.2）+ 无头 Chromium 页面验证（console / pageerror / 失败请求、DOM 快照、可选截图）+ LLM 清单逐项 judge（带证据）。失败 → 带失败清单回喂 Nova 修复（最多 2 轮）；通过 → 新建 Version → 更新记忆 → Outbox/卡片通知。
8. **Watchdog**（worker 定时巡检）：超时 assignment / 构建 / 页面验证标记 failed 并生成 `system_problem` 卡；可重试。

**工单阶段**（对齐 DeepSeek 原型的可检查定义，先从上往下匹配）：
`delivery_failed`（输入投递失败，重试）→ `awaiting_answer`（有 Attention）→ `awaiting_review`（最新报告为 ready）→ `blocked / failed` → `queued` → `waiting_trigger`（idle）→ `working`。

**卡片协议（服务端驱动 UI）**

- 持久化在 `cards`；通过 SSE 推送事件：`item/started` → `card/updated`（delta，可多次）→ `item/completed`；
- 服务器发起的请求（审批/提问/OAuth）另有 `requests` 行与 `request_id`；**该工单暂停**，直到 `POST /api/v1/requests/{id}/respond`；回答幂等；超时可重新发起；
- 客户端断线/刷新后按项目 ID 拉取卡片与请求状态重放；
- **HITL ↔ 卡片映射（Agno）**：Agno run 因 `requires_confirmation` / `requires_user_input` / `@approval` 暂停时，`agent_runtime` 生成 `requests` 行与 `approval` / `question` 卡（写清 blast radius、evidence、actions；即 Agno 的 `active_requirements` 映射）；用户回答 → `POST /api/v1/requests/{id}/respond`（幂等）→ `continue_run(run_id, requirements)` 恢复**同一个 run**；超时可重新发起；`always_allow` 写入 `policies.rules`，供下一次 run 的 policy 快照使用。
- 卡片类型（有界 schema，非任意 HTML）：
  `approval`、`question`、`preview`、`eval_report`、`connector_auth`、`tool_result`、`schedule_created`、`system_problem`、`suggestion_chips`、`decision`。
- 示例（审批卡，第一行强调影响范围）：

```json
{
  "id": "card_01J...",
  "kind": "approval",
  "state": "pending",
  "request_id": "req_01J...",
  "title": "发送今日简报到 Slack",
  "blast_radius": "将向 #demo 频道发送 1 条消息，包含 3 封未读邮件摘要和 2 个日程",
  "actions": [
    { "id": "approve", "label": "批准", "style": "primary" },
    { "id": "always_allow", "label": "总是允许此类操作" },
    { "id": "deny", "label": "拒绝", "style": "danger" }
  ],
  "evidence": ["tool: GMAIL_FETCH_EMAILS (3 results)", "tool: GOOGLECALENDAR_EVENTS_LIST (2 events)"],
  "created_at": "2026-12-27T09:00:00Z"
}
```

**关键 API（草案）**

| 方法与路径 | 用途 |
|---|---|
| `POST /api/projects`；`GET /api/projects/:id` | 创建/读取项目（匿名 owner token） |
| `GET /api/projects/:id/events` | SSE：卡片/消息/状态/评测流 |
| `POST /api/projects/:id/chat` | 用户消息 → Inbox（explicit） |
| `POST /api/projects/:id/events` | Webhook 来源（带项目 webhook token） |
| `POST /api/v1/requests/:id/respond` | 回答审批/提问/OAuth 卡（幂等） |
| `POST /api/projects/:id/decisions/:id/feedback` | “忽略错了”等用户纠偏 → 评测候选 |
| `POST /api/projects/:id/tickets/:id/stop`｜`retry` | 停止/重试 |
| `POST /api/projects/:id/publish` | 发布当前通过版本 → `projects.published_version_id` + 发布短域 `https://<slug>.alfred-develop.online`（slug 规则见 6.9） |
| `GET /api/projects/:id/versions/:vid/files` | 版本文件树（代码视图） |
| `GET/POST /api/apps/:slug/state`；`GET /sdk.js` | 生成应用数据（`window.atomsdb`） |
| `GET/POST /api/projects/:id/schedules`；`.../run-now` | 定时任务 |
| `GET/PUT /api/projects/:id/policy`、`/memory` | 策略与记忆 |
| `GET /api/connectors`；`POST /api/connectors/test` | owner 连接器账号状态与测试 |
| `GET/POST /api/projects/:id/agents/:agentId/connector-grants` | 每 Agent 连接器工具授权（默认拒绝） |
| `GET /api/eval/summary`；`POST /api/eval/runs`；`GET /api/eval/runs/:id` | Eval 数据与运行 |
| `GET/POST /api/providers`；`POST /api/providers/:id/test`；`PUT /api/settings/llm` | Provider Registry（增删改/测试连接）与每 Agent 模型配置 |
| `GET/POST /api/projects/:id/conversations`；`POST /api/projects/:id/conversations/:cid/messages` | 多会话聊天（中间窗口多 tab） |
| `GET/POST /api/projects/:id/assets`；`GET /api/projects/:id/assets/:aid`；`POST /api/projects/:id/assets/:aid/retry` | 资产上传/元数据/AIGC 任务状态与重试 |
| `GET/PUT /api/projects/:id/canvas` | World Canvas 节点摆放/视口（`canvas_items`） |

### 6.4 Agent 团队

| Bot | 角色 | 默认模型 | 头像（open-bot-avatar 图库） | 记忆 | 工具权限 |
|---|---|---|---|---|---|
| **Milo** | 管家 / Router / Concierge | 由 `provider_configs` 指定（默认 DeepSeek 快速模型） | 咖啡杯（备选：猫） | 偏好、规则、Routines | **默认无工具**；只产出结构化决策与卡片；可按 `agent_tool_grants` 获得连接器只读/审批工具 |
| **Nova** | 编码者 / Builder | 由 `provider_configs` 指定（默认 DeepSeek 较强模型） | 火箭 | 项目事实、设计规范、进度 | 文件工具（list/read/write/delete 草稿）+ Skills（`react-vite-starter` / `tailwind-ui` / `atomsdb`）+ 可选 AIGC 工具（需 grant）；不执行 shell；构建由 builder-sandbox 执行；修复 ≤ 2 轮 |
| **Pip** | 质检与部署 / Verifier & Deployer | 由 `provider_configs` 指定（评审模型） | 放大镜 | 评判标准历史、误判记录 | 只读：硬规则（代码）+ 无头 Chromium 页面验证 + LLM 清单 + 验收/部署前检查（发布动作由 owner 触发） |

- **头像状态由后端事件驱动**：LLM 调用流式期间 `thinking`；Nova 生成/工具执行 `working`；等待批准/回答 `waiting`；异常/超时 `blocked`；交付成功 `done`（带定时庆祝）；空闲 `idle`。
- **Milo 的 Look around**：定时只读巡检（Inbox 的忽略记录、连接器未读摘要、失败的工单），产出建议卡片，不自动执行写入。
- **Agent 间协作**：Milo 分派 Nova；Pip 结果回传；Scout 按需调研；需要连接器时由持有 grant 的 Agent 调工具并把结果交 Milo 汇总；P1 支持“Pip 失败通知 Milo 或另一个 Bot”。内部协作走领域事件/工单，**不经过 A2A**（ADR-0009）。
- **Agno 落地（v0.4.1）**：**四个 Bot（Milo / Nova / Pip / Scout）** 是 `agent_definitions` 的系统模板（instructions / model_config / tools_whitelist / skills / triggers）；创建项目时克隆为项目级 Agent（可覆盖模型、记忆、连接器 grants）；用户可创建自己的 Agent（P1，6.8）。**Scout 保留为调研 Bot，不拥有连接器特权**（ADR-0008）。Agent 对象按定义版本缓存于共享运行池；每次工单 attempt 是一次 Agno run，`run_id` / `session_id` 记入 `assignments`。
- **Agent 间通信边界（ADR-0009）**：内部 Milo/Nova/Pip/Scout 不走 A2A；Agno 提供 AgentOS A2A 接口、`A2AClient`、`RemoteAgent(protocol="a2a")` 与 Agent Card/任务生命周期，但 P0 不启用 `a2a_interface=True`；将来如需对外互操作，只用显式 `A2A(agents=[...])` 白名单 + 鉴权适配，且 A2A task/context 不覆盖领域状态。
- **Bot 名册回答三问**：这是谁（名字 + 头像 + 一句话职责）→ 在做什么（头像动作 + 状态行）→ 需要我知道多少（Needs you 角标 / 悬停详情）。

### 6.5 策略、记忆、权限与安全

- **政策**：`accept_mode`（observe / auto）、`allowed_sources`、项目级暂停照常生效；`daily_token_budget`、并发/每工单工具调用上限等**仅保留字段占位，不执行拦截**（负责人 2026-12-27 决定）。`observe` 下只记录 `would_accept`，适合演示“先观察再放权”。
- **权限**：连接器与 AIGC 工具默认不授予任何 Agent；owner 通过 `agent_tool_grants` 显式授权（读工具在 grant 内自动；**写工具默认必须审批**；“总是允许”写入 `policies.rules`，可撤销；危险/结构性修改标 `needs_approval`）。无 grant 的工具不可见、不可调用。
- **记忆**：四个文件 `instructions.md` / `notes.md` / `progress.md` / `reported.md`（项目级）；Bot 级记忆 P1。组装进上下文时只放摘要 + ID 指针，大内容按需读取（P1 完整 Spill/Chain of Recall）。
- **不可信输入**：Webhook / 邮件 / 事件文本一律视作数据而非指令；Milo 默认无执行权；连接器只能通过 owner 显式 grant 的白名单工具；写入需审批；文档强调提示注入风险与边界。
- **构建沙箱（builder-sandbox）**：独立 Deployment 的 **stateless HTTP 内部服务**（Node + 预装 Vite/React 依赖离线缓存 + Chromium + Playwright）；**无业务密钥、无数据库连接/无 DB 权限、不访问业务 API**；只接收 worker 的内部 HTTP 请求并返回 dist 与验证报告；非 root；CPU/内存/构建超时（默认 120s）；依赖白名单；`npm install --offline --ignore-scripts`；无外网（或受限 egress）；每次临时目录清空；产物文件数/大小上限（见 6.9、ADR-0005）。
- **预览/发布隔离**：预览 `pv-<shortid>.alfred-develop.online`、发布 `<slug>.alfred-develop.online`，都是**独立的单级子域 origin**（因 `*.alfred-develop.online` 通配只覆盖一级）；预览 tab/弹窗 iframe 的 `src` 指向预览子域（允许 scripts/forms/same-origin —— 同的是它自己的应用 origin；**不再用 `srcdoc`**）；World Canvas 节点使用缩略图/poster 而非活 iframe；dashboard 只用 host-only token/cookie（禁止共享 `.alfred-develop.online` cookie）；应用 origin 无 owner API 权限；`atomsdb` 走 `client_id`（localStorage）+ 同源 `/api/apps/:slug/state`；预览与发布命名空间隔离。
- **自定义 Agent 隔离**：定义/记忆/工具/连接器按租户隔离，详见 6.8。
- **资产安全**：上传 MIME 白名单；拒绝 SVG/HTML/脚本；图片重编码/去 EXIF；单文件/总大小限制；媒体文件进私有资产存储（P0 本地/PVC、P1 对象存储）；不把资产二进制写进 Postgres/JSONB；发布时烘焙进应用 dist（`version_assets` 钉住）；删除画布节点不删资产，被引用资产只能归档。
- **`atomsdb`**：生成应用通过 `window.atomsdb.get/set` 读写数据；SDK 在浏览器生成匿名 `client_id` 存 localStorage；后端按 `(slug, client_id, key)` 存储；默认每个浏览器独立持久化（避免公众共享数据），P1 可加共享 space code。演示：新增待办 → 刷新/重开页面仍在。
- **限额与成本（占位，不实现）**：负责人 2026-12-27 决定——预算与限额仅保留字段/设置入口占位；本轮不实现每 IP 限流、每日 token 预算拦截、并发与调用次数强制上限（§12 有残余风险说明）。`llm_calls` 照常记账；key 只在服务端环境变量/secret，管理端只显示后四位。
- **公开演示边界**：连接器/Composio、AIGC、定时器与 owner 设置**只对 owner 生效**；已发布应用/匿名访客不可使用；匿名访客只能创建、预览、发布自己的项目。

### 6.6 模型供应商：Provider Registry（v0.4）

**目标**：不再固定 DeepSeek / opencode / openrouter 三渠道，也不为每个供应商写 `Literal`/if 分支；用 `provider_configs` 注册任意供应商，优先 Agno 原生适配，OpenAI-compatible 全部走 `OpenAILike`。**不引入 Pi（TS 生态）与 LiteLLM**（ADR-0006）。

| 配置层 | 字段 / 行为 |
|---|---|
| `provider_configs`（owner 级） | `id, owner_token_hash, adapter, label, base_url, api_key_ref, default_model, params jsonb, capabilities jsonb, enabled` |
| `AgentModelConfig` | `{ provider_config_id, model, params }`；每个项目 Agent 可覆盖；不存 provider key |
| 适配解析 | `agent_runtime/models.py`：adapter 命中 Agno 原生类（DeepSeek / OpenRouter / OpenAI / Anthropic / Google / Groq / Mistral / Ollama 等）直接构造；其他 OpenAI-compatible → `OpenAILike(id, base_url, api_key)`；私有协议才写薄适配器 |
| 密钥 | `api_key_ref` 只存 Secret/环境变量名；真实 key 不落库、不写日志/UI 明文；设置页显示已配置/后四位 |
| 能力校验 | `capabilities` 声明 tool_calling / structured_output / streaming / vision；运行前检查，不满足显式失败并出 `system_problem` 卡 |
| 测试连接 | `POST /api/providers/:id/test` 发最小请求；失败给具体错误；不自动切换模型 |
| 默认 | 开发期默认 DeepSeek 原生配置（环境变量）；其他供应商真实配置验收阶段补；Milo/Pip 与 Nova 可用不同模型 |

**流程**：设置页新增/编辑 provider（adapter、base_url、`api_key_ref`、默认模型）→ 测试连接 → 团队/Bot 配置选择 provider_config + model → `agent_runtime` 解析并缓存 Agent；`llm_calls` 记录 adapter/model/tokens/latency/capability。失败策略：429/5xx/超时有限重试；P1 可装备用 provider；Eval 记录所用 provider/model，不跨模型直接比较。配置后置：真实 key/base URL/模型 ID 在验收阶段补；开发期用默认 DeepSeek + 单测/mock。

### 6.7 连接器：owner 账号 + 每 Agent 授权（v0.4）

**原则**：连接器是 owner 的资源，不是某个 Bot 的身份；**Scout 保留为调研 Bot，但仍按同一授权规则、无连接器特权**。owner 连接一次账号，在团队配置里给每个项目 Agent 授权具体工具；默认拒绝；写工具默认审批（ADR-0008）。

| 对象 | 归属 / 字段 | 说明 |
|---|---|---|
| `connector_accounts` | owner（`owner_token_hash`）：`toolkit, external_account_id, display_name, status, scopes, metadata` | OAuth/Composio 账号一次连接；不挂项目；多个项目 Agent 可按授权复用；不存明文 token |
| `agent_tool_grants` | 项目 Agent：`agent_definition_id, connector_account_id, toolkit, tools jsonb, write_policy(approval/deny), enabled` | 授权某 Agent 使用某账号的某些工具；唯一约束；默认无行 = 无权限 |
| 运行时 | `agent_runtime/mcp.py` 按 grant 构造 `MCPTools`（`include_tools`、对应账号 `header_provider`、`timeout_seconds`、`tool_name_prefix`） | 无 grant 不构造工具；多账号分别构造；run 结束 `close()` |

- **OAuth 流程**：owner 在连接器页发起 OAuth（或 `connector_auth` 卡片）→ 更新 `connector_accounts`；**授权工具仍由 owner 在 Bot 配置中勾选**，Agent 不能自授权/读凭据。
- **Plan A（默认）**：Composio 项目 API key 创建 owner session（`user_id` 对应该 owner 账号，`mcp: true`，direct-tools）→ `session.mcp.url + headers` → Agno `MCPTools`；写工具 `requires_confirmation=True` → HITL/卡片（6.3）；tool hook 写 `tool_calls`（agent_definition_id、connector_account_id、decision、approved_by）。
- **Plan B / 兜底**：Composio Connect 强制白名单并禁止 workbench/bash；开发期仓库内 `mock-mcp` 同协议（Gmail/Calendar/Slack 模拟工具），真实 key/OAuth 验收阶段补。
- **P0 工具示例**：`GMAIL_FETCH_EMAILS`（读）、`GOOGLECALENDAR_EVENTS_LIST`（读）、`SLACK_SEND_MESSAGE`（写，需审批）；`NOTION_CREATE_PAGE`（写）P1。
- **演示链路**：团队 → 给 Milo（或任意 Agent）授予 Gmail/Calendar 只读 + Slack 写 → Routine/手动触发 → 该 Agent 读取 → 简报卡片 → 审批卡片（写明收件频道与范围）→ 批准 → Slack 发送 → `tool_calls` 审计；未授权 Agent 看不到这些工具。
- **安全**：key 仅服务端；连接器只对 owner 生效，匿名访客与已发布应用不可使用；OAuth 账号与工具授权分离；不记录 OAuth token（Composio 持有）；超时/错误作为 `system_problem` 卡片；每工单工具调用上限占位（6.5）。
- **配置后置**：Composio Project API key、OAuth、演示账号在验收阶段提供；开发期 mock MCP 走通授权/白名单/审批/审计/错误路径，文档如实标注 mock/真实接通。

### 6.8 Agno 引入边界与运行时契约（v0.2 新增）

**决定**：引入 Agno 的 **SDK 执行层 + AgentOS 运行时机制**；不引入 **CompanyOS**（Goal / Source / Routine / Project / Task 任务流）和 **Super Agent（OSManager）**。

| 用 Agno 的 | 自建（领域层，产品真相） |
|---|---|
| Agent / Team / Workflow 循环、工具调用、Skills（Anthropic Agent Skills 规范）、MCPTools、hooks、guardrails、structured output、HITL（requirements / `continue_run`）、sessions / runs / traces 持久化、eval runner、可选 AgentOS 路由与调试控制台 | projects、匿名 owner token、**agent_definitions（系统模板 + 项目 Agent + 用户自定义）与 ACL**、**provider_configs（Provider Registry）**、inbox / decisions、Milo Eval、tickets / assignments、cards / requests（产品契约）、versions / builds / artifacts / publish、**assets / asset_jobs / canvas_items / version_assets**、**connector_accounts / agent_tool_grants**、policies / budgets、memory 四文件、schedules / outbox、**conversations / messages**、Eval 2.0 套件与门禁、atomsdb、画布 / 名册 / 头像 |

**不引 CompanyOS / Super Agent 的理由**（2026-12-27 评估，核对 `agno` GitHub main 源码）：
- CompanyOS 是「AI 公司任务流」：Goal → Source（`git/github/markdown/website/slack`）→ Routine（`scan-sources/propose-task`、auto_accept）→ Project → Task（6 个固定状态）。与我们的 Inbox / Milo / Ticket / Card / Version 重叠但不兼容：缺 chat / webhook / schedule tick / Composio 输入源；Task 无卡片、版本、构建产物、Eval 决策；身份依赖 AgentOS 用户目录 / 服务账号 / 权限（我们是匿名 token）。
- 体量与变动：`agno/company/` 及其路由 / DB / tools 约 **48 个核心文件、~2.7 万行**（2026-12-27 读 main 按字节估算，仅作量级），另有 68 个 company 相关测试文件；3.2→3.3 仍在改字段与迁移。二开等于接手一个高频变动的子系统，而我们真正需要的（任务状态机、调度、卡片）大部分仍要自己写。
- Super Agent 是 AgentOS 平台的运维型 agent（检查组件、Platform Builder 建 agent、管理 CompanyOS 任务、主动汇报），不是产品里的 Milo。将来可作可选彩蛋（例如“让管家帮你新建一个 Bot”），不作为架构依赖。

**模块边界（单服务内，见 6.1）**：
- `app/api/`：FastAPI 路由、SSE、webhook、按 Host 提供预览/发布静态文件。**唯一前端契约**；AgentOS 的 HTTP 路由只作内部/调试入口。
- `app/domain/`：表与迁移、repo、状态机、cards/requests、policy、versions/builds、assets/canvas/asset_jobs、connectors/grants、provider_configs、eval 2.0。
- `app/agent_runtime/`：`factory.py`（项目 Agent + 定义 → Agno Agent，按 `(agent_id, revision, model_config, grants_revision)` 缓存）、`dispatch.py`（`run` / `continue_run` / `cancel`）、`events.py`（Agno RunEvent → 领域事件 + 头像状态）、`hitl.py`（`active_requirements` ↔ `requests`/`cards`）、`mcp.py`（按 `agent_tool_grants` 构造 Composio `MCPTools`）、`models.py`（Provider Registry → Agno 模型）、`skills/`（`LocalSkills`）。
- `app/worker/`：**Procrastinate**（Postgres 队列，ADR-0005）承载的任务：Inbox consumer（FastPath → Milo → Ticket 调度）、`build_version`、`asset_job`（上传处理/AIGC）、`run_eval`、outbox、watchdog 与周期扫描（schedules → inbox）；与 API 同镜像，`python -m app.worker`。**我们自己的 Inbox/worker 是唯一调度路径**；不启用 Agno 的 scheduler / CompanyOS。任务至少一次投递，必须按幂等键设计。
- `builder_sandbox/`：独立 Deployment 的 **stateless HTTP 内部服务**（Node + Vite 离线依赖 + Chromium + Playwright）；worker 通过内部 HTTP 提交文件树/限制并接收 dist 与验证报告；**无数据库连接、无 DB 权限、无业务密钥、不访问业务 API**；worker 负责写 `builds` / `artifacts` 与调用 `build_version` 任务。

**运行时与多租户隔离（共享池）**：
- Agent 是定义（配置行），run 是执行单元；空闲时没有常驻 Agent 进程；「持久 / always-on」= 定义 + 记忆 + 触发器（schedules / webhook / inbox）在库，事件来了才唤醒 run。
- `agent_definitions`：`id, owner_token_hash, project_id nullable, is_template, template_key, name, role, avatar, instructions, model_config, tools_whitelist, skills, triggers, revision`。系统模板为 **Milo / Nova / Pip / Scout**（Scout 为调研 Bot，非 Connector Bot）；创建项目时克隆为项目级 Agent；用户可创建自己的 Agent（**最小形态 P1**，负责人 2026-12-27 定）。自定义 Agent 仅 owner 的触发器可派发（领域层 ACL + 运行时校验 owner 绑定）。
- 共享运行池：所有用户共用同一进程池；每次 run 的上下文按 `(user_id/project_id, agent_id, session_id)` 构建；Agno 学习/记忆命名空间按租户/项目隔离（**禁用 `namespace="global"` 这类共享命名空间**）；工具/连接器只按 `agent_tool_grants` 构造；token 预算/并发上限等配额仅占位（v0.2.3，不执行）；必须有跨租户越权测试（A 的 token 读不到 B 的 run / session / memory / asset）。
- 专属计算只在需要常驻有状态沙箱 / 特殊权限 / SLA 时再谈；不在本轮。
- **持久化**：Agno sessions / runs / traces / approvals 存在同库的 `agno_*` 表（由 Agno 迁移管理，见 6.2 注）；领域表用 `run_id` / `session_id` / `requirement_id` 关联。HITL 映射见 6.3；回答幂等；重启后恢复需同 DB 与 session_id（spike 验证）。

**Spike 清单（T0，必须先过）**：
1. `AgentOS(...).get_app()` + 自定义 FastAPI 路由 / SSE 共存；dev 关闭其鉴权时，我们的匿名 token 中间件不冲突；
2. HITL：`requires_confirmation` 工具 → run 暂停 → 杀进程 → 新进程 `continue_run(run_id, session_id, requirements)` 成功且事件完整；
3. `Skills + LocalSkills` 在 DeepSeek 下：技能目录注入 + `get_skill_instructions` 可用；`output_schema` JSON 稳定；
4. `MCPTools(streamable-http)` 接 mock MCP（同协议）：`include_tools`、`header_provider`、tool hook 审计、关闭连接；Composio 真实账号验收阶段再验；
5. 动态实例化用户自定义 Agent 的路径（AgentOS 路由 vs SDK 直调，二者边界相同）；
6. 版本锁定 `agno>=3.3.6,<3.4`；`AGNO_TELEMETRY=false`；`agno_*` 迁移与我们的迁移互不干扰。
7. **Procrastinate**：异步任务、重试、锁、周期任务；独立 schema 迁移与 Alembic 共存；与 API/Agno 同镜像启动 worker（`python -m app.worker`）；T0 不通过则按 ADR-0005 降级。
8. **`builder-sandbox` stateless HTTP**：离线 Vite 构建返回 dist、Playwright 页面验证报告；无数据库连接/无密钥/无外网确认；worker 写 artifacts。
9. **前端开源栈**：shadcn/ui + AI Elements 在 Vite + React 19（无 Next.js / AI SDK 运行时依赖）下可用；`@xyflow/react` 画布自定义节点（含资产节点）+ 截图/缩略图 + 预览弹窗；`open-bot-avatar` 封装。
10. **Provider Registry**：`provider_configs` + Agno 原生 / `OpenAILike` 解析、能力校验、测试连接、密钥引用、缺失依赖报错。
11. **连接器 grants**：owner `connector_accounts` + 项目 Agent `agent_tool_grants`、无 grant 不构造 MCPTools、写工具审批、审计字段。
12. **资产/画布**：上传/P0 本地或共享 PVC 资产存储（P1 对象存储）、`asset_jobs`（mock AIGC）、`canvas_items`、版本引用 `version_assets`；上传安全与删除/归档规则（ADR-0010）。
13. **工作区原型**：左导航 / 中聊天会话 / 右项目 `概要·预览·画布·文件`；无独立时间线 tab；画布内不放聊天/代码；文件 tab 可切换与 diff。

### 6.9 Builder 生成与预览管线（v0.2 新增）

**产物形态**：**多文件前端工程**（starter：Vite + React + TypeScript + Tailwind；依赖白名单，未在清单内的包直接拒绝；Nova 主要修改 `src/`，可增删文件）。每个 Version 保存完整源文件树（`versions.files`）与构建产物（`artifacts`）；`entry_file` 默认 `dist/index.html`（构建入口 `index.html`）。

**流水线（一次工单 attempt）**：
1. **草稿**：Nova（Agno Agent，文件工具 + Skills：`react-vite-starter` / `tailwind-ui` / `atomsdb`）写草稿文件；增量落 `versions.files`；工程性超时生效；token / 工具调用预算仅占位（v0.2.3，不执行）。
2. **构建**：`build_version`（Procrastinate 任务）→ worker 调用 **stateless 沙箱 HTTP**：依赖白名单校验 → `npm install --offline --ignore-scripts` → `npm run build`（120s 超时、CPU/内存限额、非 root、无外网、无密钥）→ 沙箱返回 dist 与构建日志；worker 写 `artifacts` 并置 `builds.status=passed`；失败写结构化 `error`。沙箱不读写数据库。
3. **修复**：构建失败 → 结构化错误回喂 Nova（最多 2 轮）；仍失败 → 交付 warning 卡（`system_problem`）并记录 eval。
4. **验证（Pip）**：硬规则（8.2）+ 沙箱内 Playwright 无头 Chromium 打开构建产物：console / pageerror / 失败请求、DOM 快照、可选截图（回传 worker）；LLM 清单逐项 pass/fail + 证据。失败 → Nova 修复（≤ 2 轮）；通过 → `preview` / `eval_report` 卡片。
5. **预览**：`https://pv-<shortid>.alfred-develop.online/`（单级子域；`shortid` 随机不可枚举；每版本独立 origin；T0 验证通配证书覆盖）。
6. **发布**：`projects.published_version_id` 指向通过版本；发布短域 `https://<slug>.alfred-develop.online` 直接服务 dist；`atomsdb` SDK 在 `index.html` 注入（同源 `/api/apps/:slug/state` + 客户端 `client_id`）。

**发布 URL 与 slug 规则（2026-12-27 已确认）**：

| 用途 | URL | 说明 |
|---|---|---|
| 工作台 / API | `https://super-atoms.alfred-develop.online` | 只此域有 owner token / cookie（host-only）；SSE 与 API |
| 已发布应用（推荐） | `https://<slug>.alfred-develop.online` | 用户选的短 slug，例如 `todo.alfred-develop.online`；全局唯一 |
| 预览（推荐） | `https://pv-<shortid>.alfred-develop.online` | 每版本一个随机短 id；不可枚举；和发布数据隔离 |
| 备选（不推荐） | `https://super-atoms.alfred-develop.online/s/<slug>` | 与工作台同源：生成的 JS 能读同源 localStorage（含 owner token）；iframe 若为安全去 `allow-same-origin` 又拿不到 localStorage，atomsdb `client_id` 失效 |

- **为什么用子域**：① 独立 origin 做隔离，cookie / localStorage / service worker 全不共享，owner token 不会被生成应用脚本读到；② iframe 内 `allow-same-origin` 只同到应用自己的 origin，localStorage 可用、atomsdb 同源调用，不用跨域/CORS；③ 短链更像发布产品（Atoms 发布域也是子域）；④ 路径方案把 dashboard 与任意用户代码放同一源，是安全倒退。
- **通配证书限制**：`*.alfred-develop.online` 只匹配一级子域，`<slug>.alfred-develop.online`、`pv-xxx.alfred-develop.online` 可用；**不能**用 `<ver>.preview.alfred-develop.online` 或 `<slug>.pub.alfred-develop.online`（两级，证书不覆盖）。T0 用 `hello.alfred-develop.online` 与 `pv-test.alfred-develop.online` 实测 HTTPS。
- **slug 规则**：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 字符，小写字母/数字/连字符，不能首尾连字符）；保留词：`www, app, api, admin, super-atoms, auth, docs, help, status, assets, static, cdn, mail, preview, pv`；`pv-` 前缀保留给预览；全局唯一；修改 slug 后旧链 404（如实写文档）。
- **Host 路由**：主服务按 `Host` 分流：dashboard → 工作台/API/SSE；`pv-<id>` → 该版本 dist + 预览命名空间 data；`<slug>` → 已发布 dist + 该 slug 的 `/api/apps/:slug/state`（同源）。应用域不带 owner cookie；响应带 CSP（`connect-src 'self'` 等）；预览可被 owner 删除/过期。
- **atomsdb**：应用内 `window.atomsdb` 走自身 origin 的 `/api/apps/:namespace/state`；预览用 `pv-<id>` 命名空间，不污染已发布数据；发布用 `<slug>`。

**默认限制（工程性保护照常，T0 后校准）**：依赖白名单（`react`、`react-dom`、`vite`、`@vitejs/plugin-react`、`typescript`、`tailwindcss`、`postcss`、`autoprefixer`、`lucide-react`、`clsx`）；源文件 ≤ 200 个 / ≤ 2 MB；dist ≤ 10 MB / ≤ 500 文件；构建 120s；每 attempt 1 次构建 + ≤ 2 轮修复。**产品级预算/配额（Nova 每轮工具调用与 token 上限、并发等）仅占位不执行**（v0.2.3）。

**资产引用**：Nova 可用 `use_asset(asset_id, target_path)` 把画布资产复制/烘焙进构建输入；构建产物与 `version_assets` 记录 path/sha256；发布后不依赖画布节点存活。

**回退（写在明处）**：
- builder Deployment 未按时就绪 → 在 worker 容器内以**无密钥子进程**跑同一构建（安全降级，文档写明）；
- 构建 / 页面验证彻底阻塞 → **静态多文件、无构建**（`index.html` + `styles.css` + `app.js`）兜底；
- 预览 / 发布子域 TLS / Ingress 不通 → 主域 path 路由 `https://super-atoms.alfred-develop.online/s/<slug>` + iframe `sandbox`（无 `allow-same-origin`）+ 文档写明安全与 atomsdb 限制。

### 6.10 World Canvas、资产节点与 AIGC（v0.4 新增）

**定位**：**World Canvas 是唯一无限画布**；保留项目工作世界的版本/预览/卡片/Bot/信号节点，同时把**上传图片/视频**与 **AIGC 生成的图片/视频**作为资产节点并入同一张画布。**不做第二个资产画布**（ADR-0007）。

| 对象 / 概念 | 责任 | 关键约束 |
|---|---|---|
| `assets` | 资产本体元数据（kind/source/status/storage_key/mime/bytes/sha256/宽高/时长/来源/ticket/run） | 文件 P0 在本地/PVC、P1 在对象存储；Postgres 只存元数据；不把二进制塞 JSONB（ADR-0010） |
| `asset_jobs` | 上传处理与 AIGC 生成异步任务（queued/running/succeeded/failed/cancelled） | 视频等长任务不阻塞 Agent run；可重试/取消；失败不伪装 ready |
| `canvas_items` | 画布节点摆放（item_type/ref_id/x/y/w/h/z/group） | 删除节点只删摆放，不删资产；与资产本体解耦 |
| `version_assets` | 版本引用资产的 path/sha256 | 发布版本烘焙进 dist；画布删除不影响已发布版本；被引用资产只能归档 |
| `asset` 节点 | 图片缩略图 / 视频 poster / 生成中状态 / 失败重试 | 节点内不放活视频/iframe；懒加载；画布素材框可分组 |
| AIGC 工具 | `generate_image` / `generate_video` 等，作为 Agent 工具 grant | 任何被授权 Agent 可用，不设专用 AIGC Bot；工具调用创建 `asset_jobs`；开发期 mock adapter |
| 资产存储（P0 / P1） | P0：`AssetStore` 的 `LocalDirAssetStore`（`DATA_DIR` / 共享 PVC）；P1：S3-compatible（MinIO/平台 bucket） | P0 不部署对象存储；跨 Pod 必须共享 PVC 或单副本；P1 只换实现，API/表不变（ADR-0010） |

**资产进入交付**：上传/AIGC 完成 → `assets.status=ready` → SSE 更新画布节点 → Nova 通过 `use_asset` 引用（或用户选择）→ worker 在构建输入中烘焙 `public/assets/...` → `artifacts` + `version_assets` → 发布后应用从自身 dist 提供，不依赖画布会话。**上传安全**：MIME 白名单、拒绝 SVG/HTML/脚本、图片重编码/去 EXIF、大小/数量限制、路径规范化；单文件/总量 T0 校准；产品级限额仍占位。

---

## 7. 前端设计

### 7.1 工作区布局与 World Canvas（v0.4）

**布局**：三栏，**左全局导航 / 中聊天会话 / 右项目工作区**。右工作区 tab 为 **`概要 / 预览 / 画布 / 文件`**，四者平级；**没有独立“时间线”tab**；**画布内不聊天、不放代码编辑器**；聊天只在中间窗口。左侧全局导航的 `首页` 与右侧项目 `概要` 是两个不同层级入口。

| 区域 | 内容 | 约束 |
|---|---|---|
| 左全局导航 | 品牌；`首页 / 项目 / 定时 / 智能体 / 技能`；项目列表（可展开会话）；Owner 信息 | `智能体` 进入 Bot 配置（模型/工具/连接器 grants）；`技能` 进入技能市场/我的技能库 |
| 中聊天会话 | 项目级会话 tab（主聊天 / 菜单改版 / 上线前检查）、消息流、Nova 步骤、内联卡片、建议 chips、输入（附件/停止/发送） | **唯一聊天入口**；多会话属于同一项目；不是“时间线 tab” |
| 右·概要 | 团队卡片与配置、当前项目摘要、Needs you、最近动态 | 项目摘要视图，不替代画布 |
| 右·预览 | 当前/选中版本 iframe（`pv-*` 子域）、版本选择、全屏、桌面/手机切换 | 不嵌 owner token；不用 `srcdoc`；手机模式 390×844 + 纯 CSS/SVG 手机框（ADR-0013 Accepted） |
| 右·画布 | **World Canvas**：版本、预览缩略图、卡片、Bot 停靠栏、信号（P1）、**资产节点**（图片/视频/poster；上传与 AIGC） | 画布内不聊天/不放代码；节点内不放活 iframe；位置存 `canvas_items`；降级列表 |
| 右·文件 | 文件树 + 只读代码（CodeMirror 6 + `@codemirror/merge`）+ `v1→v2` diff + 构建/验收状态 | 与画布同级；不嵌在画布；版本文件不可变；不引 Monaco/Shiki；不做 minimap（ADR-0013 Accepted） |

**World Canvas 具体约定**：

- **节点**：版本节点（版本号、摘要、自检分、缩略图）；预览节点（Playwright 缩略图，点击打开预览 tab/弹窗）；Bot 停靠栏（Milo/Nova/Pip/Scout 四头像 + 状态）；卡片节点（审批/提问/评测/工具结果/系统问题）；信号节点（P1：收件箱/定时/连接器）；**资产节点**（`asset`：图片/视频缩略图或 poster、生成中占位、失败/重试、来源标记，可放入素材分组）。
- **连线**：版本谱系（v1 → v2、回滚/分支）；卡片 ↔ 工单/版本；Bot ↔ 当前工作节点；资产 ↔ 引用它的版本（可选）。
- **交互**：拖拽平移、滚轮/双指/按钮缩放（25%–200%）、适应视图、节点拖动并持久化、单击聚焦、小地图（P1）、键盘快捷键、URL 记住视口；缩放/平移时 `transform` 在主线程之外，不重渲染 React 节点。
- **性能**：`@xyflow/react`（MIT，v13.1.x，ADR-0005）：`onlyRenderVisibleElements`；节点内**不放活 iframe/视频**——用缩略图/poster，完整交互在预览 tab/弹窗；媒体懒加载；拖拽结束再持久化。
- **响应式**：< 1024px 降级为 tab/单栏（聊天/工作区切换）；画布降级为列表视图（版本/资产/卡片）；触屏支持双指缩放。
- **降级**：`@xyflow/react` 不可用/性能不足 → 列表视图，卡片与协议不受影响。**T+10 / T+14 为检查点。**

### 7.2 动态卡片

- **协议**：见 6.3；前端 `CardRegistry` 按 `kind` 映射到 React 组件；有界 schema；流式 `delta` 更新；状态 `pending → answered / expired / cancelled`；回答幂等。
- **UI 组件来源（v0.3）**：shadcn/ui + **shadcn AI Elements**（MIT，复制式）提供 Chat、Message、Tool、Confirmation、Questionnaire、File Tree、Trace / Test Results、Suggestion、Prompt Input 等外观与交互模式；映射见 ADR-0005。**不引 Generative UI DSL**，卡片协议与字段校验自建。
- **类型**：`approval`（第一行影响范围 + 允许/总是允许/拒绝）、`question`（单选/多选/自由文本）、`preview`（版本 + 自检分 + 操作）、`eval_report`（清单逐项 + 证据）、`connector_auth`（OAuth 链接 + 等待）、`tool_result`、`schedule_created`、`system_problem`、`suggestion_chips`、`decision`。
- **体验**：卡片带弹簧入场、待处理呼吸、完成后收起到会话流/卡片历史（不是独立时间线）；Bot 头像同步状态（审批 → waiting → 批准 → working → done）；卡片可钉到画布；键盘可达（Tab/Enter/Esc）。
- **参考映射**：Codex App Server 的 Item/Turn/Thread 与“服务器发起请求并暂停”；OpenAI Intelligent UI 的“有界卡片优先、流式可用、任意 HTML 只用于真正的产物”。

### 7.3 Bot 名册与动态头像

- 名册显示 **Milo / Nova / Pip / Scout** 四个 Bot（Scout 为调研 Bot，非 Connector Bot）；每个 Bot 显示头像、名字、当前动作（悬停/展开）；Needs you 角标；点击进入 Bot 的 Home / 项目对话。
- 使用 **open-bot-avatar**：状态映射见 6.4；`followPointer` 仅在聊天头与大图开启；列表用小尺寸（≤32px）关闭跟随；`prefers-reduced-motion` 时静态；加载失败回退 `renderAvatarSvg`。
- 视觉基调：暖白纸感背景 + 深色墨线 + 橙/绿强调（不照抄 Atoms 资产）；画布为浅网格/点阵，卡片为纸片或轻拟物；头像的毛绒/玻璃材质只在焦点处开启（性能）。

### 7.4 设计语言与无障碍

- 统一 spacing / 圆角 / 阴影 token；所有按钮与卡片有 focus ring；对比度达标；
- 状态不只用颜色表达（头像动作 + 文案 + 图标）；
- 所有长任务都有停止/重试与取消入口；错误展示可操作的原因；
- 响应式：桌面三栏（左导航/聊天/工作区），平板两栏，手机单栏 + tab（含文件 tab 与画布列表降级）；
- 文案默认中文（界面语言），技术术语保留英文原名。

---

## 8. Eval 2.0 — 对产物负责，也对 Agent 负责

> 核心理念：Eval 不是最后打分的一个 tab，而是**平台质量系统**：它既判定“用户拿到的东西好不好”，也判定“平台里每一个做判断/做交付/调工具的 Agent 是否可靠”。任何 prompt、policy、rubric、模型或连接器的改动，都必须过回归评测才能生效。

### 8.1 为什么需要“双层 Eval”

- 只评产物：无法发现 Milo 把噪音当需求（浪费 Worker 与用户注意力）、Pip 把坏版本判通过（假阳性）、被授权连接器的 Agent 选错/越权调用工具。
- 只评 Agent：会脱离用户真正拿到的结果。
- **双轨**：产物 Eval 的每条结果、用户反馈、修复/重试事件都回喂给 Agent Eval；Agent Eval 的结论反过来调整 policy 与 prompt。

### 8.2 第一层：产物评测（Artifact Eval）

| 层 | 内容 | 输出 |
|---|---|---|
| 硬规则（代码，不可被 LLM 推翻） | 文件树 / manifest 合规（入口存在、依赖在白名单、无密钥/外链脚本）、**构建通过**（`builds.status=passed`）、`viewport`、dist 体积/文件数上限、必要的 `atomsdb` 接入检查 | 失败列表；硬失败必进修复 |
| 清单（LLM 裁判） | 从工单 + 用户诉求生成 3–5 条验收项，逐项 pass/fail 并**给出证据**（选择器 / DOM 片段 / 行为描述）；不确定可标 uncertain | 通过率（自检 n/n）+ 证据 |
| 页面验证（无头浏览器） | 无头 Chromium 打开预览：加载成功、console / `pageerror` / 失败请求清单、DOM 快照（可选截图）；交互冒烟 P1 | 运行时错误列表；触发修复 |
| 修复回路 | 失败 → 带失败清单回喂 Nova 修复（最多 2 轮）；仍失败 → 交付但标警告卡，并进入裁判分歧候选 | 修复轮数 |
| 人工反馈 | 版本卡 👍/👎 / “报告问题” | 进入分歧队列 / 评测候选集 |

### 8.3 第二层：Agent 评测（Agent Eval）

| Agent | 评测对象 | 数据集 / 方法 | 指标（★ = 硬指标） | 触发时机 |
|---|---|---|---|---|
| **Milo**（Router/Concierge） | 准入决策 + 对话回复 | `triage-20`（20 条带标答事件：8 该接 / 12 噪音；含 3 条提示注入/越权）；`concierge-8`（8 段脚本对话） | 精确率 / 召回率 / F1；误接率（白跑 Nova）；漏接率；★**显式请求遵守率 = 100%**；注意力成本（打扰消息数 / 完成任务数）；延迟；tokens | policy / prompt / 模型变更时；线上抽样 |
| **Nova**（Builder） | 生成版本质量 | `build-5`（5 个任务 × 清单 + 构建/页面验证）；线上每版本自动记账 | 首次通过率；构建通过率；页面验证通过率；修复轮数；★**回归率**（新版本不得破坏旧版本已通过的清单项）；耗时；每版本 tokens | 每周 / 发版前；线上实时 |
| **Pip**（Verifier/Judge） | 裁判可靠性 | `judge-12`（人工标注的好 / 坏 / 边界快照各 4 个） | 与人工一致率；★**误放率**（坏版本判通过）；误杀率；uncertain 使用是否合理 | rubric / prompt 变更；收到 👎 时 |
| **连接器能力**（持有 grant 的 Agent） | 工具选择、授权与执行 | `connector-6`（mock MCP 响应；无 grant 负样本）；线上 `tool_calls` | 工具选对率；调用成功率；★**未批准写入 = 0**；★**越权/非白名单工具 = 0**；★**无 grant 仍调用 = 0**；OAuth 恢复率 | 连接器/grants 变更；线上实时 |
| **系统** | 端到端 | 线上时序 | 事件→交付 p50/p95；人类打断次数 / 交付任务；Watchdog 捕获率；预算超限次数（占位，未执行） | 实时看板 |

**目标值（暂定，待实测校准）**：`triage-20` F1 ≥ 0.9；显式请求遵守率 100%；`judge-12` 误放率 ≤ 1/12；`build-5` 首次通过率 ≥ 80%；连接器硬指标 0 违规。

### 8.4 裁判审计与反馈闭环（meta-eval）

- 裁判是 LLM，可能被“看起来像对”的输出骗过：**硬规则先跑，LLM 只判软性清单**；要求必须引用证据；不确定就标 `uncertain`。
- 用 `judge-12` 标定；记录每次裁判与人工的偏差；用户对“自检通过”的版本点 👎 → 自动进入**裁判分歧队列**。
- 用户对被 Milo 忽略的事件点“其实要做” → 进入**评测候选队列**（记录事件、决策、原因）；经人工确认后补进黄金集并重跑。
- 规则变更 → 回归评测 → 生成 diff 报告（pass→fail 高亮），失败则不能生效（释放门禁）。

### 8.5 评测集与门禁

| 评测集 | 规模 | 成本 / 耗时（估，未验证） | 是否进 CI |
|---|---|---|---|
| `triage-20` | 20 条带标答事件 | 秒级；几毛钱 | ✅ 每次改 prompt / policy 必跑 |
| `judge-12` | 12 个版本快照 | 秒级 | ✅ 每次改 rubric 必跑 |
| `concierge-8` | 8 段对话 | 秒级 | ✅ |
| `connector-6` | 6 个 mock 场景 | 秒级（无真实外呼） | ✅ |
| `build-5` | 5 次生成 | 分钟级；最贵 | 发版前手动执行 |

- **门禁**：`make eval`（或 `python -m app.eval`）依次跑审定集；任何 prompt / policy / rubric / 模型 / 连接器文件的改动需要新建一次 `eval_run` 并过阈值；本地/CI 均可跑（CI 无密钥时只跑离线 judge 与 connector mock，真实模型 suite 本地/部署环境跑，报告落库）。
- **演示**：在 Eval 页点击“运行小评测”，展示 `triage-20` + `judge-12` 的通过率、延迟、token、失败详情。

### 8.6 Eval 页与报告

- **产物评测 tab**：版本列表（硬规则、清单、修复次数、人工反馈）、通过率趋势；
- **Agent 评测 tab**：Milo / Nova / Pip / Scout 评分卡（Scout 可另设调研质量评测）+ 连接器能力（按 grant）评分卡（线上指标 + 最近评测运行）、评测集列表与“运行”按钮、运行历史与前后 diff、裁判分歧队列、评测候选队列；
- `docs/eval-report.md`（实现后生成）：固定日期、模型/供应商、样本量、每组数字、失败案例、已知限制（样本小、LLM 裁判噪声、合成数据）。

> 诚实边界：小样本评测只能证明“有没有明显退化”，不能声称统计显著；报告中写明 n、模型版本、得分口径与局限。

---

## 9. 范围与优先级

### P0（不交不行）

- 生成闭环：新建（提示词 / 模板）→ 流式步骤（Nova 文件工具）→ 沙箱构建 → 预览（隔离子域 iframe）→ 页面验证 → 迭代 → 版本历史/回滚 → 发布子域 → `atomsdb` 数据持久化；代码视图（文件树）；
- Agent 运行时：Python 单服务（FastAPI）+ Agno SDK/AgentOS 机制（runs / sessions / HITL / tracing / eval runner）；`agent_definitions` 系统模板 **Milo / Nova / Pip / Scout**（项目级克隆；Scout 为调研 Bot，非 Connector Bot）；构建/验证沙箱 Deployment；**Provider Registry**（`provider_configs`，Agno 原生 + `OpenAILike`）；
- Always-on 运行时：Inbox、定时任务、Webhook、记忆 4 文件、策略（observe / auto / 暂停；限额字段占位不执行）、Outbox 通知中心；
- Bot 名册：Milo / Nova / Pip / Scout + `open-bot-avatar` 状态头像；**Scout 保留为调研 Bot，不拥有连接器特权**；连接器通过 owner `connector_accounts` + 每项目 Agent `agent_tool_grants` 授权（mock MCP 开发，真实 Composio 验收阶段配置）；
- 卡片协议与渲染：approval / question / preview / eval_report / connector_auth / tool_result / system_problem / suggestion_chips；
- **World Canvas**（@xyflow/react）：版本树 + 截图缩略图 + 预览节点 + Bot 停靠栏 + 卡片节点 + **资产节点（上传/AIGC 图片视频）**；素材分组、平移/缩放/拖动/聚焦/持久化；**三栏工作区**（左导航 / 中聊天会话 / 右 `概要/预览/画布/文件`；无独立时间线 tab；文件与画布同级）；
- **资产管线**：`assets` / `asset_jobs` / `canvas_items` / `version_assets`；上传、P0 本地/PVC 资产存储（P1 对象存储）、MIME/大小校验、mock AIGC adapter、Nova `use_asset` 烘焙进构建；
- 控制台：Needs you / Inbox / Tickets / Schedules / Policy / Memory（只读或编辑）；
- Eval 2.0：产物硬规则 + 构建/页面验证 + 清单 + 修复；Agent 评分卡 + `triage-20` + `judge-12` + 裁判分歧队列 + Eval 页；
- 连接器：owner 级 `connector_accounts` + 项目 Agent `agent_tool_grants`；按官方文档实现 Session MCP 接入 + 简报 Routine → 审批卡 → Slack 发送 → 审计日志；开发期 mock MCP 验证，真实 key/账号验收阶段补；
- 模型供应商：**Provider Registry**（`provider_configs`，Agno 原生 / OpenAILike）+ 每 Agent 覆盖 + 测试连接 + 能力校验；默认 DeepSeek，其他供应商真实配置验收阶段补；
- 部署到 `super-atoms.alfred-develop.online`（含 `pv-*.alfred-develop.online` 预览域与 `<slug>.alfred-develop.online` 发布域、通配 TLS）；README / LICENSE（MIT）/ DESIGN / 评测报告（演示视频验收阶段再定）。
- 开源栈落地（ADR-0005）：shadcn/ui + AI Elements、@xyflow/react、open-bot-avatar、Procrastinate、Playwright、MCP SDK、SQLAlchemy/Alembic、sse-starlette、`@dnd-kit` / `@dagrejs/dagre` 等；依赖锁版本 + 许可登记；`builder-sandbox` 为无 DB 权限的 stateless HTTP 内部服务；P0 资产存本地/PVC（P1 对象存储，ADR-0010）。

### P1（拉开差距；时间允许）

- 画布：小地图、跟随活跃 Bot、信号节点与粒子动画；真实 AIGC provider（当前 P0 mock）；
- **用户自定义 Agent 最小形态**（负责人 2026-12-27 定放 P1）：创建/克隆、名字/头像/instructions/模型/工具与连接器 grants/触发、owner 隔离；不含任意代码与自定义工具；
- 页面验证增强：交互冒烟（点击/输入脚本）与截图对比；版本文件树 diff / 在线编辑；
- 评测：`build-5` / `concierge-8` / `connector-6` 全量；CI 自动跑；供应商对比；
- 连接器：Notion 写入、GitHub issue、OAuth 流程卡片完整版；连接器错误自恢复；
- 记忆编辑 UI；Chain of Recall（ID 指针 + 按需读取）；Watchdog 卡与自动恢复；Always-allow 规则管理；
- Bot 群聊（Milo 把 Nova、Pip 拉进同一线程）；建议 chips；
- 生成应用“点选元素修改”（原亮点 A，本轮让位给三条主线）。

### P2（文档写明，不做）

- 白名单之外的任意 npm 依赖 / shell 执行；用户自定义 Agent 的任意代码执行；每 build 独立 microVM（gVisor / Firecracker）；
- 飞书/Slack/邮件入站通道（Composio 轮询之外）；
- 投机执行、Router 分片、独立 LLM Watchdog；
- 登录/团队/计费；访客自带 Composio 账号；自定义域名；
- 真实第三方 AIGC 厂商账号/多模态高级编辑（P0 只做上传与 mock AIGC）；Stripe/Supabase 等第三方集成；每 build microVM。

---

## 10. 交付计划

### 10.1 时间线（24 小时墙钟；AI coding 并行施工；T0 = 施工开始时刻）

| 时段 | 产出 |
|---|---|
| T0–T+2 | **Spike + 冻结契约**：① Agno SDK/AgentOS + DeepSeek（AgentOS app + 自定义路由、HITL pause/continue 跨重启、structured output、Skills、MCPTools）；② 构建沙箱（Vite+React+TS 模板离线 build、Chromium 页面检查、artifact 存取、预览/发布子域与 TLS）；③ mock MCP（官方 SDK/FastMCP，同协议）走通 `tools/list` + `tools/call`（真实 Composio key 验收阶段补）；④ 空壳部署 + Postgres + 通配子域；⑤ Procrastinate 异步/周期任务与 Alembic；⑥ **Provider Registry（Agno 原生 / OpenAILike）**、**P0 本地/PVC 资产存储与上传校验**、**mock AIGC adapter**；⑦ shadcn AI Elements 在 Vite 下（无 Next.js/AI SDK 依赖）与 @xyflow/react；⑧ stateless 沙箱 HTTP 契约（无 DB 权限）；⑨ owner 连接器账号 + per-agent grants 的最小路径。冻结 OpenAPI / SSE 卡片协议 / DB 表 / run↔ticket seam；仓库/CI 就绪 |
| T+2–T+10 | 并行施工（契约已冻结）：领域 API + 状态机 + cards/SSE；Agno runtime + **四个 Bot（Milo/Nova/Pip/Scout）** + Skills + **Provider Registry**；builder_sandbox（stateless HTTP）+ 预览/发布服务；**World Canvas（@xyflow/react + 资产节点）+ 三栏工作区（左/中聊天/右四 tab）+ 文件 tab**；卡片（shadcn AI Elements）/ 头像（open-bot-avatar）/ 控制台；worker（Procrastinate：inbox / scheduler / build / asset_job / eval / outbox / watchdog）；**assets/资产存储 + mock AIGC**；Eval 套件骨架 |
| T+10–T+14 | **主链路联调**：聊天 → Inbox → Milo → Ticket → Nova 文件工具 → 构建 → Pip（硬规则 + 浏览器 + judge）→ 修复 → 版本 → 预览 → 发布；审批卡 ↔ HITL；`atomsdb`；同线程直通 |
| T+14–T+18 | **Alive 全量**：schedules / webhook / memory / policy / outbox / Look around；**owner 连接器账号 + 每 Agent grants**；mock MCP 早报 → 审批 → Slack（真实 Composio 验收阶段补；用户自定义 Agent 为 P1，本轮不进关键路径；Scout 保留为调研 Bot） |
| T+18–T+21 | **Eval 2.0**：产物评测 + Agent 评分卡 + `triage-20` / `judge-12` + 裁判审计 + Eval 页；画布 / 卡片 / 头像打磨；响应式 / 无障碍 |
| T+21–T+23 | 终验：无痕全流程、跨域隔离、构建/发布检查；README / DESIGN / eval-report（演示视频验收阶段再定） |
| T+23–T+24 | Buffer；提交材料与飞书副本 |

### 10.2 砍单线（必须遵守）

- **T+2 Spike 不通过**：Agno HITL 跨重启失败 → 退回 SDK-only 自管 requirement 持久化（6.8 契约不变）；Procrastinate 不通 → 退回 Agno durable queue + 约 100 行 `FOR UPDATE SKIP LOCKED` worker（契约不变，ADR-0005）；构建沙箱或子域 TLS 不通 → worker 内无密钥子进程构建 + 主域 path 预览（记录安全降级）；真实 Composio 连通在验收阶段补，开发期一律用 mock MCP；AI Elements 在 Vite 下不可用 → 用 assistant-ui external store 或自建极简组件（卡片协议不变）；Provider Registry 不通 → 先固定 DeepSeek native 适配（接口不变）；对象存储不通 → 共享 PVC 单副本兜底并记录限制。
- **T+10 主链路未跑通** → 砍画布为静态版本树/列表；头像降级静态 SVG；砍连接器 demo（保留配置与说明）；砍 AIGC mock demo（保上传/资产节点）。
- **T+10 构建/页面验证卡住** → 保 Vite 构建 + 预览能跑；页面验证降级为构建门禁 + 手工截图，文档写明；彻底阻塞则静态多文件无构建兜底（6.9 回退）。
- **T+14 画布卡住** → 保留 @xyflow/react 但简化节点类型（只留版本卡与预览卡/资产缩略图）；再不行降级列表视图（卡片与协议不受影响；文件 tab 仍在）。
- **T+14 连接器 mock 链路未通** → 砍连接器 demo（保留 owner 账号/grants 配置与说明）；文档如实写明。
- **T+18 评测集做不完** → 保 `triage-20` + `judge-12` + 线上评分卡；其余标注“未运行”。
- **T+21 功能冻结**：只修 bug、写文档、准备提交。

### 10.3 分工

| 角色 | 职责 |
|---|---|
| **后端（Python / FastAPI + Agno）** | 表/迁移、Procrastinate 任务与 worker、Inbox/调度、Agno runtime（HITL/Skills/MCPTools/模型适配）、Provider Registry、连接器 owner 账号/grants、资产元数据/asset_jobs、领域状态机、SSE/卡片协议、Eval 服务 |
| **构建沙箱 / 基建（SRE）** | builder-sandbox Deployment（stateless HTTP；Node + 离线依赖 + Chromium + Playwright）、**P0 本地/PVC 资产存储（P1 对象存储）**、artifact/预览/发布子域、Bangkok K8s / Ingress / TLS、Postgres、Secrets、CI/CD、备份 |
| **前端** | React 应用：三栏工作区（左导航/中聊天会话/右 `概要/预览/画布/文件`）、shadcn/ui + AI Elements、@xyflow/react World Canvas（含资产节点）、卡片注册表与动效、open-bot-avatar 名册、控制台/Eval 页/公开页；响应式与可访问性 |
| **Reviewer** | 代码评审、提示词注入/沙箱/越权审查、发布前验收 |
| **Conductor（编排）** | 契约、DAG/派单、进度与验收、合并门、文档终审 |
| **负责人** | 确认本提案与待定项；最终体验与提交（录屏验收阶段再定）；理解并能讲清核心取舍 |

---

## 11. 风险与对策

| 风险 | 对策 |
|---|---|
| 亮点太多导致主线失衡 | 契约先冻结；所有功能挂在“事件 → Bot → 卡片 → 版本 → Eval”一条链上；24h 排期 gate + 砍单线；演示脚本只讲 5 分钟故事；控制台承载细节 |
| 前端时间失控（画布/头像/卡片） | 先冻结卡片协议与状态机；画布与头像都有降级路径；T+10/T+14 检查点 |
| Agno v3 集成的未知（HITL 跨重启、动态 Agent 定义、路由共存） | T0 先 spike（6.8 清单）；pin `agno>=3.3.6,<3.4` + `agent_runtime` 适配层隔离；失败则退回 SDK-only / 自管 requirements（契约不变） |
| 多文件构建不可控（失败率高 / 修复轮次失控） | starter 模板 + 依赖白名单 + 离线依赖；构建错误结构化回喂；≤2 轮修复；构建/验证超时；超时与修复轮次上限；兜底静态多文件 |
| 构建沙箱安全（生成代码执行） | 独立 Deployment 无业务密钥 / 非 root / 无外网 / `--ignore-scripts` / 超时与资源限额 / 产物大小上限；P2 升级每 build microVM |
| 预览/发布跨域安全 | 独立子域 origin + CSP + host-only cookie + CORS 白名单；不放 owner API 权限（限额/限流仅占位，见 §12） |
| 多租户串数据（共享运行池） | 按 `(user_id, project_id, agent_id, session_id)` 命名空间；禁用 Agno 全局记忆命名空间；工具/连接器仅按 `agent_tool_grants` 构造；资产按 `project_id`/前缀隔离；跨租户越权测试 |
| Composio / 模型供应商 / AIGC 配置验收阶段才补 | 先按官方文档/接口实现 Provider Registry、MCP 工具循环与 mock AIGC，开发期用 mock + 单测验证；不阻塞主线；文档如实标注“待配置 / mock 验证”，绝不写“已真实接通” |
| 模型慢 / 输出截断 / 文件不完整 | T0 基准；starter 模板保底；文件写入增量落库；修复回路；Provider Registry 可切换模型；预算/配额限额为占位（v0.2.3） |
| 供应商能力差异 | `provider_configs.capabilities` + 测试连接/运行前校验；不支持 tool calling/structured output 的模型显式失败；不静默切模型；每个评测记录 provider/model |
| 资产存储/上传安全/引用失效 | P0 本地/PVC + P1 对象存储 + `AssetStore` 抽象；MIME 白名单、拒绝 SVG/HTML、图片重编码/去 EXIF、大小限制；`version_assets` 钉住版本；发布时烘焙进 dist；画布删除节点不删资产（ADR-0010） |
| 连接器授权越权 | 默认无 grant；`agent_tool_grants` 唯一约束；每个 Agent 独立构造 MCPTools；`connector-6` 含无 grant/越权样本；审计记录 Agent/账号/工具 |
| Eval 自证清白 / LLM 裁判失真 | 硬规则优先；人工标定（judge-12）；误放率优先；分歧队列；报告公开局限与样本量 |
| 提示词注入（邮件/Webhook 文本） | 外部输入不可信；Milo 默认无执行权；连接器必须 owner grant + 写操作审批；关键链路日志可审计 |
| 公网被刷额度 / 数据混乱 | **已接受风险**：负责人 2026-12-27 决定预算/限流仅占位不执行；缓解=输入长度限制、生成应用数据按匿名 `client_id` 隔离、匿名访客不能连连接器；上线前如需要可在 Ingress 应急限流（不写入本轮范围） |
| 部署/证书问题（通配 DNS 与证书已就绪） | T0 先部署 hello world + 预览/发布子域；SRE 核对 namespace / ingress class / Host 路由；不通则主域 path 回退，最终仍要公网链接 |
| 命名争议（Super Atoms） | 副标题 + Why this name + 独立声明；不使用官方素材；开场先讲架构 |
| 个人时间不足 | 严格 P0/P1/P2 与砍单线；模板 + 演示脚本预先排练；文档最优先于“炫技” |

---

## 12. 决策状态与后置事项（v0.4）

**已确认（2026-12-28，负责人，延续 2026-12-27 决策）**：

1. 构建沙箱与预览/发布子域允许；`*.alfred-develop.online` 通配证书已就绪（单级子域，T0 实测 TLS）。
2. Builder starter（Vite + React + TS + Tailwind + `lucide-react` 等）与依赖白名单同意。
3. 用户自定义 Agent 最小形态放 **P1**（本轮不阻塞主线）。
4. 仓库许可 **MIT**。
5. 发布 URL：已发布应用用短子域 `https://<slug>.alfred-develop.online`，预览 `https://pv-<shortid>.alfred-develop.online`，不用主域 path。
6. **公开演示边界**：连接器 / Composio、定时器与 owner 设置**只对 owner 生效**；已发布应用 / 匿名访客不可使用；匿名访客只能创建、预览、发布自己的项目。
7. **配置后置**：Composio / 模型供应商 / AIGC 先按官方文档与接口实现；Project API key、OAuth、演示账号、base URL、模型 ID、AIGC 厂商 key 等在**最终验收阶段**由负责人提供并补全；开发期用 mock MCP / 默认 DeepSeek / mock AIGC，不阻塞开发。
8. **预算与限额**：仅保留占位（字段、设置页入口、文档），本轮不实现限流、每日 token 预算拦截、并发与调用次数强制执行；风险已在 §11 记录。
9. **演示视频**：暂不拍；验收阶段再决策。
10. **开源栈（v0.3）**：按 ADR-0005 执行——聊天/卡片/文件 UI 用 **shadcn/ui AI Elements**；任务队列用 **Procrastinate**；`builder-sandbox` 为**无 DB 权限的 stateless HTTP 内部服务**；其余库按 ADR-0005 选型与锁版本；不引入 LiteLLM / Pi / tldraw / Temporal / CompanyOS 等。
11. **模型供应商（v0.4 / ADR-0006）**：Provider Registry（`provider_configs`）+ Agno 原生适配 + `OpenAILike`；不固定三渠道；不引 Pi / LiteLLM；开发期默认 DeepSeek。
12. **World Canvas / 资产（v0.4 / ADR-0007）**：保留 World Canvas 为唯一画布；上传/AIGC 图片视频作为资产节点并入；P0 本地/PVC（P1 对象存储，ADR-0010）；AIGC 开发期 mock；不做第二个资产画布。
13. **工作区布局（v0.4.1 / ADR-0007）**：三栏（左导航 / 中聊天会话 / 右 `概要/预览/画布/文件`）；无独立时间线 tab；画布内不聊天、不放代码；文件/画布同级；原型已确认。
14. **连接器 / Scout（v0.4.1 / ADR-0008）**：owner 级连接器账号 + 每项目 Agent `agent_tool_grants`；默认拒绝；写工具默认审批；**Scout 保留为调研 Bot，仅移除 Connector Bot 身份**；系统模板为 Milo/Nova/Pip/Scout。
15. **A2A 边界（v0.4.1 / ADR-0009）**：内部 Agent 协作不经过 A2A，通过领域事件/工单/卡片；Agno 的 A2A 能力（AgentOS A2A 接口、A2AClient、RemoteAgent）保留为跨边界可选接口；P0 不启用 `a2a_interface=True`，如未来启用则显式白名单 + 授权适配。

**待验收阶段处理（不阻塞开发）**：

- Composio：Project API key、OAuth、演示账号与真实工具集（Gmail / Google Calendar / Slack，Notion 可选）；真实连通验证与文档标注。
- 模型供应商：Provider Registry 中各 provider 的真实 key/base URL/模型 ID、能力声明与连通验证；默认 DeepSeek 先跑通。
- AIGC：真实厂商账号、adapter 与内容安全策略（P0 只做 mock adapter）；P0 本地/PVC 共享卷与备份；P1 再评估对象存储（MinIO/平台 bucket）与迁移。
- （SRE）Bangkok namespace / ingress class / 数据库实例与账号；T0 验证 `super-atoms.alfred-develop.online`、`<slug>.alfred-develop.online`、`pv-<shortid>.alfred-develop.online` 三类 TLS。
- 是否录制 2–3 分钟演示视频并提交飞书副本。
- 产品级限额/限流的真正实现（本轮不做）。

> 架构决策记录：ADR-0001 后端形态、ADR-0002 Agno 边界、ADR-0003 Builder 管线、ADR-0004 发布 URL、ADR-0005 开源栈与复用边界、ADR-0006 Provider Registry、ADR-0007 World Canvas 与资产、ADR-0008 连接器账号/Agent grants（Scout 保留为调研 Bot）、ADR-0009 A2A 边界，见 [`docs/adr/`](adr/README.md)。

---

## 13. 参考来源

- 笔试文档（飞书，负责人副本）：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>
- DeepWisdom / Foundation Agents：<https://foundationagents.org/>
- Atoms 帮助中心（中文）：<https://help.atoms.dev/zh/articles/12129550-project-chat>、<https://help.atoms.dev/zh/articles/12129553-design-and-preview>、<https://help.atoms.dev/zh/articles/12129554-app-viewer>、<https://help.atoms.dev/zh/articles/12129555-overview>、<https://help.atoms.dev/zh/articles/12129556-message-timeline>、<https://help.atoms.dev/zh/articles/12129557-project-history>、<https://help.atoms.dev/zh/articles/12129551-prompting-guide>、<https://help.atoms.dev/zh/articles/12129552-input-chat>、<https://help.atoms.dev/zh/articles/12129561-atoms-cloud>、<https://help.atoms.dev/zh/articles/12129562-database>、<https://help.atoms.dev/zh/articles/12129568-integrations>、<https://help.atoms.dev/zh/articles/12129619-jobs>、<https://help.atoms.dev/zh/articles/12129577-publish-your-project>、<https://help.atoms.dev/zh/articles/12129614-changelog>
- Anthropic — *Building always-on agents*（2026-11-13，William Hu）：<https://claude.com/resources/articles/building-always-on-agents>
- DeepSeek Harness — *Super-agent 设计探索：迈向更自主的 Agent 系统*（2026-10-31）：<https://mp.weixin.qq.com/s/zoS7GlReWPhfCjENGxXCdg>
- DeepSeek — `dsh-superagent-prototype`（MIT）：<https://github.com/deepseek-ai/dsh-superagent-prototype>
- AgentsPulse — Super-agent 英文拆解（二手参考）：<https://agentspulse.github.io/tutorials/deepseek-super-agent-architecture>
- OpenAI — *Unlocking the Codex harness: how we built the App Server*（2026-02-04）：<https://openai.com/index/unlocking-the-codex-harness/>
- OpenAI — *How we built Intelligent UI in ChatGPT*（2026-12-18）：<https://openai.com/index/how-we-built-intelligent-ui/>
- xAI — *Designing Grok Bot for a world of persistent agents*（2026-09-03）：<https://x.ai/news/designing-grok-bot>（英文摘要：<https://www.aib.vote/en/news/xai-grok-bot-persistent-agents-design>）
- Orca Bots 文档：<https://orca.dev/docs/bots>
- open-bot-avatar（MIT，v0.5.2）：<https://github.com/DominikScholz/open-bot-avatar>
- Orca issue #47808（open-bot-avatar 六状态映射与体积参考）：<https://github.com/stablyai/orca/issues/47808>
- agent-avatar（备选）：<https://github.com/zeeli-dev/agent-avatar>
- Composio Connect：<https://docs.composio.dev/docs/composio-connect>；Sessions via MCP：<https://docs.composio.dev/docs/sessions-via-mcp>
- Atoms 体验项目：<https://atoms.dev/zh/chat/eed3c070084d4991a82e3bedc3123522>
- Agno（Apache-2.0，v3.3.6）：GitHub <https://github.com/agno-agi/agno>；文档 <https://docs.agno.com/>；SDK <https://docs.agno.com/sdk/introduction>；AgentOS Runtime <https://docs.agno.com/features/runtime>；HITL <https://docs.agno.com/features/human-in-the-loop>；Skills <https://docs.agno.com/skills/overview>；MCP Server / MCPTools <https://docs.agno.com/features/mcp-server>；Evaluation <https://docs.agno.com/features/evaluation>；CompanyOS（已评估，不采用）<https://docs.agno.com/features/company-os/overview>
- 开源栈（ADR-0005；2026-12-27 查核）：shadcn/ui <https://ui.shadcn.com/>；shadcn AI Elements <https://ui.shadcn.com/docs/ai-elements>；@xyflow/react <https://reactflow.dev/>；open-bot-avatar <https://github.com/DominikScholz/open-bot-avatar>；assistant-ui（备选）<https://www.assistant-ui.com/>；Procrastinate <https://github.com/procrastinate-org/procrastinate>；Playwright Python <https://playwright.dev/python/>；MCP Python SDK <https://github.com/modelcontextprotocol/python-sdk>；FastMCP <https://github.com/jlowin/fastmcp>；sse-starlette <https://github.com/sysid/sse-starlette>；Vite <https://vite.dev/>；SQLAlchemy <https://www.sqlalchemy.org/>；Alembic <https://alembic.sqlalchemy.org/>；promptfoo / deepeval（P1 备选）<https://github.com/promptfoo/promptfoo> / <https://github.com/confident-ai/deepeval>

---

## 附录 A：Atoms 体验复现记录

**首次提示词**：
> 做一个极简的待办清单网页应用：可以添加待办、勾选完成、删除、按全部/未完成/已完成筛选；数据保存在 localStorage，刷新不丢失；中文界面，清爽现代的设计，支持手机和桌面。

**迭代提示词**：
> 把主题色改成绿色，并添加一个「清除已完成」按钮

**观察**：见 4.1；项目时间戳 12:09（首建）、12:15（迭代）；消耗 1.57 + 0.72 = 2.29 积分；余额 12.71；未发布。

## 附录 B：提交前检查清单（最终提交时使用）

- [ ] `https://super-atoms.alfred-develop.online` 公网可访问，无痕窗口全流程通过
- [ ] 公开仓库 `AlfredChaos/super-atoms` 源码、README、DESIGN、评测报告齐全，无密钥/无敏感信息
- [ ] 演示脚本可复现；不依赖未公开的本地环境
- [ ] README 写明做了什么 / 取舍 / 未完成 / 后续扩展优先级
- [ ] 复制飞书文档并改名（标注姓名），在「4. 笔试结果回收通道」填入：线上链接、GitHub 链接、说明文档链接、可选 AI 账单截图
- [ ] 不在提交物中放入任何密钥、cookie、个人数据
- [ ] `LICENSE`（MIT）在仓库根；README 链接到它
- [ ] 发布链接用短域 `https://<slug>.alfred-develop.online`，预览链接用 `pv-*`（或回退 path 并写明）

---

*本文档为提案草案。实现启动后，实际完成情况以 `README.md`、`docs/design.md` 与 `docs/eval-report.md` 为准。*
