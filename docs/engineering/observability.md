# 可观测性设计（W7-PLATFORM）

> **状态**：2026-12-28。本文区分**已实现**（代码里已有/本次补齐）与**设计**（待接入监控栈）。
> **范围**：web（FastAPI）、worker（Procrastinate）、PostgreSQL、LLM 调用、限流与 token 预算。
> **关联**：[limits.md](limits.md)、[部署手册](../implementation/deploy.md)、[docs/api/12](../api/12-errors-enums-schemas.md)。

## 1. 现状速览

| 能力 | 状态 | 实现位置 |
|---|---|---|
| 结构化 JSON 访问日志（method/path/status/duration_ms/request_id） | **已实现** | `app/core/logging.py`、`app/api/middleware.py:RequestIdMiddleware` |
| `X-Request-Id` 生成/透传，错误信封带 `request_id` | **已实现** | `RequestIdMiddleware`、`app/core/errors.py`、`app/core/context.py` |
| 日志全量密钥脱敏（正则 + 环境变量值） | **已实现** | `app/core/logging.py:SecretRedactionFilter` / `JsonFormatter` |
| worker 任务完成日志（task/job_id/outcome，task 级字段） | **已实现** | `app/worker/tasks.py`（日志带 `action`、`task`、`job_id` 等） |
| LLM 调用审计（`llm_calls`：model/adapter/provider/tokens_in/out/latency_ms/ok/error） | **已实现** | `app/agent_runtime/recording.py`、`runtime.py:_record_llm_calls` |
| 工具调用审计（`tool_calls`） | **已实现** | `app/agent_runtime/recording.py` |
| 每日 token 用量汇总（`token_usage_daily`：global/owner × UTC 日） | **已实现（本次新增）** | `app/domain/token_usage.py`、迁移 `0004_platform_limits.py` |
| 限流拒绝日志（`action=rate_limit_rejected`，scope/limit/retry_after） | **已实现（本次新增）** | `app/api/middleware.py:RateLimitMiddleware` |
| 预算检查/拒绝/慢查询日志（`token_budget_*`） | **已实现（本次新增）** | `app/domain/token_usage.py`、worker 各入口 |
| Agent run 并发延迟日志（`action=run_admission_deferred`） | **已实现（本次新增）** | `app/worker/attempt.py` |
| Prometheus 指标导出（`/metrics` 或 OTLP metrics） | **设计** | 见 §4 |
| trace/span（OpenTelemetry）与日志 trace_id 关联 | **设计** | 见 §6 |
| 告警规则/运行手册自动化 | **设计** | 见 §7 |

当前可用的“事实数据源”：JSON 日志（stderr，k8s 可按日志采集）、PostgreSQL 表 `llm_calls`/`tool_calls`/`token_usage_daily`/`agent_runs`（实现中对应 `assignments`/`tickets` 与 `project_events`）、`GET /health/live` 与 `GET /health/ready`。没有独立的 metrics/tracing 后端。

## 2. 关键链路与观测点

```text
浏览器/外部调用
   │  HTTP /api/*  (ingress-nginx → web Pod)
   ▼
[RequestIdMiddleware] ── 生成/校验 X-Request-Id；记录 request completed JSON 日志
   ▼
[RateLimitMiddleware] ── 拒绝时记 rate_limit_rejected；429 + Retry-After
   ▼
FastAPI 路由（owner 鉴权 / 写库 / enqueue procratinate job）
   │  Procrastinate job（process_inbox / run_ticket_attempt / build_version ...）
   ▼
[worker] process_inbox ─ Milo decision/chat ─┐
         run_ticket_attempt ─ Nova ─ Pip ───┼─→ AgentRuntime.start_run
                                              │     └─ 每次模型请求结束：llm_calls + token_usage_daily
                                              └─ 每次工具：tool_calls
   ▼
PostgreSQL（tickets/assignments/messages/project_events/llm_calls/token_usage_daily）
   ▼
SSE（/api/projects/{pid}/events）把 project_events 推给前端
```

观测切入点：

