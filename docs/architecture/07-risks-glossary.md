# 11. 风险与技术债

> **对应 ARC42 §11**；状态截至 2026-12-28 实现后核对（W7-DOCS；原 T0 前登记保留并标注已关闭项）。概率/影响为判断，不是实测统计。

## 11.1 风险登记

| 编号 | 风险 | 概率 | 影响 | 触发信号 | 缓解 / 回退 |
|---|---|---|---|---|---|
| R1 | Agno 3.x 版本变化 / HITL 跨重启不达标 | 中 | 高 | T0 spike 失败、升级后 API 变化 | 锁 `agno>=3.3.6,<3.4`；`agent_runtime` 唯一调用点；退回 SDK-only（保留契约） |
| R2 | Procrastinate 维护者少 / 与 Alembic 冲突 / 重复执行副作用 | 中 | 中 | T0 迁移失败、重复任务导致重复事件 | T0 验证；任务幂等键/唯一约束；回退 Agno durable queue + `SKIP LOCKED` |
| R3 | 多文件 Builder 生成质量/成本不稳（截断、构建失败多） | 中 | 中 | `build-5` 首次通过率低、修复轮数高 | starter + 依赖白名单 + Skills；最多 2 轮修复；静态多文件无构建兜底 |
| R4 | 沙箱逃逸 / 资源耗尽 / 恶意依赖 | 低 | 高 | NetworkPolicy 失效、超时/内存触顶、白名单绕过 | 无 DB/密钥/外网、非 root、文件数/大小限制；P2 评估 microVM |
| R5 | 匿名公网无配额被空耗 | 中 | 中 | 大量匿名请求、token/AIGC 消耗上升 | **已接受残余风险**（限额仅占位）；输入/上传大小限制、访客无连接器、人工暂停；后续补预算/限流 |
| R6 | 提示注入导致越权/误写 | 中 | 高 | Eval 注入样本失败、异常 `tool_calls` | 不可信输入按数据处理；Milo 对话轮只暴露低风险白名单工具（无发布/删除/对外发送/文件执行），其余高风险操作走页面/卡片审批；连接器必须 owner grant + 写前审批；`triage-20` / `connector-6` |
| R7 | 单 PostgreSQL 故障（无 HA） | 低 | 高 | DB 不可用、连接耗尽 | 单点已接受；备份/PITR 由 SRE（T0）；发布前备份；后续托管实例 |
| R8 | 外部配置（Composio / 模型供应商 / AIGC）验收阶段才接通，现场才发现问题 | 中 | 中 | 验收时鉴权/协议不一致 | 按官方文档实现接口；Provider Registry 可配置；mock MCP/AIGC 同协议；验收清单一早列出并实测，不提前声称已接通 |
| R9 | 单级通配证书 / Ingress Host 路由不通过 | 低 | 中 | `hello` / `pv-test` 子域 TLS 失败 | T0 先测；回退主域 `/s/<slug>`（安全降级并写明） |
| R10 | 24h 并行集成失败 / 契约漂移 | 中 | 高 | T+10 主链路未通、前后端字段不一致 | T0 冻结 OpenAPI/SSE/DB/seam；类型生成；merge gate；砍单线（[implementation/plan.md](../implementation/plan.md) §8） |
| R11 | 缓存/状态错乱：前端把本地乐观状态当真相 | 中 | 中 | 重复回答、卡片状态回退 | SSE 重放以 DB 为准；幂等回答；服务端状态机；越权测试 |
| R12 | 开源许可/依赖爆炸（tldraw、LiteLLM 等误引） | 低 | 中 | 许可检查失败、体积膨胀 | ADR-0005 白名单；依赖评审；`THIRD_PARTY_NOTICES`；复制式 MIT 保留许可 |
| R13 | 资产存储不可用或数据不一致（画布节点在、文件丢失；发布页破图） | 中 | 中 | 上传失败、`storage_key` 404、删除后被引用资产消失 | P0 `LocalDirAssetStore` + 共享 PVC（跨 Pod 必须共享）；P1 `AssetStore` 切换 S3；`version_assets` 引用/归档规则；上传校验与重试；备份覆盖 `DATA_DIR` 与 DB（ADR-0010） |
| R14 | 资产上传安全（恶意 SVG/HTML、超大文件、EXIF、XSS） | 低 | 高 | 上传非白名单 MIME、XSS 测试触发 | MIME 白名单、拒绝 SVG/HTML、图片重编码去 EXIF、大小/数量限制、独立作用域/不 innerHTML；T0 安全测试 |
| R15 | AIGC 任务长时/失败/成本失控 | 中 | 中 | `asset_jobs` 长时间 running/失败多、消耗上升 | 异步 job + 可取消/重试；开发期 mock；真实 provider 验收阶段；额度仅占位但记录估算；手动暂停 |
| R16 | 连接器授权模型复杂导致越权或配置错误 | 中 | 高 | 无 grant 仍调用、跨 Agent 工具泄漏 | 默认拒绝；`agent_tool_grants` 唯一约束；每 Agent 构造独立 MCPTools；`connector-6` 越权/未授权样本；审计字段 |
| R17 | 供应商能力差异（模型不支持 tool calling/structured output） | 中 | 中 | 运行期 JSON 解析失败、工具调用不可用 | `provider_configs.capabilities` + 测试连接；运行前校验；失败出系统卡；不静默切换模型 |
| R18 | 首访无 system default Provider / seed 失败 → 无痕用户无法生成 | 中 | 高 | `/health/ready` 503、run 返回 `provider_not_configured` | 启动/迁移 env seed + readiness 门禁；T0 无痕验收；错误显式出系统卡；不自动切换模型（ADR-0016） |
| R19 | 消息队列/停止语义缺陷：丢消息、并发双写、STOP 后写坏版本 | 中 | 高 | 运行中追问未处理、同一会话双 run、STOP 后 current 被改 | 队列落库 + 会话 advisory lock + `dedupe_key`；STOP 幂等保留 draft；T0 并发/停止测试（ADR-0014） |
| R20 | 版本/恢复/发布指针错乱（恢复覆盖历史、恢复即上线、预览/发布串数据） | 中 | 高 | 版本树断链、发布指向 draft、`pv-*` 数据污染正式应用 | 指针只由 domain 改；恢复新建版本不发布；预览/发布命名空间隔离；T0 恢复/发布测试（ADR-0015） |
| R21 | 预览/分享链接外泄或可枚举 | 中 | 中 | `pv-*` 被猜中、预览链接被广泛传播 | 随机 slug 不可枚举；只对 verified 生效；可轮换/关闭；无 owner Cookie；文档提示不要分享敏感预览 |
| R22 | 首次发布后换 slug 的数据/链接不一致 | 低 | 中 | 旧 slug 404 但希望旧数据跟新 slug | P0 明确 slug 首次发布后不可改；需先 unpublish；换 slug 不自动迁移 app_state（写文档/UI 提示） |
| R23 | 原型死按钮/演示与生产契约漂移（例如 minimap、固定示例数据） | 中 | 中 | 浏览器审阅点击无响应、原型功能与 API 不一致 | 原型仅作设计稿；本补完以 API/ADR 为契约；生产实现清单按附录 A.7；验收手测所有可见按钮 |

