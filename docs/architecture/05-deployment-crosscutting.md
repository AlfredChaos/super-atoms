# 7. 部署视图

> **对应 ARC42 §7**；上游依据：`docs/proposal.md` v1.0 §6.9/§10、ADR-0004–0020、API [`docs/api/`](../api/README.md)。环境细节（namespace、IngressClass、实例规格、存储）以 T0 SRE 实测为准。**P0 不部署对象存储，媒体资产使用本地目录/共享 PVC（ADR-0010）；原型 v03/v04 复核与缺口关闭见附录 A。**

## 7.1 部署拓扑

![Super Atoms 部署视图](assets/deployment-kubernetes.svg)

*读图：Ingress 是唯一公网入口（HTTPS 通配证书按 Host 路由到 Web Service）；Web 与 Worker 同镜像但分开部署；Worker 只通过内部 HTTP 调 stateless 沙箱；沙箱无 DB/密钥/外网；P0 媒体资产存本地目录/共享 PVC（P1 对象存储，ADR-0010），Postgres 只存元数据；外部依赖由 Worker/Web 出站访问。*

## 7.2 组件、副本与网络权限

| 组件 | 形态 | 网络入站 | 网络出站 | Secret 挂载 | 扩缩 / 说明 |
|---|---|---|---|---|---|
| Ingress | K8s Ingress + 通配 TLS | Internet HTTPS | Web Service | 无 | Host 分流；TLS 覆盖一级子域 |
| `web` Deployment | 主镜像（FastAPI） | 仅 Ingress → Service | PostgreSQL | `DATABASE_URL` 等最小集合 | `replicas ≥ 1`；无状态可横扩；不跑长 Agent |
| `worker` Deployment | 同镜像，`python -m app.worker` | 无公网；从 DB 拉任务 | PostgreSQL、builder-sandbox、本地资产存储（P0）/对象存储（P1）、LLM、AIGC Provider、Composio | DB + provider/AIGC/Composio keys | 当前 manifest `replicas: 1`、`WORKER_CONCURRENCY=2`；默认单队列（`WORKER_QUEUES` 为空=全部队列，可按队列拆副本）；`terminationGracePeriodSeconds` > `WORKER_SHUTDOWN_GRACE_SECONDS` |
| `builder-sandbox` Deployment | 独立镜像（Node + Vite 离线依赖 + Chromium/Playwright） | 仅 Worker → `:HTTP`（NetworkPolicy） | **不允许外网** | **不挂载** | 无状态；请求级临时目录；超时/配额限制；可多副本 |
| PostgreSQL | 托管实例或集群内（**T0 确认**） | 仅 Web / Worker 内网 | 无 | DB 凭据仅在 Web/Worker | 单库；领域表 + `agno_*` + Procrastinate；备份/PITR 由 SRE；不存媒体二进制 |
| 资产存储（P0） | 本地目录 / 共享 PVC（`LocalDirAssetStore`） | 仅 Web / Worker 挂载/访问 | 无 | 无（文件系统权限） | **P0 默认；跨 Pod 必须共享卷，否则单副本**；备份覆盖 DATA_DIR；对象存储见 P1（ADR-0010） |
| 对象存储（P1） | S3-compatible（MinIO / 平台 bucket） | 仅 Web / Worker 内网 | 无（或内部 MinIO） | 服务账号/凭据仅在 Web/Worker | P1 再接；私有桶，项目前缀隔离；切换只改 `AssetStore` 实现；不阻塞 P0 主流程 |
| Secrets / ConfigMap | K8s 对象 | — | — | web / worker 挂载；sandbox 不挂载 | 轮换与命名以 T0 为准；不进镜像/日志 |
| DNS + 证书 | 外部 DNS + Wildcard TLS `*.example.com` | — | — | — | 证书已就绪；只覆盖一级子域（T0 实测） |

**部署要点**

