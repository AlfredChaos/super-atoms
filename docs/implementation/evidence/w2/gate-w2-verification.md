# GATE-W2 验证证据（独立干净环境 + 真实本地栈）

> 验证对象：`main@1f1dbff`（`1f1dbffdc36ff65fccd8d0dd8b12223947cfd230`）；分支 `gate-w2-verify`；日期 2026-12-28（本地 macOS arm64 / Darwin 27.2.0）。
> 环境：Node v26.8.1、pnpm 10.11.0、uv 0.12.13、Python 3.13.7、PostgreSQL 16.16、Playwright 1.63.0 + Chromium 159.0.8154.6；隔离端口 web `8123` / sandbox `8180` / Postgres `55433`。
> 约束执行：不调用真实 LLM、不调用真实 Composio；本地 `SYSTEM_LLM_API_KEY` 为占位字符串；最终证据运行 `llm_calls=0`、`tool_calls=0`；OAuth 使用内置 mock provider。
> 原始命令日志在 [`logs/`](logs/)，页面证据在 [`pages/`](pages/)，发布 journey 证据在 [`publish-atomsdb/`](publish-atomsdb/)。

## 1. 基线与仓库状态

```text
$ git fetch origin main
From github.com:AlfredChaos/super-atoms
 * branch            main       -> FETCH_HEAD
$ git rev-parse HEAD origin/main
1f1dbffdc36ff65fccd8d0dd8b12223947cfd230
1f1dbffdc36ff65fccd8d0dd8b12223947cfd230
$ git rev-list --left-right --count HEAD...origin/main
0	0
$ git branch --show-current
gate-w2-verify
```

- `origin/main` 与 `HEAD` 相同，无额外提交；验证期间未修改 `app/`、`frontend/src/`、`builder_sandbox/`、`deploy/`、`alembic/`。
- 本次只提交 `docs/implementation/gate-w2.md` 与 `docs/implementation/evidence/w2/`。
- 环境摘要：[`logs/environment.txt`](logs/environment.txt)。

## 2. 独立静态/单元验证

### 2.1 后端（`uv sync --frozen`、ruff、pytest 全量）

```text
$ uv sync --frozen
EXIT_SYNC=0
$ uv run ruff check .
All checks passed!
EXIT_RUFF=0
$ uv run pytest -q
..........................s............................................. [ 18%]
........................................................................ [ 36%]
........................................................................ [ 54%]
........................................................................ [ 72%]
........................................................................ [ 90%]
....................................                                     [100%]
395 passed, 1 skipped in 145.50s (0:02:25)
EXIT_PYTEST=0
```

- 实际数字：**395 passed / 1 skipped / 145.50s**；达到基线 `≥395 passed / 1 skipped`。
- 完整输出：[`logs/backend.txt`](logs/backend.txt)。

### 2.2 Alembic 空库迁移 + 无漂移

在 launch Postgres 上新建干净数据库 `alembic_clean`，不跑 seed：

```text
$ DATABASE_URL=postgresql://postgres@127.0.0.1:55433/alembic_clean uv run alembic upgrade head
EXIT_UPGRADE=0
$ DATABASE_URL=... uv run alembic check
No new upgrade operations detected.
EXIT_CHECK=0
$ DATABASE_URL=... uv run alembic current
0002_idempotency_keys (head)
$ uv run alembic check          # launch DB (app.db setup 后)
No new upgrade operations detected.
EXIT_LAUNCH_CHECK=0
```

- 空库 upgrade head exit 0；干净库与 launch DB 均无 schema 漂移；随后 `dropdb alembic_clean`。
- 输出：[`logs/alembic-clean.txt`](logs/alembic-clean.txt)；launch 空数据目录的 `app.db setup` 输出见栈日志（`0000_baseline → 0001_p0_schema → 0002_idempotency_keys`；`alembic: head; procrastinate: installed`）。

### 2.3 前端（install/typecheck/test/build + 入口预算）

