# W4-RETEST 线上真实 LLM 全链复测（issue #52，2026-12-28）

本目录记录对线上站点 `https://super-atoms.alfred-develop.online` 的修复后复测。背景：上一轮 W4-E2E（`docs/implementation/evidence/w4/e2e/`）在真实生成链路里发现了 3 个缺陷——D1（Pip 的 LLM 清单判断输出非法 JSON 就直接判整单失败）、D2（中途刷新后 `overview.run_steps` 步骤被覆盖、计数塌缩）、D3（终态后界面仍显示「运行中 / STOP」且有步骤卡在 working）。#50/#51 修复并部署到 Bangkok（生产 `main@4580a4c`）后，本目录按 #52 的验收清单复测 UI 回归、Milo 闲聊、真实生成全链（预览/发布/atomsdb 持久化）以及 D2/D3 是否不再复现。

**总结论：A/B/C 全部通过，D2 通过，D3 通过，预览/发布/atomsdb 持久化全部通过。** 真实生成一次成功：工单在 **276.6s** 进入终态，产出 V1 状态 **verified**、自检 **10/10**，Pip 的 LLM judge 第 1 次即返回合法结果（status=ok），没有用到降级分支；预览打开并渲染待办应用，发布成功，用全新无登录浏览器上下文打开线上页面可添加/勾选/删除待办，且刷新后数据保留。另有 4 条非阻塞观察（见「观察与风险」），未发现会阻断 #52 验收的问题。

术语先说明：Milo 是接需求的管家，Nova 负责写代码，Pip 负责构建/验收/部署（对应聊天里的活动卡与版本/验收报告卡）。`atomsdb` 是平台给生成应用提供的数据存储接口（应用通过 `/sdk.js` 调用 `/api/apps/<namespace>/state/...` 读写）。`run_steps` 是后端持久化的「正在/已经执行的步骤」快照，聊天里的活动卡和刷新后的进度都靠它。`D2` 指「生成中途刷新页面，步骤计数/轮次不塌缩、不消失」；`D3` 指「运行终态后卡片不再显示运行中/STOP，步骤不卡在 working」。

## 环境与证据口径

| 项目 | 值 |
|---|---|
| 线上站点 | `https://super-atoms.alfred-develop.online`（`GET /health/ready` 200，database/migrations/system_provider/asset_store 均 ok） |
| 生产部署 | `main@4580a4c`（本任务给定；证据分支 `w4-e2e-retest` 从当前 `origin/main` `e691c57` 创建，`e691c57` 是部署记录 4580a4c 的合并提交） |
| Provider | 系统已配置 Provider（`openai_like`，`deepseek-v4.1-flash`），只通过 UI 使用；未读写任何 Secret，未读取/修改 k8s Secret |
| 浏览器 | Playwright 1.63.0 + Chromium headless shell 1255（Chromium 159.0.8154.6），视口 1440×900，全新浏览器 context（匿名 owner 自动 bootstrap） |
| 测试时间（UTC） | A/B `09:17:24Z–09:17:41Z`；C 提交 `09:17:41.738Z`，终态 `09:22:10Z` 左右，D2 刷新 `09:19:04.353Z`；整体结束 `09:22:45Z` |
| 真实 LLM 调用 | 闲聊 `你好` 1 次（Milo）+ 一次真实生成（Nova→Pip）。按约束只跑了 1 次真实生成，未重试 |
| 测试对象 ID | project `57741be0-16ad-45c6-a6ca-1ab224e8b4f9`；C 会话 `5ce10c39-4ff2-45db-b332-be97e6d88759`；V1 version `84c69485-bcc1-4c9e-bd26-e404b759659c`；发布 slug `w4-retest-oky4` |
| 证据文件 | `checks.json`（机器可读断言）、`ui-timeline.json`（每 3.5s 轮询 UI/API 快照）、`d2-before-reload.json` / `d2-after-reload.json`（D2 刷新前后完整快照）、`final-state.json`（终态 UI/API 原始数据）、20 张截图 |

所有结论来自真实 HTTPS 站点的浏览器操作与同源只读 API 查询；没有 mock，没有直接调内部 setter，没有读取 Cookie/token/API key/连接串。

## 结果总览

