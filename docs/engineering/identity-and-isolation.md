# 身份、隔离与演示共享身份模式

> 相关：[ADR-0016](../adr/0016-anonymous-owner-bootstrap.md)（匿名 owner bootstrap）、[ADR-0017](../adr/0017-demo-shared-owner-mode.md)（演示共享身份）、[`docs/api/01-auth-session.md`](../api/01-auth-session.md)。
> 状态：当前实现 + 演示模式已落地（W7-IDENTITY，2026-12-28）；「未来鉴权设计」一节是设计草案，**明确未实现**。

## 0. 一句话结论

- 默认与生产路径：每个浏览器一个匿名 owner，服务端只存 Cookie token 的 SHA-256，所有资源按 `owner_token_hash` 过滤；跨 owner 访问一律 `404`。
- 演示开关：`DEMO_SHARED_OWNER=true` 时，所有访客映射到**同一个固定演示 owner**，因此面试官打开即看到准备好的项目；代价是该工作区**公开可读可写**，没有按人隐私，也没有按人限流。
- 未来鉴权（邮箱 magic link / OAuth + session 表 + owner 合并）只写了设计，代码未实现。

---

## 1. 当前默认模型：匿名 owner

### 1.1 身份如何建立

1. 浏览器首次调用 `POST /api/session/bootstrap`（无需认证，见 `app/api/session.py`）。
2. 若没有有效 `sa_owner` Cookie：生成 256-bit 随机 token（`secrets.token_urlsafe(32)`，`app/domain/workspace.py:new_owner_token`），服务端只保存 `SHA-256(token)` 到 `owners.token_hash`（`hash_owner_token`），响应下发：
   `Set-Cookie: sa_owner=<token>; HttpOnly; Secure; SameSite=Lax; Path=/`，**不设 `Domain`**（host-only，只作用于工作台 Host）。
3. 首次 owner 初始化（`ensure_owner_workspace`）：创建默认项目（`is_default=true`、`key="SA"`）、默认策略、把内置技能快照安装到 `owner_skills`；`DEMO_TOOLS_ENABLED=true` 时还会创建 `is_mock=true` 的 mock 连接器账号。不自动克隆示例项目。
4. 系统默认 Provider 缺失时 bootstrap 返回 `503 provider_not_configured`，不设 Cookie、不创建 owner/项目（`tests/test_session_api.py::test_bootstrap_503_provider_not_configured_sets_no_cookie_or_owner`）。
5. `GET /api/session` 需要有效 owner；没有有效 Cookie 返回 `401 unauthenticated`，客户端应重新 bootstrap。

`owners` 表只有 `token_hash`、`created_at`、`updated_at`，没有邮箱、密码、昵称。前端显示的「匿名 Owner」是 UI 占位，不是服务端身份字段。

### 1.2 写请求保护

- 所有修改类请求校验 `Origin` / `Referer` 必须匹配工作台 Host（`app/api/middleware.py`），与 `SameSite=Lax` Cookie 共同防 CSRF；`GET` 不受限。
- 应用子域（`pv-*` / `<slug>`）不接收也不读取 `sa_owner`：`HostRoutingMiddleware`（`app/api/app_host.py`）只把工作台 Host 路由到 `/api/*` 与 SPA；应用 Host 上的 owner API、健康探针返回 `404`，响应不带 Cookie/CORS（`tests/test_w3_security_host_cookie.py`、`tests/test_s1_06_host.py::test_app_host_owner_apis_require_dashboard_and_ignore_cookie`）。

---

## 2. 资源隔离机制（以代码为准）

