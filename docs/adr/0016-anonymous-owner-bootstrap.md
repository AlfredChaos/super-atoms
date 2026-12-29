# ADR-0016: 首访匿名 Owner 初始化、系统默认 Provider 与公开演示边界

## Status

Accepted — 2026-12-28（补完「无注册可实际使用」与首访种子缺口）

## Context

- 产品承诺「无需注册、打开即用」：浏览器首次访问应自动获得 owner 身份，创建默认项目并立即能发消息生成应用。
- 补齐前 `provider_configs` 与 `connector_accounts` 都是 owner 级，但未定义新 owner 没有配置任何 Provider 时如何运行；评审/访客在无痕窗口拿到的 owner token 与开发者浏览器不同，不会继承本机的 provider key、示例项目或已装技能。
- 若核心生成依赖每个 owner 自己配置 API key / OAuth，公开评审一打开就是空壳或报错，直接违反「实际可用」。
- 同时，负责人已确定：公开演示边界只对 owner 生效；已发布应用/匿名访客不可用；预算与限额仅占位不执行；配置（Composio / 真实 AIGC）验收阶段再补。

## Decision

### 1. 匿名 Owner 身份与初始化

- `POST /api/session/bootstrap`（无需认证）：
  - 若已有有效 `sa_owner` Cookie，直接返回该 owner 的会话信息；
  - 否则生成 256-bit 随机 token，设置 `sa_owner` Cookie：`HttpOnly; Secure; SameSite=Lax; Path=/`，**不设 Domain**（host-only，只作用于 `super-atoms.example.com`）；服务端只存 SHA-256 hash；
  - 事务内幂等执行 `ensure_owner_workspace(owner_hash)`：创建默认项目（`is_default=true`、`key='SA'`、`default_branch='main'`）、安装内置技能到 `owner_skills`（快照自内置 `skill_catalog` 条目）、创建默认 `policies`；
  - 返回 `{owner_created, default_project, projects, system_provider_ok, features}`。
- `projects` 的唯一默认约束：部分唯一索引 `UNIQUE(owner_token_hash) WHERE is_default`；默认项目不可直接删除，需先 `POST /api/projects/{pid}/set-default` 转移。
- `POST`/`PATCH`/`DELETE` 等修改请求校验 `Origin`/`Referer` 必须是 `PUBLIC_BASE_URL`（与 SameSite=Lax 共同防 CSRF）；Cookie 不暴露给页面 JS，也不下发给 `pv-*` / `<slug>` 子域。
- **不自动克隆示例项目**：首访只有空默认项目 + 内置技能；首页建议提示词可直接生成。演示必须走真实生成，不依赖开发者 localStorage 里的预置数据。需要模板时可显式 `POST /api/projects` 创建空项目；后续若做示例库，另走模板 API，不放进 bootstrap 隐藏逻辑。

### 2. 系统默认 Provider 与模型解析

- `provider_configs` 增补 `scope`（`system | owner`）；`owner_token_hash` 在 system 配置为 NULL；`is_default`（system 恰好一个默认；owner 可有一个默认）。
- 启动/迁移时从环境变量幂等 seed 系统默认 Provider（示例：`SYSTEM_LLM_ADAPTER=deepseek`、`SYSTEM_LLM_MODEL=deepseek-chat`、`SYSTEM_LLM_API_KEY` 由 K8s Secret 注入、`SYSTEM_LLM_BASE_URL` 可选），写入 `provider_configs(scope=system, is_default=true, api_key_ref=...)`。真实 key 不落库、只存引用名。
- **解析顺序**：Agent `model_config.provider_config_id`（owner 显式配置）→ owner 默认 provider（`provider_configs.owner_token_hash=当前 owner AND is_default=true`）→ system default provider → 报错 `provider_not_configured`（写 `system_problem` 卡，不静默换模型/伪造成功）。
- `GET /health/ready` 校验数据库可连接 + 迁移完成 + 存在启用的 system default provider；不满足返回 503（演示部署不允许带病上线）。`GET /health/live` 仅进程存活。
- Owner 可在 `POST /api/providers` 添加供应商，但 `api_key_ref` 只能引用**运维预置的 Secret 引用名**（如 `OPENAI_API_KEY`）；API 不接受/不返回明文 key（P0）。P1 才考虑 per-owner 加密密钥仓库。
- 模型能力仍按 `provider_configs.capabilities` 校验；默认 Provider 必须声明 `tool_calling=true`、`structured_output=true`、`streaming=true`。

### 3. 开发/演示工具开关

- `DEMO_TOOLS_ENABLED=true`（默认 false，仅开发/验收环境可开）：bootstrap 为该 owner 创建标记 `is_mock=true` 的 mock 连接器账号（Gmail/Calendar/Slack 等）并允许 mock MCP；`tool_calls` 审计明确记录 `mock=true`。它不是真实 OAuth，不得在文档/演示中写成真实接通；生产默认关闭。
- 真实 Composio / AIGC Provider 配置后续按验收补充；核心 demo（首页→对话→Nova 生成→构建→预览→发布→atomsdb 持久化→画布资产）**不依赖任何连接器**。
- 公开演示边界保持：生成/预览/发布/画布资产对 owner 可用；已发布应用与匿名访客只能访问自己的应用数据，不能使用 owner 连接器、定时器、设置。

### 4. 匿名滥用与限额

