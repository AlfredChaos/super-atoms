# 性能基准脚本

`scripts/perf/` 提供一套可重复的后端性能实验。脚本启动隔离的临时 PostgreSQL 集群、迁移数据库、写入固定数据集、启动真实 uvicorn 进程，然后对热路径发请求并输出 JSON。脚本不调用真实 LLM，不连接线上环境，不写入仓库跟踪的 `.env`。

## 文件

| 文件 | 作用 |
| --- | --- |
| `run_perf.py` | 入口：起临时 PostgreSQL、迁移、seed、启动 uvicorn、冷/热测量、聚合 JSON |
| `seed.py` | 固定数据集：1 个 owner、20 个项目、每个项目 15 个 Issue、主项目 20 个 Version / 50 条 Message / 1 个 pending Request / 31 条 ProjectEvent / 已发布 Artifact、60 个 POST 目标会话 |
| `perf_server.py` | 仅基准使用的 ASGI 包装：SQLAlchemy 事件监听统计每请求 SQL 条数与耗时，响应头返回 `x-perf-sql-count` / `x-perf-sql-ms`，慢 SQL 写入 JSONL |
| `results/` | 已记录的实验输出：`baseline.json`、`baseline-c50-probe.json`、`optimized.json`，以及第二轮 `round2-baseline*.json`、`round2-optimized*.json` |

## 命令

```bash
# 在仓库根目录执行；需要 uv、pnpm、本机 PostgreSQL 16（initdb/pg_ctl）
uv sync --frozen
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build

# 完整热路径：冷启动一次 + 并发 10 / 25 / 50
uv run python scripts/perf/run_perf.py \
  --label optimized \
  --concurrency 10,25,50 \
  --samples 100,150,300 \
  --out scripts/perf/results/optimized.json

# 只测指定端点（名称子串匹配），用于复现并发 50 连接池故障
uv run python scripts/perf/run_perf.py \
  --label baseline-c50-probe \
  --only "GET /api/session" \
  --concurrency 50 \
  --samples 60 \
  --skip-frontend-build \
  --out scripts/perf/results/baseline-c50-probe.json

# 当前 main 上跑完整热路径时请调高限流阈值（避免 300+ 样本触发 429）
RATE_LIMIT_API_REQUESTS=1000000 \
RATE_LIMIT_API_IP_REQUESTS=1000000 \
RATE_LIMIT_MESSAGES_PER_OWNER=1000000 \
RATE_LIMIT_MESSAGES_PER_CONVERSATION=1000000 \
uv run python scripts/perf/run_perf.py \
  --label round2-optimized \
  --concurrency 10,25,50 \
  --samples 100,150,300 \
  --out scripts/perf/results/round2-optimized.json
```

`run_perf.py` 默认每次运行都执行 `pnpm build`；已构建过可加 `--skip-frontend-build`。临时 PostgreSQL 集群、seed 数据、服务日志都在系统临时目录，运行结束自动停止并删除。

## 口径

- **隔离栈**：临时 PostgreSQL 16 集群（随机端口，`max_connections=200`）+ 单个 uvicorn 进程（单 worker，`access_log=False`，`LOG_LEVEL=WARNING`）+ 真实 `app.main:create_app()`。
- **认证**：seed 生成 owner token，请求带 `Cookie: sa_owner=<token>`；写请求带 `Origin`，与 `PUBLIC_BASE_URL` 一致。
- **冷**：新启动的 uvicorn 进程内，每个端点依次发 1 次请求，记录延迟与 SQL 条数。结果包含首次连接、首次编译 SQL 等一次性成本。
- **热**：新启动的 uvicorn 进程，每个端点在每个并发档前先顺序预热 5 次，再按指定并发与样本数发请求。默认 `10 -> 100`、`25 -> 150`、`50 -> 300`。
- **分位数**：nearest-rank 法计算 p50 / p95 / p99。
- **RPS**：样本数除以该端点该并发档的墙钟耗时。
- **错误率**：状态码不在端点预期集合（GET 多为 200，POST 为 202）即算错误，包含 4xx 与 5xx。
- **响应字节**：`response_bytes` 取自响应的 `content-length`；第二轮起应用层启用 gzip，客户端自动解压后统计，因此该值衡量传输体积，详见 `docs/engineering/performance-round2.md`。
- **SQL 条数**：SQLAlchemy 引擎上的 `before/after_cursor_execute` 事件计数，包含 SELECT / INSERT / UPDATE / DELETE，按请求隔离。不包含 Procrastinate 通过独立 psycopg 连接池写入 `procrastinate_jobs` 的 SQL，因此 `POST /api/conversations/{id}/messages` 的真实数据库往返多于表中 SQL 条数。
- **慢 SQL**：单条语句耗时 ≥ `--slow-sql-ms`（默认 5 ms）写入 JSONL；结果按 SQL 前缀聚合次数、最大耗时、平均耗时。
- **前端 bundle**：`pnpm build` 输出与 `frontend/dist` 文件统计；gzip 列为 zlib level 6 压缩后的字节数。
- **已知噪声源**：实验与其它进程共享同一台 8 核 macOS 主机；`docs/engineering/performance.md` 记录的实验期间系统负载均值约 11–16，第二轮期间在 10–36 波动。绝对延迟含 CPU 竞争，SQL 条数、响应字节、错误率与并发 50 的失败行为不受此影响。
- **限流**：当前 `main` 的限流中间件默认每个 owner 300 次/分钟，完整基准（每端点 300 样本 + 预热）会触发 429。压测时按 `docs/engineering/limits.md` 的约定把阈值调高（保留中间件本身），例如在命令前加：
  `RATE_LIMIT_API_REQUESTS=1000000 RATE_LIMIT_API_IP_REQUESTS=1000000 RATE_LIMIT_MESSAGES_PER_OWNER=1000000 RATE_LIMIT_MESSAGES_PER_CONVERSATION=1000000`。

## 输出结构

`results/*.json` 顶层字段：

| 字段 | 内容 |
| --- | --- |
| `metadata` | 标签、时间、git HEAD、Python/平台/CPU 数、数据集规模、并发与样本数、口径说明、前端构建与 bundle 统计 |
| `cold` | 每个端点 1 条记录：状态、延迟、SQL 条数/耗时、响应字节 |
| `warm` | 每个端点按并发档（`"10"`/`"25"`/`"50"`）聚合：错误率、状态码分布、RPS、延迟分位、SQL 统计、响应字节 |
| `slow_sql` | 慢 SQL 总条数与耗时最高的 15 条聚合 |

## 注意

- 脚本写 `DATABASE_URL`、`SYSTEM_LLM_API_KEY=sk-perf-placeholder-not-a-real-key` 等环境变量到子进程，仅用于本地运行；不会写入仓库文件。
- `POST /api/conversations/{id}/messages` 不启动 worker，消息停在 queued；seed 准备 60 个空会话并在样本间轮转，避免单会话 20 条队列上限触发 409。
- 复现优化前基线时，应在 `61613ce7e31ebe6c39f6704d08f9ef949fca33ae` 等基线提交上运行同一脚本，不能直接对优化后的代码运行 `--label baseline`。
