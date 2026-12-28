# 后端性能实验与优化记录

本文记录 2026-12-28 对 Super Atoms 业务层热路径做的第一轮性能实验、瓶颈定位与优化结果。目标是在排除第三方 LLM 时延的前提下，定位单请求的数据库与调度开销，并把读接口的 SQL 往返和并发 50 下的连接池故障消掉。

## 结论

本轮改动把 4 项可复现瓶颈改掉，行为与既有测试保持不变：

- 连接池从 5 + 5 调到 20 + 20（等于 AnyIO 默认 40 线程令牌），并发 50 下 `/api/session` 的错误率从 66.7%（40/60，HTTP 500）降到 0%（0/300）。
- `/api/home` 每请求 SQL 从 25 条降到 5 条；`/api/projects` 从 22 条降到 3 条。
- `POST /api/conversations/{id}/messages` 每请求 SQL 从 12 条降到 10 条，入队不再被进程内全局锁串行化。
- `/api/session` 从 4 条降到 3 条，项目总览从 8 条降到 7 条，app 子域静态资源从 3 条降到 2 条。

结论的证据口径：本地隔离栈、单 uvicorn 进程、单机 PostgreSQL 16、合成 20 项目数据集。SQL 条数与并发 50 错误率是确定性结果；延迟数字受共享机器负载影响，只作方向性对比。

## 实验设计

### 测什么

真实 FastAPI 应用 + 真实 PostgreSQL，请求以下业务热路径：

| 类别 | 端点 |
| --- | --- |
| 健康检查 | `GET /health/live` |
| 会话与首页 | `GET /api/session`、`GET /api/home` |
| 项目 | `GET /api/projects`、`GET /api/projects/{id}`、`GET /api/projects/{id}/overview` |
| 会话消息 | `GET /api/conversations/{id}/messages`、`POST /api/conversations/{id}/messages` |
| 版本 | `GET /api/projects/{id}/versions/tree`、`GET /api/versions/{id}` |
| 静态资源 | `GET /`（SPA `index.html`）、`GET /assets/<entry>.js`、app 子域 `GET /` 与 `GET /assets/app.js` |

任务描述的 `GET /api/versions/{id}/tree` 在当前路由表中不存在；实际接口是 `GET /api/projects/{project_id}/versions/tree`，脚本测的是后者，并额外测了 `GET /api/versions/{id}`。app 子域静态资源测的是 published Host（`<slug>.<PUBLIC_APP_DOMAIN>`）；preview Host（`pv-<preview_slug>`）复用同一 `HostRoutingMiddleware` 分支，但本轮未单独跑 preview 数据集。

### 怎么测

`scripts/perf/run_perf.py` 的执行流程：

1. 在系统临时目录用 `initdb` / `pg_ctl` 起隔离 PostgreSQL 16 集群（随机端口，`max_connections=200`）。
2. 执行 Alembic 迁移到 head、安装 Procrastinate schema、写入系统 provider 与 agent 模板。provider 使用假 key `sk-perf-placeholder-not-a-real-key`，不调用真实 LLM。
3. 写入固定数据集：1 个 owner、20 个项目、每个项目 15 个 Issue（主项目共 300 个 Issue 分布在不同状态）、主项目 20 个 Version、1 个含 50 条 Message 的会话、1 个 pending Request、31 条 ProjectEvent、60 个供 POST 轮转的空会话、1 个已发布 Version 及 2 文件 Artifact。
4. 启动真实 uvicorn 进程（单 worker，`access_log=False`，`LOG_LEVEL=WARNING`），通过 `scripts/perf/perf_server.py` 在最外层 ASGI 包装里挂 SQLAlchemy 事件监听：每个请求记录 SQL 条数、SQL 总耗时；慢 SQL（默认 ≥ 5 ms）写入 JSONL。
5. **冷测量**：新启动的服务进程内，每个端点顺序请求 1 次。结果含首次连接、首次执行计划编译等一次性成本。
6. **热测量**：另起新服务进程，每个端点在每个并发档前顺序预热 5 次，再按并发 10 / 25 / 50 发固定样本数（100 / 150 / 300）。客户端是单进程 `httpx.AsyncClient`，连接池上限等于并发数。
7. 输出 JSON 到 `scripts/perf/results/`，并打印汇总表。

