# 项目复盘（Retrospective）

> **日期**：2026-12-29（W9-D #93） · **对象**：Super Atoms 笔试项目（截至 `main@fc27a49`，W9-A/B/C 已合入，W8 已部署）  
> **口径**：本复盘引用的数字均来自仓库已有证据文件（[`implementation/`](implementation/README.md)、[`eval-report.md`](eval-report.md)、[`demo-script.md`](demo-script.md)、[`submission-checklist.md`](submission-checklist.md)）；未实测内容标 `[未验证]`；不复述真实线上域名与部署密钥。  
> **相关**：[提案 §1 笔试要求](proposal.md)、[工程文档索引](engineering/README.md)、[架构文档](architecture/README.md)。

## 0. 结论先行

- **交付形态完整**：可运行 Web 应用 + 公网入口（部署证据见 [`implementation/deploy-log.md`](implementation/deploy-log.md) W8 记录）+ 公开源码 + 文档四件套（提案/架构/API/ADR）+ Eval 报告 + 演示脚本；核心“一句话 → 生成 → 预览 → 迭代 → 发布 → atomsdb 持久化”主链有生产真实 LLM 通过一次的证据与本地非 LLM 全量门禁证据。
- **工程厚度超出“Demo”**：事件驱动的 Router/Worker、匿名 owner 隔离、HITL 暂停恢复、构建沙箱、发布子域、Eval 2.0 套件、World Canvas、Issues DAG、Skills 市场、Formal 模型（3 个 TLA+ 模型）与限流/预算都在仓库里，并有对应 ADR/文档/测试。
- **最弱的三处**：① 真实外部能力仍有未验证项：真实 Composio 已接入并通过真实 API 冒烟（auth config 解析 / connect link / Session MCP probe / GMAIL_FETCH_EMAILS 真实调用），但**浏览器 OAuth 同意往返**、真实 AIGC、真实 GitHub 技能安装、真实暂停 run 的浏览器恢复未验证；② 单机单副本部署，多副本并发/限流/DB 级 run 准入未验证；③ 匿名 owner 无真实注册/团队，演示共享模式牺牲逐人隐私；另外 AI 工具账单材料需负责人补。
- **最具差异化的地方**：把 Anthropic always-on 五件套与 DeepSeek Harness Super-agent 落到一个真实可运行的应用生成产品里，而不是停留在架构图；并在“记忆注入/画布控制面”等差距上保持文档诚实。

---

## 1. 对照笔试要求逐项核对

来源：[`proposal.md` §1.1](proposal.md)（笔试要求摘录；完整以飞书原文为准）。