```text
$ cd frontend && pnpm install --frozen-lockfile
Lockfile is up to date, resolution step is skipped
EXIT_INSTALL=0
$ pnpm typecheck
EXIT_TYPECHECK=0
$ pnpm test
 Test Files  32 passed (32)
      Tests  204 passed (204)
   Duration  9.18s
EXIT_TEST=0
$ pnpm build
dist/assets/index-Cs-LCsIV.js                              387.82 kB │ gzip: 124.12 kB
dist/assets/FilesTab-Dc6rRHrV.js                           668.39 kB │ gzip: 229.31 kB
✓ built in 373ms
EXIT_BUILD=0
```

- 实际数字：**32 files / 204 tests passed**（基线 ≥204）；入口 **387.82 kB / gzip 124.12 kB**，满足 ≤500 kB / ≤150 kB gzip 预算。
- `FilesTab` 懒加载块 668.39 kB / 229.31 kB 触发 Vite >500 kB warning（不在入口预算内；建议 W3 评估拆分）；`react-compiler-runtime` 的 `"use no memo"` directive warning 为上游非阻塞提示。
- 完整输出：[`logs/frontend.txt`](logs/frontend.txt)。

### 2.4 builder_sandbox（`npm test`）

首次 `npm test` 因缺少离线缓存失败（`offline npm cache missing ... run "npm run warm-cache"`），按 skill 前置步骤执行：

```text
$ cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund
added 1 package in 305ms
EXIT_CI=0
$ npm run warm-cache
warming offline npm cache: npm install --ignore-scripts --no-audit --no-fund --no-progress --cache .../builder_sandbox/.cache/npm-cache
warming offline npm cache: npm install --ignore-scripts --no-audit --no-fund --no-progress --package-lock=false --cache ...
EXIT_WARM=0
$ npm test
=== summary ===
{
  "passed": 69,
  "failed": 0,
  "env": {"node": "v26.8.1", "npm": "11.19.0", "platform": "darwin-arm64", "playwright_core": "1.63.0", "cache_bytes": 275118594},
  "measurements": {"build_total_ms": 1080, "verify_ms": 1020, "end_to_end_ms": 2100, "dist_files": 8, "dist_total_bytes": 253044}
}
EXIT_TEST=0
```

- 实际数字：**69 passed / 0 failed**（基线 69/69）；内部真实离线构建+Chromium 验证 2.1s；`warm-cache` 为一次性网络准备（275,118,594 B），测试自身离线运行。
- `run-tests.mjs` 未打印整套总耗时；以上为日志内 summary 的测量值。完整输出：[`logs/sandbox.txt`](logs/sandbox.txt)。

### 2.5 Eval CLI（`triage-20` + `judge-12`，mock）

对已迁移的 launch DB（含 `seed_system_defaults`）运行：

```text
$ uv run python -m app.eval --suites triage-20,judge-12 --mock
{
  "ok": true,
  "mock": true,
  "suites": ["triage-20", "judge-12"],
  "runs": [
    {"suite":"triage-20","status":"succeeded","provider":"mock","model":"deterministic-rules-v1","case_count":20,"metrics":{"f1":1.0,"explicit_request_compliance":1.0}},
    {"suite":"judge-12","status":"succeeded","provider":"mock","model":"deterministic-rules-v1","case_count":12,"metrics":{"misrelease_rate":0.0}}
  ],
  "gates": [
    {"name":"triage-20 f1>=0.9","status":"pass","value":1.0,"threshold":0.9},
    {"name":"triage-20 explicit_request_compliance>=1.0","status":"pass","value":1.0,"threshold":1.0},
    {"name":"judge-12 misrelease<=1/12","status":"pass","value":0.0,"threshold":0.08333333333333333}
  ],
  "exit_code": 0
}
EXIT_EVAL=0
```

- 两 suite 均 `succeeded`，`ok=true`，`exit_code=0`，三项 gate 全 `pass`；`limitations` 标注 mock 为确定性规则、不代表真实 LLM/Pip；tokens 为字符估算。
- 完整输出与全部字段：[`logs/eval-mock.txt`](logs/eval-mock.txt)。

