# 后端性能实验与优化记录（第二轮）

本文记录 2026-12-29 对 Super Atoms 业务层热路径做的第二轮性能实验。目标是在 2026-12-28 第一轮（[`performance.md`](./performance.md)）基础上继续压缩单请求可避免的工作量：剩余 SQL 往返、响应体积、静态文件重复读取、app 子域解析，以及沙箱构建/验证的耗时拆分；同时把「100x 目标」逐维度量化，说明哪些做到了、哪些受固定成本约束。

## 结论

本轮在 `main`（`f69bf9f`）上落 6 组行为不变的低风险改动，全部测试通过（`uv run pytest -q`：601 passed, 1 skipped；前端 typecheck / 321 tests / build 通过）。

- **响应压缩**：新增纯 ASGI 的单块响应 gzip 中间件。大 JSON 响应体积降到原来的 10%–26%，SPA 入口 JS 从 458,952 B 降到 145,739 B（−68.2%）。
- **SPA 静态文件缓存**：内存缓存 + 预压缩 + ETag/If-None-Match/Last-Modified/304 + Range 回退；首字节后的静态请求不再每次打开文件。
- **app 子域单查询解析**：可见 Version 与最新 Artifact 元数据合并为 1 条 SQL（原 2 条），dist 的 gzip 变体按 artifact 版本缓存。
- **项目聚合 SQL 合并**：Issue 进度与项目查询合并为 1 条 SQL，`/api/home` 5→4、`/api/projects` 3→2、`/api/projects/{id}` 3→2、`/api/projects/{id}/overview` 7→6。
- **`/api/session` 合并查询**：默认项目、项目数、系统 provider 是否存在合并为 1 条 SQL（3→2）。
- **入队项目活跃时间直写**：`POST /api/conversations/{id}/messages` 去掉先 `SELECT` 再 `UPDATE`（12→11）。

确定性结果（同机、同 seed、同口径）：

| 指标 | 第二轮基线（main） | 第二轮优化后 | 变化 |
| --- | --- | --- | --- |
| `/api/home` SQL | 5 | 4 | −1（对第一轮原始基线 25 → 4，−84%） |
| `/api/projects` SQL | 3 | 2 | −1（对 22 → 2，−91%） |
| `/api/projects/{id}` SQL | 3 | 2 | −1 |
| `/api/projects/{id}/overview` SQL | 7 | 6 | −1（对 8 → 6） |
| `/api/session` SQL | 3 | 2 | −1（对 4 → 2） |
| `POST /api/conversations/{id}/messages` SQL | 12 | 11 | −1 |
| app 子域静态冷 SQL | 3 | 2 | −1（对 4 → 2） |
| app 子域静态热 SQL | 2 | 1 | −1（对 3 → 1） |
| `GET /api/conversations/{id}/messages` 字节 | 20,786 | 2,229 | −89.3% |
| `GET /api/projects` 字节 | 11,464 | 1,153 | −89.9% |
| `GET /api/projects/{id}/overview` 字节 | 8,970 | 1,729 | −80.7% |
| SPA 入口 JS 字节（传输） | 458,952 | 145,739 | −68.2% |
| 并发 50 错误率（14 端点） | 0% | 0% | 保持 0% |

延迟受共享主机负载影响仍然很大：同一份代码在 2026-12-29 12:56（负载约 36）与 13:12（负载约 12–13）的结果相差 2–4 倍。因此延迟对照只使用**同一低负载窗口内的配对运行**（`round2-baseline-lowload.json` 与 `round2-optimized-lowload.json`），且仍只作方向性参考；SQL 条数、响应字节（`content-length`）、错误率是确定性指标。

## 实验设计

### 环境与口径

与第一轮一致，脚本为 `scripts/perf/run_perf.py`、`scripts/perf/perf_server.py`、`scripts/perf/seed.py`：

