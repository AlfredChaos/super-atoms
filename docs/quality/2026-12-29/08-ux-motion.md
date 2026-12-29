# W10-8 UX / 微动效与加载机制提升

日期：2026-12-29 · 分支：`w10-ux-motion`（基于 `main@f69bf9f`）· 对应 issue：`#103` · 设计基调：Apricot Paper
范围：只改 `frontend/src/**` 与本文档/截图证据；未改后端、deploy、接口与业务逻辑；未引入新依赖。

## 0. 结论

- 落地 **19 条**编号改动（§3：加载/微动效/交互细节 + 动效 token 体系 + 测试）：暖纸色骨架屏覆盖首屏与主列表、加载态延迟 160ms 防闪、按钮统一 `loading` 态、聊天失败信息中文化、预览切设备不再重载 iframe、拖拽调宽不再橡皮筋、Issue 抽屉/团队弹窗/手机导航带入场与焦点管理、成功 Toast 3.5s 自动消失、流式上翻后出现「回到最新」。
- Muse 复审 12 条：**7 条完整落地**（P0-1/2/3/4/5、P1-6/7/9），**4 条部分落地**（P1-8/10/11、P2-12），**0 条完全未做**；未完成部分是退出动画、真实高度过渡、发布确认层统一、工作区分段控件运行角标，见 §4。
- 验证：`pnpm typecheck`、`pnpm test`（43 文件 / 329 用例）、`pnpm build` 全部通过；Playwright（本地 vite dev + mock 后端，非线上）截图 10 张并存 `docs/implementation/evidence/w10/ux/`，单张 10–92KB。
- 影响边界：本次仅以 Chromium headless 做视觉/计算样式抽检（含 `prefers-reduced-motion` 仿真），未做真实线上部署验证；线上只读走查沿用 Muse 复审结论与本次代码审计。

## 1. 审计发现（代码 + 线上只读）

审计对象：`frontend/src` 关键路由/面板 + `https://super-atoms.alfred-develop.online` 只读走查 + Muse 2026-12-28/29 两轮复审。线上只读不写数据、不部署。

### 1.1 加载态

| 问题 | 证据位置 | 体感影响 |
|---|---|---|
| 全仓加载只有居中 Spinner + 文案 | `states.tsx: RouteLoading/LoadingState`（约 40 处复用） | 列表/首页加载时页面大面积空白，数据到达后整块跳动（CLS） |
| 首屏启动为空白页 + 单行文案 | `BootstrapGate.tsx` loading 分支 | 线上 DOMContentLoaded≈1.1s、完整渲染≈2.1s，首屏只见「正在准备工作区…」 |
| 项目/聊天加载闪烁 | 本地 mock 延迟 `/api/projects`、`/api/*/messages` 复现（见 `before-01-projects-loading.jpg`） | 快速响应时 Spinner 闪一下；慢响应时无结构反馈 |
| 前端错误透传英文原始错误并重复 code | `ChatPane.tsx` failed 气泡：`{message}（{code}）`；`error-text.ts` 无 `verify_failed/build_failed` 映射 | 用户看到 `verify_failed: page verification reported hard errors（verify_failed）` |
| 预览切桌面/手机整页重载 iframe | `PreviewTab.tsx frameIdentity` 与 `DevicePreview.tsx iframe key` 都含 `device` | 已填表单/滚动位置丢失 + 加载闪 |

### 1.2 微动效与状态切换