## 3. 真实本地栈

### 3.1 启动与 Doctor

```text
$ .agents/skills/verify-super-atoms/scripts/launch.sh \
    --run-id gate-w2-verify --web-port 8123 --sandbox-port 8180 \
    --pg-port 55433 --pg-db super_atoms_verify
[verify] launched run gate-w2-verify
[verify]   web:       http://localhost:8123  (/health/ready: ok, SPA: served)
[verify]   sandbox:   http://127.0.0.1:8180/healthz
[verify]   postgres:  postgresql://postgres@127.0.0.1:55433/super_atoms_verify (local_pg)
[verify]   bootstrap: default project 0c2e424f-5df6-45c9-b2f5-df8ba09d31aa
EXIT_LAUNCH=0

$ .agents/skills/verify-super-atoms/scripts/doctor.sh --run-id gate-w2-verify
PASS  run_state / postgres / migrations (0002_idempotency_keys)
PASS  web_process / web_port 8123 / web_live / web_ready (database/migrations/system_provider/asset_store ok)
PASS  frontend_dist / spa
PASS  sandbox_process / sandbox_port 8180 / sandbox_healthz (chromium ok)
PASS  worker / system_provider / owner_session (default_project_id=0c2e...)
doctor: all checks passed
EXIT_DOCTOR=0
```

- 使用 `launch.sh` 空数据目录 + `scripts/local_pg.sh` 隔离端口；真实 SPA 由后端 `FRONTEND_DIST_DIR` 服务；owner Cookie 由 bootstrap 探针保存。
- 日志：[`logs/launch.txt`](logs/launch.txt)、[`logs/doctor.txt`](logs/doctor.txt)、[`logs/environment.txt`](logs/environment.txt)。
- **实现侧缺陷（W2-S1）**：worker 启动后首个 `schedule_scan_periodic` 在完成扫描后记录日志时抛 `KeyError: "Attempt to overwrite 'created' in LogRecord"`，任务 `failed`（`procrastinate_jobs` 中 `schedule_scan_periodic|failed|1`）；证据 [`logs/worker-schedule-error.txt`](logs/worker-schedule-error.txt) 与 `logs/environment.txt`。扫描副作用（写 event/enqueue）发生在日志异常之前，但任务状态必败。

### 3.2 `publish-atomsdb` journey（真实浏览器）

```text
$ .agents/skills/verify-super-atoms/scripts/drive.sh \
    --feature publish-atomsdb \
    --evidence-dir docs/implementation/evidence/w2/publish-atomsdb \
    --run-id gate-w2-verify
[drive] PASS bootstrap-home
[drive] PASS open-workspace
[drive] PASS precondition-seed
[drive] PASS preview-tab-version
[drive] PASS preview-iframe
[drive] PASS publish-ui
[drive] PASS host-routing-check
[drive] PASS atomsdb-write-ui
[drive] PASS atomsdb-reload-persist
[drive] PASS db-app-state
[drive] PASS unpublish-ui
[drive] PASS unpublish-404-and-data-retained
[drive] feature publish-atomsdb passed; evidence in docs/implementation/evidence/w2/publish-atomsdb
EXIT_DRIVE=0
```

- **12/12 通过**：预览 iframe → 发布 `shanye-verify` → 应用 Host 校验 CSP/no-store 且 dashboard Host 拒绝 `/api/apps` → atomsdb 写入/刷新持久化（DB 行）→ 下线 404 且 `app_state` 保留。
- **Stand-in 标注**：`seed_precondition.py` 为 Nova/Pip 产出（verified version + dist artifact）的 precondition seed；Playwright context.route 把 `https://*.alfred-develop.online` 映射到本地后端并保留 Host 头，是本地 Ingress/DNS/TLS stand-in；所有响应仍来自真实后端。无真实 LLM 调用。
- 原始结果：[`publish-atomsdb/result.json`](publish-atomsdb/result.json)、截图 `01-home-bootstrap.png`…`08-published-app-404.png`、HTTP/DB dump（`http-app-host.txt`、`db-after-publish.txt`、`db-after-unpublish.txt` 等）；命令日志 [`logs/drive-publish.txt`](logs/drive-publish.txt)。