- macOS arm64、8 逻辑核、Python 3.13.7、PostgreSQL 16.16、单个 uvicorn 进程（单 worker，`access_log=False`，`LOG_LEVEL=WARNING`）。
- 临时 PostgreSQL 集群（随机端口，`max_connections=200`），Alembic 迁移到 head、安装 Procrastinate schema、seed 系统 provider 与模板；不调用真实 LLM。
- 数据集：1 owner、20 项目、每项目 15 Issue（主项目 300 Issue）、主项目 20 Version、1 个 50 条 Message 的会话、1 个 pending Request、31 条 ProjectEvent、60 个 POST 轮转空会话、1 个已发布 Version 与 2 文件 Artifact。
- 冷测量：新服务进程内每端点 1 次；热测量：新服务进程，预热 5 次，再按并发 10/25/50、样本 100/150/300 发送。分位数 nearest-rank，错误 = 状态码不在预期集合。
- **本轮新增口径说明**：当前 `main` 比第一轮基线提交（`61613ce`）多了限流中间件。按 `docs/engineering/limits.md`，本地压测通过环境变量把各项限流阈值临时调高（不关闭中间件本身），避免每个端点 300+ 次请求触发 429：
  `RATE_LIMIT_API_REQUESTS=1000000 RATE_LIMIT_API_IP_REQUESTS=1000000 RATE_LIMIT_MESSAGES_PER_OWNER=1000000 RATE_LIMIT_MESSAGES_PER_CONVERSATION=1000000`。
  第一轮 `scripts/perf/results/*.json` 来自旧提交，不含限流中间件，两者延迟不能直接横比。
- SQL 条数仍是 SQLAlchemy 引擎上的 `before/after_cursor_execute` 计数，不含 Procrastinate psycopg 入队 SQL。
- 响应字节取 `content-length`（压缩后）；`httpx` 自动解压后再计延迟。因此「字节」衡量的是应用到客户端之间的传输体积，不是解压后的 JSON 大小。

### 运行的记录

| 文件 | 说明 |
| --- | --- |
| `scripts/perf/results/round2-baseline.json` | 当前 `main` 基线，高负载窗口（load avg ≈ 36），含前端构建统计 |
| `scripts/perf/results/round2-baseline-lowload.json` | 当前 `main` 基线，低负载窗口（load avg ≈ 12–13），配对对照 |
| `scripts/perf/results/round2-optimized.json` | 优化后，中负载窗口（含前端构建统计） |
| `scripts/perf/results/round2-optimized-lowload.json` | 优化后，低负载窗口（load avg ≈ 13），配对对照 |

优化后低负载运行相对基线低负载运行的主要变化（`c10 p95` / `c50 p95` / RPS，方向性）：

| 端点 | c10 p95 基线→优化 | c50 p95 基线→优化 | c50 RPS 基线→优化 | 响应字节 c10 基线→优化 |
| --- | --- | --- | --- | --- |
| `GET /health/live` | 24.34→29.97 ms | 131.02→134.81 ms | 1136→1105 | 42→42 |
| `GET /api/session` | 39.72→41.48 ms | 178.97→217.47 ms | 479→461 | 333→333 |
| `GET /api/home` | 40.61→51.49 ms | 285.01→458.21 ms | 298→199 | 5,371→1,359 |
| `GET /api/projects` | 38.76→73.24 ms | 243.35→273.65 ms | 333→317 | 11,464→1,153 |
| `GET /api/projects/{id}` | 44.57→83.70 ms | 301.21→299.39 ms | 401→333 | 660→411 |
| `GET /api/projects/{id}/overview` | 46.10→51.69 ms | 308.25→390.55 ms | 255→212 | 8,970→1,729 |
| `GET /api/conversations/{id}/messages` | 99.06→48.93 ms | 357.68→302.01 ms | 240→259 | 20,786→2,229 |
| `POST /api/conversations/{id}/messages` | 60.30→63.75 ms | 659.74→561.02 ms | 155→169 | 408→408 |
| `GET /api/projects/{id}/versions/tree` | 50.41→48.60 ms | 229.57→330.92 ms | 371→246 | 6,654→1,121 |
| `GET /api/versions/{id}` | 44.51→37.80 ms | 235.57→488.23 ms | 370→232 | 639→393 |
| `GET /`（SPA index） | 19.15→20.61 ms | 138.43→139.91 ms | 1001→954 | 514→318 |
| `GET /app-host /` | 27.72→34.37 ms | 145.95→146.71 ms | 524→533 | 59→59 |
| `GET /app-host /assets/app.js` | 80.31→23.61 ms | 143.50→150.10 ms | 516→594 | 24→24 |
| `GET /assets/index-*.js`（SPA） | 37.90→22.95 ms | 254.66→150.83 ms | 539→667 | 458,952→145,739 |

