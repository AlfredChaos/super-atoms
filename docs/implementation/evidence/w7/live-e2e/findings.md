# W7-LIVE (#73) 线上真实 E2E + 视觉回归 + 问题清单（2026-12-28/29）

**结论：主链端到端通过（生成 → V1 已验证 10/10 → 预览 tab iframe → 发布 → atomsdb 写入/刷新保留），不阻塞演示。** 无 P0；3 个 P1（自动命名未生效、流式回复/结果卡滚动可见性、Nova 内部长文进入聊天流）+ 若干 P2。

## 环境与方法

| 项 | 值 |
|---|---|
| 线上站点 | `https://super-atoms.alfred-develop.online/`（部署 `main@114343f`；`GET /health/ready` 200，`system_default.adapter=openai_like`、`default_model=deepseek-flash`） |
| 浏览器 | Playwright 1.63.0 + Chromium headless shell 1255，视口 1440×900，locale zh-CN；每个脚本全新匿名 owner 上下文（cookie 全新） |
| 证据基线（本分支） | `main@61613ce`；仅新增 `scripts/e2e/*` 与 `docs/implementation/evidence/w7/*`，未改业务代码 |
| 运行的脚本 | `scripts/e2e/live-visual-ui.mjs`（视觉+UI 交互，0 LLM）、`live-chat-tools.mjs`（B 闲聊 3 条 + C 工具 1 轮）、`live-main-chain.mjs`（A 主链，执行 2 次：run1 归档在 `main-run1/`，run2 为正式证据；两次都真实跑完生成）、`live-seeded-issues.mjs`（API 造 3 Issue+依赖，验证看板/DAG 渲染，0 LLM） |
| 机器可读结果 | `ui-visual-checks.json`、`chat-tools-checks.json`、`main-chain-checks.json`（run1 在 `main-run1/main-chain-checks.json`）、`seeded-issues-checks.json` |
| 运行时间（UTC） | 视觉/UI 16:09–16:12；闲聊+工具 15:55–15:56；主链 run1 15:57–15:59（93.6s 终态）、run2 16:02–16:08（118.5s 终态，总耗时含命名等待/发布 335s）；Issue 看板/DAG 16:08–16:09 |
| 视觉对比 | `docs/implementation/evidence/w7/visual/README.md`（8 张并排对比图 + V1–V10） |

## 一、主链 A（真实 LLM，run2：project `e04336d3-ee69-40f2-89be-f573b474c33f` / conversation `e3378d56-6ab0-454a-9260-13e8327845d7`）

Prompt：`做一个极简的待办清单网页应用，可以添加、勾选完成、删除，刷新后仍然保留`（从首页 `#home-prompt` 提交，自动进入 `/projects/<pid>/workspace?conversation=<cid>`）。