| 问题 | 证据位置 | 说明 |
|---|---|---|
| 动效时长/缓动散落 | 100–400ms 多档、多种 cubic-bezier；`.ux-press` 只过渡 `transform/opacity` | `Button` 的 `transition-all` 被覆盖，hover 背景/边框瞬切（Muse P1-6） |
| 拖拽调宽橡皮筋 | `.ux-pane` 常驻 `width 200ms`；`AppShell.tsx` / `WorkspacePage.tsx` 每次 pointermove 改宽度 | 拖拽跟手性差（Muse P0-3） |
| 聊天失败信息 | `ChatPane.tsx` | 英文 + 重复 code（Muse P0-4） |
| reduced-motion 下进度条误导 | `.activity-bar-indeterminate` 宽度只写在 keyframes 里，reduce 时退化为 100% 满格 | 正在执行看起来像已完成（Muse P0-1） |
| 状态点 `animate-pulse` / 思考点 `animate-bounce` | `ActivityCard.tsx`、`RunStepCard.tsx`、`ChatPane.tsx` | 无限闪烁/回弹偏吵，与克制的纸面基调不符 |
| 流式上翻无回到底部入口 | `ChatPane.tsx` 只维护 `followBottomRef` | 长任务上翻后看不到进度更新（Muse P1-9） |
| 抽屉/弹窗/手机导航硬切且不接管焦点 | `IssueDrawer.tsx`、`TeamConfigDialog.tsx`、`AppShell.tsx` | 键盘 Tab 会跑出对话框；无入场过渡（Muse P1-8） |
| 内联 Toast 只进不出 | `ChatPane` notice、`VersionCards`、`CanvasTab`、`FilesTab` 等 | 成功提示常驻占位（Muse P1-7） |
| 折叠区高度无过渡 | `CardShell`、`ActivityCard`、`NavProjectItem` | 条件渲染直接出现（Muse P1-10） |
| 按钮忙碌态不统一 | 仅 `HomePage`/`ScheduleForm` 有转圈；`VersionCards`/`PreviewTab`/`ConsoleHealth` 只换字 | 宽度抖动、反馈弱（Muse P1-11） |
| 会话 tab 键盘焦点不可见 | `ChatPane.tsx` 会话 tab 按钮 `outline-none` 且无 `focus-visible:ring` | 全局 focus 规则被 Tailwind `outline-none` 覆盖 |
| 触屏细节 | `index.css` 无 `touch-action`/tap highlight 处理 | 390×844 点击有灰色闪烁与潜在延迟 |
| 窄屏运行状态 | `ChatPane` 运行标识 `hidden lg:inline-flex`；`document.title` 固定 | 390px 看不到「运行中」（Muse P2-12） |

### 1.3 做得对、保持不动

- 左导航 5 项 + 底部设置、右栏 4 tab、Apricot Paper 变量、`open-bot-avatar` 状态动效、聊天历史 rail（`ux.css` 既有实现）、`prefers-reduced-motion` 全局兜底。
- 预览、文件、画布懒加载结构与 chunk 划分。

## 2. 设计 token 变化

新增于 `frontend/src/index.css :root`，`ux.css` 既有硬编码时长改为引用：

| Token | 值 | 用途 |
|---|---|---|
| `--motion-fast` / `--dur-1` | `120ms` | 按压、hover 色彩、Toast 退出 |
| `--motion-base` / `--dur-2` | `160ms` | 面板/步骤进入、加载态淡入、骨架延迟 |
| `--motion-slow` | `200ms` | 侧栏/工作区宽度、预览设备切换 |
| `--motion-drawer` / `--dur-3` | `220ms` | 抽屉/弹窗进入 |
| `--loader-delay` | `160ms` | 加载态延迟显示阈值（防缓存响应闪屏） |
| `--ease-soft` | `cubic-bezier(0.22, 1, 0.36, 1)` | 主缓动（Muse §3 / 原型一致） |
| `--ease-out` | `cubic-bezier(0.25, 0.6, 0.3, 1)` | 进度条填充 |

reduced-motion 规则：全局 `animation/transition-duration: 0.01ms` + `delay: 0ms` + `scroll-behavior: auto`；`.ux-skeleton` 去 shimmer 变静态暖块；`.activity-bar-indeterminate` 静态 `width: 40%; opacity: .55`；`.ux-drawer/dialog/panel-enter` 仅 opacity 瞬时切换、无位移；`.ux-pane[data-resizing]` 与 `.ux-preview-stage` 禁用过渡。

## 3. 实现项

### 3.1 加载与状态反馈（P0 为主）

