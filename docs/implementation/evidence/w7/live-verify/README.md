# W7 线上真实 LLM 复测 + 共享 owner 演示种子（#81）

**结论：`db80abd` 部署后线上主链与迭代链均通过（V2、V3 自检 10/10，预览免发布、发布、公网 atomsdb 写入/刷新保留均通过），共享 owner 已有一套完整可展示的种子项目；无 P0/P1，发现 5 个 P2，另有 1 项（自动命名）本轮无法独立复验。**

## 运行口径

| 项 | 值 |
|---|---|
| 线上地址 | `https://super-atoms.alfred-develop.online` |
| 线上 SHA | `db80abd371295c2233ad90d567fb7f9b82ac4c67`（部署记录 `docs/implementation/deploy-log.md §21`，Pod 新起于 `2026-12-28T18:16:44Z`；本轮运行开始于 `18:22:55Z`，确认在部署之后） |
| 匿名身份模式 | `DEMO_SHARED_OWNER=true`（`GET /api/session` 的 `features.demo_shared_owner === true`），所有访客共享同一 owner |
| 系统 Provider | `openai_like` / `deepseek-flash`（`/health/ready` 200，`default_model=deepseek-flash`） |
| 浏览器 | Playwright 1.63.0 + Chromium headless-shell 1255，视口 1440×900，`zh-CN`；每个阶段全新匿名 context（共享 owner 下等价于新访客） |
| 运行窗口 | `2026-12-28T18:22:55Z` – `18:35:10Z`，约 12.3 分钟（时间盒 90 分钟，远未用满） |
| LLM 交互次数 | **2 次生成链**（主链 V2、迭代 V3）+ **1 次 Milo 工具规划**（D）+ 自动命名 0 次（未触发，见 C1） |
| 关键耗时 | 提交→V2 已验证 **141s**（草稿 7.5s，验证约 2 分 13 秒）；V3 迭代发送→已验证 **52s**；Milo 工具规划 **13.3s** |
| 取证脚本 | 全部放在 `/tmp/w7lv/`，未进仓库（`observe.mjs`、`publish.mjs`、`app-test.mjs`、`iteration.mjs`、`publish-v3.mjs`、`cd-checks.mjs`、`dag.mjs`、`final-shots.mjs`、`tab-close.mjs`） |

**背景说明（给没看过前文的读者）**：`db80abd` 修了验收链路上的三个问题（sandbox 的 `/sdk.js` 桩、atomsdb 包装调用检测、Nova SDK 契约），本轮要回答三件事：修完后真实 LLM 生成能否跑通并发布、新 UI（会话标签/聊天导航/画布/文件/依赖图/共享身份徽标/Select）是否可用、共享 owner 下是否已有访客一打开就能看到的展示项目。

**已知起点（不属本轮缺陷）**：共享 owner 在 `16:45Z`（`db80abd` 部署前）已有默认项目「山野咖啡品牌官网」，含 5 条 Issue 和一个历史 **V1 失败版本**（`eval_score 6/10`，`verify_failed: page verification reported hard errors`，`16:58Z`）。本轮复用它作为 B/E 载体，因此新版本编号从 **V2** 起，V1 保持失败历史。

## 结论表（A–E）