### 样本量与对照

| 项目 | 基线 | 优化后 |
| --- | --- | --- |
| 代码版本 | `61613ce7e31ebe6c39f6704d08f9ef949fca33ae`（临时 worktree） | 同一基线 + 本次改动 |
| 数据集 | 同一 seed 逻辑，每次运行重建临时库 | 同左 |
| 冷样本 | 每个端点 1 次 | 每个端点 1 次 |
| 并发 10 | 100 次/端点 | 100 次/端点 |
| 并发 25 | 150 次/端点 | 150 次/端点 |
| 并发 50 | 基线死锁，单独对 `/api/session` 做 60 次探针 | 300 次/端点 |
| 统计口径 | nearest-rank p50/p95/p99；RPS = 样本数 / 墙钟耗时；错误 = 状态码不在预期集合 | 同左 |

### 能证明与不能证明什么

- **能证明**：每请求 SQL 条数、并发 50 下连接池是否报错、单请求在隔离数据库上的相对耗时变化、前端 bundle 字节数、固定数据集下的慢 SQL 分布。
- **不能证明**：线上 Bangkok k3s 的绝对延迟、真实 LLM 调用与 worker 流水线耗时、多副本下的缓存一致性、浏览器真实加载时间（仅测了静态资源 HTTP 响应，没有跑 Lighthouse）、高负载下与其他服务的资源竞争。
- **噪声限制**：实验与其它 agent 的测试、Playwright 共享同一台 8 核 macOS 主机。实验期间 `uptime` 负载均值约 11–16，部分端点 p50/p95 在重复运行间波动可达 2 倍。本文延迟表使用同一次基线与优化运行（2026-12-28 15:58–15:59 UTC）；SQL 条数与并发 50 错误率不受主机负载影响。

## 基线数据

环境：macOS arm64、8 逻辑核、Python 3.13.7、PostgreSQL 16.16、uvicorn 单进程。

### 冷启动（每端点 1 次）

| 端点 | 基线冷延迟 | 基线 SQL | 优化后冷延迟 | 优化后 SQL |
| --- | --- | --- | --- | --- |
| `GET /health/live` | 35.24 ms | 0 | 14.99 ms | 0 |
| `GET /api/session` | 22.67 ms | 4 | 7.11 ms | 3 |
| `GET /api/home` | 43.50 ms | 25 | 8.17 ms | 5 |
| `GET /api/projects` | 39.11 ms | 22 | 5.32 ms | 3 |
| `GET /api/projects/{id}` | 39.61 ms | 3 | 3.87 ms | 3 |
| `GET /api/projects/{id}/overview` | 92.98 ms | 8 | 9.21 ms | 7 |
| `GET /api/conversations/{id}/messages` | 104.83 ms | 4 | 8.76 ms | 4 |
| `POST /api/conversations/{id}/messages` | 137.56 ms | 12 | 42.06 ms | 10 |
| `GET /api/projects/{id}/versions/tree` | 26.16 ms | 3 | 4.95 ms | 3 |
| `GET /api/versions/{id}` | 20.24 ms | 4 | 5.92 ms | 4 |
| `GET /`（SPA index） | 13.12 ms | 0 | 12.84 ms | 0 |
| `GET /`（app 子域发布 index） | 16.23 ms | 4 | 4.00 ms | 3 |
| `GET /assets/app.js`（app 子域） | 5.30 ms | 3 | 2.27 ms | 2 |
| `GET /assets/index-*.js`（SPA） | 8.93 ms | 0 | 1.87 ms | 0 |

冷数字每端点只有 1 个样本，主要用来暴露首次连接与首次执行成本，不能当分位数使用。