1. **骨架屏体系**（`components/states.tsx`）：新增 `Skeleton`、`ListSkeleton`（支持 1/2 列）、`HomeSkeleton`、`ChatThreadSkeleton`；骨架块 `aria-hidden`，容器 `role="status" aria-busy="true"` 并保留可读标签；背景 `#F1EAE2` + 仅在允许动效时跑 1.6s 暖白高光。
2. **骨架屏落地范围**：首页（`HomePage`）、项目列表（`ProjectsPage`）、智能体网格（`AgentsPage`，2 列）、定时列表（`SchedulesPage`）、项目详情/Issue 列表（`ProjectDetailPage`、`ProjectIssuesPage`）、概要（`OverviewTab`）、版本/文件/预览面板（`FilesTab`、`PreviewTab`）、工作区 tab 懒加载（`WorkspacePane`）、导航项目/对话（`GlobalNav`、`NavProjectItem`）、聊天时间线（`ChatPane`）。
3. **首屏品牌启动壳**（`BootstrapGate.tsx`）：`BrandMark + Super Atoms` + 标题/输入框/建议 chips 结构骨架，替换居中 Spinner；保留 `role=status` 与「正在准备工作区…」可读文本。
4. **加载延迟阈值**（`ux.css` `.ux-delayed-enter`）：所有加载态先等 160ms 再淡入，缓存命中的请求不再闪 Spinner。
5. **聊天失败信息中文化**（`lib/error-text.ts describeMessageError` + `ChatPane.tsx`）：新增 `verify_failed / build_failed / run_failed / runtime_failed / agent_failed / turn_failed / timed_out / cancelled` 中文映射；主句中文 + 独立 mono code chip（不再重复 `（code）`）；原始英文折叠到「技术详情」。
6. **预览切设备不重载**（`PreviewTab.tsx`、`DevicePreview.tsx`）：`frameIdentity` 与 iframe `key` 移除 `device`；设备切换只改舞台宽高/偏移/缩放，`.ux-preview-stage` 200ms 过渡，保留滚动/表单状态。
7. **拖拽调宽去橡皮筋**（`AppShell.tsx`、`GlobalNav.tsx`、`WorkspacePage.tsx`、`WorkspacePane.tsx`）：pointerdown 时给容器 `data-resizing="true"`，`.ux-pane[data-resizing="true"] { transition: none; }`；pointerup/cancel 恢复，折叠/展开仍保留过渡。
8. **按钮统一 loading 态**（`ui/button.tsx`）：新增 `loading` prop（`Spinner` + `aria-busy` + 禁用 + 保留文案）；应用到 `VersionCards`（设为当前/发布）、`PreviewTab`（发布/确认下线）、`ConsoleHealth`（刷新）。`ScheduleForm`/`HomePage` 原有转圈保留。
9. **Toast 自动消失**（`components/status-ui.tsx StatusToast`）：成功/信息 3.5s 自动淡出（退出 120ms，hover/focus 暂停计时）；错误 `role=alert` 常驻；应用到 `ChatPane`、`CanvasTab`、`FilesTab`、`VersionCards`。
10. **空态与展开入场**：`EmptyState`、`ChatPane` 空会话、`NavProjectItem` 对话组、`ActivityCard` 内容区增加 `ux-panel-enter / ux-collapse-enter`。

### 3.2 微动效与交互细节（P1 为主）

11. **动效 token 化**（`index.css`、`ux.css`）：见 §2；`.ux-press` 过渡扩展到 `color/background-color/border-color/box-shadow/filter`，修掉 `Button` hover 瞬切。
12. **按压反馈统一**：`ux-press` 应用到主导航/项目树/工作区 tab 与图标按钮/会话 tab/新建关闭附件/停止按钮/设置·控制台·评测 pill tab 等；`active: scale(.98)` 120ms。
13. **状态动效收敛**：思考三点 `animate-bounce` → `ux-typing-dot`（1.2s，stagger 140ms，位移 2px）；运行状态点 `animate-pulse` → `ux-breathe-dot`（1.8s，opacity 1→.45 + scale .9）；流式光标 `animate-pulse` → `ux-caret`（1.05s 阶跃闪烁）；全部仅 `prefers-reduced-motion: no-preference` 生效，reduce 下静态。
14. **聊天时间线逐条进入**：消息/卡片/执行组挂载时 `ux-step-enter`（160ms，opacity 0→1 + translateY 4px→0），流式更新不重播。
15. **面板切换进入**：`ConsolePage` 内层 tabpanel、`EvalPage` tabpanel、`SettingsPage` 分区 tabpanel 增加 keyed `ux-panel-enter`；`WorkspacePane` 原有 tab 指示条 + 内容进入保留。
16. **抽屉/弹窗/手机导航入场 + 焦点管理**：`IssueDrawer`（右侧滑入 220ms）、`TeamConfigDialog`（scrim 淡入 + 弹窗 160ms scale .985→1）、`AppShell` 窄屏导航抽屉（滑入 + scrim）；新增 `lib/use-dialog-focus.ts`（打开聚焦首个控件、Tab 循环、关闭归还焦点），三处接入。
17. **「回到最新」与运行状态**：`ChatPane` 上翻超过 80px 且运行中时浮出「↓ 回到最新」胶囊，点击平滑滚底（reduce 下瞬时）并恢复跟随；运行期间 `document.title = "● 运行中 · Super Atoms"`；运行标识在窄屏也显示（仅小屏隐藏文字、保留呼吸点与 `aria-label`）。
18. **键盘/触屏细节**：会话 tab 补 `focus-visible:ring-2`；基础层为 `a/button/[role=tab]/[role=button]/summary` 加 `-webkit-tap-highlight-color: transparent` 与 `touch-action: manipulation`。
19. **测试**：新增 `frontend/src/test/ux-motion.test.tsx`（8 例）覆盖骨架屏可访问性、`StatusToast` 自动消失/悬停暂停/错误常驻、失败信息映射与去重、`Button loading`、预览切设备 iframe 实例不重建。

