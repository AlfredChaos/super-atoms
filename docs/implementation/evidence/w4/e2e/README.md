# W4-E2E 线上真实 LLM 端到端 + 视觉回归 QA（2026-12-28）

本目录是对线上站点 `https://super-atoms.alfred-develop.online` 的独立 QA 验证记录，对应 GitHub issue #49 的三项任务：A 视觉/UI 回归、B Milo `你好`、C 真实 LLM 端到端生成（Milo → Ticket → Nova → builder-sandbox → Pip → Version/eval_report → 预览/发布/atomsdb）。所有验证都在真实 HTTPS 站点上、使用真实配置的 `openai_like` Provider（`deepseek-v4.1-flash`）完成；未读取/修改任何 Secret，未改业务代码。

**总结论：A 全部通过；B 通过；C 失败（阻塞）。** 真实生成链路在预算内跑完（提交到工单关闭 261.3s，远低于 1800s watchdog），W4 的 Nova 工具预算与自动修复都生效（3 轮构建，第 3 轮硬规则 6/6 全过，包括 `/sdk.js` + `window.atomsdb`），但最后一步 Pip LLM 清单判断输出非法 JSON（`checks: []`），被运行时判定失败，版本 V1 状态 `failed`（自检 6/7），工单 `failed`，因此没有 verified 版本、没有版本卡、无法预览/发布/验证 atomsdb，问题 3 的预览/发布部分未达成。另发现 2 个数据/UI 状态缺陷（D2、D3）。

## 环境与部署

| 项目 | 值 |
|---|---|
| 站点 | `https://super-atoms.alfred-develop.online`（`/health/ready` 200：database/migrations/system_provider/asset_store 均 ok） |
| 部署镜像 SHA | `502c14da0ccb303faa92c8829ad3118837d23995`（web / worker / builder-sandbox，2026-12-28T08:14Z 经 `kubectl -n super-atoms get deploy` 核对） |
| 文档基线 | `main@0d6a509`（evidence 提交前工作树 HEAD） |
| Provider | `adapter=openai_like`，`default_model=deepseek-v4.1-flash`（系统 Provider 已配置；未调用 DeepSeek 官方；未修改 Secrets） |
| Watchdog | `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`（web-config 实测值） |
| 浏览器 | Playwright 1.63.0 + Chromium headless shell 1255，视口 1440×900，全新 browser context；匿名 owner 由 `/` 自动 bootstrap |
| 证据时间（UTC） | A/B 主运行 `08:11:42–08:12:11`；A 复核 `08:12:52–08:13:09`；C 运行 `08:14:53–08:19:47` |
| 机器可读结果 | `checks.json`；脱敏原始诊断 `diagnostics.txt` |

## 结果总览

| 部分 | 结果 | 关键事实 |
|---|---|---|
| A. 视觉/UI 回归 | **通过**（18/18） | 0 console error / 0 pageerror / 0 HTTP 4xx-5xx / 0 真实请求失败；截图 01–11 |
| B. Milo `你好` | **通过**（5/5） | 4.0s 收到 Milo 回复；聊天无准入决策卡/文案；API+DB 均存在 `decisions` 审计行（ignore/observe/deepseek-v4.1-flash） |
| C. 真实 LLM 端到端 | **失败**（阻塞） | 工单 `failed`；V1 `failed` 6/7；Pip judge 输出非法；未到预览/发布/atomsdb |

## A. 视觉/UI 回归（通过）

在全新匿名 owner 会话中验证（`checks.json.sectionA`）：