- **入口**：HTTP 状态、时延、限流命中、request_id；
- **队列**：`procrastinate_jobs` 状态/排队时长、`tickets.stage`、`assignments.started_at/finished_at`；
- **执行**：`tickets.stage/outcome`、`assignments.status`、`project_events` 的 `run.step`/`bot.status`；
- **模型**：`llm_calls`（成功率、时延、tokens）、`token_usage_daily`（日用量）；
- **限额**：`rate_limit_rejected`、`token_budget_*`、`run_admission_deferred` 日志。

## 3. SLI / SLO（目标值，待实测校准）

> 状态说明：以下 SLI 均可由现有日志或数据库查询近似计算；SLO 数值是**建议目标**，当前没有监控系统持续计算，也缺少真实流量压测基线（另有压测任务）。

| 领域 | SLI 定义 | 计算口径（当前数据源） | 建议 SLO |
|---|---|---|---|
| API 可用性 | `2xx/3xx/4xx` 且非 5xx 的 `/api/*` 请求比例（排除限流 429 与客户端 4xx？另列） | JSON 访问日志 `request completed`：`status_code < 500` / 总请求；可按 5 分钟窗口 | 月度 ≥ 99.5%（不含计划维护/LLM 供应商故障） |
| API 时延 | `/api/*` 请求 duration_ms 的 p50/p95/p99 | 访问日志 `duration_ms`（同步路由；SSE 流式响应只记到响应头，不代表全程时长） | p95 < 800ms（不含 SSE、LLM 同步等待） |
| 5xx 错误率 | `status_code >= 500` 请求占比 | 访问日志 | 5 分钟 < 1% |
| 限流命中 | 被拒绝的 `rate_limited` 请求数/占比 | 访问日志 `action=rate_limit_rejected` 或 `status_code=429` | 观测项，不设 SLO；异常升高告警 |
| 队列深度 | 待处理 `process_inbox`/`run_ticket_attempt` job 数；`tickets.stage='queued'` 数 | Procrastinate 表 `procrastinate_jobs(status='todo')`；`tickets` 表 | 正常 < 20；持续增长告警 |
| 排队时延 | job `scheduled_at`/入队到开始执行；ticket 创建到 `working` | `procrastinate_jobs` 时间列；`tickets.created_at` 与 `assignments.started_at` | p95 < 60s（无并发排队时） |
| Agent run 成功率 | `tickets.outcome='delivered'` /（delivered+failed+stopped） | `tickets` 表按 `closed_at` 统计窗口 | 日粒度 ≥ 90%（不含用户 stop 与供应商故障，需拆分错误码） |
| Agent run 时长 | `assignments.finished_at - started_at`（Nova/Pip） | `assignments` 表 | 观测项；Nova 正常 ~18-20 min，超时阈值 1800s |
| LLM 错误率 | `llm_calls.ok=false` 占比，按 provider/adapter/model 分组 | `llm_calls` 表 | 5 分钟 < 5%；按错误类型细分（auth/timeout/rate limit/5xx） |
| LLM 时延 | `llm_calls.latency_ms` p50/p95 | `llm_calls` 表（仅记录到的调用） | 观测项，按模型基线 |
| Token 消耗 | 日 `tokens_in`/`tokens_out`/total（global 与 owner 分布）；每小时增量 | `token_usage_daily` + `llm_calls.created_at` | 报警阈值：日预算 70% / 90% / 100%；单 owner 异常占比 |
| Token 预算拒绝 | `token_budget_exceeded` / `global_token_budget_exceeded` 次数 | 429 访问日志 / worker message.error / 相关 action 日志 | 观测项；全站拒绝触发 P1 |
| 限流分布 | 各 `scope` 拒绝数与 owner/IP 集中度 | `rate_limit_rejected` 日志按 `scope` 聚合 | 单 IP/owner 持续命中告警 |

## 4. 指标清单（名字、类型、标签、含义）

下表是**建议的 OpenTelemetry/Prometheus 指标命名**（`super_atoms_` 前缀）。除“已实现数据源”列外，导出端点尚未实现。标签值必须控制基数：不要把 owner 原始 token、完整 UUID（ticket/project 仅用于日志，不做 metrics label）、URL 完整路径作为标签（用路由模板如 `POST /api/conversations/{conversation_id}/messages`）。

