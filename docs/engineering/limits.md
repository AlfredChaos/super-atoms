# 限流与限额设计（W7-PLATFORM）

> **状态**：2026-12-28 实现并接入限流与 token 预算；**2027-01-02 新增 CAP-10a 资源配额与构建预检/并发/队列限制**（`app/domain/quotas.py`、`app/worker/version_pipeline.py`、`app/domain/{workspace,publishing,assets,versions}.py`），见 §9；**同日新增 CAP-10b 保留与 GC**（`app/domain/retention.py`、`app/worker/always_on.py:retention_gc`、迁移 `0009_retention_gc`），见 §10。
> **对应契约**：[docs/api/12-errors-enums-schemas.md](../api/12-errors-enums-schemas.md)、[observability.md](observability.md)。
> **范围**：在线 demo 的 HTTP / 消息队列 / Webhook / SSE / Agent run 并发保护，owner 级与全站级每日 token 预算，§9 的存储/数量/构建配额与构建前预检，以及 §10 的版本/资产/预览/日志保留与 GC。
> **全局配额与生命周期**：配额口径与默认值见 §9，保留/GC 口径见 §10；设计演进见 [`capability-lifecycle.md`](capability-lifecycle.md)（对应 [ADR-0021](../adr/0021-capability-profiles.md)）；版本/资产/预览 GC 已由 #187 实现。

## 1. 背景与约束

Super Atoms 线上 demo 没有账号体系：每个浏览器首次 `POST /api/session/bootstrap` 得到匿名 owner（`sa_owner` Cookie），LLM 调用按第三方 token 计费。没有工程约束时，三类风险同时存在：

1. 单个页面/脚本高频请求打满 web、消息队列或 SSE 连接；
2. 单个 owner 或整站持续发任务把第三方 LLM 额度烧光；
3. 多用户同时提交任务时，worker 被单一 owner 占满，其他人长时间排队。

当前部署事实（`deploy/k8s/web.yaml`、`deploy/k8s/worker.yaml`）：**web = 1 副本、worker = 1 副本**（worker 进程内 `WORKER_CONCURRENCY=2`），PostgreSQL 16 单实例，入口只有 ingress-nginx。因此：

- HTTP/消息/Webhook/SSE/worker 并发限制使用**进程内内存限流器**（零依赖、低延迟，重启即清零）；
- token 预算计数落 PostgreSQL（`token_usage_daily`），因为 LLM 调用发生在独立 worker 与 web 进程，且需要重启后保留、原子累加；
- 多副本路径见 §7，当前**未实现**共享限流存储。

## 2. 场景、算法与阈值总表

| 场景 | 作用对象（key） | 算法 | 默认阈值 | 配置项（env） | 超限行为 |
|---|---|---|---|---|---|
| 通用 HTTP API | owner Cookie 哈希 + 客户端 IP | 滑动窗口日志（精确） | owner 300 次/60s；IP 600 次/60s | `RATE_LIMIT_API_REQUESTS`、`RATE_LIMIT_API_IP_REQUESTS`、`RATE_LIMIT_API_WINDOW_SECONDS` | 429 `rate_limited` + `Retry-After` |
| 发消息 `POST /api/conversations/{cid}/messages` | owner Cookie、会话 ID | 滑动窗口日志（在通用 API 之外叠加） | owner 30 次/60s；会话 20 次/60s | `RATE_LIMIT_MESSAGES_PER_OWNER`、`RATE_LIMIT_MESSAGES_PER_CONVERSATION`、`RATE_LIMIT_MESSAGES_WINDOW_SECONDS` | 429 `rate_limited`（`details.scope=messages_*`） |
| Webhook 入站 `POST /api/webhooks/{id}` | webhook 端点 ID、客户端 IP | 滑动窗口日志 | 端点 60 次/60s；IP 120 次/60s | `RATE_LIMIT_WEBHOOK_REQUESTS`、`RATE_LIMIT_WEBHOOK_IP_REQUESTS`、`RATE_LIMIT_WEBHOOK_WINDOW_SECONDS` | 429 `rate_limited`（`details.scope=webhook_*`） |
| SSE 事件流 `GET /api/projects/{pid}/events` | owner | 计数信号量（并发连接数） | 每 owner 10 条并发 | `RATE_LIMIT_SSE_CONNECTIONS_PER_OWNER` | 429 `rate_limited`（`details.scope=sse_connections`） |
| Agent run 并发准入 | owner、全局（worker 进程） | 计数信号量 + 延迟重入队（背压） | 每 owner 2 个；全局 4 个 | `RATE_LIMIT_MAX_ACTIVE_RUNS_PER_OWNER`、`RATE_LIMIT_MAX_ACTIVE_RUNS_GLOBAL`、`RATE_LIMIT_ACTIVE_RUN_RETRY_DELAY_SECONDS` | 不放失败卡片；保持 ticket `queued`，`delay_seconds` 后重投 job |
| Owner 每日 token 预算 | owner（UTC 日） | 运行前检查 + 完成时原子 UPSERT（`ON CONFLICT`） | 代码默认 5,000,000；生产 ConfigMap 40,000,000（校准后，≈25 次完整生成/天）tokens/日（`policy.daily_token_budget` 可覆盖） | `DEMO_DAILY_TOKEN_BUDGET` | 429 `token_budget_exceeded`（API 预检）；worker 内以同错误码失败 message/ticket |
| 全站每日 token 上限 | 全局（UTC 日） | 同上 | 代码默认 50,000,000；生产 ConfigMap 60,000,000（校准后）tokens/日 | `DEMO_GLOBAL_DAILY_TOKEN_BUDGET` | 429 `global_token_budget_exceeded` |

说明：

- 所有 `RATE_LIMIT_*` 阈值或 `DEMO_*_TOKEN_BUDGET` 设为 `0` 表示**关闭该项检查**（不限流/不限预算）；窗口必须 ≥1 秒。
- 现有领域限制仍然生效：单会话队列上限 20 条（409 `message_queue_full`）、单消息 32,000 字符、Webhook body 64KB、单 owner 项目数等；它们与限流互补，不是替代。
- `RATE_LIMIT_ENABLED=false` 关闭全部 HTTP/SSE/并发限制（保留 token 预算；预算用 `DEMO_*_BUDGET=0` 关闭）。仅用于本地压测/排障。

### 为什么选择这些算法

| 算法 | 用在哪 | 理由 | 放弃的替代方案 |
|---|---|---|---|
| 滑动窗口日志（精确记录窗口内每次命中的时间戳） | HTTP API、发消息、Webhook | 阈值低、QPS 有限，内存为 O(limit)；不存在固定窗口在窗口边界的 2× 突发；能精确算出 `Retry-After`（等最早一次命中过期） | 固定窗口有边界双倍突发；令牌桶需要按速率调参，对“每分钟 N 次”的直观配额不如窗口好解释；漏桶会把正常 burst 也削平 |
| 计数信号量 | SSE 连接、Agent run 并发 | 需求是“同时最多 N 个长期占用资源”，不是速率；计数最小且 O(1) | 令牌桶/窗口管不住长连接占用；队列无上限会造成资源堆积 |
| 运行前检查 + 完成后原子 UPSERT | token 预算 | 单次 LLM run 的真实 token 用量只有完成后才知道；`ON CONFLICT DO UPDATE` 在 PostgreSQL 行锁下天然支持多进程/多副本并发累加且无丢失更新 | 运行前预扣（reserve）需要估算上限，容易误杀或浪费；本版不做 |

## 3. 各场景实现细节

### 3.1 通用 HTTP API（`RateLimitMiddleware`）

- 只处理 `/api/*`；`/health/*` 与静态资源（含前端 SPA）不计数，避免探针/加载页面触发限流。
- owner key 来自 `Cookie: sa_owner=...` 的 **SHA-256 前 32 位十六进制**，内存里不存原始 Cookie，日志也不输出 key。
- IP 来自 `X-Real-IP`（ingress-nginx 用 `$remote_addr` 覆盖，客户端不可伪造），否则 `X-Forwarded-For` 第一段，否则 ASGI `client`。`RATE_LIMIT_TRUST_PROXY_HEADERS=false` 时始终用 TCP peer 地址（web 直接暴露时的安全选择）。
- 有 owner Cookie 时同时检查 owner 桶与 IP 桶（任一超限即拒绝）；无 Cookie 时只检查 IP 桶（覆盖 `session/bootstrap` 及未认证请求）。
- 通过请求的响应也带 `X-RateLimit-Limit/Remaining/Reset`（取剩余比例最小的一桶）；被拒绝响应额外带 `Retry-After`（向上取整秒数）。
- 中间件顺序：`RequestIdMiddleware` → `RateLimitMiddleware` → `HostRoutingMiddleware` → `OriginCheckMiddleware` → 路由。因此 429 响应一定有 `request_id`，并与 `X-Request-Id` 一致。

### 3.2 发消息限流

`POST /api/conversations/{cid}/messages` 在通用 API 桶之外再检查：

1. owner 维度：防止单 owner 在多个会话刷消息；
2. 会话维度：防止单会话刷满 20 条队列。

命中任一即 429，`details.scope` 为 `messages_owner` 或 `messages_conversation`。消息真正入队前还会做 token 预算预检（见 §3.6），超预算同样 429。`POST /api/home/messages` 也做 token 预算预检并经过通用 API 限流（未加独立消息桶，默认走同一套 owner/IP 保护）。

### 3.3 Webhook 入站限流

`POST /api/webhooks/{webhook_id}` 跳过通用 API 桶，使用独立的端点 + IP 滑动窗口；先限流再读 body（`_read_limited_body` 只会在通过限流后执行），避免刷流量放大内存/CPU。webhook 管理端点（`/api/projects/{pid}/webhooks` 等）仍走通用 API 桶。

### 3.4 SSE 连接数

`GET /api/projects/{pid}/events` 在认证 + 项目归属校验通过后，向 `app.state.rate_limiter` 申请一个 per-owner 并发槽；返回 `StreamingResponse` 时包装生成器，在流结束/客户端断开/取消时 `finally` 释放。超限返回 429（`details.scope=sse_connections`）。进程内计数在进程重启/连接断开时自动归零。

### 3.5 Agent run 并发准入（worker）

`app/worker/attempt.py:run_ticket_attempt` 是对外的包装函数：

1. 解析 ticket，读取 `owner_token_hash`、ticket 阶段与 assignment 状态；只有 `ticket.stage='queued'`、未请求取消且存在 `queued/running` assignment 的任务才需要准入；
2. 原子申请两个并发槽：`run:owner:<hash>`（`RATE_LIMIT_MAX_ACTIVE_RUNS_PER_OWNER`）与 `run:global`（`RATE_LIMIT_MAX_ACTIVE_RUNS_GLOBAL`）；任一满即不执行；
3. 超限时**不把 ticket 标记失败**：ticket 保持 `queued`，记录结构化日志 `action=run_admission_deferred`，调用 `enqueue_run_ticket_attempt(..., delay_seconds=...)` 延迟重投（`queueing_lock` 防止重复延迟 job 堆积，`schedule_in` 由 Procrastinate 的 `scheduled_at` 实现）；
4. 被准入的任务在 `try/finally` 中释放槽位。

设计取舍：