| 要求 | 我们的交付 | 证据链接 | 达成度 |
|---|---|---|---|
| **交付形态**：可运行网页应用，由智能体完成代码/应用生成，并以可视化网页展示结果 | React SPA 工作台 + FastAPI/Worker/Postgres + stateless 构建沙箱；Milo → Nova（文件工具）→ 构建 → Pip → 版本 → 预览/发布（`pv-*` / `<slug>` 子域） | [`architecture/README.md`](architecture/README.md)、[`implementation/gate-final.md`](implementation/gate-final.md)、[`demo-script.md`](demo-script.md) | **达成** |
| **功能：真实交互体验（非静态页）** | 流式 Milo 对话、消息队列/停止、卡片审批/回答、SSE 重放、画布拖拽/分组/上传/AIGC mock、Issues 看板拖拽/DAG/抽屉、文件只读/编辑 | [`architecture/04-runtime-views.md`](architecture/04-runtime-views.md)、`evidence/w2`、`evidence/w7`、`evidence/w8` | **达成**（真实暂停 run 的浏览器恢复 `[未验证]`） |
| **功能：数据持久化** | PostgreSQL 领域表 + Agno 表 + Procrastinate 队列；`atomsdb`（`app_state`）按命名空间/client 持久化；P0 资产本地/PVC | [`api/09-apps-runtime.md`](api/09-apps-runtime.md)、`evidence/w2/publish-atomsdb`、`evidence/final/gate-final/publish-atomsdb` | **达成** |
| **功能：核心主流程** | 首页一句话 → Inbox → Milo 决策 → Ticket → Nova → 构建/页面验证 → Pip → Version → 预览 → 发布 → atomsdb → 刷新持久 | [`implementation/gate-final.md`](implementation/gate-final.md) §9.2 / `evidence/w4/e2e-retest/README.md`（生产真实 LLM 一次，276.6s，V1 verified 10/10） | **达成**（真实 LLM 路径通过 1 次，样本有限） |
| **功能：至少一个延展能力** | 实际交付远超一个：Always-on（定时/Webhook/Inbox/记忆/策略/Outbox）、Super-agent（Router/Worker/HITL/看板/DAG）、Eval 2.0、World Canvas + 资产/AIGC mock、Skills 市场、连接器 owner 账号 + 按 Agent 授权（真实 Composio 已接入，浏览器 OAuth 同意往返 `[未验证]`）、限流/token 预算 | [`engineering/README.md`](engineering/README.md)、[`adr/README.md`](adr/README.md) | **达成**（其中真实 AIGC/真实 GitHub 安装/浏览器 OAuth 同意往返 `[未验证]`） |
| **无需注册流程** | 首次访问 `POST /api/session/bootstrap` 下发 `sa_owner` HttpOnly Cookie；默认项目 + 内置技能 + 系统默认 Provider；支持演示共享 owner 开关（ADR-0017） | [`engineering/identity-and-isolation.md`](engineering/identity-and-isolation.md)、[`adr/0016`](adr/0016-anonymous-owner-bootstrap.md)、[`adr/0017`](adr/0017-demo-shared-owner-mode.md) | **达成** |
| **交付物 ① 线上可测试链接** | `https://super-atoms.example.com`（占位写法；真实域名与部署 SHA 见 [`implementation/deploy-log.md`](implementation/deploy-log.md)）；`/health/ready` 四检查 ok（W8 记录） | [`implementation/deploy-log.md`](implementation/deploy-log.md) §24、[`submission-checklist.md`](submission-checklist.md) | **达成**（演示共享模式下公开可写，需备份纪律） |
| **交付物 ② GitHub public 源码** | `https://github.com/AlfredChaos/super-atoms`（README 声明 public）；仓库含代码/迁移/测试/部署/文档 | 根 [`../README.md`](../README.md)、[`submission-checklist.md`](submission-checklist.md) §1 | **达成** |
| **交付物 ③ 简明说明文档（思路取舍/完成度/后续优先级）** | 根 README（定位/快速开始/已知限制/路线图）+ 本批 W9 深潜 + 提案/架构/API/ADR + 复盘 | 根 [`../README.md`](../README.md)、[`proposal.md`](proposal.md)、[`architecture/README.md`](architecture/README.md)、[`adr/README.md`](adr/README.md)、[`engineering/README.md`](engineering/README.md)、本文 | **达成**（文档量大，但入口清晰） |
| **提交方式：飞书副本字段** | 可复制字段清单已备；**未打开/未修改飞书文档** | [`submission-checklist.md`](submission-checklist.md) §4 | **待负责人** |
| **评分维度：完成度** | 主链 + 10 类卡片 + 画布/资产 + Issues/看板/DAG + 技能 + 连接器 mock + Eval + 限流/预算；真实大模型主链一次通过 | [`implementation/gate-final.md`](implementation/gate-final.md)、[`eval-report.md`](eval-report.md) | **达成（有保留）** |
| **评分维度：工程思维** | 24h 墙钟切片（T0 spike → S0 → S1 主链 → W2 并行 → W3 加固 → W4–W8 迭代）；ADR 20 篇；领域/运行时边界；幂等/锁/唯一约束/乐观锁；形式化 3 模型；诚实记录未验证与取舍 | [`adr/README.md`](adr/README.md)、[`implementation/plan.md`](implementation/plan.md)、[`engineering/quality.md`](engineering/quality.md)、[`engineering/idempotency.md`](engineering/idempotency.md) | **达成** |
| **评分维度：用户体验** | 三栏工作区、Apricot Paper 设计 token、Bot 动态头像、活动卡/流式、卡片交互、Issues 看板/DAG、画布、响应式窄屏与降级；W7/W8 视觉回归证据 | `evidence/w3/ux`、`evidence/w7/visual`、`evidence/w8/`、[`demo-script.md`](demo-script.md) | **达成（有保留：首次加载信息密度高、真实暂停 run 无演示）** |
| **评分维度：创新性** | Super-agent Router/Worker + Inbox + Watchdog + Eval 2.0 + World Canvas + 画布-AIGC 控制面论点；在同类“聊天生成页面”产品里有明确的架构主张 | [`engineering/super-agent-architecture.md`](engineering/super-agent-architecture.md)、[`engineering/world-canvas-and-aigc.md`](engineering/world-canvas-and-aigc.md)、[`adr/0019`](adr/0019-super-agent-framework.md)、[`adr/0020`](adr/0020-canvas-aigc-control-plane.md) | **达成（画布控制面是愿景，P1/P2 未实现）** |
| **评分维度：可交付性** | 单命令本地启动/验证、K8s 部署手册、门禁证据、公开源码、MIT、第三方许可登记；外部依赖缺失显式失败不伪造 | 根 [`../README.md`](../README.md)、[`implementation/deploy.md`](implementation/deploy.md)、[`submission-checklist.md`](submission-checklist.md)、`THIRD_PARTY_NOTICES.md` | **达成（真实外部服务未接通，SRE 待办未做）** |
| **工具政策：鼓励 AI 工具 / 可选账单加分** | 使用 AI coding 并行施工与多轮审查（见 `docs/implementation/plan.md`、各 gate） | [`submission-checklist.md`](submission-checklist.md) §4（“AI 工具账单截图由负责人补”） | **未完成（需负责人提供账单/截图）** |