- **导航**：左导航无 `工作区` 分组；主导航 `首页/项目/定时/智能体/技能`；齿轮链接 `href=/settings`；`/settings` 分区 tabs 精确为 `控制台/评测/连接器`（默认选中控制台）；旧路由 `/console` 重定向到 `/settings/console`。
- **折叠/布局**：左侧默认 232，经键盘 resize 到 248 后折叠为 64（`sa.layout.sidebarCollapsed=true`）→刷新仍 64→展开回 248、存储 `false`；右侧折叠（`data-right-pane=collapsed`、面板移除、出现展开按钮）→展开→最大化（`data-state=maximized`、聊天隐藏、按钮变「还原工作区」）→还原；左右拖拽手柄存在，键盘 ArrowRight/ArrowLeft 使 `aria-valuenow` 232→248、540→556。
- **项目分组**：展开/收起切换正常；点击导航「新建会话」生成对话（URL `?conversation=<uuid>`，计数 `1 个对话`，对话节点 `新会话` 出现且为当前项）。
- **概要/状态**：`Needs you` 在页面与概要区均不存在；没有绿色 `实时` 状态徽标（全页精确文本 `实时` 节点数 0；仅空会话说明文案含「实时执行进度」，非徽标）。
- **原型头像**：概要与 `/agents` 均渲染 4 个裸 `svg[data-testid=bot-avatar]`，`data-agent` 与 fill 精确匹配：milo `#f8a01c`、nova `#1f7cf2`、pip `#1fbf68`、scout `#8b5cf6`；`border-radius:0px`、背景透明、无边框（概要 30×30，/agents 44×44）。
- **输入区**：placeholder `继续和 Milo 说…`；`maxLength=32000`；footer `border-top-width=0px`；无 `排队`/`0/20`/`0/32000` 文案与 queue/status 元素。
- **决策卡隐藏**：`你好` 对话后聊天区与画布 tab 均无 `Milo 准入决策`/`准入决策` 文案、0 个 decision 卡。
- **错误**：console error 0、pageerror 0、HTTP ≥400 为 0。原始 `requestfailed` 仅 2 条 `GET /api/projects/<id>/events net::ERR_ABORTED`，为页面 reload / SPA 切走时主动关闭 SSE；在独立复核中空闲 4s 0 失败、SPA 切走 1 次 SSE abort、重连后无失败，计为 0 个真实失败请求。

**与部署后证据的差异说明**：本次复核确认 `settings` 分区 tabs 应限定在 `[aria-label=设置分区]`，因为控制台内部还有一组 `待你处理/Inbox/...` tabs；直接全页取 tab 会把内层也算进去（已在 `checks.json` 中按正确作用域记录）。

## B. Milo `你好`（通过）

- 项目 `db2a779d-a7ee-40ba-883f-9a79c64e8cd7`，会话 `b1f83f1c-c4a1-4352-a030-06a441fe1509`（新会话）。
- `08:11:52Z` 发送 `你好`；`08:11:55Z` 收到 Milo 回复（约 4.0s）：`你好！我是 Milo，Super Atoms 的项目管家。有什么项目上的事情需要我帮忙安排或跟进吗？`。
- 聊天区无准入/策略文案，0 个决策卡（截图 `09-hello-milo-reply.png`）。
- `GET /api/projects/<pid>/decisions?limit=20` → 200，count=1；DB `decisions` 行 `3f93120c-…`：`outcome=ignore`、`mode=observe`、`model=deepseek-v4.1-flash`、`2026-12-28 08:11:55.004733+00`；messages 为 user `你好` completed + bot milo completed；该投影无 ticket（闲聊不建工单）。

## C. 真实 LLM 端到端（失败，阻塞）

- Prompt：`做一个极简的待办清单网页：可以添加、勾选完成和删除，刷新后保留，界面中文简洁。`
- IDs：project `8aa26094-68b3-4c48-8fb1-1dc41bc944dc`；conversation `51ed8dd8-3f6c-46cc-9a87-025c588aad10`；ticket `f6a889e6-69ce-4d95-8c84-ca859ae3a7a5`；assignment `57452973-ff4a-49b3-bc9d-203dba87a2c2`（nova, attempt 1）；version `dbd22201-4251-42fd-9875-466a4320698f`（V1）。
- 提交时间 `08:14:56.530Z`（Home 提交，POST `/api/home/messages` 202，自动进入 `/projects/<pid>?conversation=<cid>`）。

### 时间线（UTC）