读法：确定性收益是 SQL 条数与字节数；延迟在配对运行中方向不一致（有的端点变快，有的被 CPU 压缩成本或主机噪声拖慢），不能把全部延迟变化归因于本轮改动。`GET /assets/index-*.js` 的冷启动首次请求从 1.86 ms 变为 24.10 ms，是一次性的文件读取 + gzip 预压缩成本（约 20 ms，进程级缓存后消失），热请求 p50 为 9.76→10.46 ms。线上首屏只在发布后第一个请求付这一次成本。

## 瓶颈定位与本轮改动

### 1. 响应体积：API JSON 与静态资源没有压缩

- **证据**：第二轮基线中 `GET /api/conversations/{id}/messages` 每次响应 20,786 B、`GET /api/projects` 11,464 B、`GET /api/projects/{id}/overview` 8,970 B、SPA 入口 JS 458,952 B；`app/api/static.py` 用 `FileResponse` 直接返回原始文件，应用层没有 gzip/brotli。
- **机制**：响应体是 JSON 或文本 JS/CSS/HTML，gzip 对文本可压缩 60%–90%；在带宽受限或移动网络下，传输体积直接决定首屏与接口耗时。本轮在本地回环测延迟，收益主要体现在字节数；真实网络还受 TLS/并发连接与带宽影响。
- **改动**：新增 [`app/api/compression.py`](../../app/api/compression.py) 的 `ResponseCompressionMiddleware`（纯 ASGI，最外层），只压缩满足以下条件的响应：状态 2xx 且非 204/206、有 `content-length` 且 ≥ 512 B、可压缩媒体类型、客户端接受 gzip、没有既有 `content-encoding`、响应体是单块（`more_body=false`）。加 `content-encoding: gzip`、`vary: Accept-Encoding` 与压缩后的 `content-length`。SSE（`text/event-stream`）与流式文件响应不经过压缩路径。`app/main.py` 注册该中间件。
- **结果**：见上表字节列；`/api/session`（333 B）与 app 子域小文件（24–59 B）低于阈值不压缩。

### 2. SPA 静态文件重复打开、无 gzip、无 304

- **证据**：基线 `GET /assets/index-*.js` 每次请求都走 Starlette `FileResponse` 的 stat/open/分块读取；无 `content-encoding`；虽然 `FileResponse` 支持 `If-None-Match`，但浏览器首次加载仍传 459 KB 原始 JS。
- **改动**（[`app/api/static.py`](../../app/api/static.py)）：
  - 增加进程内 LRU 缓存（最多 128 个文件，按 `(绝对路径, size, mtime_ns)` 校验），缓存原始字节与 gzip 变体；首次加载的读取/压缩放到 `anyio.to_thread`，避免阻塞事件循环。
  - 对可压缩且 ≥ 512 B 的文件，按 `Accept-Encoding` 返回预压缩变体，带 `content-encoding: gzip`、`vary: Accept-Encoding`、内容协商 ETag（原始与 `-gzip` 变体区分）。
  - 支持 `If-None-Match` / `If-Modified-Since` → 304，`HEAD` 保持相同表示的 `content-length`；带 `Range` 的请求回退到原 `FileResponse` 路径，保留字节范围语义。
