# W7 视觉回归证据：线上 vs 原型 Apricot Paper

线上 `https://super-atoms.alfred-develop.online`（main 最新部署，匿名 Owner 只读浏览；未改代码、未部署、未触发 LLM 生成）。原型 `~/.orca/bots/muse/prototype/super-atoms-v03/`（direction-g + screenshots，1440×900）。

本目录是两轮独立回归的精选证据（每张 ≤400KB）：

- **run2（2026-12-29，本索引）**：全页面双视口（1440×900 + 390×844）共 42 张截图 + 14 张左右拼图，重点复核上一轮 Alfred 的 12 项反馈落地。完整报告 `findings.md`。仓库内收录 18 张关键截图（`d01`–`d25`，见清单）+ 全部 14 张拼图（`cmp/`）。
- **run1（2026-12-28，`README-run1-20261228.md`）**：静态 token/组件实测与种子项目截图（`01`–`09` png、`compare-*` 拼图），结论「无 P0；3 P1、8 P2」。

42 张全量截图、移动端 m 系列、采集脚本（Playwright）在仓库外 `~/home/super-atoms-live-evidence/w7/visual/`（约 20MB，按约定不入库）。

线上数据现状（影响多处截图，如实记录）：仅 1 个项目「山野咖啡品牌官网」，Issue 5 个（0 完成），版本 V1 状态 failed（verify_failed，自检 6/10），定时 0 条，未发布。

## 一、12 项反馈复核结论（run2）

| # | 反馈项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 预览只留预览 + 小发布按钮 | **PASS** | `d11-workspace-preview.png`：紧凑工具条 = 版本选择 + 自检 + 状态徽标 + 未发布 + 小「发布」+「分享」，无大发布页；V1 失败时诚实显示「该版本尚未通过验证」拦截态 |
| 2 | 画布无独立上传卡片 | **PASS** | `d12-workspace-canvas.png`：画布无上传卡片节点，上传走顶栏按钮 + toast |
| 3 | 文件 VSCode 风格（右侧文件树） | **PASS** | `d13-workspace-files.png`：文件树在最右独立栏 + 行号编辑器 + 底部状态栏 + 文件 tab |
| 4 | 项目 / 详情 / Issues 三页拆分 | **PASS** | `d03-projects.png`、`d05-project-detail.png`、`d06-issues-board.png` 三条独立路由 + 面包屑 |
| 5 | Markdown 段落空行 | **PASS** | `d14-workspace-chat-markdown.png`：多段消息段间空行清晰；代码 `p: my-2` |
| 6 | 聊天区右侧横杠（悬停浮起 + 提示 + 点击跳转） | **PASS** | `d15-workspace-chat-rail-hover.png`：右缘横杠刻度轨 + 悬停浮起 tooltip 卡；代码含点击平滑滚动、键盘导航、阅读位置高亮 |
| 7 | 右栏图标（去按钮背景/边框/阴影 + 方形面板图标） | **PASS** | `d10-workspace-overview.png`：tab 栏右侧裸图标，折叠钮为方形面板 glyph |
| 8 | 下拉列表箭头不再顶格 | **PASS** | `d08-issues-select-open.png`：chevron 垂直居中于触发器 |
| 9 | 无「实时」徽标 | **PASS** | 代码核验：EventsBadge 健康态渲染 null，仅降级态出警示；42 张截图无「实时」字样 |
| 10 | 输入区无上边线 / 排队 / 字数提示 | **PASS** | `d10`、`d14`：footer 无 border-t，输入为独立圆角卡，无排队/字数提示 |
| 11 | 头像动效 | **PASS**（代码核验） | open-bot-avatar 动画状态机 + reduced-motion 降级 + 裸 glyph；静态截图无法直接证动效 |
| 12 | shared demo 徽标 | **PASS** | `d16-settings.png`：标题旁「演示模式 · 共享身份」徽标（线上 `demo_shared_owner: true`） |
| 13 | 设置页统一入口（连接器/控制台/评测/定时） | **PARTIAL** | `/settings` hub 二级导航含控制台/评测/连接器，legacy 路由重定向；「定时」仍为一级页（与原型 IA 一致，与反馈字面口径不符，需确认意图） |

**汇总：12 项明确 PASS、1 项 PARTIAL（设置统一入口未含定时）、无 FAIL。**

## 二、Top5 差距（按「演示第一印象」排序）