## 4. Muse 复审 12 条对照

| # | 优先级 | 条目 | 状态 | 说明 |
|---|---|---|---|---|
| 1 | P0 | reduced-motion 进度条变 100% | 已做 | 静态 `width:40%; opacity:.55; animation:none`；Chromium reduce 仿真实测 `40px / 0.55 / none` |
| 2 | P0 | 预览切设备重载 iframe + 无过渡 | 已做 | key/identity 移除 device；舞台 200ms 过渡；单测断言切设备后同一 iframe 节点、属性更新 |
| 3 | P0 | 拖拽调宽橡皮筋 | 已做 | `data-resizing` 期间 `transition:none`，侧栏与右栏均接入 |
| 4 | P0 | 运行时失败英文 + 重复 code | 已做 | 中文映射 + code chip + 技术详情折叠；单测覆盖映射与去重 |
| 5 | P0 | 无骨架屏 + 首屏空白 | 已做 | 品牌启动壳 + 12 处结构骨架 + 160ms 延迟阈值；正常态实测 `animation-delay: 0.16s` |
| 6 | P1 | motion token + Button hover 瞬切 | 已做 | 新增 `--ease-out/--dur-1/2/3/--loader-delay` 等；`.ux-press` 覆盖颜色/边框/阴影；实测 7 项 transition 均 `0.12s` |
| 7 | P1 | 内联 Toast 只进不出 | 已做 | `StatusToast`：成功 3.5s + 120ms 退出、hover/focus 暂停、错误常驻；接入 4 处高频提示 |
| 8 | P1 | 抽屉/弹窗/手机导航无入场与焦点管理 | 部分 | 入场 + scrim + 焦点移入/循环/归还已做；**未做**退出动画（父组件直接卸载）与遮罩层统一组件 |
| 9 | P1 | 上翻后无回到最新 + 思考动效过弹 | 已做 | 「回到最新」胶囊 + smooth 滚底（reduce 瞬时）+ typing-dot 1.2s；胶囊退场未单独做 400ms |
| 10 | P1 | 折叠/展开无高度过渡 | 部分 | 内容改为淡入 + 4px 上移（CardShell/ActivityCard/侧栏对话组）；**未做** `height: 0→auto` 真实高度过渡（避免跨浏览器抖动） |
| 11 | P1 | 忙碌态不统一 + 发布确认不一致 | 部分 | 新增 `Button loading`（spinner + aria-busy + 保留文案），接入 5 个关键按钮；**未做**发布确认层统一与固定宽度 |
| 12 | P2 | 窄屏/工作区看不到运行状态 | 部分 | 运行标识窄屏可见（呼吸点 + `aria-label`）+ `document.title` 运行前缀；**未做**工作区分段控件运行角标 |

## 5. 验证

环境：macOS arm64，Node 26，pnpm 10.11.0；前端目录 `frontend/`。

| 命令 | 结果 |
|---|---|
| `pnpm install --frozen-lockfile` | 通过（依赖未变更，无新包） |
| `pnpm typecheck` | 通过（`tsc -b` 无错误） |
| `pnpm test` | 通过：43 个测试文件、329 个用例（原 42/321 + 新增 `ux-motion.test.tsx` 8 例） |
| `pnpm build` | 通过（vite build 544ms，产物正常） |

