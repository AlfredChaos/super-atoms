# T0 Spike 汇总报告与契约冻结（GATE-T0）

> **日期**：2026-12-28 · **对应 issue**：GitHub #5（GATE-T0）· **Risk**：normal
> **门禁结论**：**GATE-T0 通过**。T0-01..T0-06 全部 6/6 PASS，主方案均可用，**无回退触发**；T0-03 的 sandbox 契约补充已写入 [`docs/api/11-internal-sandbox.md`](../api/11-internal-sandbox.md) §4。
> **范围**：汇总六份 T0 spike 的结论、关键实测、S0/S1 实施约束、回退方案与未验证项，并冻结 `plan.md` §4.2 的八项契约。本报告不修改 `spikes/` 与各 `docs/implementation/spikes/T0-*.md` 原文。

## 0. Executive summary

### 0.1 六项 GO / 约束一览

| 切片 | Issue | 结论 | 关键约束（摘要） | 原始报告 |
|---|---|---|---|---|
| **T0-01** Agno 运行时 | ALF-353 | **GO（带约束）** | P0 只用 Agno SDK 执行层，不公网暴露 AgentOS REST；HITL 走 `continue_run(run_id=...)`；`output_schema` 外层强校验；Skills `scripts/` 双层禁用；Agno 独立 schema `agno` | [`spikes/T0-01.md`](spikes/T0-01.md) |
| **T0-02** Procrastinate + Alembic | ALF-354 | **GO（带 3 条前置约束）** | `apply_schema` 存在性检查 + advisory lock；Alembic 过滤 `procrastinate_*`；业务幂等靠唯一约束，不靠 `queueing_lock` | [`spikes/T0-02.md`](spikes/T0-02.md) |
| **T0-03** builder-sandbox | GitHub #1 | **GO** | 独立 stateless HTTP 服务；错误落点/verify 条目/白名单/limits 已冻结在 [`docs/api/11`](../api/11-internal-sandbox.md) §4 | [`spikes/T0-03.md`](spikes/T0-03.md) |
| **T0-04** Bangkok 基建 | GitHub #2 | **GO** | 单级通配子域可用、两级不可用；namespace `super-atoms`；共享 PVC 单节点可用但无备份；SRE 待建 DB 与应用 Secret | [`spikes/T0-04.md`](spikes/T0-04.md) |
| **T0-05** Provider / MCP / Asset | GitHub #3 | **GO（mock/本地路径）** | Provider 解析失败不回退；全局日志脱敏；MCP 显式 `close()`；资产路径/MIME/内容嗅探；真实 Composio/OAuth 验收阶段补 | [`spikes/T0-05.md`](spikes/T0-05.md) |
| **T0-06** 前端开源栈 | GitHub #4 | **GO** | 版本 pin 冻结；shadcn 4.24 AI Elements 为“原语 + 模式”；TS7 无 `baseUrl`；懒加载与 SSE fetch 流方案确定 | [`spikes/T0-06.md`](spikes/T0-06.md) |
| **GATE-T0** 契约冻结 | GitHub #5 | **通过** | 八项契约逐项冻结（见 §2）；回退方案保留但不触发 | 本报告 |

### 0.2 主方案与回退一览

| 切片 | 主方案（已验证） | 预置回退 | 触发条件 | 契约影响 |
|---|---|---|---|---|
| T0-01 | Agno 3.3.6 SDK 执行层 + PostgreSQL 持久化 | **SDK-only 自管 requirement**（同一 `agent_runtime` 门面与领域表） | HITL 跨重启失败 / requirement 行为变化 / 事件不完整 | API、DB、SSE 契约不变；只替换 `continue_run` seam |
| T0-02 | Procrastinate 3.12.0 + Alembic 共存 | 自建 `FOR UPDATE SKIP LOCKED` worker | 队列阻塞或运维风险不可接受 | 任务名/参数/幂等语义不变；仅 `app/worker` 内部替换 |
| T0-03 | 独立 `builder-sandbox` stateless HTTP | 回退 A：worker 无密钥子进程；回退 B：静态多文件无构建 | A：Deployment/镜像未就绪；B：Vite 构建/页面验证彻底阻塞 | A 复用同一 JSON 契约；B 失去构建与白名单，降级写入文档 |
| T0-04 | 单级通配子域 + IngressClass `nginx` | 主域 `/s/<slug>` + iframe sandbox（安全降级） | 通配 TLS/Ingress 不可用 | Host 路由分支、发布 URL 形态变化；atomsdb 存储受限并写明 |
| T0-05 | Provider Registry + Agno MCPTools + `LocalDirAssetStore` | 固定 DeepSeek 适配；MCP 改官方 SDK 或关闭连接器；资产单副本本地 | 适配器依赖冲突 / Composio 验收延期 / 共享卷不可用 | 接口与返回结构不变；mock 标 `is_mock=true` |
| T0-06 | Vite 8 + React 19 + shadcn 4.24 + `@xyflow/react` + `open-bot-avatar` + CodeMirror + fetch SSE | AI Elements→assistant-ui external store 或自建；Canvas→列表；Avatar→`renderAvatarSvg`；SSE→原生 `EventSource` | 上游不兼容 / 性能不达标 | 卡片 schema、API、SSE 信封、Canvas 数据模型不变 |

## 1. 逐项关键结论与实施约束

### 1.1 T0-01 · Agno 运行时（ALF-353）

**结论**：Agno `3.3.6`（约束 `agno>=3.3.6,<3.4`）可作为执行层。`requires_confirmation` 暂停态持久化到 PostgreSQL，杀进程（`kill -9`）后新进程可恢复同一 run，事件序列完整；重复回答由领域表原子 claim 幂等拦截。原始报告：[`spikes/T0-01.md`](spikes/T0-01.md)。

**关键实测（2026-12-28，本地 macOS arm64 / Python 3.13.7 / PostgreSQL 16.16）**

- `run_all.sh` 全量验收 21–66 s（含 3 条 DeepSeek 调用，随网络/模型延迟波动；单次样本，不等于 p50/p95）。
- HITL：暂停 → `kill -9` → 新进程 `continue_run` 成功，同一 `run_id` 由 `PAUSED` 原位更新为 `COMPLETED`，`events_added=19`，`tool_calls=1`，SSE 回放 25 条事件含 `RunPaused → RunContinued → ToolCallStarted → ToolCallCompleted`。
- 幂等：首次 `approve` 成功；重复同一 `approve` 返回 `idempotent=true` 且不重复调用 `continue_run`；提交不同答案 `deny` 返回 HTTP 409 `request_already_answered`。
- 结构化输出：`deepseek-chat` + `use_json_mode=True` 返回 `MiloDecision` 实例，实测 0.83–1.07 s/次；stub 返回非法 JSON 或违反 schema 时 Agno 静默返回 `RunStatus.completed` + `str`，外层校验抛出 `StructuredOutputError`。
- 迁移：`public` 5 张领域表，`agno` schema 18 张 `agno_*` 表，0 表名重叠；`alembic check` 报告无漂移；重复 `alembic upgrade head` 幂等。
- 环境版本：`agno==3.3.6`、FastAPI 0.169.1、Starlette 1.11.2、Uvicorn 0.58.0、SQLAlchemy 2.1.10、psycopg 3.3.11、Alembic 1.20.1、pydantic 2.14.4、openai 3.76.1；PostgreSQL 16.16 本地一次性集群（未用 Docker）。

**S0/S1 实施约束（冻结）**