| 阶段 | 结果 | 一句话结论 | 证据 |
|---|---|---|---|
| A 基础与共享身份 | **PASS** | `/api/session` 声明共享 owner；两份独立 cookie jar 的 `/api/home` 逐字节一致，c1 新建的项目 c2 立即可见；健康检查 200、模型 `deepseek-flash`；首页 bundle 已记录 | `steps.json` A1–A3、`01-home.png` |
| B 真实 LLM 主链 | **PASS** | 首页提交 → Milo 流式接待 → Nova 构建 → Pip 验收 → **V2 已验证 10/10**（141s）→ 预览免发布内嵌 → 发布 → 公网应用渲染 → 预约写入 atomsdb 并刷新保留；随后 **V3 迭代**成功（52s，按钮/主色变化生效）并更新发布 | `02*`、`03`、`04`、`05*`、`06`、`07`、`08*`、`09*` |
| C 新 UI 特性 | **PARTIAL** | 会话标签新建/关闭、聊天导航横杠、画布、VSCode 风格文件页、三页分离、依赖图（7 节点/3 边/2 层）、设置徽标、Select 均通过；**自动命名本轮未验证**（已有命名项目无法触发），且纯工具会话标题停在「新会话」 | `11`–`17`、`12a`、`12c`、`16a` |
| D Milo 系统工具 | **PARTIAL** | 1 次对话（13.3s）建出项目 `周末市集报名页`（P01）+ 4 条 Issue + 3 条依赖 + 1 条工作日 9:00 巡检 schedule，全部落库；但聊天流没有独立的工具步骤中文标签/工具卡，只有自然语言汇总 | `12-milo-tools.png`、`12b-tools-stream.png`、`steps.json` D |
| E 演示数据种子 | **PASS** | 复用「山野咖啡品牌官网」：277 字中文背景、4 标签、P1/进行中、7 条 Issue（4 种状态、3 条依赖）、1 条每日巡检、V3 已验证并已发布、2 个真实会话（Milo/Nova/Pip 记录）；另有 P01 辅助项目 | `16-demo-project.png`、`11-issues-dag.png`、`18-home-final.png`、`steps.json` E |

## A. 基础与共享身份

- `GET /api/session`（jar1 `18:23:05Z`）：200，`features.demo_shared_owner=true`、`demo_tools=false`、`system_provider_ok=true`、`default_project_id=31a5b150-…`。
- **口径说明**：线上 `/api/session` 并不返回 `session.owner.id`（schema 只暴露 `default_project_id / project_count / features / limits / system_provider_ok`），所以无法按任务描述直接比对 owner id；改用三条等价断言：
  1. jar2 走 `POST /api/session/bootstrap` → 200，`owner_created=false`，`default_project.id` 与 jar1 相同；
  2. jar1 与 jar2 的 `GET /api/home` JSON 完全一致（`diff` 无差异）；
  3. jar1 本轮通过 Milo 新建的项目「周末市集报名页」在 jar2 的 `GET /api/projects` 中立即可见。
- `/health/live` → 200 `{"status":"alive","service":"super-atoms"}`；`/health/ready` → 200，`database/migrations/system_provider/asset_store` 均 `ok`，`system_default.default_model=deepseek-flash`。
- 首页加载 JS/CSS：`/assets/index-B01D9Qj9.js`、`/assets/rolldown-runtime-BLXQ4ufn.js`、`/assets/HomePage-Dg0PaJ4A.js`、`/assets/paperclip-Bsn1X7Dq.js`、`/assets/index-BJv6rRmQ.css`（与部署记录 §21 一致）。

## B. 线上真实 LLM 主链

输入（首页 `#home-prompt` 提交）：`做一个「山野咖啡」品牌官网：首页大图、本周菜单、到店预约表单（姓名/手机/到店时间），数据用 atomsdb 持久化，中文界面，适配手机。`
落点：默认项目 `31a5b150-51ae-493c-bacb-c8b0ac86573e`（山野咖啡品牌官网）主会话 `b5c72f92-…`。