### 3.3 W2 页面真实会话（Projects / Issues / Agents / Skills / Schedules / Connectors / Console / Eval）

- 真实登录会话：使用 `launch.sh` 生成的 `sa_owner` Cookie（匿名 owner 真实会话，bootstrap 探针保存于 run dir）；在 Playwright context 注入 cookie 后先 `fetch /api/session` 确认 `authenticated:true`。
- 真实数据由真实后端 API 产生：9 个 Issues（含 blocked 依赖、Nova 指派、并发编号）、1 个 schedule（Asia/Shanghai 08:30）、2 个 mock 连接器账号（gmail/slack）+ 1 个 pending google_calendar、Nova 3 条 grants、provider/media mock、上传图片 + AIGC mock、OAuth 日志卡片、eval CLI/API mock runs、memory notes、inbox events。
- 结果 **14/14 步骤通过**，**0 console error / 0 page error / 0 HTTP≥400**：

| 步骤 | 结果 | 证据文件 |
|---|---|---|
| Projects 列表真实项目（默认项目行） | PASS | `pages/01-projects.png` / `.txt` |
| Issues 看板 4 列 + 真实 issues + blocked 展示 | PASS | `pages/02-issues-board.png` / `.txt` |
| Issues 依赖图（9 节点） | PASS | `pages/03-issues-dag.png` / `.txt` |
| Issue 抽屉（字段、阻塞横幅、依赖、派发区） | PASS | `pages/04-issue-drawer.png` / `.txt` |
| Agents 4 个智能体 + Nova effective_model + grants | PASS | `pages/05-agents-nova.png` / `.txt` |
| Skills 市场 5 张种子卡 + 我的技能库空态（真实 installed=0） | PASS | `pages/06-skills-market.png` / `.txt`、`pages/07-skills-library.png` / `.txt` |
| Schedules 真实 schedule + cron preview 5 次 | PASS | `pages/08-schedules.png` / `.txt`、`pages/09-schedule-preview.png` / `.txt` |
| Connectors 4 个账号（gmail/slack 已连接、slack error、google_calendar pending）+ Mock 工具包 | PASS | `pages/10-connectors.png` / `.txt` |
| Console Needs you 显示 pending OAuth + health | PASS | `pages/11-console-needs-you.png` / `.txt` |
| Console Inbox 显示真实 webhook/manual/schedule 事件（4 条） | PASS | `pages/12-console-inbox.png` / `.txt` |
| Console Policy & Memory 显示已保存 notes + observe policy | PASS | `pages/13-console-settings.png` / `.txt` |
| Eval 页面 5 个 suites / 5 gates（通过×3、未知×2）/ runs + run detail | PASS | `pages/14-eval-overview.png` / `.txt`、`pages/15-eval-run-detail.png` / `.txt` |
| Workspace Canvas 真实 4 个 asset 节点；**bot 节点 0（W2-S4）** | PASS（含 finding） | `pages/16-workspace-canvas.png` / `.txt` |
| 390×844 Projects + Issues 窄屏重排、无横向溢出（0px/0px） | PASS | `pages/17-projects-narrow.png` / `.txt`、`pages/18-issues-narrow.png` / `.txt` |

- 汇总：[`pages/result.json`](pages/result.json)、运行日志 [`logs/pages.txt`](logs/pages.txt)。
- 无障碍基础检查（8 个 W2 页面）：**0 未命名按钮 / 0 无标签 input/select/textarea / 0 无 alt 图片**，每页 1 个 h1；结果 [`pages/a11y.json`](pages/a11y.json)、[`logs/a11y.txt`](logs/a11y.txt)。
- 说明：Worker 在 API 冒烟末尾被主动停止（防止 issue dispatch/schedule run-now/AIGC cancel 触发 LLM），页面阶段仅需 web/Postgres/sandbox，仍正常读到真实数据；Console/Workspace SSE `/events` 流可建立（web log 200）。
- 窄屏说明：AppShell 仅对 Projects/Issues 做窄屏重排；其他 W2 页面 <1024px 显示“需要更宽的窗口”占位，计划 W3-02 覆盖（非 W2-F2 验收项）。

