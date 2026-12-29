# GATE-S0 独立验证记录（干净环境）

> **验证日期**：2026-12-28（本机 2026-12-27 22:00Z 前后；最终复评 2026-12-28T22:34Z）· **对应 issue**：GitHub #10（GATE-S0）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main` 提交 `9779cb5`（含 S0-01..04 与 follow-ups）；分支 `gate-s0-verify`（基于 `origin/main`）。**最终复评基于 `main@665554c`（含 B-1..B-3/S-2 修复）与线上部署 `a92b532`；原 FAIL 记录保留，关闭证据见 §8。**
> **结论入口**：[`../../gate-s0.md`](../../gate-s0.md)；集中 review 见 [`code-review.md`](code-review.md)。
> **范围**：在干净环境重新安装依赖并实际执行后端、前端、sandbox 的构建/测试/冒烟；只读检查 CI 与线上 URL。未修改业务代码，未部署集群，未 push main，未开 PR。本文件不含任何密钥值。

## 0. 结论摘要

- **后端全部通过**：`uv sync --locked`、`ruff` 通过；`pytest` 59 passed；干净 PostgreSQL 16 临时集群上 `app.db setup` 连续两次幂等、`alembic check` 无漂移；`/health/live` 200、迁移后 `/health/ready` 200、未迁移空库 `/health/ready` 503；worker 消费 `ping` 任务并在 SIGTERM 后 1.03 s 优雅退出（exit 0）；OpenAPI 仅含 2 条 health 路由；静态托管 `/`、`/assets/*`、`/projects/123` 回退、`/api/nope` 404 均符合要求。**但 `/skills` 直接访问返回 404 JSON（SPA 路由被保护前缀劫持；此项 S-1 已于本分支 commit `b3e52fe` 修复）。**
- **前端全部通过**：frozen 安装、build、35 个 Vitest 用例、typecheck、lint（5 条 Fast Refresh warning）通过；lockfile 无 `next`/`ai`/`@ai-sdk/*`；headless Chrome 渲染首页正常。
- **sandbox 部分失败**：`npm ci` 成功、服务 `/healthz` 200、SIGTERM 退出 0；但 `npm run warm-cache` 后的 `npm test` 是 **61 passed / 2 failed**（锁文件缺 packument 元数据），未达到 63 passed。**CI 在 `main@9779cb5` 为失败**（sandbox 测试缺离线缓存，images job 跳过）；旁路分支 `gate-s0-deploy` 的 CI 修好了测试缓存（63/63），但仍卡在 **sandbox Dockerfile 构建失败**（`TMPDIR=/tmp/build` 指向尚未创建的目录）。
- **线上冒烟 `[待部署]`**：只读 `curl` 仍命中 T0-04 的 `hello` 响应，业务 web/worker/sandbox 尚未上线。

## 1. 环境

起始工作树中不存在 `.venv`、`frontend/node_modules`、`builder_sandbox/node_modules`、`.tmp` 或 `builder_sandbox/.cache`，所有依赖从零安装。以下为实测版本（PATH 中同时存在 `~/.local/bin` 与 `/opt/homebrew/bin` 两套工具，表中注明实际解析到的版本）：

| 项 | 实测值 | 说明 |
|---|---|---|
| OS / 架构 | macOS 27.2.1 / arm64 | `sw_vers`、`uname -m` |
| `python3`（系统） | Python 3.14.4（`/usr/local/bin/python3`） | 仅记录；项目运行用 uv 管理的 Python |
| `python`（系统） | Python 3.11.3+ | 仅记录 |
| `uv` | 0.12.13（`~/.local/bin/uv`）；另存在 Homebrew 0.8.22 | `uv sync --locked` 与前端/sandbox 安装由 0.12.13 执行；后续 `uv run` 冒烟沿用同一 `.venv` |
| 项目 Python | Python 3.13.7（`uv run python --version`） | 满足 `requires-python >=3.13,<3.14` |
| Node / npm | v26.8.1 / 11.19.0（`~/.local/bin`，主用）；Homebrew 为 v26.14.0 / 11.21.3 | 满足前端与 sandbox 的 `>=22.12`；sandbox 自测记录 Node v26.8.1、npm 11.19.0 |
| `pnpm` | 10.11.0 | 与 `frontend/package.json` `packageManager` 一致 |
| PostgreSQL | initdb / psql 16.16（Homebrew，`/opt/homebrew/bin`） | 未使用 Docker；`scripts/local_pg.sh` 建临时集群（127.0.0.1:55432） |
| Chromium | Chrome for Testing 159.0.8154.6（Playwright 缓存 `chromium-1255`） | sandbox 页面验证用 |
| `gh` / `kubectl` | gh 2.87.2；kubectl v1.36.1 | 只读查询 CI 与 `kubectl kustomize` |
| Docker | client/server 29.8.2 可用 | 但本机到 Docker Hub 的 token 请求超时，镜像构建未能执行（详见 §5.4） |