- 选择“排队（延迟重投）”而不是“拒绝失败”，因为这是容量竞争而非用户错误；前端继续显示排队状态，不需要额外错误码。
- 单个任务内（initial → build/Pip → repair → follow-up）全程持有一个槽位；`_invoke_nova` / `_run_pip_judge` 每次调用前继续检查 token 预算，避免中途超支。
- `run:global` 默认 4，但当前单 worker `WORKER_CONCURRENCY=2`，实际同时执行上限是 2；该配置是为多副本/提高并发预留的安全阀。
- 队列上限：新任务入队受消息限流（§3.2）与并发准入（延迟重投）约束；长时间排队由 watchdog 队列超时（900s）兜底标记 blocked，避免无限堆积。

### 3.6 Token 预算（owner + 全局）

数据表 `token_usage_daily`（迁移 `alembic/versions/0004_platform_limits.py`）：

| 列 | 类型 | 说明 |
|---|---|---|
| `day` | `DATE` | UTC 日历日（主键） |
| `scope` | `TEXT` | `global` 或 `owner`（主键，CHECK 约束） |
| `subject` | `TEXT` | global 固定 `*`；owner 为 `owners.token_hash`（主键） |
| `tokens_in` / `tokens_out` | `BIGINT` | 当日累计输入/输出 token（≥0） |
| `calls` | `BIGINT` | 当日已完成记账的 LLM 调用次数 |
| `updated_at` | `TIMESTAMPTZ` | 最近更新时间 |

**记账（已实现）**：`DbLlmCallRecorder.record()` 在写入 `llm_calls` 的同一短事务里，用 savepoint 执行：

```sql
INSERT INTO token_usage_daily (day, scope, subject, tokens_in, tokens_out, calls, updated_at)
VALUES (:day,'global','*',:tin,:tout,1,now()), (:day,'owner',:owner,:tin,:tout,1,now())
ON CONFLICT (day, scope, subject) DO UPDATE SET
  tokens_in = token_usage_daily.tokens_in + EXCLUDED.tokens_in,
  tokens_out = token_usage_daily.tokens_out + EXCLUDED.tokens_out,
  calls = token_usage_daily.calls + EXCLUDED.calls,
  updated_at = now();
```

`llm_calls` 的所有调用方（Milo 判断/聊天、Nova/Pip/Scout、自动命名、Eval 等）都经过 runtime 的 recorder，因此都会计入。`day` 取**记账时刻的 UTC 日**（跨 UTC 午夜的 run 记在完成当天）。

**生产阈值校准（2026-12-28 实测）**：线上 `llm_calls` 表实测一次完整生成消耗约 **1.1–1.6M tokens**（input 约 1.0–1.6M + output 约 0.1M）。`DEMO_SHARED_OWNER=true`（ADR-0017）下所有访客共享同一个 owner，owner 预算等于全站预算，原生产值 `DEMO_DAILY_TOKEN_BUDGET=5000000` 只能支撑约 3 次生成/天。因此 `deploy/k8s/configmap.yaml` 调整为 `DEMO_DAILY_TOKEN_BUDGET=40000000`（≈25 次完整生成/天）与 `DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`（全站兜底上限）。`app/core/config.py` 与 `.env.example` 的本地默认值保持 5,000,000 / 50,000,000（单 owner 本地开发口径）。

**预算来源**：检查时项目 `policies.daily_token_budget` 非空则用该值（`budget_source=policy`），否则用 `DEMO_DAILY_TOKEN_BUDGET`（`budget_source=env_default`）。注意 policy 是项目级字段、计数器是 owner 级：同一 owner 的多个项目共享 owner 当日用量，当前规则是“该次运行所属项目的 policy 覆盖该次检查的 owner 预算”，文档化即可；若需严格 owner 级统一策略，后续可在 owner 表新增字段。`quota_enforcement` 现在为 `enforced`（旧数据由 0004 迁移更新）。

**检查点（已实现）**：

- HTTP 入口：`POST /api/conversations/{cid}/messages` 与 `POST /api/home/messages` 入队前检查，超限直接返回 429（带 `Retry-After` 到下一个 UTC 零点），不创建消息/Inbox 事件；
- Milo：`_call_milo`（判断）与 `_stream_milo_reply`（聊天回复）在 `runtime.start_run` 前检查，超限把消息/事件置 failed，错误码为 `token_budget_exceeded` / `global_token_budget_exceeded`；
- Nova：`run_ticket_attempt` 在创建草稿/开始 attempt 前检查（超限直接 `fail_attempt`，不创建版本草稿）；`_invoke_nova` 在每次生成（含修复轮、追问）前再检查；
- HITL 恢复：`resume_requirement` 在 `resume_from_request` 前检查，超限让 ticket/消息以同错误码失败；
- Pip 评审：`_run_pip_judge` 每次尝试前检查，超限立即按失败结束，不进行后续修复轮；
- 自动命名：`auto_name_project` 在 LLM 调用前检查，超限直接跳过（保留占位名称并记录 warning）。

**原子性与超发边界**：

- 并发记账靠单条 `ON CONFLICT DO UPDATE` 原子累加，不会丢更新；`token_usage_daily` 对多副本/多进程天然安全。
- 预算检查与记账之间存在时间窗：同时启动的多个 run 可能都通过检查，随后在途 token 才完成记账；因此当日总消耗最多超出“预算 + 同时在途 run 的用量”。下一个 run 会被拒绝。
- 未实现单 run 的硬性 token 上限（Agno 流式调用中途强制中止需要接入 token 回调/取消逻辑），属于已知缺口；当前是“事后记账 + 下次拒绝 + 每次子调用前拒绝”。
- 检查函数在 worker 侧异常（如数据库短暂不可用）时 **fail-open** 并记录 `token_budget_check_failed` warning；API 预检直接使用当前请求的数据库会话，异常按 500 处理。这与“数据库不可用时业务本身也无法运行”的现实一致。

## 4. 错误码与响应

错误信封遵循 `docs/api/12-errors-enums-schemas.md`：

```json
{
  "error": {
    "code": "rate_limited",
    "message": "Too many requests for this session; retry after 42s",
    "details": {
      "scope": "api_owner",
      "limit": 300,
      "remaining": 0,
      "window_seconds": 60,
      "retry_after_seconds": 42
    }
  },
  "request_id": "req_..."
}
```

| HTTP | code | 触发 | 关键 details / header |
|---|---|---|---|
| 429 | `rate_limited` | HTTP/消息/Webhook/SSE 限流或 SSE 连接数超限 | `scope`∈{`api_owner`,`api_ip`,`messages_owner`,`messages_conversation`,`webhook_endpoint`,`webhook_ip`,`sse_connections`}、`limit`、`window_seconds`、`retry_after_seconds`；响应头 `Retry-After`、`X-RateLimit-Limit/Remaining/Reset` |
| 429 | `token_budget_exceeded` | owner 当日 token 预算耗尽 | `scope=owner_daily_tokens`、`limit`、`used`、`tokens_in`、`tokens_out`、`budget_source`、`day`、`resets_at`、`retry_after_seconds`；响应头 `Retry-After` |
| 429 | `global_token_budget_exceeded` | 全站当日 token 上限耗尽 | `scope=global_daily_tokens`、`limit`、`used`、`tokens_in`、`tokens_out`、`day`、`resets_at`、`retry_after_seconds`；响应头 `Retry-After` |

worker 内部拒绝（Milo/Nova/Pip/命名）不会返回 HTTP，但会把错误码写入 `messages.error`、`tickets.mandate.error` 或 warning 日志，前端沿用现有失败消息/问题卡片展示；若后续需要专属前端文案，可基于这两个错误码区分。

## 5. 配置项一览

见 `.env.example` 与 `deploy/k8s/configmap.yaml` 新增段落（示例值非密钥）。下表限流/预算字段在 `app/core/config.py:Settings` 中由 pydantic-settings 自动映射大写环境变量：

| 环境变量 | 默认 | 含义 |
|---|---|---|
| `RATE_LIMIT_ENABLED` | `true` | 总开关（HTTP/SSE/run 并发） |
| `RATE_LIMIT_TRUST_PROXY_HEADERS` | `true` | 是否信任 `X-Real-IP`/`X-Forwarded-For`；web 不直接暴露时保持 true |
| `RATE_LIMIT_API_REQUESTS` / `RATE_LIMIT_API_IP_REQUESTS` / `RATE_LIMIT_API_WINDOW_SECONDS` | 300 / 600 / 60 | 通用 API 限流 |
| `RATE_LIMIT_MESSAGES_PER_OWNER` / `RATE_LIMIT_MESSAGES_PER_CONVERSATION` / `RATE_LIMIT_MESSAGES_WINDOW_SECONDS` | 30 / 20 / 60 | 发消息限流 |
| `RATE_LIMIT_WEBHOOK_REQUESTS` / `RATE_LIMIT_WEBHOOK_IP_REQUESTS` / `RATE_LIMIT_WEBHOOK_WINDOW_SECONDS` | 60 / 120 / 60 | Webhook 入站限流 |
| `RATE_LIMIT_SSE_CONNECTIONS_PER_OWNER` | 10 | SSE 并发连接上限 |
| `RATE_LIMIT_MAX_ACTIVE_RUNS_PER_OWNER` / `RATE_LIMIT_MAX_ACTIVE_RUNS_GLOBAL` / `RATE_LIMIT_ACTIVE_RUN_RETRY_DELAY_SECONDS` | 2 / 4 / 5 | Agent run 并发准入与重投延迟 |
| `DEMO_DAILY_TOKEN_BUDGET` | 5,000,000（代码默认）；生产 ConfigMap 40,000,000 | owner 默认每日 token 预算（0=不限；policy 非空时覆盖）；生产值按 1.1–1.6M tokens/生成校准为 ≈25 次/天 |
| `DEMO_GLOBAL_DAILY_TOKEN_BUDGET` | 50,000,000（代码默认）；生产 ConfigMap 60,000,000 | 全站每日 token 上限（0=不限） |

调整阈值后需滚动重启 web/worker（Settings 启动时读取并缓存）。KV/ConfigMap 改动通过 `kubectl apply` 后滚动更新生效；不需要迁移。

**不在 `Settings` 的运行参数（由 `os.environ` 直接读取）**：以下变量不会出现在 `Settings` 字段清单中，运维排障需单独核对（`[未验证]` 行为以对应代码为准）：