---

## 2. 评分五维自评（保守–乐观区间与理由）

> 说明：以下是**面试官视角的自我估计**（5 分制），不是官方分数；区间左端是“严格评审/只读代码”的保守分，右端是“完整看文档+演示”的乐观分。打分依据尽量指向可核对产物，避免自我感觉。

| 维度 | 保守–乐观 | 最强依据 | 扣分点 / 不确定性 |
|---|---|---|---|
| **完成度** | **4.0 – 4.6** | 主链端到端可运行；生产真实 LLM 主链一次通过（V1 verified 10/10、发布、atomsdb 跨刷新）；非 LLM 门禁 0 blocker + 5 accepted risks；Web 证据 3 journeys 通过；`clarify` 已合入（`9cc8b56`）；真实 Composio 已合入并通过真实 API 冒烟（`fc27a49`：auth config 解析 / connect link / Session MCP probe / GMAIL_FETCH_EMAILS 真实调用） | 真实 LLM 只验证 1 次生成 + 1 次闲聊；真实 Composio 浏览器 OAuth 同意往返未实测，真实 AIGC/GitHub 技能/暂停 HITL 未验证；`build-5 / concierge-8 / connector-6` Eval 套件 planned；`memory_notes` 未接入、Milo 可写 Issue done、`triage-20` 无 clarify 标答（见 §5） |
| **工程思维** | **4.2 – 4.7** | ADR 0001–0020 + ARC42/C4 + API 契约 + 状态机/幂等/并发/权限文档；T0 spike 冻结契约；TLA+ 3 模型；领域/运行时边界与导入检查；限流/预算/审计；W7 文档一致性核对（292 条相对链接 0 失效）；本批深潜主动披露差距 | 单进程内限流/事件锁不支持多副本；`idempotency_keys.request_hash` 不校验；入队非 transactional outbox；Watchdog 无 LLM 判断；部分代码存在“文档/计划先行、实现后补”的漂移风险（W7 核对 12 处、W9 发现 3 处） |
| **用户体验** | **3.8 – 4.4** | 三栏工作台、Apricot Paper 设计系统、活动卡/流式 Milo、卡片协议（审批/提问/预览/评测）、Issues 看板/DAG/抽屉、World Canvas、响应式窄屏、空/错/加载态；W7/W8 多轮视觉对齐与截图证据 | 学习成本偏高（页面与概念多）；真实暂停 run 的 HITL 现场演示只能 stand-in；部分页面信息密度大；未做用户测试/可用性量化；演示依赖提前准备数据 |
| **创新性** | **3.8 – 4.5** | 把 always-on 五件套 + Super-agent（Router/Worker/Thread 直通/Decision/Ticket/Watchdog）落到真实产品；Eval 2.0 同时评测产物与平台 Agent；World Canvas 承载版本/卡片/Bot/资产；AIGC 控制面论点与 3 阶段路线 | 行业同类“vibe coding + 工作台”不少，差异在架构深度；画布当前联动浅，控制面还是愿景；投机执行/多 Worker 并行/Eval 运行时准入/LLM Watchdog 未做；创新是否被评审认可取决于演示能否讲清“为什么不是又一个聊天生成器” |
| **可交付性** | **3.6 – 4.3** | 公开仓库 + 线上部署 + 部署/回滚手册 + 一键本地验证 skill + 门禁证据 + MIT + 第三方许可；外部失败显式返回错误（不伪造）；真实 Composio 已接入并通过真实 API 冒烟（浏览器 OAuth 同意往返待测） | 匿名 owner 无注册/团队；演示共享 owner 公开可写；单机单副本 + 本地 PVC，SLA/备份策略未产品化；SRE 待办（PG 定时备份、DATA_DIR 备份、ResourceQuota、NodePort 防火墙）未做；真实外部依赖缺 key 时仍不可用（Composio/AIGC）；AI 账单材料待补；飞书提交待 owner |