| 维度 | 机制 | 实现位置 | 测试证据 |
|---|---|---|---|
| Owner 解析 | `get_owner_token_hash` → `authenticate_owner`：Cookie token → SHA-256 → `owners` 行存在才通过，否则 401 | `app/api/deps.py` | `tests/test_session_api.py`、`tests/test_w3_security_host_cookie.py` |
| 项目 / 会话 / 消息 / 卡片 / 请求 | 查询强制 `Project.owner_token_hash == 当前 owner`；跨 owner 统一 `404`（不泄露资源是否存在） | `app/api/deps.py`（`get_project_or_404` 等）、各 `/api` 路由 | `tests/test_session_api.py::test_cross_owner_project_access_returns_404`、`tests/test_w3_security_cross_owner.py::test_cross_owner_resource_matrix_returns_404` |
| 同 owner 跨项目引用 | 引用其它项目的 version / issue / asset / agent 等按目标资源归属校验，拒绝越项目拼接 | `app/api/*`、domain 层 | `tests/test_w3_security_cross_owner.py::test_cross_project_references_rejected_in_own_project`、`::test_sse_same_owner_cross_project_event_isolation` |
| 资产（上传 / 生成 / 下载） | `get_asset_for_owner` / `get_asset_job_for_owner` join `projects` 过滤 owner；跨 owner `404`；上传大小/MIME 白名单 | `app/domain/assets.py`、`app/api/assets.py` | `tests/test_w2_02_assets.py`、`tests/test_w3_security_cross_owner.py`、`tests/test_w3_security_sandbox_upload.py` |
| 资产存储 | P0 本地目录/PVC（`ASSET_STORE=local`），按项目路径存放；沙箱只拿构建输入，不挂 DB/密钥/PVC 业务数据 | `app/domain/assets.py`、`deploy/k8s/sandbox.yaml`、`deploy/k8s/networkpolicy.yaml` | `tests/test_w3_security_sandbox_upload.py` |
| SSE 事件流 | `/api/projects/{pid}/events` 先走 `get_project_or_404`；事件按项目 `seq` 保留与重放，订阅者只能连自己 owner 的项目 | `app/api/events.py`、`app/domain/events.py` | `tests/test_events_sse.py::test_sse_headers_auth_cross_owner_and_hello`、`tests/test_w3_security_cross_owner.py` |
| Eval / 评测 | 普通 run / summary / disagreement 按 `owner_token_hash` 过滤（`get_eval_run_for_owner`、`eval_summary` 等）；**唯一全局例外**是 CLI 创建的全局 run（`EVAL_CLI_OWNER_TOKEN_HASH`，`project_id=null`，声明为「所有 owner 可见」） | `app/api/eval.py`、`app/domain/eval.py`、`app/eval/service.py` | `tests/test_w3_security_cross_owner.py`、`tests/test_w2_06_api.py` |
| 应用数据 `app_state`（atomsdb） | 由 Host 推导 `namespace`（预览 `pv-<slug>` / 发布 `<slug>`）；`/api/apps/{namespace}/state` 校验 Host 与 namespace 一致，否则 `404 namespace_host_mismatch`；不可见应用 `404 app_not_found`；数据按 `(namespace, client_id, key)` 分区，`client_id` 存浏览器 localStorage；每 client 256 key、单值 64KB 限额 | `app/api/apps.py`、`app/domain/app_state.py`、`app/domain/host.py` | `tests/test_s1_06_atomsdb.py`（含 `test_namespace_isolation_preview_publish_and_rotate`、`test_quota_256_keys_per_client`）、`tests/test_s1_06_host.py`、`tests/test_w3_security_host_cookie.py` |
| Host / 子域 | 工作台 Host、`pv-<slug>`、`<slug>` 三类路由分离；应用子域不提供 owner API、不读 owner Cookie、CSP `connect-src 'self'` | `app/api/app_host.py`、`app/domain/host.py` | `tests/test_s1_06_host.py`、`tests/test_w3_security_host_cookie.py` |
| Agent 运行时 / Agno | run 携带 `owner_token_hash`；工具（Milo 工具、skill 加载、连接器查找、模型可见性）按 `owner_token_hash` 过滤；Agno `user_id` 使用 owner hash，避免跨 owner 共享会话/记忆 | `app/agent_runtime/runtime.py`、`skills.py`、`mcp.py`、`milo_tools.py`、`models.py` | `tests/agent_runtime/*`、`tests/test_w2_05_linkage.py`、`tests/test_w6_4_milo_tools.py` |
| 连接器 | `connector_accounts.owner_token_hash` 归属 owner；Agent 必须拿到 `agent_tool_grants` 才能使用具体工具；默认拒绝；写工具审批；`is_mock=true` 与真实连接严格区分 | `app/api/connectors.py`、`app/domain/connectors.py`、`app/agent_runtime/mcp.py` | `tests/test_w2_04_connectors_api.py`、`tests/test_agent_runtime/test_w2_04_connectors_runtime.py` |
| 模型供应商 | `provider_configs.scope = system | owner`；owner 只能看到自己的 owner 配置与 system 默认；解析顺序 Agent → owner → system；密钥只存 Secret 引用，不返回明文；owner scope 禁止引用 `SYSTEM_LLM_API_KEY`/环境提供的运维 ref，`resolve_secret` 不回退读系统密钥；owner `base_url` 拒绝 loopback/私网/链路本地/元数据（`invalid_base_url`） | `app/agent_runtime/models.py`、`app/domain/providers.py`、`app/api/providers.py`、`app/services/provider_probe.py` | `tests/test_w2_05_providers.py`、`tests/test_agent_runtime/test_provider_resolution.py`、`tests/test_w10_fix_security.py` |
| 技能库 | `owner_skills.owner_token_hash` 归属 owner；安装时把技能目录快照进 DB，Agent 只能绑定同 owner 技能 | `app/domain/skills.py`、`app/api/skills.py` | `tests/test_w2_05_skills.py`、`tests/test_agent_runtime/test_skills.py` |
| 定时 / Webhook | 定时任务与 webhook 端点都挂在项目下并走 owner 校验；webhook 入站校验 HMAC 签名、请求体上限 64KB、`dedupe_key` 幂等 | `app/api/schedules.py`、`app/api/webhooks.py`、`app/domain/webhooks.py` | `tests/test_w2_03_schedules.py`、`tests/test_w2_03_webhooks.py`、`tests/test_w3_security_webhooks_injection.py` |
| 沙箱 | `builder-sandbox` 无 DB、无密钥、无外网；NetworkPolicy 只允许 worker → 8080；子进程环境变量白名单、路径/依赖/产物校验 | `builder_sandbox/`、`deploy/k8s/networkpolicy.yaml` | `tests/test_sandbox_client_s1_05.py`、`tests/test_w3_security_sandbox_upload.py` |
| 限额 / 限流 | 已实现（W7-PLATFORM，`limits.quota_enforcement="enforced"`）：HTTP/消息/Webhook/SSE/Agent run 并发限流 + owner/全站每日 token 预算（见 [`limits.md`](limits.md)）；演示共享模式下 owner 维度由全体访客共享，IP 桶与全站预算兜底；工程性保护仍在（输入长度、消息队列 20 条、上传大小、沙箱超时、`app_state` 每 client 256 key） | `app/core/ratelimit.py`、`app/domain/token_usage.py`、`app/api/middleware.py`、`app/domain/templates.py:LIMITS` | `tests/test_platform_limits.py`、`tests/test_session_api.py`、`tests/test_w3_security_webhooks_injection.py` |