| 环境变量 | 默认 | 读取位置 | 含义 |
|---|---|---|---|
| `ASSET_MAX_BYTES` | 25 MB（`25 * 1024 * 1024`） | `app/domain/assets.py` | 单文件上传大小上限（字节） |
| `BUILDER_SANDBOX_TIMEOUT_SECONDS` | 160（空/非法/≤0 回退默认） | `app/worker/sandbox.py` | Worker 调沙箱 HTTP 客户端整体超时；沙箱内构建 `limits.timeout_ms` 默认 120s |
| `GITHUB_TOKEN` | 空 | `app/domain/skills.py` | 技能市场 GitHub 抓取 token（提高限流额度） |
| `WATCHDOG_RUN_TIMEOUT_SECONDS` / `WATCHDOG_QUEUE_TIMEOUT_SECONDS` / `WATCHDOG_PROCESSING_TIMEOUT_SECONDS` | 1800 / 900 / 1800 | `app/domain/watchdog.py`（`WATCHDOG_RUN_TIMEOUT_SECONDS` 亦作 `app/worker/attempt.py` 的 run 租约） | Watchdog 运行 / 排队 / 无进展超时（秒） |
| `MILO_REPLY_STALE_SECONDS` | 1800 | `app/domain/inbox.py` | 卡在 processing 的 Milo 流式回复回收阈值（秒） |
| `WORKER_STALLED_JOB_TIMEOUT_SECONDS` / `WORKER_STALLED_JOB_MAX_ATTEMPTS` | 60 / 3 | `app/worker/always_on.py` | Procrastinate 失联 doing job 回收心跳阈值 / 最大重置次数 |
| `ASSET_JOB_STALE_SECONDS` / `ASSET_JOB_MAX_ATTEMPTS` | 900 / 3 | `app/worker/asset_jobs.py` | 资产 job running 租约 / 最大尝试次数 |
| `SSE_POLL_INTERVAL` / `SSE_HEARTBEAT_INTERVAL` | 0.5 / 15.0 | `app/domain/events.py` | SSE 轮询间隔 / 心跳间隔（秒） |
| `SSE_RETENTION_EVENTS` / `SSE_RETENTION_DAYS` | 1000 / 7 | `app/domain/events.py` | 项目事件保留条数 / 天数（重放窗口） |
| `LOG_LEVEL`（回退读取） | `INFO` | `app/core/logging.py` | 日志级别（未传参时的回退） |

另有按 `api_key_ref` 动态读取的 Secret（`SYSTEM_LLM_API_KEY` 等，见 `app/domain/providers.py`、`app/domain/eval.py`、`app/services/provider_probe.py`）与 `DATABASE_URL`（`app/main.py` 启动 seed 判空）。

## 6. 失败模式与已知局限

| 风险 / 场景 | 当前行为 | 缓解 / 后续 |
|---|---|---|
| web 重启或多副本 | 进程内窗口/信号量清零或按副本独立计数；`N` 个副本时实际阈值可到 `N×` | 当前 web/worker 各 1 副本；扩容前必须切共享存储（§7） |
| 伪造/轮换 owner Cookie | 默认模式下 `bootstrap` 每次新无痕窗口可拿到新 owner，绕过 owner 桶与 owner 预算 | IP 桶（真实客户端 IP）与全站 token 预算兜底；演示环境可进一步限制 bootstrap 频率（已有 IP 桶覆盖） |
| `DEMO_SHARED_OWNER=true`（ADR-0017 演示共享身份） | 所有访客拿到同一共享 Cookie / 同一 `owner_token_hash`：owner 桶、SSE 并发桶与 owner 每日 token 预算被全体访客共享（不是按人配额） | 保留 IP 桶区分来源、全站每日预算兜底；演示结束关闭开关或恢复备份；详见 [identity-and-isolation.md](identity-and-isolation.md) §3.4 |
| 直接访问 web Pod 伪造 `X-Real-IP` | `RATE_LIMIT_TRUST_PROXY_HEADERS=true` 时会信任该请求头 | web 仅通过 ingress 暴露（Service ClusterIP + Ingress）；不要把 web 端口直接暴露公网；如必须直连设 `RATE_LIMIT_TRUST_PROXY_HEADERS=false` |
| 在途 run 超预算 | 检查通过后并发/长时间运行可能继续消耗，直到完成后记账 | 下次调用/下次 run 被拒绝；已知超发窗口；后续可加单 run token 上限或预留 |
| 数据库故障 | worker 预算检查 fail-open（记 warning）；API 请求本身依赖 DB，通常直接 500 | 监控 `token_budget_check_failed` 日志与数据库可用性告警 |
| 并发准入延迟重投失败（队列不可用） | 记录 `failed to defer run_ticket_attempt retry`，ticket 保持 queued；watchdog 队列超时 900s 后标记 blocked | 监控 `run_admission_deferred` 与 watchdog blocked；恢复后重试 ticket |
| 内存增长 | 滑动窗口按“窗口内活跃 key”占用内存；每 512 次检查清理过期 key | 高唯一 IP 攻击时内存会升到唯一 key 数 × limit；公网部署建议在 ingress 层加 IP 限流并监控进程内存 |
| UTC 午夜边界 | 预算按 UTC 日切换；`Retry-After` 指向下一个 UTC 零点 | 与文档/前端时间一致；跨午夜运行记在完成日 |
| 阈值太低误伤 demo | 默认值按现有测试与 demo 体量取宽（300 req/min、5M tokens/day owner）；测试用 env 覆盖小值验证 | 上线后通过 §4 日志与 observability 指标观察命中率再调参 |

## 7. 多副本演进路径（设计，未实现）

当 `replicas > 1`（web 或 worker）时，进程内状态不再准确，需要共享存储：

