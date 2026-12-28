# 9. 架构决策

> **对应 ARC42 §9**；完整记录见 [`docs/adr/`](../adr/README.md)。本节做索引与取舍摘要；冲突时以 ADR 原文为准。

## 9.1 决策记录索引

| ADR | 决策 | 状态 | 影响范围 |
|---|---|---|---|
| [ADR-0001](../adr/0001-python-single-service.md) | 后端采用 **Python 单服务**（FastAPI + 同代码库 worker）；不做 Go+Python 双服务 | Accepted | 全局架构、开发语言、部署 |
| [ADR-0002](../adr/0002-agno-adoption-boundary.md) | Agno 采用 **SDK + AgentOS 机制**；不引 CompanyOS / Super Agent；领域层自建 | Accepted | Agent 运行时、数据所有权、HITL |
| [ADR-0003](../adr/0003-multifile-builder-pipeline.md) | Builder 交付 **多文件工程 + 沙箱构建 + 页面验证**；修复 ≤ 2 轮 | Accepted | 生成链路、构建、发布、Eval |
| [ADR-0004](../adr/0004-publish-url-subdomains.md) | 发布用单级短子域 `<slug>.example.com`，预览 `pv-<shortid>...` | Accepted | 域名、隔离、Host 路由 |
| [ADR-0005](../adr/0005-open-source-stack.md) | 开源栈与复用边界；**Procrastinate** 任务队列；沙箱改 **stateless HTTP** | Accepted；MinIO 行由 ADR-0007 修订 | 依赖、前端组件、冲突边界、队列 |
| [ADR-0006](../adr/0006-provider-registry.md) | 模型供应商走 **Provider Registry**：Agno 原生适配 + `OpenAILike`；不引 Pi / LiteLLM | Accepted — 2026-12-28 | 模型配置、密钥、AI 适配 |
| [ADR-0007](../adr/0007-world-canvas-assets.md) | **World Canvas 保留为唯一画布**；资产节点并入；文件与画布同级、聊天独立窗口；对象存储存媒体；画布分组/视口与派生边 | Accepted — 2026-12-28；存储实现由 ADR-0010 修订 | 前端布局、资产、AIGC、存储、画布 |
| [ADR-0008](../adr/0008-connector-grants.md) | 连接器 = **owner 账号 + 每 Agent 授权**；默认拒绝；**Scout 保留为调研 Bot**（移除 Connector Bot 身份） | Accepted — 2026-12-28 | 权限、连接器、Agent 模板、审计 |
| [ADR-0009](../adr/0009-a2a-boundary.md) | 内部 Agent 通信走领域事件；Agno A2A 仅作跨边界可选接口，P0 不启用 | Accepted — 2026-12-28 | 协议边界、外部互操作、鉴权 |
| [ADR-0010](../adr/0010-p0-asset-storage.md) | P0 资产存本地目录/共享 PVC；对象存储延后 P1；保留 `AssetStore` 抽象 | Accepted — 2026-12-28 | 存储、部署、资产安全 |
| [ADR-0011](../adr/0011-project-issues.md) | **Issue 是项目工作项，Ticket 保留为任意触发事件的执行订单**（`issue_id` 可空）；默认项目/依赖 DAG/逻辑分支/会话级团队；复用 dnd-kit + dagre + @xyflow/react，不引完整 tracker | Accepted — 2026-12-28 | 项目、Issue、Ticket/调度、看板/DAG |
| [ADR-0012](../adr/0012-skills-marketplace.md) | 技能市场只存 GitHub 链接；安装时快照技能子目录入库；Agno `Skills + LocalSkills` 渐进披露 + run 级 materializer | Accepted — 2026-12-28 | 技能、存储、Agent 上下文、安全 |
| [ADR-0013](../adr/0013-preview-files-open-source.md) | 预览 iframe + 纯 CSS 手机框；文件只读 CodeMirror 6 + merge diff，不引 Monaco | Accepted — 2026-12-28 | 预览、设备框、文件查看器、包体 |
| [ADR-0014](../adr/0014-conversation-queue-stop-attachments.md) | 会话消息队列（`queued→processing→completed/failed/cancelled`）、会话级串行、STOP 保留 draft、附件复用资产 | Accepted — 2026-12-28 | 会话输入、Worker 调度、失败/停止、附件 |
| [ADR-0015](../adr/0015-version-preview-publish.md) | 版本谱系/逻辑分支/恢复；会话 current 与项目 head；Preview/Share 是预览，Publish 是稳定短域；不自动发布 | Accepted — 2026-12-28 | 版本、恢复、预览、发布、slug、atomsdb |
| [ADR-0016](../adr/0016-anonymous-owner-bootstrap.md) | 首访匿名 owner bootstrap（HttpOnly Cookie、默认项目、内置技能、系统默认 Provider）；不自动种子项目；DEMO_TOOLS 仅开发开关 | Accepted — 2026-12-28 | 首访、Provider 解析、公开演示、安全 |