> 这张表说明：隔离不依赖前端隐藏按钮，而是每个服务端查询都带 `owner_token_hash` 过滤，越权统一表现为 `404`。

---

## 3. 演示共享身份模式（`DEMO_SHARED_OWNER=true`）

### 3.1 解决的问题

默认的 per-device 匿名 owner 隔离严格，但面试官用自己的设备打开演示链接时会拿到新的空 owner，看不到之前准备好的项目、会话、版本与画布。演示共享身份模式让所有访客共享同一个「演示 owner」，同时不删除默认隔离路径。

### 3.2 行为

配置（`app/core/config.py`）：

| 配置 | 环境变量 | 默认 | 说明 |
|---|---|---|---|
| `demo_shared_owner` | `DEMO_SHARED_OWNER` | `false` | 为 `true` 时启用共享演示 owner |
| `demo_shared_owner_token` | `DEMO_SHARED_OWNER_TOKEN` | 固定占位字符串（`DEMO_SHARED_OWNER_TOKEN_DEFAULT`） | 共享 owner 的固定 token；`SecretStr`，不进 repr/日志/JSON 响应；只存 SHA-256 到 `owners.token_hash` |

启用后：

1. `POST /api/session/bootstrap` 始终解析到 `SHA-256(demo_shared_owner_token)` 对应的同一个 owner 行：不存在则创建（`owner_created=true`），存在则复用（`owner_created=false`）。无论请求是否带 Cookie、带的是不是旧 per-device Cookie，都指向共享 owner；旧 Cookie 不会创建新 owner 行。
2. 响应仍下发与默认路径相同属性的 Cookie：`sa_owner=<shared token>; HttpOnly; Secure; SameSite=Lax; Path=/`（无 `Domain`），因此浏览器侧行为与接口契约不变。
3. `GET /api/session` 等所有走 `get_owner_token_hash` / `authenticate_owner` 的接口，在演示模式下都解析到共享 owner——没有 Cookie 或带旧 Cookie 也一样（前提是共享 owner 已由 bootstrap 创建，否则仍 `401`，客户端会先 bootstrap）。
4. 共享 owner 只是**一个普通 owner**：项目、会话、卡片、资产、SSE、eval、连接器、技能、供应商、沙箱、Host、namespace 校验全部沿用原来的 owner 过滤，没有任何绕过鉴权的新路径。区别仅在于「谁拿到这个 owner」——所有访客拿到同一个。
5. `features.demo_shared_owner`（`GET /api/session` 与 `POST /api/session/bootstrap` 的 `features` 对象）返回 `true/false`，供前端显示「演示模式 · 共享身份」提示。字段默认 `false`，旧的消费者可忽略，向后兼容。
6. 并发首次 bootstrap：`ensure_owner` 使用 `INSERT ... ON CONFLICT DO NOTHING RETURNING` + 行锁，两个并发请求只会创建一行 owner（`tests/test_demo_shared_owner.py::test_ensure_owner_is_conflict_safe_under_concurrency`）。