| 主题 | 约束 | 落点 |
|---|---|---|
| 执行层边界 | P0 采用 **Agno SDK 执行层**（`Agent`、tools、`Skills + LocalSkills`、`output_schema`、sessions/runs、HITL `continue_run`），全部经 `app/agent_runtime` 收口；**不公网暴露 AgentOS REST 路由**。AgentOS 3.3.6 默认 `authorization=False`，一次 `get_app()` 注册 **119 条 OpenAPI 路径**，包含 `/agents/{id}/runs`、`/databases/{db_id}/migrate`、`/approvals` 等写/迁移端点，且自带 `/health` 冲突。调试期若需挂载，只挂内网/鉴权之后；使用 `base_app` 必须 `on_route_conflict="preserve_base_app"` 才保留自定义路由。`docs_enabled=False` 会同时移除共享 `base_app` 的 `/docs`、`/redoc`、`/openapi.json`。 | S0-01、S1-03 |
| HITL 恢复 | 跨进程恢复统一调用 `continue_run(run_id=..., session_id=..., user_id=..., requirements=[req])`；**不要**传从 DB 加载的 `run_response` + `requirements`（实测判 rejected、`tool_calls=0`，因反序列化的 `tools` 与 `requirements[].tool_execution` 不同步）。`user_id` 绑定 owner（`sa_owner`）并在恢复时复用。不要依赖强制 `tool_choice`；若使用，恢复前临时置 `None` 并在 `finally` 还原。拒绝路径 `req.reject(note)` 后走同一恢复流程并记录 decision。 | S1-03 |
| 回答幂等 | 领域 `requests` 用原子 claim：`UPDATE ... WHERE status='pending' RETURNING`；同 action 重复返回 200 `idempotent:true` 且不再调用 `continue_run`；不同 action 返回 409 `request_already_answered`；过期 410 `request_expired`。`requests.id` 可等于 Agno `requirement.id`，或另存 `requirement_id`；`requirement_id` 不出现在公开 API 响应。S1-02 补并发测试（两个请求同时到达仅一个拿到 claim）。 | S1-02、S1-03 |
| 结构化输出 | DeepSeek 必须设置 `use_json_mode=True`（`DeepSeek.supports_native_structured_outputs=False`，不能依赖原生 json_schema）。Agno 对 `output_schema` 解析失败会静默返回 `RunStatus.completed` + 原始 `str`；`agent_runtime` 外层必须强校验并抛 `StructuredOutputError`，失败写 `system_problem` 卡并置消息失败，不把原始字符串交给领域层。 | S1-03、S1-04 |
| Skills 隔离 | Agno 默认允许 `Skills._get_skill_script(execute=True)` 执行 `scripts/` 脚本（实测执行）。物化阶段必须剔除 `scripts/`，并用 `SafeSkills` 子类对 `execute=True` 一律拒绝（双层防线）。系统提示只注入元数据，正文经 `get_skill_instructions` 按需加载；run 级临时目录在结束后清理。 | S1-03 |
| DB schema 与迁移 | Agno `PostgresDb` 显式 `db_schema="agno"`（不传时默认 `ai` schema）。Alembic `include_object`/`include_name` 排除 `agno_*` 表、`alembic_version` 与非 `public` schema；未过滤时不得对含 Agno 表的库跑 autogenerate。启动顺序：先 `alembic upgrade head` 建领域表，再启动 Web/Worker 让 Agno 惰性建表；升级 Agno 单独核对 `agno_schema_versions`，不混用 Alembic。 | S0-01、S1-01 |
| 动态 Agent 与缓存 | 缓存键 = `agent_id + revision + canonical_json(model_config) + sorted(tools_whitelist) + skills_hash`（SHA-256 五元组），并纳入 **owner/project 隔离维度**（或保证 key 已含这些维度）。`agent.updated` 使 `revision += 1` 让旧键失效；白名单外工具直接拒绝（`tool_not_whitelisted`）。进行中的 Ticket 持有旧 Agent 快照直到下次 run。 | S1-03 |
| 遥测与关闭项 | 强制 `AGNO_TELEMETRY=false`（import agno 前设置）与 `telemetry=False`；不启用 `a2a_interface`、Agno scheduler / job queue / MCP server、CompanyOS、Super Agent。 | S0-01、S1-03 |

**回退**：若 HITL `continue_run` 跨重启失败、requirement 字段/行为变化或事件不完整，首选回退 **SDK-only 自管 requirement**——保留 `app/agent_runtime` 门面（factory/dispatch/events/hitl）与全部领域表/API 契约，`requests` 扩展保存暂停时 tool call id、tool name、args、session/run 映射与 decision，由 worker 重建工具调用继续执行；对外 `requests.respond` 幂等语义与卡片状态机不变。若 AgentOS 完全不兼容，只关闭 AgentOS 路由（本轮已不启用）。本回退未触发。

**未验证 / 延后**：`requires_user_input` 暂停路径（S1-03）；`stop/cancel`（S1-02/S1-03）；并发重复回答压测（S1-02）；AgentOS 鉴权（P0 不暴露）；实时 SSE 长连接尾随（S1-02）；远程 GitHub 技能抓取/安装（W2）；K8s 多副本首次 DDL 并发；telemetry 无出站抓包确认；`approval_type`/`agno_approvals` 行写入；DeepSeek 延迟分布。

### 1.2 T0-02 · Procrastinate + Alembic（ALF-354）

**结论**：**Go，有条件通过**。Procrastinate 3.12.0 与 Alembic 1.20.1 可共存于同一 PostgreSQL 数据库，任务执行、重试、锁、周期扫描、重复投递幂等与优雅退出均通过实测；进入 S0-01 前落实三条前置约束。原始报告：[`spikes/T0-02.md`](spikes/T0-02.md)。

**关键实测（2026-12-28，本地 macOS arm64 / Python 3.13.7 / PostgreSQL 16.16；单次/两次运行，不代表生产吞吐）**

- 版本：Procrastinate 3.12.0、Alembic 1.20.1、SQLAlchemy 2.1.10、psycopg 3.3.11、pytest 9.2.0、croniter 8.0.1。
- 空库 `setup`（Alembic + Procrastinate schema）0.33 s；重复 `setup` 0.36 s（`procrastinate: already-present`）；`alembic check` 无漂移；验收全套 `pytest` 10.58–11.60 s（5 用例，两次运行）。
- 重试：`process_inbox` 第 1 次失败，1 秒后重试成功；`run_eval` 重试耗尽转 `failed`，`procrastinate_jobs.attempts=2`。
- 锁：同一 `build:<version_id>` 串行、不同锁并发；`ordered` 模式重试等待中的任务占锁。
- 周期：两个 worker 并发，2.15–2.25 s 内触发 2 次，每个时间槽 1 条任务；跨副本去重靠 `procrastinate_periodic_defers` 唯一约束 `(task_name, periodic_id, defer_timestamp)` + `ON CONFLICT DO NOTHING`，无需选主。
- 优雅退出：运行中任务收到 `SIGTERM` 后等待 1.97–1.98 s 完成并退出码 0；空闲退出码 0；`procrastinate_workers` 无残留。

**S0/S1 实施约束（冻结）**

| 主题 | 约束 | 落点 |
|---|---|---|
| schema 安装 | `schema_manager.apply_schema()` / `procrastinate schema --apply` **不可重复执行**（第二次因 `CREATE TYPE` 报 `ConnectorException`）。部署脚本须先检查 `procrastinate_jobs` 是否存在，并在 advisory lock 下安装（沿用 spike 的 `python -m app.db setup` 形态）。数据库角色需创建表、类型、函数与触发器权限；无权限时由迁移账号执行。 | S0-01、S0-04 |
| Alembic 过滤 | Procrastinate 表默认装在连接 `search_path` 首个 schema（通常 `public`），与 Alembic 同 schema；`alembic/env.py` 须用 `include_name` 排除 `procrastinate_*` 表，否则 autogenerate 会生成删除 4 张表及 9 个索引的迁移。采用“`public` + Alembic 过滤”；独立 schema（`search_path`）备选未实测。 | S0-01 |
| 幂等 | Procrastinate 是至少一次投递；`queueing_lock` 只在 `todo` 状态去重，任务完成后可再次投递，**不能替代业务唯一约束/幂等键**。业务副作用必须靠自有唯一约束 + `ON CONFLICT DO NOTHING` 保证只发生一次（`inbox_events.dedupe_key`、`tickets` 唯一约束、`builds` 幂等键 `(version_id, build_id)` 等）。任务锁只防并发、不防重复顺序执行。 | S0-01、S1-02、S1-05 |
| 副本与周期 | worker 可水平扩任意副本，无需选主；周期任务跨副本去重依赖 `procrastinate_periodic_defers` 唯一约束。每个 worker 启动时补齐最近一个已到期时间槽（默认 `max_delay=600` 秒内），启动后可能立即执行一次。Procrastinate cron 为 6 字段（秒在第 6 列）；生产周期扫描用 5 字段 `* * * * *`（默认 UTC，可用 `tzinfo`）。 | S0-01、S1-02、W2-03 |
| 优雅退出与 K8s | worker 收到 `SIGTERM` 等待正在执行的任务完成；K8s `terminationGracePeriodSeconds` 若短于任务时长会下发 `SIGKILL`，至少一次投递会在重启后重试，因此副作用须幂等。`WORKER_SHUTDOWN_GRACE_SECONDS` 应略小于 `terminationGracePeriodSeconds`；超长任务应拆分并 checkpoint。 | S0-04、S0-01 |
| 同镜像与连接池 | API 与 worker 共用镜像、不同启动命令（Web 入口 vs `python -m app.worker`）。worker 不暴露 HTTP 端口，不挂 Ingress/Service，独立 Deployment。API 只 defer 任务、不执行任务；Procrastinate `App` 在 API 进程内单例持有连接池（FastAPI lifespan 打开/关闭）。任务连接池 `max_size` 应 ≥ 单副本并发 + 控制/心跳余量。 | S0-01、S0-04 |
| 迁移发布顺序 | 滚动发布前以一次性 Job/initContainer 执行 Alembic 迁移与 Procrastinate schema 安装，并加 advisory lock 防并发；先迁移，再启动新版本 API/worker。 | S0-04 |

**回退**：退回自建 `FOR UPDATE SKIP LOCKED` 轻量 worker（约 150–250 行），保持任务名（`process_inbox`、`run_ticket_attempt`、`build_version`、`run_eval`、`dispatch_outbox`、`watchdog_tick`、`schedule_scan`）、任务参数、幂等键/唯一约束、至少一次 + 重试语义、`python -m app.worker` 入口不变，只替换 `app/worker` 内部实现；代价是失去 LISTEN/NOTIFY 低延迟（改 1 秒级轮询）与自行维护重试退避、锁、心跳与可观测性。本回退未触发。

**未验证 / 延后**：Procrastinate schema 从 3.12.x 升级到后续版本的迁移流程；独立 schema `search_path` 方案；高并发/长时间运行/数据库重启断连恢复；K8s 副本扩缩与 `terminationGracePeriodSeconds` 行为（S0-04）；动态定时 `schedules` 扫描与 `croniter` 到期计算（S1/W2-03）；吞吐基准。

### 1.3 T0-03 · builder-sandbox（GitHub #1）

**结论**：**通过（GO）**。离线 Vite + React + TypeScript 多文件构建与无头 Chromium 页面验证可行，`docs/api/11` 的 stateless HTTP 契约已用真实 HTTP 请求跑通并冻结细节；验收脚本 42 项全部通过（0 失败）。原始报告：[`spikes/T0-03.md`](spikes/T0-03.md)；契约补充：[`docs/api/11`](../api/11-internal-sandbox.md) §4。