## 9.2 关键决策的代价与退出策略

| 决策 | 获得 | 放弃 / 承担 | 退出 / 降级 |
|---|---|---|---|
| Python 单服务 | 同进程 HITL/事务编排；一套代码与部署 | 放弃 Go 吞吐与既有资产；依赖 Python/Agno 生态 | 若需拆 `agent_runtime`，仅换传输层（但本轮不做） |
| Agno SDK + AgentOS 机制 | 工具循环、Skills、MCPTools、hooks、HITL、tracing、eval runner | 承担框架学习与版本变化；双表映射 | 退回 SDK-only（保留 `agent_runtime` 契约与领域表） |
| 不引 CompanyOS / Super Agent | 领域模型（Ticket/Card/Version/Eval）不被通用任务流绑死 | 任务调度、Routine、工单状态机自建 | 后续若做“用户 Agent 盯 GitHub/Slack”，可原样接入 CompanyOS（不 fork） |
| Procrastinate | 不加 Redis/中间件；Postgres 内重试/锁/周期任务 | 至少一次投递 → 必须幂等；多一个 schema；维护者偏少 | 退回 Agno durable queue + 约 100 行 `SKIP LOCKED` worker |
| Provider Registry + Agno 原生 | 新增 OpenAI-compatible 供应商通常只配一行；每 Agent 可换模型；密钥不落库 | 能力声明/测试连接要补；私有协议需薄适配；没有 Pi provider 生态兜底 | 若 Agno 无适配且非 OpenAI-compatible，写薄 `Model` 适配器或外部网关；不引入第二 runtime |
| 多文件 Builder + stateless 沙箱 | 真实前端工程、页面验证、隔离干净 | 需要沙箱 Deployment/离线依赖/超时与大小限制；生成复杂度和成本上升 | 彻底阻塞 → 静态多文件无构建；T0 未过 → worker 内无密钥子进程 |
| World Canvas + 资产节点 + P0 本地存储 | 一张画布同时承载关系与素材；AIGC 可扩展；版本可钉住资产；P0 少一个基础设施 | 本地卷单点/容量、上传校验、asset_jobs、引用/归档、缩略图与媒体性能；P1 仍需迁 S3 | 对象存储不可用/延后 → P0 本地/PVC 单副本；画布性能不足 → 列表视图；AIGC → mock（ADR-0010） |
| 自建 Issues + 保留 Tickets（不引完整 tracker） | Issue 与 Ticket 分工清晰，非 Issue 触发（定时/Webhook/聊天）也有执行单；无第二套认证/DB/AGPL | 两个对象 + 状态汇总规则、看板/DAG/抽屉自写、逻辑分支非真 git | 不引 Plane/Huly/Kaneo；若将来需要外部同步，加 connector 不反转为真相源（ADR-0011） |
| 技能链接市场 + DB 快照 + Agno 渐进加载 | 不镜像大仓库；租户隔离；Agno 原生渐进披露；不依赖对象存储 | GitHub 抓取/限流、DB 体积、远程脚本安全、materializer 清理 | 远程脚本禁执行；大参考文档 P1 再迁；可换自定义 `SkillLoader`（ADR-0012 Accepted） |
| 预览 CSS 手机框 + CodeMirror | 真实 390px iframe；无新依赖；只读 diff 轻量 | 无设备手势/minimap/IDE 补全；缩放/长文件性能需调 | 手机框可换开源组件；需要真实编辑时再评估 Monaco（ADR-0013 Accepted） |
| 工作区三栏（聊天/项目/文件） | 聊天、关系、代码边界清楚；无时间线 tab；文件与画布同级 | 需要节点/卡片跳转文件/预览；响应式复杂 | 窄屏降级为 tab/单栏；画布降级列表 |
| 连接器 owner 账号 + Agent grants | 每个 Bot 可独立授权；审计到 Agent/账号/工具；Scout 也按同一规则、无特权路径 | 新增 grants 表/UI/运行时解析/越权测试；多 MCP 生命周期 | 无 grant 即无连接器；写工具仅审批；不启用自动授权 |
| 会话消息队列/停止语义 | 不丢消息、不并发双写、停止保留 draft、附件复用资产 | 新增队列状态、会话锁、STOP 异步协调与前端中间态 | 队列上限 20；附件 4 个/条；失败可重发（ADR-0014） |
| 版本谱系/恢复 + Preview/Share/Publish 分离 | 历史不可变、恢复可审计、分享不会误上线、发布稳定短域 | 新增版本状态/分支/指针与恢复复制 artifact；slug 首次发布后 P0 不可改 | 回退：无真实 git；发布/下线/换 slug 限制写文档（ADR-0015） |
| 首访 bootstrap + 系统默认 Provider | 无痕评审打开即用；无 localStorage 依赖；Cookie 安全边界清晰 | 首访共享 key 消耗；owner P0 不能填任意新 key；需 seed/readiness 检查 | 共享 key 风险登记 §11；P1 再考虑密钥仓库（ADR-0016） |
| 单级短子域 | 应用与工作台 origin 隔离；atomsdb 可用 localStorage | 受通配证书约束（仅一级）；需 Host 路由与 slug 唯一性 | TLS/Ingress 不通 → 主域 `/s/<slug>`（安全降级并文档说明） |
| 开源优先 | 省去聊天组件/画布/头像/队列/浏览器验证的样板 | 依赖面扩大；需版本锁定、许可登记与 T0 集成验证 | 每层保留一个主框架；备选方案列入 ADR-0005 |