| 检查项 | 结果 | 实测与证据 |
|---|---|---|
| Milo 流式回复 | **通过** | 提交后 5.2s 首次出现（run1 2.4s）；文本长度 45 → 250 → 313 → 370 分片增长，`data-streaming=true`、`streaming-caret` 出现过；截图 `main-03-milo-streaming.png`、`main-03b-milo-streaming-mid.png` |
| Markdown 渲染 | **通过** | 渲染后文本无原始 `**`、`__`、`#`、`- `、`` ``` `` 标记（正则扫描 5 类全空）；段落/列表/代码块按 Markdown 渲染 |
| 不该出现的「准入决策」卡 | **通过** | 全程 DOM 未出现 `data-card-kind="decision"` 卡或「准入决策」文案（`decisionCardEverVisible=false`）；API `GET /decisions` 仅 1 条审计记录（outcome=`accept`、mode=`observe`、model=`deepseek-flash`），按设计隐藏 |
| Nova/Pip 活动卡（步骤/进度/终态） | **通过（缺耗时，见 P2-3）** | Nova 28 步（3 轮，含草稿创建/文件读写/构建）、Pip 25 步（3 轮：第 1、2 轮验收未通过 4/10 → 第 3 轮通过 10/10）；卡片头部 `Nova 已完成 · 已处理 28 步`、`Pip 已完成 · 已处理 25 步`，步骤状态 `done/failed/working`，进度条 `data-progress=complete`；截图 `main-04-activity-running.png`、`main-04b-activity-done.png` |
| 头像状态动效 | **通过** | 运行期采样到 `milo: working/thinking/done`、`nova: thinking/working/done`、`pip: thinking/working/blocked/done`（data-state 切换） |
| Pip 验收卡 | **通过** | `eval_report` 卡 1 张（`data-testid=card-eval_report`）：结论「通过」，硬规则 13 项（build_passed / page_errors 0 / console_errors 0 / failed_requests 0 / atomsdb_ok / sdk_script_ok 等），4 条清单检查通过；截图 `main-05-card-eval_report.png` |
| 版本卡 verified | **通过** | `preview` 卡 1 张（`card-preview`）：`版本 V1`、`已验证`、`自检 10/10`、按钮 预览/设为当前/发布/查看 eval_report；API versions：`V1 verified 10/10`（`verified_at 16:04:45Z`），耗时 118.5s 到终态；截图 `main-05-card-preview.png`、`main-06-terminal.png` |
| 预览 tab 内嵌 iframe | **通过** | 切到工作台「预览」tab 后直接内嵌 `[data-testid=preview-iframe]`，src=`https://pv-2c284ca8bdee0d96.alfred-develop.online`（无需先发布、未新开页面 `pagesBefore=1/pagesAfter=1`）；iframe 内渲染「待办清单」应用（1 输入框/5 按钮，空态「还没有待办…已自动保存到本地」）；截图 `main-12-preview-tab.png` |
| 发布 → 公网链接 | **通过** | PreviewTab「发布到线上」点击「发布 V1」→ 已发布；公网链接 `https://app-738c9e3f.alfred-develop.online`（自动生成 slug `app-738c9e3f`，入口 `/`，线上版本 V1）；截图 `main-13-published-panel.png` |
| 公网页面 + atomsdb 持久化 | **通过** | 打开公网链接 HTTP 200；真实 `window.atomsdb`（fetch 版官方 SDK：get/set/remove/list/batch，非 localStorage 实现，`clientId=317a2302-…`）；网络实测 `PUT /api/apps/app-738c9e3f/state/todos%3Av1` 200 ×3、刷新后 `GET` 200；UI 写入「W7 持久化验证待办」→ 勾选完成 → 刷新后仍在（`added=true,toggled=true,persistedAfterReload=true`）；直接 `atomsdb.set` 探针 → 刷新后 `get`/`list` 读回一致；截图 `main-14-published-app.png`、`main-14b-published-todo-added.png`、`main-14c-published-todo-after-reload.png` |
| 项目名/会话标题异步自动生成 | **失败（P1-1）** | 生成完成 120s 后（以及发布后总计 334.6s）项目仍为 `未命名项目`、`description=""`；会话标题为 `主聊天`（不是自动生成；也不是「新会话 1」）；`titleGenerated=false, descriptionGenerated=false`。另：全新项目默认会话由 `ensure_main_conversation` 直接命名为 `主聊天`，命名 worker 的占位符判定只匹配 `新会话 N`/空，不会重命名 `主聊天` |
| 项目详情页自动长描述 | **失败（P1-1）** | `/projects/<pid>` 的「项目背景」为空态「还没有项目背景描述…」；meta 只显示版本/Issue/会话；证据 `main-11-project-detail.png` |
| 刷新后步骤计数/终态不缩水、无幽灵 STOP/运行中 | **通过** | 刷新前/后：活动卡头部均 `Nova 已处理 28 步 / Pip 已处理 25 步`（headerStepCountsShrank=false）、`overview.run_steps` 53 行不变（nova 28 / pip 25）、`V1 verified 10/10`、卡片种类不变、`runningIndicator=false`、`stopButton=false`、无「运行中 · 新消息会排队」；证据 `main-10-before-reload.png`、`main-10-after-reload.png`。说明：已完成活动卡刷新后默认折叠，DOM 可见步骤行 53 → 0（计数在头部仍在，非数据丢失） |