### 热测量基线（并发 10 / 25，样本 100 / 150）

| 端点 | SQL 基线 | 并发 10 p50 | 并发 10 p95 | 并发 10 RPS | 并发 25 p50 | 并发 25 p95 | 并发 25 RPS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `GET /health/live` | 0 | 3.61 ms | 24.16 ms | 1277 | 8.53 ms | 73.64 ms | 1022 |
| `GET /api/session` | 4 | 18.21 ms | 50.73 ms | 392 | 64.61 ms | 115.31 ms | 315 |
| `GET /api/home` | 25 | 86.98 ms | 138.40 ms | 104 | 179.14 ms | 308.98 ms | 123 |
| `GET /api/projects` | 22 | 59.42 ms | 83.45 ms | 155 | 171.96 ms | 287.62 ms | 127 |
| `GET /api/projects/{id}` | 3 | 15.40 ms | 46.50 ms | 476 | 40.18 ms | 115.11 ms | 416 |
| `GET /api/projects/{id}/overview` | 8 | 32.31 ms | 162.71 ms | 203 | 100.80 ms | 245.95 ms | 189 |
| `GET /api/conversations/{id}/messages` | 4 | 27.01 ms | 62.37 ms | 284 | 64.49 ms | 127.11 ms | 306 |
| `POST /api/conversations/{id}/messages` | 12 | 70.25 ms | 123.07 ms | 123 | 168.31 ms | 257.56 ms | 121 |
| `GET /api/projects/{id}/versions/tree` | 3 | 18.10 ms | 40.73 ms | 444 | 48.24 ms | 104.12 ms | 394 |
| `GET /api/versions/{id}` | 4 | 20.69 ms | 34.48 ms | 412 | 59.12 ms | 163.27 ms | 280 |
| `GET /`（SPA index） | 0 | 5.26 ms | 41.82 ms | 742 | 17.05 ms | 193.47 ms | 493 |
| `GET /`（app 子域发布 index） | 3 | 12.62 ms | 26.99 ms | 586 | 30.25 ms | 75.72 ms | 520 |
| `GET /assets/app.js`（app 子域） | 3 | 12.03 ms | 24.28 ms | 617 | 38.15 ms | 80.66 ms | 454 |
| `GET /assets/index-*.js`（SPA） | 0 | 12.12 ms | 26.43 ms | 629 | 26.34 ms | 91.31 ms | 578 |

### 并发 50 基线探针

基线在并发 50 下无法完整跑完全部端点；单独对 `GET /api/session` 发 60 次请求（`baseline-c50-probe.json`）：

| 指标 | 基线结果 |
| --- | --- |
| 样本数 | 60 |
| 成功（200） | 20 |
| 失败（500） | 40 |
| 错误率 | 66.7% |
| p50 | 30,644 ms |
| p95 | 31,227 ms |
| p99 | 31,246 ms |
| RPS | 1.92 |
| 每请求平均 SQL 条数 | 1.33 |

服务端异常为 `sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 5 reached, connection timed out, timeout 30.00`。失败请求只跑了 `SELECT ... FROM owners` 就卡在连接池 checkout，所以平均 SQL 条数是 1.33。

## 瓶颈定位

4 个瓶颈都由测量证据定位，不靠猜测。

### 1. 连接池容量小于线程池容量，导致并发 50 雪崩

- **证据**：基线并发 25 尚可完成（但 p95 已到 115–309 ms），并发 50 时 `/api/session` 40/60 失败、p50 超过 30 秒，失败 SQL 集中在第一条 `owners` 查询。连接池配置只有 `pool_size=5, max_overflow=5`，共 10 条；FastAPI 的同步端点运行在 AnyIO 默认 40 令牌的线程池里。
- **机制**：并发 50 时有 40 个线程在执行端点，10 个拿到数据库连接，30 个阻塞在 `pool.connect()`。先完成的请求返回后，依赖清理（`get_db` 的 `session.close()`）也要在线程池里执行，但线程令牌被阻塞在连接池的请求占满，连接无法归还，形成自锁，直到 30 秒 `pool_timeout` 抛错释放等待者。
- **修复**：`app/core/db.py` 把 `pool_size` 改为 20、`max_overflow` 改为 20，总容量 40 与线程池令牌数一致；`pool_timeout` 改为 10 秒，异常时不无限挂起。每个线程最多持有一个请求级 Session，池容量不小于线程池上限可消除这类自锁。