- **结果**：SPA 入口 JS 传输字节 458,952→145,739（−68.2%）；缓存命中路径只做一次 stat + 字典查找；新增测试覆盖 gzip、`identity`、ETag/304 与 Range 206。

### 3. app 子域每次请求解析两次 SQL

- **证据**：基线 app Host 的静态请求（`GET /`、`GET /assets/app.js`）每条都执行 2 条 SQL：`resolve_app_version` 查可见 Version，`load_app_dist` 再查最新 Artifact 元数据；Artifact 的 `files` JSONB 在缓存未命中时才需要读取。
- **改动**（[`app/domain/host.py`](../../app/domain/host.py)、[`app/api/app_host.py`](../../app/api/app_host.py)）：
  - 新增 `resolve_app_version_with_artifact`，用一条 `SELECT versions..., artifacts.id/created_at/file_count/total_bytes`（带最新 artifact 的关联子查询）同时返回可见 Version 与最新 Artifact 元数据，不读取大 JSONB。
  - `load_app_dist_entry` 使用预解析的元数据构造缓存键；稳态命中 `_ASSET_CACHE` 时不再查 `artifacts.files`。
  - dist 文件超过 512 B 且可压缩时，按 `(version, artifact, path)` 缓存 gzip 变体（`_DIST_GZIP_CACHE`），`clear_app_asset_cache()` 一并清理。
- **结果**：app 子域静态冷 SQL 3→2、热 SQL 2→1。基准 fixture 的 app.js 只有 24 B，低于压缩阈值，字节不变；真实较大的 app dist 才会触发缓存压缩。`GET /app-host /assets/app.js` c10 p95 80.31→23.61 ms、c10 RPS 389→699（配对低负载运行，方向性）。

### 4. 项目列表 / 首页 / 详情 / 概览的 Issue 进度多一次查询

- **证据**：第一轮已把逐项目 N+1 合并成一条 `GROUP BY project_id, status`，但 `home`、`projects`、`projects/{id}`、`overview` 仍然先查 Project 再查 Issue 进度（2 条 SQL）。
- **改动**（[`app/domain/serialize.py`](../../app/domain/serialize.py)、[`app/api/home.py`](../../app/api/home.py)、[`app/api/projects.py`](../../app/api/projects.py)、[`app/domain/overview.py`](../../app/domain/overview.py)）：
  - 新增 `project_with_progress_select()`：`Project LEFT OUTER JOIN Issue`（限定 4 个状态）配合 `COUNT(*) FILTER (WHERE status = ...)` 与 `GROUP BY Project.id`，一条 SQL 同时返回项目行与 todo/in_progress/in_review/done 计数；PostgreSQL 允许按主键分组后选择 Project 其余列。
  - `list_projects`（含分页）、`get_home`、`get_project`、`get_project_overview` 改用该查询；`build_project_overview` 新增可选 `issue_progress` 参数（Milo 工具调用等未传参的路径保持原查询）。
  - 删除不再使用的 `issue_progress_counts_by_project`。
- **结果**：`/api/home` 5→4、`/api/projects` 3→2、`/api/projects/{id}` 3→2、`/api/projects/{id}/overview` 7→6。返回结构与计数完全一致，现有 Issue/项目/概览测试通过。

### 5. `/api/session` provider 查询合并

- **证据**：基线每个 `GET /api/session` 3 条 SQL：owner 查询、默认项目 + 项目数、`system_provider_configured` 查询。
- **改动**（[`app/api/session.py`](../../app/api/session.py)）：把 provider 存在性作为标量子查询放入默认项目查询（`SELECT projects.*, (SELECT count(*) ...), (SELECT providers.id ... LIMIT 1)`），仅在缺少默认项目的回退分支才单独查 provider。环境变量没有系统 key 时仍按原逻辑返回 `system_provider_ok=false`。
- **结果**：`/api/session` 3→2 条 SQL。