补充：run1（project `bc74c02f-b524-41b3-9700-2653328d68ed`）93.6s 到终态、V1 verified 10/10、nova 17 / pip 16 步，同样结论（`main-run1/`）。

## 二、闲聊 B（`live-chat-tools.mjs`，新 owner project `0e1a85a1-ab26-4446-bcb7-96826b491f63`）

| 输入 | 耗时/首字 | 流式 | Markdown 原始标记 | 回复（摘要） | 判定卡/兜底文案 |
|---|---|---|---|---|---|
| 你好 | 3.50s / 1.89s，长度 22→118→219 | 增量+caret | 无 | 「你好！我是 Milo，SA 这个项目的管家 👋 …给项目起个正式名字/拆 Issue…想从哪开始？」 | 无 / 无 |
| 今天天气怎么样 | 3.57s / 2.35s，22→72→172 | 增量+caret | 无 | 「我没有联网查天气的能力…可以看手机天气 App…」 | 无 / 无 |
| 给我讲个笑话 | 3.00s / 1.88s，22→126→154→269 | 增量+caret | 无 | 讲了两个程序员/DAG 笑话 | 无 / 无 |

- 三条均为自然回复，未出现「当前策略没有匹配规则」；聊天区无 decision 卡；`cards` 为空；会话 0 错误。
- 截图 `chat-01-hello.png`、`chat-02-weather.png`、`chat-03-joke.png`。
- 观察（P2-4）：带 markdown 列表的回复在 `innerText` 中表现为段落间多空行（视觉渲染正常，不显示原始列表符）。

## 三、Milo 系统能力 C（同一 owner，一句话让 Milo 调工具）

发送：`请调用工具完成两件事：1) 创建一个项目，名称为「咖啡店官网改版」…；2) 在该项目下创建 3 个 issues：设计首页视觉稿、实现菜单页面、上线检查，并让后两个 issue 依赖前一个。`

| 检查项 | 结果 | 证据 |
|---|---|---|
| Milo 调工具 | **通过** | 6.87s 回复「两件事都办好了 ✅ …」；线上状态确认：新项目 `咖啡店官网改版`（key `P01`，id `bdcde0f5-cd54-4e22-8283-fe4b7e7ab189`，描述 `为社区咖啡店改版的官网，突出菜单与到店信息`），3 个 Issue：P01-1 设计首页视觉稿（高）、P01-2 实现菜单页面（中，依赖 P01-1）、P01-3 上线检查（中，依赖 P01-1） |
| Issues 看板 | **通过** | `/projects/<新 id>` 看板 3 列（待办 3；P01-2/P01-3 显示「阻塞」标记）；截图 `tool-03-project-detail.png`、`tool-05-issues-board.png` |
| 依赖图 DAG | **通过** | 工具实验时 900ms 截图仍为懒加载占位「正在渲染依赖图…」（`tool-04-issues-dag.png`）；用 `live-seeded-issues.mjs` 复测：DAG 1.35s 渲染完成，3 节点/2 边/2 层（`L1 · 1 项`、`L2 · 2 项可并发`），零 console 错误；截图 `ui-seeded-project-dag.png`、`visual/09-project-dag-1440x900.png` |
| 工具卡（tool_result） | 观察 | 聊天中未渲染 `tool_result` 卡（`toolCardsInChat=[]`），Milo 用自然语言汇报；项目列表/详情即时刷新可见（`tool-02-projects-list.png`） |
| 项目描述/列表 | **通过** | 项目列表出现 `咖啡店官网改版`，详情「项目背景」显示简介，Issue 分布 0/3 |

