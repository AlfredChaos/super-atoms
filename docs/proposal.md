# Super Atoms — 项目提案（Proposal）

> **状态**：提案草案 v0.1（2026-12-27），等待负责人审阅；细节敲定前不开始实现、不派单。  
> **本文件是当前阶段的单一事实来源**：背景、岗位 JD、已确认决策、调研结论、产品与技术方案、范围与排期、待确认事项都记在这里。定稿后，后续变更写入 `docs/adr/` 并回链到本文。  
> **仓库**：<https://github.com/AlfredChaos/super-atoms>（public）  
> **Linear**：<https://linear.app/alfred-office/project/super-atoms-b3e18eb79f38>  
> **笔试文档（负责人副本）**：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>

---

## 0. TL;DR

- **一句话定位**：**Super Atoms — 一个永远在线的 Atoms 式应用团队**。你说一句话它做出应用；你不在时，它按计划或外部事件醒来，只做值得做的事；每一步都有据可查、被评测、可演示。
- **命名**：**Super Atoms** = **Super-agent** 架构 × **Atoms 式**体验。不是缩小版复刻，而是把两篇前沿架构文章（Anthropic 的 always-on agent 五件套、DeepSeek Harness 的 Super-agent 设计）融入到 Atoms 的核心闭环里，再用一套 **Eval 2.0** 同时评测“产物”和“平台内部的 Agent”。
- **五个支柱**：Build（生成闭环）/ Alive（常驻运行时）/ Team（Bot 名册与动态头像）/ Trust（Eval 2.0）/ Connect（Composio MCP 连接器）。
- **前端记忆点**：**无限画布**（版本树、Bot、动态卡片、预览组成的工作世界）+ **服务端驱动的动态卡片**（审批/提问/预览/评测报告/授权，参考 OpenAI Codex App Server 的双向请求与暂停机制）。
- **后端与工程记忆点**：Go + PostgreSQL + SSE；事件驱动 Inbox；Router/Worker 双层；MCP 客户端；Mcp 工具白名单与审计；可切换模型供应商（DeepSeek 官方 / opencode / openrouter）。
- **计划投入**：48 小时窗口内，约 **8–10 小时**专注开发（双人并行可再压缩）。先交完整闭环，再叠亮点；每个亮点都有明确砍单线。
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
2. **工程思维**：在 8–10 小时内做取舍，并用架构、代码与文档说清楚“做了什么、简化了什么、为什么”。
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
| 部署 | Bangkok K8s + Ingress；子域名 **`super-atoms.alfred-develop.online`**；通配 DNS `*.alfred-develop.online` 已由负责人配置好，无需再改 DNS；TLS 由 ingress 在首次部署时验证 |
| Composio | 负责人可提供 key；演示账号连接 Gmail / Google Calendar / Slack（Notion 可选） |
| 模型供应商 | **可配置、可选**；首批支持 **DeepSeek 官方 / opencode / openrouter** 三个渠道；默认 DeepSeek 官方；每个 Agent 可单独配置渠道与模型 |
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

**关键差异**：Atoms 默认形态是“单工程师 + 完整云端 IDE + 多文件构建 + 浏览器验证 + 云部署”。在 8–10 小时内照抄不可行。我们的策略是：**单文件 HTML 生成 + 自动化 Eval**，把精力押在 always-on、Router/Worker、Eval 2.0 这三件 Atoms 未显式展示的事情上。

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

**我们的落地**：Bot 名册（Milo / Nova / Pip / Scout）+ 动态头像（六状态映射）；Needs you；Look around（Milo 定时只读巡检收件箱与连接器）；Nova 是 Milo 调度的 Builder；Routines = 定时任务 + Inbox 事件；每个 Bot 独立记忆；来源白名单。**这些是设计参考，不复制其商标、文案与素材。**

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

- **定位**：Super Atoms 不是“又一个聊天生成页面”的产品，而是**一张会自己干活的工作台**：Bot 团队、收件箱、版本、卡片、连接器都在同一张无限画布上；任务、交付与自评都有迹可循。
- **设计原则**：
  1. **安静默认**：健康状态不占空间；需要你时才出现。
  2. **少打扰**：给用户的消息数与完成任务数的比值是产品指标，而不是 KPI。
  3. **每一步可见**：思考用头像动作表达，细节悬停/展开；审批卡先写“影响范围”。
  4. **可自证**：从聊天、卡片、控制台到 Eval 页，同一套数据源。
  5. **可降级**：任何亮点都有更简单的退路（时间不够时降级而不是删掉核心链路）。

### 5.2 五个支柱

| 支柱 | 对应参考 | 用户看到什么 |
|---|---|---|
| **Build** | Atoms 核心闭环 | 一句话/模板 → 流式步骤 → 预览 → 迭代 → 版本树 → 发布公开链接 |
| **Alive** | Anthropic always-on | Inbox、定时任务、Webhook、记忆、策略、发件箱；关闭浏览器后仍在处理事件 |
| **Team** | Super-agent + Grok Bot + Orca Bots | Bot 名册（Milo / Nova / Pip / Scout）+ 动态头像 + Needs you + 工单 + Look around |
| **Trust** | DeepSeek Eval + 补充 | **Eval 2.0**：评测生成的应用，也评测平台内部的 Agent；评分卡、回归评测集、裁判审计 |
| **Connect** | Composio MCP | Gmail / Calendar / Slack / Notion 等真实工具；读自动、写审批；调用可审计 |