| 检查项 | 结果 | 实测（口径：单次运行、单匿名 context） | 截图 |
|---|---|---|---|
| Milo 流式回复 + Markdown | **PASS** | 首段文本约 4.3s 出现（22 字，带 `data-streaming=true`），最终 Milo 回复 548 字；观察窗内 `streaming-caret` 出现；对 7 条 bot 消息扫描原始 Markdown 标记（`**`/`__`/反引号/`#` 标题）全部为 0 | `02-milo-stream.png`（思考中）、`02b-milo-stream.png`（流式文本+光标） |
| 头像动效分阶段变化 | **PASS** | DOM `data-state` 采样：Nova `thinking→done`，Pip `thinking→working→blocked→done`（`blocked` 属历史 V1 失败消息，V2/V3 为 `done`）；Milo 在回复/工具调用期间截图显示「处理中 · 思考中」活跃态 | `02-milo-stream.png`、`03-activity.png`、`12b-tools-stream.png` |
| 决策/确认阶段 | 观察 | 未出现独立 `decision` 卡（`data-card-kind=decision` 全程为 0）；Milo 以自然语言给出「一处想跟你确认的细节」确认提示，流水线按 observe 模式继续（与 W7 旧结论一致） | `13-canvas.png`、`14-files.png` 左侧聊天原文 |
| 流水线终态 | **PASS** | 新版本 **V2** 于 `18:26:48Z` 变为 `verified`，`eval_score 10/10`；验收报告结论「通过」，13 项硬规则全 true（`page_errors/console_errors/failed_requests=0`、`atomsdb_ok=true`、`sdk_script_ok=true`） | `04-v1-verified.png`（版本卡+验收报告） |
| 预览免发布内嵌 | **PASS** | 切「预览」tab 即渲染 `iframe src=https://pv-e9672651b3779f2c.alfred-develop.online`；发布前/后 `GET /api/projects/{id}/publish` 的 `published_version_id` 均为 null；iframe 内真实渲染官网首屏 | `05-preview-inline.png` |
| 发布 | **PASS** | 预览页小「发布」→ 面板「发布到线上」→ 成功：slug `app-a6786179`，`https://app-a6786179.alfred-develop.online`，发布于 `18:27:20Z`（V2） | `05b-publish-panel.png`、`06-publish.png` |
| 公网页面 + atomsdb 持久化 | **PASS** | 公网页 200，标题「山野咖啡 · 山谷里的第三空间」，加载 `https://app-a6786179.alfred-develop.online/sdk.js`，`window.atomsdb` 为 fetch 版 SDK（get/set/remove/list/batch）；填表提交 `W7验收-60319` → 网络 `PUT /api/apps/app-a6786179/state/bookings%3Abk_my7m0s0o_r71pr` 200 → 刷新后「我的预约」仍显示该条；`GET /api/apps/app-a6786179/state?client_id=…&prefix=bookings%3A` 200 且 `total=1` | `07-app-domain.png`、`08a-booking-form-filled.png`、`08b-booking-submitted.png`、`08-atomsdb-persist.png` |
| V2 迭代（可选） | **PASS** | 同会话发送「把主色换成陶土橙，预约按钮改成『预约到店』，其他保持不变。」→ 52s 得 **V3 verified 10/10**（parent=V2）；diff：`src/App.tsx` 提交按钮 `提交预约→预约到店`、`src/styles.css` 陶土橙变量调整；预览 iframe 内按钮计算样式 `rgb(196,106,58)`/文字「预约到店」；点「更新线上（V3）」后公网应用同样生效 | `09-v2-verified.png`、`09c-preview-v3.png`、`09d-publish-update.png`、`09e-app-v3.png` |

**口径与边界**：以上为单浏览器单次链路，不能证明并发、移动真机排版或计费准确性；atomsdb 数据按设备 `client_id` 隔离（应用文案本身写明「预约记录保存在本设备」），新访客首次读取 `bookings:` 为空属预期。

## C. 新 UI 特性检查