## 四、UI 交互抽查 D（`live-visual-ui.mjs`，新 owner project `cb97d22c-…`，0 错误）

| 检查项 | 结果 | 实测 |
|---|---|---|
| 新建会话 / 切换 / 关闭标签 / 刷新 | **通过** | 初始 pending `主聊天` → 新建 `新会话 1`（URL `?conversation=<uuid>`）→ 再新建 `新会话 2` → 点选 `新会话 1`（`aria-selected` 切换、URL `conversation=` 同步）→ 关闭 `新会话 2`（仅本地隐藏，无 DELETE 请求，tab 移除）→ 刷新后仅剩 `新会话 1` 且保持选中；截图 `ui-new-conversation.png` |
| 右栏折叠/展开/最大化 | **通过** | 点 `[data-testid=workspace-collapse]` → 右栏移除、出现 `[data-testid=workspace-expand-right]`（32×32，图标同方形面板）；展开回 `data-state=open`；最大化 `data-state=maximized` → 还原 `open`；截图 `ui-right-collapsed.png`、`ui-right-maximized.png` |
| 右侧栏折叠图标（原型对齐） | **通过** | 折叠按钮 28×28、`background rgba(0,0,0,0)`、`border 0px`、`boxShadow none`，SVG 为 rect + 右侧填充面板（`PanelRightGlyph`），与原型顶栏方形面板图标一致 |
| 左侧栏折叠 | **通过** | 232px → 64px；`localStorage sa.layout.sidebarCollapsed=true`；刷新后仍 64px 并出现「展开侧边栏」；恢复 232px；截图 `ui-left-collapsed.png` |
| 全局 Select（下拉定位） | **通过** | 项目创建表单「优先级」：触发框 bottom 325.5 / left 365 / width 465 → 列表 top 329.5（间距 4px）、left 365（对齐）、`position: fixed; z-index: 1000`，与上方输入框重叠数 0；控制台 Inbox「来源筛选」：间距 4px、dx 0、10 个选项；截图 `ui-select-projects-form.png`、`ui-select-console-filter.png` |
| Settings / Console / Eval / Connectors / Agents / Skills / Schedules | **通过** | 7 条路由全部可打开（`/settings` 默认=控制台；`/settings/console`、`/settings/eval`、`/settings/connectors`、`/agents`、`/skills`、`/schedules`），各页 console error / pageerror / HTTP≥400 / requestfailed **均为 0**，无横向溢出 |
| 全局导航/页面无错误 | **通过** | 视觉+UI 全流程 0 console/page/http 错误；首页/项目/详情/工作台均无溢出；字体 Figtree 13px、侧栏 232px `#FAF6F1`、背景 `#FDFBF8` |

## 五、失败/异常汇总（E）

- 主链 run2：console error 2 条 — ① `static.cloudflareinsights.com/beacon.min.js` 被 CSP `script-src 'self'` 拦截（requestfailed `csp`）；② 预览 iframe 首次 `GET /api/apps/pv-…/state/todos%3Av1` 返回 404 产生的 `Failed to load resource: 404`。HTTP≥400：1 条（即该 404，首次无数据属键不存在）。**无 5xx、无白屏、无卡死、无超时**。
- 公网页面（app-738c9e3f）：首屏同样有一次 `GET .../state/todos%3Av1` 404（应用优雅空态）；console error 为同一 CF beacon CSP 拦截（2 条/2 次加载）。`pageerror=0`。
- 闲聊+工具 run：0 console / 0 page / 0 HTTP / 0 requestfailed。
- 视觉+UI run（10 条路由）：0 错误。
- Issue 看板/DAG run：0 错误。

---

## 六、问题清单

### P0（阻塞）— 无

### P1

#### P1-1 项目名/项目描述/会话标题的异步自动命名未生效