### 5.3 演示脚本（约 5 分钟）

| 步 | 操作 | 要展示的点 |
|---|---|---|
| 1 | 打开首页 / 项目「世界画布」：Bot 名册四个头像待机 | 一眼看懂“这是四个人组成的应用团队” |
| 2 | 输入“做一个极简待办清单：可添加、勾选、删除、筛选；数据持久化；中文界面…” | Milo 决策卡（thinking）→ Nova 开工（working）→ Pip 交付自检 n/n → 版本 1 卡片；画布出现预览节点 |
| 3 | 在画布上平移/缩放/拖动/聚焦 | **无限画布**：版本树、Bot、卡片、预览在一起，性能顺滑 |
| 4 | 同一线程追问“主题改绿色，并添加「清除已完成」按钮” | 同线程**订阅直通**（不经过 Milo 评估）→ 版本 2 |
| 5 | 从控制台发送一条噪音 Webhook：“谢谢，很不错” | Milo 评估为 `ignore`，给出理由；没有 Worker 调用、没有通知 |
| 6 | 新建 Routine：“每天 9:00 读 Gmail/Calendar 做早报并发到 Slack”，点“立即运行” | Scout 经 **Composio MCP** 读取邮件与日程 → **简报卡片** → **审批卡片**（先列影响范围）→ 批准 → Slack 发送成功卡片 + 审计日志 |
| 7 | 触发一个需要审批的结构性修改 | Bot 头像变 `waiting`；Needs you 出现；批准后同一工单恢复，版本 3 |
| 8 | 发布 → 无痕窗口打开公开链接 → 交互并刷新 | 公网可用；生成应用数据持久化（按浏览器匿名 `client_id` 隔离，可选共享 code） |
| 9 | 打开 **Eval** 页并运行一个小评测集 | 同时展示产物通过率与 Agent 评分卡（Milo 决策 F1、Nova 首次通过率、Pip 裁判一致率、Scout 工具调用）+ 运行前后 diff |

### 5.4 信息架构

| 页面 | 内容 |
|---|---|
| **首页（Home）** | Bot 名册与头像状态、新请求输入框、模板卡片、项目列表、Needs you 摘要、最近活动、Look around 建议 |
| **项目工作台** | 左：聊天时间线 + 动态卡片 + 排队/停止；右：**世界画布**（版本树 + 焦点预览 + 卡片节点 + Bot 停靠栏）或纯预览视图；顶栏：项目名、发布、代码、版本历史、控制台入口、未读 |
| **Agent 控制台** | 回答三问：①现在要你做什么（Needs you / 批准 / 回答）②系统健康吗（当前工作、错误、队列、预算）③一件工作的来龙去脉（事件→决策→工单→报告→版本→工具调用） |
| **Eval** | 产物评测 / Agent 评测 两个 tab；评分卡、运行历史与 diff、评测集管理、裁判分歧队列 |
| **连接器** | 工具包列表（Gmail / Calendar / Slack / Notion…）、连接状态、测试连接、授权入口、工具调用审计 |
| **公开页 `/p/:slug`** | 沙箱 iframe 承载已发布应用；数据持久化经由 `window.atomsdb` SDK |
| **设置** | 模型供应商与模型选择（DeepSeek 官方 / opencode / openrouter）、每 Agent 覆盖、额度与限流、开关 |

---

## 6. 系统架构

### 6.1 架构总览

```
用户聊天 / 定时任务(tick) / Webhook / Gmail 轮询（Composio）
            │
            ▼
      ┌───────────┐   Fast Path：去重、来源、暂停、限额、显式/推断
      │  Inbox    │──────────────┐
      └───────────┘              │ 同线程已有活跃 Ticket → 直送 Nova 下一轮
            │ 其余               ▼
            ▼              ┌──────────┐   报告/提问   ┌──────────┐
   Milo（Router/Eval）─────▶│  Ticket  │◀────────────▶│ Nova     │
   轻量模型；无执行权        └──────────┘              │ Builder  │
   JSON 决策 + 理由 + 规则     │ 需批准/回答           │ 强模型    │
            │                ▼                       └──────────┘
            │          ┌───────────┐   交付校验         │ HTML
            └─────────▶│ 动态卡片   │◀──── Pip（Verifier/Judge）
                       │ 审批/提问/ │                    │ 失败 → 修复 1 次
                       │ 预览/报告  │                    ▼
                       └───────────┘              版本 Version ──▶ 画布 / 公开页
                             ▲                          │
                             │                 Memory / Outbox / 通知
                       Scout（Connector）◀── Composio MCP（白名单 + 审批 + 审计）
                             ▲
                       Eval 2.0 服务：产物评测 + Agent 自评（评分卡 / 评测集 / 裁判审计 / 发布门禁）
```

**部署形态**：单 Go 服务（`embed.FS` 内嵌 React 前端）+ PostgreSQL + 一个常驻 worker 进程（与 API 同镜像、通过 advisory lock 选主，避免多副本重复跑调度）；Docker 镜像；GitHub Actions 构建镜像 → K8s（bangkok）→ Ingress；SSE 推送；域名 `super-atoms.alfred-develop.online`。