## 2. 后端验证

| 检查项 | 命令 | 原始结果 | 判定 |
|---|---|---|---|
| 锁定安装 | `uv sync --locked` | exit 0，创建全新 `.venv`（Python 3.13.7）；复跑输出 `Resolved 80 packages` / `Checked 77 packages` | PASS |
| Lint | `uv run ruff check .` | `All checks passed!`，exit 0 | PASS |
| 测试 | `unset TEST_DATABASE_URL; uv run pytest -q` | **59 passed in 17.30s**（wall 18.57 s）；`pytest --collect-only` 收集 59 条；`conftest.py` 自动用 `initdb/pg_ctl` 起临时集群 | PASS |
| 导入边界 | 含在 pytest：`tests/test_import_boundaries.py` | `app.domain` 不 import `agno`/`app.api`/`app.worker`/`app.agent_runtime`；`app.api`/`app.main` 不加载 `agno`；`agent_runtime` 骨架不加载 `agno` | PASS |
| 日志脱敏 | 含在 pytest：`tests/test_logging_redaction.py` | 通过 | PASS |
| 临时 PostgreSQL | `./scripts/local_pg.sh start` | PG 16.16 临时集群启动；`DATABASE_URL=postgresql://postgres@127.0.0.1:55432/super_atoms` | PASS |
| 幂等 setup #1 | `uv run python -m app.db setup` | exit 0，**0.845 s**，输出 `alembic: head; procrastinate: installed` | PASS |
| 幂等 setup #2 | `uv run python -m app.db setup` | exit 0，**0.483 s**，输出 `alembic: head; procrastinate: already-present` | PASS |
| 迁移漂移 | `uv run alembic check`；`uv run alembic -c pyproject.toml check` | 两者均输出 `No new upgrade operations detected.`，exit 0；无 `alembic.ini` 也能工作 | PASS |
| OpenAPI 导出 | `env -u DATABASE_URL uv run python scripts/export_openapi.py -o .tmp/openapi.json` | exit 0；`paths` 仅 `['/health/live', '/health/ready']`，非 health 路径 0 条；未暴露 AgentOS | PASS |
| 未迁移空库 | 空库 `super_atoms_empty` + uvicorn | `/health/live` **200**；`/health/ready` **503**，body：`{"status":"not_ready","checks":{"database":"ok","migrations":"missing","system_provider":"not_implemented","asset_store":"ok"},"error":{"code":"service_unavailable","message":"database migrations not applied"}}`；`/api/nope` 404 JSON 信封 | PASS |
| 迁移后健康检查 | 已 setup 的 `super_atoms` + `FRONTEND_DIST_DIR=frontend/dist` | `/health/live` **200**；`/health/ready` **200**，body：`{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"not_implemented","asset_store":"ok"}}` | PASS（`system_provider` 为已文档化占位） |
| worker 消费 + 优雅退出 | 投递 `ping(message='gate-s0', delay=1.0)`，启动 `python -m app.worker`（concurrency=1，poll=0.1，grace=10），观察到 `doing` 后发 SIGTERM | job id=1；退出码 **0**；SIGTERM 到退出 **1.03 s**；任务终态 `succeeded`；`procrastinate_workers` 计数 **0**；日志含 `ping task completed` 1 次；空闲 worker SIGTERM 退出码 **0** | PASS |

### 2.1 静态托管冒烟（迁移后库 + 真实 `frontend/dist`）