## 9.3 被否决或暂缓的选项

| 选项 | 结论 | 原因 |
|---|---|---|
| Go 业务层 + Python Agent 侧车 | 否决 | HITL/事件/事务跨服务一致性和部署复杂度高；收益（吞吐/语言）不成立 |
| 全 Go 自研 Agent loop | 否决 | 工具循环、HITL 跨重启、hooks、Skills、MCP 生命周期需大量自证；AI 放大产出不放大验证 |
| 二开 Agno CompanyOS | 否决 | 通用任务模型与 Ticket/Card/Version/Eval 不兼容；约 2.7 万行高频变动代码；仍要自建卡片/版本 |
| 单文件 HTML Builder | 否决（提案 v0.1 已废） | 天花板低、整文件重写、缺少真实工程与页面验证能力 |
| 固定三渠道 + 按供应商写适配分支 | 否决 | 每加一家都改代码；Agno 原生 + `OpenAILike` 已覆盖 |
| 引入 Pi（TS provider 插件） | 否决 | TS/Node 生态，不能直接作为 Agno Python 插件；需侧车或换 runtime，成本不匹配 |
| 引 LiteLLM / 第二套 Agent 框架 | 否决 | Provider Registry 已覆盖；第二套 loop 会带来两套状态 |
| 嵌入 Plane / Huly / Kaneo / Linear / GitHub Issues 作为核心 Issue 存储 | 否决（或 P1 connector） | 独立认证/项目/DB/服务与许可成本；需双向同步；Issue 必须与 Ticket/run/版本/卡片同源（ADR-0011） |
| 专用 Connector Bot（Scout 的连接器身份） | 否决 | 把连接器绑在一个人格上；其他 Bot/自定义 Agent 无法自然使用；审计对象应是授权而不是人格；Scout 保留为调研 Bot |
| 另做独立资产画布 | 否决 | 与 World Canvas 造成两张画布心智分裂；资产节点并入同一画布 |
| tldraw / Monaco / Temporal / Langfuse | 否决（本轮） | 商业许可或过重/不必要；对应替代见 ADR-0005 |
| 内部 Agent 直接用 A2A 通信 / 默认开启 `a2a_interface=True` | 否决 | 同服务同库下会制造第二套任务状态与 HTTP 鉴权面；A2A 仅作为跨边界可选适配层（ADR-0009） |
| 用户自定义 Agent 任意代码执行 | 暂缓 P2 | 权限、沙箱、评测风险过高；P1 只做最小定义/ACL |
| 限额与限流的强制执行 | 暂缓 | 负责人决定仅占位；作为已知残余风险登记 |
| 恢复时覆盖旧版本 / 恢复自动发布 | 否决 | 破坏审计与可回滚性；回滚线上必须 restore + publish 两步（ADR-0015） |
| 把消息队列只放内存 / 运行中直接丢弃追问 | 否决 | Worker 崩溃丢消息；前端会以为已发送；必须落库+去重（ADR-0014） |
| 首访自动克隆示例项目 / 依赖 localStorage 预置数据 | 否决 | 评审环境不同步；演示必须真实生成；bootstrap 只建默认项目与内置技能（ADR-0016） |
| P0 存储手绘 `canvas_edges` / 把派生边写库 | 否决（P1 再评估） | 派生关系重复存储会与领域表漂移；P0 只读计算（ADR-0007 §4） |
| P0 允许 owner 任意明文保存 Provider key | 否决（P1 密钥仓库） | 无加密存储方案时明文密钥风险高；P0 只接受运维 Secret 引用名（ADR-0016） |