- 开发/联调：本地可运行 web + worker + Postgres + sandbox（T0 冻结启动方式）；生产按上图部署到 Bangkok K8s。
- 单点：PostgreSQL 是单点（proposal 已接受）；若 T0 提供托管实例则直接使用；否则集群内单实例并做备份（不做高可用）。
- 沙箱隔离：NetworkPolicy 只放通 Worker → sandbox 的 HTTP；sandbox 不挂载任何 Secret；镜像内预装 Vite starter 离线依赖与 Chromium。
- 资产存储：P0 本地/PVC 通过 Web 内部接口读取（不挂公网）；P1 对象存储不暴露公网桶，Web 通过签名/内部接口返回短期媒体 URL；发布应用使用自身 dist 中的资产副本（构建时烘焙），不依赖画布会话。技能文本快照存 PostgreSQL（ADR-0012 Accepted），不占对象存储。
- 日志/观测：应用日志、Agno traces、`llm_calls` / `tool_calls` / `asset_jobs` 在数据库与服务日志中可查；不依赖 Langfuse（P0 决策）。
- A2A 边界（ADR-0009）：默认不注册 A2A 路由，不设置 `a2a_interface=True`；如未来启用，仅通过显式 `A2A(agents=[...])` 暴露白名单组件并接入授权，不开放匿名公网端点。

## 7.3 域名、TLS 与 Host 路由

| Host | 路由到 | 内容 | 隔离与安全 |
|---|---|---|---|
| `super-atoms.example.com` | Web `/api/*`、SSE、工作台 SPA | 控制台、聊天/画布/卡片、Eval、设置 | `sa_owner` Cookie 仅此域（HttpOnly/host-only）；CORS/CSP 限制 |
| `pv-<shortid>.example.com` | Web 按版本 Host 路由 | 指定版本的 dist（预览） | 随机 shortid；独立 origin；无 owner cookie；预览命名空间 `atomsdb` |
| `<slug>.example.com` | Web 按 slug Host 路由 | 已发布 dist + `/api/apps/:slug/state` | 独立 origin；无 owner cookie；CSP `connect-src 'self'`；匿名访客只读写应用数据 |
| `super-atoms.../s/<slug>`（回退） | Web path 路由 | 仅在子域 TLS/Ingress 不通时使用 | **安全降级**：iframe 需无 `allow-same-origin`；`atomsdb` 依赖限制写入文档 |

**slug 与证书规则**

- 通配证书 `*.example.com` **只匹配一级子域**；禁止 `<ver>.preview.example.com` / `<slug>.pub.example.com` 这类两级域名。
- slug：`^[a-z0-9][a-z0-9-]{1,22}[a-z0-9]$`（3–24 字符，小写字母/数字/连字符，首尾不能连字符）；全局唯一；保留词：`www, app, api, admin, super-atoms, auth, docs, help, status, assets, static, cdn, mail, preview, pv`；`pv-` 前缀保留给预览；修改 slug 后旧链接 404（**首次发布后 P0 锁定 slug**，需先 unpublish 才能换）。
- 已验证：`<slug>.example.com` 与 `pv-test.example.com` 的 DNS/TLS/Ingress 与 Host 路由（部署冒烟记录见 `docs/implementation/deploy.md`）；异常时按 §7.3 回退。

## 7.4 CI/CD 与发布流程

```mermaid
flowchart LR
  PUSH["git push / PR"] --> CI["CI：Ruff · pytest · Vitest · OpenAPI 校验"]
  CI --> IMG["构建镜像：api+worker 同镜像<br/>builder-sandbox 独立镜像"]
  IMG --> REG["镜像仓库"]
  REG --> MIG["发布 Job：Alembic + Procrastinate schema"]
  MIG --> DEP["部署：web / worker / builder-sandbox"]
  DEP --> SMOKE["冒烟：/health · 子域 TLS · HITL 暂停恢复"]
  SMOKE --> GATE{"通过？"}
  GATE -->|否| RB["回滚镜像 / 记录失败"]
  GATE -->|是| DONE["观察：日志 · traces · llm_calls / tool_calls"]
```

> **实现状态（2026-12-28）**：CI 已落地（`.github/workflows/ci.yml`）：`backend`（ruff + `python -m app.db setup` 迁移/队列 schema smoke + pytest，Postgres 16 service）、`frontend`（pnpm install + build + vitest）、`sandbox`（npm ci + warm-cache + npm test + 镜像构建）、`images`（`workflow_dispatch` 触发时构建并推送 web/worker 与 sandbox 镜像到 GHCR）。部署为手动：`deploy/k8s` Kustomize 清单 + `migrate` Job（`python -m app.db setup`）→ `kubectl apply -k`；发布/回滚/冒烟记录见 `docs/implementation/deploy.md`。**尚未进入流水线的部分**：CI 不跑部署/HITL 冒烟；schema 迁移只前进、向后兼容；失败时优先回滚镜像，不做破坏性迁移。