| 部分 | 结果 | 关键事实 |
|---|---|---|
| A. 快速 UI 回归 | **通过**（8/8 检查） | 首页、侧栏五项+设置、三栏折叠/拖拽、项目树+新建会话、无「实时」徽标、四头像颜色精确匹配、输入区无顶线/排队/计数器 |
| B. Milo 闲聊 | **通过** | `你好` 6.1s 后收到 Milo 自然回复；无「当前策略没有匹配规则」文案，0 张决策卡 |
| C. 真实生成 | **通过** | 提交后 16.5s 出现活动卡；Nova 2 轮 21 步 + Pip 2 轮 20 步全部保留；276.6s 终态；V1 `verified`、自检 `10/10`、judge `ok`（1 次成功，无降级）；版本卡 + 验收报告卡齐全 |
| D2 中途刷新 | **通过** | 82.3s 刷新前后 `overview.run_steps` 均为 13 行（Nova 12 + Pip 1），步骤 key 0 丢失；UI 组计数 12/1 → 12/1 无塌缩；终态 41 步、4 个轮次全部可见 |
| D3 终态 UI | **通过** | 终态及再次刷新后：无运行中指示、无 STOP、无 working 活动卡/步骤、`run_steps` 活跃行 0；见 1 条非阻塞观察（Pip 卡片显示「执行失败」） |
| 预览/发布/atomsdb | **通过** | 预览 iframe 渲染待办应用；发布 `w4-retest-oky4` 成功；全新无登录 context 打开发布页 HTTP 200、`window.atomsdb` 存在；添加「买牛奶」→刷新保留→勾选完成→刷新保留→删除→刷新不复现 |

## A. 快速 UI 回归（通过）

全部在全新匿名 owner 会话中完成（`checks.json.sectionA`）：

| 检查 | 实测摘要 | 截图 |
|---|---|---|
| 首页加载 | `/api/session` 200，`authenticated=true`，`project_count=1`，h1「不与 Bug 鏖战，只与创意同行」 | `01-home.png` |
| 侧栏导航 + 设置入口 | 侧栏链接：首页/项目/定时/智能体/技能/新建项目/项目/设置；齿轮 `aria-label=设置` `href=/settings`，点击进入 `/settings`，设置分区 tabs = 控制台/评测/连接器 | `06-settings-console.png` |
| 三栏折叠/拖拽 | 左导航 232px、聊天区、右面板 540px 均可见；两个 `role=separator`（调整侧边栏宽度 232→248，调整工作区侧栏宽度 540→524，键盘可调）；右面板折叠后出现「展开侧栏」可恢复；左导航折叠为 64px 图标轨可恢复回 232px | `02-workspace-expanded.png` `04-right-collapsed.png` `05-left-collapsed.png` |
| 项目树/会话/新建会话 | 项目分组初始展开；有「新建会话」按钮（`aria-label=新建会话`）；点击后 URL 带 `?conversation=<uuid>`，计数「1 个对话」，导航出现会话节点「新会话」 | `03-project-expanded.png` |
| 右栏无「实时」徽标 | 全页精确叶子文本「实时」计数 0；无 `running-indicator`；工作区 tabs 为 概要/预览/画布/文件（本轮 `uiSnapshot` 未采集 tabs 字段，tabs 存在性由后续预览点击使用同一选择器证明确认） | `02-workspace-expanded.png` |
| 原型头像 | 概要 4 个裸 `svg[data-testid=bot-avatar]`：milo `#f8a01c`、nova `#1f7cf2`、pip `#1fbf68`、scout `#8b5cf6`，圆角 0px、背景透明、边框 0px，尺寸 30px；`/agents` 同四色，尺寸 44px | `09-overview-avatars.png` `10-agents-overview.png` |
| 输入区整洁 | placeholder「继续和 Milo 说…」，`maxLength=32000`，footer `border-top-width: 0px`，聊天区无「排队」/`0/20`/`32000`，无 queue-order / message-status 元素 | `08-composer.png` |

## B. Milo 闲聊（通过）