- **现象**：主链 V1 已验证并发布后，项目仍为 `未命名项目`、`description=""`、会话标题 `主聊天`。完成终态后轮询 120s（每 5s）无变化；发布后总耗时 334.6s 复查仍不变。项目详情「项目背景」显示空态文案，右栏「当前项目」显示 `暂无项目简介`。
- **复现步骤**：全新匿名 owner → 首页提交待办 prompt → 等待 V1 verified（约 2 分钟）→ `GET /api/projects/<pid>` 与 `/conversations` → 打开 `/projects/<pid>`。
- **期望**：项目名被自动改为需求相关的短名（≤30 字）、项目描述写入自动生成的一句话简介（原型/任务要求「不是未命名项目」「显示自动生成的长描述」）、会话标题生成非占位标题。若会话由首页流程创建，标题也应可被生成（或明确产品约定 `主聊天` 不参与命名）。
- **实际**：三项均保持占位/空值（`titleGenerated=false, descriptionGenerated=false`）。
- **证据**：`main-chain-checks.json` 的 `auto-generated-names`、`final-names`；`main-11-project-detail.png`；`main-06-terminal.png`；run1 同结论（`main-run1/main-chain-checks.json`）。
- **根因线索**：后端已有 `app/worker/naming.py`（`auto_name` 任务，触发点 `app/worker/attempt.py` 首次草稿版本 `_enqueue_auto_name`），live 上未产生改名/简介；`[未验证]` 推测命名任务未入队/执行失败/LLM 结构化输出校验失败（命名失败按设计静默保留占位名，只写 worker 日志）。另 `naming.py::is_default_conversation_title` 只匹配 `新会话 N`/空，不匹配 `主聊天`，所以即使命名成功也不会改首页创建的 `主聊天` 会话。**需查线上 worker 日志中 `auto_name`/`auto_name_failed` 定位。**

#### P1-2 聊天流式回复不跟随滚动：长回复尾部被截断，验收/版本卡落在首屏之外

- **现象**：Milo 流式回复变长时聊天区不滚动到最新内容，工具实验回复（约 310 字）在 `tool-01-chat-reply.png` 里只露出第一行「两件事都办好了 ✅」，其余内容在视口下方；主链终态时 `eval_report`/`preview` 两张卡在 DOM 中（`inChat=true`）但被挤到首屏之外，用户看到的是 Nova 长消息中段（`main-run1/main-05-card-eval_report.png`、`main-06-terminal.png`）。
- **复现步骤**：任意会话发送会产出 >半屏回复的请求（如工具指令）→ 等回复完成 → 不手动滚动，页面停留在回复开头/中段。
- **期望**：回复流式增长与卡片出现时保持贴底（或用户主动上滚时才停止自动跟随），完成后验收卡/版本卡在视口内。
- **实际**：仅在消息数量变化时滚动一次（消息刚创建时内容为空），后续内容增长不滚动。
- **证据**：`tool-01-chat-reply.png` + `chat-tools-checks.json`（finalText 约 310 字 vs 截图）；`main-run1/main-05-card-eval_report.png`、`main-run1/main-10-after-reload.png`；`main-06-terminal.png`。
- **根因线索**：`frontend/src/components/ChatPane.tsx:337-340` 的 `useEffect(() => endRef.current?.scrollIntoView({block:"end"}), [messages.length, timeline.length, conversationId])` 依赖数组不含流式内容/卡片内容变化；`main-05` 截图时 `timeline.length` 已变（卡片出现）但 Nova 长消息追加在后，`block:"end"` 把底部对齐到长消息末尾，卡片在上方不可见。

#### P1-3 Nova 内部工程总结以普通 bot 消息进入用户聊天流（约 920–1000 字）

