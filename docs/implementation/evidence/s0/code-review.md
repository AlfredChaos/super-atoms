# GATE-S0 集中 Code Review（S0 脚手架）

> **日期**：2026-12-28（复评 2026-12-28T22:34Z）· **对应 issue**：GitHub #10（GATE-S0）· **Risk**：normal
> **评审对象**：`AlfredChaos/super-atoms` 的 `main@9779cb5`（S0-01 后端、S0-02 前端、S0-03 sandbox、S0-04 CI/K8s 及 follow-ups）；复评基于 `main@665554c`（含 B-1..B-3 与 S-2 修复）；评审分支 `gate-s0-verify`。
> **方法**：静态阅读（代码、配置、manifests、CI、部署文档）+ 干净环境实测（见 [`gate-s0-verification.md`](gate-s0-verification.md)）+ 只读 CI/线上查询。未修改任何业务代码；未执行集群变更。
> **范围文件**：`app/main.py`、`app/core/{config,db,logging,errors,alembic_filters}.py`、`app/db.py`、`app/api/{health,static,middleware}.py`、`app/worker/{__main__,app,tasks}.py`、`alembic/{env.py,versions/0000_baseline.py}`、`scripts/{export_openapi.py,local_pg.sh}`、`tests/*`、`Dockerfile`、`.dockerignore`、`.gitignore`、`.env.example`、`.github/workflows/ci.yml`、`deploy/k8s/*.yaml`、`builder_sandbox/{Dockerfile,package.json,lib/*.js,scripts/*.mjs,fixtures/warm/*}`、`frontend/{package.json,vite.config.ts,src/lib/*,src/components/AppShell.tsx,src/components/BootstrapGate.tsx,src/App.tsx}`、`docs/implementation/{plan,issues,spike-report,deploy}.md`、`docs/architecture/05-deployment-crosscutting.md`、ADR-0001/0002/0005。

## 0. Findings 汇总

| 级别 | 数量 | 是否阻塞 GATE-S0 |
|---|---|---|
| **blocker** | **3** | 3 项全部阻塞（CI 绿 / sandbox 63 passed / 镜像构建） |
| **should-fix** | **9** | 不阻塞（登记 owner，后续切片或 W3 处理） |
| **nit** | **6** | 不阻塞 |

> **复评状态（2026-12-28T22:34Z）**：B-1、B-2、B-3 已全部 **CLOSED**（见 §1 状态表）；S-1、S-2、S-5、N-3 已修复；线上部署与冒烟已完成，GATE-S0 结论更新为 **PASS**（见 [`../../gate-s0.md`](../../gate-s0.md)）。

## 1. Blockers（原记录，复评已全部 CLOSED）

### 1.1 复评 blocker 状态表

| ID | 复评状态 | 修复 commit（main） | 关闭证据 |
|---|---|---|---|
| **B-1** | **CLOSED** | `3c67708`（`fix(ci): warm sandbox offline npm cache and registry metadata`） | CI run `52179049126`（`main@23bab5c`）与 `52180996537`（`main@a92b532`）四个 job 全绿（backend/frontend/sandbox/images）；`images` 产出 `<sha>` 镜像。 |
| **B-2** | **CLOSED** | `2821f67`（`fix(sandbox): cache npm packuments and restrict baked asset types`） | `warm-cache.mjs` 锁定安装缓存 tarball + 无锁安装缓存 packument（148 packument / 55 tarball，干净缓存 69/69，README 更新）；CI run `52180996537` sandbox job ✓（2m37s，含新增用例）；部署 Pod 内无锁 `npm install --offline --package-lock=false` 成功（`deploy-log.md §12.7`）。 |
| **B-3** | **CLOSED** | `836e3c5`（`fix(sandbox): create /tmp/build before playwright browser install`） | CI run `52179049126`/`52180996537` 的 `Build sandbox image` ✓ 并产出 `super-atoms-sandbox:<sha>`；`deploy-log.md §12` 记录 `builder-sandbox` 滚动到 `a92b532` 1/1 Ready，容器内 `/healthz` 200（`chromium=ok`）。 |

> **B-1..B-3 均不再阻塞 GATE-S0**。以下保留原始 finding、影响与建议，供审计追溯。