| 指标名 | 类型 | 标签 | 含义 | 现状/来源 |
|---|---|---|---|---|
| `super_atoms_http_requests_total` | counter | `method`, `route`, `status_class`（2xx/4xx/5xx） | HTTP 请求总数 | 设计；数据可从访问日志聚合，中间件可加本地计数 |
| `super_atoms_http_request_duration_seconds` | histogram | `method`, `route` | HTTP 处理时延分布 | 设计；访问日志有 `duration_ms` |
| `super_atoms_http_inflight_requests` | gauge | `method` | 当前在途请求数 | 设计 |
| `super_atoms_rate_limit_rejected_total` | counter | `scope`（api_owner/api_ip/messages_owner/messages_conversation/webhook_endpoint/webhook_ip/sse_connections） | 限流拒绝次数 | 设计；已实现 `rate_limit_rejected` 日志 |
| `super_atoms_rate_limit_remaining` | gauge | `scope` | 可选：低水位观测（按 key 聚合成本高，建议仅采样） | 设计 |
| `super_atoms_sse_connections` | gauge | 无（或 `state`） | 当前 SSE 并发连接数 | 设计；已有 in-process 计数器 `ConcurrencyLimiter.current` |
| `super_atoms_queue_depth` | gauge | `task`（process_inbox/run_ticket_attempt/...） | Procrastinate `todo` job 数 | 设计；可直接查 `procrastinate_jobs` |
| `super_atoms_job_wait_seconds` | histogram | `task` | job 从入队到开始执行耗时 | 设计；Procrastinate 表有 `scheduled_at` 等 |
| `super_atoms_job_duration_seconds` | histogram | `task`, `outcome` | worker 任务执行耗时 | 设计；tasks.py 可加计时日志/埋点 |
| `super_atoms_agent_runs_total` | counter | `agent_key`, `status`（completed/failed/stopped/paused） | Agent run 次数/结果 | 设计；数据在 `project_events`/`assignments` |
| `super_atoms_agent_run_duration_seconds` | histogram | `agent_key` | Agent run 耗时 | 设计；`assignments.started_at/finished_at` |
| `super_atoms_agent_active_runs` | gauge | `scope`（owner/global 汇总，不标 owner） | 当前活跃 run 数 | 设计；`ConcurrencyLimiter.current` 可读 |
| `super_atoms_agent_run_deferred_total` | counter | `scope`（runs_owner/runs_global） | 并发准入延迟重投次数 | 设计；已有 `run_admission_deferred` 日志 |
| `super_atoms_llm_calls_total` | counter | `provider`, `model`, `ok` | LLM 调用次数与失败数 | 设计；`llm_calls` 表 |
| `super_atoms_llm_request_duration_seconds` | histogram | `provider`, `model` | LLM 单次调用时延 | 设计；`llm_calls.latency_ms` |
| `super_atoms_llm_tokens_total` | counter | `provider`, `model`, `direction`（in/out）, `scope`（global/owner 汇总，不标 owner） | token 消耗量 | 设计；`llm_calls` 与 `token_usage_daily` |
| `super_atoms_token_budget_rejections_total` | counter | `scope`（owner_daily_tokens/global_daily_tokens）, `entry`（api/milo/nova/pip/naming） | 预算拒绝次数 | 设计；429 日志与 worker `*_token_budget_blocked` 日志 |
| `super_atoms_token_daily_used` | gauge | `scope`（global/owner 聚合）、`direction` | 当日已用 token（每日 UTC 重置） | 设计；`token_usage_daily` 可直接查询 |
| `super_atoms_token_budget_limit` | gauge | `scope` | 配置的日预算值（便于算使用率） | 设计；来自 Settings/policy |
| `super_atoms_tool_calls_total` | counter | `tool_name`, `ok`, `tool_kind` | 工具调用次数/失败数 | 设计；`tool_calls` 表 |
| `super_atoms_db_pool_checked_out` | gauge | — | SQLAlchemy 连接池占用 | 设计；SQLAlchemy event 可采集 |
| `super_atoms_build_total` | counter | `status` | builder-sandbox 构建/验收结果 | 设计；`builds`/`versions` 表 |