### 3.3 开启与关闭

- 本地开发：`.env` 设置 `DEMO_SHARED_OWNER=true`（可选 `DEMO_SHARED_OWNER_TOKEN=<自定义>`）。
- 线上演示：`deploy/k8s/configmap.yaml` 中 `DEMO_SHARED_OWNER: "true"`（当前线上配置）；修改后滚动重启 web/worker/migrate 让配置生效。
- 关闭（恢复 per-device 隔离）：把 `DEMO_SHARED_OWNER` 设为 `false`（或从 configmap 删除）并滚动重启。**不需要迁移**：
  - 新访客重新获得独立的匿名 owner 与默认项目；
  - 原来的共享演示 owner 行及其项目/会话/资产仍留在 DB 中，只是不再有新的访客映射过去；需要保留展示数据时不要删除该 owner 行；
  - 浏览器里残留的共享 Cookie 在 demo 关闭后变成普通 per-device token，对应的是那个已有共享 owner（如果它还存在），不会看到别人的内容；如需彻底断开可让用户清 Cookie 或轮换 `DEMO_SHARED_OWNER_TOKEN`。

### 3.4 风险与边界

| 风险 | 说明 | 缓解 |
|---|---|---|
| 公开可读可写 | 所有访客共享同一个 owner：任何人都能看到、修改、创建、删除演示项目/会话/版本/资产/连接器 grant | 演示前备份；演示结束后恢复或重建；不要把真实个人数据/真实密钥放进演示 owner |
| 恶意清空/污染 | 公网上的匿名访客可以删除/改名项目、发大量消息、触发真实 LLM 消耗 | 每日/演示前 DB + `DATA_DIR` 备份与恢复流程（见 `docs/implementation/deploy.md` §7）；演示结束关闭 `DEMO_SHARED_OWNER`；紧急时直接下线/恢复备份 |
| 无逐用户限流 | 共享 owner 下所有访客共用同一 owner 桶、同一 SSE 并发桶与同一 owner 每日 token 预算（W7-PLATFORM 已实现，见 [`limits.md`](limits.md)）；owner 维度无法区分个体 | 同时按客户端 IP 计量（IP 桶 + 全站每日预算 `DEMO_GLOBAL_DAILY_TOKEN_BUDGET` 兜底）；演示期保留 Ingress 基础设施级限流与备份；可考虑只读展示模式（未实现） |
| Token 公开性 | 固定 token 写在代码/配置中，且通过 Set-Cookie 下发给每个访客；它不是凭证——演示模式设计上就是无身份隔离 | 不把自定义 token 当作秘密；不要在日志或 JSON 响应里打印它；演示结束按 §3.3 关闭 |
| 演示数据归属 | 共享 owner 与 per-device owner 在 DB 里没有类型标记，只能通过 `SHA-256(token)` 识别 | 文档记录默认 token 的 hash；切换/清理时按 `owner_token_hash = SHA-256(DEMO_SHARED_OWNER_TOKEN)` 定位数据 |