| ID | 文件 / 位置 | 问题 | 影响 | 证据 | 建议修复 | 阻塞 GATE-S0 | Owner |
|---|---|---|---|---|---|---|---|
| **B-1** | `.github/workflows/ci.yml:107-145`（sandbox job，尤其 131–134 行） | `main@9779cb5` 的 CI 失败：sandbox job 只跑 `npm ci` → `npm test`，未预热 `.cache/npm-cache`；`run-tests.mjs` 在缓存缺失时直接退出；`images` job 因 `needs: [backend, frontend, sandbox]` 被跳过。 | CI 不绿；无 SHA 镜像；GATE-S0 验收项“CI 绿”和 S0-04“产生镜像 tag”不成立；部署 worker 拿不到镜像。 | main run `52177047113`：backend ✓ 47 s、frontend ✓ 17 s、sandbox ✗ 12 s（`offline npm cache missing at …/builder_sandbox/.cache/npm-cache`）、images ⊘ skipped。 | 在 sandbox job 的 `npm test` 前预热缓存（离线缓存+registry 元数据）；`gate-s0-deploy@3c67708` 已给测试部分补丁，合入前须同时修 B-2/B-3 并重跑 CI 至 `images` 成功。 | **是** | S0-03 / S0-04 |
| **B-2** | `builder_sandbox/scripts/warm-cache.mjs:43-45`；`builder_sandbox/README.md`（本地运行段） | 干净环境按文档执行 `npm run warm-cache` → `npm test` 只得 **61/63**：`warm-cache.mjs` 复制已提交的 `fixtures/warm/package-lock.json` 后安装，npm 只缓存 tarball，不缓存 packument 元数据；不带 lockfile 的两个离线用例报 `ENOTCACHED` / `npm install --offline failed`。 | 干净环境无法复现 S0-03 的“63 passed”验收；文档命令失效。`3c67708` 只在 CI workflow 里补元数据，本地 `warm-cache.mjs` 与 README 流程仍失败。 | 本机全新缓存：`warm-cache` 7.42 s / 40 MB（README 称约 40 s / 275 MB）；`npm test` 61 passed / 2 failed。对照实验：带 lockfile 预热 = 0 packument / 55 tarball；无 lockfile = 111 packument / 55 tarball。失败用例：`success_without_lockfile_and_no_screenshot`、`success_all_whitelist_deps_offline`。 | 让 `warm-cache.mjs` 预热 packument（例如先无锁安装或对白名单包执行 `npm cache add`/无锁 `npm install --package-lock=false` 同一缓存目录），并重写 `fixtures/warm/package-lock.json`；同步 README 的缓存大小与命令说明；修复后本地干净环境必须 63/63。 | **是** | S0-03 |
| **B-3** | `builder_sandbox/Dockerfile:35-57`（`TMPDIR=/tmp/build` 在第 41 行、`playwright-core install` 在第 45 行、`mkdir -p /tmp/build` 在第 55 行） | runtime stage 先设置 `ENV TMPDIR=/tmp/build`、`SANDBOX_TMP_ROOT=/tmp/build`，此时 `/tmp/build` 尚未创建；第 44–47 行的 `node node_modules/playwright-core/cli.js install … chromium-headless-shell` 在下载时执行 `mkdtemp('/tmp/build/playwright-download-*')`，报 `ENOENT`，镜像构建失败。 | sandbox 镜像无法构建；`images` job 永远无法产出 `super-atoms-sandbox`（及 web/worker）镜像；S0-04 部署与 GATE-S0 冒烟被阻塞。 | 旁路分支 run `52177856747`（`3c67708`）：`Warm offline npm cache` ✓、`Test` ✓（63/63）、`Build sandbox image` ✗ —— `ENOENT: no such file or directory, mkdtemp '/tmp/build/playwright-download-…'`；`images` ⊘ skipped。 | 在 playwright 安装步骤之前创建 `/tmp/build`（例如 `RUN mkdir -p /tmp/build` 置于 `ENV` 前或第 44 行 `RUN` 开头），或把 `TMPDIR`/`SANDBOX_TMP_ROOT` 的 `ENV` 移到 `mkdir -p /tmp/build && chown` 之后；随后重跑 CI 验证 `sandbox` 与 `images` 两个 job。 | **是** | S0-03 / S0-04 |