**已实现的可直接查询的 SQL 口径示例**（无需新指标即可做每日/临时观测）：

```sql
-- 当日全站/owner token 用量
SELECT scope, subject, tokens_in, tokens_out, calls, updated_at
FROM token_usage_daily WHERE day = (now() AT TIME ZONE 'UTC')::date ORDER BY scope, tokens_in DESC;

-- 最近 24h LLM 错误率/时延
SELECT provider, model, count(*) AS calls, avg(ok::int) AS success_rate,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM llm_calls WHERE created_at > now() - interval '24 hours' GROUP BY 1,2;

-- 当前队列/活跃工单
SELECT stage, count(*) FROM tickets WHERE created_at > now() - interval '24 hours' GROUP BY stage;
```

## 5. 日志规范

### 已实现的日志格式

`app/core/logging.py` 把每条日志格式化为单行 JSON（stderr）：

```json
{
  "ts": "2026-12-28T12:00:01.234Z",
  "level": "INFO",
  "logger": "super_atoms.http",
  "message": "request completed",
  "request_id": "req_abcdef...",
  "method": "POST",
  "path": "/api/conversations/9d1e.../messages",
  "status_code": 429,
  "duration_ms": 1.234
}
```

- **`request_id`**：`RequestIdMiddleware` 读取/校验入站 `X-Request-Id`（`^[A-Za-z0-9._:-]{1,128}$`），否则生成 `req_<uuid4hex>`；写入 `ContextVar` 与响应头，并在响应体 `request_id` 中保持一致。JSON Formatter 自动把 ContextVar 的 `request_id` 写入每条同请求内日志（包括中间件/异常处理）。worker 侧没有 HTTP 请求时由任务日志字段（`task`、`job_id`、`ticket_id`、`inbox_event_id` 等）做关联；**缺口**：worker 任务没有继承入队时的 `request_id`（设计：在 job kwargs 增加 `request_id` 或 trace context，见 §6）。
- **访问日志**：固定字段 `message="request completed"`、`method`、`path`、`status_code`、`duration_ms`（浮点毫秒）；health/静态资源也会记录（可通过 path 过滤）。
- **worker 任务日志**：`tasks.py` 每个 task 完成时记录 `action=<task>_completed`、`task`、`job_id`、关键业务 ID、`outcome`/`status`。
- **限流日志**（本次新增）：拒绝时 `logger.warning("request rate limited", extra={"action":"rate_limit_rejected","method":...,"path":...,"scope":...,"limit":...,"window_seconds":...,"retry_after_seconds":...})`；不记录 Cookie/IP 明文。
- **Token 预算日志**（本次新增）：`action=token_budget_check_failed`（检查异常 fail-open）、`token_budget_check_slow`（检查 >100ms）、`milo_token_budget_blocked`、`nova_token_budget_blocked`、`run_token_budget_blocked`（worker 拒绝，附 `project_id`/`ticket_id`/`code`）。
- **并发准入日志**（本次新增）：`action=run_admission_deferred`，附 `ticket_id`、`assignment_id`、`scope`、`delay_seconds`。
- **错误日志**：未捕获异常在 `RequestIdMiddleware`/`unhandled_exception_handler` 以 `logger.exception` 输出，带堆栈；堆栈同样经过脱敏。

### 脱敏要求（已实现，新增日志必须遵守）