### 2. `/api/home` 与 `/api/projects` 的 Issue 进度 N+1

- **证据**：基线 `/api/home` 每请求 25 条 SQL，`/api/projects` 22 条；两者都随项目数线性增长。慢 SQL 日志中 `SELECT issues.status, count(*) ... WHERE issues.project_id = ... GROUP BY issues.status` 出现 408 次，占基线 905 条慢 SQL 的 45%。代码路径：`project_dict` 与 `get_home` 的循环里逐项目调用 `issue_progress_counts`。
- **修复**：`app/domain/serialize.py` 新增 `issue_progress_counts_by_project(session, project_ids)`，用一条 `GROUP BY project_id, status` 查询返回所有项目的进度；`project_dict` 接受预计算进度；`list_projects` 与 `get_home` 使用批量结果。`get_home` 同时复用已加载的项目列表判断默认项目与过滤项目，去掉单独的默认项目查询和存在性查询。

### 3. `POST` 消息入队被全局锁与逐次开关连接池串行化

- **证据**：基线 `POST /api/conversations/{id}/messages` 冷延迟 137.56 ms、并发 10 p95 123.07 ms、RPS 122.6；并发 25 p95 257.56 ms。`app/worker/tasks.py` 的 `_defer` 用进程级 `_defer_lock` 包住每次 `defer_app.open()` / `defer_job` / 关闭，所有写请求共享一把锁并按请求重建 Procrastinate 同步连接池。
- **修复**：`_ensure_defer_open()` 在首次调用时打开同步 enqueue 池并缓存 App 实例，后续请求直接复用线程安全的 psycopg 连接池，进程退出时通过 `atexit` 关闭；同时 `app/domain/messages.py` 把 `_active_queue_count` 与 `_next_queue_order` 合并为一条聚合查询，无附件时跳过 `message_attachments` 查询。
- **边界**：SQL 条数只统计 SQLAlchemy 引擎；Procrastinate 入队的 psycopg SQL 不计入 12 / 10 条，但包含在接口延迟中。

### 4. 单请求内的重复查询

- **证据**：基线每请求 SQL 条数：`/api/session` 4 条（owner、默认项目、项目总数、provider），`/api/projects/{id}/overview` 8 条（其中 head version 又单独查一次，版本列表随后还会查），app 子域发布页 3–4 条（先查 Project 再查 Version）。
- **修复**：`get_session` 用一条带标量子查询的查询同时取默认项目与项目总数；`build_project_overview` 先从已加载的前 100 个版本里找 head version，找不到再回退单查；`resolve_app_version` 的 published 分支用 `Version JOIN Project` 一次取到可见版本。

## 优化项与前后对比

改动文件：

| 文件 | 改动 |
| --- | --- |
| `app/core/db.py` | 连接池 20 + 20、`pool_timeout=10` |
| `app/domain/serialize.py` | 批量 Issue 进度聚合；`project_dict` 支持预计算进度 |
| `app/api/home.py` | 复用项目列表；批量 Issue 进度；过滤项目从已加载列表校验 |
| `app/api/projects.py` | 列表接口批量 Issue 进度 |
| `app/domain/messages.py` | 队列计数与最大 queue_order 合并为一条查询；空附件跳过查询 |
| `app/worker/tasks.py` | 持久化 enqueue 连接池，移除全局锁；`atexit` 关闭 |
| `app/api/session.py` | 默认项目与项目总数合并查询 |
| `app/domain/overview.py` | 复用版本列表解析 head version |
| `app/domain/host.py` | published app 单条 JOIN 查询 |
| `app/api/static.py` | SPA 静态资源增加 `cache-control`：`/assets/*` 年度 immutable，index 与 SPA fallback `no-cache` |