**最强项**：工程思维（设计文档、契约、门禁、形式化与诚实披露形成闭环）。  
**最弱项**：可交付性中的“真实外部能力与运维成熟度”（真实 AIGC/真实技能/多副本/备份；真实 Composio 已接入并冒烟通过，浏览器 OAuth 同意往返未测）与真实 LLM 稳定性样本量；其次是用户体验的可量化验证。

---

## 3. 时间线复盘（T0 → S0 → S1 → W2 → W3 → W4–W8 → W9）

> 依据：[`implementation/plan.md`](implementation/plan.md)、各门禁文档、git 历史（`git log --oneline --merges`）。小时间盒在计划里定义；实际执行按波次并行推进，以下按阶段总结，不编造精确耗时。

| 阶段 | 目标 | 交付 / 关键事件 | 门禁结论 | 返工 / 问题 |
|---|---|---|---|---|
| **T0**（spikes） | 6 个高风险点验证 + 契约冻结 | T0-01 Agno HITL/structured output/skills 物化；T0-02 Procrastinate+周期任务跨副本去重；T0-03 沙箱离线构建+Playwright；T0-04 Bangkok K8s/通配 TLS/Host；T0-05 Provider Registry + mock MCP + 本地资产存储；T0-06 前端栈（AI Elements/@xyflow/react/open-bot-avatar/CodeMirror） | GATE-T0：6/6 PASS，无回退（[`implementation/spike-report.md`](implementation/spike-report.md)） | Agno `output_schema` 静默降级 → 增加 `parse_structured_output` 严格校验；技能脚本安全 → 物化跳过 + `SafeSkills` |
| **S0**（脚手架） | 骨架 + CI/K8s 冒烟 | FastAPI/DB/Procrastinate、Vite+React SPA 壳层、builder-sandbox、CI 四 job、K8s 部署、`deploy.md` | GATE-S0 PASS | CI 按需发布（避免每次 merge 构建镜像）；沙箱缓存预热 |
| **S1**（唯一纵向主链） | 端到端主链通过 | DB schema/匿名 bootstrap、会话队列/SSE、Agent runtime 门面、Inbox→Milo→Ticket、Nova→构建→Pip→Version、预览/发布/atomsdb、前端工作台、`verify-super-atoms` skill | GATE-S1：PASS WITH RISK（268 passed/1 skipped；0 blocker；9 should-fix；主链用标注 seed stand-in） | 9 项 should-fix（含 `_runtime` 泄漏、overview 缺 conversation_id、应用 Host `/health/ready` 等）；`versions` 读 API 缺失补救（S1-09） |
| **W2**（并行铺开） | 补齐 P0 扩展面 | Issues 看板/DAG/抽屉、Canvas+资产+AIGC mock、Always-on（Inbox/定时/Webhook/记忆/策略/Outbox/Look around）、连接器 owner 账号+grants(mock)、Provider/Skills、Eval 2.0、前端完整页面 | GATE-W2：PASS WITH RISK（395 passed；5 should-fix；3 nit；无 blocker） | 5 should-fix：always-on 周期任务日志 KeyError、webhook 管理路由 Origin 豁免过宽、webhook 入站先读全 body、默认项目缺 bot 节点、内置技能种子路径 404；跨 owner/越权矩阵测试补强 |
| **W3**（加固与交付） | 安全矩阵/UX/最终部署/文档 | 安全矩阵（15 新测试、5 accepted risks）、UX 全量截图（1440×900/1280×800/390×844）、部署、README 重写、Eval 报告（mock）、演示脚本、提交清单 | GATE-FINAL：**GO（带残余风险）**（422 passed/1 skipped；前端 207 tests；sandbox 69；publish-atomsdb 12/12；eval-or-canvas 4/4；pages 15 路由；0 blocker） | 文档与实现不一致（W7 再核对修 12 处）→ 引入“以代码为准”的文档核对流程 |
| **W4**（真实 LLM 首跑） | 真模型主链跑通与缺陷修复 | 首页 `你好` 闲聊正常；待办生成 276.6s → V1 verified 10/10 → 预览/发布/atomsdb；修复 #50/#51（活动卡/刷新恢复）、#53（活动卡文案）、#47（watchdog 1800s） | 生产 E2E 通过一次（`evidence/w4/e2e-retest/README.md`） | 真实 LLM 暴露 mock/非 LLM 路径看不到的时序问题（活动卡状态、刷新后恢复、超时）；额度/耗时提醒写入演示脚本 |
| **W5**（Milo 真 LLM + 工具） | 从“只 triage”到“能办事的管家” | Milo 真实 LLM 对话（流式）与系统工具、异步自动命名、Markdown 渲染、头像动画、附件/预览内嵌/构建错误修复 | 合并 #54–#59；W7 实时 E2E 再验证（`evidence/w7/live-verify`） | 流式/工具/终止状态多轮调试；自动命名只在占位名时写入（避免覆盖手动改名）；工具白名单与审计边界逐步收紧 |
| **W6**（体验与架构对齐） | 工作台对齐原型、Milo 工具扩容、内置技能 | 设计 token、项目列表/详情、workbench 会话 tab/右栏/composer、Milo 24 工具（13 读+11 低风险写）、4 个内置技能、项目描述进入 Milo/Nova 提示词 | 合并 #60–#65 | 工具权限与“Milo 不直接写文件/发布”的边界反复确认；`remember` 只写 notes 而非全局；项目描述长度 4000 与提示词截断（800/2000/1200）拆分 |
| **W7**（平台化 + 视觉/实时验证） | 限流/预算/身份/形式化/性能/实时 E2E/视觉对齐/文档核对 | 限流与 token 预算（HTTP/消息/Webhook/SSE/run 并发/owner 日预算/全站日预算）、`DEMO_SHARED_OWNER`、TLA+ 三模型、性能优化、实时生产 E2E 与视觉回归、设置页整合、文档一致性核对 34 文件 | 部署记录 `deploy-log.md` §20–§22；W7 实时 E2E（`evidence/w7/live-e2e`） | 周期任务多副本去重假设需实测；限流是进程内（多副本限制写入文档）；Webhook 安全修复（Origin 豁免收窄）；预算阈值校准（生产 40M/60M tokens/日） |
| **W8**（Muse 对齐 + Soul + 手动编辑） | 视觉/交互贴近 Muse 原型；Agent 人设；文件可编辑 | 首页/工作台/右栏/画布 Muse 风格；项目三页/看板/DAG/Issue 抽屉；Agent Soul（迁移 0005，≤4000 字）+ `/agents` Soul 卡 + 技能选择器；手动编辑版本文件 API（迁移 0006，`manual_edit`）与文件编辑保存；全量部署 | `deploy-log.md` §23（web/worker/sandbox Running，迁移 head 0006，`health/ready` 200；CI attempt 1 有一次时间戳边界测试失败，attempt 2 通过） | 迁移 0005/0006 与部署备份/回滚；一次 CI 已知边界测试不稳定（秒边界）需修；视觉对齐经过多轮截图比对（`evidence/w7/visual` → `evidence/w8/pages`） |
| **W9**（收尾与深潜） | 设计文档补足 + 复盘 + 演示视频提案 + 三条并行功能线 | 本批：#93 六篇设计深潜 + 复盘 + 视频提案 + ADR-0018–0020 + 索引；并行 W9-A（home 路由 + Milo clarify + Issue 生命周期，`9cc8b56`）、W9-B（前端打磨，`fc26d17`）、W9-C（真实 Composio provider，`fc27a49`） | 三条功能线均已合入 `main@fc27a49`；W9-C 真实 API 冒烟通过（auth config 解析 / connect link / Session MCP probe / GMAIL_FETCH_EMAILS 真实调用），浏览器 OAuth 同意往返未实测 | W9-A 后 `clarify` 已落地（枚举/迁移 0007/提示词/对话轮；`triage-20` 未新增 clarify 标答）；W9-C 后连接器按 `COMPOSIO_API_KEY` 真实接入；文档阅读发现仍存差距：`memory_notes` 未注入、Milo 可写 Issue `done`、`request_hash` 不校验、owner 级 advisory lock 不存在、Scout 未接执行（见 §5） |

