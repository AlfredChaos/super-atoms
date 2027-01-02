# 限流与限额设计（W7-PLATFORM）

> **状态**：2026-12-28 实现并接入限流与 token 预算；**2027-01-02 新增 CAP-10a PR1（#191）存储与数量配额**（`app/domain/quotas.py`、`app/domain/{workspace,publishing,assets,versions}.py`、`app/worker/version_pipeline.py`），见 §9。构建预检/并发/超时/日志限制在父 issue #186 的 PR2（#192）。
> **对应契约**：[docs/api/12-errors-enums-schemas.md](../api/12-errors-enums-schemas.md)、[observability.md](observability.md)。
> **范围**：在线 demo 的 HTTP / 消息队列 / Webhook / SSE / Agent run 并发保护，owner 级与全站级每日 token 预算，以及 §9 的存储/数量配额与预留的构建配额配置。
> **全局配额与生命周期**：存储/数量配额口径见 §9，设计演进见 [`capability-lifecycle.md`](capability-lifecycle.md)（对应 [ADR-0021](../adr/0021-capability-profiles.md)）；版本/资产/预览 GC 仍属 #187（未实现）。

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

## 9. 资源配额：存储与数量（CAP-10a PR1 / #191）

配置在 `app/core/config.py:Settings`（大写 env 同名，`0` 关闭单项检查；默认面向单节点演示；`.env.example` 与 `deploy/k8s/configmap.yaml` 保留同名配置项）。使用量直接从 `assets` / `artifacts` / `versions.files` / `builds.log` 计算（`app/domain/quotas.py:storage_usage`），不新增计数表/迁移；owner 维度查询一律带 `owner_token_hash` 过滤，owner 隔离。

**锁方案（2027-01-02 修订，Round 3）**：CAP-10a 配额写路径以及和它们共享项目/会话/owner 锁的写路径遵守以下获取顺序（不再声称所有既有写路径都只用 advisory；未取 owner advisory 的路径见下）：

1. 幂等 advisory（如适用，namespace `2`）；
2. 会话 advisory（如适用，namespace `1`）；
3. 项目 advisory（`lock_project_quota` / `lock_project`，namespace `3`）；
4. owner 配额 advisory（`lock_owner_quota` → `locks.py:lock_quota_owner`，namespace `0`；advisory，不是 `owners` 行锁）；
5. 行锁与子表写入：需要等待 owner advisory 的事务，不得在取得它之前持有任何行锁、`owners` 行锁或写入 owner 外键子表（`idempotency_keys`/`projects`/`tickets` 等的 FK 检查会对父行取 `KEY SHARE`）。这些路径的行锁顺序统一为 `conversations` 行 → `versions` 行 → `projects` 行。