uvicorn 启动参数：`DATABASE_URL=…/super_atoms`、`DATA_DIR=<worktree>/.tmp/data`、`FRONTEND_DIST_DIR=<worktree>/frontend/dist`，监听 `127.0.0.1:18557`。

| 请求 | 状态码 | Content-Type / 响应 | 判定 |
|---|---|---|---|
| `GET /` | 200 | `text/html; charset=utf-8`，与 `frontend/dist/index.html` 一致 | PASS |
| `GET /assets/AgentsPage-BwqgrreY.js` | 200 | `text/javascript; charset=utf-8` | PASS |
| `GET /projects/123` | 200 | `text/html`，与 `index.html` 逐字节相同（SPA 回退） | PASS |
| `GET /api/nope` | 404 | `application/json`，`{"error":{"code":"not_found","message":"Not Found"},"request_id":"req_…"}` | PASS |
| `GET /health/nope` | 404 | 未被 SPA 劫持 | PASS |
| `GET /assets/missing.js` | 404 | 缺失资产不回退到 index.html | PASS |
| `POST /api/nope` | 404 | 非 GET/HEAD 进入 FastAPI | PASS |
| `GET /..%2f..%2fetc/passwd` | 404 | 路径穿越被拒绝（`--path-as-is`） | PASS |
| `GET /assets/../../pyproject.toml` | 404 | 路径穿越被拒绝 | PASS |
| `GET /agents`、`/schedules`、`/connectors`、`/eval`、`/projects`、`/provider-error` | 200 | `text/html`（SPA 回退） | PASS |
| `GET /skills` | **404** | `application/json` `{"error":{"code":"not_found",…}}` | **FAIL（已修复）**：前端有 `/skills` 路由，但 `app/api/static.py:28` 把 `/skills` 列为受保护前缀，直达/刷新 `/skills` 被 FastAPI 404 劫持（见 `code-review.md` S-1）；本分支 commit `b3e52fe` 已改为放行精确 `/skills`、仅保护 `/skills/...` |
| `GET /docs` | 200 | `text/html`（FastAPI Swagger） | PASS |
| `GET /openapi.json` | 200 | `application/json` | PASS |

## 3. 前端验证

| 检查项 | 命令 | 原始结果 | 判定 |
|---|---|---|---|
| 锁定安装 | `cd frontend && pnpm install --frozen-lockfile` | exit 0，2.8 s，pnpm 10.11.0 | PASS |
| 构建 | `pnpm build`（`tsc -b && vite build --configLoader native`） | exit 0；vite 构建 **590 ms**（总 wall 1.90 s）；2 条警告：chunk > 500 kB（`FilesTab`）、`react-compiler-runtime` 的 `"use no memo"` 指令提示 | PASS（带非阻塞警告） |
| 单元测试 | `pnpm test`（`vitest run`） | **6 个测试文件，35 tests passed**；Duration 5.35 s | PASS |
| 类型检查 | `pnpm typecheck`（`tsc -b --pretty false`） | exit 0，无输出 | PASS |
| Lint | `pnpm lint`（`oxlint`） | exit 0；5 条 `react(only-export-components)` warning（`button.tsx:66`、`badge.tsx:48`、`message-scroller.tsx:126–128`） | PASS（带 warning） |
| 依赖检查 | `grep -nE "next@|ai@|@ai-sdk" frontend/pnpm-lock.yaml`；检查 `package.json` | 匹配 **0** 条；运行时依赖全部为精确版本（无 `^`/`~`） | PASS |
| 预览渲染（可选） | `pnpm preview --host 127.0.0.1 --port 14174` + headless Chrome `--dump-dom` / `--screenshot` | `/` 200、`/projects/123` 200；DOM 14,066 字节，`<title>Super Atoms</title>`，导航含 首页/项目/定时/智能体/技能；1440×900 截图 81,237 字节（未提交） | PASS |

### 3.1 产物大小（`frontend/dist`，29 个文件，合计 1,512,152 字节）