### 6.2 核心对象与数据模型（草案）

| 表 | 关键字段 | 说明 |
|---|---|---|
| `projects` | id, name, slug, owner_token_hash, published_version_id, created_at | 项目；匿名访客凭浏览器 token 认领 |
| `versions` | id, project_id, number, parent_version_id, html, summary, eval_score, eval_detail jsonb, ticket_id, created_at | 每个生成版本；支持回滚（新版本指向旧内容） |
| `inbox_events` | id, project_id, source(chat/schedule/webhook/gmail), external_id, dedupe_key, text, payload, thread_key, status, received_at | 统一收件箱 |
| `decisions` | id, event_id, mode(observe/auto), model, outcome(accept/ignore/stop/would_accept), reason, matched_rule, confidence, needs_approval, latency_ms, tokens | Milo 的准入 Eval 结果 |
| `tickets` | id, project_id, title, mandate jsonb, stage, outcome, created_at, closed_at | 工单；阶段见 6.3 |
| `assignments` | id, ticket_id, worker, status, attempt, started_at, finished_at | Nova 的一次执行 |
| `cards` | id, project_id, thread_key, kind, state, payload jsonb, request_id, created_at, completed_at | 持久化卡片（可重放） |
| `requests` | id, project_id, ticket_id, kind(approval/question/oauth), payload, status, answered_action, answered_at | 服务器发起的请求；回答后唤醒工单 |
| `messages` | id, project_id, thread_key, role(user/bot/system), bot, content, card_id, created_at | 聊天时间线（含 Bot 汇报） |
| `outbox_messages` | id, project_id, channel(ui/composio/email), payload, status, sent_at | 发件箱/通知 |
| `schedules` | id, project_id, cron, timezone, instruction, enabled, next_run_at, last_run_at | 定时任务（Routines） |
| `memory_files` | project_id, bot, name(instructions/notes/progress/reported), content, updated_at | 记忆（项目级 + Bot 级） |
| `policies` | project_id, accept_mode(observe/auto), allowed_sources, daily_token_budget, rules jsonb, paused | 运行策略；“总是允许”规则 |
| `connector_accounts` | id, toolkit, status, display_name, connected_at | Composio 连接状态缓存 |
| `tool_calls` | id, project_id, ticket_id, bot, tool, args_summary, result_summary, approved_by, ok, created_at | 工具调用审计 |
| `llm_calls` | id, project_id, agent, provider, model, tokens_in, tokens_out, latency_ms, created_at | 成本与供应商统计 |
| `eval_runs` | id, suite, status, metrics jsonb, provider, model, started_at, finished_at | 评测运行记录 |
| `feedback` | id, project_id, target_type(version/decision/message), target_id, verdict(up/down/override), note, created_at | 人工反馈 → 评测候选 |
| `app_state` | app_slug, client_id, key, value jsonb, updated_at | 生成应用的数据持久化（atomsdb） |

### 6.3 事件生命周期与卡片协议

**事件 → 决策 → 工单 → 交付**

1. 任意来源写入 `inbox_events`（聊天消息、定时任务 tick、Webhook、Composio 轮询）。
2. **Fast Path（代码，零 LLM）**：去重、来源白名单、项目暂停、日额度、超长截断、显式/推断标记（来自聊天输入 = 显式；来自计划/事件 = 推断）。
3. 若 `thread_key` 已有活跃 Ticket → 不经过 Milo，**直送 Nova 下一轮**（订阅直通）。
4. 否则进入 **Milo Eval**（Slow Path）：一次批量评估（可合并多条积压事件）；输出 JSON：`outcome`、`reason`、`matched_rule`、`confidence`、`needs_approval`、`scope`。**显式请求在任何模式下都有效；推断工作只有 `auto` 模式才执行，`observe` 只记 `would_accept`。**
5. `accept` → 建/更新 Ticket（阶段：`queued → working → awaiting_answer / awaiting_review / blocked / failed / done`）；`needs_approval` → 生成 `approval` 请求卡；`ignore` → 记录，不打扰。
6. **Nova** 读取：工单目标 + 验收清单 + 记忆 + 当前版本 HTML（必要时截断）+ 触发事件；输出完整 HTML（单文件）。
7. **Pip** 跑交付 Eval（硬规则 + 清单 + 运行时错误）；失败则带失败清单让 Nova 修一次；通过 → 新建 Version → 更新记忆 → Outbox/卡片通知。
8. **Watchdog**（进程内定时巡检）：超时 assignment（>6 分钟）标记 failed 并生成 `system_problem` 卡；可重试。

**工单阶段**（对齐 DeepSeek 原型的可检查定义，先从上往下匹配）：
`delivery_failed`（输入投递失败，重试）→ `awaiting_answer`（有 Attention）→ `awaiting_review`（最新报告为 ready）→ `blocked / failed` → `queued` → `waiting_trigger`（idle）→ `working`。

**卡片协议（服务端驱动 UI）**