**关键实测（2026-12-28，Apple M2 / macOS arm64，单机样本）**

| 指标 | 实测值 |
|---|---|
| Node / npm | v26.8.1 / 11.19.0 |
| spike 依赖 / 浏览器 | `playwright-core@1.63.0`；Chrome for Testing 159.0.8154.6（headless） |
| 模板依赖 | `react` 19.3.1、`react-dom` 19.3.1、`vite` 8.4.6、`typescript` 7.1.2、`@vitejs/plugin-react` 6.4.0 |
| `npm install --offline --ignore-scripts`（27 包，暖缓存） | 0.67–0.78 s |
| `npm run build`（`tsc -b && vite build`） | 0.41–0.54 s |
| 构建总耗时 `build.duration_ms` | 1.0–1.3 s |
| Playwright 页面验证 | 1.0–1.1 s（首次冷启动 2.76 s） |
| 构建 + 验证端到端 | 2.1–2.4 s（首次冷启动 3.88 s） |
| 示例 dist / 截图 | 8 文件 / 253,044 字节；PNG 46,056 字节（上限 1 MB） |
| 离线 npm 缓存 / Chromium | 缓存 195,785,173 字节（约 187 MiB）；Chromium 377 MB（完整）/ 207 MB（headless shell） |
| 全量验收脚本 | 约 20–24 s（10 次完整构建 + 1 次超时中止） |

**S0/S1 实施约束（冻结，详见 `docs/api/11` §4）**

- **错误落点**：请求级预检错误返回 HTTP 4xx，body `{"error":{"code","message","details"?},"request_id": string|null}`：400 `bad_request`、413 `limits_exceeded`、422 `path_invalid` / `dependency_not_allowed`。构建阶段失败（`build_failed`、`timeout`、构建后 dist 超限 `limits_exceeded`）返回 **HTTP 200**、`status:"failed"`、`build.status:"failed"`、`build.error:{code,message,details}`、`dist:null`、`verify:null`、顶层 `error:null`。页面验证硬错误返回 **HTTP 200**、`status:"failed"`、`build.status:"passed"`、`verify` 完整返回、顶层 `error:{code:"verify_failed",message,details:{console_errors,page_errors,failed_requests}}`（数字为计数）。沙箱内部错误返回 HTTP 500 `internal_error`。
- **超时**：`timeout_ms` 覆盖沙箱内 `npm install --offline --ignore-scripts` + `npm run build`；页面验证有独立固定 30 s 上限，不占用 `timeout_ms`。worker/网关侧整体超时与 504 仍按前文规则判定。
- **verify 条目形态**：`console_errors[]` `{type:"error", text, location}`；`page_errors[]` `{message, stack|null}`（去掉本地 URL 前缀）；`failed_requests[]` `{url, method, failure}`（`HTTP <status>`、`blocked_external_network` 或浏览器错误文本；本地 URL 只保留 path）；`dom` `{title, text_excerpt}`（`text_excerpt` 最长 500 字符）；验证期间阻止所有非 `127.0.0.1`/`localhost` 请求并记入 `failed_requests`。`screenshot_png_base64` 仅在 `options.capture_screenshot:true` 且 `status:"passed"` 时返回；PNG 超过 1 MB 置 `null`，不判失败。响应不出现临时目录、缓存路径或环境变量；`build.log` 中工作目录替换为 `<workdir>`、缓存目录替换为 `<npm-cache>`。
- **请求校验与白名单**：`entry_file` 在 P0 固定 `index.html`；`files` 必须含 `package.json` 与 `index.html`，构建产物必须含 `dist/index.html`。`files` 路径拒绝绝对路径、`.`、`..`、反斜杠、控制字符、空段、隐藏段、`node_modules/`、`dist/`；`public/assets/...` 只能经 `assets` 数组提交，解码字节计入 `max_assets_bytes`。`package.json` 依赖必须在白名单内，版本 specifier 只接受简单 semver，拒绝 `npm:` alias、git/file/http URL、dist-tag、`workspaces`、`overrides`、`resolutions`、`bundleDependencies`/`bundledDependencies`；`scripts` 被忽略并重写为固定 `{dev:"vite", build:"tsc -b && vite build", preview:"vite preview"}`。源文件裸 import 扫描为尽力而为，离线安装与 Vite 构建是第二道防线。
- **冻结白名单**：`react`、`react-dom`、`vite`、`@vitejs/plugin-react`、`typescript`、`@types/react`、`@types/react-dom`、`@types/node`、`tailwindcss`、`@tailwindcss/vite`、`postcss`、`autoprefixer`、`lucide-react`、`clsx`。离线缓存应包含白名单全部依赖；缺失时 `npm install --offline` 失败并返回 `build_failed`（`details.stage:"install"`）。
- **limits 默认值**：`max_files=200`、`max_source_bytes=2,097,152`（2 MB）、`max_dist_bytes=10,485,760`（10 MB）、`max_dist_files=500`、`timeout_ms=120000`、`max_assets_bytes=20,971,520`（20 MB）、`max_assets=30`、请求体上限 `41,943,040` 字节（40 MB）；`limits` 取 `min(request, server_default)`；dist 文件数与总大小在构建后收集产物时校验。
- **隔离与安全**：独立 Deployment，无 DB / 无业务密钥 / 无外网；NetworkPolicy 只允许 Worker → sandbox；非 root；子进程环境仅最小变量；`--ignore-scripts`；响应日志/堆栈去临时路径与端口；dist 拒绝符号链接；临时目录每请求新建并清理；截图不入 PostgreSQL 大字段。

**回退**：主方案 GO，独立 stateless `builder-sandbox`。若 S0 窗口内 builder Deployment/镜像未就绪，先走 **回退 A**（worker 容器内无密钥子进程执行同一构建/验证逻辑，复用 `docs/api/11` JSON 契约，契约与 DB 写入路径不变，但镜像变大、资源竞争且无独立网络边界）；若 Vite 构建/页面验证彻底阻塞，再走 **回退 B**（静态多文件无构建 `index.html` + `styles.css` + `app.js`，`versions.files` 直接作为 dist，`builds` 记 passed 但不运行 npm，页面验证可退化为 Chromium 静态加载）；回退 B 的降级应写入文档。本回退未触发。

**S0-03 待办**：在目标 Linux 容器与非 root/只读根/cgroup 限制下复跑同一验收脚本（`vite@8`/`typescript@7` 含平台原生二进制）；镜像构建时对白名单全部依赖预热离线缓存；补慢构建（`tsc`/`vite` 阶段）超时样本与 2–4 并发压测；实际分配验证 40 MB 请求体默认上限；评估 headless shell 与镜像体积、截图压缩/缩略图；与 worker 对齐 `builds.log` 长度（当前截断 256 KB）；前端技术栈确定后一次性评审白名单（当前未含 shadcn 复制组件可能需要的 Radix/`cn` 等包）。

### 1.4 T0-04 · Bangkok 基建（GitHub #2）

**结论**：**通过（无阻塞）**。Bangkok k3s 可直接承接 S0-04：IngressClass `nginx` + Cloudflare 代理 + Cloudflare Origin 通配证书 `*.alfred-develop.online` 已验证三类 Host HTTPS 200、按 Host 返回不同内容、`/health/live` 可达；通配证书只覆盖一级子域，两级子域不可用；现有 `infra/postgres`（PostgreSQL 16.14，pgvector）可从新 namespace 连接并建库；`local-path` PVC 在单节点上可被 Web/Worker 两 Pod 共享 `DATA_DIR`，但它是节点本地 RWO、回收策略 `Delete`、无自动备份。原始报告：[`spikes/T0-04.md`](spikes/T0-04.md)。

**关键实测（2026-12-28；集群实测 UTC 2026-12-27 21:1x–21:2x）**

- 访问方式：集群经 SSH 主机 `bangkok` 访问，`~/.kube/config` 不复制到本机或仓库；k3s v1.35.5+k3s1，单节点 `vm-0-4-ubuntu`；集群无 Helm，S0-04 用 `kubectl apply -f`/Kustomize。
- Ingress：`ingress-nginx/ingress-nginx-controller` v1.12.1，IngressClass `nginx`，hostPort 80/443；Cloudflare 托管 `alfred-develop.online`；源站证书 Secret 命名 `cloudflare-origin-tls`，SAN `*.alfred-develop.online, alfred-develop.online`，有效期至 2041-05-22。
- 三类 Host 实测 HTTPS 200（`tls_verify=0`）：`super-atoms.alfred-develop.online`、`hello.alfred-develop.online`、`pv-test.alfred-develop.online`；三者 `/health/live` 均 200；HTTP 返回 301 → HTTPS。一级任意子域命中 `*.alfred-develop.online` 通配 Ingress 规则并转发到 Web Service（应用层需按 Host 动态路由）；两级子域 `a.b.alfred-develop.online` 边缘 TLS 握手失败（SSL alert 40），源站返回 Fake Certificate，不可用。
- 探针约束：Pod `readinessProbe`/`livenessProbe` 默认 `Host` 为 Pod IP，会命中 `default_server` 404；应在探针加 `httpHeaders: [{name: Host, value: super-atoms.alfred-develop.online}]`，或让 `default_server` 的 `/health/live` 返回 200（spike 采用前者）。
- PostgreSQL：`postgres.infra.svc.cluster.local:5432`（Service `infra/postgres`，ClusterIP），PostgreSQL 16.14（`pgvector/pgvector:pg16`，StatefulSet `postgres-0`，limit 1 CPU / 1Gi，单实例无 HA）；外部 NodePort `31522` 存在但业务只用集群内 DNS。实测可从 `super-atoms` Job 连接、建/删临时库；可用扩展 `pgcrypto 1.3`、`uuid-ossp 1.1`、`vector 0.8.2`；**尚无 `super_atoms` 库**。
- PVC：`local-path`（`WaitForFirstConsumer`、RWO），PV 位于节点 `/var/lib/rancher/k3s/storage/`，回收策略 `Delete`；实测 `hello-web` 与 `hello-worker-sim` 同时挂载同一 PVC 共享 `/data`，公网 HTTPS 能读回 worker 写入的文件。节点 `/dev/vda2` 118G，可用 41G；无 CronJob 备份。
- 集群残留：`super-atoms` namespace 内留有 spike 的 `hello-web`/`hello-worker-sim` Deployment、Service、Ingress、ConfigMap `hello-web-conf`、PVC `hello-data`、TLS Secret；S0-04 应复用或清理（清理命令会删除 PVC 及数据）。