### 3.1 并行、门禁与返工的原因总结

- **DAG 并行有效的原因**：T0 先冻结 API/DB/SSE/卡片/Provider/Host 契约，W2 的 6 后端 + 5 前端按契约并行，冲突主要落在共享壳层/迁移/种子数据；W8 五片按前后端/视觉/API 切分，合并顺畅但有 2 个迁移编号要顺序。
- **门禁拦下的问题**：GATE-S1 的 9 should-fix、GATE-W2 的 5 should-fix（安全与日志两类）、GATE-FINAL 5 项安全 accepted risks——多数是**跨模块边界**（事件 payload 泄漏、Origin 豁免、周期任务日志键、默认项目投影）而非单测覆盖内的逻辑。
- **主要返工来源**：① 真实 LLM 与 mock 差异（超时、活动卡状态、刷新恢复）；② 文档/实现漂移（W7 集中核对修 12 处，W9 又发现 3 处）；③ 设计 tokens/视觉原型对齐（W3→W6→W7→W8 多轮）；④ 安全边界（Webhook、跨 owner、Host/Cookie、连接器 grants）需要矩阵测试。
- **代价**：真实 LLM 只验证 1 次、外部连接器/媒体/技能网络路径没有真实账号验证；多副本部署未验证；UI 在真实 LLM 分支上的空/错态靠有限证据。