| 时间 | 事件 |
|---|---|
| 08:14:56.530 | Home 提交 prompt |
| 08:15:00.550 | Ticket 创建；08:15:00.652 process_inbox 完成 `processed:accept` |
| 08:15:01.174 | 活动卡首次可见（提交后 **4.64s**，Nova「已完成 · 已处理 1 步」折叠态；占位符在 DOM） |
| 08:15:50.255 | Build 1 创建（构建通过、页面验证失败：console_errors=1、failed_requests=2 即 `/sdk.js` 404、源码未调用 `window.atomsdb`） |
| 08:15:51.428 | 首个可见的人性化步骤（Pip「构建版本（第 1 轮）」，提交后 54.9s；截图 12） |
| 08:16:06.878 | 中途 reload；`overview.run_steps` 返回 9 行；重载后活动卡与进度仍可见（截图 13） |
| 08:17:19.610 | Build 2 创建失败（`npm run build` exit 2），Nova 继续第 2 轮修复 |
| 08:19:08.692 | Build 3 创建；08:19:15.583 verify 完成，**硬规则 `all_passed=true`**（含 atomsdb_ok/sdk_script_ok、page errors 0） |
| 08:19:17.819 | Pip judge LLM 调用失败：`expected PipVerdict, got invalid JSON string: checks: List should have at least 1 item after validation, not 0` |
| 08:19:17.850 | Ticket 关闭 `stage=failed, outcome=failed`；assignment `failed`（耗时 257.23s） |
| 08:19:45.452 | 最终 UI 轮询（提交后 289s）：仅 `eval_report` + `system_problem` 卡，无版本卡；界面仍显示运行中（D3） |

### 通过项

- **活动卡及时出现**：4.64s < 30s；`ActivityPlaceholder`/`ActivityCard` 正常渲染。
- **人性化步骤、无原始 JSON**：可见步骤均为中文标题（`构建版本（第 1 轮）`、`硬规则检查（第 1 轮）`、`验收未通过` 等），未检出 JSON 片段（`rawJsonLike=false`）；截图 12/13。
- **中途 reload 进度持久化**：`overview` HTTP 200，run_steps=9，needs_you=0；重载后活动卡与步骤仍渲染（截图 13）。**但计数错误**，见 D2。
- **自动修复链路工作**：Nova 共 3 轮（step 上限分别 9/13/19），把首轮 `/sdk.js`/atomsdb 缺失与次轮 `npm run build` 失败修复到第 3 轮硬规则全部通过；未触发 1800s watchdog。
- **eval_report 卡可渲染**：V1 验收报告卡显示 6 条硬规则全部「通过」+ judge 一项「待确认」，`eval_score 6/7`，结论「待确认」；下方出现 `system_problem`（版本验收未通过）卡；截图 14b/14c。

### 失败项与测量

- **工单/版本终态**：ticket `failed/failed`，assignment `failed`，V1 `status=failed`、`eval_score=6/7`、`verified_at=null`；用户消息 `failed`，error `eval_uncertain`：`Pip judge invalid：Pip 运行状态异常：error`。
- **未触达**：无 `version/preview` 卡（`[data-card-kind=preview]` 数量 0）；版本未 verified，无法打开预览、无法发布、无法验证线上 todo 页面与 atomsdb 刷新持久化。`previewOpened` / `publishAttempted` / `atomsdbPersistence` 均记 **not_reached**。
- **耗时**：提交→工单关闭 **261.3s（4m21s）**；assignment 时长 **257.23s**；轮询观测总时长 **289s（4m49s）**；watchdog 上限 1800s 未触发。
- **Nova 步数**：3 轮共执行 **41 步**（按每轮最大 step_index 求和：9 + 13 + 19；raw `run.step` 事件 80 条）。**durable 快照 `overview.run_steps` 仅 19 行（nova=13, pip=6）**，严重少计，见 D2。
- **LLM 调用**：项目共 19 次（18 ok / 1 failed）；唯一失败调用于 08:19:17.819Z，adapter `openai_like`、model `deepseek-v4.1-flash`、latency 2175ms、tokens 3015/91、run_id `ae1ce937-a3f7-408c-baa5-5698e4479c5d`，error 为 `expected PipVerdict, got invalid JSON string: checks: List should have at least 1 item after validation, not 0`。
- **构建**：3 次（1: passed 但 verify_failed；2: `build_failed` npm exit 2；3: passed 且 verify 硬规则全过）。