- 持久化在 `cards`；通过 SSE 推送事件：`item/started` → `card/updated`（delta，可多次）→ `item/completed`；
- 服务器发起的请求（审批/提问/OAuth）另有 `requests` 行与 `request_id`；**该工单暂停**，直到 `POST /api/v1/requests/{id}/respond`；回答幂等；超时可重新发起；
- 客户端断线/刷新后按项目 ID 拉取卡片与请求状态重放；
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
| `POST /api/projects/:id/publish`；`GET /p/:slug` | 发布与公开页 |
| `GET/POST /api/apps/:slug/state`；`GET /sdk.js` | 生成应用数据（`window.atomsdb`） |
| `GET/POST /api/projects/:id/schedules`；`.../run-now` | 定时任务 |
| `GET/PUT /api/projects/:id/policy`、`/memory` | 策略与记忆 |
| `GET /api/connectors`；`POST /api/connectors/test` | 连接器状态与测试 |
| `GET /api/eval/summary`；`POST /api/eval/runs`；`GET /api/eval/runs/:id` | Eval 数据与运行 |
| `GET /api/providers`；`PUT /api/settings/llm` | 模型供应商与每 Agent 配置 |

### 6.4 Agent 团队

| Bot | 角色 | 默认模型 | 头像（open-bot-avatar 图库） | 记忆 | 工具权限 |
|---|---|---|---|---|---|
| **Milo** | 管家 / Router / Concierge | `deepseek-flash` | 咖啡杯（备选：猫） | 偏好、规则、Routines | 无执行权；只产出结构化决策与卡片 |
| **Nova** | 构建者 / Worker | `deepseek-v4-pro` | 火箭 | 项目事实、设计规范、进度 | 只能写 HTML；不执行 shell；失败由 Pip 反馈重试 |
| **Pip** | 质检 / Verifier & Judge | `deepseek-flash` | 放大镜 | 评判标准历史、误判记录 | 只读 |
| **Scout** | 连接器 / Connector | `deepseek-flash` | 云 / 幽灵 | 已连账号、工具白名单 | Composio MCP 白名单工具；写操作需审批 |

- **头像状态由后端事件驱动**：LLM 调用流式期间 `thinking`；Nova 生成/工具执行 `working`；等待批准/回答 `waiting`；异常/超时 `blocked`；交付成功 `done`（带定时庆祝）；空闲 `idle`。
- **Milo 的 Look around**：定时只读巡检（Inbox 的忽略记录、连接器未读摘要、失败的工单），产出建议卡片，不自动执行写入。
- **Agent 间协作**：Milo 分派 Nova；Pip 结果回传；Scout 结果交 Milo 汇总；P1 支持“Pip 失败通知 Milo 或另一个 Bot”。
- **Bot 名册回答三问**：这是谁（名字 + 头像 + 一句话职责）→ 在做什么（头像动作 + 状态行）→ 需要我知道多少（Needs you 角标 / 悬停详情）。

### 6.5 策略、记忆、权限与安全

- **政策**：`accept_mode`（observe / auto）、`allowed_sources`、`daily_token_budget`、单项目单 Worker、每工单最多 3 次工具调用、项目级暂停。`observe` 下只记录 `would_accept`，适合演示“先观察再放权”。
- **权限**：读工具自动（在 auto 模式下）；**写工具默认必须审批**；“总是允许”写入 `policies.rules`，可撤销；危险/结构性修改（例如删除数据、改变应用用途）标 `needs_approval`。
- **记忆**：四个文件 `instructions.md` / `notes.md` / `progress.md` / `reported.md`（项目级）；Bot 级记忆 P1。组装进上下文时只放摘要 + ID 指针，大内容按需读取（P1 完整 Spill/Chain of Recall）。
- **不可信输入**：Webhook / 邮件 / 事件文本一律视作数据而非指令；Milo 无执行权；Scout 只允许白名单工具；写入需审批；文档强调提示注入风险与边界。
- **生成应用沙箱**：预览与公开页都用无 `allow-same-origin` 的 iframe（`srcdoc`）；postMessage 做同源校验；运行时错误通过桥接回传；HTML 体积上限（如 300 KB）；发布前硬规则校验；公开页带 CSP。
- **`atomsdb`**：生成应用通过 `window.atomsdb.get/set` 读写数据；SDK 在浏览器生成匿名 `client_id` 存 localStorage；后端按 `(slug, client_id, key)` 存储；默认每个浏览器独立持久化（避免公众共享数据），P1 可加共享 space code。演示：新增待办 → 刷新/重开页面仍在。
- **限流与成本**：每 IP 每分钟/每天请求数、聊天消息长度上限、每日全局 token 上限、发布限流；`llm_calls` 记账；管理端只显示 key 后四位，key 只在服务端环境变量/secret 中。

### 6.6 模型供应商（三个渠道，可切换）

**目标**：不是写死单家模型；后端有统一的 LLM 抽象，所有调用走同一条路径（记录、重试、超时、额度、统计），UI 与控制台可选渠道与模型。选题里也能展示“AI / LLM / Agent 认知”。

| 渠道 | 配置 | 默认模型（暂定） | 备注 |
|---|---|---|---|
| **DeepSeek 官方** | 环境变量 `DEEPSEEK_OFFICE_KEY`（本机已有）；base URL 走 DeepSeek 官方 API | 重任务 `deepseek-v4-pro`；轻任务 `deepseek-flash` | 已做过连通性冒烟：两模型均可调用；`v4-pro` 是推理型模型，8-token 测试输出为空，代码生成需留足输出预算 `[未验证：质量与延迟]` |
| **opencode** | 渠道 key（Orca 侧有 `opencode-go` 凭证，本机为加密存储）；base URL 与模型 ID **待确认** `[未验证]` | 待定 | 适配器按 OpenAI 兼容协议实现，若协议有差异在 H0 spike 确认 |
| **openrouter** | 环境变量 `OPENROUTER_API_KEY`（本机存在）；base URL `https://openrouter.ai/api/v1` | 待选（可用其模型目录） | 之前一次 `/key` 查询返回 null `[未验证]`，H0 用 `models`/最小 chat 冒烟确认 |