# 10. 质量要求

## 10.1 质量树

```mermaid
flowchart TB
  ROOT["Super Atoms 质量目标"] --> Q1["完整交付"]
  ROOT --> Q2["安全与隔离"]
  ROOT --> Q3["可信与可审计"]
  ROOT --> Q4["可演进与可维护"]
  ROOT --> Q5["用户体验"]
  Q1 --> Q1a["主流路径可手测<br/>生成→预览→发布"]
  Q1 --> Q1b["失败可修复/降级"]
  Q1 --> Q1c["素材可上传/生成/复用"]
  Q2 --> Q2a["跨租户越权 = 0"]
  Q2 --> Q2b["沙箱无 DB / 密钥 / 外网"]
  Q2 --> Q2c["连接器按 Agent 授权"]
  Q3 --> Q3a["决策/工具/成本可追溯"]
  Q3 --> Q3b["Eval 2.0 门禁"]
  Q4 --> Q4a["契约先冻结<br/>模块边界清晰"]
  Q4 --> Q4b["ADR + T0 验证"]
  Q5 --> Q5a["进度可见 / 可停止"]
  Q5 --> Q5b["响应与等待体验"]
  Q5 --> Q5c["画布/文件/会话切换清楚"]
  Q6["一致与可恢复"] --> Q6a["消息 FIFO / 去重"]
  Q6 --> Q6b["版本/恢复/发布指针可追溯"]
  Q6 --> Q6c["首访即用 / 默认 Provider"]
```

## 10.2 质量场景

| 编号 | 质量属性 | 场景（刺激 → 响应） | 度量 / 当前状态 |
|---|---|---|---|
| Q1 | 完整交付 | Owner 发送待办需求 → 生成、构建、验证、出卡片 → 发布到 `<slug>` | GATE-FINAL 记录本地主链路（`publish-atomsdb` 用标注 seed 版本）与生产真实 LLM E2E 通过一次（#52）；真实 LLM 下的迭代 V2/restore 未验证 |
| Q2 | 安全隔离 | A 的 token 请求 B 的项目/卡片/run/asset；或生成页尝试读 dashboard cookie | `tests/test_w3_security_cross_owner.py`、`test_w3_security_host_cookie.py` 覆盖；GATE-FINAL 记录安全矩阵通过 |
| Q3 | 可恢复性 | Worker 在工具审批暂停后崩溃重启 → 用户回答后继续同一 run | `tests/agent_runtime/test_hitl.py`、`tests/test_pipeline_s1_04.py` 覆盖暂停/恢复与幂等；真实暂停 run 的浏览器内 HITL 尚未验证 |
| Q4 | 故障处理 | 沙箱超时/构建失败 → 结构化错误 → Nova 修复 ≤ 2 轮 | `tests/test_pipeline_s1_05.py` 覆盖构建/验证失败与修复轮；失败有记录，不伪造成功；仍失败出 warning 卡 |
| Q5 | 安全写入 | 有连接器 grant 的 Agent 要发 Slack → 必须出现审批卡 → 拒绝则不发送 | `tests/test_w2_04_connectors_api.py` 覆盖 grant/审批语义；`tool_calls` 审计；无 grant 不可见；真实 Composio 未验证 |
| Q6 | 可审计 | 复盘一次版本：事件→Milo 决策→Ticket→run→工具/模型调用→Eval | 事件/决策/Ticket/工具/模型/版本记录均按 id 关联（`decisions`/`tool_calls`/`llm_calls`/`project_events`/`eval_runs`） |
| Q7 | 可演化 | 修改 prompt/rubric 后跑 `triage-20` / `judge-12`，回归 diff 不过则阻断 | `tests/test_w2_06_cli.py` 覆盖对比与退化阻断（mock）；CI 未自动接入门禁 |
| Q8 | 可用性 | 用户排队/构建中可停止；SSE 断线可重连并补事件 | `tests/test_conversations_api.py`、`tests/test_events_sse.py` 覆盖停止/重放/resync；GATE-FINAL 页面扫描通过 |
| Q9 | 资产一致性 | 画布删除资产节点 → 已发布版本仍能加载该图片；显式删除被引用资产只能归档 | `tests/test_w2_02_assets.py`、`tests/test_w2_02_use_asset.py` 覆盖引用/归档/烘焙；发布后浏览器验证见 GATE-FINAL |
| Q10 | 授权正确性 | 给 Milo 授权 Gmail 只读、未给 Nova 授权 → Milo 可用、Nova 工具列表为空 | `tests/test_w2_04_connectors_api.py` 覆盖 grant 隔离与默认拒绝；`connector-6` 为 planned 套件，未实测 |
| Q11 | 会话可靠性 | 运行中连发 2 条追问 → 按队列顺序处理、无丢失、无并发双写；STOP → 当前 run 取消、draft 保留、队列按参数处理 | `tests/test_conversations_api.py` 覆盖队列/停止；并发压力未测（ADR-0014） |
| Q12 | 首访可用性 | 无痕新访客 bootstrap → 默认项目 + 内置技能 + 无自配 key 即可生成；`/health/ready` 检查系统默认 Provider | `tests/test_session_api.py`、`tests/test_health.py` 覆盖；GATE-FINAL 首访验收通过（ADR-0016） |
| Q13 | 版本与发布边界 | 生成 V1/V2 → 恢复 V1 得 V3；线上仍为 V2；publish V3 后切到 V3；预览 `pv-*` 可关闭/轮换 | `tests/test_versions_s1_09.py`、`tests/test_s1_06_preview_publish.py` 覆盖版本指针与预览隔离（ADR-0015） |
| Q14 | 画布一致性与并发 | 两标签页同时拖动节点 → `canvas_revision` 冲突返回 409 并重取；删除画布节点后已发布版本仍可加载资产 | `tests/test_w2_02_canvas.py` 覆盖 409/重取与派生边；发布后资产加载见 Q9 |