## 7.5 环境、配置与密钥

| 环境 | 用途 | 备注 |
|---|---|---|
| 本地开发 | Web + Worker + PostgreSQL + builder-sandbox + 本地资产存储（可用 mock MCP / 默认 DeepSeek / mock AIGC） | `Makefile`/`verify-super-atoms` 启动脚本；不依赖真实 Composio / 模型供应商 / AIGC |
| 线上（Bangkok K8s） | 完整部署 + 子域路由 | 域名 `super-atoms.example.com`；DNS/TLS/Ingress 已部署验证（`deploy/k8s`：web/worker/sandbox 各 1 副本、`data` PVC 共享给 web/worker） |
| CI（无密钥） | 静态检查、单测、组件/mock MCP 测试 | 无真实模型 key 时跑离线/mock 套件；真实模型 suite 在本地/部署环境跑 |

| 配置类别 | 示例 / 决策 | 规则 |
|---|---|---|
| 数据库与队列 | `DATABASE_URL`；Procrastinate 使用同一 Postgres | 只注入 Web/Worker；沙箱无连接 |
| 公共地址与子域 | `PUBLIC_BASE_URL=https://super-atoms.example.com`；`pv-*` / `<slug>` 由 Host 路由 | 域名规则集中配置；不散落前端 |
| 模型供应商 | `provider_configs`（`kind=llm`、`scope=system|owner`、`is_default`）：adapter、base_url、`api_key_ref`、default_model、params、capabilities | 启动/迁移从 `SYSTEM_LLM_ADAPTER` / `SYSTEM_LLM_MODEL` / `SYSTEM_LLM_API_KEY`（Secret）/ 可选 `SYSTEM_LLM_BASE_URL` seed system default；agent `model_config` 解析 Agent→owner→system；首访无 owner 配置可用；`/health/ready` 校验；真实 key 不落库（ADR-0006/0016） |
| AIGC 供应商 | `provider_configs`（`kind=media`）或独立 media adapter 配置；`api_key_ref` | 开发期 mock；真实厂商验收/后续接入；不落日志；`DEMO_TOOLS_ENABLED` 仅开发环境开 mock 连接器/工具 |
| 会话与首访 | `sa_owner` Cookie（HttpOnly/Secure/SameSite=Lax/host-only）+ Origin 校验；`DEMO_TOOLS_ENABLED`（默认 false） | Cookie 只在工作台域；bootstrap 幂等创建默认项目/内置技能；`DEMO_TOOLS_ENABLED=true` 才创建 `is_mock=true` mock 连接器账号（ADR-0014/0016） |
| 资产存储 | `ASSET_STORE=local`（P0，默认）或 `s3`（P1）与 `DATA_DIR`/bucket/prefix/凭据 | P0 本地目录/共享 PVC；P1 对象存储；媒体文件不进 Postgres；生产私有桶；T0 确认共享卷或 bucket（ADR-0010） |
| 连接器 | `COMPOSIO_API_KEY`；owner `connector_accounts` + 项目 Agent `agent_tool_grants` | 验收阶段接真实 key；开发期 mock MCP；不写日志/prompt；OAuth/工具授权分离 |
| Agno | `AGNO_TELEMETRY=false`；版本 pin `agno>=3.3.6,<3.4` | 升级先过 T0 / 回归评测 |
| 运行开关与超时 | `WORKER_CONCURRENCY`（默认 2）、`WORKER_QUEUES`（空=全部）、`WORKER_SHUTDOWN_GRACE_SECONDS`；`WATCHDOG_RUN_TIMEOUT_SECONDS`（默认 1800s）/ `WATCHDOG_QUEUE_TIMEOUT_SECONDS`（默认 900s）；`SSE_RETENTION_EVENTS`（默认 1000）/ `SSE_RETENTION_DAYS`（默认 7）/ `SSE_HEARTBEAT_INTERVAL`（15s）；`ASSET_MAX_BYTES`（默认 25MB）；`WEBHOOK_SECRET_KEY`（缺省由 `DATABASE_URL` 派生）；`CONNECTOR_PROVIDER=mock|composio` | 工程性限制/超时/保留窗口集中配置；不当作产品配额 |
| 开关与回退 | mock MCP / real MCP；observe / auto；builder 构建 / 静态多文件兜底；子域 / 主域 path；A2A 默认关闭 | 变更记录在 deployment 配置；默认值写入文档；A2A 如启用需显式白名单 + 鉴权 |