**S0/S1 实施约束（冻结）**

| 主题 | 约束 |
|---|---|
| 集群访问与 namespace | 经 SSH `bangkok` 操作 k3s；kubeconfig 不复制到本机/仓库/日志；业务资源放 namespace `super-atoms`（已创建）。 |
| Ingress / TLS | IngressClass `nginx`；TLS Secret `super-atoms/cloudflare-origin-tls`（键 `tls.crt`/`tls.key`）；单级通配 `*.alfred-develop.online`，**禁止两级子域方案**；可用单条 `*.alfred-develop.online` Ingress 规则把一级子域全部转入 Web Service，由应用按 Host 分流（S1-06），无需为每个 slug 动态建 Ingress。SSE 场景 Ingress 注解：`proxy-buffering: "off"`、`proxy-http-version: "1.1"`、`proxy-read-timeout`/`proxy-send-timeout: "3600"`、`proxy-body-size: 50m`、`ssl-redirect: "true"`。 |
| 数据库 | 集群内 `postgres.infra.svc.cluster.local:5432`，PostgreSQL 16.14；SRE 应建专用库 `super_atoms` 与专用角色；不要在业务 Pod 挂 `infra/postgres-credentials`。业务 Secret `super-atoms/db-credentials`，键 `DATABASE_URL`（`postgresql://<user>:<pass>@postgres.infra.svc.cluster.local:5432/super_atoms`），只挂 Web/Worker。 |
| 系统 Provider / Secret | Secret `super-atoms/llm-credentials`，键 `SYSTEM_LLM_API_KEY`（当前集群无任何 `SYSTEM_LLM_*` / `DEEPSEEK` Secret，需 SRE 创建）；ConfigMap `super-atoms/web-config` 含 `SYSTEM_LLM_ADAPTER`、`SYSTEM_LLM_MODEL`、`SYSTEM_LLM_BASE_URL`（可选）、`PUBLIC_BASE_URL=https://super-atoms.alfred-develop.online`、`DATA_DIR=/data`、`ASSET_STORE=local`、`AGNO_TELEMETRY=false`、`DEMO_TOOLS_ENABLED=false`、`PUBLIC_WILDCARD_BASE=alfred-develop.online`（字段名以 S0-01 实现为准）。`SYSTEM_LLM_*` 启动/迁移 seed 为 `provider_configs(scope=system,is_default=true)`；真实 key 不落库；缺失时 `/health/ready` 应返回 503 `provider_not_configured`（S1-01）。 |
| `DATA_DIR` PVC | P0 用共享 `DATA_DIR` PVC：`storageClassName: local-path`、RWO、Web/Worker 同挂 `/data`；单节点成立，**跨节点不可共享**；回收策略 `Delete`，删 PVC 即删数据；无自动备份，备份必须同时覆盖 PostgreSQL 与 PVC 目录（`/var/lib/rancher/k3s/storage/pvc-..._super-atoms_...`）；需容量/清理策略（单文件 25 MB 上限由应用层约束）。 |
| 镜像与部署 | 镜像 `ghcr.io/alfredchaos/super-atoms-web:<sha>`、`ghcr.io/alfredchaos/super-atoms-sandbox:<sha>`（worker 与 web 同镜像、不同 command）；commit SHA 作 tag 保留上一版；若 GHCR package 私有，S0-04 需建 `imagePullSecret`（如 `ghcr-pull`）；节点无 Helm，用 `kubectl apply -f`/Kustomize。 |
| 备份与 SRE 交接 | SRE 待建：`super-atoms/db-credentials`、`super-atoms/llm-credentials`、`super-atoms/web-config`、PostgreSQL 定时 `pg_dump` 备份（当前无 CronJob）、`DATA_DIR` 备份；sha 镜像推送与冒烟；探针 Host 头；确认 NodePort `31522` 防火墙策略。 |

**回退**：若通配子域 TLS/Ingress 不可用，切换为主域 `https://super-atoms.alfred-develop.online/s/<slug>/`（预览 `/s/pv-<shortid>/`）；发布 URL 生成器改 path；Ingress 只需保留主域规则；前端 iframe 加 `sandbox` 且**移除 `allow-same-origin`**（安全降级：与工作台同源风险被沙箱化），`window.atomsdb` 在无 `allow-same-origin` 时退化为内存态或禁用持久化，须在文档/演示中写明；`sa_owner` Cookie 与同源存储隔离失效的风险须接受并记录。本次实测通配可用，回退未触发。

**未验证 / 延后**：Cloudflare 后台 SSL/TLS 模式为 Full(strict) 属 `[推断]`（未读 CF 配置）；业务镜像从 GHCR 拉取未实测（仅确认凭据与现有 GHCR 镜像可运行）；Cloudflare 边缘证书自动续期未验证（当前到期 2027-02-16）；多节点 PVC 共享未验证；无压测/并发；NodePort 防火墙策略；`super_atoms` 库/角色/Secret 尚未创建（S0-04/S1-01）。

### 1.5 T0-05 · Provider Registry + mock MCP + 本地资产存储（GitHub #3）

**结论**：**通过（mock/本地路径）**。Provider 解析、mock MCP、`LocalDirAssetStore` 三条适配路径按 mock/本地方式跑通；91 个 pytest 用例通过，无真实 API key 写入仓库。真实 Composio/OAuth、真实 AIGC 标 `[未验证]`，验收阶段补；真实 DeepSeek 由 T0-01 实调用验证（见下）。原始报告：[`spikes/T0-05.md`](spikes/T0-05.md)。

**关键实测（本机 loopback mock，版本 Python 3.13.7 / Agno 3.3.6 / mcp 2.4.1 / FastMCP 4.2.11 / openai 3.76.1 / pydantic 2.14.4 / pytest 9.2.0）**

- Provider 解析矩阵 12 条（4 成功 / 8 明确失败）：Agent 显式配置（owner/system）→ owner 默认 → system 默认；`provider_not_configured`、`not_found`（含跨 owner，统一文案不泄露存在性）、`disabled`、`capability_missing` 全部直接报错，不回退。
- `OpenAILike` 与 Agno 原生 `DeepSeek` 各跑通一次本地 mock 调用；`test_connection` 遇到 401 回显 dummy key 时结果与 stdout/stderr 均脱敏，不含密钥。
- Mock MCP：6 个服务端工具、`include_tools` 白名单仅暴露 1 个、`tools/call` 成功并产生 1 条审计记录（敏感参数 `<redacted>`、结果摘要 200 字符截断）、`header_provider` 连接与 run 各调用 1 次、无 grant/全部禁用时构造 0 个 `MCPTools`、显式 connect 后 `try/finally close()` 释放。
- `LocalDirAssetStore`：16 条路径穿越全拒、3 类 symlink 逃逸全拒、10 个非白名单 MIME 全拒、5 个伪装 SVG/HTML/脚本全拒、项目前缀隔离、原子写 `0600`、默认单文件 25 MB。
- 记录形状：`llm_calls` 含 `provider_config_id, adapter, model, source, capabilities, required_capabilities, ok, latency_ms, run_id, error`，无 key；`tool_calls` 审计含 `run_id/session_id/ticket_id/agent_definition_id/connector_account_id/toolkit/tool_name/tool_kind/mock/arguments_summary/decision/approved_by/ok/error_summary/result_summary`。

**S0/S1 实施约束（冻结）**

