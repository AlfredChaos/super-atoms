# W4 部署后线上 UI 验证（2026-12-28）

- 部署对象：`main` SHA `502c14da0ccb303faa92c8829ad3118837d23995`
- 环境：真实 HTTPS 站点 `https://super-atoms.alfred-develop.online/`（非 mock，无本地代理）
- 浏览器：Playwright 1.63.0 + Chromium（Chrome for Testing 1255）headless，视口 1440×900
- 会话：全新浏览器 context，打开首页后由 `BootstrapGate` 自动匿名 bootstrap owner；未读取或记录任何 Cookie/token/Secret
- 机器可读结果：`checks.json`（同一目录）；本目录截图均为真实站点 1440×900 截图
- 单次真实 LLM 调用：仅在新会话发送 `你好`（现有 `opencode-go-gmail` 系统 Provider，`deepseek-v4.1-flash` / `openai_like`）；未执行完整 Nova 生成

## 截图

| 文件 | 状态 |
|---|---|
| `01-home.png` | 首页（新 owner 自动 bootstrap，默认项目 `未命名项目`，左导航无 `工作区` 分区） |
| `02-workspace-expanded.png` | 项目工作区 `/projects/<id>`：左导航 + 聊天区 + 右侧「概要」面板展开（四个 tab：概要/预览/画布/文件） |
| `03-project-expanded.png` | 左侧项目分组展开并显示对话（`新建会话` 创建的新对话 `新会话` 出现在导航，URL 带 `?conversation=<id>`） |
| `04-right-collapsed.png` | 右侧工作区面板折叠：面板隐藏、右上角出现「展开侧栏」按钮（`workspace-expand-right`） |
| `05-left-collapsed.png` | 左侧导航折叠为 64px 图标轨（图标带 `aria-label`），右上角切回「展开侧边栏」 |
| `06-settings-console.png` | owner 齿轮 → `/settings`，设置页三个 tab：控制台 / 评测 / 连接器（默认控制台） |
| `07-hello-milo-reply.png` | 新会话发送 `你好` 后收到 Milo 的真实回复；聊天区无准入决策卡片/文案 |
| `08-composer.png` | 空会话的干净输入区：无顶部分隔线、无排队/字数计数器，placeholder `继续和 Milo 说…` |
| `09-canvas-no-decision.png` | 画布 tab：仅显示团队节点等，不显示准入决策卡片 |

## 断言与结果