## 11.2 技术债与待验证项

| 编号 | 项 | 类型 | 计划 | 影响 |
|---|---|---|---|---|
| D1 | 预算/限流/并发硬限制未实现（仅占位） | 已接受缺口 | 后续迭代；先保留字段与设置入口 | 公网匿名资源消耗风险 |
| D2 | 用户自定义 Agent 仅 P1；无任意代码/自定义工具 | 范围后置 | P1 最小形态（定义/ACL/触发）；P2 才评估任意代码 | 当前产品是 Milo/Nova/Pip/Scout 四个模板 + 项目级实例 |
| D3 | 真实 Composio / AIGC 配置与联调未完成；LLM 已通过 `openai_like` 网关在生产完成一次真实生成 E2E（见 `docs/implementation/gate-final.md`） | 待验收（Composio/AIGC） | 验收阶段补 key/base URL/模型 ID/OAuth；用检查表逐项实测 | 现场集成风险 |
| D4 | builder-sandbox 用容器隔离，非 microVM | 技术债 | P2 评估 gVisor/Firecracker/每 build microVM | 与宿主共享内核的隔离边界 |
| D5 | 观测仅 DB 审计 + Agno tracing + 日志；无独立告警/APM/Langfuse | 技术债 | P1 视需要补；T+21 观测检查 | 线上排障效率有限 |
| D6 | 交互冒烟/截图对比为 P1；P0 只做加载/console/DOM 验证 | 范围后置 | P1 增加点击/输入脚本与截图对比 | 复杂交互回归覆盖不足 |
| D7 | `Eval 2.0` 使用自建 runner（mock 确定性规则 / 真实模式用 Agno `Agent`）+ 指标/CLI；promptfoo/deepeval 未引 | 范围决定 | P1 评估是否需要 prompt 回归 | 评测体系单一但一致 |
| D8 | ~~T0 待验证：K8s namespace/IngressClass/Postgres 实例/TLS/CI/CD 流水线~~ **已关闭**：CI（GitHub Actions，见 `.github/workflows/ci.yml`）与 K8s 部署（`deploy/k8s`）已落地并验证；环境细节见 `docs/implementation/deploy.md` | 已关闭（2026-12-28） | 后续环境变更按 deploy 文档维护 | 仍为单副本/单 Postgres，无 HA |
| D9 | ~~`THIRD_PARTY_NOTICES` 与开源许可登记尚未创建~~ **已关闭**：仓库根已有 `THIRD_PARTY_NOTICES` 与 `LICENSE` | 已关闭（2026-12-28） | 新增依赖时补登记 | 需持续维护 |
| D10 | SSE 事件 seq/重放与负载、Worker 并发、端到端 p50/p95 未测试 | 未验证 | T0/T+21 测量后更新 | 不能对外声称性能指标 |
| D11 | 对象存储延后 P1；P0 本地/PVC 共享卷与备份未定 | P1 / T0 | P0 用本地目录/共享 PVC 并记录单副本限制；P1 再验证 S3 与迁移 | 资产可靠性/容量风险；P1 迁移欠账（ADR-0010） |
| D12 | AIGC 只做 mock adapter，真实厂商能力/内容安全/定价未接 | 范围后置 | P1 接入真实 provider；先保留 `asset_jobs` 与 media provider 接口 | AIGC 演示只在 mock 语义下成立 |
| D13 | 媒体节点缩略图/首帧、视频 Range、画布大量节点性能未验证 | 待 T0 | 上传图片/视频各一，测画布/预览性能；必要时只保留 poster | 画布性能与体验风险 |
| D14 | 项目级 Agent 克隆/模板升级策略（当前 4 个/项目：Milo/Nova/Pip/Scout）未细定 | 设计债 | 模板只读，项目实例可覆盖；模板变更传播仍需人工/迁移策略 | 模板变更传播需人工/迁移策略 |
| D15 | `message queue`/`project_events` 在并发与长会话下的锁竞争、事件保留量未压测 | 未验证 | T0/T+21 测并发消息、停止、SSE 重连与 `resync` | 可能扩展为分区/归档 |
| D16 | 预览链接/分享的生命周期（过期时间、水印、权限）未定义 | P1 | P0 仅随机 slug + 可轮换/关闭；后续按需补 | 预览外泄风险仍需用户注意 |
| D17 | 首次发布后换 slug 不迁移 `app_state` | P0 取舍 | 文档/UI 明示；P1 评估迁移与旧 slug 重定向 | 换 slug 需用户接受数据隔离 |
| D18 | `provider_configs` owner 自定义 key 在 P0 只接受 Secret 引用名 | P0 限制 | 验收阶段由运维配置 Secret；P1 评估加密密钥仓库 | UI 不能让 owner 任意输入明文 key |