## 2. Should-fix（不阻塞，登记 owner）

| ID | 文件 / 位置 | 问题 | 影响 | 建议 | Owner |
|---|---|---|---|---|---|
| **S-1** | `app/api/static.py:23-29`（`PROTECTED_PREFIXES` 含 `"/skills"`，第 28 行）；`tests/test_static_frontend.py:169` | 静态托管保护前缀包含 `/skills`，但前端有 `/skills` 路由（`frontend/src/App.tsx`）。`is_protected_path()` 对精确路径 `/skills` 也返回 True，直达或刷新 `/skills` 返回 FastAPI 404 JSON，而不是 SPA。 | 用户直接打开/刷新“技能”页面得到 404；客户端内导航正常，故不易在手工点测中发现。测试仅锁了 `/skills/foo`，未覆盖精确 `/skills`。 | 移除 `/skills` 保护（后端当前没有 `/skills` 路由；未来 API 走 `/api/skills`），或仅保护 `/skills/` 子路径并放行精确 `/skills`；补一条 `/skills` 返回 SPA 的测试。评估为 S0 遗留小缺陷，S1-07 接线前修复。**已修复（本分支 commit `b3e52fe`）**：`app/api/static.py` 将 `/skills` 移入 `PROTECTED_SUBTREES`（仅保护 `/skills/...` 子路径，放行精确 `/skills`），`tests/test_static_frontend.py` 覆盖 `/skills` SPA 回退与 `/skills`、`/skills/foo` 分类。 | S0-01 / S1-07 |
| **S-2** | `builder_sandbox/lib/validate.js:307-326`；`builder_sandbox/lib/verify.js` MIME 表 | `assets[]` 只校验 `mime` 形如 `type/subtype`，未做 MIME/扩展名白名单；路径只要求 `public/assets/…`。请求可把 `public/assets/evil.html`（`text/html`）或 SVG 烘焙进 dist，`verify.js` 的静态服务会按 `.html` 返回 `text/html`。 | 防御纵深缺口：上游 T0-05 `LocalDirAssetStore` 会拒绝 SVG/HTML/脚本，但 sandbox 作为独立服务不应依赖调用方已过滤；被烘焙的 HTML/SVG 在预览/发布子域可执行脚本（虽子域隔离，仍违背“二进制资产”语义）。 | 对 `assets[]` 增加 MIME 与扩展名白名单（图片/视频/音频/字体等），拒绝 `text/html`、`image/svg+xml`、JS/CSS 等可执行类型或 `.html/.svg/.js` 扩展；补 2 条拒绝用例。**已修复（main `2821f67`）**：`validate.js` 增加二进制扩展名+MIME 白名单并拒绝 HTML/SVG/JS 内容与不匹配组合，`run-tests.mjs` 新增用例（69 passed）；线上容器内验证 `public/assets/x.html` 返回 400 `bad_request`（`deploy-log.md §12.7`）。 | S0-03 / S1-05 |
| **S-3** | `deploy/k8s/configmap.yaml:12,21`；`app/core/config.py` | ConfigMap 注入 `PUBLIC_WILDCARD_BASE` 与 `BUILDER_SANDBOX_URL`，但 `Settings` 没有这两个字段，`extra="ignore"` 会静默忽略；`deploy.md` 已把它们标为假设项。 | 当前 S0 无代码消费，不报错；S1-05（worker 调沙箱）与 S1-06（子域路由）实现时若照抄部署文档而不加字段，会出现“配置了却不生效”。 | 在 S1-05/S1-06 落地时把字段加入 `Settings`（并加入 `.env.example`、测试），同步删除 configmap 的 ASSUMPTION 注释与 `deploy.md` 假设行。 | S1-05 / S1-06 |
| **S-4** | `docs/implementation/deploy.md:102,120,349-366`；`docs/implementation/README.md:5-10`；`builder_sandbox/README.md` 本机运行/缓存说明 | 文档过时：`deploy.md §4.2` 写 frontend/sandbox 尚未合入、各 job 会显式报错；§10/§11 写“本机 Docker daemon 未运行 / 镜像未验证 / 待 S0-02、S0-03 合并后”；`docs/implementation/README.md` 仍写 `deploy.md`“待创建”、“尚未开始运行时实现”；`builder_sandbox/README.md` 称离线缓存约 275 MB / 40 s、63 项全过，而本次干净预热实测 40 MB / 7.4 s、61/63（B-2 修复后需重测更新）。 | 误导后续 worker 与门禁复评；S0 完成后读者无法判断哪些假设已关闭。 | S0 收尾时更新 `deploy.md` 的状态/验证记录、`docs/implementation/README.md` 文件表，并随 B-2 修复同步 sandbox README 的缓存数据；(本次门禁未改历史文档正文，按任务边界只登记)。 | Conductor / 文档 owner |
| **S-5** | `.gitignore:1-18` | `.gitignore` 未包含 Python 产物（`__pycache__/`、`*.py[cod]`、`.venv/`）；运行任意 Python 命令后 `git status` 出现大量未跟踪 `__pycache__`。`.dockerignore` 已包含这些模式，但本地开发会持续产生噪声。 | 容易误提交 `.pyc`；与 `.dockerignore` 不一致。 | 在 `.gitignore` 增加 `__pycache__/`、`*.py[cod]`、`.venv/`、`.pytest_cache/`、`.ruff_cache/`（可根据需要保留现有规则）。**已修复（本分支 commit `b3e52fe`）**：`.gitignore` 已新增 `__pycache__/`、`*.py[cod]`、`.venv/`、`.pytest_cache/`、`.ruff_cache/`，未改变既有规则语义。 | S0-01 / Conductor |
| **S-6** | `.github/workflows/ci.yml:95-105`（frontend job） | CI frontend job 只跑 `pnpm build` 与 `pnpm test`，未跑 `pnpm lint`；`tsc -b` 已由 build 覆盖类型检查，但 oxlint 不在 CI 门禁内。 | lint 回归只能在本地发现；S0-02 验收要求 lint 通过但 CI 不校验。 | 在 `pnpm test` 后增加 `pnpm lint`（当前 exit 0，仅 5 条 warning）。 | S0-04 |
| **S-7** | `deploy/k8s/sandbox.yaml:69-75`；`deploy/k8s/web.yaml:34-44`；`deploy/k8s/worker.yaml:34-44` | 沙箱容器未设置 `readOnlyRootFilesystem: true` 与可写 `emptyDir` `/tmp`（`builder_sandbox/README.md` 明确推荐）；web/worker 的 root `initContainer`（`runAsUser: 0` 做 `chown`）未设置 `allowPrivilegeEscalation: false` / `capabilities.drop`。 | 偏离最小权限基线：容器内应用文件可写、root init 容器权限过大（虽仅在启动时执行 `mkdir/chown`）。 | 给 sandbox 加 `readOnlyRootFilesystem: true` + `emptyDir` 挂 `/tmp`（`/tmp/build` 与 `/tmp` 需与 Dockerfile `TMPDIR` 对齐）；给 initContainer 补 `allowPrivilegeEscalation: false` 与 `capabilities.drop: ["ALL"]`（或改用 `fsGroup`/独立工具镜像）。 | S0-04 |
| **S-8** | `Dockerfile:26` | `COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/` 使用 `latest` 标签。 | 构建不可复现且带供应链漂移风险；`uv.lock` 已被 `--frozen` 锁定，但 uv 自身版本未锁。 | pin 具体 uv 版本（例如 `ghcr.io/astral-sh/uv:0.12.x`，与本地/CI 验证版本对齐）；若 CI 中 uv 版本变化需记录。 | S0-04 |
| **S-9** | `frontend` 构建产物（`assets/index-*.js`、`assets/FilesTab-*.js`） | 入口 `index-Do1fhTsi.js` 402.23 kB raw / 129.9 kB gzip（T0-06 目标 ≈317.45 kB / 104.50 kB）；懒加载 `FilesTab` 521.33 kB 触发 Vite >500 kB 警告。 | 首屏 JS 高于冻结目标约 27%（raw）/ 24%（gzip）；`FilesTab` 仍在懒加载块，不阻塞首屏，但构建警告持续存在。 | 在 S1-07/W3 对入口依赖做进一步拆分（如路由/组件级动态 import、检查入口引入的重依赖），CodeMirror 语言包按需加载；记录新基线。 | 前端 / S1-07 |