未改 `frontend/src/**`、`.github/**`、`deploy/**`、`app/main.py`、`app/core/config.py`。

### SQL 条数前后对比

| 端点 | 基线 SQL | 优化后 SQL | 减少 |
| --- | --- | --- | --- |
| `GET /api/home` | 25 | 5 | −20 |
| `GET /api/projects` | 22 | 3 | −19 |
| `POST /api/conversations/{id}/messages` | 12 | 10 | −2 |
| `GET /api/projects/{id}/overview` | 8 | 7 | −1 |
| `GET /api/session` | 4 | 3 | −1 |
| `GET /`（app 子域发布 index） | 3（冷 4） | 2（冷 3） | −1 |
| `GET /assets/app.js`（app 子域） | 3 | 2 | −1 |
| 其余读端点 | 3–4 | 3–4 | 0 |

### 热测量前后对比（同一次运行，并发 10 样本 100 / 并发 25 样本 150）

| 端点 | 并发 10 p95 基线 → 优化 | 并发 10 RPS 基线 → 优化 | 并发 25 p95 基线 → 优化 | 并发 25 RPS 基线 → 优化 |
| --- | --- | --- | --- | --- |
| `GET /api/home` | 138.40 → 42.19 ms | 104 → 347 | 308.98 → 150.18 ms | 123 → 285 |
| `GET /api/projects` | 83.45 → 41.68 ms | 155 → 390 | 287.62 → 117.46 ms | 127 → 371 |
| `POST /api/conversations/{id}/messages` | 123.07 → 66.61 ms | 123 → 222 | 257.56 → 253.89 ms | 121 → 205 |
| `GET /api/session` | 50.73 → 35.35 ms | 392 → 558 | 115.31 → 297.15 ms | 315 → 187 |
| `GET /api/projects/{id}/overview` | 162.71 → 101.04 ms | 203 → 214 | 245.95 → 186.49 ms | 189 → 243 |
| `GET /api/projects/{id}` | 46.50 → 50.36 ms | 476 → 385 | 115.11 → 114.73 ms | 416 → 432 |
| `GET /api/conversations/{id}/messages` | 62.37 → 43.59 ms | 284 → 317 | 127.11 → 136.30 ms | 306 → 302 |
| `GET /api/projects/{id}/versions/tree` | 40.73 → 35.88 ms | 444 → 430 | 104.12 → 100.95 ms | 394 → 433 |
| `GET /api/versions/{id}` | 34.48 → 37.50 ms | 412 → 418 | 163.27 → 113.20 ms | 280 → 386 |
| `GET /`（SPA index） | 41.82 → 20.80 ms | 742 → 930 | 193.47 → 73.14 ms | 493 → 978 |

说明：

- `/api/home`、`/api/projects` 的 SQL 条数与 p95/RPS 改善方向一致，且 SQL 条数与项目数解耦，这是本轮最确定的两项收益。
- `/api/session` 并发 25 p95 从 115.31 ms 变成 297.15 ms，与 SQL 条数从 4 降到 3 的方向相反；同一时段其它端点波动很大，判断为主机负载噪声。第二次重复运行（未纳入提交结果）中该端点并发 25 p95 从 148.99 ms 降到 105.48 ms。SQL 条数是确定性指标，延迟对比应视为方向性。
- 静态资源端点在客户端不发送条件请求时，缓存头不改变单次响应延迟；`cache-control` 的收益体现在浏览器二次访问与中间缓存，本轮未做浏览器级验证。

### 并发 50 前后对比