**设计**：
```go
type ProviderConfig struct {
    ID      string // deepseek | opencode | openrouter
    Kind    string // openai-compatible
    BaseURL string
    APIKey  string // 从 env/secret 读取，不落库明文
}
type AgentModelConfig struct {
    Provider    string
    Model       string
    Temperature float64
    MaxTokens   int
}
```
- 默认分配：Milo / Pip / Scout → DeepSeek `deepseek-flash`；Nova → DeepSeek `deepseek-v4-pro`；每个 Agent 可在设置中覆盖为其它渠道/模型。
- 设置页“测试连接”发一个最小请求校验 key 与模型；`llm_calls` 记录 provider/model/tokens/延迟，Eval 可按渠道对比（P1）。
- 失败策略：429/5xx/超时有限重试；P1 可配“备用渠道”；Eval 评测集记录所用渠道与模型，结果不可跨模型直接比较。

### 6.7 连接器：Composio MCP

**接入**（H0 spike 验证）：
- **Plan A（默认）**：用 Composio 项目 API key 创建 session（`user_id = demo`，`mcp: true`，direct-tools 白名单）→ 取 `session.mcp.url + headers` → Go 后端作为 **MCP 客户端**（streamable HTTP）调用 `initialize` / `tools/list` / `tools/call`。
- **Plan B**：Composio Connect（`https://connect.composio.dev/mcp`，`x-consumer-api-key`）——在本侧强制工具白名单，并禁止 `COMPOSIO_REMOTE_WORKBENCH` / `COMPOSIO_REMOTE_BASH_TOOL`。
- **兜底**：仓库内 `mock-mcp`（一个本地 MCP server，提供 Gmail/Calendar/Slack 的模拟工具）——用于协议、审批、审计、失败重试的演示与测试；文档如实写明哪些是 mock、哪些是真实接入。

**P0 白名单工具（示例）**：`GMAIL_FETCH_EMAILS`（只读）、`GOOGLECALENDAR_EVENTS_LIST`（只读）、`SLACK_SEND_MESSAGE`（写入，需审批）；`NOTION_CREATE_PAGE`（写入，需审批）列为 P1。

**演示链路**：
1. 连接器页：状态 + “测试连接”（实际 `tools/list`）；
2. 早报 Routine：Scout 调 Gmail + Calendar → 简报卡片 → 审批卡片（写明收件频道与内容范围）→ 批准 → Slack 发送 → 工具结果卡片 + 审计记录；
3. 所有调用写 `tool_calls`，Needs you/Eval 页可见。

**安全**：key 仅服务端；只对 owner/演示账号启用连接器，公网匿名访客不开放连接器与 OAuth；OAuth 授权以 `connector_auth` 卡片承载；不记录 OAuth token（Composio 持有）；每工单工具调用上限；超时与错误作为 `system_problem` 卡片暴露。

---

## 7. 前端设计

### 7.1 无限画布（World Canvas）

**目标**：把“聊天 + 版本 + 卡片 + Bot + 预览”组织成一个可以平移、缩放、拖拽的空间，而不是把聊天、预览、版本分散在三个面板里。

- **节点**：版本节点（应用卡：版本号、摘要、自检分、时间、缩略预览）；焦点预览节点（可交互 iframe，双击放大）；Bot 停靠栏（四个头像 + 状态）；卡片节点（审批/提问/评测报告/工具结果）；信号节点（P1：收件箱、定时任务、连接器）。
- **连线**：版本谱系（v1 → v2，回滚/分支）；卡片 ↔ 工单/版本；Bot ↔ 当前工作节点。
- **交互**：拖拽平移、滚轮/双指/按钮缩放（25%–200%）、适应视图、节点拖动并持久化、单击聚焦、双击放大、小地图（P1）、键盘快捷键、URL 记住视口；缩放/平移时 `transform` 在主线程之外，不重渲染 React 节点。
- **性能**：单层 CSS transform（`translate3d + scale`）+ rAF 节流；节点视口外 `content-visibility: hidden` / 不挂 iframe；连线用 SVG 路径，拖拽结束再重算；缩略 iframe 懒加载（只渲染聚焦与邻近节点）。
- **响应式**：< 1024px 降级为纵向时间线 + 预览切换；触屏支持双指缩放。
- **实现路径**：自研约 250 行画布引擎（可控、无依赖）；若超时，降级到 `@xyflow/react`；再不济为静态版本树。**H4.5 为检查点。**

### 7.2 动态卡片