---

## 4. 「若再给 8 小时做什么」优先级

| 优先级 | 事项 | 为什么先做 | 验收 |
|---|---|---|---|
| **P0** | ① 真实 LLM 多次稳定性（≥5 次生成不同页面，记录耗时/失败率/费用）+ 真实 HITL 暂停 run 浏览器恢复 + worker 重启 | 这是当前唯一“主链真实性”的最大风险；一次 E2E 不足以支撑演示/交付 | 证据目录含多次 run 指标（耗时/结果/错误）、真实暂停恢复截图与 DB 状态、worker 重启后 resume 成功 |
| **P0** | ② 记忆注入接线 + Milo 禁止写 Issue `done` + `request_hash` 冲突检查 + `triage-20` clarify 标答 | 文档已承诺/口误与代码不一致，直接影响“设计=实现”的可信度；`clarify` 已合入（`9cc8b56`）并有不建 Ticket/Issue 测试 | 单测/集成测试覆盖：`notes` 进入 Milo 提示词、Milo `update_issue` 拒绝 done、同 key 不同 body 409、`triage-20` clarify 标答与 mock 规则同步 |
| **P0** | ③ 修 CI 稳定时间戳边界测试；把 `GET /health/ready` 与本地验证跑一遍 | W8 CI attempt 1 失败说明存在 flaky；交付前必须稳定 | CI 连续 3 次通过；边界测试用可控时钟/时钟注入 |
| **P1** | ④ 真实 Composio 收尾（已合入 `fc27a49`：connect link → 回调校验 ACTIVE → Session MCP；真实 API 冒烟通过 auth config / connect link / Session MCP probe / GMAIL_FETCH_EMAILS） | 连接器是五大支柱之一；剩余验证缺口在浏览器 OAuth 同意往返与真实写工具审批端到端 | 浏览器 OAuth 同意往返一次完整记录；演示账号 Slack 写审批；`tool_calls` 审计无敏感参数；Eval `connector-6` 至少能跑有 grant 测试 |
| **P1** | ⑤ 多副本部署与 DB 级 run 准入/限流（启用 `lock_run_admission` 或令牌表；共享限流存储或网关限流） | 现在 web=1/worker=1，进程内限流/事件锁是扩展天花板；故障恢复仅单点 | 2 worker 副本压测（并发 2 owner × 多消息、不重复消费、不超 owner 预算）；文档更新多副本假设 |
| **P1** | ⑥ 画布 P1 最小闭环：`canvas_ref` 选区 → 作为 Issue/Ticket 上下文 → 生成结果回画布；生成批次多候选 | 把“控图”论点从文档变成可见差异；需要新迁移/API/前端 | 选区跨项目拒绝；一次画布发起的任务产出 verified 版本并回画布；候选可选入版本 |
| **P1** | ⑦ 运维基线：PG 定时备份、DATA_DIR 备份/清理、ResourceQuota/LimitRange、NodePort 防火墙（deploy §7 #6/#7/#8/#10） | 当前是一次性人工备份，长期演示有数据丢失风险 | 备份 cron 与恢复演练记录；资源限制生效；外网端口关闭 |
| **P2** | ⑧ 真实 AIGC provider（图片优先）+ 成本/内容安全/审批；真实 GitHub 技能安装生产验证 | 能力完整度；但依赖外部账号与费用 | 真实生成 1 张图 → 版本引用 → 发布不破图；技能市场真实安装并物化；Eval/审计记录费用 |
| **P2** | ⑨ Eval 运行时准入（accept 前 gate）+ LLM Watchdog 判断跑偏 + `build-5`/`concierge-8`/`connector-6` 套件 | Super-agent 的“评测信任”需要门禁而不是离线报告 | gate 失败可阻断/降级并留证；Watchdog 给出证据且不误杀正常长任务 |
| **P2** | ⑩ 录制/剪辑演示视频（见 [`video-proposal.md`](video-proposal.md)）+ 补 AI 工具账单截图 + 填飞书回收表 | 交付材料补齐 | 视频审核通过；飞书提交完成 |
| **P3** | ⑪ 真实用户/团队身份与共享画布（多人光标）；A2A 外部 Agent 接入；自进化 Skills | 长期路线（ADR-0019 阶段 3），超出本次范围 | 安全评审 + 迁移方案 |

