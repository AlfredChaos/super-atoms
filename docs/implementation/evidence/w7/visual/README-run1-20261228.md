# W7 视觉回归：线上 live vs 原型 Apricot Paper（2026-12-28/29）

## 范围与方法

- **线上站点**：`https://super-atoms.alfred-develop.online/`（main@114343f，`GET /health/ready` 200，`system_default.adapter=openai_like`、`default_model=deepseek-flash`）。
- **原型**：`~/.orca/bots/muse/prototype/super-atoms-v03/screenshots/apricot-paper-*.png`（1440×900；`apricot-paper-overview.png` 是 1440×2205 的设计说明稿）。
- **采集**：Playwright 1.63.0 + Chromium headless 1255，视口 1440×900，全新匿名 owner 上下文，`scripts/e2e/live-visual-ui.mjs`（无 LLM 调用）。项目详情/Issues 看板/依赖图用 `scripts/e2e/live-seeded-issues.mjs` 通过线上 API 新建项目 + 3 个 Issue + 2 条依赖后用全新 owner 截取。
- **尺寸/溢出**：所有 live 截图页面 `document.documentElement.scrollWidth - innerWidth = 0`（无横向溢出）。

## 截图与对比图

| 页面 | live 截图（`w7/visual/`） | 原型截图 | 并排对比图 |
|---|---|---|---|
| 首页 | `01-home-1440x900.png` | `apricot-paper-home.png` | `compare-01-home-live-vs-proto.png` |
| 工作台（聊天 + 右栏概要） | `02-workbench-1440x900.png` | `apricot-paper-workbench.png` | `compare-02-workbench-live-vs-proto.png` |
| 项目列表 | `03-projects-1440x900.png`、`07-projects-seeded-1440x900.png` | `apricot-paper-projects.png` | `compare-03-projects-live-vs-proto.png` |
| 项目详情 + Issues 看板 | `04-project-detail-1440x900.png`（默认空项目）、`08-project-detail-seeded-1440x900.png`（3 个 Issue） | `apricot-paper-issues-board.png` | `compare-04-project-detail-live-vs-proto-issues-board.png` |
| 项目详情 + 依赖图 | `09-project-dag-1440x900.png` | `apricot-paper-issues-dag.png` | `compare-07-project-dag-live-vs-proto-issues-dag.png` |
| 设置页 / 控制台 | `05-settings-1440x900.png`、`06-console-1440x900.png` | 原型无设置页；最接近为 `apricot-paper-agent-config.png`、`apricot-paper-agents.png` | `compare-05-settings-live-vs-proto-closest.png`、`compare-06-console-live-vs-proto-closest.png` |
| 右栏折叠态 | `../live-e2e/ui-right-collapsed.png` | `apricot-paper-workbench-collapsed.png` | `compare-08-workbench-right-collapsed-live-vs-proto.png` |

## 已确认对齐的 token / 组件（实测计算样式）

| 项 | 线上实测 | 原型 |
|---|---|---|
| 侧边栏宽 / 背景 | 232px / `rgb(250,246,241)` | 232px / `#FAF6F1` |
| 页面背景 | `rgb(253,251,248)` (`--bg: #fdfbf8`) | `#FDFBF8` |
| 主字体 / 字号 | `"Figtree Variable","Noto Sans SC",…` / 13px | Figtree，body 13px |
| 强调色 / 大圆角 | `--accent: #b04619` / `--radius-lg: 20px` | `#B04619` / 20px |
| 品牌标 | SVG `viewBox=0 0 24 24`（3 椭圆+中心点原子花） | 同款 |
| 右栏折叠按钮 | `[data-testid=workspace-collapse]` 28×28，`background: rgba(0,0,0,0)`、`border: 0`、`boxShadow: none`，方形面板图标（rect + 右侧填充 panel path） | 顶栏同位置方形面板图标、无按钮底/边框 |
| 右栏折叠后展开按钮 | `[data-testid=workspace-expand-right]` 32×32 位于聊天顶栏右侧，`rgb(248,243,237)` + 1px 边框 | 原型 collapsed 稿顶栏右侧图标按钮 |
| 左栏折叠 | 232px → 64px，刷新后保持 64px（`sa.layout.sidebarCollapsed=true`），可恢复 232px | 64px 图标轨 |
| 头像 | 4 个裸 SVG（`border-radius:0`、无边框），Milo/Nova/Pip/Scout | open-bot-avatar 平涂无边框 |