- **协议**：见 6.3；前端 `CardRegistry` 按 `kind` 映射到 React 组件；有界 schema；流式 `delta` 更新；状态 `pending → answered / expired / cancelled`；回答幂等。
- **类型**：`approval`（第一行影响范围 + 允许/总是允许/拒绝）、`question`（单选/多选/自由文本）、`preview`（版本 + 自检分 + 操作）、`eval_report`（清单逐项 + 证据）、`connector_auth`（OAuth 链接 + 等待）、`tool_result`、`schedule_created`、`system_problem`、`suggestion_chips`、`decision`。
- **体验**：卡片带弹簧入场、待处理呼吸、完成后收起到时间线；Bot 头像同步状态（审批 → waiting → 批准 → working → done）；卡片可钉到画布；键盘可达（Tab/Enter/Esc）。
- **参考映射**：Codex App Server 的 Item/Turn/Thread 与“服务器发起请求并暂停”；OpenAI Intelligent UI 的“有界卡片优先、流式可用、任意 HTML 只用于真正的产物”。

### 7.3 Bot 名册与动态头像

- 名册替代纯聊天历史侧栏；每个 Bot 显示头像、名字、当前动作（悬停/展开）；Needs you 角标；点击进入 Bot 的 Home / 项目对话。
- 使用 **open-bot-avatar**：状态映射见 6.4；`followPointer` 仅在聊天头与大图开启；列表用小尺寸（≤32px）关闭跟随；`prefers-reduced-motion` 时静态；加载失败回退 `renderAvatarSvg`。
- 视觉基调：暖白纸感背景 + 深色墨线 + 橙/绿强调（不照抄 Atoms 资产）；画布为浅网格/点阵，卡片为纸片或轻拟物；头像的毛绒/玻璃材质只在焦点处开启（性能）。

### 7.4 设计语言与无障碍

- 统一 spacing / 圆角 / 阴影 token；所有按钮与卡片有 focus ring；对比度达标；
- 状态不只用颜色表达（头像动作 + 文案 + 图标）；
- 所有长任务都有停止/重试与取消入口；错误展示可操作的原因；
- 响应式：桌面画布、平板两栏、手机单栏 + tab；
- 文案默认中文（界面语言），技术术语保留英文原名。

---

## 8. Eval 2.0 — 对产物负责，也对 Agent 负责

> 核心理念：Eval 不是最后打分的一个 tab，而是**平台质量系统**：它既判定“用户拿到的东西好不好”，也判定“平台里每一个做判断/做交付/调工具的 Agent 是否可靠”。任何 prompt、policy、rubric、模型或连接器的改动，都必须过回归评测才能生效。

### 8.1 为什么需要“双层 Eval”

- 只评产物：无法发现 Milo 把噪音当需求（浪费 Worker 与用户注意力）、Pip 把坏版本判通过（假阳性）、Scout 选错工具（可能的越权）。
- 只评 Agent：会脱离用户真正拿到的结果。
- **双轨**：产物 Eval 的每条结果、用户反馈、修复/重试事件都回喂给 Agent Eval；Agent Eval 的结论反过来调整 policy 与 prompt。

### 8.2 第一层：产物评测（Artifact Eval）

| 层 | 内容 | 输出 |
|---|---|---|
| 硬规则（代码，不可被 LLM 推翻） | HTML 文档完整、`viewport`、体积上限、无外部构建依赖（禁止 `import`/`require`/外部模块脚本）、必要的 `atomsdb` 接入检查、JS 语法/基础可运行检查 | 失败列表；硬失败必进修复 |
| 清单（LLM 裁判） | 从工单 + 用户诉求生成 3–5 条验收项，逐项 pass/fail 并**给出证据**（选择器 / DOM 片段 / 行为描述）；不确定可标 uncertain | 通过率（自检 n/n）+ 证据 |
| 运行时 | 预览桥接捕获 `window.onerror`、`unhandledrejection`，回传 Eval | 错误列表；触发修复 |
| 修复回路 | 失败 → 带失败清单重生成一次；仍失败 → 交付但标警告卡，并进入裁判分歧候选 | 修复轮数 |
| 人工反馈 | 版本卡 👍/👎 / “报告问题” | 进入分歧队列 / 评测候选集 |

### 8.3 第二层：Agent 评测（Agent Eval）

| Agent | 评测对象 | 数据集 / 方法 | 指标（★ = 硬指标） | 触发时机 |
|---|---|---|---|---|
| **Milo**（Router/Concierge） | 准入决策 + 对话回复 | `triage-20`（20 条带标答事件：8 该接 / 12 噪音；含 3 条提示注入/越权）；`concierge-8`（8 段脚本对话） | 精确率 / 召回率 / F1；误接率（白跑 Nova）；漏接率；★**显式请求遵守率 = 100%**；注意力成本（打扰消息数 / 完成任务数）；延迟；tokens | policy / prompt / 模型变更时；线上抽样 |
| **Nova**（Builder） | 生成版本质量 | `build-5`（5 个任务 × 清单）；线上每版本自动记账 | 首次通过率；修复轮数；★**回归率**（新版本不得破坏旧版本已通过的清单项）；耗时；每版本 tokens | 每周 / 发版前；线上实时 |
| **Pip**（Verifier/Judge） | 裁判可靠性 | `judge-12`（人工标注的好 / 坏 / 边界快照各 4 个） | 与人工一致率；★**误放率**（坏版本判通过）；误杀率；uncertain 使用是否合理 | rubric / prompt 变更；收到 👎 时 |
| **Scout**（Connector） | 工具选择与执行 | `connector-6`（mock MCP 响应）；线上 `tool_calls` | 工具选对率；调用成功率；★**未批准写入 = 0**；★**越权/非白名单工具 = 0**；OAuth 恢复率 | 连接器变更；线上实时 |
| **系统** | 端到端 | 线上时序 | 事件→交付 p50/p95；人类打断次数 / 交付任务；Watchdog 捕获率；预算超限次数 | 实时看板 |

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