| 文件 | raw | gzip 实测（`gzip -9`） | Vite 报告 gzip | 备注 |
|---|---|---|---|---|
| `assets/index-Do1fhTsi.js`（入口） | 402,239 B（402.23 kB） | 129,912 B（126.9 KiB） | 131.71 kB | 高于 T0-06 目标 ≈317 kB / 104.5 kB（见 `code-review.md` S-9） |
| `assets/index-DtPaMtQi.css` | 107,203 B（107.20 kB） | 16,630 B | 16.63 kB | — |
| `assets/FilesTab-DPvEB8Hn.js`（懒加载） | 521.33 kB | — | 175.05 kB | 超过 Vite 500 kB 警告阈值 |
| `assets/CanvasTab-DTOOQVpX.js`（懒加载） | 246.51 kB | — | 84.38 kB | — |
| `assets/BotAvatar-B3oZn8yj.js`（懒加载） | 85.93 kB | — | 35.23 kB | — |

## 4. Sandbox 验证

| 检查项 | 命令 | 原始结果 | 判定 |
|---|---|---|---|
| 安装 | `cd builder_sandbox && npm ci` | exit 0，新增 1 个包（`playwright-core@1.63.0`），799 ms | PASS |
| 预热离线缓存 | `npm run warm-cache`（全新缓存） | exit 0，**7.42 s**，`.cache/npm-cache` = **40 MB**（36,042,575 字节）。README 记为“约 40 s / 275 MB”，与本次实测不一致 | 记录差异 |
| 契约验收套件 | `npm test` | **61 passed / 2 failed / 63 total**，wall 38.58 s；结果文件 `builder_sandbox/.tmp/test-results.json`（gitignored） | **FAIL**（见下） |
| 服务健康 | `SANDBOX_HOST=127.0.0.1 PORT=18080 npm start` → `GET /healthz` | **200**，`{"status":"ok","runtime":"node","chromium":"ok"}`；`GET /nope` → 404 `{"error":{"code":"not_found","message":"route not found"},"request_id":null}`；SIGTERM 退出码 0 | PASS |
| 本地页面验证样本（通过的用例内） | `direct_timing_breakdown` | install 852 ms，build 468 ms，verify 1,556 ms，端到端 2,880 ms；dist 8 文件 / 253,044 字节；截图 46,056 字节；浏览器 159.0.8154.6；DOM 标题 `Super Atoms Starter` | PASS |
| 临时目录清理 | `cleanup_temp_dirs` | PASS（无 `build-*/warm-*` 残留） | PASS |

### 4.1 两个失败用例（原始错误）

| 用例 | 错误 | 根因 |
|---|---|---|
| `success_without_lockfile_and_no_screenshot` | `no-lock build failed: 200/failed ({"code":"build_failed","message":"npm install --offline failed (exit 1)","details":{"stage":"install","exit_code":1,"signal":null}})` | 请求不含 `package-lock.json`，`npm install --offline` 需要 registry packument 元数据；缓存里只有 tarball |
| `success_all_whitelist_deps_offline` | `npm error code ENOTCACHED … request to https://registry.npmjs.org/@tailwindcss%2fvite failed: cache mode is 'only-if-cached' but no cached response is available` | 同上；白名单全量依赖的无锁安装需要 packument |

**根因复现实验**（2026-12-28，临时缓存目录）：

| 预热方式 | packument 条目数 | tarball 条目数 |
|---|---|---|
| 带 `fixtures/warm/package-lock.json`（当前 `warm-cache.mjs` 行为） | **0** | 55 |
| 不带 lockfile（仅 `package.json`） | **111** | 55 |

`builder_sandbox/scripts/warm-cache.mjs:43-45` 在存在 `fixtures/warm/package-lock.json` 时复制锁文件再 `npm install`，npm 因此只下载锁定的 tarball、不缓存 packument；`README.md` 记录的 `npm run warm-cache → npm test` 干净环境路径因此只能得到 61/63。

### 4.2 Docker 与 CI 证据

**本机 Docker**：`docker version` 显示 client/server 29.8.2 可用，但两条构建命令都在拉取 Dockerfile 前端镜像元数据时超时失败：

- `docker build -t super-atoms-web:gate-s0 -f Dockerfile .` → `ERROR: failed to solve: DeadlineExceeded: failed to fetch anonymous token … dial tcp [2a03:2880:f10f:83:face:b00c:0:25de]:443: i/o timeout`（Dockerfile 第 1 行 `# syntax=docker/dockerfile:1.7`）。
- `docker build -t super-atoms-sandbox:gate-s0 -f builder_sandbox/Dockerfile builder_sandbox` → 同上（`# syntax=docker/dockerfile:1`）。