---

## 5. 已知风险与待负责人确认项

### 5.1 事实性发现（W9-D 读代码发现，需负责人决定是否修/是否写入其它文档）

> 以下均为代码阅读结论，未改代码；按任务要求只记录不扩大改动。它们与现有文档/任务描述的口径差异应被修正或明确接受。

| # | 发现 | 证据（文件/行为） | 建议 |
|---|---|---|---|
| 1 | **项目记忆未注入模型** | `prompts.build_milo_decision_prompt` / `build_milo_chat_prompt` 有 `memory_notes` 参数，但 `app/worker/inbox_processor.py:_call_milo` 与 `_stream_milo_reply` 未读取 `memory_files`、未传参；`remember` 写入 `notes` 后模型看不到（除非控制台/工具读回） | 在 `_build_milo_snapshot` 读 `notes` 传参；补测试；更新 `context-and-memory` 相关“已实现”表述（本文已按实际写） |
| 2 | **`clarify` 已合入，但缺 Eval 标答** | W9-A（`9cc8b56`）已合入：`prompts.MiloOutcome` 含 `clarify`；`decisions.outcome_valid` CHECK 含 `clarify`（迁移 `0007_milo_clarify_outcome`）；`build_milo_decision_prompt`/`build_milo_chat_instructions` 已更新；clarify 不建 Ticket/Issue、消息 `completed`、Milo 对话轮提问。`triage-20` 未新增 clarify 标答，mock eval 仍 exit 0 | 在 `triage-20` 增加 clarify 标答并同步 mock 规则；ADR-0018 已更新为已合入 |
| 3 | **Milo 可把 Issue 置 done** | `milo_tools.update_issue` 接受 `status` 并经 `patch_issue`；无 `status=done` 的禁令；提示词只要求“不确定时保留 owner 确认” | 工具层限制 `status=done`（或要求 owner 明确指示 token），补测试；ADR-0018 写明人工闸门 |
| 4 | **`Idempotency-Key` 不校验请求指纹** | `find_replayed_response()` 只按 `(owner, route, key)` 查并返回首次响应，不比较 `request_hash`，不同 body 同 key 静默重放；过期行被覆盖而非 409 | 增加 `request_hash` 比对与 `409 idempotency_key_conflict`；更新 API 文档与测试 |
| 5 | **“owner 级 advisory lock”不存在** | `locks.py` 只有 conversation(1)/idempotency(2)/project(3)/run_admission(4) 四个 namespace；owner 级限制是限流/token 预算 | 修正任务/文档措辞；若需跨项目互斥应新增 owner 锁或改用 token 预算/限流 |
| 6 | **Scout 未接入执行链路** | `templates.py` 有 Scout 模板与工具白名单；`run_ticket_attempt` 固定 `runtime.start_run({"key": "nova"})`，无论 `assignment.worker` 是哪个 Agent；Pip 也在 `version_pipeline` 内固定调用 | 把 Scout/Pip 作为独立 worker 路由，或明确文档/产品中只把 Scout 定为“可配置模板（未启用 run）” |
| 7 | **`POST /issues/{id}/dispatch` 幂等与前置条件顺序** | 带同 `Idempotency-Key` 重放时，若 Issue 已有活跃 Ticket 会在 `dedupe_key` 查询前返回 `409 issue_has_active_ticket` | 先查已有事件再校验前置条件，或文档写明重放可能返回 409 |
| 8 | **入队非 transactional outbox** | Web 事务提交后再 `_enqueue_*`；入队失败只记 warning，事件可能停在 `received` 无自动重扫 | 加孤儿事件扫描/事务性 outbox；至少在 limits/运维文档列为已知风险 |
| 9 | **文档多处真实域名** | `docs/implementation/deploy.md` 与部分证据含真实域名（历史文件，W7 文档核对已声明保留）；本批新文档统一 `*.example.com` / 真实部署引用只给链接 | 交付前若需脱敏，单独处理历史文件（会破坏证据引用，谨慎） |
| 10 | **`awaiting_review` 阶段未在主链使用** | 枚举存在但生成主链不进入 `awaiting_review`（交付确认由发布/Pip/Issue 验收承担） | 文档已注明（生命周期文档 §3）；若保留字段，考虑在 API 文档标“预留” |