- 新建会话发送 `你好`，约 6.1s 后收到 Milo 回复：`你好！我是 Milo，Super Atoms 的项目管家。有想推进的事情、想新增或调整的任务，直接跟我说就行。` 消息状态 user:completed / bot:completed。
- 聊天区未出现「当前策略没有匹配规则」「准入决策」等文案，`[data-testid=card-decision]` 数量 0；`GET /api/projects/<pid>/decisions?limit=5` 返回 200（审计行在后台存在，但不在聊天里展示）。
- 截图：`07-hello-milo-reply.png`。

## C. 真实生成（通过）

Prompt（从首页 `#home-prompt` 提交）：`做一个极简的待办清单网页：可以添加、勾选完成和删除，刷新后保留，界面中文简洁。`

### 时间线（UTC，`ui-timeline.json` 每 3.5s 一轮）

| 时间/相对 | 事件 |
|---|---|
| `09:17:41.738Z` | 首页提交，跳转 `/projects/<pid>?conversation=<cid>` |
| +4.5s | 用户消息进入队列（queued），运行中指示与 STOP 出现 |
| +16.5s | 聊天出现活动卡（Nova 第 1 步） |
| +81.6s | Nova 完成 12 步（第 1 轮），Pip 活动卡进入「正在工作 · 已处理 1 步」；截 `10-activity-running.png` |
| +82.3s | **D2**：中途 `page.reload()`；刷新前后活动卡均为 Nova 已完成 12 步 + Pip 正在工作 1 步 |
| +90s–+272s | Pip 第 1 轮判定失败（3 个失败步骤留在历史里），Nova 第 2 轮修复 9 步，Pip 第 2 轮 10 步全 done；期间活动卡实时增长 1→3→5→8→10（Pip 第 1 轮）、11→13→15→18→20（Pip 第 2 轮） |
| +276.6s（约 `09:22:10Z`） | 终态：版本卡 `preview` + 验收报告卡 `eval_report` 出现，用户消息 completed，运行中/STOP 消失；V1 `verified`、`eval_score=10/10`、judge `status=ok`（attempts=1） |

### 断言与实测

- **实时过程可见**：首个活动卡/占位符在提交后 16.5s 出现（≤30s）；`ui-timeline.json` 记录到 20 种不同的活动卡状态，Nova 步数 1→5→7→9→11→12→14→16→18→20→21，Pip 步数 1→3→5→8→10→11→13→15→18→20；期间 `running-indicator` 与 STOP 按钮出现过，终态消失。截图 `10-activity-running.png`（Nova 12 步已完成 + Pip 正在工作 1 步 + 运行中/STOP）。
- **eval_report / 版本卡**：聊天出现 `card-preview`（版本 V1，状态「已验证」，自检 10/10，按钮 预览/设为当前/发布/查看 eval_report）与 `card-eval_report`（「验收报告 · V1」，结论「通过」，硬规则 14 项含 `all_passed:true`、`atomsdb_ok:true`、`sdk_script_ok:true`、`build_passed:true`、`console_errors:0`、`failed_requests:0`、`page_errors:0`）。API `GET /api/versions/<vid>` 返回 `verdict=pass`、`judge.status=ok`、`attempts=1`、10 条清单检查、`eval_detail.limitations` 列出 3 条边界（页面验证只做 P0 加载/console/DOM 检查、LLM judge 基于文件摘要与构建/验证证据、assets 为空），版本状态 `verified`、`verified_at=2026-12-28T09:22:10.667591Z`。**未触发 D1 降级分支**，因此没有「degraded with limitation」状态（该分支由离线测试覆盖，本轮线上未走到）。
- **轮次与步骤总数**：`overview.run_steps` 终态 41 行——Nova 21（第 0 轮 12 + 第 1 轮 9），Pip 20（第 0 轮 10：7 done + 3 failed；第 1 轮 10 全 done）；与上一轮修复前实测「Nova 3 轮共 41 步」量级一致，且这次全部保留下来。`overview.run_steps` 活动行 0（无 working/pending）。
- 截图 `12-terminal-chat.png` 拍摄时聊天滚动在底部（可见 Nova 的长回复与输入区，无运行中/STOP；验收报告卡的「证据（13）」标题在顶部边缘）；两张卡片的完整文本与状态已记录在 `checks.json.sectionC.checks.evalReportAndVersionCards`、`final-state.json`（`ui.cards` 与 `cardsApi`）。

## D2. 中途刷新一致性（通过）