### 6. 消息入队对 Project 的 SELECT + UPDATE

- **证据**：`enqueue_message` 用 `session.get(Project, ...)` 加载项目再改 `last_activity_at`，在会话 POST 路径上产生 1 条 SELECT + 1 条 UPDATE。基线 `POST /api/conversations/{id}/messages` 共 12 条 SQL（含 owner、会话/项目、token 预算 2 条、会话 advisory lock、队列聚合、INSERT message、INSERT inbox_event、INSERT project_event、Project SELECT、UPDATE conversation、UPDATE project）。
- **改动**（[`app/domain/messages.py`](../../app/domain/messages.py)）：改为直接 `UPDATE projects SET last_activity_at = :now WHERE id = :project_id`。语义相同，少一次 SELECT。
- **结果**：POST 12→11 条 SQL。

## 沙箱（builder-sandbox）测量

本轮未改沙箱代码，只做了一次本机基线测量（临时 `SANDBOX_TMP_ROOT` 与已预热的 npm 离线缓存；未启动 Docker）：

- 预热离线 npm 缓存：`npm run warm-cache` 干净缓存约 41.8 s（缓存约 275 MB，与 README 记录的 51.7 s 同量级，主机负载不同）。
- `POST /internal/build-and-verify`（fixtures/starter，`capture_screenshot:false`）4 次：总耗时 **2,450–3,501 ms**；其中 `build.duration_ms`（npm install --offline + npm run build）**1,172–1,907 ms**，余下 verify 约 **1,234–1,787 ms**。
- Playwright Chromium（本机 Chrome for Testing，headless）单独测量：首次 launch **1,281 ms**，预热后 launch **191–204 ms**、newContext+newPage **187–191 ms**、close **57–83 ms**。verify 还包含固定 `VERIFY_DEFAULTS.settle_ms = 500 ms` 等待。
- 瓶颈排序：verify ≈ 50%（Chromium 启动/上下文 ≈ 0.4 s + 固定 500 ms settle + 页面加载）、npm install+build ≈ 40%–50%。

可做但本轮未做的低风险/高风险项：

1. **复用 Chromium 进程**（预期每请求省约 0.4 s，占总耗时 13%–17%）：按 executablePath 维护单例 browser，每请求新建 context/page，崩溃自动重建，空闲定时关闭。风险在进程生命周期、并发隔离与退出清理（测试脚本直接调用 `verifyDist`，若遗留浏览器会挂住进程），并且 `npm test` 未在本轮验证，故只列为建议。
2. **基础 node_modules 快照/硬链接**：把白名单依赖的安装结果按 lockfile 哈希缓存在磁盘，构建时用硬链接或 `cp -al` 代替每次 `npm install --offline`，可能再省 0.5–1 s；需要处理平台二进制与磁盘配额，风险中等。
3. 不能动 `VERIFY_DEFAULTS.settle_ms`（冻结契约，删掉 500 ms 会改变验证语义）。

## 「100x 意味着什么」

第一轮文档的目标是「排除第三方 LLM 时延，在业务层继续逼近 100x」。把三轮数字放在一起看：