## 缺陷（需修复）

### D1（阻塞，阻断真实提交流水线）— Pip LLM judge 输出非法直接判失败

- **阶段**：第 3 轮构建与硬规则全部通过之后的 Pip LLM 清单判断（`parse_judge_result`）。
- **现象**：LLM 返回的 `PipVerdict` 校验失败（`checks` 为空数组），AgentRuntime 返回 `status=error`；`parse_judge_result` 仅接受 `status=completed`，抛出 `Pip 运行状态异常：error`，聚合为 `judge invalid` → verdict `uncertain` → `eval_uncertain` → 版本/工单失败。没有 judge 重试或格式修复。
- **复现**：在 Home 提交上述待办 prompt，等待约 4 分钟；第 3 轮硬规则 6/6 通过后仍失败。
- **证据**：`diagnostics.txt`（`llm_calls` 失败行、`versions.eval_detail`、`cards`）、截图 `14b-eval-report-card.png`（judge 项「待确认」）、`14c-final-chat.png`。
- **根因假设**：`deepseek-v4.1-flash` 在 91 个输出 token 下生成了 `checks: []` 或非法结构；运行时结构化输出校验报错后未重试/修复，且 judge invalid 对整单是致命失败。

### D2（严重，数据一致性）— `overview.run_steps` 丢失/错配 Nova 步骤

- **根因**：`app/api/projects.py::_run_steps_snapshot` 用 `(ticket_id, assignment_id, step_index)` 去重，不含 `agent_key`；Nova 与 Pip 共用同一个 assignment_id，且 Nova 每轮修复都把 `step_index` 从 1 重新开始，导致互相覆盖。
- **实测**：中途 reload 时（08:16:06.878Z）DB 中 Nova 有 9 个 distinct step（1–9）、Pip 有 6 个（1–6），但 `/api/projects/<pid>/overview?conversation_id=<cid>` 只返回 9 行（Pip 1–6 覆盖 Nova 1–6，只剩 Nova 7–9）。重载前实时 UI 显示 `Nova 已完成 · 已处理 8 步`（截图 12），重载后变成 `Nova 已完成 · 已处理 3 步` + `Pip 正在工作 · 已处理 6 步`（截图 13）。最终快照 nova=13 / pip=6，而实际 Nova 执行 41 步。
- **证据**：`diagnostics.txt`（reload 前 raw 计数、最终聚合）、截图 12 vs 13。

### D3（严重，UI 状态）— 失败结束后仍显示「运行中 / STOP」且 Pip 卡停在「正在工作」

- **现象**：08:19:17 工单已 `failed`，但 08:19:45 的页面仍显示聊天头 `● 运行中`、输入区 `STOP` 按钮，Pip 活动卡为 working（6 步）；刷新后仍会复现，因为 `overview.run_steps` 保留了第 3 轮 `step_index=4` 的 `working` 行，而失败记录为新的 `step_index=5`。
- **根因假设**：Pip 第 3 轮步骤 4「Pip 清单判断（第 3 轮）」状态停在 `working`，未更新为 failed；`ChatPane.runtimeRunning` 使用 `conversationSteps.some(isActiveStepStatus)`，`groupRunSteps` 也按存在 working 步骤判为 working，导致终态后持续运行 UI。
- **证据**：截图 `14b-eval-report-card.png`、`14c-final-chat.png`；`diagnostics.txt` `finalPoll.overview.lastSteps` 与 `finalPoll.activities`。

## 截图清单（均 1440×900，线上真实截图）