- `SecretRedactionFilter` 对 `record.msg`、`args`、`__dict__` 额外字段、异常堆栈、`stack_info` 全部做正则替换；`JsonFormatter` 对最终序列化行再做一次 `scrub_secrets`（双保险）。
- 覆盖：`Authorization: Bearer ...`、`api_key/secret/token/password` 赋值、常见环境变量名（`SYSTEM_LLM_API_KEY`、`DEEPSEEK_*`、`COMPOSIO_API_KEY` 等）的**实际值**（从环境变量读取，`len>=6` 且非 true/false/none/null）、`postgres(ql)://user:pass@` 密码、`sk-*`、`AKIA*`、JWT。
- **禁止**写入日志的字段：`sa_owner` Cookie 原值、owner token hash、**明文 API key、DATABASE_URL、完整用户消息/模型 prompt/响应体**（`llm_calls` 不存 prompt/响应；`tool_calls` 参数/结果只存脱敏截断摘要 200 字符）。
- 新增日志字段应使用稳定 `action` 名，便于日志管道聚合；不要把异常 repr 直接拼进 message（用 `exc_info=True` 或 `redact_text`）。
- 错误响应不回显提交的密钥/输入（`validation_exception_handler` 已去掉 pydantic `input` 字段）。

## 6. 分布式追踪（OpenTelemetry 方案，设计未实现）

目标：一次用户请求 → 入队 job → worker 执行 → LLM/工具调用形成可串联的 trace，快速定位“卡在队列、卡在模型、还是限流/预算拒绝”。

**方案**：

1. 引入 `opentelemetry-sdk`、`opentelemetry-instrumentation-fastapi`、`opentelemetry-instrumentation-sqlalchemy`、`opentelemetry-exporter-otlp`；通过 `OTEL_TRACES_EXPORTER=otlp`、`OTEL_EXPORTER_OTLP_ENDPOINT`、`OTEL_SERVICE_NAME=super-atoms-web|super-atoms-worker` 配置。
2. **Span 设计**：
   - `http.request`（FastAPI instrumentation，root）：标签 `http.method`、`http.route`（模板）、`http.status_code`、`request.id`；
   - `ratelimit.check` / 拒绝事件：`ratelimit.scope`、`ratelimit.allowed=false`、`retry_after_s`；
   - `queue.enqueue`：`task.name`、`job.id`、`ticket.id`；通过 Procrastinate job kwargs 注入 W3C `traceparent`（或在 `procrastinate_jobs.args` 增加 `_trace` 字段，需兼容现有参数校验），worker 取出后作为父 context；
   - `worker.job`：`task.name`、`job.id`、`inbox_event_id`/`ticket_id`/`assignment_id`；
   - `agent.run`（Nova/Milo/Pip/Scout）：`agent.key`、`run.id`、`status`、`usage.tokens_in/out`；
   - `llm.call`：`provider`、`model`、`latency_ms`、`tokens_in/out`、`ok`、`error.code`（不记录 prompt/response/密钥）；
   - `tool.call`：`tool.name`、`tool.kind`、`ok`（不记录参数原文）；
   - `db.session`（可选，低采样，避免噪声）。
3. **上下文传播**：
   - web 响应继续返回 `X-Request-Id`，新增可选 `traceparent` 响应头（调试用）；
   - 入队 job 时把 `traceparent` + `request_id` 放进 job 参数/metadata；worker 日志 ContextVar 注入 `trace_id`/`span_id`（JSON Formatter 增加字段）；
   - LLM 调用 span 与 `llm_calls` 行通过 `run_id` 关联（可加 `trace_id` 列或在日志中输出）。
4. **采样与保留**：生产 5%–10% 头部采样 + 对 `status_code>=500`、429、`token_budget_exceeded`、run failed 做尾部/强制保留（需要 collector 支持）；本地测试/开发可 100% 输出到 stdout exporter。
5. **隐私**：trace 属性禁止包含 Cookie、API key、消息正文、owner token hash；仅用内部 UUID 与计数。
6. **落地顺序**：先接入 OTLP 到现有 collector（若有）→ 加 FastAPI + worker 手动 span → 最后接 SQLAlchemy/Procrastinate 自动 instrumentation。落地前需确认部署环境有可用的 OTLP 接收端（当前部署文档未包含 collector）。

## 7. 告警阈值与 runbook 摘要（设计，待接入）