1. **HTTP/消息/Webhook 滑动窗口**：用 Redis ZSET + Lua 脚本原子实现（`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `EXPIRE`），key 带 TTL；或 PostgreSQL 表 `rate_limit_hits(key, ts)` + 定期清理/分区。返回同样的 `RateLimitDecision`。`app/core/ratelimit.py` 的接口已经抽象为 `check_*` 返回 decision，可替换实现而不改中间件。
2. **SSE 并发连接数**：Redis `INCR key`（带 TTL 心跳续期）在连接建立时 +1、关闭时 -1；进程崩溃靠 TTL 自动回收。当前进程内计数在重启/断连时释放。
3. **Agent run 并发准入**：Redis 信号量（`SET run:owner:<hash> <token> NX PX ...` + Lua）或 PostgreSQL 侧表 `active_runs(owner_token_hash, ticket_id, lease_expires_at)` + `pg_advisory_xact_lock`（`app/domain/locks.py:lock_run_admission` 已预留 namespace 4 的锁键），在 `start_attempt` 同一事务内占用/释放；进程崩溃用租约过期回收。
4. **Token 预算**：`token_usage_daily` 已经位于 PostgreSQL，多副本原子 upsert 无需改动；只需确认迁移在扩容前完成。
5. **入口层**：可在 ingress-nginx 加 `limit_req_zone` 作为外部兜底（按客户端 IP），与进程内/Redis 配额叠加。

## 8. 测试覆盖

见 `tests/test_platform_limits.py`：

- HTTP 通用限流：低阈值下第 N+1 个请求 429、`Retry-After`、`X-RateLimit-*`、错误信封与 `request_id`；
- 发消息限流：per-conversation 与 per-owner 分别触发；
- Webhook 入站限流：第 2 次请求 429；
- SSE 并发槽：并发上限与释放后可再次获得；
- Agent run 并发准入：超限返回 `deferred:runs_owner` / `deferred:runs_global` 并延迟重投；
- Token 预算：owner 耗尽拒绝、全局耗尽拒绝、policy 覆盖 env、UTC 跨日重置、API 预检 429、Milo worker 拒绝、`DbLlmCallRecorder` 记账、并发记账原子性；
- 正常路径：低用量下检查通过、请求正常。

验证命令：`uv run ruff check .`、`uv run pytest -q`（新测试文件 + 既有全量）。

## 9. 资源配额与构建限制（CAP-10a, #186）

配置在 `app/core/config.py:Settings`（大写 env 同名，`0` 关闭单项检查；默认面向单节点演示；`.env.example` 与 `deploy/k8s/configmap.yaml` 保留同名配置项）。使用量直接从 `assets` / `artifacts` / `versions.files` / `builds.log` 计算（`app/domain/quotas.py:storage_usage`），不新增计数表/迁移；owner 维度查询一律带 `owner_token_hash` 过滤，owner 隔离。

**锁方案（2027-01-02 修订；PR #200 Round 3 补充 publish 行锁顺序）**：CAP-10a 配额写路径以及和它们共享项目/会话/owner 锁的写路径遵守以下获取顺序（不再声称所有既有写路径都只用 advisory；未取 owner advisory 的路径见下）：

1. 幂等 advisory（如适用，namespace `2`）；
2. 会话 advisory（如适用，namespace `1`）；
3. 项目 advisory（`lock_project_quota` / `lock_project`，namespace `3`）；
4. owner 配额 advisory（`lock_owner_quota` → `locks.py:lock_quota_owner`，namespace `0`；advisory，不是 `owners` 行锁）；
5. 行锁与子表写入：需要等待 owner advisory 的事务，不得在取得它之前持有任何行锁、`owners` 行锁或写入 owner 外键子表（`idempotency_keys`/`projects`/`tickets` 等的 FK 检查会对父行取 `KEY SHARE`）。这些路径的行锁顺序统一为 `conversations` 行 → `versions` 行 → `projects` 行。

- **`owners` 行锁规则**：`lock_owner`（`ensure_owner`、`ensure_owner_workspace`）先取 owner advisory 再 `owners FOR UPDATE`；`create_project` 与 `set_default_project` **不锁 `owners` 行**，只用 owner advisory 串行（项目计数/编号/默认切换）。这样带新 `Idempotency-Key` 的 restore/手动编辑在持有 owner advisory 后插入 `idempotency_keys`（FK→`owners` 需 `KEY SHARE`）时不会与等待 owner advisory 的写事务成环。
- `projects` 行 `FOR UPDATE` 仍由 `publish_project`、`canvas.ensure_version_nodes`/`ensure_card_node` 与命名/版本写入使用，但都在所需 advisory 之后取得；`publish_project` 还须先锁目标 `versions` 行（见下）。不取 owner advisory 的既有路径（`unpublish_project`、画布单项目写、资产取消/重试/归档等）只取自身行锁/项目 advisory，不会在行锁后等待 owner advisory，因此不形成 owner 环。
- 各写路径遵循方式：
  - `publish_project`：项目 advisory → owner advisory →（项目 advisory 内 `session.refresh(project)` 读取最新 head）→ 目标 `versions` 行 `FOR UPDATE`（显式 `version_id` 直接按 `id + project_id` 锁；缺省按当前 `project.head_version_id` / 最新 verified 选定后锁）→ `projects` 行 `FOR UPDATE`（刷新并重校验目标版本）→ 用刷新后的 project 判断是否已发布并计数（避免重复计数）→ 写入/事件。行锁顺序为 `versions` 行 → `projects` 行：preview-link 写路径先锁 `versions` 行，随后写 `project_events`（FK 对 `projects` 行取 KEY SHARE）；publish 若先持 `projects FOR UPDATE` 再刷新预览 `versions` 行会与该路径成环，因此 `publish_project` 必须在 `projects FOR UPDATE` 之前锁目标版本行。
  - `enable_preview_link` / `disable_preview_link`（`POST/DELETE .../preview-link`）：先 `_lock_version`（目标 `versions` 行 `FOR UPDATE`），更新后写 `preview.updated`/`version.updated`（`project_events` FK 对 `projects` 行取 KEY SHARE）；不取 advisory、不锁 `projects` 行。与 `publish_project` 共用 `versions` 行 → `projects` 行（含 FK）顺序。
  - `run_retention_gc`（每项目）：项目 advisory → 版本行（软删 UPDATE / 回收站候选 `FOR UPDATE`）→ `projects` 行 `FOR UPDATE`（版本阶段结束、删除任何 `CanvasItem` 或写事件之前）→ `canvas_items` 删除（版本/预览/资产节点；递增 `canvas_revision` 并写 `canvas.updated`）→ 资产行/事件；不取 owner advisory。行锁顺序为 `versions` 行 → `projects` 行 → `canvas_items` 行，与画布写路径（`projects FOR UPDATE → canvas_items`）一致。回收站版本物理清理发现其 `version_id` 命中 `runtime_instances`（状态 `running/waking/stopping`）时，项目事务提交后调用 `stop_runtime_for_project`：独立短事务 `lock_project → lock_quota_owner → runtime_instances 行 FOR UPDATE` 置 `stopping`，`adapter.stop` 在锁外调用，再短事务 finalize；不持长事务。
  - `cleanup_project`：项目 advisory → owner advisory → `conversations` 行（delete 模式）→ `versions` 行（delete 模式全量 `FOR UPDATE`；archive 模式仅撤销预览的 UPDATE）→ `projects` 行 `FOR UPDATE` → `canvas_items` 删除（revision + `canvas.updated`）→ `assets` 行/事件；`preview.updated`/`publish.updated`/`asset.updated`/`project.updated` 全部在取得 `projects` 行锁之后写入。画布写路径先锁 `projects` 行再锁 `canvas_items`，因此清理/GC 不得先删/锁画布行。`cleanup_project` 在进入自身事务前先调用 `stop_runtime_for_project` 停止 L3/L4 runtime（独立短事务同样的 `lock_project → lock_quota_owner → runtime 行锁`，`adapter.stop` 锁外）；调用方 session 不得带未提交写或行锁。
  - 运行时生命周期（CAP-10c）：`ensure_runtime_ready`/`execute_runtime_request`/`run_runtime_watchdog`/`stop_runtime_for_project` 的状态读取与迁移都在独立短事务内，adapter `wake/status/stop/invoke` 全部在事务、advisory 与行锁之外；不锁 `projects`/`owners` 行、不持其它行锁跨 adapter 调用，不引入与 `conversations → versions → projects → canvas_items` 成环的新路径（详见 §11）。
  - `restore_version` 与手动编辑端点（`find_replayed_response → restore_version/create_manual_edit_version → save_idempotent_response`）：幂等 advisory → 会话 advisory → 项目 advisory → owner advisory → 行锁/写入；`save_idempotent_response` 的 `idempotency_keys` FK 写入在 owner advisory 持有后进行。
  - `restore_version`：会话 advisory → 项目 advisory → owner advisory → `conversations` 行 → 源 `versions` 行 → 写入 + `ensure_version_nodes`（`projects` 行 `FOR UPDATE`）。
  - `create_manual_edit_version`：项目 advisory → owner advisory → 源版本行 `FOR UPDATE` → 新版本/事件写入（端点入口幂等 advisory 最先）。
  - `build_version` Phase 1 构建预检：项目 advisory → owner advisory → 每日/活跃/排队/存储预检 → 创建 Build / 标记 running（预检拒绝时写 `builds.status=failed`、`started_at=NULL`，不调用沙箱）。
  - `evaluate_manual_edit_version` 最终事务与 `finalize_manual_edit_*`：会话 advisory → 项目 advisory → owner advisory → `conversations` 行 → `versions` 行 → 写入/事件/`ensure_version_nodes`（`projects` 行）。`auto_name_project` Phase 3 采用同一会话/项目 advisory 与行序（`conversations` 行 → `projects` 行，无 owner advisory）。
  - Attempt 写路径：`_lock_scope`（用于 `_run_ticket_attempt`、`_apply_nova_result`、`_run_generation_pipeline`、`_drain_followups_and_finalize` 以及 `retry_target` 的 ticket 分支）在任何 ticket/assignment/message 行锁或 `project_events` 写入之前取会话 advisory → 项目 advisory → owner advisory；`resume_requirement` 在存在 pre_ticket 时同样先取会话 advisory → 项目 advisory → owner advisory 再锁 request/assignment 行。`ensure_draft_version` 在同一事务内重入项目/owner advisory 后创建 Version/事件（复用分支也受调用方 `_lock_scope` 保护）。
  - 资产上传/AIGC 生成：`create_uploaded_asset` / `create_generation` 入口先取项目 advisory（即使存储配额为 0），`check_storage_quota` 再按项目 → owner advisory 复查（同事务 advisory 可重入），之后插入资产/任务/事件；`ensure_asset_quota` 在项目 advisory 内计数+插入。
  - 资产任务完成（AIGC/`upload_process`）：Phase 1 先取项目 advisory，再锁 `asset_jobs`/`assets` 行并写事件；Phase 3 先取项目 advisory → owner advisory，再锁行，随后按 `new_bytes − old_bytes` 复查存储配额。
  - 资产引用/消息附件路径：`use_asset_in_version` 入口先取项目 advisory，再插 `version_assets`（FK 对 `assets` 取 KEY SHARE）并写事件；`enqueue_message` / `update_message` 按会话 advisory → 项目 advisory 后，再锁消息/替换 `message_attachments`（FK 对 `assets` 取 KEY SHARE）并写事件。这样与 `_gc_assets`/`cleanup_project` 的项目 advisory 串行，不会被其 `projects` 行锁与 `assets` 删除夹成死锁。
  - Home 消息与主会话（`POST /api/home/messages` → `_resolve_home_target`/`ensure_main_conversation` → `enqueue_message`）：已有「主聊天」或项目最早会话时 `ensure_main_conversation` 只做只读查询、不取任何 advisory，随后 `enqueue_message` 按幂等 → 会话 → 项目加锁；只有真正创建主会话的分支才在幂等 advisory 之后取项目 advisory（新会话 id 尚无并发者）。创建竞态下等待项目 advisory 后发现已有会话时：只读事务（`pg_current_xact_id_if_assigned()` 为 NULL；advisory 不分配 xid）立即 `rollback` 释放项目 advisory 后重新读取会话；带未提交写入的调用方抛出 `MainConversationRace`，由 home 端点 `rollback` 后重试（最多 3 次）。因此绝不在持有项目 advisory 时返回已有会话；带 `conversation_id` 的 home 请求不调用主会话确保，直接按幂等 → 会话 → 项目入队。新建项目路径中项目尚未提交、对其它事务不可见，主会话在同一事务内创建（新项目 id 无并发锁争用）。
  - 资产重试/取消/删除：`retry_job`/`retry_asset`/`cancel_job`/`cancel_active_asset_jobs`/`delete_asset` 先取项目 advisory，再重读/锁资产或任务行、改状态、删画布节点并写事件；不取 owner advisory。
  - `create_project` / `set_default_project`：owner advisory 后计数/插入项目，不锁 `owners` 行；`set_default_project` 在同一 owner advisory 内用 `SELECT ... WHERE owner_token_hash=... AND (is_default OR id=target) ORDER BY projects.id ASC FOR UPDATE` 一次锁定旧默认与目标两行（确定性 id 升序），先 `flush` 旧默认 `is_default=false`，再置目标 `true`（满足部分唯一索引 `uq_projects_owner_default`）。
- 并发回归（真实 PostgreSQL）：
  - `tests/test_cap10a_quotas.py`：
    - upload vs publish/restore（`test_concurrent_upload_and_project_locked_write_no_deadlock`）
    - `set_default_project` vs upload（`test_set_default_project_vs_upload_no_deadlock`）
    - 资产任务完成 vs cancel（`test_asset_worker_completion_vs_cancel_no_deadlock`）
    - 手动编辑 vs manual finalize（`test_manual_edit_vs_manual_finalize_no_deadlock`）
    - 零存储配额下并发上传资产计数（`test_zero_storage_quota_serializes_asset_count`）
    - 真实 `evaluate_manual_edit_version`（verified/failed 两分支）vs `auto_name_project`（`test_evaluate_manual_edit_vs_auto_name_no_deadlock`）
    - `set_default_project` vs `publish_project` vs `restore_version` 三路交叉（`test_set_default_publish_restore_three_way_no_deadlock`）
    - 新 `Idempotency-Key` 的 restore/手动编辑（真实 endpoint：`find_replayed_response → restore/create_manual_edit_version → save_idempotent_response`）vs `set_default_project` / `create_project`（`test_idempotent_version_write_vs_owner_write_no_deadlock`，4 组）
    - 真实 `_drain_followups_and_finalize` vs `publish_project`（`test_followup_drain_vs_publish_no_deadlock`）
    - 红→绿：旧 head `60b8508` 复制 Round 2 测试文件 3 failed（两个 evaluate vs naming 分支 + 三路 set_default/publish/restore）；旧 head `7820533` 复制本轮测试文件 5 failed（4 组 idempotent write vs owner write + follow-up vs publish，均为 `DeadlockDetected`）；当前实现 19 passed。
  - `tests/test_cap10b_retention_gc.py`：
    - `publish_project` vs `enable_preview_link(rotate=True)`（`test_publish_vs_preview_link_enable_rotate_no_deadlock`）
    - `publish_project` vs `disable_preview_link`（`test_publish_vs_preview_link_disable_no_deadlock`）
    - 红→绿：旧 head `f3cc94f7` 复制 Round 3 测试文件 2 failed（均为 PostgreSQL `DeadlockDetected`）；当前实现 2 passed。
    - 替代 PR（#201 Round 1 修复）新增：`run_retention_gc` vs `set_default_project`（`test_gc_vs_set_default_project_no_deadlock`，default=较大 id、target=较小 id）；`run_retention_gc` vs `use_asset_in_version`（`test_gc_vs_use_asset_in_version_no_deadlock`）；`run_retention_gc` / `cleanup_project(mode="delete")` vs `update_message` 附件替换（`test_gc_and_cleanup_vs_update_message_attachment_no_deadlock[gc|cleanup]`）。旧 head `22275da3` 4 组合均为行为级失败（`projects`/`assets` 上 `DeadlockDetected` 或 GC `failed=1`）；当前实现全部通过。

| 配置项（env） | 默认 | 作用域 | 执行点 / 超限行为 |
|---|---|---|---|
| `QUOTA_OWNER_STORAGE_BYTES` | 512 MiB（500MB–1GB 区间） | owner | 资产上传/生成、资产任务完成（按新 bytes − 旧 bytes）、手动编辑（完整复制文件）、版本恢复（完整文件 + artifact）、Nova 草稿 baseline（完整复制文件）、构建预检（预留 dist）；413 `storage_quota_exceeded`（`scope=owner`，`phase`、`limit_bytes`、`used_bytes`、`requested_bytes`、`retry_hint`） |
| `QUOTA_APP_STORAGE_BYTES` | 50 MiB | 应用（项目，含历史版本） | 同上；413 `storage_quota_exceeded`（`scope=app`） |
| `QUOTA_MAX_PROJECTS_PER_OWNER` | 20（含默认项目） | owner | `POST /api/projects`、Milo `create_project`；429 `count_quota_exceeded`（`scope=projects`） |
| `QUOTA_MAX_PUBLISHED_APPS_PER_OWNER` | 10 | owner | `POST /api/projects/{pid}/publish`（首次上线）；429 `count_quota_exceeded`（`scope=apps`）；已发布应用更新版本不重复计数 |
| `QUOTA_MAX_VERSIONS_PER_PROJECT` | 50 | 项目 | 手动编辑、版本恢复、Nova 新草稿；429 `count_quota_exceeded`（`scope=versions`） |
| `QUOTA_MAX_ASSETS_PER_PROJECT` | 100（未归档） | 项目 | 资产上传/AIGC 生成；429 `count_quota_exceeded`（`scope=assets`）；计数与插入在项目 advisory 锁内串行（存储配额为 0 时同样生效） |
| 单文件 25 MiB / 源码 2 MiB（`max_source_file_bytes`） | 现有上限 | 文件 | 上传沿用 `file_too_large`（413）；构建前预检超限写入 `builds.error` 的 `source_limits_exceeded`（`scope=build_preflight`、`phase=source`，含 `field`、`limit`、`actual`；仅 worker 构建拒因，不是 API HTTP 413） |
| `QUOTA_DAILY_BUILDS_PER_OWNER` | 20 次/UTC 日 | owner | 手动编辑 API 预检 429 + `Retry-After`；worker `build_version` 返回 `build_quota_exceeded`（`scope=daily_builds`，`retryable=true`）；未进入沙箱的拒绝（含配额/源码/存储/资产预检）不计入当日次数 |
| `QUOTA_MAX_ACTIVE_BUILDS_PER_OWNER` | 2 | owner | `build_version` 在项目 advisory → owner advisory 保护下检查 `running` 且未超 `QUOTA_BUILD_STALE_SECONDS`（默认 300s）的构建数；超限 `build_quota_exceeded`（`scope=active_builds`，`retryable=true`，`retry_after_seconds=5`） |
| `QUOTA_MAX_QUEUED_BUILDS_PER_OWNER` | 20 | owner | 统计 owner 的 `versions.status='draft'` 草稿数；手动编辑 API 按“将新增一个草稿”判定（`used+1 > limit`，与 worker 看到新草稿后的计数一致），API 429 + `Retry-After`，worker 返回 `build_quota_exceeded`（`scope=queue_full`，`retryable=true`） |
| `QUOTA_BUILD_TIMEOUT_MS` | 120000 | 构建 | 传入沙箱 `limits.timeout_ms` 的封顶值（`min(profile, quota)`）；沙箱内构建超时返回 `timeout`（含 `stage`/`timeout_ms`/`retryable=true`），worker HTTP 超时与 `normalize_error` 仅保证 `details.retryable=true` |
| 构建日志 | 20,000 字符（DB 保留，`BUILD_LOG_LIMIT`） | 构建 | 沙箱侧先截断到 256KB，worker 脱敏后再截断到 20,000 字符；日志字节计入存储配额 |

**构建前预检（`app/worker/version_pipeline.py:build_version`）**：在 `mark_build_running` 与调用 builder-sandbox 之前依次检查：owner 每日构建次数 → owner 活跃构建 → 排队草稿 → 源码预检（文件数 ≤ profile `max_files`、单文件/总大小 ≤ `max_source_file_bytes`/`max_source_bytes`，`source_limits_exceeded`）→ owner/app 存储（按 profile `max_dist_bytes` 预留产物空间，扣除该版本已有 artifact）→ 资产载荷加载（`asset_not_found` / `limits_exceeded` / `asset_mime_not_bakeable` / `asset_checksum_mismatch` 也在 `mark_build_running` 前拒绝）。任一失败直接写入 `builds.status=failed` + 结构化 `error`（`started_at=NULL`，不消耗每日构建额度），不调用沙箱；拒绝后的草稿可重试（不会复用被拒绝的 Build，包括资产错误码）。大应用因此在调用沙箱/写盘前被拒绝。构建完成后的实际产物字节在 Phase 3 写入前按项目 advisory → owner advisory 串行化并以 `新产物字节 − 现有 artifact 字节` 复查 `check_storage_quota(phase="build_artifact")`；Nova 运行覆盖 `version.files` 仍为先写后查（见已知局限）。

**错误与日志**：

- 413 `storage_quota_exceeded`（`scope ∈ {owner, app}` + `phase`）：中文可操作提示（`message` 与 `details.retry_hint`）；HTTP 响应走标准错误信封。提示只列当前可执行操作：删除无引用资产（物理删除释放存储/数量）、下线不用的应用（unpublish）、联系管理员调高对应 `QUOTA_*`；不提示归档减存储、删版本或删项目。
- `source_limits_exceeded`（`scope=build_preflight` + `phase=source` + `field/limit/actual`，单文件带 `path`，`retryable=false`）：**仅作为 worker 构建前预检拒因写入 `builds.error`**（不调用沙箱、不消耗每日额度），不是 API HTTP 413 响应、不出现在 HTTP 错误信封；中文可操作 `message`。`failure_is_retryable` 将它列为不可原样重试码，工单失败卡片不显示「重试」。
- 429 `count_quota_exceeded`（`scope ∈ {projects, apps, versions, assets}`，`limit`、`used`、`retry_hint`）。
- 429 `build_quota_exceeded`（`scope ∈ {daily_builds, active_builds, queue_full}`，`retryable`、`retry_after_seconds`；API 预检带 `Retry-After` 头；**每次拒绝只写一条 `quota_rejected` 日志**）。
- 资产任务（AIGC 生成与 `upload_process` 后处理）完成时按 `new_bytes − old_bytes` 复查存储配额；超限时任务与资产置 `failed`，`asset_jobs.error` 记录 `{code:"storage_quota_exceeded", message, details}`，不把资产置为 `ready`，并清理本次新写入的文件（上传原文件保留以便释放额度后重试）。资产上传/生成请求仍为 413 同步拒绝。
- 每次拒绝写结构化 warning 日志：`action=quota_rejected`、`error_code`、`quota_scope`、`limit`、`used`、`project_id`（不记录 owner Cookie 或文件内容）；`source_limits_exceeded` 日志的 `used` 取 `details.actual`，`project_id` 为所属项目。用量指标口径：`assets.bytes` + `artifacts.total_bytes` + `versions.files` UTF-8 字节数 + `builds.log` 字节数；次数按 `builds.started_at`（UTC 日）与 `status='running'` 统计；构建时长写入 `builds.duration_ms`，任务完成日志 `build_version_completed` 附带 `duration_ms` 与 `error_code`（手动编辑路径同时带 `mode=manual_edit` 与 build 的耗时/错误码）。排障可直接查 `project_events`/`builds.error` 与上述日志。

**并发与原子性**：配额与构建预检使用同一 advisory 锁方案（`lock_project_quota`/`lock_owner_quota` → `lock_project`/`lock_quota_owner`，不锁 `projects`/`owners` 父行）；`build_version` 在 Phase 1 事务内按项目 advisory → owner advisory 完成配额/预检 → 创建 Build → 标记 running，避免并发 worker 同时挤过活跃/每日上限，也不会与 upload/publish/restore/finalize 的 FK 子行锁成环。Phase 3 在任何行锁/flush 前同样按项目 advisory → owner advisory 串行化，按 `新产物字节 − 现有 artifact 字节` 调用 `check_storage_quota(phase="build_artifact")`；超限时 `builds.status=failed`（`storage_quota_exceeded`）且不写 artifact。因此两个并发构建即使同时在 Phase 1 通过保守预留，最终实际 artifact 字节也不会越过应用/owner 存储上限（一个通过、另一个被拒）。API 侧每日构建预检是快速失败路径，最终额度由 worker 事务内检查保证。多副本部署时这些检查仍走 PostgreSQL（天然跨进程安全）；进程内 `RATE_LIMIT_*` 的多副本限制见 §7（#118 非目标）。

**已知局限**：

- 存储用量按数据库记录计算（不扫描磁盘），资产缩略图/临时文件未计入；超限时不会同步清理旧版本/资产（周期 GC 见 §10，删除/清空后 `storage_usage` 自动下降）；手动编辑/草稿/恢复均按完整复制后的版本字节计费，大文件会重复计入历史版本。
- **Nova 源文件覆盖先写后查**：Nova 运行后 `version_row.files = files`（`app/worker/version_pipeline.py`）不先调用 `check_storage_quota`，随后 `build_version` 预检会对包含新源文件的用量复查；若该次预检在更早的每日/活跃/队列限制处失败，超大草稿文件可能暂留库中（不生成 artifact、不再进入沙箱）。构建产物在 Phase 1 按 profile `max_dist_bytes` 保守预留，并在 Phase 3 写入前按项目 advisory → owner advisory 串行化、以 `新产物字节 − 现有 artifact 字节` 精确复查 `check_storage_quota(phase="build_artifact")`；`validate_dist` 上限与 `max_dist_bytes` 预留同时生效。
- 队列深度用 `versions.status='draft'` 近似（含等待 HITL 的草稿），不是 Procrastinate 队列长度；接受该近似（不新增队列表/迁移），等待 HITL 的草稿也占用排队额度；排队中的任务不会自动重排，超限草稿由调用方重试。
- 配额超限时不会同步清理旧版本/资产（周期 GC 见 §10），`retry_hint` 提示可执行操作（删除无引用资产、unpublish、联系管理员调高配置）。
- 没有 `/metrics` 导出；`quota_rejected` 日志与数据库用量查询是当前观测口径。

**测试覆盖**：`tests/test_cap10a_quotas.py`（存储/项目/资产/版本/已发布应用数量配额、owner 隔离、手动编辑/恢复/Nova 草稿完整复制计费、AIGC 与上传后处理完成复查、并发上传与发布/恢复无死锁、`set_default_project` vs upload、worker 完成 vs cancel、手动编辑 vs manual finalize、零存储配额并发上传计数、evaluate_manual_edit_version vs auto_name_project、set_default/publish/restore 三路并发、新 `Idempotency-Key` restore/手动编辑 vs set_default/create_project、follow-up drain vs publish、中文提示可执行性）、`tests/test_cap10a_build_lifecycle.py`（每日构建/活跃构建/队列上限与 `retry_after_seconds`、API 429 + `Retry-After`、`quota_rejected` 日志与用量字段、owner 隔离、构建前单文件/文件数/总大小/存储预检不调用沙箱、并发构建 Phase 3 存储预留串行化与 `build_artifact` 拒绝不写 artifact、超大 dist 拒绝、worker 超时错误 `retryable` 与 `duration_ms` 持久化/日志、超时封顶与日志截断到 20,000 字符）、`builder_sandbox/scripts/run-tests.mjs`（success/failure 后临时目录即时清理、timeout 强杀、并发 503 与超时、客户端断开清理、最终无残留目录）。

## 10. 保留与垃圾回收（CAP-10b, #187）

实现：`app/domain/retention.py`（`run_retention_gc`、`cleanup_project`、`restore_deleted_version`、`set_version_pinned`）；周期任务 `app/worker/always_on.py:retention_gc`（Procrastinate `@app.periodic(cron="17 * * * *", periodic_id="retention_gc")`）；迁移 `alembic/versions/0009_retention_gc.py` 为 `versions` 新增 `pinned`、`deleted_at`、`preview_expires_at`（含 downgrade）。

**配置（`app/core/config.py:Settings`，大写 env 同名；`.env.example` 与 `deploy/k8s/configmap.yaml` 已补齐）**：

| 环境变量 | 默认 | 作用域 / 语义 |
|---|---|---|
| `RETENTION_VERSION_KEEP_COUNT` | 20 | 每个项目保留最近 N 个 `verified` 版本（按 `number DESC`；超出集合的软删；`0` 关闭数量保留） |
| `RETENTION_TRASH_DAYS` | 7 | 回收站保留天数，到期物理删除版本行并级联 `artifacts`/`builds`/`version_assets`（`0` = 下次 GC 即清理） |
| `RETENTION_DRAFT_TTL_DAYS` | 7 | `draft`/`failed` 版本超过该天数软删；跳过有 `pending/running` build 或活跃 Ticket 的版本（`0` 关闭） |
| `RETENTION_ASSET_TTL_DAYS` | 7 | 资产 `created_at` 超过该天数后进入 GC：无引用删除，published/pinned 引用只归档（`0` 关闭资产 GC） |
| `RETENTION_BUILD_LOG_TTL_DAYS` | 30 | `builds.log` 到期置 NULL 释放存储；`builds` 行与 `error` 保留（`0` 关闭） |
| `RETENTION_PREVIEW_TTL_DAYS` | 7 | 预览链接 TTL（`0` = 永不过期） |
| `RETENTION_ORPHAN_FILE_TTL_DAYS` | 7 | `DATA_DIR/assets` 中无引用且 mtime 超过该天数的文件删除（`0` 关闭扫描） |
| `RETENTION_TEMP_TTL_DAYS` | 1 | `DATA_DIR/drafts` 中非 live 版本目录超过该天数删除（`0` 关闭扫描） |
| `RETENTION_BATCH_LIMIT` | 500 | 单项目每阶段单次 GC 处理上限；剩余下周期继续 |

**版本保留与回收站**：

- 保护集合：`projects.published_version_id`（当前已发布）、`projects.head_version_id`、所有 `conversations.current_version_id`、`versions.pinned=true`。它们永不因数量清理/回收站到期被物理删除。
- 软删：超出最近 N 个 `verified`（`deleted_at IS NULL` 集合排序）且不在保护集合的版本，或超过 `RETENTION_DRAFT_TTL_DAYS` 的 `draft`/`failed` 版本，置 `deleted_at=now`、`preview_enabled=false`、`preview_expires_at=NULL`（保留 `preview_slug` 供恢复后重新启用），并删除 `DATA_DIR/drafts/<version_id>` 临时目录。软删版本从版本列表/树/详情/文件/差异（默认 parent 已软删时按无 parent 空基线）/发布/恢复/画布派生边/画布节点快照/资产 `referenced_by_versions`/恢复来源 `restored_from`/概览/命名/评测目标等读取路径排除；软删阶段数据仍在，不减少 `storage_usage`。软删版本对应的 `version`/`preview` 画布节点在取得 `projects` 行锁后移除，`canvas_revision` +1 并写 `canvas.updated`（`changed.reason="version_deleted"`）；`canvas_snapshot` 也过滤指向已软删/不存在版本的节点作防御。
- 物理清理：`deleted_at <= now - RETENTION_TRASH_DAYS` 且不在保护集合、非 pinned 的版本（SQL 先按 `pinned=false` 且 `id NOT IN (protected)` 过滤再 `LIMIT RETENTION_BATCH_LIMIT`，受保护回收站行不占批；候选版本行先 `FOR UPDATE`，再锁 `projects` 行）→ 删除关联 `version`/`preview` 画布节点（`canvas_revision` +1、`canvas.updated` reason `version_purged`），删除版本行（PostgreSQL 级联 `builds`、`artifacts`、`version_assets`），删除草稿临时目录。释放源文件 + artifacts + builds/log 存储；`storage_usage` 自动下降。
- 服务层恢复/置顶：`restore_deleted_version(session, project=..., version_id=...)` 清空 `deleted_at`（回收站到期前有效，幂等）；恢复软删版本前调用 `ensure_version_quota`，恢复后活跃版本数会超过 `QUOTA_MAX_VERSIONS_PER_PROJECT` 时返回 429 `count_quota_exceeded` 并保持软删；已恢复版本再次调用幂等返回不重复校验配额。恢复 `verified` 版本时（版本行 `FOR UPDATE` → `projects` 行 `FOR UPDATE`）调用 `ensure_version_nodes(..., reason="version_restored", update_preview=...)` 重建缺失的 `version` 画布节点；`preview` 节点仅在不存在、或恢复版本即项目 `head`（或 `head_version_id` 为空）时创建/改指，恢复旧的已关闭预览版本不会把唯一 `preview` 节点从当前 head 抢走；有节点变化时递增 `canvas_revision` 并只发一次 `canvas.updated`（reason `version_restored`），无变化不 bump；`draft`/`failed` 版本不自动投影节点。`set_version_pinned(session, project=..., version=..., pinned=True)` 置顶保护；对已软删版本（`deleted_at IS NOT NULL`）返回 404 `version_not_found`，须先恢复再置顶。两者目前仅服务层函数，无 API/UI。
- 幂等：重复执行同一时间点 GC 的可清理项计数为 0、`bytes_freed=0`、无报错（`assets_protected`/`assets_skipped` 为当前过期资产快照计数）；每阶段失败记录后继续其它资源，下次 GC 重试。

**资产 GC**：

- 引用判定：`version_assets`（包含回收站中的版本，避免破坏 FK/恢复）、`message_attachments`、`project_id` 内 `canvas_items(item_type='asset')`。任一存在即视为被引用。
- `created_at` 超过 `RETENTION_ASSET_TTL_DAYS` 的资产：
  - 无引用且无 `queued/running` `asset_jobs` → 项目 advisory 内先取 `projects` 行 `FOR UPDATE`，删除关联 asset 画布节点（`canvas_revision` +1、`canvas.updated` reason `asset_deleted`），写 `asset.updated`（`deleted=true`）事件并删 `assets` 行；事务提交后在 `after_commit` 回调调用 `AssetStore.delete_asset` 删除 `DATA_DIR/assets/<project>/<asset>` 目录；释放存储（`assets.bytes`）。
  - 被 `published_version_id` 或 `pinned=true` 版本引用 → **永不物理删除**；首次到期置 `status='archived'`、`archived_at=now`、写 `asset.updated`；之后 GC 保持 archived 并计入 `assets_protected`。
  - 被其它版本（草稿/回收站）、消息附件或画布节点引用 → 跳过并计入 `assets_protected`。
  - 有 `queued/running` `asset_jobs` → 跳过并计入 `assets_skipped`。
- 批处理与防饥饿：候选按 SQL 分类后再应用 `RETENTION_BATCH_LIMIT`——先取「可删候选」（超 TTL、无引用、无 `queued/running` job），再在剩余额度内取「可归档候选」（超 TTL、published/pinned 引用、未 archived、无活跃 job）；受保护或已归档行不占批，避免 500 条旧保护/已归档资产饿死后面的可删资产。`assets_skipped`/`assets_protected` 为当前过期资产的分类计数，实际删除/归档数分别为 `assets_deleted`/`assets_archived`。
- 文件删除时机：`_gc_assets` 与 `cleanup_project` 先删除并提交 `assets` 数据库行（含级联 `asset_jobs`/`message_attachments`、画布节点与事件），成功后在 `after_commit` 回调调用 `AssetStore.delete_asset`；事务回滚/死锁/中途异常不会删除文件，因此不会出现“资产行仍在、文件已删”。提交后 unlink 失败（`OSError`/`AssetStoreError`）不回滚已删除的行，记 `gc_item_failed` / `asset_file_delete`（GC）或 `project_cleanup_asset_file`（清理）failure 并在返回值 `failures`/`failed` 观测；遗留目录由孤儿文件扫描（`RETENTION_ORPHAN_FILE_TTL_DAYS`）回收。文件已不存在视为成功并清理行。

**构建日志 / 产物 / 预览快照 / 孤儿文件与临时目录**：

- 构建产物 = `artifacts` 行，随版本回收站物理清理级联删除；失败/草稿版本的 artifacts 随草稿 TTL 软删 → 回收站到期物理清理释放存储。
- 构建日志 = `builds.log`，超过 `RETENTION_BUILD_LOG_TTL_DAYS` 置 NULL；测试/发布状态 `builds.error` 保留。
- 预览快照 = 版本 `artifacts.files`（无独立文件快照/目录）；随版本保留/回收站与项目清理回收；过期预览链接不删除版本 artifact，仅 Host 拒绝访问（见下）。
- 孤儿文件：扫描 `DATA_DIR/assets/<project>/<asset>/*` 中不在 `assets.storage_key` / 缩略图 key 集合内且 mtime 超过 `RETENTION_ORPHAN_FILE_TTL_DAYS` 的文件（含 `.upload-*` 残留）删除并清理空目录；owner 作用域只扫描该 owner 的项目目录，全局 GC 扫描全部。
- 临时目录：`DATA_DIR/drafts/<version_id>` 软删/物理清理时删除；另有 `RETENTION_TEMP_TTL_DAYS` 扫描删除非 live 版本目录（owner 作用域仅限属于该 owner 的版本目录，无法归属的孤儿目录由全局 GC 清理）。builder-sandbox 的 `/tmp/build/build-*` 每次请求 `finally` 清理是既有行为；进程被 SIGKILL 的残留随容器/节点临时目录回收（见已知局限）。

**预览链接 TTL**：

- `versions.preview_expires_at` 由 `POST .../preview-link` 在首次生成、`rotate=true`、从禁用重新启用、或已过期后重新调用时设为 `now + RETENTION_PREVIEW_TTL_DAYS`（`0` = NULL 永不过期）；已启用、未过期且未 rotate 时幂等返回同一响应且不刷新 TTL。`DELETE .../preview-link` 置 `preview_enabled=false`、`preview_expires_at=NULL`，保留 `preview_slug`。迁移前已存在且未重新调用 `preview-link` 的旧预览链接 `preview_expires_at=NULL`，按永不过期兼容处理直到下次生成/轮换/关闭。
- `publish_project` 发布版本时（按 §9 先锁目标 `versions` 行再锁 `projects` 行），若该版本 `preview_enabled=true` 且 `preview_slug` 非空，同时刷新 `preview_expires_at = now + RETENTION_PREVIEW_TTL_DAYS`（`0` = NULL）并写 `preview.updated`/`version.updated`，因此重新发布可恢复/续期 `pv-*`；已禁用预览或未生成预览链接的版本发布不会自动开启预览。
- 过期预览访问（`pv-<slug>` 静态路径、`/sdk.js`、`/api/apps/pv-<slug>/*`）返回 **410 `preview_expired`**，`details={expired_at, hint:"regenerate_preview_link_or_republish"}`，message 提示重新生成预览链接或重新发布；已发布 `<slug>` 不受预览 TTL 影响。
- `preview_url`（VersionSummary/版本事件/preview 卡片）在过期、禁用、非 verified 或已软删时为 `null`；`preview_expires_at` 仍返回以便客户端提示续期。`preview.updated` 事件 payload 增加 `preview_expires_at`；VersionSummary 增加 `pinned`、`preview_expires_at`。

**项目清理钩子（服务层，不新增 UI/API）**：

`cleanup_project(session, project, mode="archive" | "delete")`（`app/domain/retention.py`，供 #125 项目删除/归档接口调用）：

- `archive`：所有版本撤销预览（`preview_enabled=false`、`preview_slug=NULL`、`preview_expires_at=NULL`）并下线发布（`published_version_id=NULL`；保留 slug/published_at 作为审计）；保留版本/artifacts/builds/assets 只读数据。L3/L4 运行实例通过 `stop_runtime_for_project` 停止（`running/waking/stopping → stopping → adapter.stop → sleeping`；stop 失败保留 `stopping` + `failure_reason=stop_failed: ...` 可重试，并记录 `failures` stage `runtime_stop`）。
- `delete`：在 `archive` 基础上删除全部版本（级联 artifacts/builds/version_assets）、版本/预览/资产画布节点、`conversations.current_version_id` 与 `projects.head_version_id` 置空，并删除资产文件与 `assets` 行（级联 `asset_jobs`/`message_attachments`）；不删除 `projects` 行本身（由调用方/未来删除接口负责）。重复调用幂等（第二次计数 0）。
- 域事件：全部在取得 `projects` 行锁后写入。撤销预览时逐版本写 `preview.updated`（`preview_slug/preview_url/preview_expires_at` 均 `null`、`preview_enabled=false`）；下线发布时写 `publish.updated`（payload 同 `unpublish_project`，`published_version_id/published_url=null`）；`delete` 删除版本/预览与资产画布节点时递增 `canvas_revision` 并写 `canvas.updated`（reason `project_cleanup`）；每个成功删除的资产写 `asset.updated`（`status=deleted, deleted=true`）；任一模式发生状态变化时在最后写 `project.updated`（`summary="Project archived"` / `"Project deleted"`，含最新 `head_version_id`/`published_version_id`）。重复调用无变化时不写任何事件、不递增 `canvas_revision`。
- 返回 `{mode, project_id, previews_revoked, unpublished, versions_deleted, artifacts_deleted, builds_deleted, assets_deleted, canvas_items_deleted, temp_dirs_deleted, runtime_stopped, bytes_freed, failed, failures}`；`runtime_stopped` 仅当本次实际把 runtime 停止到 `sleeping` 时为 1（重复调用/无 runtime 为 0；stop 失败在 `failures` 记 `stage=runtime_stop` 且状态保留 `stopping`）；`canvas_items_deleted` 包含版本/预览/资产节点（包含因删除节点递增的 revision）；写 `action=project_cleanup_completed` 日志。

**锁序与事务**：

- `run_retention_gc` 是纯删除/释放路径（不增加 owner 配额），且**每个项目单独事务**：项目发现用只读 session；逐项目 `lock_project`（项目 advisory）→ 版本行（软删 UPDATE / 回收站候选 `FOR UPDATE`）→ `projects` 行 `FOR UPDATE` → 删除 `version`/`preview`/`asset` 画布节点（递增 `canvas_revision`、写 `canvas.updated`）与资产行/事件 → 提交并释放该项目的所有行锁，再处理下一个项目；孤儿文件与临时目录扫描各用独立事务。不取 owner advisory，也不跨项目持有 `projects` 行锁，因此不会与 `set_default_project` 的两行 `projects` 更新或其它逐项目写路径成环。删除只会降低 `storage_usage`，并发配额读取即使看到旧值也只会偏保守。行锁顺序 `versions` → `projects` → `canvas_items` 与画布写路径的 `projects` → `canvas_items` 一致，修复 GC/清理先删画布行再写项目行/事件造成与 `canvas.patch_node`/`delete_node`/`remove_asset_node`/`ensure_version_nodes` 的死锁倒置。资产 DB 行删除提交后才在 `Session` 的 `after_commit` 回调里 unlink 文件（回滚/死锁会丢弃回调，保留资产行与文件）。。回收站版本物理清理命中 `runtime_instances.version_id` 且 runtime 状态为 `running/waking/stopping` 时，项目事务提交后（无锁）调用 `stop_runtime_for_project`（短事务 `lock_project → lock_quota_owner → runtime 行锁`，adapter.stop 锁外），成功计 `runtimes_stopped`，失败记录 `failures` stage `runtime_stop` 并保持 `stopping` 可重试（watchdog/请求/下次 cleanup 收敛）。
- `cleanup_project`、`restore_deleted_version`、`set_version_pinned` 针对单个项目按全局锁序取项目 advisory（`lock_project`）→ owner advisory（`lock_quota_owner`）后才写；`cleanup_project` 先通过独立短事务停止 runtime（project advisory → owner advisory → runtime 行锁；adapter.stop 锁外），再先把 `conversations` 行更新（`delete` 模式）并 `flush`，再锁定/更新 `versions` 行（`delete` 模式 `FOR UPDATE`），之后才取 `projects` 行 `FOR UPDATE`，再删除 `canvas_items`、资产行并写所有事件（`preview.updated`/`publish.updated`/`canvas.updated`/`asset.updated`/`project.updated`），行锁顺序 `conversations` → `versions` → `projects` → `canvas_items`/`assets`，避免与画布写路径及现有写路径成环。资产文件同样在事务提交后 unlink（回滚保留文件）。`restore_deleted_version` 在版本行 `deleted_at` 清空并 `flush` 后，对 `verified` 版本调用 `ensure_version_nodes`（版本行 → `projects` 行锁），重建 version/preview 画布节点、递增 `canvas_revision` 并写 `canvas.updated`（reason `version_restored`）。不改变 CAP-10a 的幂等 → 会话 → 项目 → owner 锁序。
- 每个项目阶段及单条失败资源使用 savepoint 隔离；单条失败不阻塞同批其它资源；异常记录到 `failures` 与日志，下次周期重试。`RETENTION_BATCH_LIMIT` 限制单项目单阶段处理量。
- owner 作用域（`owner_token_hash`）只查询/修改该 owner 的项目、版本、资产、构建、孤儿文件与草稿目录；不触碰其他 owner 数据。

**可观测**：

- 结构化日志：`action=retention_gc_completed`（`projects_scanned`、`versions_soft_deleted`、`versions_purged`、`artifacts_purged`、`builds_purged`、`build_logs_cleared`、`assets_archived`、`assets_deleted`、`orphan_files_deleted`、`temp_dirs_deleted`、`canvas_nodes_deleted`、`runtimes_stopped`、`bytes_freed`、`failed_count`）；单条失败 `action=gc_item_failed`（`stage` ∈ `asset_file_delete`/`asset_gc_delete`/`asset_gc_archive`/`version_purge`/`runtime_stop`/`orphan_file_delete`/`temp_dir_delete`/`project_retention` 等，`project_id`、`error`）；项目钩子 `action=project_cleanup_completed`（含 `runtime_stopped`）。不记录 owner Cookie、密钥或文件内容。
- 存储/配额释放口径与 §9 完全一致（`storage_usage`：`assets.bytes` + `artifacts.total_bytes` + `versions.files` UTF-8 字节 + `builds.log` 字节）；GC 后上传/手动编辑等配额校验立即使用新用量。未新增 `gc_runs` 表或 `/metrics` 导出。

**已知局限**：

- 回收站恢复/置顶只有服务层函数，无 API/UI（版本列表/详情隐藏已软删版本）；版本删除/项目删除/归档接口仍属 #125。
- 资产 GC 为单阶段直接物理删除（无独立资产回收站/误删恢复期；已归档的引用资产永久保留）。引用判定不含 `assets.meta` 中的任意自由引用；若未来出现新的资产引用表需同步更新 `_gc_assets`。
- 预览过期不自动删除版本 artifact（版本仍可发布/恢复）；过期预览记录保留直到重新生成/关闭/版本清理。无独立预览快照存储，预览快照即版本 artifact。
- 孤儿扫描只覆盖 `DATA_DIR/assets` 与 `DATA_DIR/drafts`，不扫描数据库/其他卷；资产缩略图/临时文件仍不计入 §9 `storage_usage`（但会被孤儿扫描按文件 TTL 删除）。
- builder-sandbox 崩溃残留 `/tmp/build/build-*` 依赖其容器/节点临时目录回收；worker 周期任务不跨 Pod 清理沙箱本地文件系统。
- 大量历史数据按 `RETENTION_BATCH_LIMIT` 分批，可能需要多个周期清理完；无 `/metrics` 导出，观测依赖结构化日志与返回值。

**测试覆盖**：`tests/test_cap10b_retention_gc.py`（版本保留 N±1 边界、published/head/pinned 保护、软删隐藏与回收站 7 天物理清理及 artifact/build 级联释放、草稿/失败 TTL 与构建中保护、`restore_deleted_version`（含配额 429）/`set_version_pinned`（拒绝软删版本 404）、`version_tree` 不返回指向软删父节点的悬空边、资产无引用超 TTL 删除、published/pinned 引用只归档不物理删除、草稿/画布引用保护、活跃 job 跳过、501 保护/已归档资产下可删/可归档候选批处理不饥饿、501 pinned/受保护回收站版本下可清理版本批处理不饥饿、owner 隔离、CAP-10a 存储配额释放、预览 TTL 到期 410 `preview_expired`/刷新/轮换/重新发布恢复/发布链接不受影响、构建日志 TTL、孤儿文件与草稿临时目录清理、项目清理钩子 `archive`/`delete` 与幂等及 `preview.updated`/`publish.updated`/`asset.updated`/`project.updated` 事件、失败 `gc_item_failed` 可观测与重试、`retention_gc` 周期任务注册与执行）。

新回归（替代 PR）：软删/回收站物理清理/`cleanup_project(mode="delete")` 移除 version/preview/asset 画布节点并递增 `canvas_revision`、写 `canvas.updated`（`canvas_snapshot` 过滤悬空节点、幂等重跑不再 bump）；`version_diff` 默认 parent 为软删版本时返回空基线；`asset.referenced_by_versions` 与 `restored_from` 隐藏软删版本但 `version_assets` 仍保护资产；`restore_deleted_version` 对 verified 版本重建缺失的 `version` 节点并写 `version_restored` 事件，已有 `preview` 指向当前 head 时不改指旧版本（`test_restore_deleted_version_keeps_preview_on_current_head`）；真实 PostgreSQL 双会话并发：`run_retention_gc` vs `canvas.patch_node`/`delete_node`、`cleanup_project(mode="delete")` vs `canvas.patch_node` 无死锁（旧 head `4ea18dee` 三条均为 `DeadlockDetected`）。

#201 Round 1 修复回归：真实 PostgreSQL 双会话并发 `run_retention_gc` vs `set_default_project`（旧 head `22275da3` 在 `projects` 行锁上 `DeadlockDetected`）、`run_retention_gc` vs `use_asset_in_version`（旧 head `assets` 删除等待 + GC `failed=1`）、`run_retention_gc`/`cleanup_project` vs `update_message` 附件替换（旧 head `DeadlockDetected`/`failed=1`）；`test_asset_gc_db_failure_keeps_file_and_row` 验证 DB 删除事务失败回滚时保留资产行与文件（旧 head 先删文件失败）；`test_restore_deleted_version_rebuilds_canvas_nodes_and_revision` 验证恢复 verified 版本重建节点/revision/事件（旧 head 不重建）。

#201 Round 2 修复回归：`ensure_main_conversation` 先只读查询已有主会话（不取项目 advisory），仅创建分支取项目 advisory；创建竞态只读事务 `rollback` 释放 advisory 或抛 `MainConversationRace` 由 home 端点重试。真实 PostgreSQL 双会话并发：`_resolve_home_target` + `enqueue_message` (home) vs 普通聊天 `enqueue_message`（`test_home_resolve_vs_chat_enqueue_no_advisory_deadlock`）、vs `update_message`（`test_home_resolve_vs_update_message_no_advisory_deadlock`）、带相同 `_HOME_ROUTE` Idempotency-Key 的 home 无 `conversation_id` vs 带 `conversation_id` 并发（`test_home_same_idempotency_key_concurrent_replay_no_advisory_deadlock`）：旧 head `ac80f4d9` 三条均在 advisory lock 上 `DeadlockDetected`，当前实现全部通过且仅 1 条消息/1 个幂等记录。`test_restore_deleted_version_keeps_preview_on_current_head` 验证 head=v2 恢复旧 v1 时 `preview` 仍指向 v2、只重建 v1 version 节点、revision +1 且只发一次 `canvas.updated`（旧 head 将 preview 改指 v1）。

## 11. 运行时生命周期与休眠/唤醒（CAP-10c, #188 / #202 / #204）

CAP-10c 已实现 L3/L4 运行时生命周期的**服务层与周期收敛契约**：PR1 #203（模型/迁移/状态机/适配接口/服务）、PR2a #205（锁外 adapter 调用、watchdog、回归）、PR2b #204（retention/cleanup 钩子与完整文档）。真实 L3 平台动作（#165）与 L4 FastAPI/容器运行时（#166）仍未实现，当前只有 `StubRuntimeAdapter`；单节点、每应用 1 副本。

- **模型/迁移**：`runtime_instances`（迁移 `alembic/versions/0010_runtime_lifecycle.py`，含 downgrade）；`uq_runtime_instances_project_id` 保证每应用 1 副本（一应用一行）；`state` CHECK 含 `sleeping/waking/running/stopping/failed/wake_failed`，`tier ∈ L3/L4`，非负使用量约束。持久化 `idle_deadline`、`last_active_at`、`wake_started_at`、`wake_attempts`、`failure_reason`、`started_at`、`stopped_at`、`max_run_seconds`、`cpu_seconds_used`、`usage_day`、`version_id`、`tier`。
- **状态机**（`app/domain/runtime.py:ALLOWED_TRANSITIONS`）：`sleeping → waking`；`waking → running / wake_failed / stopping`；`running → stopping / failed`；`stopping → sleeping / failed`；`failed/wake_failed → waking`；其余抛 `RuntimeTransitionError`。`running → stopping → sleeping` 必须经 `stopping` 且只在 `adapter.stop` 成功后进入 `sleeping`；PR2a 删除了未文档化的直达 `sleeping` 边（`running/waking/failed/wake_failed → sleeping`）。`stopping → failed` 仅为状态机保留边，当前无自动写路径；stop 失败保持 `stopping` 并写 `failure_reason=stop_failed: ...`。`failed/wake_failed` 只能回 `waking`，清理钩子不停止这两态（见已知局限）。
- **适配接口**：`RuntimeAdapter` Protocol（`wake`/`stop`/`status`/`invoke`，每次调用必须受 `timeout_seconds` 约束且不得回调 DB）；`StubRuntimeAdapter` 是无进程/容器的内存 fake（`wake_delay/stop_delay/invoke_delay` 遵守 timeout，`invoke_state != running` 返回对应状态）；`RuntimeLaunchSpec`/`RuntimeCallResult` 为契约数据结构，`RuntimeAdapterTimeout`/`RuntimeAdapterError` 为错误契约。**真实 adapter 必须按 `runtime_id` 幂等/单飞**（重叠 `wake`/`stop` 不得创建第二个进程或破坏新状态）。
- **服务契约**：`ensure_runtime_ready` / `execute_runtime_request`：首个请求在短事务内将 `sleeping`（或可重试的 `failed/wake_failed`）置 `waking`、`wake_attempts+1`、写 `wake_started_at`，提交后在锁外调用 `adapter.wake`；adapter 返回 `waking` 时返回加载态（`ready=false`、`retryable=true`、`retry_after_seconds=1`），后续请求读 `adapter.status`（最多短暂轮询 0.5s）推进并在 `running` 后锁外 `invoke`；只有 `outcome.state == "running"` 才标记 `executed`。超时/失败转 `wake_failed`/`failed` 可重试；空闲（默认 900s）或 `max_run_seconds`（默认 1800s）到期时 `running → stopping → adapter.stop → sleeping` 后按需唤醒。
- **`wake_attempts` 代次栅栏与超时宽限**：`_finalize_wake` 用 `snapshot.wake_attempts` 与行锁内当前 `state == waking`、`wake_attempts` 同时比对；不匹配则忽略旧 attempt（返回 `_result_from_state(instance)`，写 `action=runtime_wake_stale_ignored`，含 `runtime_id/project_id/attempt/wake_attempts`）。`wake_timeout` 判定为 `wake_started_at + RUNTIME_WAKE_TIMEOUT_SECONDS + WAKE_TIMEOUT_GRACE_SECONDS(5s)`（请求与 watchdog 同一口径）：`wake_started_at` 在提交后才开始 adapter 调用，精确调用开始时间未单独持久化，用 5s 宽限避免 adapter 自身 timeout 未走完就判过期；真实 adapter 仍需按 `runtime_id` 幂等/单飞。
- **幂等/1 副本/owner 隔离/配额**：短事务顺序 `lock_project` →（配额读/CPU 写入/建行/清理停止时）`lock_quota_owner` → `runtime_instances` 行 `FOR UPDATE`（watchdog 用 `SKIP LOCKED`）；adapter 调用全部在事务和锁之外。`uq_runtime_instances_project_id` 兜底单副本。CPU-秒按 `owner_token_hash + usage_day`（UTC）汇总，跨 UTC 日重置；超限抛 429 `runtime_quota_exceeded`（`scope=owner_daily_cpu_seconds`、`limit`、`used`、`reset_at`、`retryable=true`、`retry_after_seconds`、`Retry-After` 头），拒绝前写 `action=quota_rejected` 结构化 warning（`error_code/quota_scope/limit/used/project_id`）。**在途并发超发（已知局限）**：配额只在领取阶段按已入账 CPU 检查，CPU 秒在 `invoke` 完成后入账；锁外 `invoke` 使同 owner 并发请求都可能通过检查、每日 CPU 配额可按在途请求数超发；接 HTTP #166 前在领取阶段为在途请求预留额度（PR #205 Round 1 已记录）。
- **watchdog 周期收敛**：`app/worker/always_on.py:runtime_watchdog`（`run_runtime_watchdog`；Procrastinate `@app.periodic(cron="* * * * *", periodic_id="runtime_watchdog")`，任务 `runtime_watchdog`/`runtime_watchdog_periodic`，`enqueue_runtime_watchdog`）。扫描 `running/waking/stopping` 候选（owner 可选作用域），逐实例短事务 `lock_project → runtime_instances FOR UPDATE SKIP LOCKED` 领取，锁外调用 `adapter.stop` 再短事务 finalize：空闲/`max_run_seconds` → `stopping → sleeping`；`waking` 超过 `RUNTIME_WAKE_TIMEOUT_SECONDS + 5s` → `wake_failed`（`wake_timeout`）；stale `stopping`（`updated_at <= now - RUNTIME_WATCHDOG_INTERVAL_SECONDS`）重试 stop；stop 失败保持 `stopping` + `stop_failed: ...` 并计 `stop_failed`；逐行刷新时间（显式 `now` 供测试注入），重复执行幂等；日志 `action=runtime_watchdog_completed`（`scanned/idle_stopped/max_run_stopped/wake_timed_out/stopping_recovered/stop_failed/skipped/owner_scoped`）。**`RUNTIME_WATCHDOG_INTERVAL_SECONDS=60` 不是动态 cron**：cron 固定每分钟，配置仅作为 stale-stopping 宽限/建议周期；`RUNTIME_WATCHDOG_BATCH_LIMIT=200` 限单轮候选。
- **retention/cleanup 钩子（#204）**：`run_retention_gc` 物理清除回收站版本时，若 `runtime_instances.version_id` 命中被清除版本且状态为 `running/waking/stopping`，项目事务提交后用独立短事务 `stop_runtime_for_project` 停止（`running/waking/stopping → stopping`，adapter.stop 锁外，finalize `sleeping` 或保留 `stopping`/`failure_reason`）；`cleanup_project(mode="archive"|"delete")` 在进入自身清理事务前先调用同一钩子。结果字段：GC `runtimes_stopped`、cleanup `runtime_stopped`；stop 失败记录 `failures` stage `runtime_stop`、保持 `stopping` 可重试（下次 cleanup/watchdog/请求收敛），不阻断其它清理项；同 owner 过滤、重复调用幂等；不持长事务、adapter 调用不在锁内；调用方 session 不得带未提交写或行锁（`_session_factory` 契约，接 HTTP #166 前在路由层或 engine/sessionmaker 注入处落文档/校验）。
- **配置**（`app/core/config.py:Settings`；`.env.example` 与 `deploy/k8s/configmap.yaml` 同值）：`RUNTIME_IDLE_TIMEOUT_SECONDS=900`、`RUNTIME_WAKE_TIMEOUT_SECONDS=30`、`RUNTIME_REQUEST_TIMEOUT_SECONDS=30`、`RUNTIME_STOP_TIMEOUT_SECONDS=15`、`QUOTA_RUNTIME_MAX_RUN_SECONDS=1800`、`QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER=600`（0 关闭 CPU 配额）、`RUNTIME_WATCHDOG_INTERVAL_SECONDS=60`、`RUNTIME_WATCHDOG_BATCH_LIMIT=200`。
- **锁序与事务**：合规写路径全为短事务，顺序 `project advisory →（需要时）quota owner advisory → runtime_instances 行锁`；adapter `wake/status/stop/invoke` 均在事务/advisory/行锁之外（`_session_factory` 在调用方 engine 上开独立短事务）。不锁 `projects`/`owners` 行、不反向夹 `conversations/versions/projects/canvas_items` 行；`cleanup_project`/GC 运行时钩子在独立短事务后回归各自既有 `conversations → versions → projects → canvas_items` 顺序，不引入死锁环。调用 `ensure_runtime_ready`/`execute_runtime_request`/`cleanup_project`/GC 前调用方 session 不得持未提交写或行锁（PR2a 注释 + §9；接 HTTP #166 前接口化传入 engine/sessionmaker 或显式校验）。
- **已知局限**：真实 L3/L4 运行时（#165/#166）未实现，当前仅 fake adapter；未接 HTTP 路由（`runtime_waking`/`runtime_unavailable` 503 映射随 #166；服务层返回 `RuntimeRequestResult`）与 `/metrics`；单节点无多副本 HA；CPU-秒取自 adapter 返回值而非 cgroup 计量；在途并发 CPU 配额可超发（见上）；wake 超时用 5s 宽限近似而非持久化精确 adapter 调用开始时间，真实 adapter 需按 `runtime_id` 幂等/单飞；`failed/wake_failed` 无到 `stopping` 的状态边，清理钩子不停止这两态（等待下一次请求/人工收敛）；cleanup 完成后的并发请求仍可再次唤醒 runtime，直到 #166 接入项目归档/删除状态门禁；`_session_factory` 独立短事务要求调用方 session 不带未提交写/行锁。
- **测试覆盖**：`tests/test_cap10c_runtime_lifecycle.py`（状态机/配置、首个请求唤醒与空闲停、唤醒失败/超时回退重试、并发单唤醒/单副本、配额与 owner 隔离/quota_rejected、stop 失败重试、stub timeout/invoke 状态校验、立即就绪并发、watchdog 超空闲/wake 超时/stale stopping/stop 失败/owner 范围/批量限制/周期任务注册、stale wake attempt 代次栅栏、锁外 adapter 调用、cleanup_project 停止/幂等/owner 隔离/stop 失败重试、retention GC 版本清理只停匹配 runtime、GC stop 失败 + watchdog 恢复、cleanup 与并发请求无锁阻塞、stop 后状态回真实值）；`tests/test_db_setup.py`（迁移 0010 downgrade/upgrade 往返与约束）；`tests/test_cap10b_retention_gc.py`（既有保留/GC 全量回归）。