## 7.6 备份、回滚与发布演练

| 项 | 目标设计 | 当前状态 |
|---|---|---|
| PostgreSQL 备份 | 自动备份 + PITR（SRE 按平台能力选择） | 部署记录含迁移前备份流程（见 `docs/implementation/deploy.md`）；单点故障接受 |
| 数据库迁移 | Alembic 前向兼容；Agno 自有迁移分账；发布前备份 | 已实现：`python -m app.db setup`（Alembic + Procrastinate schema，`migrate` Job 执行）；禁止手改 `agno_*` |
| 镜像回滚 | 保留上一版镜像 tag，可快速回滚 Web/Worker/Sandbox | 镜像 tag 为 commit SHA；回滚步骤见 `docs/implementation/deploy.md`（手动执行） |
| 版本/发布回滚（产品功能） | 新 Version 指向旧内容，不改历史文件树 | 属于产品运行时，见 §6.6 |
| 事故演练 | Web/Worker 重启、沙箱超时、子域 TLS 失败、worker 崩溃后 HITL 恢复 | T0/T+21 执行并记录结果 |

# 8. 横切概念

## 8.1 多租户与身份隔离

| 维度 | 机制 | 失败后果 / 验证 |
|---|---|---|
| 身份 | `POST /api/session/bootstrap` 下发 `sa_owner` Cookie（HttpOnly/Secure/SameSite=Lax/Path=/，无 Domain）；服务端只存 SHA-256 hash；无注册/登录；修改请求校验 Origin/Referer | 无痕首访创建 owner、默认项目、内置技能；Cookie JS 不可读、应用子域收不到；A 读不到 B 资源 |
| 项目所有权 | 所有项目 API 校验 `projects.owner_token_hash`；owner 查询强制过滤；默认项目部分唯一索引 | A 的 token 读不到 B 的项目/卡片/版本；默认项目不会被其他 owner 覆盖 |
| 首访默认 Provider | `provider_configs(scope=system,is_default=true)` 由环境变量/Secret seed；解析 Agent→owner→system；`/health/ready` 校验 | 新 owner 无需配置 key；缺失 system default 时 readiness 503 + `system_problem` 卡；不静默换模型（ADR-0016） |
| Agent 定义 ACL | `agent_definitions.owner_token_hash`；系统模板只读共享；用户自定义仅 owner 触发器可派发 | 自定义 Agent（P1）不能跨 owner 使用 |
| 运行上下文 | 每次 run 按 `(user_id/project_id/agent_id/session_id)` 构建；共享运行池不存用户态在实例上 | 单实例缓存键包含定义版本/模型；不串会话 |
| 记忆命名空间 | 四文件记忆当前为项目级（`memory_files.bot=''`，Bot 级为字段预留/P1）；按 `project_id` + owner 校验隔离；**禁用 `namespace="global"`** 等共享命名空间 | A 项目读不到 B 记忆（越权测试） |
| 连接器 | `connector_accounts` 为 owner 级；`agent_tool_grants` 按项目 Agent 绑定账号/工具/写策略；无 grant 不构造 MCPTools | 不可拿 B 的 session/grant 调 A 的工具；不同项目 Agent 工具集隔离 |
| 沙箱 | per-request 临时目录清空；无 DB/密钥/外网；输出限制 | 不同请求不共享文件（并发下亦如此） |
| 资产 | `assets` 按 `project_id` 归属；P0 本地/PVC 按项目目录隔离，P1 对象存储按项目前缀隔离；访问需 `sa_owner` Cookie/短期签名 URL；版本通过 `version_assets` 钉住 | A 读不到 B 的资产/文件；发布页不访问 dashboard 资产接口；删除节点不删资产 |
| 画布 | `canvas_items`/`canvas_groups` 按项目隔离；位置/分组/视口写入需 owner Cookie + `canvas_revision` 校验；派生边只读计算 | 不能通过画布 ref_id 读写其他项目对象；删除节点不删资产；并发写入 409 |
| 应用子域 | `<slug>` 与 `pv-*` 独立 origin；应用数据按 `(namespace, client_id, key)`；发布/预览命名空间隔离 | 发布页不能读 dashboard Cookie/localStorage；namespace 必须匹配 Host |
| 公开演示边界 | 连接器 / Composio、AIGC、定时器、owner 设置、资产上传仅 owner 生效；已发布应用/匿名访客不可用 | 访客 → 403 / 不暴露入口；应用子域无 `sa_owner`；越权测试；mock 工具账号 `is_mock=true` 仅开发开关 |
| 日志与审计 | `llm_calls` / `tool_calls` / `decisions` / `eval_runs` 带 project/ticket/run 关联 | 审计不混租户；不存完整敏感内容 |