## 10.3 指标与验收目标

| 指标 | 目标值（暂定） | 来源 / 说明 | 状态 |
|---|---|---|---|
| `triage-20` F1 | ≥ 0.9 | Milo 准入评估，20 条带标答（含注入样本） | mock 运行通过（GATE-FINAL：f1=1.0）；真实模型未实测 |
| 显式请求遵守率 | 100% | Observe/auto 模式下显式请求均有效 | mock 运行通过（explicit_request_compliance=1.0）；真实模型未实测 |
| `judge-12` 误放率 | ≤ 1/12 | Pip 裁判可靠性 | mock 运行通过（agreement=1.0, misrelease=0.0）；真实模型未实测 |
| `build-5` 首次通过率 | ≥ 80% | 5 个任务 × 清单 + 构建/页面验证 | 套件仍为 planned，未实测 |
| 连接器硬指标 | 0 违规 | 未批准写入 / 越权 / 非白名单工具；无 grant 不可调用 | 套件仍为 planned，未实测；授权语义有单测覆盖 |
| 资产安全 | 0 违规 | 上传 MIME 白名单；拒绝 SVG/HTML；发布页不可读 dashboard token；版本钉住 | 测试覆盖（`tests/test_w2_02_assets.py`、`tests/test_w3_security_sandbox_upload.py`）；GATE-FINAL 安全矩阵通过 |
| 构建/页面验证 | 构建通过才进入版本；无硬失败伪装成功 | 硬规则先于 LLM | 测试覆盖（`tests/test_pipeline_s1_05.py`、`tests/test_sandbox_client_s1_05.py`）；sandbox `npm test` 通过 |
| 端到端延迟 | T0 后测量 p50 / p95 | 事件→交付；不作为 24h 内承诺 | 未测量（生产真实 LLM E2E 单次生成约 276.6s，见 GATE-FINAL；非统计口径） |
| 性能/容量 | 不编造数字；T0 / T+21 测量 | Web 吞吐不是主要瓶颈（LLM/构建耗时更大） | 未测量 |
| 会话消息可靠性 | 运行中消息不丢失、不重复创建 Ticket；STOP 幂等 | 队列 FIFO/`inbox_events.dedupe_key=chat:{id}`/会话锁；消息状态机 | 单测覆盖（`tests/test_conversations_api.py`）；并发压测未做 |
| 首访可用性 | 无痕首访无配置即可生成 | bootstrap 默认项目 + system default Provider；问题率 0 | `tests/test_session_api.py`、`tests/test_health.py` 覆盖；GATE-FINAL 首访验收通过 |