- **`owners` 行锁规则**：`lock_owner`（`ensure_owner`、`ensure_owner_workspace`）先取 owner advisory 再 `owners FOR UPDATE`；`create_project` 与 `set_default_project` **不锁 `owners` 行**，只用 owner advisory 串行（项目计数/编号/默认切换）。这样带新 `Idempotency-Key` 的 restore/手动编辑在持有 owner advisory 后插入 `idempotency_keys`（FK→`owners` 需 `KEY SHARE`）时不会与等待 owner advisory 的写事务成环。
- `projects` 行 `FOR UPDATE` 仍由 `publish_project`、`canvas.ensure_version_nodes`/`ensure_card_node` 与命名/版本写入使用，但都在所需 advisory 之后取得；不取 owner advisory 的既有路径（`unpublish_project`、画布单项目写、资产取消/重试/归档等）只取自身行锁/项目 advisory，不会在行锁后等待 owner advisory，因此不形成 owner 环。
- 各写路径遵循方式：
  - `publish_project`：项目 advisory → owner advisory → `projects` 行 `FOR UPDATE` → 用刷新后的 project 判断是否已发布并计数（避免重复计数）。
  - `restore_version` 与手动编辑端点（`find_replayed_response → restore_version/create_manual_edit_version → save_idempotent_response`）：幂等 advisory → 会话 advisory → 项目 advisory → owner advisory → 行锁/写入；`save_idempotent_response` 的 `idempotency_keys` FK 写入在 owner advisory 持有后进行。
  - `restore_version`：会话 advisory → 项目 advisory → owner advisory → `conversations` 行 → 源 `versions` 行 → 写入 + `ensure_version_nodes`（`projects` 行 `FOR UPDATE`）。
  - `create_manual_edit_version`：项目 advisory → owner advisory → 源版本行 `FOR UPDATE` → 新版本/事件写入（端点入口幂等 advisory 最先）。
  - `evaluate_manual_edit_version` 最终事务与 `finalize_manual_edit_*`：会话 advisory → 项目 advisory → owner advisory → `conversations` 行 → `versions` 行 → 写入/事件/`ensure_version_nodes`（`projects` 行）。`auto_name_project` Phase 3 采用同一会话/项目 advisory 与行序（`conversations` 行 → `projects` 行，无 owner advisory）。
  - Attempt 写路径：`_lock_scope`（用于 `_run_ticket_attempt`、`_apply_nova_result`、`_run_generation_pipeline`、`_drain_followups_and_finalize` 以及 `retry_target` 的 ticket 分支）在任何 ticket/assignment/message 行锁或 `project_events` 写入之前取会话 advisory → 项目 advisory → owner advisory；`resume_requirement` 在存在 pre_ticket 时同样先取会话 advisory → 项目 advisory → owner advisory 再锁 request/assignment 行。`ensure_draft_version` 在同一事务内重入项目/owner advisory 后创建 Version/事件（复用分支也受调用方 `_lock_scope` 保护）。
  - 资产上传/AIGC 生成：`check_storage_quota` 先取项目 advisory → owner advisory，再插入资产/任务；`ensure_asset_quota` 在项目 advisory 内计数+插入（即使存储配额为 0）。
  - 资产任务完成（AIGC/`upload_process`）：Phase 3 先取项目 advisory → owner advisory，再锁 `asset_jobs`/`assets` 行，随后按 `new_bytes − old_bytes` 复查存储配额（同一事务内 advisory 重入）。
  - `create_project` / `set_default_project`：owner advisory 后计数/插入项目/执行多行 `projects` 更新，不锁 `owners` 行；项目行更新晚于 owner advisory。
  - 资产取消/重试/归档：不取 owner advisory；只操作项目子行/事件，不等待 owner advisory，因此不会与上述路径成环。
- 并发回归（真实 PostgreSQL，`tests/test_cap10a_quotas.py`）：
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

| 配置项（env） | 默认 | 作用域 | 执行点 / 超限行为 |
|---|---|---|---|
| `QUOTA_OWNER_STORAGE_BYTES` | 512 MiB（500MB–1GB 区间） | owner | 资产上传/生成、资产任务完成（按新 bytes − 旧 bytes）、手动编辑（完整复制文件）、版本恢复（完整文件 + artifact）、Nova 草稿 baseline（完整复制文件）；413 `storage_quota_exceeded`（`scope=owner`，`phase`、`limit_bytes`、`used_bytes`、`requested_bytes`、`retry_hint`） |
| `QUOTA_APP_STORAGE_BYTES` | 50 MiB | 应用（项目，含历史版本） | 同上；413 `storage_quota_exceeded`（`scope=app`） |
| `QUOTA_MAX_PROJECTS_PER_OWNER` | 20（含默认项目） | owner | `POST /api/projects`、Milo `create_project`；429 `count_quota_exceeded`（`scope=projects`） |
| `QUOTA_MAX_PUBLISHED_APPS_PER_OWNER` | 10 | owner | `POST /api/projects/{pid}/publish`（首次上线）；429 `count_quota_exceeded`（`scope=apps`）；已发布应用更新版本不重复计数 |
| `QUOTA_MAX_VERSIONS_PER_PROJECT` | 50 | 项目 | 手动编辑、版本恢复、Nova 新草稿；429 `count_quota_exceeded`（`scope=versions`） |
| `QUOTA_MAX_ASSETS_PER_PROJECT` | 100（未归档） | 项目 | 资产上传/AIGC 生成；429 `count_quota_exceeded`（`scope=assets`）；计数与插入在项目 advisory 锁内串行（存储配额为 0 时同样生效） |
| 单文件 25 MiB / 源码 2 MiB | 现有上限 | 文件 | 上传沿用 `file_too_large`（413）；源码预检在 PR2（#192）接入 `source_limits_exceeded` |
| `QUOTA_DAILY_BUILDS_PER_OWNER` / `QUOTA_MAX_ACTIVE_BUILDS_PER_OWNER` / `QUOTA_MAX_QUEUED_BUILDS_PER_OWNER` / `QUOTA_BUILD_STALE_SECONDS` / `QUOTA_BUILD_TIMEOUT_MS` | 20 / 2 / 20 / 300 / 120000 | owner / 构建 | **配置项已在 PR1 预留**（默认值不变，不影响现有构建）；执行（429 `build_quota_exceeded`、超时可重试、构建前预检）见 PR2（#192） |