## 3. Nits（不阻塞）

| ID | 位置 | 问题 | 建议 | Owner |
|---|---|---|---|---|
| **N-1** | `Dockerfile:62`；`app/core/config.py`（`port` 字段） | 容器 `ENTRYPOINT` 硬编码 `--port 8000`，忽略 `PORT` 环境变量；`Settings.port` 在 web 启动路径未被使用。当前 `web.yaml`/Dockerfile 都固定 8000，暂无功能影响。 | 入口改为读取 `PORT`（如 `--port ${PORT:-8000}` 需要 shell 形式或启动脚本），或在文档注明容器端口固定为 8000。 | S0-04 |
| **N-2** | `deploy/k8s/migrate-job.yaml:38-39` | migrate Job 挂载 `llm-credentials`，迁移代码不需要 LLM key；扩大了 Secret 暴露面（`deploy.md §3.2` 也这样写）。 | migrate 只挂 `db-credentials`（和必要的非敏感 ConfigMap 项）；同步更新 `deploy.md`。 | S0-04 |
| **N-3** | `app/core/config.py:99-106` | `_empty_string_to_none` 校验器列表包含非可选的 `data_dir`（`Path`）；若环境设置 `DATA_DIR=` 为空串，会返回 `None` 导致 `Settings` 校验失败，而不是回退默认值或明确报错。 | 把 `data_dir` 移出该列表，或对空串给出明确校验消息（`.env.example` 默认非空，暂未触发）。**已修复（本分支 commit `b3e52fe`）**：`data_dir` 已移出 `_empty_string_to_none`，新增 `_validate_data_dir` 对空串/纯空白抛出 `DATA_DIR must not be empty`（同时去首尾空白）；`tests/test_config.py` 新增默认值、空白报错、去空白测试。 | S0-01 |
| **N-4** | `docs/implementation/deploy.md:349` | 假设“若 S0-03 镜像未加 `--disable-dev-shm-usage` 需处理 `/dev/shm`”；实际 `builder_sandbox/lib/verify.js` 的 Chromium 参数已包含 `--disable-dev-shm-usage`。 | 更新该假设为已满足，避免重复排查。 | 文档 owner |
| **N-5** | `.github/workflows/ci.yml` 各 job | GitHub Actions 警告：`actions/checkout@v4`、`actions/setup-node@v4`、`actions/setup-uv@v5`、`docker/*` 仍指向 Node 20，运行器强制迁移到 Node 24。 | 在 S0 后统一升级 action 版本；当前不影响执行。 | S0-04 |
| **N-6** | `.github/workflows/ci.yml:163-178`（images job guard） | guard 检查了 `pyproject.toml`、`uv.lock`、`app/`、`alembic/`、`frontend/*`、`builder_sandbox/Dockerfile`，未检查根 `Dockerfile` 第 33 行 `COPY skills/ ./skills/` 所需目录。 | 在 guard 中加入 `[ -d skills ]`（当前存在 `skills/builtin/.gitkeep`）。 | S0-04 |