- **现象**：交付完成/验收通过后，聊天时间线出现一条作者为 `Nova` 的 completed 消息（run2 Markdown 文本 924 字 / `innerText` 939 字，run1 981/996 字），内容是开发侧复盘：「已完成修复并保持项目可运行。核心问题在于上一版通过 `const db = window.atomsdb` 间接调用…修改内容（仅 `src/App.tsx`）…真实 atomsdb 读写（字面量直调）…未改动的文件：index.html…」。它排在 `eval_report`/`preview` 卡之后，把结果卡挤出视口（与 P1-2 叠加）。
- **复现步骤**：Home 提交需求 → 等 V1 校验通过 → 查看聊天最底部消息（`[data-message-role=bot]` 最后一条 header 为 Nova）。
- **期望**：用户聊天中只出现 Milo（对话）+ 活动卡（Nova/Pip 进度）+ 验收/版本卡；内部工程细节放在活动卡/文件/详情里，不直接刷给用户（与原型聊天结构一致）。
- **实际**：`finalLastBotStatus=completed`、`finalBotHeaderName=Nova`，内容为工程实现细节；活动卡步骤也显示 `完成工具 file_write`、`完成工具 file_read` 等原始工具名（步骤标题未人性化，原型为「修改预约按钮文案 / 重新构建并检查页面」）。
- **证据**：`main-chain-checks.json`（`finalMarkdownText`、`finalBotHeaderName`、activities）、`main-06-terminal.png`、`main-run1/main-05-card-eval_report.png`、`main-run1/main-10-after-reload.png`。
- **根因线索**：`app/domain/versions.py::_ensure_bot_reply` 以 `agent_key="nova"` 把 worker 的 `bot_reply_text` 写入会话消息（`BOT_REPLY_LIMIT` 截断）；活动卡步骤标题来自 `app/worker/attempt.py` 的 run.step title（`完成工具 <tool_name>`，未映射为人话动作）。

### P2

#### P2-1 工作台右栏「当前项目」负责人写死 `Alfred`

- **现象**：全新匿名 owner 会话里，右栏「当前项目」meta 行显示 `Alfred 刚刚更新`，同页左侧栏与项目详情均为 `匿名 Owner`。
- **复现**：任意匿名会话打开工作台看右栏概要。
- **期望**：显示与 owner 一致的名称。
- **实际**：写死 `Alfred`（`frontend/src/components/workspace/OverviewTab.tsx:394`）。
- **证据**：`visual/02-workbench-1440x900.png`、`visual/04-project-detail-1440x900.png`、`visual/compare-02-workbench-live-vs-proto.png`。

#### P2-2 右栏「最近动态」显示内部事件名与决策审计行

- **现象**：最近动态列表出现 `run.step`（连续多行）、`message.delta`、`bot.status`、`canvas.updated`、`Milo 决策卡片`、`Milo 决策: ignore` 等原始事件/审计文案，而非原型的人话摘要。
- **复现**：主链运行中/完成后看右栏「最近动态」。
- **期望**：像原型一样展示结果摘要（如「版本 1 通过自检 5/10」「Nova 更新了 App.tsx」），过滤纯内部事件。
- **证据**：`main-run1/main-05-card-eval_report.png`、`main-run1/main-10-after-reload.png`、`tool-01-chat-reply.png`；`visual/README.md` V1。

#### P2-3 活动卡缺耗时显示；进度条恒为不确定态

- **现象**：活动卡头部只有 `Nova 已完成 · 已处理 28 步`，每步只有 HH:MM 时间戳；运行中卡片进度条 `data-progress=indeterminate`，无耗时/百分比/预计时间。
- **复现**：主链运行中与完成后查看活动卡。
- **期望**：满足「Nova 活动卡（步骤、耗时、进度）」——至少显示已运行时长（或每步耗时），进度语义明确（原型：预计 28s + 百分比）。
- **证据**：`main-04-activity-running.png`、`main-04b-activity-done.png`、`main-06-terminal.png`；`visual/README.md` V8。