| 检查项 | 结果 | 实测 | 截图 |
|---|---|---|---|
| 项目名/会话标题异步自动生成 | **UNVERIFIED（PARTIAL）** | 共享 owner 的项目名/描述/主会话标题在本次运行前已是真实名称，命名 worker 按设计跳过；尝试把项目名重置为「未命名项目」、会话标题重置为「新会话 1」以触发命名，脚本漏带 `Origin` 头被写接口 403 `invalid_origin` 拒绝，重置未发生。本轮无法独立复验自动命名。另发现纯工具会话（无草稿版本）标题保持「新会话」（P2-2） | `16-demo-project.png`（显示「关联会话 新会话 / 山野咖啡官网搭建」） |
| 会话标签栏（tabs/关闭/`+` 新建） | **PASS** | 初始 1 个 tab「山野咖啡官网搭建」；点 `+` 新建 → URL 切到 `conversation=9a768b10-…`，tabs 变 2 个并出现关闭按钮；关闭「新会话」后只剩原 tab，刷新后保持关闭（仅本地隐藏，服务端会话与消息保留） | `12-milo-tools.png`、`12c-tab-closed.png` |
| 聊天区右缘横杠 | **PASS** | `chat-rail` 28 个刻度；hover 首个刻度出现浮层提示（「你 做一个『山野咖啡』品牌官网…」）；点第 15 个刻度后滚动容器 `scrollTop 6270→3466` | `12a-chat-rail.png` |
| 画布页 | **PASS（含 P2-1）** | 非空占位：React Flow 渲染 12 节点/2 边（API snapshot 20 节点/0 组），含 Milo/Nova/Pip、版本预览、验收报告、系统问题等节点；标题版本标签显示旧的 `V2 / V1`（见 P2-1） | `13-canvas.png` |
| 文件页 VSCode 风格 | **PASS** | 右侧资源管理器文件树（`main`、`src/App.tsx`、`src/atomsdb.ts`、`src/main.tsx`、`src/styles.css`、`vite-env.d.ts`、`index.html`、`package.json` 等 11 个文件）+ 中间编辑区（CodeMirror `index.html` 23 行、带行号/语法高亮）+ 底部状态栏（HTML/行数/UTF-8/LF）；顶部有 代码/Diff、构建通过/自检 10/10、通过 徽标 | `14-files.png` |
| 三页分离 + Issues 依赖图 | **PASS** | `/projects`、`/projects/:id`、`/projects/:id/issues` 三个独立路由与页面；项目详情显示 277 字背景、4 标签、V3 已验证、2/7 完成、关联会话；Issues 页默认「看板」（7 个），切「依赖图」渲染 **7 节点 / 3 边（SA-5←SA-2/SA-3/SA-4）/ 2 层（L1·6 项可并发、L2·1 项）**，无 console/HTTP 错误 | `16a-projects.png`、`16-demo-project.png`、`11-issues-dag.png` |
| 设置页共享身份徽标 | **PASS** | `/settings` 存在且仅 1 个 `[data-testid=demo-shared-owner-badge]`，文本「演示模式 · 共享身份」 | `15-settings-badge.png` |
| 全局 Select | **PASS** | 项目创建表单下拉：触发框 465×32，箭头中心 Y 与触发框中线均为 262.5（偏差 0px）；展开列表 `top=282.5`、触发框 `bottom=278.5`（间距 4px），与页面输入框重叠数 0 | `17-select.png` |

## D. Milo 系统工具

发送（新建会话 `9a768b10-…`）：`帮我新建一个项目『周末市集报名页』，拆成 4 个 issues，并按依赖串起来；再给这个项目定一个工作日上午 9 点的每日巡检定时任务。`

| 验证点 | 结果 | 实测 |
|---|---|---|
| 新项目 | 通过 | `f26057b2-6e5e-4ade-b914-e09a96b9e9e2`，key `P01`，名称「周末市集报名页」，描述 62 字，状态 `in_progress`，优先级 `P1` |
| 4 条 Issue + 依赖边 | 通过 | `P01-1` 页面骨架与首屏视觉实现（无依赖）；`P01-2` 报名表单与前端校验（←P01-1）；`P01-3` 报名记录持久化与报名列表（←P01-2）；`P01-4` 响应式适配与上线前自检（←P01-1/2/3）；共 3 条依赖边 |
| 1 条 schedule | 通过 | 「工作日上午 9 点每日巡检」，`cron=0 9 * * 1-5`，`timezone=Asia/Shanghai`，`enabled=true`，`next_run_at=2026-12-29T01:00:00Z` |
| 回复能看出调用工具 | **PARTIAL** | 13.3s 回复自然语言列出项目描述、4 条 Issue 与依赖关系、定时任务启用与 cron/时区，并即时刷新项目列表；但 DOM 无 `tool_result` 卡、无运行步骤/工具步骤中文标签（见 P2-3） |

## E. 演示数据种子（共享 owner 下）

所有数据经线上正常流程产生：B 步生成/发布、D 步 Milo 工具、其余用线上 API 补全（`PATCH /api/projects/{id}`、`PATCH /api/issues/{id}`、`POST /api/projects/{id}/schedules`、`POST /api/cards/{id}/actions`），**未直接改数据库**。