## 4. 契约一致性审查矩阵

### 4.1 环境变量 / 配置名

| 配置 | `Settings` | `.env.example` | `configmap.yaml` | `Dockerfile` / Pod env | 消费方 | 结论 |
|---|---|---|---|---|---|---|
| `DATABASE_URL` | ✓ `database_url`（必填） | ✓ 占位符 | 由 Secret `db-credentials` 提供 | web/worker/migrate `secretRef` | `app/core/db.py`、`app/db.py`、health、worker | 一致 |
| `DATA_DIR` | ✓ `data_dir` 默认 `./data`；空串/空白显式报错（N-3 已修复） | ✓ `./data` | ✓ `/data` | Dockerfile `DATA_DIR=/data`；web/worker 挂 PVC `/data` | health readiness、资产存储（后续） | 一致 |
| `ASSET_STORE` | ✓ `Literal["local","s3"]` | ✓ `local` | ✓ `local` | ConfigMap 注入 | health readiness | 一致 |
| `FRONTEND_DIST_DIR` | ✓ `Path | None` | ✓ 空 | 未设 | Dockerfile `=/app/frontend-dist`；`web.yaml` 显式设置为 `/app/frontend-dist` | `app/api/static.py` | 三处一致 |
| `PUBLIC_BASE_URL` | ✓ | ✓ `http://localhost:8000` | ✓ `https://super-atoms.alfred-develop.online` | ConfigMap | 配置字段（后续链接生成） | 一致 |
| `DEMO_TOOLS_ENABLED` | ✓ `bool=False` | ✓ `false` | ✓ `false` | ConfigMap | 配置字段（后续连接器） | 一致 |
| `AGNO_TELEMETRY` | ✓ 强制 `False`（字段校验器） | ✓ `false` | ✓ `false` | ConfigMap | `app/core/config.py` import 时强制 env=false | 一致且防误开 |
| `SYSTEM_LLM_ADAPTER` | ✓ `deepseek` | ✓ `deepseek` | ✓ `deepseek` | ConfigMap | S1-01 seed（后续） | 一致 |
| `SYSTEM_LLM_MODEL` | ✓ `deepseek-chat` | ✓ `deepseek-chat` | ✓ `deepseek-chat` | ConfigMap | 同上 | 一致 |
| `SYSTEM_LLM_BASE_URL` | ✓ `str | None` | ✓ 空 | ✓ `https://api.deepseek.com` | ConfigMap | 同上 | 一致 |
| `SYSTEM_LLM_API_KEY` | ✓ `SecretStr | None` | ✓ 空 | 不入 ConfigMap；Secret `llm-credentials` | web/worker/migrate `secretRef`（migrate 多余，见 N-2） | 不打印、不入日志 | 一致 |
| `SYSTEM_LLM_API_KEY_REF` | ✓ 默认 `SYSTEM_LLM_API_KEY` | ✓ | 未设（用默认） | — | S1-01 seed | 一致 |
| `PORT` | ✓ 默认 8000 | ✓ `8000` | 未设 | web env `8000`；sandbox env `8080`；Dockerfile `PORT=8000` | `app/core/config.py`（web 入口未用，见 N-1）；sandbox `config.js` 读 `PORT` | 一致（带 N-1） |
| `LOG_LEVEL` / `ENVIRONMENT` | ✓ 默认 `INFO` / `development` | ✓ | 未设（用默认） | — | 日志 | 一致 |
| `WORKER_CONCURRENCY` | ✓ 默认 2 | ✓ `2` | 未设 | `worker.yaml` env `2` | worker 入口 | 一致 |
| `WORKER_QUEUES` | ✓ 默认空 | ✓ | 未设 | — | worker 入口（空=全部队列） | 一致 |
| `WORKER_SHUTDOWN_GRACE_SECONDS` | ✓ `float | None` | ✓ 空 | ✓ `150` | `worker.yaml` 也显式 `150`；`terminationGracePeriodSeconds: 180` | worker 入口 | 一致且 150 < 180 |
| `WORKER_POLL_INTERVAL` | ✓ 默认 `1.0` | ✓ `1.0` | 未设 | — | worker 入口 | 一致 |
| `BUILDER_SANDBOX_URL` | ✗ 无字段 | ✗ | ✓（标 ASSUMPTION） | ConfigMap | S1-05 才消费 | 待接线（S-3） |
| `PUBLIC_WILDCARD_BASE` | ✗ 无字段 | ✗ | ✓ | ConfigMap | S1-06 才消费 | 待接线（S-3） |
| 前端 `VITE_BOOTSTRAP` / `VITE_API_PROXY_TARGET` | — | — | — | 镜像构建未传 `VITE_BOOTSTRAP` | 仅前端构建期；`BootstrapGate` 默认关闭（S0 静态占位，S1-07 开启） | 符合 S0 预期 |
| sandbox `PORT` / `NODE_ENV` / `SANDBOX_HOST` / `SANDBOX_NPM_CACHE` / `SANDBOX_TMP_ROOT` / `PLAYWRIGHT_BROWSERS_PATH` | — | — | — | `sandbox.yaml` 设 `PORT=8080`、`NODE_ENV=production`；Dockerfile 设其余默认（`SANDBOX_HOST=0.0.0.0`、`SANDBOX_NPM_CACHE=/opt/npm-cache`、`SANDBOX_TMP_ROOT=/tmp/build`、`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`） | `builder_sandbox/lib/config.js`、`chromium.js` | 一致（Dockerfile `TMPDIR` 顺序问题见 B-3） |