| 端点 | 基线（60 样本探针） | 优化后（300 样本） |
| --- | --- | --- |
| `GET /api/session` 错误率 | 66.7%（40/60 HTTP 500） | 0%（0/300） |
| `GET /api/session` p50 / p95 / p99 | 30,644 / 31,227 / 31,246 ms | 113.41 / 315.58 / 393.46 ms |
| `GET /api/session` RPS | 1.92 | 288.25 |
| `GET /api/home` p50 / p95 / p99 | 未测（基线并发 50 在 `/api/session` 即触发连接池死锁） | 154.80 / 337.52 / 447.93 ms，0% 错误 |
| `GET /api/projects` p50 / p95 / p99 | 未测（同上） | 150.67 / 352.44 / 394.42 ms，0% 错误 |
| `POST /api/conversations/{id}/messages` p50 / p95 / p99 | 未测（同上） | 188.32 / 507.16 / 633.65 ms，0% 错误 |

优化后 14 个端点在并发 50、每端点 300 样本下全部 0 错误。并发 50 的 p95 仍高于并发 10/25，因为单进程 40 线程令牌下第 41–50 个并发请求只能排队；这是单进程模型的容量上限，而非故障。

### 前端 bundle 体积（`pnpm build`）

基线构建成功，耗时 5.04 s（优化后构建耗时 4.00 s，构建产物未改动）。`frontend/dist` 统计：

| 类型 | 文件数 | 原始字节 | gzip 字节（level 6） |
| --- | --- | --- | --- |
| JS | 56 | 2,209,844 | 724,183 |
| CSS | 2 | 170,747 | 31,699 |
| HTML | 1 | 601 | 355 |
| 其他（svg、字体等） | 17 | 144,255 | 144,369 |
| 合计 | 76 | 2,525,447 | 900,606 |

体积最大的 5 个文件：

| 文件 | 原始字节 | gzip 字节 |
| --- | --- | --- |
| `assets/index-DRwPIaJ8.js` | 404,313 | 127,437 |
| `assets/editor-setup-q-FGdCXh.js` | 289,392 | 92,113 |
| `assets/WorkspacePage-DMbgHt8P.js` | 253,212 | 74,494 |
| `assets/style-CsNGnTt4.js` | 245,673 | 83,095 |
| `assets/index-DhSUoek3.css` | 154,715 | 28,997 |

前端优化项（本轮不改 `frontend/src/**`）：

- 入口 `index-*.js` 404 KB、`editor-setup-*.js` 289 KB；CodeMirror / shiki 相关编辑器代码宜按需动态导入，避免首屏加载。
- 原始 2.53 MB、gzip 0.90 MB；生产入口（Ingress 或应用层）应启用 gzip/brotli 与长缓存，否则首屏传输按原始字节计。
- `WorkspacePage-*.js` 253 KB 与 `ProjectBadges-*.js` 89 KB 较大，后续可做路由级拆包审计。

## 目标值

以下目标用于后续回归，本轮只在共享高负载主机上测过，尚未在低负载独立 CI 上验证：

| 场景 | P95 目标 | 错误率目标 | 说明 |
| --- | --- | --- | --- |
| 读接口，并发 10，隔离环境 | ≤ 50 ms | 0% | `/api/home` 42 ms、`/api/projects` 42 ms、`/api/session` 35 ms 已接近；overview 101 ms 需继续拆分 |
| 写接口（仅入队，不含 worker），并发 10 | ≤ 100 ms | 0% | 当前 67 ms |
| 全部端点，并发 50 | ≤ 500 ms | 0% | 当前 0% 错误；p95 150–507 ms，`POST` 与 messages 略超 |
| 冷启动首请求 | ≤ 150 ms | 0% | 当前最大 42 ms（POST 入队） |
| 单读请求 SQL 条数 | ≤ 6 条 | — | 当前最大 overview 7 条，home 5 条，projects 3 条 |
| 前端首屏压缩后体积 | ≤ 400 KB gzip | — | 当前全量 JS gzip 724 KB，需拆包 |

## 未能优化部分与后续项