### 3.4 关键 API 抽查（80 项断言，真实栈）

临时脚本 `w2_api_smoke.py`（仅用于验证；证据已归档，临时文件清理）使用 `httpx` + 真实 owner Cookie/Origin，全部断言通过（80/80），无 FAIL：

| 分组 | 覆盖与结果 |
|---|---|
| Session/Provider | `/api/session` 200；system provider 只读，PATCH 403；POST provider 带 `api_key` 422 `invalid_api_key_ref`；secret-refs 不回值；创建/测试 mock media provider 201/200（需借 `SYSTEM_LLM_API_KEY` 作为 ref，见 W2-N1） |
| Agents/Skills | 4 个 agents；PATCH 只读字段/空 instructions 422；instructions revision+1 且持久化；catalog 5 条、installed 0（W2-S5）；未知 catalog 404；绑定未安装技能 422 |
| Issues | 创建 B/A/F、A blocked（依赖 B、无 ticket）、改标题、只读 key 422、重复依赖 409、自依赖/成环 422、blocked dispatch 409、未分配 dispatch 422、board 3 条 + DAG 层/边、5 路并发创建编号唯一；暂停 policy 下解依赖后 A unblocked，再恢复；dispatch（worker 停止）202 + Idempotency-Key 重放同 event、inbox source=manual 不重复 |
| Assets | SVG 415、HTML 伪装 text/plain 415、JS 415、26MB 413；合法 PNG 202→ready（8×6）、content 200+ETag+image/png、Range 206、thumbnail 200；`../../evil.txt` 归一化为 `evil.txt` 且存储安全；未引用文本资产 DELETE 后 404；AIGC mock 202→ready（`meta.is_mock=true`/provider=mock）；`mock_fail`→failed；worker 停止后生成的 AIGC 可 cancel→asset failed/job cancelled |
| Canvas | 初始 GET；viewport 保存 revision+1；陈旧 revision 409；zoom 9 422；asset 自动节点出现；建组→移入→删组仅解组（`ungrouped_node_ids`）；`signal` 422；删节点后资产仍 200；重新放置 201；陈旧 base_revision 409 |
| Connectors/Grants | 3 toolkits（available/is_mock）；gmail OAuth 202（mock authorize URL）→ pending 进入 needs-you→approve callback 200 connected/is_mock→verify ok；slack deny→`oauth_denied`、state 重放 400；slack/calendar approve；PUT Nova 4 条 grants（gmail read、slack read+write approval、calendar read、media generate_image approval）revision++；通配工具 422；provider 被 grant 引用 DELETE 409；删除 calendar 账号→affected Nova + grant 级联移除 |
| Eval | 项目级 summary 初始 5 suites、5 gates 全 `unknown`（run_id null，不伪造 pass）；planned suite 409；unknown suite 422；mock triage API run 202→succeeded mock/n=20/limitations；report markdown 200（含 Sample size/Limitations）；summary 后 triage pass、其余仍 unknown；优化 feedback card 201、未知 card 404、列表可见 |
| Console | policy invalid source 422；memory notes PUT/GET 持久化、非法文件 404；outbox ui sent/placeholder false、email pending/placeholder true；look-around 201 只读 card，issues/schedules 计数前后不变 |
| Webhook | 创建返回 secret 一次、列表不含 secret；缺 timestamp/stale timestamp/bad signature 401；wrong content-type 415；>64KB 413；disabled 403；policy paused 下合法投递 202（inbox payload `untrusted:true`）→worker `ignored`（无 LLM）；同 Idempotency-Key 200 duplicate；rotate 后旧 secret 401、新 secret 202 + ignored；**无 Origin 的管理 PATCH/rotate 均 200（W2-S2）** |
| 跨 owner / CSRF | 第二 owner bootstrap 后访问 A 的 project/issue/asset/schedule/connector/eval run 全 404，POST A project issue 404；普通 owner 写无 Origin/恶意 Origin 403；`/api/webhooks/` 管理写例外（W2-S2） |