#### P2-4 项目详情「当前版本」显示英文枚举 `V1 · verified`

- **现象**：项目详情 meta 显示 `当前版本 V1 · verified`；工作台概要/版本卡显示 `V1 · 已验证`。
- **复现**：主链完成后打开 `/projects/<pid>`。
- **期望**：统一中文状态标签（可用 `V1 · 已验证 · 自检 10/10`）。
- **证据**：`main-11-project-detail.png`、`visual/compare-04-project-detail-live-vs-proto-issues-board.png`。

#### P2-5 视觉偏差（详见 `visual/README.md` V3/V5/V6/V9/V10）

- 项目详情/看板/依赖图相比原型信息密度低（缺标题下摘要与进度、缺 KEY/标签 meta 卡、卡片缺点数/标签/头像、Issues 标题缺完成统计、DAG 节点/图例不同）。
- 首页输入框 footer 缺 Milo 头像；多出「新建项目」文字按钮。
- 项目列表头部说明在 1440 宽折成两行（第二行仅「图。」）。
- 预览发布表单 slug placeholder 写死演示值 `shanye-coffee`。
- 桌面 1440×900 预览在 540px 右栏内缩放后字极小（约 4–5px），几乎不可读。

#### P2-6 公网应用首次加载产生 404 控制台报错；状态文案「已自动保存到本地」与实际持久化不符

- **现象**：发布后的新应用首次打开 `GET /api/apps/<slug>/state/todos%3Av1?client_id=…` 返回 404（键尚未写入），浏览器 console 打印 `Failed to load resource: 404`；页面正常显示空态。底部状态写「已自动保存到本地」，但实际通过 `window.atomsdb` 写入服务端（网络 PUT `/api/apps/<slug>/state/todos%3Av1` 200）。
- **复现**：发布新应用 → 首次打开公网链接。
- **期望**：缺失键读取返回 200 空结果（或 SDK 静默处理 404），避免每次新应用首屏 404 噪音；生成文案与现实一致（如「已自动保存」）。
- **证据**：`main-chain-checks.json` 的 `published-app.appErrors`、`preview-tab.iframe`、`errors`。

#### P2-7 环境级：Cloudflare Web Analytics beacon 被 CSP 拦截

- **现象**：主链 run2 主站页面 console 出现 2 条 `Loading the script 'https://static.cloudflareinsights.com/beacon.min.js/...' violates the following Content Security Policy directive: "script-src 'self'"`，对应 1 条 requestfailed（failure=`csp`）；非每次加载都出现（视觉/UI run 为 0），来自 Cloudflare 自动注入脚本而非应用代码。
- **建议**：在 CSP 中放行 `https://static.cloudflareinsights.com` 或关闭该域名的 CF Web Analytics 自动注入。
- **证据**：`main-chain-checks.json` 的 `errors`。

#### P2-8 观察项（非缺陷，需产品确认）

- **atomsdb 数据按浏览器 `client_id` 隔离**：同一浏览器上下文刷新后数据仍在（通过）；全新浏览器上下文（无 localStorage 的 clientId）打开同一公网链接看不到之前写入的待办（`freshContextSeesTodo=false`）。若产品预期「公网链接跨浏览器共享数据」，需要改 SDK 的 client 作用域；若按 client 隔离是设计，则正常。
- **关闭会话标签是本地隐藏**：`closeConversationTab` 仅写 localStorage（`sa.closedTabs.*`），不发 DELETE；刷新后保持隐藏，但项目详情/侧栏仍可见该会话（代码注释已说明无 `DELETE /api/conversations/{id}`）。符合当前接口约束。
- **已完成活动卡刷新后默认折叠**：可见步骤行 53 → 0，但头部计数（28/25 步）与 `overview.run_steps`（53 行）未缩水，终态正确。
- **Settings 与 `/settings/console` 内容相同**：设计如此（`/settings` 默认渲染控制台分区）。
- **预览/发布页桌面尺寸缩放**：见 P2-5 V10。