### 4.2 启动命令、镜像与 COPY 路径

| 项 | 期望 | 实际 | 结论 |
|---|---|---|---|
| web 入口 | `uvicorn app.main:app` :8000 | `Dockerfile` ENTRYPOINT 同；`web.yaml` 用默认 entrypoint；`containerPort: 8000`、Service 80→8000 | 一致 |
| worker 入口 | `python -m app.worker` | `worker.yaml command` 同；无 Service/ports/Ingress；镜像同 web | 一致 |
| migrate 入口 | `python -m app.db setup` | `migrate-job.yaml command` 同；`app/db.py` 提供 `setup/migrate/ensure-procrastinate` | 一致 |
| sandbox 入口 | `node lib/server.js` :8080，`/healthz` | `builder_sandbox/Dockerfile CMD` 同；`sandbox.yaml` 端口 8080 + exec 探针 `node -e fetch(.../healthz)`；Service 8080 | 一致 |
| Dockerfile COPY 源路径 | `pyproject.toml`、`uv.lock`、`app/`、`alembic/`、`skills/`、`frontend/package.json`、`frontend/pnpm-lock.yaml`、`frontend/` | 全部存在（`skills/builtin/.gitkeep`）；`frontend` 构建产物 `dist` 由 stage 1 生成后复制到 `/app/frontend-dist` | 一致 |
| `[tool.uv] package=false` + `[tool.alembic]` | 无 `alembic.ini` 可工作 | 干净环境实测 `alembic check`、`app.db setup` 均通过；全仓库无脚本/CI/文档误引用 `alembic.ini`（仅说明“不存在”） | 一致 |
| 镜像 | `ghcr.io/alfredchaos/super-atoms-web:<sha>`、`super-atoms-sandbox:<sha>` | manifests 与 CI 使用相同仓库与 `${{ github.sha }}`；`__IMAGE_TAG__` 占位符由 `sed` 替换；`kubectl kustomize` 渲染出 12 个资源 | 一致（构建被 B-3 阻塞） |
| 镜像构建 | 本地/CI 可构建 | 本地 Docker Hub 出网超时；CI `images` 未执行；sandbox 镜像在 Playwright 安装步失败（B-3） | **未通过** |