## 客观偏差清单（live vs 原型）

> 每条都标 P0/P1/P2 与对应截图；「P1」= 影响演示观感或验收表述，「P2」= 细节偏差。**无 P0。**

### V1（P1）右栏「最近动态」直接显示原始事件类型，而非原型的人话摘要

- **对比**：`compare-02-workbench-live-vs-proto.png`；live 运行中：`../live-e2e/main-run1/main-05-card-eval_report.png`、`../live-e2e/main-run1/main-10-after-reload.png`；工具实验：`../live-e2e/tool-01-chat-reply.png`。
- **实际**：右栏「最近动态」多行显示 `run.step`、`message.delta`、`bot.status`、`canvas.updated`、`Milo 决策卡片`、`Milo 决策: ignore` 等内部事件名/审计文案（同一事件可重复 6+ 行）。
- **原型**：右栏「最近动态」是面向用户的结果摘要，如「版本 1 通过自检 5/5，构建 28s」「Nova 更新了 theme.css、BookingForm.tsx」「Pip 将在构建完成后重新自检」。
- **期望**：事件映射为人话摘要（或过滤纯内部事件），不向用户暴露 `run.step`/`message.delta`/决策审计行。

### V2（P1）工作台右栏「当前项目」负责人写死为 `Alfred`，与匿名身份不一致

- **对比**：`compare-02-workbench-live-vs-proto.png`（live 右栏 `Alfred 刚刚更新`）；项目详情 `../live-e2e/ui-seeded-project-board.png`、`../live-e2e/tool-03-project-detail.png`（同为 `匿名 Owner`）；左侧栏 `匿名 Owner`。
- **实际**：右栏「当前项目」meta 行固定渲染 `Alfred`（代码：`frontend/src/components/workspace/OverviewTab.tsx:394` 字面量），同页左侧栏/项目详情均显示 `匿名 Owner`。
- **期望**：与 owner 身份一致（`匿名 Owner` 或实际 owner 名），至少同页一致。

### V3（P2）项目详情页信息架构与原型不一致（缺标题下摘要/进度、缺 KEY/标签 meta 卡、分布与看板卡片信息更少）

- **对比**：`compare-04-project-detail-live-vs-proto-issues-board.png`、`compare-07-project-dag-live-vs-proto-issues-dag.png`。
- **差异点**：
  1. 原型标题下有一行项目简述 + meta 行（`负责人 · 更新时间 · 2/8 已完成`）；live 标题下无简述（描述只出现在「项目背景」卡内），meta 行无完成进度。
  2. 原型 meta 区两行 6 张卡（项目 KEY/默认项目、标签、关联会话、当前分支、当前版本 `V1 · 自检 5/5`、ISSUE 分布彩色点+计数）；live 为「项目背景」大卡 + 当前分支/当前版本/ISSUE 分布三卡 + 关联会话卡；KEY 与标签仅以头部小徽章出现。
  3. 原型看板卡片有优先级信号条、负责人头像+名称、点数估算、标签、依赖数；live 看板卡片只有优先级小徽章（高/中）、`未分配`/Agent 名，无点数/标签/依赖数；列头无彩色圆点。
  4. 原型 Issues 标题行含 `2/8 已完成 · 2 进行中`；live 仅 `Issues 3 个`。
  5. 依赖图：原型节点含头像、点数、标签、`依赖 N`，图例为「箭头 = 前置依赖 / 同列 = 可并发 / 当前进行中」；live 节点为 `P01-x + 标题 + 优先级 + 状态`，图例为「依赖边（进行中高亮）/ 已完成依赖」，顶部显示「共 2 层 · 3 个 Issue」。

### V4（P2）项目详情「当前版本」显示英文枚举 `V1 · verified`

- **对比**：`compare-04-project-detail-live-vs-proto-issues-board.png`；live：`../live-e2e/main-11-project-detail.png` meta 区显示 `当前版本 V1 · verified`。
- **实际**：项目详情 meta 直接输出 `status` 原值 `verified`；工作台概要/版本卡同一状态显示中文 `已验证`。
- **期望**：统一中文状态标签（`V1 · 已验证`，或原型样式 `V1 · 自检 10/10`）。