| 主题 | 约束 |
|---|---|
| Provider 解析 | 固定顺序：① Agent 显式 `model_config.provider_config_id` → ② owner 该 `kind` 默认 → ③ system 该 `kind` 默认 → ④ 仍无则 `provider_not_configured`。任何一步选定后失败直接报错，**不回退**下一层，不静默换模型。错误分类冻结：`provider_not_configured`、`provider_not_found`、`provider_disabled`、`provider_capability_missing`、`provider_config_invalid`、`provider_key_missing`、`provider_dependency_missing`、`provider_adapter_unsupported`、`provider_auth_failed`/`provider_connection_failed`/`provider_timeout`。`test_connection` 返回 `ok:false` 不抛 5xx。 |
| 能力校验 | `provider_configs` 存能力声明；LLM：`tool_calling`、`structured_output`、`streaming`、`vision`；Media：`image`、`video`。系统默认 LLM 前三项须 `true`。S1-03 冻结调用方最低能力：Milo/Pip 至少 `structured_output`，Nova/Scout 至少 `tool_calling`；使用流式时再加 `streaming`。解析器不假设默认能力。 |
| Seeding 与 key 引用 | system 种子：`sys_deepseek`（`deepseek` / `deepseek-chat` / `api_key_ref=DEEPSEEK_API_KEY` 或部署 Secret 引用名）、`sys_media_mock`（`mock` / `mock-media-1`）；`scope=system` 只读、`owner_token_hash=null`；每 kind system 恰一默认、owner 至多一默认。只存 `api_key_ref`（环境变量/Secret 名），不存明文 key；`provider_key_missing` 只报引用名。 |
| Agno 错误吞噬 | Agno `Agent.arun` 会吞掉模型供应商异常，返回 `RunStatus.ERROR` 并把**原始错误文本**放进 `content`；Agno 日志会原样打印上游错误。**S0-01 必须在日志初始化处加全局密钥脱敏过滤器**；S1-03 运行时显式检查 `RunStatus`、分类错误，不把上游原文直接暴露给用户/领域层。 |
| MCP 生命周期 | Agno `MCPTools.connect()` 初始化失败/`include_tools` 过滤失败只记日志返回 `False`，不抛异常；`Agent` 自动连接会吞错导致静默少工具。生产 `mcp.py` 必须显式 `connect()` 后检查 `MCPTools.initialized` 与预期工具集，失败即报错。Agno 只自动关闭它自己连接的 `MCPTools`；运行时预先 `connect()` 做校验/挂 hook 后必须在 `try/finally` 显式 `close()`，否则连接泄漏。 |
| Grants 与工具约束 | 无 grant / 全部 `enabled=false` 时不构造任何 `MCPTools`；账号缺失/跨 owner/toolkit 不符 → `connector_account_unavailable`；未连接 → `connector_account_not_connected`；`tools` 必须显式、非空、无 `*`、都在 toolkit 目录内，否则 `connector_grant_invalid`/`connector_tool_unknown`。`write_policy=deny` 剔除写工具（剔除后为空则不构造）；`write_policy=approval` 的写工具不可直接执行，W2-04 替换为 Agno `requires_confirmation` → approval 卡 → HITL `continue_run`（T0-01 路径）。每个 `(account, toolkit)` 构造 `MCPTools(url, transport="streamable-http", include_tools=effective_tools, header_provider=..., timeout_seconds=15)`；多账号同名工具由 `merge_ownership` 报 `connector_tool_collision`，上线需按账号加 `tool_name_prefix`。 |
| 审计与脱敏 | `tool` hook 审计落 `tool_calls`；敏感键（`body/text/content/message/token/api_key/password/authorization/secret/session_id` 等）替换为 `<redacted>`，摘要截断到 200 字符；不存完整敏感参数/结果/header/session token；`mock` 标记写入审计（ADR-0016）。 |
| 资产存储安全 | 布局 `<DATA_DIR>/assets/<project_id>/<asset_id>/<filename>`；临时文件 + `fsync` + `os.replace` 原子写，权限 `0600`。`project_id`/`asset_id` 匹配 `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`；`filename` 拒绝 `.`/`..`、隐藏文件、`/`、`\`、NUL、控制字符、`%2e`/`%2f`/`%5c` 编码穿越，NFKC 规范化后不变。`Path.resolve()` 后包含检查 + symlink 逃逸拒绝；只经 `assets/<project_id>/...` 访问，跨项目返回 `not_found`。MIME 白名单：`image/png|jpeg|webp|gif`、`video/mp4|webm`、`audio/mpeg|wav`、`text/plain|markdown`；拒绝 SVG/HTML/XHTML/JS/脚本/空 MIME。内容嗅探前 4 KB 拒绝 `<svg`/`<!doctype html`/`<html`/`<script`/`<iframe`/`<object`/`<embed`；图片校验魔数；文本须合法 UTF-8 且无 NUL。默认单文件上限 25 MB。错误码：`invalid_path`、`unsupported_media_type`、`file_too_large`、`not_found`。 |

**真实 DeepSeek / Composio 边界**：T0-05 运行环境无 `DEEPSEEK_API_KEY`，其真实 `https://api.deepseek.com` 连通标 `[未验证]`，但已用本地 mock 验证 `OpenAILike` 与原生 `DeepSeek` 适配路径；T0-01 已用真实 DeepSeek `deepseek-chat` 完成一次结构化输出调用（0.83–1.07 s），因此“Agno 原生 DeepSeek 实调用”总体已由 T0-01 覆盖。真实 Composio Session MCP / OAuth **`[未验证]`**，验收阶段补；mock server 为本地 FastMCP（同 streamable-http 协议、同工具名），账号/审计必须标 `is_mock=true`；`DEMO_TOOLS_ENABLED` 默认 `false`；真实 Composio 缺失时应显式报错 `connector_unavailable`，不得悄悄回落到 mock。真实 AIGC 同样 `[未验证]`（验收阶段或 W2-02）。

**回退**：Provider Registry 失败时退回**固定 DeepSeek 适配**（`resolve_provider()` 固定返回配置化 DeepSeek，`build_model()` 硬编码构造 Agno `DeepSeek`，`test_connection`/`llm_calls` 记录形状不变，缺 key 仍报 `provider_key_missing`）；MCP 失败时改用官方 MCP Python SDK `ClientSession`（保留同一 grants/审计/关闭接口），或 W2-04 仅启用无 grant 路径（连接器功能关闭，主链不依赖）；共享卷不可用时资产改 P0 单副本本地并写明限制，P1 用 `S3AssetStore` 实现同一接口；验收阶段切真实 Composio Session MCP。本回退未触发。

**未验证 / 延后**：真实 Composio 与 OAuth（W2-04/验收阶段）；真实 DeepSeek `test_connection` 记录（T0-01 已实调用，部署配 Secret 后补记录）；真实 AIGC（W2-02/验收阶段）；图片重编码/去 EXIF、视频 poster、音频处理（W2-02）；多账号同名工具（W2-04）；性能/容量与上传并发压测（S1/W2）；`LocalDirAssetStore` 在共享 PVC 跨 Pod 的端到端联调（S0-04/S1）。

### 1.6 T0-06 · 前端开源栈（GitHub #4）

**结论**：**Go**。五项能力在 Vite 8 + React 19 + TypeScript 7、无 Next.js / AI SDK 运行时下全部可用；`pnpm build`、`pnpm test`（5 文件 20 用例）、`pnpm typecheck`、`pnpm lint` 通过；lockfile 无 `next`/`ai`/`@ai-sdk/*`。原始报告：[`spikes/T0-06.md`](spikes/T0-06.md)。

**冻结版本 pin（2026-12-28；精确版本，无 `^`/`~`；lockfile 锁定传递依赖）**

| 类别 | 包 = 版本 |
|---|---|
| 核心 | `react@19.3.1`、`react-dom@19.3.1`、`vite@8.4.6`、`typescript@7.1.2`、`@vitejs/plugin-react@6.4.0` |
| 样式 / UI | `tailwindcss@4.3.5`、`@tailwindcss/vite@4.3.5`、`shadcn@4.24.1`、`radix-ui@1.10.1`、`@shadcn/react@0.3.1`、`cn@0.5.2`、`class-variance-authority@0.7.1`、`lucide-react@1.96.0`、`tw-animate-css@1.5.0`、`@fontsource-variable/geist@6.0.1`、`shiki@4.8.2` |
| 画布 / 头像 / 代码 | `@xyflow/react@13.1.0`、`open-bot-avatar@0.5.2`、`@uiw/react-codemirror@4.25.16`、`codemirror@6.0.2`、`@codemirror/state@6.7.6`、`@codemirror/view@6.44.5`、`@codemirror/merge@6.13.0`、`@codemirror/lang-javascript@6.2.5`、`@codemirror/lang-css@6.3.1`、`@codemirror/lang-markdown@6.5.3` |
| 状态 / SSE | `eventsource-parser@4.1.4`、`zustand@5.1.1` |
| 开发 / 测试 | `vitest@5.1.2`、`jsdom@31.3.0`、`@testing-library/react@16.3.3`、`@testing-library/jest-dom@8.0.0`、`@testing-library/user-event@14.6.15`、`@types/node@26.6.12`、`@types/react@19.3.4`、`@types/react-dom@19.3.0`、`oxlint@1.99.0` |
| 工具链 | Node `>=22.12`、`packageManager: pnpm@10.11.0` |

> 注：ADR-0005 中的 `@assistant-ui/react@0.16.0`、`react-markdown`、`rehype-sanitize`、TanStack Query 未在本 spike 安装（非验证项），版本由 S0-02 安装时锁。`@xyflow/react` 由 `13.1.x` 收敛为 `13.1.0`。

**关键实测**