| 维度 | 第一轮原始基线（旧提交 `61613ce`） | 第一轮优化后 | 第二轮结果（当前 `main`） | 相对原始基线 |
| --- | --- | --- | --- | --- |
| `/api/home` SQL | 25 | 5 | 4 | 6.25x 更少 |
| `/api/projects` SQL | 22 | 3 | 2 | 11x 更少 |
| `/api/projects/{id}/overview` SQL | 8 | 7 | 6 | 1.33x 更少 |
| `/api/session` SQL | 4 | 3 | 2 | 2x 更少 |
| `POST /api/conversations/{id}/messages` SQL | 12 | 10 | 11（当前 main 多了 token 预算 2 条查询） | 约 1.1x 更少（不可直接横比） |
| app 子域静态资源 SQL | 3–4 | 2–3 | 1（冷 2） | 3–4x 更少 |
| 并发 50 `/api/session` 错误率 / RPS | 66.7% / 1.92 | 0% / 288 | 0% / 461–479（低负载配对） | 错误消除；RPS 约 240x |
| `GET /api/home` c10 p95 | 138 ms（第一轮文档） | 42 ms | 51 ms（配对）；高负载 216 ms | 约 2.7x（方向性，跨机器/负载不可直接比） |
| `/api/conversations/{id}/messages` 字节 | 未记录 | 20.8 KB（未压缩） | 2.2 KB（gzip） | 约 9.3x 更小（相对第二轮基线 9.3x） |
| SPA 入口 JS 传输字节 | 未记录 | 404 KB 原始 / 127 KB gzip（未启用服务端 gzip） | 459 KB 原始 / 146 KB gzip（应用层 gzip 后 146 KB） | 比第一轮大（前端新增功能），但传输启用压缩后为 146 KB |
| 全量 JS gzip | 未记录 | 724 KB | 917 KB | 变大（功能增长） |

诚实的结论：

- **已经达到「数量级」收益的维度**：数据库往返数（home 6.25x、projects 11x、app 静态 3–4x）、响应文本传输字节（8–10x）、并发 50 的可用性（从连接池雪崩到 0 错误，session 吞吐约 240x）。这些维度上「100x」有的已接近或超过（但并发吞吐的 240x 是从失败态恢复，不应等同于稳态 100x）。
- **远未达到 100x 的维度**：单请求端到端 p50/p95。配对的低负载运行里 p50 多在 3–30 ms，基线也多在同量级；100x 意味着 0.03–0.3 ms 级单请求，这在「FastAPI 同步端点 + AnyIO 线程池 + PostgreSQL 本地往返（约 0.3–1 ms/条）+ Python JSON/gzip + 单机共享 CPU」下不可能达到。再往上只能换架构（如把热接口改成异步连接池/批量 RPC、减少线程切换、或加进程副本），而不是继续抠 SQL 条数。
- **前端首屏体积没有变好**：服务端 gzip 把入口 JS 从 459 KB 降到 146 KB 传输，但入口本身仍包含 react-dom（约 202 KB minified）、react-router（约 39 KB）、radix tooltip 相关（约 50 KB）、`cn`（约 26 KB）及业务代码；没有安全且低风险的进一步拆包方案（见下）。
- **约束**：本机负载均值在 10–36 波动，延迟噪声可达 2–4 倍；共享主机上并发压测不能长时间满核跑。真实线上还受 Ingress、TLS、跨区网络、LLM 调用、worker 流水线影响，这些都不在本轮范围。

## 限制与未做项