- 汇总：[`logs/api-smoke.txt`](logs/api-smoke.txt)；结构化结果含 findings（临时脚本产物未入库，关键内容已写入本文件与 `gate-w2.md`）。
- 无模型/工具调用：`llm_calls=0`、`tool_calls=0`。
- Worker 控制：资产处理/API eval 运行时 worker 启动；随后 SIGTERM 停 worker 做 issue dispatch、schedule run-now、AIGC cancel，避免真实 LLM 调用；webhook 在 policy `paused=true` 下投递，确保 worker 只记录 `ignored`。

### 3.5 Skill 目录真实可达性探针

```text
# raw.githubusercontent.com/anthropics/skills/main/skills/<path>/SKILL.md
atomsdb-client -> HTTP 404
react-vite-starter -> HTTP 404
frontend-design -> HTTP 200
research-digest -> HTTP 404
sql-analytics -> HTTP 404
# POST /api/skills/catalog/sk_community_frontend_design/install
HTTP 502 {"error":{"code":"skill_fetch_failed","message":"Could not fetch skill from GitHub; check the repository link or retry"}}
```

- 4/5 种子路径在上游 404（W2-S5）；本机 `frontend-design` 路径存在，但 Python `urllib` 对 `api.github.com` 命中未认证限流 403，故真实安装返回 502（环境限制）。完整记录：[`logs/skill-catalog-probe.txt`](logs/skill-catalog-probe.txt)。

## 4. 数据库状态（清理前快照）

来源：[`logs/db-state.txt`](logs/db-state.txt)（`psql` 只读查询，最终 W2 页面/API 运行数据库）。

| 指标 | 值 |
|---|---|
| owners / projects | 3 / 2（A 的默认项目 + API 冒烟创建的 owner B 默认项目；Eval CLI 固定 owner 无项目） |
| issues | 9（SA-1..SA-9；SA-2 指派 Nova；SA-9 blocked） |
| schedules | 1（`每天 08:30 上线巡检` / `30 8 * * *` / `Asia/Shanghai` / enabled / next_run 非空） |
| connector_accounts | 4（gmail connected mock、slack connected mock、slack error mock、google_calendar pending mock） |
| agent_tool_grants | 3（Nova：gmail read、slack read+write approval、media generate_image approval） |
| assets / asset_jobs | 4（upload image ready；aigc image ready mock；aigc image failed mock；cancel 后 failed mock） / 4（3 succeeded + 1 todo 未处理，worker 已停） |
| canvas_items | 2（2 个 asset 节点；**0 个 bot 节点 → W2-S4**） |
| eval_runs | 3（triage-20 CLI global succeeded n=20；judge-12 CLI global succeeded n=12；triage-20 project API succeeded n=20） |
| feedback | 1（card target，GATE-W2 冒烟） |
| webhooks | 1（GATE-W2 CI；secret 已轮换，管理无 Origin 探针再次轮换） |
| inbox_events | 4（webhook ignored ×2（paused）、manual received ×1、schedule received ×1） |
| tickets / llm_calls / tool_calls | 0 / 0 / 0 |
| alembic_version | `0002_idempotency_keys` |
| procrastinate jobs | asset_job succeeded ×4、todo ×1；run_eval succeeded ×1；process_inbox succeeded ×2、todo ×3；watchdog_tick_periodic succeeded ×1；dispatch_outbox_periodic succeeded ×1；**schedule_scan_periodic failed ×1（W2-S1）** |
| DATA_DIR 文件 | 2 个资产目录各自 `content.png` + `thumbnail.webp`（共 4 文件，二进制不入 DB） |