- 演示页：headless Chromium 1440×1000 打开 `dev` 与生产 `preview`，五个分区切换无 console error；`dist/` 20 文件约 1.6 MB。
- AI Elements：注册表安装 19 个 shadcn 原语（`button`、`badge`、`bubble`、`message`、`message-scroller`、`trace`、`code-block`、`questionnaire`、`attachment`、`input-group`、`input`、`textarea`、`item`、`collapsible`、`dropdown-menu`、`tooltip`、`empty`、`spinner`、`separator` 等）并复制 6 个模式（`message.tsx`、`chat-thread.tsx`、`prompt-input.tsx`、`confirmation.tsx`、`tool.tsx`、`file-tree.tsx`），去掉 `"use client"` 与 AI SDK hook，改 props/回调驱动。
- Canvas：6 节点 / 4 条派生边，拖拽/缩放/平移可用；派生边只从领域模型计算（`version→parent_version`、`asset→version`），`nodesConnectable={false}`，不写 store/DB。
- Avatar：六状态映射、mount/update/destroy、`matchMedia` 变化单测通过；浏览器开启 reduced-motion 后切静态 SVG（`data-still="true"`），卸载后 host DOM 清空。
- CodeMirror：只读 1 个 `.cm-editor`；diff 两个并排编辑器、2 处高亮；`MergeView` 卸载 `destroy()`。
- SSE：请求头依次 `40 → 42 → 60 → 62`，resync 后重取快照再继续；最终 `lastSeq=62`、`appliedCount=5`、`resyncCount=1`、`needsResync=false`。
- 包体：入口 `index-*.js` 317.45 kB（gzip 104.50 kB）；懒加载分块 `FilesSection` 648.63 kB（gzip 222.52 kB）、`CanvasSection` 254.60 kB（gzip 87.29 kB）、`AvatarSection` 90.79 kB、`AIElementsSection` 57.66 kB、`SseSection` 19.76 kB；`index-*.css` 107.80 kB（gzip 16.91 kB）；Geist woff2 6 个 88.35 kB。全静态 import 时首屏单 chunk 1,394.45 kB（gzip 475.16 kB）；懒加载后首屏 JS 下降约 77%（raw）/ 78%（gzip）。

**S0/S1 实施约束（冻结）**

| 主题 | 约束 |
|---|---|
| shadcn 4.24 / AI Elements | 2026-12 版 AI Elements 是**注册表原语 + 文档模式**，不是独立 npm 包。应使用 Radix 版文档 `/docs/ai-elements/radix/<name>.md`（默认页是 Base UI 版，`render` 写法与 Radix `asChild` 不兼容）；复制组件本体，删除 `"use client"`、`useChat`、`UIMessage` 等宿主示例依赖，不引入 AI SDK/Next.js 运行时。`shadcn` 与 `@shadcn/react` 放 `dependencies`（因 `@import "shadcn/tailwind.css"` 与运行时原语）；使用 `cn@0.5.2` 包替代 `clsx`/`tailwind-merge`（业务统一 `import { cn } from "cn"`）。复制文件保留出处/MIT 归属（`ATTRIBUTION.md` / `THIRD_PARTY_NOTICES`）。初始化先配 Tailwind 4 与 `@/*` alias，使用 `-b radix -p nova -y`（`style=radix-nova`），不要默认 Next.js/base-nova。 |
| TypeScript 7 | TS 7.1.2 **移除 `baseUrl`**；`tsconfig` 只保留 `paths: { "@/*": ["./src/*"] }`。Vite 8 的 `configLoader: 'native'` 不支持 `__dirname`，用 `import.meta.dirname`。 |
| `@xyflow/react` | 容器必须有明确高度（演示 520px），否则高度为 0；jsdom 渲染需 mock `ResizeObserver`/`IntersectionObserver`；`Handle` 需显式 `size-2!` 覆盖默认尺寸；节点内不放活 iframe；`react-compiler-runtime` 的 `"use no memo"` Rolldown 提示为上游非阻塞观察项。 |
| Bot 头像 | 六状态 `idle/thinking/working/waiting/blocked/done`，`avatarState()` 为唯一映射入口（`queued/cancelled→idle`、`assigned→thinking`、`running→working`、`awaiting_approval→waiting`、`failed→blocked`、`completed→done`，未知回退 `idle`）。`prefers-reduced-motion` 下必须同时传 `reducedMotion: true` 与 **`still: true`**（否则仍跑 live canvas 首帧/过渡），并强制 `followPointer: false`；列表/名册默认 `followPointer={false}`；卸载 cleanup 调用 `destroy()`。库仅内置 7 个示例（barbell/chat/controller/lightbulb/mug/sprout/watering-can），品牌 glyph 待 **S0-02 用 `generate-avatar` 生成定义**；保持 flat material；`label=""` 才标装饰。 |
| CodeMirror | `MergeView` 非 React 组件，用 `useEffect` 手动 `new MergeView({ parent })` 并在 cleanup `destroy()`；`.cm-mergeView` 需固定高度 + `overflow: auto`；同时传 `readOnly` 与 `editable={false}`。语言扩展与 `@codemirror/merge` 应按需动态 import（只读模式不加载 merge，按扩展名加载语言）以拆分 `FilesSection` 648.63 kB 最大块。不引 Monaco，Shiki 仅用于 AI Elements Code Block 且按语言动态加载，不做 minimap，P0 只读。 |
| SSE 客户端 | 采用 fetch 流 + `eventsource-parser@4.1.4` + Zustand：`Last-Event-ID` 请求头/`after_seq` 重放，`seq` 去重与缺口检测（不应用缺口事件，标 `needsResync`），`resync` 后重取快照并以 `latest_seq` 重连，连续两次 resync 无已应用事件抛 `ResyncLoopError` 并停止（禁止空转重连）；`hello` 不设置 `id`；指数退避默认最多 5 次，支持服务端 `retry:`；`stop()` 用 `AbortController`。服务端事件信封/`seq`/`hello`/`resync` 帧格式按 `docs/api/10`；回退原生 `EventSource`（初始游标放 `?after_seq=`）。 |
| 路由与包体 | S0-02 必须采用路由级/分区块 `React.lazy` 懒加载：画布、CodeMirror、SSE 不进首屏入口；目标入口接近 317.45 kB（gzip 104.50 kB）。`oxlint` 的 Fast Refresh 风格提示非阻塞；正式实现避免 `setState-in-effect` 初始化。 |
| 测试环境 | Vitest 未开全局时需在 `setup.ts` 显式 `afterEach(cleanup)`；jsdom 缺 `matchMedia`/`ResizeObserver`/`IntersectionObserver`/`navigator.clipboard` 需 mock；`open-bot-avatar/dom` 与 `@xyflow/react` 的 canvas/布局行为在 jsdom 不可用，测试重点是映射/派生/store/交互组件。 |

**回退**：AI Elements → 首选 `@assistant-ui/react@0.16.0` external store runtime（仅消息/输入/工具渲染，不引入 Generative UI spec），或极简自建 `MessageTurn` + 原生 textarea；Canvas → 列表视图（版本列表 + 资产列表 + 派生关系表，数据来自同一 `GET /canvas`）；Avatar → `renderAvatarSvg(definition, {state,mood,reducedMotion})` 静态 SVG；CodeMirror → 等宽 `<pre>` + 文本 diff；SSE → 原生 `EventSource`；懒加载异常 → 静态 import（接受首屏 1.39 MB / 475 KB gzip）。卡片 schema、API、SSE 信封、Canvas 数据模型不变。本回退未触发。

**未验证 / 延后**：真实后端 SSE 联调（S0-02 + S1-02）；长文件（>100 KB）与 20+ 文件 CodeMirror 性能（S0/S1）；`@xyflow/react` 上百节点/图片视频资产性能与内存（W2）；1280×800 / 390px 响应式像素检查（S0-02）；`Questionnaire`/`Suggestion`/`Plan`/`Queue`/`StackTrace` 等模式未逐一复制（W2-F5）；真实品牌 glyph 未生成（S0-02）；深色主题、Shiki 语言全集与 CSS 压缩未做。

## 2. 契约冻结清单（GATE-T0，2026-12-28）

> 以下八项对应 [`plan.md`](plan.md) §4.2。全部按 2026-12-28 冻结；未验证项不阻塞 S0，按 §3 归属后续 issue。

### 2.1 API 基线

- **冻结结论**：以 [`docs/api/`](../api/README.md) v1.0（2026-12-28）全部端点、字段、枚举、错误信封与错误码为实现契约；路径前缀统一 `/api`（无 `/v1`）；错误信封 `{"error":{"code","message","details"?},"request_id"}`；列表信封 `{"items","next_cursor"}`；修改请求 Cookie + Origin 校验；跨 owner 返回 404/403 不泄露存在性。OpenAPI 差异检查机制：FastAPI 应用作为唯一生成源，在 CI 以脚本导出 `app.openapi()` 并与 `docs/api/` 端点/字段/错误码清单做 contract test，未记录差异即失败（脚本归 S0-01，测试归 S0-01/S1-01；具体脚本名 S0-01 固定）。P0 不挂载 AgentOS 路由，因此本应用 `/openapi.json` 可由 FastAPI 正常导出；若未来挂载 AgentOS，须独立子应用/鉴权并使用 `preserve_base_app`，以免 `docs_enabled=False` 移除共享 docs。
- **证据来源**：[`docs/api/README.md`](../api/README.md)、[`docs/api/12-errors-enums-schemas.md`](../api/12-errors-enums-schemas.md)、T0-01 §4.1/§5.1、T0-05 §2。
- **归属 issue**：S0-01（契约检查脚手架、健康检查/错误信封）、S1-01（基础 API 与 schema）、各 domain issue（端点实现）；T0-03 补充已落 [`docs/api/11`](../api/11-internal-sandbox.md) §4。

### 2.2 DB 基线