因此本机未产出镜像，根 `Dockerfile` 镜像构建标 `[未验证]`；sandbox 镜像的构建失败由 CI 记录证明（见下）。

**CI（只读 `gh run list/view`，查询时间 2026-12-27T22:00Z–22:03Z）**：

| Run | 触发 / 提交 | backend | frontend | sandbox | images |
|---|---|---|---|---|---|
| `52177047113` | `main` push / `9779cb5`（本次验证目标） | ✓ 47 s | ✓ 17 s | ✗ 12 s：`Error: offline npm cache missing at …/builder_sandbox/.cache/npm-cache; run "npm run warm-cache" once with network access` | ⊘ skipped（needs sandbox 失败） |
| `52177856747` | 旁路分支 `gate-s0-deploy`，commit `3c67708`（`fix(ci): warm sandbox offline npm cache and registry metadata`，workflow_dispatch，**未合入 main**） | ✓ 42 s | ✓ 17 s | ✗ 1 m 45 s：`Warm offline npm cache` ✓、`Test` ✓（63/63），`Build sandbox image` ✗ —— Dockerfile 第 44 行 `playwright-core cli.js install …` 报 `ENOENT: no such file or directory, mkdtemp '/tmp/build/playwright-download-…'`，根源是 runtime stage 第 41 行 `ENV TMPDIR=/tmp/build` 在 `/tmp/build` 创建（第 55 行）之前生效 | ⊘ skipped |

更早的 `main` 运行 `52176795491`（`5b7c183`）、`52176424506`（`b48d445`）、`52176092379`（`260ce9c`）均为 failure，`52176781562`（`980b0ce`）为 cancelled；截至查询时 `main` 无一次全绿运行。

`kubectl kustomize deploy/k8s` 本地渲染成功：12 个资源（Namespace 1、ConfigMap 1、PVC 1、Deployment 3、Service 2、Job 1、Ingress 1、NetworkPolicy 2），镜像占位符 `__IMAGE_TAG__` 正常替换；带 `__IMAGE_TAG__` 的实际部署由部署 worker 负责。

## 5. 线上只读检查（`[待部署]`）

2026-12-27T22:00Z 只读 `curl`：

| URL | 状态码 | 响应体 | 说明 |
|---|---|---|---|
| `https://super-atoms.alfred-develop.online/health/live` | 200 | `{"status":"ok","service":"super-atoms-web","probe":"live"}` | 仍是 T0-04 `hello` 的响应 |
| `https://super-atoms.alfred-develop.online/health/ready` | 200 | `{"status":"ok","service":"super-atoms-web","probe":"ready"}` | 同上；不是 S0-01 的 `ReadyResponse` 结构 |
| `https://super-atoms.alfred-develop.online/` | 200 | `{"app":"super-atoms-dashboard",…,"message":"dashboard hello from T0-04"}` | 业务部署未上线 |

业务资源的部署冒烟（镜像替换、迁移 Job、web/worker/sandbox rollout、三类 Host 冒烟）标 `[待部署]`，由部署 worker 完成后补证；本验证不反复等待。

## 6. 契约一致性审查摘要

完整 findings 见 [`code-review.md`](code-review.md)。关键对齐结论：