### V5（P2）首页输入框 footer 缺 Milo 头像图标；多出「新建项目」文字按钮

- **对比**：`compare-01-home-live-vs-proto.png`。
- **实际**：live footer 为纯文字 `由 Milo 接待 · 默认项目：未命名项目`，无原型中的狐狸头像 + 项目名；推荐 chips 下方多出「新建项目」文字按钮（原型新建项目入口在侧栏项目分组右侧 `+`）。
- **期望**：footer 补 Milo 头像（原型 `🐱 由 Milo 接待 · …`）；`新建项目` 入口是否保留由产品确认，避免与侧栏 `+` 重复。

### V6（P2）项目列表页头部说明在 1440 宽下折成两行，孤字成行

- **对比**：`compare-03-projects-live-vs-proto.png`。
- **实际**：live 说明文字在约 510px 宽处换行，第二行仅剩 `图。`（截图 `03-projects-1440x900.png`）；原型为单行。
- **期望**：放宽说明列宽（或缩短文案）使其单行显示。

### V7（P2）工作台聊天区出现大段 Nova 内部工程复述，结果卡被挤出首屏

- **对比**：`compare-02-workbench-live-vs-proto.png`（原型聊天只有 Milo 消息 + 活动卡 + 需要你/审批卡 + 建议 chips）。
- **实际**：AI 主链完成后，聊天底部出现一条 `Nova` 的长消息（约 950 字，内容为「已完成修复并保持项目可运行…修改内容（仅 src/App.tsx）…未改动的文件…」等工程细节，见 `../live-e2e/main-06-terminal.png`、`../live-e2e/main-run1/main-05-card-eval_report.png`）；`eval_report` 与 `preview` 版本卡渲染在该消息上方，视口内看不到，需要向上滚动。
- **期望**：对用户只展示 Milo + 活动卡 + 验收/版本卡；Nova 内部总结折叠进活动卡或详情，不进入用户聊天流。

### V8（P2）活动卡不显示耗时（elapsed/预计时间），进度条仅不确定态

- **对比**：`compare-02-workbench-live-vs-proto.png`（原型 `进行中 预计 28s` + 百分比进度 62%）、live：`../live-e2e/main-04-activity-running.png`。
- **实际**：live 卡片标题 `Nova 正在工作 · 已处理 1 步`，步骤行仅 HH:MM 时间戳，进度条 `data-progress=indeterminate`（无耗时/百分比）。
- **期望**：按需求「Nova 活动卡（步骤、耗时、进度）」补运行耗时（≥1 处：卡片或步骤）+ 明确进度语义；若坚持不编造百分比，至少展示已运行时长。

### V9（P2）预览面板的 slug 占位符是演示数据 `shanye-coffee`

- **对比**：无原型页面；live：`../live-e2e/main-12-preview-tab.png`、`../live-e2e/main-13-published-panel.png` 发布表单。
- **实际**：`slug` 输入框 placeholder 写死 `shanye-coffee`（`frontend/src/components/workspace/PreviewTab.tsx:683`），与当前项目无关（实际自动生成 slug 为 `app-738c9e3f`）。
- **期望**：改为通用占位符（如 `my-todo-app`）或按项目名生成。

### V10（P2）桌面 1440×900 预览缩放到 ~470px 面板后字极小、几乎不可读

- **对比**：live：`../live-e2e/main-12-preview-tab.png`。
- **实际**：右栏宽 540px 时桌面预览把 1440×900 页面整体缩放，应用内容（待办清单）在面板内只占中间一小块，正文缩到约 4–5px。
- **期望**：默认用「手机」或自适应缩放，或提供按 100% 滚动查看；保证预览可读。

## 结论

- 设计 token、字体、侧栏/右栏尺寸、折叠交互、品牌标、头像与原型对齐（实测计算样式与原型一致）。
- 主要视觉/信息层级偏差集中在：右栏「最近动态」事件文案（V1）、负责人写死 `Alfred`（V2）、项目详情/看板/依赖图信息密度（V3）、英文状态（V4）、首页细节（V5/V6）、聊天里 Nova 长文与结果卡可见性（V7）、活动卡缺耗时（V8）、slug 占位符（V9）、桌面预览可读性（V10）。
- 无阻止演示的 P0；V1/V2/V7 建议演示前修（V7 与 `findings.md` P1-2/P1-3 同源）。