- **冻结结论**：领域表以 [`architecture §5.4.4`](../architecture/03-building-blocks.md) 表清单与 §5.4.5 映射为基线，由自有 Alembic 管理，归属与 `S1-01` 范围一致（`projects`、`agent_definitions`、`provider_configs`、`conversations`、`messages`、`message_attachments`、`cards`、`requests`、`inbox_events`、`decisions`、`tickets`、`assignments`、`versions`、`builds`、`artifacts`、`policies`、`memory_files`、`project_events`、`app_state`、`schedules`、`webhook_endpoints`、`issues`/`issue_dependencies`、`conversation_agents`、`skill_catalog`/`owner_skills`/`skill_files`/`agent_skill_bindings`、`assets`/`asset_jobs`/`canvas_items`/`canvas_groups`/`version_assets`、`tool_calls`/`llm_calls`、`feedback`/`eval_runs`/`eval_disagreements`、`connector_accounts`/`agent_tool_grants`、`outbox_messages` 等）。关键约束：owner 隔离（`owner_token_hash`）、唯一/幂等键（默认项目唯一、`inbox_events.dedupe_key`、`(version_id, build_id)`、画布节点 `(project_id,item_type,ref_id)`、`requests` 回答按 `request_id`）、`project_events.seq bigserial` 项目内单调。框架表隔离：Agno 显式 schema `agno`（18 张 `agno_*` 表），Alembic 过滤 `agno_*`/非 `public`；Procrastinate 装 `public`，Alembic `include_name` 过滤 `procrastinate_*`；Procrastinate `apply_schema` 存在性检查 + advisory lock；迁移顺序先 Alembic 后启动 Agno 惰性 provision。
- **证据来源**：[`architecture §5.4.4–5.4.6`](../architecture/03-building-blocks.md)、T0-01 §4.7、T0-02 §4.1/§4.2、[`plan.md`](plan.md) §4.2/§4.3。
- **归属 issue**：S0-01（Alembic/Procrastinate 基础设施）、S1-01（P0 全量 schema 与约束）、各后续迁移 owner。

### 2.3 SSE 协议

- **冻结结论**：严格采用 [`docs/api/10-events-sse.md`](../api/10-events-sse.md)：事件信封 `{seq, type, project_id, conversation_id, ticket_id, issue_id, created_at, data}`；每项目 `seq` 单调递增（`bigserial`），同时作为 `id:`；`hello` 不设置 `id`（带 `latest_seq`/`retained_from_seq`）；重放 `Last-Event-ID` 优先于 `after_seq`，两者缺失从 `latest_seq` 之后开始；游标早于保留窗口发一次 `event: resync` 并关闭连接，客户端重取快照后重连；保留窗口至少 1,000 条且 7 天；心跳 `: ping` 每 15 s；响应头 `X-Accel-Buffering: no`、Ingress 设 `proxy-buffering: "off"`/长超时。客户端用 fetch 流 + `eventsource-parser` + Zustand，`seq <= last` 去重、缺口标 `needsResync` 不应用、连续 resync 无事件抛 `ResyncLoopError`；原生 `EventSource` 为降级。事件目录与 payload 以 `docs/api/10` §3 与 `docs/api/12` 事件枚举为准。
- **证据来源**：[`docs/api/10-events-sse.md`](../api/10-events-sse.md)、T0-06 §8、T0-01 §4.1（SSE 事件回放）、T0-04 §2（Ingress 注解）。
- **归属 issue**：S1-02（后端 `project_events` + SSE）、S0-02（前端 `lib/sse.ts` 骨架）、S1-07/W2 前端接入。

### 2.4 卡片协议

- **冻结结论**：`Card.kind` 冻结 10 类：`approval`、`question`、`preview`、`eval_report`、`connector_auth`、`tool_result`、`schedule_created`、`system_problem`、`suggestion_chips`、`decision`；未知 kind 前端降级系统卡。状态 `pending/answered/completed/dismissed/expired/cancelled`。`Request.kind ∈ {approval, question, oauth}`、`status ∈ {pending, answered, expired, cancelled}`、respond action ∈ `{approve, deny, always_allow, answer, complete, cancel}`。`approval`/`question`/`connector_auth` 必须走 `/requests/{id}/respond`（`/cards/{id}/actions` 返回 422 `card_action_not_supported`）；其他卡仅 `dismiss`（`system_problem` 另有 `retry`）。回答幂等：原子 claim，同 action/value 返回 200 `idempotent:true` 不重复触发 `continue_run`，不同值 409 `request_already_answered`，已取消 409 `request_cancelled`，过期 410 `request_expired`；回答后同事务更新 request 与 card 状态并入队 `resume_requirement`。`requirement_id` 为内部映射，不出现在公开 Card/Request 响应。前端 `CardRegistry` 是唯一 `kind → component` 映射，后端只输出有界 JSON，不接受任意 HTML。
- **证据来源**：[`docs/api/03-conversations.md`](../api/03-conversations.md) §4/§5、[`docs/api/12-errors-enums-schemas.md`](../api/12-errors-enums-schemas.md)、T0-01 §4.2/§4.3、T0-06 §4.2/§11。
- **归属 issue**：S1-01（表与约束）、S1-02（requests/cards 状态机与幂等 API）、S1-03（HITL 映射与 `continue_run`）、S1-07/W2-F5（前端组件与映射）。

### 2.5 run↔ticket seam

- **冻结结论**：`assignments.run_id/session_id` 记录一次 Worker attempt 的 Agno run/会话；`requests.run_id/requirement_id` 关联暂停 run 与 active requirement；`tickets.issue_id` 可空（普通执行订单）、`tickets.conversation_id` 关联会话；`tool_calls`/`llm_calls` 记录 `run_id` 与（工具）`ticket_id`/`assignment_id`。领域层不 import Agno，所有 Agno 调用经 `app/agent_runtime`；恢复调用签名 `continue_run(run_id=..., session_id=..., user_id=..., requirements=[req])`，`user_id` 绑定 owner；`requests.id` 可等于 `requirement_id` 或另存列，公开 API 不暴露 `requirement_id`。幂等键：`requests` 原子 claim；消息 `chat:{message_id}`；Inbox `dedupe_key`；构建 `(version_id, build_id)`。`tickets.kind/source_type/source_id` 与对话线程关系按 architecture §5.4。
- **证据来源**：[`architecture §5.4.5`](../architecture/03-building-blocks.md)、T0-01 §5.2、[`docs/api/03`](../api/03-conversations.md)、[`docs/api/12`](../api/12-errors-enums-schemas.md) §1 幂等、ADR-0002。
- **归属 issue**：S1-01（schema）、S1-02（requests/cards）、S1-03（agent_runtime/HITL）、S1-04（ticket/assignment 链路）。

### 2.6 Provider / secret

- **冻结结论**：`provider_configs` 字段固定为 `id, kind(llm|media), scope(system|owner), owner_token_hash nullable, adapter, label, base_url, api_key_ref, default_model, params, capabilities, enabled, is_default, read_only`（不存明文 key）。解析顺序 Agent 显式 → owner 默认 → system 默认，选定后失败不回退，错误分类按 §1.5。能力声明：LLM `tool_calling/structured_output/streaming/vision`、Media `image/video`；系统默认 LLM 前三项 `true`；Milo/Pip 至少 `structured_output`，Nova/Scout 至少 `tool_calling`（流式再加 `streaming`）。Secret 命名：`super-atoms/db-credentials`（`DATABASE_URL`）、`super-atoms/llm-credentials`（`SYSTEM_LLM_API_KEY`）；ConfigMap `super-atoms/web-config`（`SYSTEM_LLM_ADAPTER`、`SYSTEM_LLM_MODEL`、`SYSTEM_LLM_BASE_URL` 可选、`PUBLIC_BASE_URL`、`DATA_DIR=/data`、`ASSET_STORE=local`、`AGNO_TELEMETRY=false`、`DEMO_TOOLS_ENABLED=false`、`PUBLIC_WILDCARD_BASE=alfred-develop.online`）；seed `sys_deepseek`/`sys_media_mock`；`/health/ready` 缺 system provider 返回 503 `provider_not_configured`。日志全局脱敏；Composio mock 标 `is_mock=true`，`DEMO_TOOLS_ENABLED` 默认 false；缺失真实 Composio 报 `connector_unavailable` 不回落 mock。
- **证据来源**：T0-05 §2–§3、T0-04 §6、T0-01 §4.4、ADR-0006、ADR-0016、[`docs/api/07`](../api/07-providers-connectors-automations.md)。
- **归属 issue**：S1-01（seed/健康检查/`api_key_ref`）、S1-03（解析与适配器构造、脱敏）、S0-04（Secret/ConfigMap）、W2-04（连接器授权）、W2-05（Provider 配置 API/UI）。

### 2.7 Host 路由

- **冻结结论**：三类 Host：工作台/API/SSE `super-atoms.alfred-develop.online`；预览 `pv-<shortid>.alfred-develop.online`；发布 `<slug>.alfred-develop.online`。仅单级子域，禁止两级子域；IngressClass `nginx`，TLS Secret `cloudflare-origin-tls`（每 namespace 同名）；单条 `*.alfred-develop.online` Ingress 规则承接一级子域到 Web Service，由应用按 Host 分流（S1-06），无需动态建 Ingress；`sa_owner` Cookie 仅工作台域、host-only、无 Domain（应用子域收不到）；应用子域 CSP 连接限制与应用层 Host 校验在 S1-06 实现；`/api/apps/{namespace}/state` 的 Host 必须匹配 namespace、无 owner Cookie；探针携带 Host 头或默认 server 健康路由。回退：主域 `/s/<slug>` + iframe sandbox 移除 `allow-same-origin`（安全降级，atomsdb 存储受限，写入文档）。
- **证据来源**：T0-04 §3/§8、ADR-0004、[`docs/api/README.md`](../api/README.md) §1–§2、[`docs/api/09`](../api/09-apps-runtime.md)。
- **归属 issue**：S0-04（Ingress/TLS/PVC/Deployments）、S1-06（Host 路由、CSP、Cookie 隔离、应用数据 API）、S1-07（预览 iframe 与 Host 适配）。