## 8.2 安全与信任边界

```mermaid
flowchart LR
  subgraph PUB["不可信公网"]
    B["浏览器 SPA<br/>sa_owner Cookie"]
    V["应用访客<br/>iframe"]
  end
  subgraph K8S["K8s 平台边界（内网）"]
    W["FastAPI Web"]
    WK["Worker + Agno"]
    SB["builder-sandbox<br/>无 DB / 无密钥 / 无外网"]
    PG[("PostgreSQL")]
    OBJ[("本地存储 / PVC（P0）<br/>对象存储（P1）<br/>媒体资产")]
  end
  subgraph EXT["外部系统"]
    LLM["LLM / AIGC Provider"]
    CP["Composio MCP"]
  end
  B -->|HTTPS + SSE| W
  V -->|HTTPS 发布子域| W
  W --> PG
  W -->|入队| PG
  W --> OBJ
  PG --> WK
  WK --> SB
  WK -->|HTTPS| LLM
  WK -->|MCP| CP
  WK --> OBJ
  SB -. 禁止出站 .-> X["DB / Secrets / Internet"]
```

| 威胁 | 控制措施 | 验证 / 备注 |
|---|---|---|
| 提示注入（邮件 / Webhook / 网页文本 / Issue 描述 / 附件文本） | 不可信输入按数据处理；Milo 对话轮只暴露低风险白名单工具（无发布/删除/对外发送/文件执行），高风险动作需页面操作或卡片审批；连接器必须 owner grant 且写工具审批；不执行模型生成命令；附件按 MIME/内容类型处理，不直接执行 | `triage-20` 含注入样本；`connector-6`；上传/附件安全测试；代码评审 |
| 预览/分享链接扩散 | 预览 slug 随机不可枚举；只对 verified 版本；分享只给预览链接、不改变线上；可轮换/关闭；无 owner Cookie | `pv-*` 无 `sa_owner`；关闭后 404；公开页只应指向发布 slug；文档提示不要分享含敏感数据的预览 |
| 生成代码读取 owner 凭证 | 工作台与应用子域独立 origin；应用域无 owner cookie；CSP；iframe 不放 dashboard 同源 | 子域隔离测试；host-only cookie 检查 |
| 路径遍历 / 依赖投毒 | 文件树路径规范化校验；依赖白名单；`npm install --offline --ignore-scripts`；无外网 | 沙箱单测 + T0；白名单外拒绝 |
| 沙箱逃逸 / 资源耗尽 | 无 DB/密钥/外网；非 root；CPU/内存/超时/文件数限制；临时目录清空；P2 microVM | T0 资源上限测试；NetworkPolicy 验证 |
| 多租户越权 | token hash 过滤、run 命名空间、连接器 session、工具白名单、越权测试 | 安全测试套件；Reviewer 检查 |
| 未批准写入 | 写工具 `requires_confirmation`；拒绝不执行；`tool_calls` 审计 `approved_by`；连接器硬指标 0 违规 | `connector-6`；线上审计 |
| 匿名滥用 / 额度消耗 | 仅保留字段占位（不执行限流/预算）；输入/上传大小/队列长度限制；无连接器给访客（mock 连接器仅 `DEMO_TOOLS_ENABLED`）；可随时暂停 | **已知残余风险**（§11）；系统默认 Provider key 被共享消耗；不声称已防护 |
| 恶意资产上传 | MIME 白名单；拒绝 SVG/HTML/脚本；图片重编码/去 EXIF；大小/数量上限；不通过 innerHTML 渲染；P0 本地目录隔离 / P1 对象存储私有桶 | 上传安全测试；T0 恶意文件样本 |
| Webhook 伪造 | 端点随机 ID + HMAC-SHA256 签名（`X-Super-Atoms-Signature: sha256=<hex>`，签 `timestamp + "." + raw_body`）+ 时间戳 ±300s 校验 + `X-Idempotency-Key`/`dedupe_key`；body ≤64KB 且必须 `application/json`；秘密由服务端主密钥派生（`WEBHOOK_SECRET_KEY`，不回显/不落明文） | Fast Path 记录来源；不可信内容隔离；错误 401 `webhook_signature_invalid`/`webhook_timestamp_invalid` |
| 密钥泄露 | 仅 Web/Worker 挂载 Secret；不入镜像/日志/prompt；沙箱无 Secret | deployment 检查；日志抽样 |
| 供应链 / 许可证 | 锁版本；只用 MIT/Apache/BSD/ISC；复制式 MIT 组件保留许可；`THIRD_PARTY_NOTICES` | ADR-0005；发布前核对 |