- 负责人决定：不实现预算/限流/并发硬限制（字段占位）；已知风险登记在 §11。工程性保护仍生效：输入/上传大小、消息队列长度、沙箱超时、并发受部署副本限制。
- 可选应急：上线前在 Ingress 做基础设施级限流（不改产品代码）；文档不声称已实现配额。

**实现补充（W7-IDENTITY，2026-12-28）**：默认匿名隔离路径保持不变；新增 `DEMO_SHARED_OWNER=true` 时所有访客映射到同一个共享演示 owner（固定 token 的 SHA-256），per-device Cookie 被忽略且不创建新 owner 行。共享模式只是一个普通 owner，所有 owner 校验继续生效；隐私/限流边界与关闭方式见 ADR-0017 与 [`docs/engineering/identity-and-isolation.md`](../engineering/identity-and-isolation.md)。

## Consequences

**更容易**

- 任何评审/访客用无痕窗口打开即拥有可用默认项目，核心生成无需配置/登录。
- Provider 解析有明确回退层级；系统默认配置由运维集中管理，不依赖前端 localStorage 或开发者浏览器状态。
- Cookie 安全边界清晰：HttpOnly + host-only + SameSite，应用子域完全读不到。

**更难 / 需承担**

- 系统默认 key 被所有匿名 owner 共享消耗；无配额时存在被刷风险（已接受，见 §11 R5）；运维需监控/可暂停。
- `provider_configs` 需支持 system 行与 owner 行共存、唯一默认约束与解析优先级；`/health/ready` 与迁移 seed 必须一致。
- P0 不支持 owner 在 UI 填任意新 key（只接受运维 Secret 引用名）；若验收需要自填 key，则要补密钥存储方案。
- 不做预置示例项目会少一些「开箱即看」的观感，但保证演示真实且不受 localStorage 影响。

**T0 验证**

1. 无痕窗口首访：bootstrap 成功、默认项目存在、内置技能已装、无 provider 配置也能触发真实模型 run。
2. Cookie 属性检查：`HttpOnly`、`Secure`、`SameSite=Lax`、host-only；`pv-*` / `<slug>` 子域收不到 `sa_owner`；页面 JS 读不到。
3. 删除/停用 system provider → `/health/ready` 503、run 输出 `provider_not_configured` 卡，不静默失败。
4. `DEMO_TOOLS_ENABLED=false` 时新 owner 无 mock 连接器；开启时 mock grant 可走通且审计标 mock。

**参考**：ADR-0006 Provider Registry；ADR-0008 连接器授权；API [`docs/api/01-auth-session.md`](../api/01-auth-session.md)。

## 实现状态补充（2026-12-28 W7 核对）

- bootstrap 响应含 `owner_created, authenticated, default_project, projects, system_provider_ok, features{demo_tools,aigc:"mock",custom_agents:false}, limits{message_chars:32000, conversation_queue:20, message_attachments:4, quota_enforcement:"placeholder"}`；`GET /api/session` 返回同口径 session 状态。
- 内置技能随镜像 4 个（`skills/builtin/`），bootstrap 时幂等安装为 `source_type="builtin"` 快照；仓库内置技能目录见 API 04 §6。
- 首访 `GET /api/home` 返回 `suggestions`（3 个静态提示词）、`needs_you_count`（pending requests 计数）、`recent_conversations`（最近 5 个）；`POST /api/home/messages` 复用聊天入队语义（202，支持 `Idempotency-Key`）。
- 自动命名（W5）：首个草稿版本后 Worker `auto_name` 仅替换占位项目名/会话标题；不改变本 ADR 的首访/默认工作区语义。
- `/health/ready` 实际检查 `database/migrations/system_provider/asset_store`；系统 Provider `api_key_ref` 对应 Secret 未配置时同样 `system_provider:"missing"`（503）。
- 限流/每日 token 配额仍**未实现**（`quota_enforcement:"placeholder"`）；若后续单独实现，以新的 API/架构变更记录为准。

## 后续变更（W7-PLATFORM 限流与每日预算）

> 本节追加于 2026-12-29（W10-FIX-E）。上方补充中“仍未实现 / `quota_enforcement:"placeholder"`”是 W7 核对时的历史状态；以下为 W7-PLATFORM 之后的当前事实，不改写上方决策原文。

- `LIMITS["quota_enforcement"]` 现为 `"enforced"`（`app/domain/templates.py`）；bootstrap/session 响应同步返回 `quota_enforcement:"enforced"`。
- 已实现**进程内工程性限流**（`app/core/ratelimit.py` + `app/api/middleware.py`）：通用 `/api/*`（owner/IP）、发消息（owner/会话）、Webhook 入站（端点/IP）、SSE 并发连接（owner）、Agent run 并发准入（owner/全局）；超限返回 429 `rate_limited` + `Retry-After`。
- 已实现**每日 token 预算**（`app/domain/token_usage.py`，PostgreSQL `token_usage_daily`，UTC 日、`tokens_in+tokens_out`）：owner 默认与全站上限；超限返回 429 `token_budget_exceeded` / `global_token_budget_exceeded`。阈值与校准见 [`../engineering/limits.md`](../engineering/limits.md) 与 `deploy/k8s/configmap.yaml`（代码默认 5,000,000 / 50,000,000；生产 ConfigMap 40,000,000 / 60,000,000）。
- 仍**无账号级配额与网关/边缘限流**；限流状态在进程内，多副本需共享存储（当前 web/worker 各 1 副本）。详见 [`../engineering/limits.md`](../engineering/limits.md) 与 [`docs/api/README.md`](../api/README.md) §3.5。

