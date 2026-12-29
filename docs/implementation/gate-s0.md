# GATE-S0 门禁结论：脚手架验收（S0-01..04）

> **日期**：2026-12-28（初评 22:00Z；**最终复评 22:34Z**）· **对应 issue**：[GitHub #10](https://github.com/AlfredChaos/super-atoms/issues/10)（GATE-S0）· **Risk**：normal
> **验证对象**：`AlfredChaos/super-atoms` 的 `main@665554c`（含 S0-01 后端、S0-02 前端、S0-03 builder-sandbox、S0-04 CI/K8s、S-1/S-5/N-3 修复与 B-1..B-3/S-2 修复）；**线上部署 SHA `a92b532`**（`deploy-log.md §12.7`）。
> **证据**：[`evidence/s0/gate-s0-verification.md`](evidence/s0/gate-s0-verification.md)（含 §8 最终复评附注）· [`evidence/s0/code-review.md`](evidence/s0/code-review.md)（含 §1.1 blocker 复评状态表）
> **结论**：**PASS（放行 S1）**。3 个 blocker（B-1..B-3）全部 **CLOSED**（修复合入 `main`、CI 全绿并产出镜像、部署完成且线上冒烟通过）；S-1/S-2/S-5/N-3 已修复；剩余非阻塞项 S-3、S-4、S-6..S-9、N-1..N-6 与部署日志观察保持登记，不阻塞 S1。

## 0. 门禁摘要

| 维度 | 结果 | 说明 |
|---|---|---|
| 后端干净启动与测试 | **PASS** | `uv sync --locked`、`ruff` 通过；`pytest` 59 passed（后续修复后 60 passed）；`app.db setup` 连续两次幂等；`alembic check` 无漂移；health live/ready 200、空库 ready 503；worker 消费任务并 SIGTERM 退出 0；OpenAPI 仅 2 条 health 路由；静态托管通过（S-1 已修复） |
| 前端干净构建与测试 | **PASS** | frozen 安装；build；Vitest 35 passed；typecheck；lint（exit 0，5 warning）；lockfile 无 `next`/`ai`/`@ai-sdk/*`；headless Chrome 预览渲染正常；入口 402.23 kB / 129.9 kB gzip（S-9 登记） |
| sandbox 测试与服务 | **PASS** | `2821f67` 后干净缓存 `warm-cache`（148 packument / 55 tarball）→ `npm test` **69 passed / 0 failed**；CI sandbox job 全绿（run `52180996537`，2m37s）；`/healthz` 200；线上 Pod 内无锁离线安装成功、`x.html` 被拒（`deploy-log.md §12.7`） |
| 契约一致性审查 | **PASS** | env 名、启动命令、COPY 路径、`alembic.ini` 缺失、导入边界、静态穿越、日志脱敏、CI 权限、文档资源名均已核对；原 3 blocker + 15 非阻塞项全部登记，其中 6 项已修复 |
| CI | **PASS** | `main@23bab5c` run `52179049126` 全绿；`main@a92b532` run `52180996537` 全绿（backend/frontend/sandbox/images，产出 public GHCR 镜像） |
| 部署与线上冒烟 | **PASS** | `a92b532` 已部署：web/worker/builder-sandbox 全部 1/1 Ready，T0-04 `hello-*` 已清理，迁移 Job 可重入；22:34Z 复测 `/health/live`、`/health/ready`、`/`、`/skills` 均 200，`/skills/foo`、`/api/nope` 404，`/assets/index-Do1fhTsi.js` 200 |

## 1. Blockers 复评状态（全部 CLOSED）

| ID | 原问题 | 修复 commit（main） | 关闭证据 | 状态 |
|---|---|---|---|---|
| **B-1** | `main` CI 红：`.github/workflows/ci.yml` sandbox job 未预热离线 npm 缓存，`npm test` 失败，`images` 跳过。 | `3c67708`（`fix(ci): warm sandbox offline npm cache and registry metadata`） | CI run `52179049126`（`main@23bab5c`）与 `52180996537`（`main@a92b532`）backend/frontend/sandbox/images 全绿；`images` 产出 `<sha>` 镜像。 | **CLOSED** |
| **B-2** | `warm-cache.mjs` 用已提交 lockfile 预热，缓存只有 tarball（0 packument）；干净环境 `warm-cache` → `npm test` 仅 61/63，无锁离线用例失败；README 声明不成立。 | `2821f67`（`fix(sandbox): cache npm packuments and restrict baked asset types`） | 锁定安装缓存 tarball + 无锁安装缓存 packument（实测 148 packument / 55 tarball）；干净缓存 69/69；CI run `52180996537` sandbox ✓（2m37s，含新增用例）；部署 Pod 内无锁 `npm install --offline --package-lock=false` 成功（`deploy-log.md §12.7`）。 | **CLOSED** |
| **B-3** | `builder_sandbox/Dockerfile`：`ENV TMPDIR=/tmp/build` 先于 `mkdir /tmp/build` 生效；Playwright 安装报 `ENOENT: mkdtemp '/tmp/build/…'`，sandbox 镜像构建失败。 | `836e3c5`（`fix(sandbox): create /tmp/build before playwright browser install`） | CI run `52179049126`/`52180996537` 的 `Build sandbox image` ✓ 并推送 `super-atoms-sandbox:<sha>`；`deploy-log.md §12` 记录 `builder-sandbox` 滚动到 `a92b532` 1/1 Ready，容器内 `/healthz` 200（`chromium=ok`）。 | **CLOSED** |

**复评关闭依据**：上述修复均已在 `main@665554c`；原 FAIL 记录保留在 `evidence/s0/*` 历史章节与 code review 原 finding 表中，供审计追溯。

## 2. 验收 Checklist 对照

### 2.1 GATE-S0（`docs/implementation/issues.md`）

| 验收项 | 结果 | 证据 |
|---|---|---|
| [x] 新环境按文档启动全部组件成功；`/health/live` 200；worker 消费任务；sandbox 示例构建通过；frontend 构建成功 | **PASS** | 后端/前端实测通过；sandbox 干净缓存 `warm-cache` → `npm test` 69/69（`2821f67`）；worker `ping` 任务 + SIGTERM 1.03 s 退出 0；frontend build/35 tests 通过 |
| [x] CI 绿；部署冒烟 200；`.env.example`/文档覆盖配置；无明文密钥 | **PASS** | CI run `52179049126`/`52180996537` 全绿（含 images）；线上 `/health/live`、`/health/ready`、`/`、`/skills` 均 200（22:34Z 复测）；`.env.example` 覆盖 `Settings` 全字段；无真实密钥入库 |
| [x] 集中 review blocker 全修，非 blocker 已登记；门禁结论/证据链接完整 | **PASS** | B-1..B-3 全部 CLOSED（§1）；非 blocker 15 项登记，其中 S-1/S-2/S-5/N-3 已修复，S-3/S-4/S-6..S-9/N-1..N-6 保持登记；本文件与两份证据已更新 |

### 2.2 验证任务验收

| 验收项 | 结果 | 证据 |
|---|---|---|
| [x] 后端（`uv sync`/ruff/pytest ≥59 + 干净 PG 启动/setup/health/worker/OpenAPI/静态托管冒烟） | **PASS** | 原验证 59 passed，修复后 60 passed；`ruff` 通过；setup 两次幂等；live/ready 200 + 空库 503；worker SIGTERM 1.03 s 退出 0；OpenAPI 仅 health；`/skills` 直达 200 HTML（线上已复测） |
| [x] 前端（frozen install/build/test/typecheck/lint + 大小与依赖检查） | **PASS** | 35 passed；lint exit 0；build 产物与大小已记录；锁文件无 `next`/`ai`/`@ai-sdk/*`；preview 渲染通过 |
| [x] sandbox（`npm ci`/test 63 + healthz） | **PASS** | `2821f67` 后 69/69（含新增 S-2 用例）；`/healthz` 200；CI sandbox + images 成功；线上 Pod 内验证通过（`deploy-log.md §12.7`） |
| [x] 契约一致性审查覆盖 env/命令/COPY 路径/安全边界/文档，blocker 为 0 或有明确修复/报告；非 blocker 登记 | **PASS** | 3 blocker 已修复关闭；原 9 should-fix + 6 nit 全部登记 owner；S-1/S-2/S-5/N-3 已修复 |
| [x] 三份文档写入 `docs/implementation/evidence/s0/` + `docs/implementation/gate-s0.md`；提交在分支，无密钥，无代码越界修改 | **PASS** | 三份文档在 `gate-s0-verify`（基于 `main@665554c`）；修复提交 `b3e52fe` 仅改 S-1/S-5/N-3 相关文件与 `.gitignore`；无密钥 |

## 3. 非阻塞 findings 登记（不阻塞 S1）

完整表见 [`evidence/s0/code-review.md`](evidence/s0/code-review.md) §2–§3。已修复项：

- **S-1**（`b3e52fe`）：`/skills` 直达走 SPA，`/skills/...` 保持保护；线上 `/skills` 200 HTML、`/skills/foo` 404。
- **S-2**（`2821f67`）：sandbox 烘焙资产增加二进制扩展名/MIME 白名单并拒绝 HTML/SVG/JS 内容；线上 `x.html` 被拒（400）。
- **S-5**（`b3e52fe`）：`.gitignore` 增加 `__pycache__/`、`*.py[cod]`、`.venv/`、`.pytest_cache/`、`.ruff_cache/`。
- **N-3**（`b3e52fe`）：`DATA_DIR` 空串/空白显式报错并去首尾空白；`tests/test_config.py` 覆盖。

仍登记、不阻塞（后续切片处理）：

- **S-3** ConfigMap 的 `BUILDER_SANDBOX_URL`、`PUBLIC_WILDCARD_BASE` 尚未进入 `Settings`（`extra="ignore"` 静默忽略）；S1-05/S1-06 落地时接线。
- **S-4** 部分文档过时陈述（`deploy.md` 较早章节、`docs/implementation/README.md` 等）；S0 收尾/文档 owner 更新。
- **S-6** CI frontend job 未跑 `pnpm lint`。
- **S-7** sandbox/web/worker K8s 安全上下文加固（只读根文件系统、initContainer 能力限制）。
- **S-8** 根 `Dockerfile` 的 `uv:latest` 未 pin。
- **S-9** 前端入口 402.23 kB / 129.9 kB gzip、`FilesTab` 521.33 kB 偏大，S1-07/W3 拆分。
- **N-1**、**N-2**、**N-4**、**N-5**、**N-6**：见 code review §3（端口环境变量、migrate 多余 Secret、文档假设、Actions Node 20 警告、images guard 缺 `skills` 检查）。
- **部署观察（非阻塞）**：web 日志每次响应后出现 uvicorn access logger 的 `--- Logging error ---`（`SecretRedactionFilter` 将 `record.args` 置 `None`，请求仍 200、结构化 JSON 日志正常）；归 S1 日志修复（`deploy-log.md §12.5`）。

## 4. 未验证项 / 保留项

| 项 | 状态 | 原因 / 后续 |
|---|---|---|
| 真实 Provider 配置（`/health/ready` 的 `system_provider`） | 占位 `not_implemented` | 按计划归 S1-01，不阻塞 S0 |
| 1280×800 / 390px 响应式像素人工验收 | 未做 | 归人工 / S1-07；本次仅做 1440×900 预览截图冒烟 |
| 本机 Docker 构建 | 本机出网超时，未重跑 | 镜像构建已由 CI `images` job 在 Linux 验证并部署；本机不作为阻断 |
| 非阻塞 findings S-3/S-4/S-6..S-9/N-1..N-6 | 登记 | 已分配 owner，后续切片/W3 处理 |
| 部署后 access logger 错误 | 观察 | 不阻塞，归 S1 日志修复（`deploy-log.md §12.5`） |

## 5. 建议下一步

1. **放行 S1 纵向主链**：S1-01（系统 Provider）、S1-03（前端壳/导航等按计划）、S1-07（前端主流程）可进入开发；S-3 随 S1-05/S1-06 接线，S-9 随 S1-07/W3 拆分。
2. **日志修复**：S1 处理 uvicorn access logger 与 `SecretRedactionFilter` 的兼容（`deploy-log.md §12.5`）。
3. **S0 收尾跟进**：S-4 文档过时陈述、S-5 已修复、S-6 补 `pnpm lint`、S-7 安全上下文加固、S-8 pin uv 镜像，由 S0-04/文档 owner 排期。
4. **部署与 CI 保持现状**：S1 合并后继续以 SHA 镜像灰度/滚动更新，保持 CI 四 job 全绿与线上冒烟。