| 项 | 值 |
|---|---|
| 主展示项目 | `31a5b150-51ae-493c-bacb-c8b0ac86573e` · **山野咖啡品牌官网**（key `SA`，默认项目，`in_progress`，`P1`） |
| 项目背景 | 277 字中文描述（品牌、首屏、本周菜单、预约表单+atomsdb、门店信息、视觉与适配目标）；`16-demo-project.png` 可见 |
| 标签 | `演示项目` / `品牌官网` / `atomsdb` / `响应式` |
| Issues | **7 条**（`SA-1` 进行中；`SA-2`、`SA-3` 已完成；`SA-4`、`SA-6`、`SA-7` 待验收；`SA-5` 待办；进度 2/7），其中 `SA-5` 依赖 `SA-2/SA-3/SA-4`（3 条依赖边，依赖图 2 层） |
| 定时任务 | `每日预约巡检`，`cron 0 9 * * *`，`Asia/Shanghai`，启用，下次运行 `2026-12-29T01:00Z`（id `3301adb2-…`） |
| 应用版本 | V1 failed（历史，部署前）/ **V2 verified 10/10** / **V3 verified 10/10（当前 head）**；已发布 **V3** |
| 发布域名 | **https://app-a6786179.alfred-develop.online**（slug `app-a6786179`，公网页 200 且正常渲染；应用内含 5 字段预约表单并写入 atomsdb） |
| 关联会话 | `b5c72f92-…`「山野咖啡官网搭建」（真实 user/Milo/Nova 消息、活动步骤、V2/V3 版本卡与验收报告）；`9a768b10-…`「新会话」（D 步工具规划对话） |
| 画布 | 20 节点 / 0 组（Milo、Nova、Pip、版本、验收报告、预览等） |
| 辅助项目 | `f26057b2-…` · **周末市集报名页**（key `P01`，4 Issue / 3 依赖 / 1 条工作日巡检）——D 步产物 |
| 清理动作 | 通过卡片「忽略」等价接口 dismiss 历史 V1 失败遗留的 pending `system_problem` 卡（`2b15e85d-…`，state=dismissed），避免展示页出现待处理弹窗 |
| 当前线上首页 | 2 个项目（山野咖啡品牌官网 默认 / 周末市集报名页），`18-home-final.png` |

## 缺陷清单

### P0（阻塞）— 无

### P1 — 无

### P2

#### P2-1 画布页标题版本标签取到最旧版本（head=V3 时显示 `V2 / V1`）

- **复现步骤**：项目存在 ≥3 个版本（如 V1 failed、V2 verified、V3 verified）→ 打开工作台 → 点「画布」tab → 标题显示「山野咖啡品牌官网 · V2 / V1」（当前 head 为 V3）。
- **期望**：显示最新两个版本（`V3 / V2`）或当前版本/基线版本。
- **实际**：显示 V2 / V1。
- **证据**：`13-canvas.png`；`GET /api/projects/{id}/versions` 返回顺序为 `V3, V2, V1`。
- **根因线索**：`frontend/src/components/workspace/CanvasTab.tsx:175-177` 对 `versions.map(...).slice(-2)` 取列表末尾两个，而接口按新→旧排序，`slice(-2)` 取到最旧两个。

#### P2-2 纯工具会话（无草稿版本）标题长期保留「新会话」

- **复现步骤**：工作台点 `+` 新建会话 → 让 Milo 用系统工具建项目/Issue/定时任务（不触发生成）→ `GET /api/projects/{id}/conversations` 该会话 `title` 仍为 `新会话`；项目详情「关联会话」显示「新会话」；聊天标签页仅以首句消息截断兜底（「帮我新建一个项目…」）。
- **期望**：会话标题自动生成（≤20 字）或至少有稳定的非占位标题。
- **实际**：占位标题保留。
- **证据**：`16-demo-project.png`、`12-milo-tools.png`；会话 API `title="新会话"`。
- **根因线索**：`app/worker/attempt.py:868` 仅在 `draft_created` 时 `_enqueue_auto_name`，纯工具规划不会创建草稿版本。