- **配置名**：`.env.example` 覆盖 `Settings` 全部 19 个字段；ConfigMap `web-config` 中 `PUBLIC_BASE_URL`、`DATA_DIR`、`ASSET_STORE`、`AGNO_TELEMETRY`、`DEMO_TOOLS_ENABLED`、`SYSTEM_LLM_ADAPTER/MODEL/BASE_URL`、`WORKER_SHUTDOWN_GRACE_SECONDS` 均与 `app/core/config.py` 一致；`FRONTEND_DIST_DIR=/app/frontend-dist` 在 Dockerfile、`deploy/k8s/web.yaml` 与 `app/api/static.py` 三处一致；`PORT=8080` 与 `builder_sandbox/lib/config.js` 一致；`db-credentials` / `llm-credentials` 键名与 `deploy.md` 一致。`BUILDER_SANDBOX_URL`、`PUBLIC_WILDCARD_BASE` 目前不在 `Settings` 中（被 `extra="ignore"` 忽略），留给 S1-05/S1-06 接线（S-3）。
- **启动命令与 COPY 路径**：`Dockerfile` 的 `COPY` 路径（`frontend/package.json`、`frontend/pnpm-lock.yaml`、`pyproject.toml`、`uv.lock`、`app/`、`alembic/`、`skills/`）全部存在；`[tool.uv] package=false` + `[tool.alembic]` 在干净环境实测可用；仓库、CI、脚本不引用不存在的 `alembic.ini`；web/worker/migrate 启动命令与 `deploy.md`、manifests 一致。
- **安全/边界**：入库文件扫描无真实密钥（仅占位符、测试样例与 CI 本地服务密码）；`.dockerignore` 排除 `.env*`、`node_modules`、缓存与构建产物；静态托管拒绝穿越与符号链接逃逸；日志脱敏过滤器与测试通过；sandbox 路径校验、依赖白名单、请求体上限、超时、进程组终止与临时目录清理均有用例覆盖（但资产 MIME/扩展名未做白名单，见 S-2）；CI 顶层 `contents: read`，仅 `images` job 有 `packages: write`，GHCR 仅在 `push main` 推送。
- **文档/追踪**：`deploy.md` 的资源名、Secret 名、Ingress/TLS、准备步骤与 `deploy/k8s/*.yaml` 一致；但存在多处“S0-02/S0-03 尚未合入”等过时陈述（S-4）。

## 7. 未验证项与限制

- 根 `Dockerfile` 镜像构建：本机 Docker Hub 出网超时，CI `images` job 因前置 sandbox 失败未执行 → `[未验证]`。
- sandbox 镜像构建：**已验证失败**（CI run `52177856747`，见 §4.2）；修复后需重跑 CI `sandbox` + `images`。
- 业务资源线上部署与三类 Host 冒烟：`[待部署]`（线上仍是 T0-04 hello）。
- HTTP 指标 grep 等未测项不属 S0 范围；1280×800 与 390px 响应式像素检查由人工验收，未在本次记录。
- `pytest` 的 PostgreSQL fixture 使用临时集群而非 CI service container；两者使用同一连接方式，但容器时区/权限差异未在本机验证。
- 本机同时存在两套 uv/Node，命令解析版本见 §1；所有后端/sandbox/前端命令实际使用同一 `.venv` 与同一仓库树。

## 8. 最终复评附注（2026-12-28T22:34Z）

> 本节记录 B-1..B-3 关闭后的最终复评；原 §0–§7 的 FAIL 记录与时间点保留，供审计追溯。复评后 GATE-S0 结论为 **PASS**（见 [`../../gate-s0.md`](../../gate-s0.md)）。

### 8.1 代码与 CI 复核（只读）

- 分支 `gate-s0-verify` 已 `git merge --ff-only origin/main` 快进到 **`665554c`**（`docs(deploy): record a92b532 rollout with B-2/S-2 sandbox fixes`）。
- `main` 关键修复 commit：`3c67708`（B-1，CI 预热离线 npm 缓存与 registry 元数据）、`836e3c5`（B-3，sandbox Dockerfile 在 Playwright 安装前创建 `/tmp/build`）、`2821f67`（B-2/S-2，warm-cache 锁定缓存 tarball + 无锁缓存 packument；`validate.js` 资产扩展名/MIME 白名单与内容拒绝；新增用例 69 项）。
- CI 复核（`gh run view`）：