### 4.3 安全与边界

| 检查点 | 结论 | 证据 |
|---|---|---|
| 无密钥入库 | PASS | `git grep` 未发现真实 key/token/私钥；仅 `.env.example` 占位符、测试假值、CI 本地 `postgres:postgres`；`SYSTEM_LLM_API_KEY` 为 `SecretStr` |
| `.gitignore` / `.dockerignore` | 通过 | `.dockerignore` 排除 `.env*`、`node_modules`、缓存、`dist`、`tests`、`scripts`、`deploy`、`builder_sandbox`、`spikes`、`prototype`；`.gitignore` 已补 `__pycache__/`、`*.py[cod]`、`.venv/`、`.pytest_cache/`、`.ruff_cache/`（S-5 已修复）；`builder_sandbox/.gitignore`、`frontend/.gitignore` 覆盖 `node_modules`/`dist`/`.cache`/`.tmp` |
| 静态托管路径穿越 / 前缀保护 | 部分通过 | `has_unsafe_segments` 拒绝 `..`、NUL、反斜杠；`resolve_safe_file` 用 `resolve()` + `is_relative_to` 拒绝符号链接逃逸；`/api/nope`、`/health/nope`、缺失 `/assets/*.js`、`POST /api/nope` 均 404；实测穿越请求 404；**`/skills` 误保护已修复（S-1，本分支 commit `b3e52fe`）**：精确 `/skills` 走 SPA，`/skills/foo` 仍 404 |
| 日志脱敏 | PASS | `SecretRedactionFilter` + `JsonFormatter` 双重脱敏；环境变量名单、Authorization/Bearer、`sk-`、JWT、数据库连接串等规则；`tests/test_logging_redaction.py` 通过 |
| sandbox 路径 / 依赖白名单 / 请求体 / 超时 / 清理 | PASS | `validate.js` 拒绝绝对路径、`.`/`..`、反斜杠、控制字符、隐藏段、`node_modules/`、`dist/`，资产限 `public/assets/…` 并强制二进制扩展名/MIME 白名单（S-2 已修复，main `2821f67`）；依赖白名单 14 个包 + 简单 semver + 忽略并重写 `scripts`；裸 import 扫描；body 40 MB 上限、limits 取 `min(request, server_default)`；进程组 SIGKILL + 每请求 `mkdtemp` + `finally cleanup`；日志/栈路径脱敏；`verify.js` 拦截非本机请求；镜像构建已由 CI `images` 验证（B-3 已关闭） |
| sandbox 隔离（K8s） | 通过（待加固） | 无 Secret/PVC/DB 挂载；ClusterIP 无 Ingress；NetworkPolicy 默认拒绝全部 Ingress/Egress，仅放通 `component=worker` → 8080；exec 探针避开 HTTP 探针拦截；`sandbox.yaml` 未设只读根文件系统（S-7） |
| worker 优雅退出 | PASS | `terminationGracePeriodSeconds: 180` > `WORKER_SHUTDOWN_GRACE_SECONDS: 150`；实测 SIGTERM 等待任务完成、退出 0、`procrastinate_workers` 清空 |
| 导入边界 / AgentOS 未暴露 | PASS | `tests/test_import_boundaries.py` 通过；`scripts/export_openapi.py` 只有 `/health/live`、`/health/ready`；`app.main` 不导入 `agno` |
| CI 权限最小化 | PASS | 顶层 `permissions: contents: read`；仅 `images` job 追加 `packages: write`；GHCR 登录仅在 `push main`；PR 上只构建不推送；`images` job `needs` 三个检查 job |