#### P2-3 Milo 工具调用无独立中文步骤标签/工具卡

- **复现步骤**：新建会话发送 D 步指令 → 聊天流只有 Milo 最终自然语言回复；DOM 无 `[data-testid=tool-result-meta]`、无 activity 卡，消息 API 只有 user + bot 两条文本消息。
- **期望**：按验收要求展示工具步骤中文标签（如「创建项目」「创建 Issue」「添加依赖」「创建定时任务」）或工具结果卡。
- **证据**：`12-milo-tools.png`；`steps.json` D 中 `tool_step_labels_in_chat`。

#### P2-4 Milo 确认字段不一致但流程未等待确认，最终表单仍为 5 项

- **复现步骤**：提交仅要求「姓名/手机/到店时间」的预约官网需求 → Milo 回复「一处想跟你确认的细节…表单字段是姓名、手机、到店时间三项，但任务卡里现在写的是姓名、电话、日期、时段、人数五项。要不要我把它收窄成三项？」但流水线未等待回答继续构建；V2/V3 页面实际为 姓名/手机号/到店时间/到店人数/想喝的豆子或需求 五个字段。
- **期望**：等待用户确认，或按需求收窄为三项（或至少标注人数/备注为可选补充）。
- **证据**：`13-canvas.png`、`14-files.png`（左侧聊天原文）；`08a-booking-form-filled.png`；`09e-app-v3.png`（公网页同为 5 字段）。

#### P2-5 CSP 拦截 Cloudflare Insights beacon（延续旧发现）

- **复现步骤**：加载任意页面（首页/工作台/公网应用）→ console error：`Loading the script 'https://static.cloudflareinsights.com/beacon.min.js/…' violates the following Content Security Policy directive: "script-src 'self'"`；`requestfailed` 记录 `err=csp`。
- **期望**：控制台无报错（放行或移除该注入脚本）。
- **影响**：每次加载 2 条 console error，非本轮引入，不影响功能与验收链接。

## 未验证项与边界

- **自动命名（C1）**：未能独立复验，原因见 C1 表；建议后续在「新建空项目 + 首个草稿版本」上单独验证项目和会话标题生成，并在纯工具会话上定义标题策略（P2-2）。
- **决策卡**：本轮未出现独立 decision 卡，仅有 Milo 自然语言确认提示；若产品期望等待确认卡，需另行定义（本轮按现有 observe 行为记录，不判缺陷）。
- **不覆盖**：移动真机排版、并发/队列限流、长期 token 预算、跨浏览器兼容；本报告只对 1440×900 headless Chromium 单次流程负责。
- **历史数据**：共享 owner 的 V1 failed 版本、历史 Milo 对话与 issue SA-1..SA-5 来自 `16:45–17:11Z`（部署前）的上一轮运行，保留作为版本历史，不是本轮产生。

## 证据文件

- 机器可读步骤与 API 摘要：`steps.json`（不含 cookie/密钥/token）。
- 截图：`01-home.png`、`02-milo-stream.png`、`02b-milo-stream.png`、`03-activity.png`、`04-v1-verified.png`、`05-preview-inline.png`、`05b-publish-panel.png`、`06-publish.png`、`07-app-domain.png`、`08a-booking-form-filled.png`、`08b-booking-submitted.png`、`08-atomsdb-persist.png`、`09-v2-verified.png`、`09a-iteration-stream.png`、`09b-iteration-running.png`、`09c-preview-v3.png`、`09d-publish-update.png`、`09e-app-v3.png`、`11-issues-dag.png`、`12-milo-tools.png`、`12a-chat-rail.png`、`12b-tools-stream.png`、`12c-tab-closed.png`、`13-canvas.png`、`14-files.png`、`15-settings-badge.png`、`16-demo-project.png`、`16a-projects.png`、`17-select.png`、`18-home-final.png`（每张 ≤400KB，原始大文件留在 `/tmp/w7lv` 未入库）。
- 未生成 `10-auto-naming.png`：自动命名未完成独立验证，不造图；命名相关现状见 `16-demo-project.png`。