| 告警 | 触发条件（建议） | 级别 | 首要排查 / runbook 摘要 |
|---|---|---|---|
| API 5xx 升高 | 5 分钟 5xx 率 > 5% 或连续 3 个 `internal_error` | P1 | 查 `request completed` 与 `unhandled exception` 日志按 request_id 串联；`GET /health/ready` 看 DB/迁移/系统 Provider；重启/回滚最近发布 SHA |
| API 时延升高 | p95 > 1.5s 持续 10 分钟 | P2 | 区分路由（`path`）与 DB 慢查询/连接池；看 `token_budget_check_slow`；检查 web CPU/内存 limits |
| 队列积压 | `procrastinate_jobs` todo > 50 持续 10 分钟，或最老 job 等待 > 5 分钟 | P1/P2 | 看 worker Pod 存活/日志、`run_admission_deferred` 是否持续（并发上限或单 owner 占满）、LLM 供应商时延/错误率；必要时临时提高 `RATE_LIMIT_MAX_ACTIVE_RUNS_*`（需评估额度）或扩容 worker（需先完成 §limits 多副本路径） |
| Worker run 失败率升高 | 30 分钟 `tickets.outcome='failed'` 占终态 > 30% | P1 | 聚合 `tickets.mandate->error->code` 与 `llm_calls.error`：`provider_auth_failed`/`provider_timeout`/`token_budget_exceeded`/`sandbox`/`eval_failed` 分别处理；auth/key 走 Secret 轮换，配额看 `token_usage_daily`，沙箱看 builder-sandbox 健康 |
| 限流命中激增 | 5 分钟 `rate_limit_rejected` > 100 或单 IP/owner 占比 > 50% | P2 | 看 `scope`：`api_ip` 多为脚本/爬虫（ingress 封禁或调 IP 阈值）；`messages_*` 为刷队列；`sse_connections` 为连接泄漏/多开；确认不是前端轮询回归 |
| Token 预算使用率 | 日用量达预算 70% / 90% / 100%（`token_usage_daily` 对比配置） | P2/P1/P1 | 70% 通知；90% 查 owner 分布与异常大 run；100% 全站进入 `global_token_budget_exceeded` 拒绝，评估调高 `DEMO_GLOBAL_DAILY_TOKEN_BUDGET` 或等 UTC 零点重置；单 owner 100% 定位其项目 policy 或默认预算 |
| LLM 错误率升高 | 5 分钟 `llm_calls.ok=false` 占比 > 10% 或 auth 错误 > 0 | P1 | 查 `llm_calls.error` 与 gateway 状态；确认 `SYSTEM_LLM_API_KEY` 有效（不要在日志/工单贴密钥）；必要时切换 system provider 配置（部署手册流程） |
| 数据库/迁移异常 | `/health/ready` 503 | P0 | 查 PostgreSQL 连接/磁盘；`alembic current` vs head（当前 head 含 `0004_platform_limits`）；不要跳过迁移直接升级镜像 |
| 限流器内存异常 | web 进程 RSS 持续增长 | P2 | 唯一 IP 数过多时滑动窗口 key 增长；检查 ingress 层 IP 限流/封禁；必要时临时 `RATE_LIMIT_ENABLED=false`（仅止血，需配合 ingress 限流） |

## 8. 落地路线（缺口清单）

1. **Metrics 导出**：新增 `/metrics`（内部端口或鉴权）或 OTLP metrics，先把上表“已实现数据源”转成 gauge/counter/histogram；建议优先：HTTP 请求/时延、限流拒绝、队列深度、run 失败/时长、LLM 错误率、token 日用量。
2. **告警接入**：按 §7 阈值落到监控系统（k8s 内暂无 Prometheus/Alertmanager manifest，需要运维补基础设施）。
3. **Tracing**：按 §6 接入 OpenTelemetry + collector；Procrastinate job 透传 trace context。
4. **worker 日志补充 request_id/trace_id**：入队时把 `request_id` 放入 job kwargs（兼容旧 job：可选字段），worker 日志 ContextVar 写入该值。
5. **SQL 观测面板**：基于 §4 SQL 做每日 token/失败率/队列报表（可先用脚本/定时查询，等 metrics 接入后替换）。