- 清理：`scripts/cleanup.sh --run-id gate-w2-verify` exit 0；随后 `lsof` 确认 **8123/8180/55433 均 free**、无 `uvicorn app.main:app` / `app.worker` / `lib/server.js` 进程、run dir 已移除；证据保留在 `docs/implementation/evidence/w2/`。清理日志：[`logs/cleanup.txt`](logs/cleanup.txt)。
- 依赖缓存：`builder_sandbox/.cache/npm-cache`（275 MB，验证时由 `npm run warm-cache` 创建）在验证结束后删除，以保持工作区无临时缓存；未改动仓库业务文件。

## 5. 截图与文件清单

| 目录 | 内容 |
|---|---|
| `publish-atomsdb/` | `01-home-bootstrap.png`、`02-preview-iframe.png`、`03-published-panel.png`、`04-published-app-empty.png`、`05-published-app-written.png`、`06-published-app-after-reload.png`、`07-unpublished-panel.png`、`08-published-app-404.png`；`result.json`；HTTP/DB/DOM 文本 dump（`http-app-host.txt`、`http-after-unpublish.txt`、`db-after-publish.txt`、`db-after-unpublish.txt`、`precondition-seed.txt`、`server-logs-tail.txt` 等） |
| `pages/` | 18 张 PNG：`01-projects`、`02-issues-board`、`03-issues-dag`、`04-issue-drawer`、`05-agents-nova`、`06-skills-market`、`07-skills-library`、`08-schedules`、`09-schedule-preview`、`10-connectors`、`11-console-needs-you`、`12-console-inbox`、`13-console-settings`、`14-eval-overview`、`15-eval-run-detail`、`16-workspace-canvas`、`17-projects-narrow`、`18-issues-narrow`；同名 `.txt` DOM 文本；`result.json`；`a11y.json` |
| `logs/` | `backend.txt`、`frontend.txt`、`sandbox.txt`、`alembic-clean.txt`、`eval-mock.txt`、`launch.txt`、`doctor.txt`、`drive-publish.txt`、`cleanup-prelaunch.txt`、`cleanup.txt`、`api-smoke.txt`、`pages.txt`、`a11y.txt`、`db-state.txt`、`worker-schedule-error.txt`、`skill-catalog-probe.txt`、`environment.txt` |
| 本文件 / 门禁 | `gate-w2-verification.md`（本文件）、`../gate-w2.md` |

## 6. 复现命令（清理后重跑）

```bash
cd /Users/alfredchaos/orca/workspaces/super-atoms/gate-w2-verify
uv sync --frozen && uv run ruff check . && uv run pytest -q
cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build && cd ..
cd builder_sandbox && npm ci --ignore-scripts --no-audit --no-fund && npm run warm-cache && npm test && cd ..
.agents/skills/verify-super-atoms/scripts/launch.sh --run-id gate-w2-replay \
  --web-port 8123 --sandbox-port 8180 --pg-port 55433 --pg-db super_atoms_verify
.agents/skills/verify-super-atoms/scripts/doctor.sh --run-id gate-w2-replay
# 迁移干净库：createdb alembic_clean；DATABASE_URL=.../alembic_clean uv run alembic upgrade head && uv run alembic check
# Eval：source run-dir/env.sh && uv run python -m app.eval --suites triage-20,judge-12 --mock
.agents/skills/verify-super-atoms/scripts/drive.sh --feature publish-atomsdb \
  --evidence-dir docs/implementation/evidence/w2/publish-atomsdb --run-id gate-w2-replay
# W2 页面/API 冒烟：使用本证据的操作步骤（真实 owner Cookie + Origin；worker 停止仅用于
# 无 LLM 的 dispatch/run-now/cancel；Webhook 合法投递在 policy paused=true 下执行）
.agents/skills/verify-super-atoms/scripts/cleanup.sh --run-id gate-w2-replay
```