（`checks.json.d2`、`d2-before-reload.json`、`d2-after-reload.json`，截图 `11a-before-reload.png` / `11b-activity-after-reload.png`）

| 维度 | 刷新前（+82.3s） | 刷新后（+约4s） | 结论 |
|---|---|---|---|
| `overview.run_steps` 总数 | 13（Nova 12、Pip 1） | 13（Nova 12、Pip 1） | 不减少 |
| 步骤身份（ticket/assignment/agent_key/run_id/round_index/step_index）缺失 | — | 0 个缺失 key | 不覆盖 |
| UI 活动卡 | Nova 已完成 12 步；Pip 正在工作 1 步 | Nova 已完成 12 步；Pip 正在工作 1 步 | 计数不塌缩 |
| 终态全部轮次 | — | Nova 第 0 轮 12 步 / 第 1 轮 9 步；Pip 第 0 轮 10 步 / 第 1 轮 10 步 | 所有轮次均可见 |

上一轮 D2 的「Nova 8 步刷新后变 3 步」未复现。

## D3. 终态 UI（通过）

（`checks.json.d3`，截图 `12-terminal-chat.png` / `13-terminal-after-reload.png`）

- 终态（未刷新）：`running-indicator=false`、STOP 按钮不存在、无 working 活动卡、无可见 working 步骤、`run_steps` 活跃行 0。
- 再次刷新后：同上，运行指示/ STOP 均不存在，活动卡状态保持 Nova「已完成 · 21 步」、Pip「失败 · 20 步」，`run_steps` 活跃行 0。
- 非阻塞观察：终态成功（V1 verified）时 Pip 活动卡标题显示「Pip 执行失败 · 已处理 20 步」/失败徽标，原因是 `groupRunSteps` 只要组内存在失败步骤（第 0 轮的 3 个 failed，属于会被保留的历史轮次）就判 failed，即使最终轮次全部完成且版本已验证。这不违反 D3 的「不卡 working / 不显示运行中与 STOP」，但文案会误导用户；见「观察与风险」。

## 预览 / 发布 / atomsdb 持久化（通过）

（`checks.json.previewPublishAtomsdb`，截图 `14-preview-tab.png` `15-publish-panel.png` `16-published-app.png` `17-published-after-reload.png` `18-published-after-delete.png`）

| 步骤 | 实测 |
|---|---|
| 预览 | 切到「预览」tab，版本徽标「已验证」；预览 iframe 显示 `https://pv-e52bc181d641fa84.alfred-develop.online`，加载出应用标题「待办清单」、副标题「记下要做的事，一件一件来。」、输入框 + 添加按钮（1 个输入）。截图 14 抓拍时仍显示「加载中…」，到截图 15 时同一预览已加载为空态「还没有待办，先添加一条吧。」 |
| 发布 | 发布面板从「未发布」→ 选择 V1 → slug `w4-retest-oky4` → 点击「发布 V1」→ 状态「已发布」，链接 `https://w4-retest-oky4.alfred-develop.online`，提示「发布成功」，线上版本 V1、入口 `/` |
| 发布页加载 | 全新浏览器 context（无 owner Cookie）打开发布 URL：HTTP 200，`/sdk.js` 1 个脚本，`window.atomsdb=true`，渲染「待办清单」空态「还没有待办，先添加一条吧。 共 0 条 · 未完成 0 条」 |
| 添加 + 刷新持久化 | 输入「买牛奶」，点击「添加」；页面出现「买牛奶」。`page.reload()` 后页面仍显示「买牛奶」且「共 1 条 · 未完成 1 条」；观察到 atomsdb 请求 `/api/apps/w4-retest-oky4/state/todos`（GET/PUT） |
| 勾选完成 + 刷新 | 点击复选框后文本变为 `line-through`、`checkbox.checked=true`；刷新后仍为 `line-through`、checked=true（状态签名刷新前后完全一致） |
| 删除 + 刷新 | 点击待办右侧「×」后「买牛奶」消失；刷新后仍不存在 |

## 观察与风险（非阻塞，未改生产代码）