**错误与日志**：

- 413 `storage_quota_exceeded`：中文可操作提示（`message` 与 `details.retry_hint`）；HTTP 响应走标准错误信封。提示只列当前可执行操作：删除无引用资产（物理删除释放存储/数量）、下线不用的应用（unpublish）、联系管理员调高对应 `QUOTA_*`；不提示归档减存储、删版本或删项目。
- 429 `count_quota_exceeded`（`scope ∈ {projects, apps, versions, assets}`，`limit`、`used`、`retry_hint`）。
- 资产任务（AIGC 生成与 `upload_process` 后处理）完成时按 `new_bytes − old_bytes` 复查存储配额；超限时任务与资产置 `failed`，`asset_jobs.error` 记录 `{code:"storage_quota_exceeded", message, details}`，不把资产置为 `ready`，并清理本次新写入的文件（上传原文件保留以便释放额度后重试）。资产上传/生成请求仍为 413 同步拒绝。
- 每次拒绝写结构化 warning 日志：`action=quota_rejected`、`error_code`、`quota_scope`、`limit`、`used`、`project_id`（不记录 owner Cookie 或文件内容）。用量口径：`assets.bytes` + `artifacts.total_bytes` + `versions.files` UTF-8 字节数 + `builds.log` 字节数；可按 owner/project 直接查询。

**已知局限**：存储用量按数据库记录计算（不扫描磁盘），资产缩略图/临时文件未计入；超限时不自动清理旧版本/资产（GC 见 #187）；手动编辑/草稿/恢复均按完整复制后的版本字节计费，因此大文件会重复计入历史版本。**构建后写入不复查**：Nova 运行后覆盖草稿文件（`app/worker/version_pipeline.py` 的 `version_row.files = files`）与构建产物写入 `artifacts`（`app/domain/builds.py:upsert_artifact`）尚未调用 `check_storage_quota`（受 profile 2 MiB / 构建预检边界约束），确认归后续 #192 构建流程（构建前预检 + 构建产物字节复核）统一覆盖；在 #192 合并前若构建产物使存储越过上限，PR1 不会回滚已生成的构建字节，属已知缺口。没有独立 `/metrics` 导出，以 `quota_rejected` 日志与数据库查询作为观测口径。

**测试覆盖**：`tests/test_cap10a_quotas.py`（项目/资产/版本/已发布应用数量配额、owner/应用存储配额、owner 隔离、手动编辑/恢复/Nova 草稿完整复制计费、AIGC 与上传后处理完成复查、并发上传与发布/恢复无死锁、`set_default_project` vs upload、worker 完成 vs cancel、手动编辑 vs manual finalize、零存储配额并发上传计数、evaluate_manual_edit_version vs auto_name_project、set_default/publish/restore 三路并发、新 `Idempotency-Key` restore/手动编辑 vs set_default/create_project、follow-up drain vs publish、中文提示可执行性）。