### 3.5 前端提示

`GET /api/session` / `POST /api/session/bootstrap` 的 `features.demo_shared_owner === true` 时，前端在全局左栏 owner 区域显示小徽标「演示模式 · 共享身份」，tooltip 说明「所有访客共享同一演示身份，内容公开可见」。徽标只是提示，不承担任何权限判断。

---

## 4. 未来鉴权设计（未实现）

> 以下是设计草案，代码中**没有**账号、登录、session 表或 owner 合并实现。当前只有匿名 owner 与演示共享 owner。

### 4.1 目标

- 保留「无需注册即可试用」的匿名体验；
- 需要时用户可以把匿名 owner 升级为真实账号，跨设备访问自己的项目；
- 演示/面试场景可继续用共享 owner，但可以只读或按邀请码访问。

### 4.2 账号与登录

- **主路径：Email magic link**：`POST /api/auth/email/start`（限流 + 防枚举统一响应）→ 邮件一次性链接（短期 token，单次使用）→ `GET /api/auth/email/verify` 建立 session。
- **可选：OAuth**（GitHub / Google）：回调校验 `state` + PKCE，只取稳定 `provider_account_id` 与邮箱。
- 不存明文密码；邮箱变更需重新验证；账号表 `accounts(id, email, created_at, status)` 与 `auth_identities(provider, provider_account_id, account_id)` 分离。

### 4.3 Session 表与 Cookie

- `sessions(id, account_id nullable, owner_token_hash, token_hash, created_at, expires_at, revoked_at, user_agent_hash, ip_hash)`；浏览器只拿随机 session token，服务端存 SHA-256。
- Cookie 名称区分匿名与登录（如 `sa_session` 与 `sa_owner`），属性保持 `HttpOnly; Secure; SameSite=Lax; Path=/; host-only`。
- 匿名 Cookie 在登录后仍可保留用于「回填」；登出只撤销 session，不立即删除账号数据。

### 4.4 Owner 绑定与合并

- 登录时若浏览器带匿名 `sa_owner` 且该 owner 尚未绑定账号：创建绑定 `owner_bindings(owner_token_hash, account_id)`，把匿名项目归到账号下（不复制数据，只改归属索引）。
- 一个账号可有多个 owner（不同设备匿名访问产生的）→ 登录后提供「合并到主工作区」：按项目逐项迁移（项目 key 冲突时重新编号），保留原 owner 行用于审计/回滚；默认不自动合并多个账号。
- 未登录的匿名 owner 设置过期（如 30/90 天）与清理任务；绑定后的数据随账号保留。
- 迁移期间服务端解析顺序建议：`session cookie → 绑定的 account → 匿名 owner cookie`；`owner_token_hash` 继续作为资源过滤主键，避免一次大改所有查询。

### 4.5 权限与审计

- 当前单一 owner 模型下先加 `accounts.role`（`user | admin`）与资源归属；团队/协作（多成员共享项目）属于更后续阶段，需新增 `project_members` 而不是复用 owner。
- 审计：登录、绑定、合并、导出、删除账号写 `audit_events`（actor、action、target、ip_hash、user_agent_hash）；api_key/连接器密钥继续只存引用/密文。
- 演示共享 owner 可保留为特殊只读账号或单独的 `DEMO_MODE=readonly` 配置，避免与真实账号混用。

### 4.6 按用户限流与配额