浏览器验证口径：`frontend/mock/server.mjs`（内存 mock，非线上）+ `vite dev :5174`，Chromium headless 1255（Playwright）；1440×900 与 390×844 两种视口；加载态通过 Playwright 拦截目标 API 延迟 4s 复现；`prefers-reduced-motion` 用 `reducedMotion: "reduce"` 上下文仿真。**不代表真实后端/线上时延**，用于确认视觉与计算样式。

`motion-checks.json` 实测值（Chromium 计算样式）：

- 正常动效：`.ux-skeleton` `animation-name=ux-skeleton-shimmer`、`1.6s`；`.ux-delayed-enter` `animation-delay=0.16s`；`.ux-press` `transition-property=transform,opacity,color,background-color,border-color,box-shadow,filter`，时长均 `0.12s`。
- reduce：`.activity-bar-indeterminate` 宽度 `40px`（父宽 100px）、`opacity=0.55`、`animation-name=none`；`.ux-skeleton` 无动画/无渐变；`.ux-panel-enter` 时长 `1e-05s`、延迟 `0s`；`.ux-drawer-enter` `transform=none`。

## 6. 前后对比与证据

证据目录：`docs/implementation/evidence/w10/ux/`（10 张图，均 ≤92KB；`motion-checks.json` 为计算样式记录）。

| 文件 | 说明 |
|---|---|
| `before-01-projects-loading.jpg` | 改前：项目页加载只有居中 Spinner + 文案，主区空白 |
| `before-02-workspace-overview.jpg` | 改前：工作区基线 |
| `after-01-bootstrap-skeleton.jpg` | 改后：首屏品牌启动壳（BrandMark + 结构骨架） |
| `after-02-home-skeleton.jpg` | 改后：首页骨架（标题/输入框/建议 chips 占位） |
| `after-03-projects-skeleton.jpg` | 改后：项目列表 3 行骨架 + 侧栏项目骨架，布局高度贴近真实列表 |
| `after-04-workspace-overview.jpg` | 改后：工作区概览基线（动效静态帧） |
| `after-05-workspace-files-hover.jpg` | 改后：工作区 tab hover/指示条与文件分区 |
| `after-06-chat-skeleton.jpg` | 改后：消息/卡片加载时聊天气泡骨架 + 可读状态文案 |
| `after-07-issue-drawer.jpg` | 改后：Issue 抽屉入场（220ms 滑入 + 焦点管理） |
| `after-08-mobile-workspace.jpg` | 改后：390×844 工作区 |

未用截图覆盖、但已由测试/计算样式验证：Toast 自动消失与暂停、按钮 loading 态、聊天失败中文 + 技术详情、`prefers-reduced-motion` 全量回退。

## 7. 未做项与后续建议

1. **抽屉/弹窗退出动画**：当前打开态有入场，关闭仍立即卸载；若要 120ms 退出需父组件延迟卸载或引入 state 驱动（`data-state=open|closed`）。
2. **折叠区真实高度过渡**：现为淡入 + 4px 位移；`height: auto` 过渡需统一 `grid-template-rows` 包装或 Chrome `interpolate-size`，跨浏览器风险较高，未在本次引入。
3. **按钮忙碌态全覆盖 / 发布确认层**：`Button loading` 已可用，但 `AgentDetail`、`IssueDrawer`、`ProjectBackground` 等 mutation 仍未逐个替换；发布/更新线上未复用统一 inline 确认条。
4. **工作区分段控件运行角标**：窄屏工作区 tab 未加呼吸点；目前靠 `document.title` 与聊天头部指示点表达后台运行。
5. **其他面板加载态**：控制台/评测内部小面板仍是 Spinner（空间小，骨架收益低）；`FilesTab` 内部文件树/代码/差异视图沿用 `LoadingState`。

人工验收建议（本地 `pnpm mock` + `VITE_API_PROXY_TARGET=http://127.0.0.1:8787 pnpm dev`）：① 慢网下看项目/聊天/首页骨架是否闪烁；② 拖侧栏与右栏分隔线是否跟手；③ 预览桌面↔手机切换看 iframe 是否保留状态；④ 发消息触发运行后上翻看「回到最新」；⑤ 打开 Issue 抽屉/团队配置用 Tab 检查焦点循环；⑥ 系统开启「减少动态效果」检查进度条、骨架与抽屉无位移；⑦ 390×844 触屏检查 tap 无灰闪、运行标识可见。