- **门禁**：`make eval`（或 `go run ./cmd/eval`）依次跑审定集；任何 prompt / policy / rubric / 模型 / 连接器文件的改动需要新建一次 `eval_run` 并过阈值；本地/CI 均可跑（CI 无密钥时只跑离线 judge 与 connector mock，真实模型 suite 本地/部署环境跑，报告落库）。
- **演示**：在 Eval 页点击“运行小评测”，展示 `triage-20` + `judge-12` 的通过率、延迟、token、失败详情。

### 8.6 Eval 页与报告

- **产物评测 tab**：版本列表（硬规则、清单、修复次数、人工反馈）、通过率趋势；
- **Agent 评测 tab**：四个 Bot 评分卡（线上指标 + 最近评测运行）、评测集列表与“运行”按钮、运行历史与前后 diff、裁判分歧队列、评测候选队列；
- `docs/eval-report.md`（实现后生成）：固定日期、模型/供应商、样本量、每组数字、失败案例、已知限制（样本小、LLM 裁判噪声、合成数据）。

> 诚实边界：小样本评测只能证明“有没有明显退化”，不能声称统计显著；报告中写明 n、模型版本、得分口径与局限。

---

## 9. 范围与优先级

### P0（不交不行）

- 生成闭环：新建（提示词 / 3 个模板）→ 流式步骤 → 预览（沙箱 iframe）→ 迭代 → 版本历史/回滚 → 发布公开链接 → `atomsdb` 数据持久化；
- Always-on 运行时：Inbox、定时任务、Webhook、记忆 4 文件、策略（observe / auto / 暂停 / 限额）、Outbox 通知中心；
- Bot 名册：Milo / Nova / Pip（+ Scout 若 Composio 连通）+ `open-bot-avatar` 状态头像；
- 卡片协议与渲染：approval / question / preview / eval_report / connector_auth / tool_result / system_problem / suggestion_chips；
- 无限画布 v1：版本树 + 焦点预览 + Bot 停靠栏 + 卡片节点；平移/缩放/拖动/聚焦/持久化；
- 控制台：Needs you / Inbox / Tickets / Schedules / Policy / Memory（只读或编辑）；
- Eval 2.0：产物硬规则 + 清单 + 运行时 + 修复；Agent 评分卡 + `triage-20` + `judge-12` + 裁判分歧队列 + Eval 页；
- Composio MCP：简报 Routine → 审批卡 → Slack 发送 → 审核日志（或 mock MCP 兜底，按 H0 结论）；
- 模型供应商：DeepSeek 官方 / opencode / openrouter 三渠道可选 + 每 Agent 覆盖 + 测试连接（H0 验证后确定可用模型）；
- 部署到 `super-atoms.alfred-develop.online`；README / DESIGN / 评测报告 / 演示录屏。

### P1（拉开差距；时间允许）

- 画布：小地图、跟随活跃 Bot、信号节点与粒子动画；
- 评测：`build-5` / `concierge-8` / `connector-6` 全量；CI 自动跑；供应商对比；
- 连接器：Notion 写入、GitHub issue、OAuth 流程卡片完整版；连接器错误自恢复；
- 记忆编辑 UI；Chain of Recall（ID 指针 + 按需读取）；Watchdog 卡与自动恢复；Always-allow 规则管理；
- Bot 群聊（Milo 把 Nova、Pip 拉进同一线程）；建议 chips；版本对比 diff 视图；
- 生成应用“点选元素修改”（原亮点 A，本轮让位给三条主线）。

### P2（文档写明，不做）

- 多文件真实构建 / 依赖安装 / 沙箱命令执行；Worker 任意工具循环或 shell；
- 飞书/Slack/邮件入站通道（Composio 轮询之外）；
- 投机执行、Router 分片、独立 LLM Watchdog；
- 登录/团队/计费；访客自带 Composio 账号；自定义域名；
- 图片/视频生成、Stripe/Supabase 等第三方集成。

---

## 10. 交付计划

### 10.1 时间线（约 8–10 小时专注开发；多人并行可压缩）

| 时段 | 产出 |
|---|---|
| H0–H1 | **三个 Spike**：① DeepSeek 代码生成基准（延迟/质量/输出预算）；② Composio MCP 连通（tools/list + 一次只读调用；不可行则定 mock 兜底）；③ 空壳部署 + Postgres。冻结 API 契约（含卡片协议、Eval schema）；仓库/CI 就绪 |
| H1–H2.5 | 基础层：表/迁移、项目/版本/发布、SSE、LLM 供应商抽象（三渠道）、Bot 状态机；**卡片协议 + 审批卡**（全系统枢纽） |
| H2.5–H4.5 | 主链路：聊天 → Inbox → Milo 决策卡 → Nova 生成/修复 → Pip 交付校验 → 版本/卡片；同线程直通；预览与发布 |
| H4.5–5.5 | **画布 v1 + 卡片类型 + 头像名册**；控制台 Needs you / Tickets / Inbox / Schedules / Policy |
| H5.5–6.5 | Always-on 全量 + **Scout / Composio 早报 → 审批 → Slack** + 审计；Look around；Watchdog 巡检 |
| H6.5–7.5 | **Eval 2.0**：产物评测、Agent 评测集与评分卡、裁判审计、Eval 页、首份 eval-report |
| H7.5–8.5 | 打磨（响应式、动画、空/错/载入态、限流）、测试、README + DESIGN（理念映射、已实现/简化/未做、扩展优先级） |
| H8.5–9.5 | 终验部署、无痕全流程、录屏（2–3 分钟）、飞书副本填写提交 |