**公开演示边界**：连接器 / Composio、定时器与 owner 设置只对 owner 生效；已发布应用 / 匿名访客不可使用；匿名访客只能创建、预览、发布自己的项目。

## 8.3 可观测性、审计与成本

| 信号 | 来源 / 存储 | 用途 | 采样 / 限制 |
|---|---|---|---|
| 结构化应用日志 | Web/Worker 日志（含 request_id / task_id / run_id） | 排障、错误链路 | 禁止打印完整密钥/敏感提示词 |
| Agno tracing | `agno_*` traces / spans / sessions / runs | Agent 行为、工具与模型调用 | 依赖 Agno 持久化；版本固定 |
| `llm_calls` | 领域表：provider/model/tokens/latency | 成本、模型对比、系统指标 | 即使预算不执行也照常记账 |
| `project_events` | 领域表：seq/type/payload/project_id | SSE 断线重放、审计与前端同步 | 按项目隔离；超期事件发 `resync`；不存敏感原文 |
| `tool_calls` | 领域表 + Agno tool hook | 审计、连接器 grants 硬指标、按 Agent/账号追溯 | 存摘要，不存完整敏感参数；含 agent_definition_id/connector_account_id/decision |
| `asset_jobs` | 领域表 | 上传/AIGC 任务状态、失败率、耗时 | 记录 provider/model 与成本估算占位；不存大文件 |
| `decisions` | 领域表：mode/outcome/confidence/matched_rule | Milo 可回放、Eval 黄金集 | 与 inbox event 关联 |
| `eval_runs` / `feedback` | 领域表 | 回归对比、裁判分歧、评测候选 | 报告写明样本量/模型/日期/限制 |
| SSE 事件 | 领域状态投影（`project_events.seq` 单调递增，作 SSE `id`） | 前端实时状态、断线重放 | 按项目隔离；不跨项目广播 |

## 8.4 数据一致性、事务与迁移