1. **山野咖啡 V1 构建失败 → 演示主链路全断（P0）**：预览 tab 拦截态（`d11`）、文件 tab 构建失败黄条（`d13`）、概要 Git 区错误行（`d10`）、聊天 verify_failed 错误卡。核心卖点「输入需求 → 可运行网站」开场即是失败态。
2. **画布近空（P1）**：仅 3 个 bot 节点 + 「系统回撤」占位，无版本/预览/资产/素材分组节点与连线（`d12`；对照 `cmp/cmp-canvas.jpg`）。
3. **依赖图退化为平铺列表（P1）**：无边、无方向、无 L1/L2 层级列与并发标注（`d25-issues-dag.png`；对照 `cmp/cmp-issues-dag.png`）。
4. **演示数据单薄（P1）**：1 项目（原型 3）、0/5 issue 完成、0 定时、技能无已启用态——整站像空系统（`d03`/`d06`/`d23`）。
5. **次级页风格范式偏离原型（P1）**：智能体 master-detail vs 原型 2×2 卡片（`d20-agents.png`；`cmp/cmp-agents.png`）、技能 GitHub 元数据宽卡 vs 市场卡（`cmp/cmp-skills.png`）、Issue 抽屉编辑表单 vs 只读面板（`cmp/cmp-issue-drawer.png`）。

## 三、run2 截图清单（本目录，1440×900，每张 ≤400KB）

| 文件 | 页面 / 状态 |
|---|---|
| `d01-home.png` | 首页 |
| `d02-home-newproject.png` | 首页 + 新建项目内联表单 |
| `d03-projects.png` | 项目列表 |
| `d05-project-detail.png` | 项目详情 |
| `d06-issues-board.png` | Issues 看板（4 列） |
| `d08-issues-select-open.png` | 新建 Issue 表单 + 下拉展开（箭头居中证据） |
| `d09-issues-drawer.png` | Issue 抽屉（字段全） |
| `d25-issues-dag.png` | Issues 依赖图 |
| `d10-workspace-overview.png` | 工作台 · 概要（含右栏图标、输入区） |
| `d11-workspace-preview.png` | 工作台 · 预览（V1 失败拦截态） |
| `d12-workspace-canvas.png` | 工作台 · 画布 |
| `d13-workspace-files.png` | 工作台 · 文件（VSCode 风格 + 右侧文件树） |
| `d14-workspace-chat-markdown.png` | 聊天 Markdown 段落空行 |
| `d15-workspace-chat-rail-hover.png` | 聊天右侧横杠悬停浮层 |
| `d16-settings.png` | 设置 hub + 演示模式徽标 |
| `d20-agents.png` | 智能体（master-detail） |
| `d22-skills.png` | 技能 |
| `d23-schedules.png` | 定时（空态） |

### 对照拼图（`cmp/`，左原型、右线上；>400KB 的原图已转 JPEG q84–90）

`cmp-home.png`、`cmp-projects.png`、`cmp-workbench-overview.jpg`、`cmp-issues-board.png`、`cmp-issues-dag.png`、`cmp-issue-drawer.png`、`cmp-canvas.jpg`、`cmp-files.jpg`、`cmp-agents.png`、`cmp-agent-config.png`、`cmp-automations.png`、`cmp-skills.png`、`cmp-chat-rail.jpg`、`cmp-workbench-collapsed.png`（拼图均为原型+线上并排；`cmp-workbench-overview` 原型侧为 1440×2205 设计说明稿，故高度较大）。

### 量化报告（run1 采集，JSON）

- `measure-report.json` / `measure2-report.json`：线上关键 token/组件计算样式实测（字体/字号/色值/位置/圆角/阴影，对照原型）。
- `capture-report.json`：捕获运行报告（37 项：页面文本快照、元素位置、rail 悬停 tooltip 几何、折叠/展开按钮计算样式等）。

### run1 文件（沿用原有提交）

`README-run1-20261228.md`（run1 报告）、`01`–`09` 页面截图（含 seeded 项目变体）、`compare-01`–`compare-08` 拼图。

## 四、复测建议

1. 修好 V1 构建或跑通新版本 → 复测 `d11`/`d13`/`d10`/`d12`。
2. 造 2–3 个演示项目 + 8 Issue（2 完成）+ 2 条定时 → 复测看板/DAG/定时。
3. 确认「设置页统一入口」是否要求并入「定时」。