### 2.8 开发启动脚本

- **冻结结论**：S0-01 固定 `scripts/dev.sh` 或 Makefile 提供 `install/migrate/web/worker/test` 入口，命令形态沿用 spike：后端 `uv sync`；迁移与队列 schema `python -m app.db setup`（Alembic head + Procrastinate 存在性检查/advisory lock，可重复）；Web `uvicorn app.main:app`；worker `python -m app.worker`；前端 `pnpm install` / `pnpm dev` / `pnpm build` / `pnpm test`；sandbox（S0-03）提供 `/healthz` + `POST /internal/build-and-verify` 服务入口及 `npm test`/验收脚本，离线验收沿用预热缓存流程；本地配置走 `.env` / `.env.example`（`DATABASE_URL`、`SYSTEM_LLM_*`、`DATA_DIR`、`PORT` 等），不硬编码密钥；API/worker 同镜像不同 command。具体脚本文件名与子命令由 S0-01 落地，其余 S0 issue 接入。
- **证据来源**：[`plan.md`](plan.md) §5.0、T0-02 §3/§5、T0-03 §10、T0-06 §13、`issues.md` S0-01..S0-04。
- **归属 issue**：S0-01（脚本骨架与迁移/worker 入口）、S0-02（前端 pnpm 脚本与 dev 代理）、S0-03（sandbox 命令/Dockerfile）、S0-04（CI/部署脚本）。

## 3. 未验证 / 延后清单

| 项 | 状态 | 归属后续 issue | 说明 |
|---|---|---|---|
| 真实 Composio Session MCP / OAuth | `[未验证]` | W2-04 / 验收阶段 | T0-05 仅本地 mock（同协议、`is_mock=true`）；真实接入替换 `mcp_url/session_id` 与 headers |
| 真实 DeepSeek provider 探测记录 | `[未验证]`（`test_connection` 记录） | 验收阶段 / S0-04 | T0-01 已实调用 `deepseek-chat`；部署配 Secret 后跑 `test_connection` 并记 `llm_calls` |
| 真实 AIGC provider | `[未验证]` | W2-02 / 验收阶段 | P0 默认 mock，`DEMO_TOOLS_ENABLED=false`；真实 provider 缺失显式报错 |
| `requires_user_input` HITL 路径 | `[未验证]` | S1-03 | 只实测 `requires_confirmation`；补 question 卡与 `provide_user_input` |
| 并发重复回答 / STOP / cancel | `[未验证]` | S1-02、S1-03 | 原子 claim 已实现但未并发压测；STOP/cancel 属 ADR-0014 |
| AgentOS 鉴权与 REST continue 路由 | `[未验证]`（不启用） | P0 不计划；后续按需 | P0 不公网暴露 AgentOS；如未来启用需内网/鉴权 + `preserve_base_app` |
| 现场 SSE 集成（真实 FastAPI ↔ 前端） | `[未验证]` | S0-02 + S1-02 | T0-06 用 mock fetch 流；端到端由 S1-02/S1-07 联调验收 |
| CodeMirror 长文件 / 多文件性能 | `[未验证]` | S1 / W2-F1 | >100 KB、20+ 文件切换；需截断/虚拟化评估 |
| 大画布性能（`@xyflow/react` 上百节点/媒体） | `[未验证]` | W2-F1 / W2 | T0-06 仅 6 节点；ADR-0007 要求补测 |
| Linux 容器沙箱复测（非 root/cgroup/无网络） | `[未验证]` | S0-03 | macOS arm64 实测；目标 Linux 镜像需复跑 42 项与白名单全量预热 |
| 慢构建阶段超时 / 沙箱并发 / 40MB 请求体 | `[未验证]` | S0-03 | 只验证 install 阶段超时与 1 MiB 覆盖；需慢构建样本、2–4 并发、实际 40 MB |
| 沙箱依赖白名单与前端 shadcn 生成应用的适配 | 待评审 | S0-03 / W2 | 冻结白名单未含 `radix-ui`/`cn` 等；如生成应用允用复制组件需一次性评审 |
| K8s worker 多副本 / `terminationGracePeriodSeconds` | `[未验证]` | S0-04 | spike 只测本机 SIGTERM；K8s 行为待部署验证 |
| Procrastinate schema 升级路径 | `[未验证]` | S0-01 / W3 | 只验证空库安装与重复跳过；`sql/migrations` 升级需预发验证 |
| 动态定时 `schedules` + croniter 扫描 | 未实现 | S1 / W2-03 | 不在 T0-02 范围 |
| 多节点 PVC 共享 / 备份 | `[未验证]` | S0-04 / SRE | 集群单节点；`local-path` 跨节点不可共享；PostgreSQL 与 PVC 备份待建 |
| GHCR 镜像拉取 / 边缘证书续期 / CF SSL 模式 | `[未验证]` / `[推断]` | S0-04 | 未推业务镜像；CF 配置未读；源站证书至 2041、边缘至 2027-02-16 |
| 前端响应式像素检查（1280×800 / 390px） | `[未验证]` | S0-02 | T0-06 仅 1440×1000 |
| 其余 AI Elements 模式（Questionnaire/Suggestion/Plan/Queue/StackTrace） | 未逐一复制 | W2-F5 | 原语已装，文档模式按需复制 |
| 品牌 glyph definition（四 Bot） | 未生成 | S0-02 | T0-06 用内置示例 + 品牌色占位，需 `generate-avatar` |
| 远程 GitHub 技能抓取/安装 | `[未验证]` | W2-05 / W2 | T0-01 用本地 fixture 模拟；物化与脚本隔离已覆盖 |
| Telemetry 无出站抓包 | `[未验证]` | S1 / W3 | 已设环境变量与参数，未抓包确认 |
| 多账号同名 MCP 工具 | `[未验证]` | W2-04 | spike 单账号；需 `tool_name_prefix` 或等价映射 |

## 4. 已知差异、缺口与 GATE 处置

以下为汇总时发现的**口径差异或非阻塞缺口**，均不构成 T0 报告之间的矛盾，也不改变 GATE-T0 通过结论；建议由归属 issue 跟踪：

| # | 事项 | 涉及文件 | 处置建议 |
|---|---|---|---|
| 1 | T0-05 标真实 DeepSeek `[未验证]`（其环境无 key），T0-01 已实调用 `deepseek-chat` 成功 | T0-01 §4.4、T0-05 §2.5 | 非矛盾：不同环境/验证面。合并结论为“Agno 原生 DeepSeek 实调用已由 T0-01 验证；Provider Registry 的解析/`api_key_ref` 路径由 T0-05 mock 验证；部署配 Secret 后由 S0-04/验收阶段补 `test_connection` 记录”。 |
| 2 | T0-03 沙箱白名单未含 `radix-ui`/`cn` 等 shadcn 复制组件依赖，而 T0-06 前端采用 shadcn 4.24 Radix 组件 | [`docs/api/11`](../api/11-internal-sandbox.md) §4、T0-03 §9、T0-06 §4 | 生成应用（Nova 产出）与工作台前端是两套依赖面；若 S0/S1 生成应用需用复制组件，S0-03/后续在冻结白名单补审并更新 `docs/api/11` §4；在此之前按冻结白名单。 |
| 3 | T0-01 的 AgentOS `docs_enabled=False` 会移除共享 app 的 `/docs`/`/openapi.json`，而 API 基线需要 OpenAPI 差异检查 | T0-01 §4.1、[`docs/api/README.md`](../api/README.md) §7 | P0 不挂载 AgentOS，由自有 FastAPI 导出 OpenAPI；S0-01 加 contract test。若未来挂载 AgentOS，应独立子应用/鉴权，避免与主 app docs 冲突。 |
| 4 | T0-04 集群仍有 spike hello 资源，且 `super_atoms` 库/角色、`db-credentials`、`llm-credentials`、`web-config`、备份均未创建 | T0-04 §0/§9/§11 | S0-04 部署前由 SRE 创建/清理；cleanup 命令会删 `hello-data` PVC，执行前确认。 |
| 5 | T0-03 的 40 MB 请求体默认值与“构建阶段”超时未实际三验，仅验证 1 MiB 覆盖与 install 阶段超时 | T0-03 §6/§9、[`docs/api/11`](../api/11-internal-sandbox.md) §4 | 归 S0-03 补实测与测试覆盖，不改当前冻结默认值。 |
| 6 | T0-06 `@assistant-ui/react@0.16.0`、`react-markdown`、`rehype-sanitize`、TanStack Query 未安装/未验证 | T0-06 §3.2、ADR-0005 | 回退组件与 Markdown/表单库由 S0-02 安装时锁版本；不阻塞 T0 结论。 |

## 5. 交付与验证

- **冻结日期**：2026-12-28；**GATE-T0 结果**：通过（T0 全部 6/6 PASS，无 fallback 触发）。
- **本文档**：[`docs/implementation/spike-report.md`](spike-report.md)。
- **关联变更**：[`docs/adr/0002-agno-adoption-boundary.md`](../adr/0002-agno-adoption-boundary.md) 追加「T0 验证补充（2026-12-28）」；[`docs/implementation/README.md`](README.md) 索引；[`docs/implementation/plan.md`](plan.md) 文首状态行注记。
- **未修改**：`spikes/`、`docs/implementation/spikes/T0-*.md`、`docs/implementation/issues.md`、`docs/api/*` 其他文件。
- **文档校验**：相对链接逐项解析；无密钥/真实凭据；与六份 T0 报告及 `docs/api/11` §4 逐条对照。