| 保证 / 问题 | 机制 | 边界 |
|---|---|---|
| 领域写入原子性 | Web/Worker 在单 PostgreSQL 事务内写领域行、任务行与 `project_events`（如消息入队、回答幂等、状态更新） | 不跨服务/不跨 Agno 事务 |
| 任务至少一次 → 幂等 | Procrastinate 重试；`inbox_events.dedupe_key`（消息为 `chat:{message_id}`）、`requests.id`、`builds`/`versions` 约束、`idempotency_keys`（24h）；幂等键贯穿 | 副作用型外部调用仍需审批 + 审计；重复投递不产生第二条回复/Ticket/卡片 |
| 消息队列一致性 | 每会话 `queue_order` 唯一递增 + Worker advisory lock；消息状态迁移 `queued→processing→completed/failed/cancelled`；STOP 幂等保留 draft | 不并发双写同一版本；重复/乱序投递不丢不重；T0 并发与停止测试（ADR-0014） |
| 版本/发布指针一致性 | 只有 domain service 事务切换 `head_version_id` / `current_version_id` / `published_version_id`；恢复新建版本不覆盖历史；发布/下线不改旧版本文件 | 发布前校验 verified + entry_route；预览与发布命名空间隔离；T0 恢复/发布测试（ADR-0015） |
| Agno 运行与领域状态关联 | `assignments.run_id/session_id`、`requests.requirement_id`、`tool_calls/llm_calls.run_id` | `agno_*` 表由 Agno 迁移管理；我方不手写 |
| 构建产物写入 | 仅 Worker 在沙箱返回后写 `artifacts` / `builds`；沙箱无 DB 权限 | 构建失败不写假产物；大小上限 |
| 资产元数据 vs 文件 | Postgres 事务写 `assets` 元数据；P0 本地/PVC 或 P1 对象存储写文件；状态机 pending→ready/failed；失败可重试/补偿 | 不把 metadata 写成 ready 而文件不存在；引用检查 `version_assets`；删除节点只删 `canvas_items` |
| 资产版本钉住 | 版本构建时复制/烘焙资产到 dist，并写 `version_assets(path, sha256)`；发布版本不可被画布删除影响 | 删除被引用资产只归档；发布前校验资产哈希存在 |
| 版本/发布一致性 | 版本文件树不可变；回滚生成新版本；`published_version_id` 指向通过版本 | 发布不自动发生；owner 操作 |
| 迁移 | Alembic 迁移领域表；Agno 迁移单独执行；Procrastinate schema 由工具创建；发布前备份 | 迁移只前进/向后兼容；T0 验证共存 |
| 事件重放 / 缓存 | SSE 以 `project_events`/DB 状态为准；前端带 `Last-Event-ID` 重连，超期 `resync` 后重取快照 | 不把浏览器缓存当真相；`project_events` 按项目隔离与保留期清理 |
| 首访初始化幂等 | `ensure_owner_workspace` 事务 + 默认项目部分唯一索引 + 内置技能幂等安装；system default provider seed 幂等 | 并发首访不产生两个默认项目/重复技能；T0 首访测试（ADR-0016） |

## 8.5 可配置性与特性开关

| 开关 / 配置 | 取值范围 | 默认 / 现状 | 影响 |
|---|---|---|---|
| 模型供应商 | Provider Registry（`kind=llm`；`scope=system|owner`）；每 Agent 可覆盖 | 系统默认 DeepSeek 由 env/Secret seed；owner 可加 Secret 引用配置（P0 不接受明文 key）；其他供应商验收阶段补 | 解析 Agent→owner→system；缺失/能力不满足时 readiness 503 / `system_problem`，不静默切换模型 |
| 连接器授权 | owner 账号 + 项目 Agent `agent_tool_grants` | 默认无 grant；写工具默认 approval | 无 grant 不构造工具；不自动授权 |
| AIGC | mock adapter / 后续真实 provider（`provider_configs(kind=media)`） | 默认 mock；真实 provider 后置 | 没有配置/授权时返回明确错误；画布显示失败占位；不伪装成功 |
| 资产存储 | P0 本地/PVC；P1 对象存储 | P0 共享卷 T0 确认；P1 后置 | 不可用时上传失败并明示；发布前烘焙进产物（ADR-0010） |
| 连接器通道 | mock MCP / real Composio Session MCP | 开发期 mock；真实 key/OAuth 验收阶段补 | 同一协议；审计记录来源 |
| `accept_mode` | observe / auto | 默认 observe（推断事件只记 `would_accept`） | 显式请求在任何模式都有效；不执行观察模式写入 |
| 构建降级 | Vite 多文件构建 / 静态多文件无构建 | 默认 Vite | 沙箱彻底阻塞时降级（ADR-0003） |
| 子域路由 | 子域 / 主域 path 回退 | 子域优先 | 回退有安全降级说明 |
| 预算与配额 | 仅字段/设置入口占位 | 不执行限流/每日 token 拦截/并发的硬限制 | 已知残余风险；不能对外声称已防护 |
| 自定义 Agent | 系统模板 / 用户自定义（P1） | P0 仅模板 | 不影响 P0 主线；P1 才引入 owner 自定义触发器 |
| 首访 / mock 工具 | `sa_owner` Cookie（HttpOnly/host-only）；`DEMO_TOOLS_ENABLED` 默认 false | bootstrap 默认项目 + 内置技能；P0 不自动种子项目 | 开启 DEMO 时 mock 连接器标 `is_mock=true`；生产默认关闭；预算/限额仅占位 |
| 版本/发布策略 | `default_branch='main'`；恢复新建版本；预览可轮换/关闭；首次发布后 slug 不可改 | 发布必须 verified + entry_route∈pages；更新线上=重新 publish；下线保留数据 | 不自动发布/恢复；回退主域 path 时有安全限制（ADR-0015） |