- 中间件按维度计数：IP（防刷 bootstrap/登录）、账号/owner（消息、生成、构建、eval）、全局（保护系统默认 Provider key）。
- W7-PLATFORM 已落地：匿名 owner 按 `owner_token_hash`（中间件按 Cookie 哈希）计量，演示共享模式下 owner 桶/owner 预算由全体访客共享，因此额外叠加 IP 桶与全站每日预算（`DEMO_GLOBAL_DAILY_TOKEN_BUDGET`）；`policies.daily_token_budget` 已执行（`quota_enforcement="enforced"`）。登录后按 `account_id` 的独立配额属于未来鉴权范围（未实现）。
- 超限返回 `429 rate_limited` / `token_budget_exceeded` / `global_token_budget_exceeded`（带 `Retry-After`）；`limits.quota_enforcement` 已从 `placeholder` 切换为 `enforced`。

### 4.7 迁移步骤（建议顺序）

1. 新增 `accounts` / `auth_identities` / `sessions` / `owner_bindings` 表与邮箱发送适配器（迁移 `0005_auth`）。
2. 新增 `/api/auth/*`，保留匿名 bootstrap 不变；`authenticate_owner` 增加「session cookie 优先」解析，未知 session 回退匿名。
3. 前端登录/绑定入口：登录成功后保留当前匿名数据可见，提示合并。
4. 审计、按账号限流与账号级配额（匿名 owner 的 `limits.quota_enforcement` 已由 W7-PLATFORM 置为 `enforced`；账号维度待实现）。
5. 最后再考虑可选的团队协作与演示只读模式。

---

## 5. 威胁模型（摘要）

| 威胁 | 默认模式 | 演示共享模式 | 缓解 |
|---|---|---|---|
| 访客 A 读/改访客 B 的项目 | 不可行：owner 过滤 + 404 | 设计上所有访客是同一 owner（非越权，是共享） | 演示前不放隐私数据；结束后关闭开关 |
| 恶意用户清空演示数据 | 只能清自己的 owner | 可清空共享 owner 全部数据 | 每日备份 + 演示前快照 + 一键恢复；必要时只读/下线 |
| 恶意用户污染内容（塞广告、提示词注入） | 仅污染自己 | 污染所有访客可见内容 | 演示期人工监控；恢复备份；未来只读模式 |
| 刷 bootstrap / 消息 / LLM 费用 | 已实现 IP + owner 限流、会话/消息限流、Agent run 并发准入与 owner/全站每日 token 预算（见 [`limits.md`](limits.md)） | owner 桶、SSE 并发与 owner 预算由全体访客共享，消耗更集中；IP 桶与全站预算兜底 | 保留 Ingress 限流、监控与每日备份；耗尽时暂停系统默认 Provider 或等待 UTC 日重置；异常高消耗查 `token_usage_daily` / 限流日志 |
| 子域窃取 owner Cookie | 不可行：host-only + 应用子域无 owner API | 同样不可行；共享 token 本来也不是秘密 | `tests/test_w3_security_host_cookie.py` |
| 枚举/遍历他人资源 ID | 不可行：跨 owner 404 | 共享 owner 内所有资源本就互相可见 | 非敏感演示内容才放入 |
| 应用数据互读 | `client_id` + namespace 分区 | 应用数据不受 demo 开关影响（仍按 namespace/client_id 隔离） | `tests/test_s1_06_atomsdb.py` |

---

## 6. 参考与测试索引

- 身份与 bootstrap：`app/core/config.py`、`app/api/session.py`、`app/api/deps.py`、`app/domain/workspace.py`
- 演示共享 owner 测试：`tests/test_demo_shared_owner.py`
- 默认 session 契约与隔离：`tests/test_session_api.py`
- 跨 owner 安全矩阵：`tests/test_w3_security_cross_owner.py`
- Host / Cookie 隔离：`tests/test_w3_security_host_cookie.py`、`tests/test_s1_06_host.py`
- atomsdb / `app_state`：`tests/test_s1_06_atomsdb.py`
- SSE：`tests/test_events_sse.py`
- 沙箱与上传：`tests/test_w3_security_sandbox_upload.py`
- 部署与备份：`docs/implementation/deploy.md`