### 4.4 文档 / 追踪

| 项 | 结论 |
|---|---|
| Secret / 资源名 | `deploy.md` 与 manifests 一致：`web-config`、`db-credentials[DATABASE_URL]`、`llm-credentials[SYSTEM_LLM_API_KEY]`、`cloudflare-origin-tls`、`builder-sandbox` Service/Deployment、`data` PVC、`migrate` Job、`builder-sandbox-deny-all` / `builder-sandbox-allow-worker` NetworkPolicy、`super-atoms` Ingress |
| 域名 / TLS / 探测 Host 头 | `ingress.yaml` 的 `super-atoms.alfred-develop.online` + `*.alfred-develop.online` 与 `deploy.md` §3/§5.4 一致；`web.yaml` 探针带 `Host: super-atoms.alfred-develop.online`，与 T0-04 结论一致 |
| 过时陈述 | `deploy.md §4.2/§10/§11`、`docs/implementation/README.md`、`builder_sandbox/README.md` 有过时内容（S-4） |
| GATE-S0 验收项 | 逐项映射见 [`../../gate-s0.md`](../../gate-s0.md) |

## 5. 结论

- 后端与前端脚手架实现质量良好：测试、lint、迁移幂等、健康检查、worker 优雅退出、静态托管与导入边界均实测通过；`.env.example`、ConfigMap、Dockerfile、manifests 的配置名与启动命令总体一致，无真实密钥入库。
- **3 个 blocker 复评均已 CLOSED**：B-1 `3c67708` + CI 全绿（run `52179049126`/`52180996537`）；B-2 `2821f67`（干净缓存 148 packument/55 tarball、69/69，部署 Pod 内无锁离线安装通过）；B-3 `836e3c5`（CI `images` 成功产出镜像，sandbox Pod 运行 1/1 Ready）。GATE-S0 结论由 FAIL 更新为 **PASS**。
- 非 blocker 共 15 项（9 should-fix + 6 nit）：S-1、S-5、N-3（`b3e52fe`）与 S-2（`2821f67`）已修复；其余 S-3、S-4、S-6..S-9 与 N-1..N-6 保持登记（不阻塞），由后续切片处理；部署记录另见一条非阻塞观察：web uvicorn access logger 出现 `--- Logging error ---`（归 S1 日志修复，见 `deploy-log.md §12.5`）。