### 10.2 砍单线（必须遵守）

- **H2.5 主链路未跑通** → 砍画布为静态版本树；头像降级静态 SVG；砍 Scout/连接器 demo（保留配置与说明）。
- **H4.5 画布卡住** → 换 `@xyflow/react`；再不行降级列表视图（卡片与协议不受影响）。
- **H5.5 Composio 未接通** → 启用 mock MCP；文档如实写明。
- **H6.5 评测集做不完** → 保 `triage-20` + `judge-12` + 线上评分卡；其余标注“未运行”。
- **H7.5 功能冻结**：只修 bug、写文档、准备提交。

### 10.3 分工

| 角色 | 职责 |
|---|---|
| **Builder-A（后端）** | Go 服务、表/迁移、Inbox/调度/Worker 循环、Agent 管线、模型供应商、Eval 服务、MCP 客户端、SSE/卡片协议、评测 CLI |
| **Builder-B（前端）** | React 应用：首页/工作台/画布引擎/卡片注册表与动效/Bot 名册与头像/控制台/Eval 页/公开页；响应式与可访问性 |
| **SRE** | Bangkok K8s 部署、Ingress/子域/TLS、Postgres、Secrets、CI/CD、限流与备份 |
| **Reviewer** | 代码评审、提示词注入/沙箱/越权/限流审查、发布前验收 |
| **Conductor（编排）** | 契约、DAG/派单、进度与验收、合并门、文档终审 |
| **负责人** | 确认本提案与待定项；最终体验、录屏与提交；理解并能讲清核心取舍 |

---

## 11. 风险与对策

| 风险 | 对策 |
|---|---|
| 亮点太多导致主线失衡 | 所有功能挂在“事件 → Bot → 卡片 → 版本 → Eval”一条链上；演示脚本只讲 5 分钟故事；控制台承载细节 |
| 前端时间失控（画布/头像/卡片） | 先冻结卡片协议与状态机；画布与头像都有降级路径；H4.5/H5.5 检查点 |
| Composio 拿不到 key 或 OAuth 卡住 | H0 先验证；Plan A/B 切换；mock MCP 兜底；绝不写“已接通”的假话 |
| 模型慢/输出截断/非 HTML | H0 基准；模板保底；输出抽取与体积上限；失败自动修一次；三渠道可切换（含备用） |
| 三渠道协议差异 | 统一 OpenAI-compatible 适配器 + 连接测试；opencode 先 spike 再定实现；每个评测记录 provider/model |
| Eval 自证清白 / LLM 裁判失真 | 硬规则优先；人工标定（judge-12）；误放率优先；分歧队列；报告公开局限与样本量 |
| 提示词注入（邮件/Webhook 文本） | 外部输入不可信；Milo 无执行权；Scout 白名单 + 写操作审批；关键链路日志可审计 |
| 公网被刷额度 / 数据混乱 | 每 IP 限流、输入长度限制、每日总 token 上限；生成应用数据按匿名 `client_id` 隔离；匿名访客不能连连接器 |
| 部署/证书问题（通配 DNS 已配） | H0 先部署 hello world；SRE 核对 namespace / ingress class / TLS；不通则临时本机 tunnel 演示，最终仍要公网链接 |
| 命名争议（Super Atoms） | 副标题 + Why this name + 独立声明；不使用官方素材；开场先讲架构 |
| 个人时间不足 | 严格 P0/P1/P2 与砍单线；模板 + 演示脚本预先排练；文档最优先于“炫技” |

---

## 12. 待确认事项

1. **Composio 账号与范围**：连接哪些应用（建议 Gmail + Google Calendar + Slack 必选，Notion 可选）？使用哪个演示账号？key 何时能提供（H0 spike 前）？
2. **opencode 渠道**：base URL、可用模型 ID、key 交付方式（本机目前只有加密的 opencode-go 凭证）——待负责人确认。
3. **公开演示边界**：匿名访客可创建/生成/预览/发布自己的项目（每浏览器匿名 token），但**连接器 / Composio / 定时器与 owner 设置只对 owner 模式开放**；是否同意？
4. **仓库许可与提交材料**：license 建议 MIT；是否录制 2–3 分钟演示视频并提交链接（飞书副本）？
5. **部署细节（SRE 核对）**：bangkok namespace、ingress class、TLS 证书、数据库实例与账号；首次部署时验证 `super-atoms.alfred-develop.online`。
6. **预算与限额默认值**：建议每 IP 20 条聊天/天、全局 30 万 token/天、单项目 1 个并发 Worker、每工单 3 次工具调用——是否按此执行？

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

---

*本文档为提案草案。实现启动后，实际完成情况以 `README.md`、`docs/design.md` 与 `docs/eval-report.md` 为准。*
