# GATE-S0 门禁结论：脚手架验收（S0-01..04）

> **日期**：2026-12-28 · **对应 issue**：[GitHub #10](https://github.com/AlfredChaos/super-atoms/issues/10)（GATE-S0）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main@9779cb5`（含 S0-01 后端、S0-02 前端、S0-03 builder-sandbox、S0-04 CI/K8s 及 follow-ups）。
> **证据**：[`evidence/s0/gate-s0-verification.md`](evidence/s0/gate-s0-verification.md) · [`evidence/s0/code-review.md`](evidence/s0/code-review.md)
> **结论**：**FAIL（暂缓放行 S1）**。后端、前端、配置契约与安全边界主体通过；**3 个 blocker 未关闭**，集中在 sandbox 的可复现测试与镜像构建链路；线上部署冒烟仍 `[待部署]`（线上仍是 T0-04 `hello`）。修复后复评预计只需重跑 sandbox/CI `images` 与线上 curl，无需重做其余验证。
> **分支进展（不改变门禁结论）**：本分支 commit `b3e52fe` 已修复 3 个非阻塞项 S-1（`/skills` SPA 路由）、S-5（`.gitignore` Python 产物）、N-3（`DATA_DIR` 空串校验）并补测试（`ruff` 通过，`pytest` 60 passed）；B-1..B-3 仍打开，线上 `[待部署]`，门禁结论仍为 **FAIL**，待 blocker 复核。

## 0. 门禁摘要

| 维度 | 结果 | 说明 |
|---|---|---|
| 后端干净启动与测试 | **PASS** | `uv sync --locked`、`ruff`、`pytest` **59 passed**；`app.db setup` 连续两次幂等；`alembic check` 无漂移；health live/ready 200、空库 ready 503；worker 消费任务并 SIGTERM 退出 0；OpenAPI 仅 2 条 health 路由；静态托管核心路径通过（`/skills` 见 S-1） |
| 前端干净构建与测试 | **PASS** | frozen 安装；build；Vitest **35 passed**；typecheck；lint（exit 0，5 warning）；lockfile 无 `next`/`ai`/`@ai-sdk/*`；headless Chrome 预览渲染正常；入口 402.23 kB / 129.9 kB gzip（S-9） |
| sandbox 测试与服务 | **FAIL** | `npm ci`、`npm start` + `/healthz` 200、SIGTERM 退出 0；但全新缓存后 `npm test` **61 passed / 2 failed**（B-2）；服务端代码用例 61 项通过 |
| 契约一致性审查 | **PASS（带非阻塞项）** | env 名、启动命令、COPY 路径、`alembic.ini` 缺失、导入边界、静态穿越、日志脱敏、CI 权限、文档资源名均已核对；3 个 blocker + 9 should-fix + 6 nit 已登记 |
| CI | **FAIL** | `main@9779cb5` run `52177047113`：backend ✓、frontend ✓、sandbox ✗（离线缓存缺失）、images ⊘；旁路 `gate-s0-deploy@3c67708` run `52177856747`：测试已 63/63，但 sandbox 镜像构建 ✗（B-3），images 仍 ⊘ |
| 部署冒烟 | **`[待部署]`** | 2026-12-27T22:00Z 只读 curl 命中 T0-04 `hello` 响应，业务 web/worker/sandbox 尚未上线 |

## 1. Blockers（必须关闭才能放行 S1）

| ID | 问题 | 影响 | 修复 / 状态 | Owner |
|---|---|---|---|---|
| **B-1** | `main` CI 红：`.github/workflows/ci.yml` sandbox job 未预热离线 npm 缓存，`npm test` 失败，`images` job 被跳过。 | 违反 GATE-S0“CI 绿”；无 SHA 镜像；部署无输入。 | 旁路分支 `3c67708`（仅 `ci.yml`，未合入）已让测试 63/63；仍需修 B-2/B-3 后合入并重跑 CI 至 `images` 绿。 | S0-03 / S0-04 |
| **B-2** | `builder_sandbox/scripts/warm-cache.mjs:43-45` 用已提交 lockfile 预热，缓存只有 tarball（0 packument）；干净环境 `npm run warm-cache` → `npm test` 为 61/63，两个无锁离线用例 `ENOTCACHED` / install 失败；README 的缓存大小与 63 passed 声明不成立。 | 干净环境无法复现 S0-03 验收；`3c67708` 只修 CI，本地文档路径仍失败。 | 修 `warm-cache.mjs` 预热 packument（无锁安装或 `npm cache add`），重生成 `fixtures/warm/package-lock.json`，更新 README；修复后本地干净缓存必须 63/63。 | S0-03 |
| **B-3** | `builder_sandbox/Dockerfile`：runtime stage 第 41 行 `ENV TMPDIR=/tmp/build` 先于第 55 行 `mkdir -p /tmp/build` 生效；第 44–47 行 `playwright-core install` 报 `ENOENT: mkdtemp '/tmp/build/playwright-download-…'`。 | sandbox 镜像无法构建 → `images` job 永远无法执行 → 部署冒烟阻塞。 | 在 Playwright 安装 RUN 之前创建 `/tmp/build`（或把 `TMPDIR`/`SANDBOX_TMP_ROOT` ENV 移到创建目录之后）；重跑 CI `sandbox` + `images`。 | S0-03 / S0-04 |

> **复评转 PASS 条件**：`warm-cache.mjs` 修复合入，`builder_sandbox/Dockerfile` 修复合入，`ci.yml` 缓存修复（`3c67708` 或等价）合入 `main`；`main` 的 CI 三个检查 job 与 `images` job 全绿并产出 `<sha>` 镜像；部署 worker 完成迁移与 web/worker/sandbox rollout 后，`https://super-atoms.alfred-develop.online/health/live` 返回新服务响应（非 T0-04 `hello`）且 `/health/ready` 返回 `ReadyResponse`，sandbox 内网 `/healthz` 可达。满足后本门禁可更新为 **PASS**。

## 2. 验收 Checklist 对照

### 2.1 GATE-S0（`docs/implementation/issues.md`）

| 验收项 | 结果 | 证据 / 缺口 |
|---|---|---|
| 新环境按文档启动全部组件成功；`/health/live` 200；worker 消费任务；sandbox 示例构建通过；frontend 构建成功 | **部分 FAIL** | 后端/前端/worker 实测通过；sandbox 服务与示例构建通过，但文档的干净缓存流程 61/63（B-2）；sandbox 镜像构建失败（B-3） |
| CI 绿；部署冒烟 200；`.env.example`/文档覆盖配置；无明文密钥 | **部分 FAIL** | CI 红（B-1）；部署冒烟 `[待部署]`；`.env.example` 覆盖 `Settings` 全部字段（通过）；无明文密钥（通过） |
| 集中 review blocker 全修，非 blocker 已登记；门禁结论/证据链接完整 | **FAIL（待修复）** | blocker 3 项均为打开状态（修复在旁路分支/待实现）；非 blocker 15 项已登记；本文件与两份证据已写入 |

### 2.2 本次 GATE-S0 验证任务验收

| 验收项 | 结果 | 证据 |
|---|---|---|
| 后端（`uv sync`/ruff/pytest ≥59 + 干净 PG 启动/setup/health/worker/OpenAPI/静态托管冒烟） | **PASS（S-1/S-5/N-3 已修复）** | 原验证 59 passed；setup 两次幂等；live/ready 200 + 空库 503；worker SIGTERM 1.03 s 退出 0；OpenAPI 仅 health；静态托管通过；`/skills` 404（S-1）与 N-3 已由本分支 commit `b3e52fe` 修复，修复后 `ruff` 通过、`pytest` 60 passed |
| 前端（frozen install/build/test/typecheck/lint + 大小与依赖检查） | **PASS** | 35 passed；lint exit 0；build 产物与大小已记录；锁文件无 `next`/`ai`/`@ai-sdk/*`；preview 渲染通过 |
| sandbox（`npm ci`/test 63 + healthz） | **FAIL** | `npm ci`、`/healthz` 200 通过；`npm test` 61/63，失败用例与根因见 B-2；镜像构建失败见 B-3 |
| 契约一致性审查覆盖 env/命令/COPY 路径/安全边界/文档，blocker 为 0 或有明确修复/报告；非 blocker 登记 | **PASS（带 blocker 登记）** | 3 blocker 有根因、证据与修复建议；9 should-fix + 6 nit 已登记 owner |
| 三份文档写入 `docs/implementation/evidence/s0/` + `docs/implementation/gate-s0.md`；提交在分支，无密钥，无代码越界修改 | **PASS** | `gate-s0-verification.md`、`code-review.md`、`gate-s0.md`；验证提交基于 `main@9779cb5`，仅新增文档；后续修复 commit `b3e52fe` 只改 S-1/S-5/N-3 相关代码/测试与 `.gitignore`，本提交只更新证据 docs |

## 3. 非阻塞 findings 登记（摘要）

完整表见 [`evidence/s0/code-review.md`](evidence/s0/code-review.md) §2–§3。应在后续切片处理的重点：

- **S-1** `app/api/static.py:28` 把 `/skills` 列为受保护前缀，直达/刷新 `/skills` 返回 404 JSON，而前端有该路由。**已修复（本分支 commit `b3e52fe`）**：`/skills` 改为仅保护 `/skills/...` 子路径，精确 `/skills` 走 SPA；`tests/test_static_frontend.py` 已覆盖。
- **S-2** sandbox `validate.js` 对烘焙资产只校验 MIME 语法、无 MIME/扩展名白名单，可烘焙 `public/assets/*.html`/SVG；建议随 B-2/B-3 修复一并收紧。
- **S-3** ConfigMap 的 `BUILDER_SANDBOX_URL`、`PUBLIC_WILDCARD_BASE` 尚未进入 `Settings`（`extra="ignore"` 静默忽略），S1-05/S1-06 落地时接线。
- **S-4** `deploy.md`、`docs/implementation/README.md`、`builder_sandbox/README.md` 有 S0 合入前的过时陈述，S0 收尾时更新。
- **S-5** `.gitignore` 缺 Python 产物模式。**已修复（本分支 commit `b3e52fe`）**：新增 `__pycache__/`、`*.py[cod]`、`.venv/`、`.pytest_cache/`、`.ruff_cache/`。
- **S-6**–**S-9**：CI 未跑 `pnpm lint`；sandbox/web/worker K8s 安全上下文加固；`uv:latest` 未 pin；前端入口与 `FilesTab` 包体偏大（均仍打开）。
- **N-3** `app/core/config.py` 的 `_empty_string_to_none` 含非可选 `data_dir`，空串会转为 `None` 导致校验失败。**已修复（本分支 commit `b3e52fe`）**：`data_dir` 移出该 validator，新增 `_validate_data_dir` 对空串/纯空白抛出 `DATA_DIR must not be empty`；`tests/test_config.py` 已覆盖默认值、空白报错与去空白。

## 4. 未验证项

| 项 | 状态 | 原因 / 后续 |
|---|---|---|
| 根 `Dockerfile` 镜像构建 | `[未验证]` | 本机 Docker Hub 出网超时；CI `images` job 因 sandbox 失败未执行；B-1/B-3 修复后由 CI `images` 验证 |
| sandbox 镜像构建与非 root/`--network=none` 容器内验收 | **失败（B-3）** | CI run `52177856747` 在 Playwright 安装步 `ENOENT /tmp/build`；修复后重跑 |
| 业务资源部署与三类 Host 冒烟 | `[待部署]` | 线上仍是 T0-04 `hello`（`/health/live` 返回 `probe: live`，`/` 返回 `dashboard hello from T0-04`）；部署 worker 完成后补证 |
| 真实 Secret/Provider 配置（`/health/ready` 的 `system_provider`） | 占位 `not_implemented` | 按计划归 S1-01，不阻塞 S0 |
| 1280×800 / 390px 响应式像素人工验收 | 未做 | 归人工/ S1-07；本次仅做 1440×900 预览截图冒烟 |

## 5. 建议下一步

1. **S0-03 owner**：修 `warm-cache.mjs`（B-2）与 `builder_sandbox/Dockerfile`（B-3），本地干净缓存验证 `npm test` 63/63 与 `docker build`；同步收紧资产 MIME/扩展名白名单（S-2）。
2. **S0-04 owner / Conductor**：合入 `ci.yml` 缓存修复（`3c67708` 或等价）与 B-2/B-3 修复；在 `main` 重跑 CI，确认 backend/frontend/sandbox/images 全绿并产出 `<sha>` 镜像；顺手补 `pnpm lint`（S-6）。
3. **部署 worker**：用新 SHA 镜像按 `deploy.md §8 → §5.2 → §5.3` 完成 `hello-*` 替换、migrate Job、web/worker/sandbox rollout 与线上冒烟；输出 curl 证据。
4. **Conductor**：复核后把本门禁结论更新为 **PASS**，放行 S1-01/S1-03/S1-07；S-1、S-5、N-3 已由本分支 commit `b3e52fe` 修复，S-3 排入 S1-05/S1-06，S-4 由文档 owner 在 S0 收尾处理。
5. **在阻断关闭前，不进入 S1 纵向主链**；如需并行准备 S1-07 前端，可在不依赖 sandbox 镜像的范围内先行，但不得宣称 GATE-S0 通过。