## 8.6 性能、容量与资源限制

| 项 | 现状 / 目标 | 说明与验证 |
|---|---|---|
| 性能瓶颈 | LLM 延迟与构建/页面验证耗时 | Web 吞吐不是主要瓶颈；FastAPI 异步 + 横向扩展 |
| Worker 并发 | 按 T0 压测结果配置；不预设未经验证的数字；同一会话由 advisory lock 串行 | 不无限复制；同项目并发需受控；单会话队列上限 20；预算/并发限制当前为占位 |
| 构建/验证限制 | 源文件 ≤ 200 / ≤ 2 MB；dist ≤ 10 MB / ≤ 500 文件；120s 超时 | T0 校准；超限结构化拒绝；沙箱资源可配置 |
| SSE 连接 | 按项目单事件流；断线重放 | 连接数目标未测；T+21 验收 |
| 数据库/产物 | 单 PostgreSQL；`artifacts` 存 `jsonb`（有上限）；媒体资产 P0 本地/PVC、P1 对象存储；技能文本快照存 `skill_files` | 大文件不塞 Postgres；达到上限/增长后拆分更多存储后端（ADR-0010/0012） |
| 资产限制 | 单文件默认 25MB（`ASSET_MAX_BYTES` 可调）；消息附件最多 4 个/条；版本引用资产 ≤30；画布节点宽度/高度 40–2000、分组 80–4000、缩放 0.25–4.0、坐标 -100000–100000；每项目总量/画布节点数上限仍为工程性保护 | 超限结构化拒绝（413/422/409）；上传/生成异步队列；媒体节点懒加载与 poster |
| 配额执行 | **不实施**（仅占位） | 匿名公网存在消耗风险；`llm_calls` 记账仍保留，可人工暂停 |
| 性能测试 | 未做 | T0/T+21 至少验证主链路与沙箱并发；不编造 p50/p95 数字 |

## 8.7 开源复用与许可治理

| 类别 | 选型 | 许可策略 / 归属 |
|---|---|---|
| Agent 运行时 | Agno 3.3.6（Apache-2.0） | 锁版本；调用收口 `agent_runtime`；不 fork |
| 队列 / 数据库 / API | Procrastinate、PostgreSQL、SQLAlchemy、Alembic、FastAPI、sse-starlette | MIT/BSD/Apache；lockfile 锁定 |
| 前端 UI | shadcn/ui、AI Elements、Radix、Tailwind、@xyflow/react、open-bot-avatar、shiki（消息/代码块高亮）、CodeMirror 6 + `@codemirror/merge`（文件只读/diff）、Recharts、@dnd-kit、@dagrejs/dagre | 复制式 MIT 组件保留出处与许可；依赖 MIT/ISC |
| 验证 / 测试 | Playwright（Apache-2.0）、pytest、Vitest | 页面验证是产品功能；不做 E2E 测试套件 |
| 不引入 | LiteLLM、Pi、tldraw、Temporal、CompanyOS、专用 Connector Bot 等 | 原因见 ADR-0005/0006/0008；禁止引入商业许可受限包；Scout 保留为调研 Bot |
| 资产存储/媒体 | P0 本地目录/PVC；P1 S3-compatible（MinIO 或平台 bucket）；Pillow/ffprobe 等（T0 核对）；`provider_configs` 统一 `kind=llm|media` | 遵守 ADR-0007/0010；P0 共享卷；P1 私有桶；许可证登记；media labels 不落日志 |
| 许可登记 | 仓库 MIT；`THIRD_PARTY_NOTICES`（已创建） | 新增依赖时补登记；发布前检查 |