---

## 七、局限与未验证

- 未查线上数据库/worker 日志（约束禁止操作 k8s），P1-1 的「命名任务为何未生效」只有代码路径与现象，根因需看 worker 日志确认（搜索 `auto_name` / `auto_name_failed`）。
- 仅验证 Chromium（Playwright 1.63 headless shell 1255）1440×900；未覆盖移动端 390×844（W6 已有移动端证据，本次未复测）。
- LLM 生成存在随机性：主链真实跑了 2 次（run1 93.6s / 33 步 / 2 轮 Pip；run2 118.5s / 53 步 / 3 轮 Pip），两次均 verified 10/10；不同 prompt 或额度波动下耗时可能不同。未重复跑更多次以节省额度。
- 未测试 `设为当前`、`查看 eval_report` 展开、`下线/更新线上`、HITL 审批卡（本次主链未产生需审批动作）。
- 公网应用数据跨浏览器/跨 owner 共享性只做了 1 次 fresh-context 观察（见 P2-8），未做跨设备长期保留验证。

## 八、证据索引（`docs/implementation/evidence/w7/live-e2e/`）

| 文件 | 说明 |
|---|---|
| `main-01-home.png` … `main-14d-published-fresh-context.png` | 主链 run2 全流程截图（首页 → 流式 → 活动卡 → 卡片 → 终态 → 刷新前后 → 项目详情 → 预览 tab → 发布 → 公网应用/持久化） |
| `main-chain-checks.json` | run2 机器可读：终态、流式采样、活动步骤、卡片、命名、刷新对比、预览/发布/atomsdb、错误、时间线、API 时间线 |
| `main-run1/` | 主链 run1（93.6s、33 步）归档：截图 + `main-chain-checks.json`；用于对照（同一脚本早期版本在 PreviewTab 处因脚本 API 用法中断，截图与结果仍在） |
| `chat-01-hello.png` / `chat-02-weather.png` / `chat-03-joke.png` | 闲聊 B 截图 |
| `chat-tools-checks.json` | B/C 机器可读（流式长度序列、Markdown 扫描、工具建项目/Issue/依赖、API 变更） |
| `tool-01-chat-reply.png` … `tool-05-issues-board.png` | Milo 工具调用后聊天/项目列表/详情/看板截图（`tool-04-issues-dag.png` 为懒加载占位） |
| `ui-*.png`、`ui-visual-checks.json` | 交互抽查 D 截图与实测（布局 token、折叠图标、会话标签、Select 定位、7 页面错误统计） |
| `ui-seeded-*`、`seeded-issues-checks.json` | API 造的 3 Issue+依赖：项目详情看板、DAG（1.35s 渲染，3 节点/2 边/2 层）、项目列表 |
| `../visual/*` | 视觉回归：live 截图 + 8 张并排对比图 + `README.md`（V1–V10） |
| `../../../../scripts/e2e/{lib,live-visual-ui,live-chat-tools,live-main-chain,live-seeded-issues}.mjs` | 可复用 Playwright 脚本；线上地址从 `LIVE_BASE_URL` 读取（默认 `https://super-atoms.alfred-develop.online`），证据目录可用 `W7_EVIDENCE_DIR` / `W7_VISUAL_DIR` 覆盖 |

复跑示例：

```bash
cd <repo>
node scripts/e2e/live-visual-ui.mjs        # 视觉+UI，约 75s，不耗 LLM
node scripts/e2e/live-chat-tools.mjs       # 闲聊 3 条 + 工具 1 轮，约 40s，消耗少量 LLM
node scripts/e2e/live-main-chain.mjs       # 主链 1 次真实生成，约 5–6 分钟
node scripts/e2e/live-seeded-issues.mjs    # Issue 看板/DAG，约 20s，不耗 LLM
```