| 检查组 | 断言（期望） | 实测 | 结果 |
|---|---|---|---|
| 首页/引导 | 新 context 自动完成匿名 owner 登录 | `authenticated=true`, `project_count=1`，标题 `Super Atoms` | 通过 |
| 左导航分区 | 无 `工作区` 分区 | `hasWorkspaceSection=false`；主导航仅 `首页/项目/定时/智能体/技能` | 通过 |
| owner 齿轮 → 设置 | 齿轮进入 `/settings`，含 `控制台/评测/连接器` | URL `/settings`，tabs `控制台,评测,连接器`（`06-settings-console.png`） | 通过 |
| 旧路由重定向 | `/console` → `/settings/console` | 跳转后 URL `/settings/console`，控制台 tab `aria-selected=true` | 通过 |
| 左导航折叠 | 折叠为 64px 图标轨、可展开、localStorage 持久化 | 宽度 `232 → 64`，图标轨可见且导航项有 `aria-label`；`sa.layout.sidebarCollapsed=true`，刷新后仍 64px，展开回 `232` 并写回 `false` | 通过 |
| 项目分组与新建会话 | 分组可展开显示对话；`新建会话` 更新 URL 且出现在导航 | 初始展开状态 `true`→折叠再展开通过；点击导航 `新建会话` 后 URL 变为 `/projects/<id>?conversation=<uuid>`，分组内对话数 `0 → 1`，新对话节点可见 | 通过 |
| 右侧面板控件 | 有折叠/最大化按钮；折叠隐藏面板并出现展开按钮；最大化/还原可用 | `collapse` 后 `workspace-pane` 移除、`workspace-expand-right` 可见、`sa.layout.rightPaneState=collapsed`、`data-right-pane=collapsed`；最大化时 `data-state=maximized`、按钮 `aria-label=还原工作区`、聊天区隐藏；还原后 `data-state=open`、按钮 `aria-label=最大化工作区` | 通过 |
| 尺寸拖拽手柄 | 左右两栏均存在 separator 且可 resize | 左：`role=separator`, `aria-valuemin=200`, `aria-valuemax=340`, `aria-valuenow=232`，键盘 ArrowRight 后 `232→248`、`valuenow=248`；右：`min=360/max=760/now=540`，ArrowLeft 后 `540→556`、`valuenow=556` | 通过 |
| 概要无 Needs you | 右栏/页面无 `Needs you` 区块和徽标 | 页面与概要区 `Needs you` 正则匹配均为 `false`；精确文本 `Needs you` 计数 0 | 通过 |
| 团队卡原型图标 | Milo 猫橙 `#f8a01c`、Nova 火箭蓝 `#1f7cf2`、Pip 盾绿 `#1fbf68`、Scout 放大镜紫 `#8b5cf6`；无圆角头像容器 | 四个 `svg[data-testid=bot-avatar]` 的 `data-agent` 与 `<path fill>` 全部匹配；SVG 直接挂在 `a[data-testid=bot-*]` 下，`border-radius=0px`、背景透明、无边框（30×30） | 通过 |
| 连接状态徽标 | 已连接时 header 无绿色 `实时` 徽标 | 页面精确文本 `实时` 计数 0；聊天/工作区 header 文本均不含 `实时` | 通过 |
| 输入区整洁 | 无顶部分隔线；无 `排队` / `0/20` / `0/32000` 计数；placeholder 正确；`maxLength=32000` | footer `border-top-width=0px`（`border-top-style=solid` 但宽度 0，无可见线）；聊天区无 `排队`/`0/20`/`0/32000`；`placeholder="继续和 Milo 说…"`；textarea `maxLength=32000` | 通过 |
| `你好` → Milo 回复 | UI 显示 Milo bot 消息；聊天无 `Milo 准入决策`/`准入决策`/`当前策略没有匹配规则`；无决策卡片 | 用户消息 1 条 + Milo bot 消息 1 条（`status=completed`，内容 `你好！我是 Milo，Super Atoms 的项目管家。有什么需要我帮忙安排或跟进的，随时告诉我。`）；禁用文案 0，`[data-testid=card-decision]` 计数 0 | 通过 |
| 后台 Decision 审计 | Decision 仍被持久化（聊天里隐藏） | API `/api/projects/<pid>/decisions?limit=20` → 200，`count=1`，`outcome=ignore`, `mode=observe`, `model=deepseek-v4.1-flash`；DB `decisions` 1 行（`ignore|observe|deepseek-v4.1-flash`），`messages` 为 `user/completed` 与 `bot/milo/completed`；worker `process_inbox[634]` `Success`（`processed:ignore`） | 通过 |
| 画布无决策卡 | 画布 tab 不显示准入决策卡/文案 | `workspace-pane` 无 `Milo 准入决策`/`准入决策`，`[data-testid=card-decision]` 计数 0（`09-canvas-no-decision.png`） | 通过 |
| 控制台/页面错误 | console error、pageerror、failed request 均为 0 | `consoleErrors=[]`, `pageErrors=[]`, `failedRequests=[]` | 通过 |

## 限制与说明

- 全新 owner 的默认项目初始对话数为 0（空项目），因此「项目分组展开显示对话」的对话是在点击 `新建会话` 后验证的：分组内新增并显示 `新会话` 节点，同时 URL 更新为 `?conversation=<uuid>`。
- 本目录验证针对部署后的线上真实 UI；未运行完整 `Nova` 生成链路（按任务约束只发送一次 `你好`，未修改任何 Secret）。
- `checks.json` 中 `projectId`/`conversationId`/`decisionsApi.latest.id` 为内部 UUID，不是认证凭据；未记录 Cookie、token、API key 或连接串。
- 部署过程、CI run、镜像 digest、备份与回滚见 `docs/implementation/deploy-log.md` §15。