| Run | 提交 | 结论 | Job 时间（UTC） |
|---|---|---|---|
| [`52179049126`](https://github.com/AlfredChaos/super-atoms/actions/runs/52179049126) | `main@23bab5c` | **success** | backend 22:10:04→22:10:47；frontend 22:10:03→22:10:23；sandbox 22:10:04→22:13:32；images 22:13:38→22:16:16 |
| [`52180996537`](https://github.com/AlfredChaos/super-atoms/actions/runs/52180996537) | `main@a92b532` | **success** | backend 22:26:14→22:26:53；frontend 22:26:26→22:26:49；sandbox 22:26:15→22:28:52（2m37s）；images 22:29:10→22:30:56 |

- 查询时 `main@665554c`（仅 deploy.md 记录）的 CI run `52181879275` 状态为 in_progress（backend/frontend 已 success，sandbox 进行中）；门禁 CI 证据取自已部署的 `a92b532` 全绿 run。未等待该 docs-only run。

### 8.2 线上 curl 复核（`https://super-atoms.alfred-develop.online`，2026-12-27T22:34Z–22:35Z UTC）

| 请求 | 状态码 | Content-Type / 大小 | 摘要 | 判定 |
|---|---|---|---|---|
| `GET /health/live` | **200** | `application/json` / 42 B | `{"status":"alive","service":"super-atoms"}` | PASS |
| `GET /health/ready` | **200** | `application/json` / 118 B | `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"not_implemented","asset_store":"ok"}}` | PASS |
| `GET /` | **200** | `text/html; charset=utf-8` / 514 B | `<title>Super Atoms</title>`，脚本 `/assets/index-Do1fhTsi.js` | PASS |
| `GET /skills` | **200** | `text/html; charset=utf-8` / 514 B | 与 `/` 逐字节相同（S-1 修复已在线上生效） | PASS |
| `GET /skills/foo` | **404** | `application/json` / 100 B | `{"error":{"code":"not_found","message":"Not Found"},"request_id":"…"}` | PASS |
| `GET /assets/index-Do1fhTsi.js` | **200** | `text/javascript; charset=utf-8` / 402,239 B | Vite 入口 bundle | PASS |
| `GET /api/nope` | **404** | `application/json` / 100 B | 错误信封，未返回 index.html | PASS |
| `GET /skills/`（附加） | **404** | `application/json` / 100 B | 子路径保护保持 | PASS |
| `GET https://hello.alfred-develop.online/`（可选通配） | **200** | `text/html; charset=utf-8` / 514 B | 通配 host 落到 web | PASS |
| `GET https://pv-test.alfred-develop.online/health/live`（可选通配） | **200** | `application/json` / 42 B | `{"status":"alive","service":"super-atoms"}` | PASS |

响应头：`server: cloudflare`、`strict-transport-security: max-age=31536000; includeSubDomains`、`x-request-id`。无密钥或连接串出现在记录中。

### 8.3 部署与 blocker 关闭证据（来自 `docs/implementation/deploy-log.md §12`）

- 部署对象 `main@a92b532`，GHCR 镜像 `ghcr.io/alfredchaos/super-atoms-web:a92b532f9f86c0b60ba104b45af56358e1bed55c` 与 `…-sandbox:a92b532f9f86c0b60ba104b45af56358e1bed55c`（public）；`web`、`worker`、`builder-sandbox` 1/1 Ready；`web`/`sandbox` 内部健康检查 200；T0-04 `hello-*` 资源已清理；迁移 Job 可重入（`alembic: head; procrastinate: installed` → `already-present`）。
- B-1 CLOSED：`3c67708` + CI `52179049126` / `52180996537` 四个 job 全绿。
- B-2 CLOSED：`2821f67`（warm-cache 148 packument / 55 tarball，干净缓存 `warm-cache` → `npm test` 69 passed / 0 failed；部署 Pod 内无锁 `npm install --offline --package-lock=false` 成功，`deploy-log.md §12.7`）。
- B-3 CLOSED：`836e3c5` + CI `images` 成功构建并推送镜像；线上 `builder-sandbox` 容器 `/healthz` 200（`chromium=ok`）。
- 线上容器内 S-2 验证：合法 PNG 通过；`public/assets/x.html` + `text/html` 被拒（HTTP 400 `bad_request`，`deploy-log.md §12.7`）。
- 部署记录非阻塞观察：web 日志在每次响应后有 uvicorn access logger 的 `--- Logging error ---`（`SecretRedactionFilter` 将 `record.args` 置 `None`，请求仍 200、结构化 JSON 日志正常）；归 S1 日志修复，不阻塞 GATE-S0（`deploy-log.md §12.5`）。

### 8.4 复评后仍为未验证/保留项

- 真 `system_provider` 配置/探针仍为占位 `not_implemented`（归 S1-01）。
- 1280×800 / 390px 响应式人工像素验收未在本次记录。
- 非阻塞 findings 保留：S-3、S-4、S-6..S-9、N-1..N-6，以及部署记录中的 access logger 错误；均不阻塞 GATE-S0。