- **限流口径**：压测把限流阈值调高以测业务层；若线上限流阈值（默认 300 次/分钟/owner）生效，高并发压测会得到 429，属于预期行为而非性能回归。`scripts/perf/README.md` 已补充说明。
- **压缩 CPU 成本**：gzip 在 Python 进程内完成；大响应的压缩 CPU 会计入事件循环/线程时间。本轮未对大文件（>1 MB JSON）或持续高并发下的 CPU 占用单独做 profile；生产若 Ingress 已启用 gzip/brotli，可评估关闭应用层压缩或只保留静态文件预压缩，避免重复压缩。
- **缓存一致性**：SPA 静态缓存与 app dist gzip 缓存都在单进程内，按文件 mtime/artifact 元数据失效；多副本发布时每个进程独立缓存，首次请求各自预热（各付一次约 20 ms 的静态 JS 压缩）。
- **owner 鉴权查询未缓存**：所有需要登录的接口仍有 1 条 `SELECT owners`。可加进程内短 TTL 缓存省掉，但需要处理 owner 删除/数据库重置/多副本失效，收益是每请求 1 条 SQL（约 0.3–0.5 ms），风险高于本轮改动，未做。
- **`POST` token 预算两条 SQL 未合并**：`_usage_rows` 与 `Policy` 查询各 1 条，可合并为 1 条但可读性/测试风险上升；`lock_conversation` advisory lock 也不能和会话查询简单合并（顺序与死锁约束），未做。
- **消息列表附件查询**：`GET /api/conversations/{id}/messages` 仍固定 4 条 SQL（owner、会话、消息、附件）；无附件时附件查询是空结果，但仍有一次往返。可做 LEFT JOIN 聚合或按需跳过，未做。
- **SSE 轮询**：`GET /api/projects/{id}/events` 默认每 0.5 s 在 `asyncio.to_thread` 里开短 Session 执行一次 `fetch_event_envelopes_after`。本轮未测、未改；建议后续考虑空闲退避（需评估事件延迟语义）或 PostgreSQL LISTEN/NOTIFY。
- **前端拆包**：路由级懒加载已存在（`App.tsx` 所有页面 lazy，Workspace 的 Canvas/Files/Preview/Overview 也 lazy）；`index-*.js` 的组成已用 sourcemap 归因（react-dom 202 KB、react-router 39 KB、radix tooltip 依赖约 50 KB、`cn` 约 26 KB、业务代码其余）。唯一可观的低风险候选是把 `TooltipProvider` 移出入口，但会让多数页面首次加载时多一次异步依赖或延迟渲染，收益约 13 KB gzip，本轮不做。
- **沙箱**：见上节，只测量未改代码；本轮未运行 `builder_sandbox npm test`（未修改沙箱文件）。测量时安装了 `builder_sandbox/node_modules` 并预热了 `.cache/npm-cache`（均 gitignore，交付前已清理）。
- **未纳入 CI**：性能基线仍依赖本机 PostgreSQL 与低负载窗口，不适合作为 PR 门禁；建议在独立低负载 runner 上定时跑，并把 SQL 条数与响应字节作为硬断言（这是确定性指标）。

## 复现命令

```bash
# 1. 同步环境并构建前端
uv sync --frozen
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build

# 2. 当前代码（优化后）的完整基准；限流阈值调高以避免 300+ 样本触发 429
RATE_LIMIT_API_REQUESTS=1000000 \
RATE_LIMIT_API_IP_REQUESTS=1000000 \
RATE_LIMIT_MESSAGES_PER_OWNER=1000000 \
RATE_LIMIT_MESSAGES_PER_CONVERSATION=1000000 \
uv run python scripts/perf/run_perf.py \
  --label round2-optimized \
  --concurrency 10,25,50 \
  --samples 100,150,300 \
  --out scripts/perf/results/round2-optimized.json

# 3. 复现当前 main 基线（不修改本 worktree）
git worktree add --detach /tmp/sa-perf-r2-base f69bf9fcda621400fdd5866048cf852b27deb536
ln -s "$PWD/frontend/dist" /tmp/sa-perf-r2-base/frontend/dist
ln -s "$PWD/.venv" /tmp/sa-perf-r2-base/.venv
cd /tmp/sa-perf-r2-base
RATE_LIMIT_API_REQUESTS=1000000 \
RATE_LIMIT_API_IP_REQUESTS=1000000 \
RATE_LIMIT_MESSAGES_PER_OWNER=1000000 \
RATE_LIMIT_MESSAGES_PER_CONVERSATION=1000000 \
uv run python scripts/perf/run_perf.py \
  --label round2-baseline \
  --concurrency 10,25,50 \
  --samples 100,150,300 \
  --skip-frontend-build \
  --out "$OLDPWD/scripts/perf/results/round2-baseline.json"
```