1. **Pip 活动卡终态文案误导**（D3 相邻）：成功验收后卡片仍显示「执行失败」。`frontend/src/lib/run-activity.ts::groupRunSteps` 以「组内任何一步 failed」决定 failed，而 D2 修复后第 0 轮失败步骤会保留展示（所有轮次可见），于是成功单也显示失败。建议以 ticket 终态或最后一轮结果决定组状态，同时保留历史步骤。
2. **运行中 Nova 组状态提前显示「已完成」**：`ui-timeline.json` 中 t=15.9s–81.6s 期间，运行指示与 STOP 都在、用户消息为 processing，但 Nova 活动卡标题已是「Nova 已完成 · 已处理 N 步」（Nova 的步骤落库时直接是 done，没有持续 working 的当前步骤）。步骤列表仍在实时增长；只影响状态文案。
3. **预览 iframe 初次数据加载较慢**：空态下预览 iframe 显示「加载中…」数秒（首次 atomsdb GET 返回 404 `state_not_found`，产生 1 条 console 404 与 HTTP 404 记录），随后（截图 15）进入空态；发布页无此延迟。属生成应用/SDK 空状态路径体验问题。
4. **环境噪声（非应用缺陷）**：Cloudflare 边缘注入的 `static.cloudflareinsights.com/beacon.min.js` 被站点 CSP `script-src 'self'` 拦截，产生 console error 与 requestfailed(`csp`)；页面切换/刷新时 `/api/projects/<id>/events` 的 SSE `net::ERR_ABORTED` 是 EventSource 主动关闭。主 context `pageErrors=0`，除上述初次 404 外无 ≥400 响应；发布 context 无 pageerror，仅同样 CSP/404 噪声。

## 截图清单（均 1440×900，真实线上截图）

| 文件 | 内容 |
|---|---|
| `01-home.png` | 首页（匿名 owner 自动 bootstrap） |
| `02-workspace-expanded.png` | 工作区三栏展开（侧栏/聊天/概要） |
| `03-project-expanded.png` | 新建会话后项目树展开，含会话节点与新建会话按钮 |
| `04-right-collapsed.png` | 右面板折叠，出现「展开侧栏」 |
| `05-left-collapsed.png` | 左导航折叠为 64px 图标轨 |
| `06-settings-console.png` | `/settings` 控制台 tab（控制台/评测/连接器） |
| `07-hello-milo-reply.png` | 发送 `你好` 后 Milo 回复，无决策卡与禁用文案 |
| `08-composer.png` | 干净输入区（无顶线/排队/计数器） |
| `09-overview-avatars.png` | 概要团队四头像（30px 原型色） |
| `10-agents-overview.png` | `/agents` 四头像（44px 原型色） |
| `10-activity-running.png` | 运行中：Nova 已完成 12 步 + Pip 正在工作 1 步 + 运行中/STOP |
| `11a-before-reload.png` | D2 刷新前活动卡状态 |
| `11b-activity-after-reload.png` | D2 刷新后活动卡状态（计数一致） |
| `12-terminal-chat.png` | 终态聊天（滚动到底部；右上角无运行中/STOP，顶部露出验收报告证据区） |
| `13-terminal-after-reload.png` | 终态再次刷新后的聊天 |
| `14-preview-tab.png` | 预览 tab + 发布面板（预览数据加载中） |
| `15-publish-panel.png` | 已发布状态、发布 URL 与已加载完成的预览空态 |
| `16-published-app.png` | 发布页（全新无登录 context）空态加载 |
| `17-published-after-reload.png` | 发布页添加「买牛奶」并刷新后持久化 |
| `18-published-after-delete.png` | 发布页删除「买牛奶」并刷新后不再出现 |

## 限制与说明

- 本轮只跑了 1 次真实生成；未触发 D1 的 degraded 分支（judge 首次就返回合法 10 条清单），因此「degraded 时的明确状态文案」只能引用离线测试，不是本轮线上实证。
- 匿名 owner 会话在浏览器关闭后不可恢复；截图 12 未把版本卡/验收报告卡滚入视口，卡片内容以 `final-state.json` 与 `checks.json` 的 DOM/API 文本为准，截图 15 同时展示了预览与发布面板。
- 证据驱动脚本为临时 Playwright 脚本（未提交，避免在仓库新增一次性脚本）；所有截图、原始 JSON 与断言结果已提交在本目录。
- 未修改任何生产代码；未 push、未合并、未开 PR；未读取或打印 Cookie/token/API key/k8s Secret。