### 5.2 待负责人确认

| 项 | 需要谁决定 | 默认建议 |
|---|---|---|
| 飞书回收表填写与提交（字段见 [`submission-checklist.md`](submission-checklist.md) §4） | 负责人 | 提交前逐项复制并核对；本仓库不代改飞书 |
| 是否启用/关闭 `DEMO_SHARED_OWNER`（演示共享身份） | 负责人 | 演示期间开启并每日备份；结束后置 `false` 恢复逐设备隔离（ADR-0017） |
| AI 工具账单截图（可选加分） | 负责人 | 按实际使用补充；仓库不含账单信息 |
| 演示视频是否制作、采用哪个方案 | 负责人 | 推荐 [`video-proposal.md`](video-proposal.md) 方案 B（3–5 分钟完整主链 + 旁白）；不依赖现场真实 LLM 等待 |
| 真实 AIGC / GitHub 技能是否投入账号与费用验收（真实 Composio 已合入并真实 API 冒烟通过，仅浏览器 OAuth 同意往返未实测） | 负责人 | 若时间允许，优先图片 AIGC 与浏览器 OAuth 同意往返验收；否则保持 mock 口径并在演示/文档中明确 |
| 是否接受已知缺口（§5.1 1–8）进入交付 | 负责人 | 1、3、4 建议优先修（小改动、高风险口径）；2 已随 W9-A 合入（剩 `triage-20` 标答）；5–8 可文档披露，但 6（Scout）与 8（入队）需在对外材料中如实说明 |
| SRE 待办（备份/配额/防火墙） | 负责人 | 至少做一次可恢复的数据库备份演练并记录；其余按 deploy §7 纳入轮转 |
| 单次真实 LLM 验证的残余风险 | 负责人 | 演示前提前生成示例项目，避免现场等待/额度耗尽；对外表述明确“1 次成功，非稳定性证明” |