| 文件 | 内容 | 对应检查 |
|---|---|---|
| `01-home.png` | 首页（匿名 owner 自动 bootstrap，默认项目，无 `工作区` 导航） | A |
| `02-workspace-expanded.png` | 工作区展开：左导航 + 聊天 + 右侧概要（4 tabs、4 个原型头像） | A |
| `03-project-expanded.png` | 左侧项目分组展开，对话列表出现 `新会话` 与 `新建会话` 按钮 | A |
| `04-right-collapsed.png` | 右侧面板折叠，仅剩「展开侧栏」按钮 | A |
| `05-left-collapsed.png` | 左侧导航折叠为 64px 图标轨 | A |
| `06-settings-console.png` | 设置页 → 控制台 tab | A |
| `07-settings-eval.png` | 设置页 → 评测 tab | A |
| `08-settings-connectors.png` | 设置页 → 连接器 tab | A |
| `09-hello-milo-reply.png` | 新会话发送 `你好` 后的 Milo 回复，无决策卡 | B |
| `10-agents-overview.png` | `/agents` 智能体总览，4 个原型头像 | A |
| `11-canvas-no-decision.png` | 画布 tab，无准入决策卡/文案 | A |
| `12-activity-running.png` | 生成运行中：Milo 回复 + Pip 工作中（步骤 1）+ Nova 已完成（8 步） | C |
| `13-activity-after-reload.png` | 中途刷新后的活动卡（Nova 3 步 + Pip 6 步；D2 计数丢失） | C |
| `14b-eval-report-card.png` | 失败终态：验收报告卡（硬规则 6/6 通过、judge 待确认、6/7）+ 系统问题卡；页头仍显示「运行中」/STOP（D3） | C |
| `14c-final-chat.png` | 最终聊天终态（同上，用于 D3 状态佐证） | C |
| （无） | `preview open` / `published page`：版本未 verified，未触达，未伪造截图 | C |

## 限制与说明

- C 的真实生成只运行了 1 次（另 1 次真实 LLM 调用为 `你好`）；按任务约束未进行第二次生成重试。预览/发布/atomsdb 持久化因版本失败未验证，需修复 D1 后补验。
- 视觉/你好部分使用全新匿名 owner context；排查选择器早期有过失败尝试（未发送任何 LLM 消息），最终结果来自 `08:11:42–08:12:11Z` 的成功运行与 `08:12:52–08:13:09Z` 的只读复核；所有证据 owner 都是匿名测试 owner，未触碰既有用户数据。
- 所有 DB/日志检查均为 Bangkok 上只读 `psql` / `kubectl logs`；未打印或记录 Cookie、token、API key、连接串或 kubeconfig。
- `failedRequestsZero` 的判定口径：真实网络失败 0；SSE `/events` 的 `ERR_ABORTED` 是 reload/SPA 卸载时主动关闭，不计为失败（原始值已在 `checks.json` 与 `diagnostics.txt` 保留）。

## 后续修复（W4-FIX #50 / #51，未在线上复跑真实 LLM）

本证据记录的是修复前线上结果；以下三项缺陷已在本地代码修复并由离线测试覆盖，尚未在 Bangkok 站点用真实 LLM 复跑 C 路径：

- **D1 / #50（Pip judge 非法输出阻断交付）**：`_run_pip_judge` 增加最多 3 次有界重试与更严格的格式指令；运行时 `status=error` 时保留并尝试解析 `content` JSON；3 次仍非法时 judge 记录 `degraded`（不伪造检查项、保留限制说明），硬规则 `all_passed=true` 降级 `pass` 并可 verified（`eval_score` 只计硬规则），硬规则失败仍 `fail`。
- **D2 / #51（`overview.run_steps` 覆盖）**：步骤身份改为 `(ticket_id, assignment_id, agent_key, run_id, round_index, step_index)`；`EventPersister` 为每次运行分配唯一 `run_id`/`round_index` 并平移运行时映射的 `step_index`，Nova 多轮与 Pip 步骤不再互相覆盖，快照按首次出现顺序返回。
- **D3 / #51（孤儿 working 步骤与“运行中”UI）**：Pip judge 等 pipeline 步骤通过 `EventPersister.emit_step` 复用同一 `step_index` 完成 working→done/failed；overview 快照对终态 ticket/assignment 的未完成步骤按结果归一为 `done`/`failed`；SSE store 与 `ChatPane`/`groupRunSteps` 在 ticket 终态时不再将孤儿 working 步骤视为运行中，也不显示 STOP。
- 验证命令：`uv sync --frozen && uv run ruff check . && uv run pytest -q`；前端 `cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build`。真实 LLM 端到端（预览/发布/atomsdb 持久化）待部署后按 §C 复验。