## 11.3 演进路线

| 阶段 | 触发条件 | 架构演进方向 |
|---|---|---|
| T0（施工前 2h） | 开始实现 | 完成 spike 清单（Agno HITL、Provider Registry、沙箱、P0 本地/PVC 资产存储、AI Elements、Procrastinate、Skills materializer）；冻结 OpenAPI / SSE 卡片 / DB / `run↔issue` seam；验证 K8s/TLS |
| P0（24h 内） | T0 通过 | 交付五支柱主链路（Milo/Nova/Pip/Scout）、World Canvas + 资产节点/上传 + mock AIGC、Provider Registry、连接器 owner 账号 + Agent grants、Eval 2.0 骨架、部署上线；保留回退路径 |
| P1（有余量） | P0 稳定 | 用户自定义 Agent 最小形态；真实 AIGC provider；页面验证增强（交互冒烟/截图对比）；文件树 diff；记忆编辑；全量评测集 |
| P2 / 增长后 | 负载或需求变化 | 多存储后端/对象存储独立服务；每 build microVM/独立 worker 隔离；更细的配额与多租户治理；可视需要拆分 `agent_runtime` 服务；多模态高级编辑 |

# 12. 术语表

| 术语 | 含义 |
|---|---|
| Super Atoms | 本项目；Always-on Super-agent App Studio（生成应用 + 常驻事件 + 团队协作 + 信任评测 + 连接器） |
| ARC42 | 架构文档模板（本文档按 1–12 章组织）；C4 是其中的视图方法 |
| C4 Model | Context / Container / Component / Code 四层架构表达；本文使用 L1–L3 |
| Owner | 匿名主理人；通过浏览器 `sa_owner` Cookie 认领项目（bootstrap 下发，host-only），无需注册 |
| Owner token | 浏览器本地凭证；服务端只存 hash；只在工作台域（host-only）使用 |
| 应用访客 | 访问已发布 `<slug>` 页面的匿名用户；只能使用发布应用与 `atomsdb` 数据 |
| Inbox / `inbox_events` | 所有事件（聊天、定时、Webhook、Composio）的统一收件箱表 |
| Fast Path | 零 LLM 的前置过滤：去重、来源/暂停校验、超长截断、显式/推断标记 |
| Milo | 管家 / 准入与调度 Agent + 对话：推断事件上做结构化决策（accept / ignore / stop / would_accept）并产出审计；显式 chat/home 消息的对话轮可调 24 个内置系统工具（`MILO_TOOL_NAMES`，13 只读 + 11 低风险写）并流式回复；高风险/破坏性/外部操作不暴露；可按 grant 获得连接器工具 |
| Decision / `decisions` | Milo 的决策记录（mode、outcome、reason、matched_rule、confidence） |
| Ticket（工单/执行订单） | **任意触发事件的通用执行单**（定时/Webhook/聊天/Issue/审批/重试）；阶段：queued / working / awaiting_answer / awaiting_review / blocked / failed / done；`issue_id` 可空；`assignments` 是其中一次 attempt；停止=终态 done + outcome=stopped（ADR-0011/0014） |
| Issue（工作项） | 项目级 Linear 风格工作项：`projects.key` + 编号（如 `SA-98`）、状态（待办/进行中/待验收/已完成）、优先级（low/medium/high）、负责人（Agent/owner/none）、标签、estimate、逻辑分支、依赖、验收清单；可由 Ticket 创建（`source_ticket_id`），也可派发多个执行 Ticket；与 run/version/asset/card 经 Ticket 关联（ADR-0011）。Issue 状态由领域服务按 Ticket/owner 操作汇总，`blocked` 仅派生展示 |
| 默认项目 | 每个 owner 初始化时创建的 `projects.is_default=true` 项目；首页输入默认进入它并建 Issue；可改名、通过 `POST /projects/{id}/set-default` 切换；本版无项目删除接口 |
| 逻辑分支 / 版本谱系 | 原型里的 branch / Git 树在 P0 是字符串标签 + `versions.parent_version_id` 谱系；不运行真 git（P2 再评估） |
| Assignment | 一次工单 attempt（Nova/Pip 等执行记录）；关联 `run_id` / `session_id` |
| Mandate | 工单授权快照：策略版本、范围、强度、匹配规则（参考 DeepSeek 原型） |
| Card（卡片） | 持久化 UI 卡片（approval / question / preview / eval_report / connector_auth / tool_result / schedule_created / system_problem / suggestion_chips / decision） |
| Request | 服务端发起并等待回答的请求（approval / question / oauth）；对应卡片与 Agno requirement |
| Requirement | Agno 暂停 run 后等待补齐的输入/审批项；领域侧用 `requests.requirement_id` 映射 |
| Agent 定义 / `agent_definitions` | 持久化的 Agent 配置（instructions、模型、工具白名单、Skills、触发器、revision、ACL）；系统模板 Milo/Nova/Pip/Scout 克隆为项目级 Agent |
| 共享运行池 | 所有用户共用同一 runtime 进程池；Agent 是定义，事件到达才实例化 run；按用户/项目/Agent/session 隔离 |
| Agno | Python Agent 框架（v3.3.6，Apache-2.0）；本项目用其 SDK + AgentOS 机制，不引 CompanyOS / Super Agent |
| AgentOS | Agno 运行时机制（FastAPI/SSE、runs/sessions/traces、approvals、eval runner 等）；仅按需使用机制 |
| Skills | Anthropic Agent Skills 规范的技能目录；Agno `Skills + LocalSkills` 渐进披露（目录→instructions→reference/script）；技能市场只存 GitHub 链接，安装后快照入 `owner_skills`/`skill_files`，按 run 物化（ADR-0012 Accepted） |
| MCP / Composio Session MCP | Model Context Protocol；Composio 提供的每用户会话式工具代理；写工具需审批；开发期 mock MCP |
| Nova | Builder Agent：用文件工具（list/read/write/delete）写多文件应用，并可经 `asset.use` 引用项目资产烘焙进构建；不执行 shell |
| Pip | Verifier / Judge：硬规则 + 页面验证 + LLM 验收清单，输出证据与不确定项 |
| Provider Registry / `provider_configs` | 供应商/模型配置注册表：`kind=llm|media`、`scope=system|owner`、`is_default`、adapter/base_url/api_key_ref/default_model/params/capabilities；Agent 通过 `provider_config_id + model` 引用；支持 Agno 原生 + `OpenAILike`；解析顺序 Agent→owner→system（ADR-0006/0016） |
| System Default Provider | `provider_configs(scope=system,is_default=true)`；启动/迁移从 `SYSTEM_LLM_*` 环境变量/Secret seed；首访与无 owner 配置时的模型来源；`/health/ready` 校验 |
| Pi | TypeScript/Node 的 coding-agent/provider 生态；本项目评估后不引入 |
| App / 工作区 | 三栏布局：左全局导航（首页/项目/定时/智能体/技能 + 底部设置入口，设置页含控制台/Eval/连接器）、中聊天会话（多会话 tab）、右项目工作区（概要/预览/画布/文件）；项目详情/Issues 在 `/projects/:id`；无独立时间线 tab；会话输入支持队列/停止/附件 |
| Message / Message Queue | 会话消息：`messages.status(queued|processing|completed|failed|cancelled)` + `queue_order`；同一会话串行；运行中追问直通活跃 Ticket 的下一个安全轮次边界；只有 queued 可编辑/取消（ADR-0014） |
| Message Attachment | `message_attachments(message_id, asset_id, position)`；消息附件复用资产；P0 图片/文本可入模型，视频/音频仅资产引用；`vision=false` 明示不支持（ADR-0014） |
| World Canvas | 唯一无限画布：版本/预览/卡片/Bot/信号/资产节点；位置存 `canvas_items`；画布内不聊天、不放代码 |
| Conversation / `conversations` | 项目级聊天会话（可多开会话 tab，如主聊天/菜单改版/上线前检查）；消息属于会话 |
| Asset / `assets` | 项目资产元数据（图片/视频/音频等）；文件 P0 在本地目录/共享 PVC、P1 对象存储；来源 upload/aigc/app；可被版本引用（ADR-0010） |
| Asset Job / `asset_jobs` | AIGC/媒体处理异步任务；queued/running/succeeded/failed/cancelled；不阻塞 Agent run |
| Canvas Item / `canvas_items` | 画布节点摆放（x/y/w/h/z/group）；删除节点不删除资产 |
| Version Asset / `version_assets` | 版本对资产路径/哈希的钉住关系；发布后删除画布节点不影响已发布版本 |
| Connector Account / `connector_accounts` | Owner 级连接器账号（Gmail/Calendar/Slack 等）；一次 OAuth，多个 Agent 可被授权；不存明文 token |
| Agent Tool Grant / `agent_tool_grants` | 项目 Agent 对某 connector 账号/工具/写策略的授权；默认拒绝；写工具默认审批 |
| Scout | **调研 Bot**：资料检索/事实核对/参考整理；不是 Connector Bot，不拥有连接器特权；连接器能力通过 owner 账号 + 每 Agent grant 提供 |
| A2A / Agent2Agent | 开放标准：Agent Card + JSON-RPC/HTTP 的跨框架 Agent 互操作协议；Agno 提供 AgentOS A2A 接口、`A2AClient` 与 `RemoteAgent`；本项目内部协作不用 A2A，P0 不启用（ADR-0009） |
| builder-sandbox | 独立 Deployment 的 stateless HTTP 服务：离线 Vite 构建 + 无头 Chromium 页面验证；无 DB/密钥/外网 |
| Version（版本） | 文件树快照 + 入口 + build/artifact 引用 + 自检分数；`status(draft|verified|failed)`、`branch`（逻辑标签）、`parent_version_id`、`restored_from_version_id`、`pages`、`preview_slug`；verified 后不可变（ADR-0015） |
| HITL | Human-in-the-loop：工具确认/提问时暂停 run，人类回答后继续同一 run |
| Restore（恢复） | 新建 verified 版本：`source=restore`、`parent=conversation.current_version_id`、`restored_from=目标版本`；不覆盖历史、不自动发布；发布需再调用 publish（ADR-0015） |
| 设置页（Settings） | `/settings`、`/settings/console`、`/settings/eval`、`/settings/connectors`；集中承载控制台、Eval、连接器；旧路径 `/console`、`/eval`、`/connectors` 重定向；全局导航底部入口 |
| 会话 tab | 中间聊天窗口的多会话 tab（如主聊天/新会话），本地会话级隐藏不影响数据；每个会话有独立 team/分支/当前版本 |
| 自动命名 | Worker 在首个草稿版本后异步生成占位项目名/描述与会话标题（仅替换占位名，不覆盖手动改名，失败保留占位） |
| 预览内嵌 / 自动 preview-link | 预览 tab 以 `pv-*` iframe 内嵌展示 verified 版本；缺预览链接时前端自动调用幂等 `POST .../preview-link`，失败显示重试 |
| Watchdog | Worker 周期任务：清理过期 pending 请求、标记超时运行/排队工单并出可重试 `system_problem` 卡；运行超时默认 1800s、排队超时默认 900s |
| Share / Preview / Publish | Share=复制当前预览链接（`pv-<preview_slug>`，无 owner Cookie）；Publish=首次/更新发布到稳定短域 `<slug>`；Unpublish=下线但保留 app_state；三者语义不同（ADR-0015） |
| Canvas Group / Derived Edge | `canvas_groups` 是画布分组框；画布连线为只读派生边（版本谱系、资产引用、卡片/工单/Bot），P0 不存 `canvas_edges`；节点位置/视口用 `canvas_revision` 乐观锁（ADR-0007 §4） |
| project_events | 项目级 SSE 事件日志（递增 seq、type、payload）；客户端用 `Last-Event-ID` 重放，超期 `resync`；以 DB 状态为准 |
| Demo Tools | `DEMO_TOOLS_ENABLED` 开发/验收环境开关；为 owner 创建 `is_mock=true` mock 连接器账号；默认关闭，不得写成真实 OAuth（ADR-0016） |
| Webhook Endpoint | `webhook_endpoints` 项目 webhook 端点：签名校验 secret、token hash、启用状态；入站写 `inbox_events` 且按不可信输入处理 |
| Build / Artifact | 一次构建任务（pending/running/passed/failed）与构建产物 dist（JSON 存储、有大小上限） |
| Preview / Publish | 预览 `pv-<preview_slug>.example.com`；发布 `<slug>.example.com`；均为单级子域、独立 origin；预览可分享/轮换/关闭，发布稳定；首次发布后 P0 不可改 slug |
| atomsdb | 生成应用的轻量持久化 SDK：`window.atomsdb` → 同源 `/api/apps/{namespace}/state`，匿名 `client_id`；namespace = 发布 slug 或预览 `pv-<slug>`；示例应用必须演示写入→刷新仍在 |
| Eval 2.0 | 双层评测：产物 Eval（硬规则/清单/页面验证/修复）+ Agent Eval（Milo/Nova/Pip/Scout 与持有 grant 的连接器 Agent/系统） |
| `triage-20` / `judge-12` / `build-5` / `concierge-8` / `connector-6` | Eval 套件：Milo 准入 / Pip 裁判 / Nova 构建 / 管家对话 / 连接器能力（按 Agent grant 运行） |
| Procrastinate | 基于 PostgreSQL 的任务队列（MIT）；本项目唯一普通任务队列（at-least-once，需幂等） |
| Idempotency key / 幂等 | 重复投递/重复请求只产生一次效果；本文多处依赖此约束 |
| Outbox / Watchdog / Look around | 通知发件队列 / 超时巡检修复 / 只读定时巡检并产出建议卡 |
| P0 / P1 / P2 | 优先级：不交不行 / 有余量拉开差距 / 文档写明不做；详见 proposal §9 |
| ADR | Architecture Decision Record；本项目见 `docs/adr/0001–0016` |