- **LLM 与 worker 流水线**：本轮不调用真实 LLM，`process_inbox` → Milo 决策 → ticket/attempt/build/eval 的时延由模型与外部工具决定，不在业务层 SQL 优化范围。`POST` 消息只测到入队并写入 `procrastinate_jobs`。
- **SSE 轮询**：`GET /api/projects/{id}/events` 当前默认每 0.5 s 对每个连接执行一次 `fetch_event_envelopes_after`，每次打开短 Session 并查询 `project_events`。多客户端连接时会形成固定 QPS 底噪；后续可评估退避轮询或 PostgreSQL `LISTEN/NOTIFY`。本轮未测 SSE，未计入优化。
- **数据库迁移与索引**：审查热路径后，现有索引覆盖主要谓词：项目列表 `(owner_token_hash, updated_at)`、Issue 进度 `(project_id, status)`、消息列表 `(conversation_id, created_at)`、版本 `(project_id, number)`、请求 `(project_id, status)`、事件 `(project_id, seq)`、slug 唯一索引。20 项目 / 300 Issue 数据集下未出现缺索引导致的慢查询，因此不新增 `alembic/versions/0003_perf_indexes.py`。如果单会话消息增长到数万条，可评估 `(conversation_id, created_at DESC, queue_order DESC, id DESC)` 复合索引。
- **连接池与多副本**：每进程最多 40 条数据库连接（`pool_size=20 + max_overflow=20`）。当前 `deploy/k8s/web.yaml` 为 1 副本，加 worker、defer 池与 sandbox 后总量仍在 PostgreSQL 默认 `max_connections=100` 内；如果扩容 web 副本，应同步评估 PgBouncer 或把 AnyIO 线程令牌上限调低到 20 并把连接池调到同等容量，不应直接按副本数线性叠加 40 连接。
- **静态资源与压缩**：`app/api/static.py` 已加缓存头，但 Starlette `FileResponse` 每次请求仍会打开文件且不压缩；是否在应用层加 gzip 或交给 Ingress，应结合生产反向代理配置确认，本轮未改。
- **多进程缓存**：`app_host.py` 已有进程内 `_ASSET_CACHE`（上限 32 个版本 dist）；未新增跨进程缓存，避免多副本失效一致性问题。
- **性能基线未纳入 CI**：`scripts/perf/` 需要本机 PostgreSQL 与空闲主机，当前不适合直接做 PR 门禁；后续宜在独立低负载 runner 上定时跑并把 SQL 条数作为硬断言。

## 复现命令

```bash
# 1. 同步环境并构建前端
uv sync --frozen
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build

# 2. 运行当前代码（优化后）的完整基准
uv run python scripts/perf/run_perf.py \
  --label optimized \
  --concurrency 10,25,50 \
  --samples 100,150,300 \
  --out scripts/perf/results/optimized.json

# 3. 在基线提交上复现基线（避免修改当前 worktree）
git worktree add --detach /tmp/sa-perf-base 61613ce7e31ebe6c39f6704d08f9ef949fca33ae
cp -R scripts/perf /tmp/sa-perf-base/scripts/perf
ln -s "$PWD/frontend/node_modules" /tmp/sa-perf-base/frontend/node_modules
cd /tmp/sa-perf-base
uv run python scripts/perf/run_perf.py \
  --label baseline \
  --concurrency 10,25 \
  --samples 100,150 \
  --out baseline.json

# 4. 复现基线并发 50 连接池故障（单端点 60 样本）
uv run python scripts/perf/run_perf.py \
  --label baseline-c50-probe \
  --only "GET /api/session" \
  --concurrency 50 \
  --samples 60 \
  --skip-frontend-build \
  --out baseline-c50-probe.json

# 5. 验证
uv run ruff check .
uv run pytest -q
```

本次实验的原始输出保存在 `scripts/perf/results/baseline.json`、`scripts/perf/results/baseline-c50-probe.json`、`scripts/perf/results/optimized.json`。
