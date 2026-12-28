# Third-Party Notices

Super Atoms 本身以 **MIT License** 发布，版权归 © 2026 Alfred Chaos，全文见 [`LICENSE`](LICENSE)。

本文件登记仓库实际使用的第三方依赖、复制进源码树的组件与工具。版本来自仓库锁文件与清单：

- 后端：[`pyproject.toml`](pyproject.toml)、`uv.lock`、本机 `.venv` 的 `.dist-info/METADATA`（2026-12-28 读取）
- 前端：[`frontend/package.json`](frontend/package.json)、`frontend/pnpm-lock.yaml`、pnpm registry 元数据（2026-12-28 读取）
- 构建沙箱：[`builder_sandbox/package.json`](builder_sandbox/package.json)、`builder_sandbox/package-lock.json`

> **范围说明**：下表覆盖直接依赖与重要复制式组件。锁文件中的传递依赖保留各自许可证，本项目未逐一在此展开；对外分发二进制/镜像前，应由发布流程生成完整 `NOTICE`（如 `pip-licenses`、`pnpm licenses list`、`license-checker`）并将对应许可证文本随分发物提供。未确认许可证的条目不得默认视为可再分发。

## 1. 复制/改编进源码的 UI 组件

| 组件 | 来源与许可证 | 仓库位置与说明 |
|---|---|---|
| **shadcn/ui**（Radix + Tailwind 复制式组件） | MIT；<https://ui.shadcn.com/> | `frontend/src/components/ui/` 下基础组件按 shadcn/ui 模式复制/本地化；保留 MIT 归属，不声称为完全原创 |
| **shadcn/ui AI Elements**（Radix 版本） | MIT；<https://ui.shadcn.com/docs/ai-elements> | `frontend/src/components/ai-elements/` 下 Chat、Message、Confirmation、File Tree、Prompt Input、Tool 等按上游改编（文件头保留 `Adapted from shadcn/ui AI Elements ... MIT License` 与来源链接）；移除了 Next.js/AI SDK 运行时代码，接入自有卡片/会话协议 |

## 2. 后端 Python 直接依赖

| 包 | 版本 | 许可证（读取自包元数据） | 用途 |
|---|---:|---|---|
| Agno（`agno[os,openai,postgres]`） | 3.3.6 | Apache-2.0 | Agent SDK / AgentOS 机制（loop、tools、HITL、会话、tracing） |
| FastAPI | 0.169.1 | MIT | Web API 与 SSE 服务 |
| Uvicorn | 0.58.0 | BSD-3-Clause | ASGI 服务器 |
| Starlette / `sse-starlette` | 5.0.0 | BSD-3-Clause | SSE 流 |
| Pydantic / `pydantic-settings` | 2.14.4 / 2.16.4 | MIT | 模型与配置 |
| SQLAlchemy | 2.1.10 | MIT | ORM / 异步数据库访问 |
| Alembic | 1.20.1 | MIT | 数据库迁移 |
| psycopg（含 `psycopg[binary]`） | 3.3.11 | LGPL-3.0-only | PostgreSQL 驱动（未修改，作为动态依赖使用；分发二进制时需附 LGPL 文本/声明） |
| Procrastinate | 3.12.0 | MIT | PostgreSQL 任务队列与周期任务 |
| croniter | 8.0.1 | MIT | Cron 表达式解析/下一次触发时间 |
| HTTPX | 0.29.0 | BSD-3-Clause | 内部/外部 HTTP 客户端 |
| MCP Python SDK | 2.4.1 | MIT | MCP 协议客户端/服务端基础 |
| FastMCP | 4.2.11 | Apache-2.0 | mock MCP / MCP 工具服务 |
| Pillow | 13.0.0 | MIT-CMU（HPND 风格） | 上传图片处理 / mock 媒体 |
| python-multipart | 0.0.37 | Apache-2.0 | 文件上传表单解析 |

**后端开发/测试依赖**：pytest 9.2.0（MIT）、pytest-asyncio 1.5.0（Apache-2.0）、ruff 0.17.8（MIT）。开发工具不随运行时镜像分发。

## 3. 前端直接依赖（运行时）

| 包 | 版本 | 许可证 | 用途 |
|---|---:|---|---|
| React / React DOM | 19.3.1 | MIT | UI 运行时 |
| React Router DOM | 7.18.8 | MIT | 路由 |
| shadcn（CLI） / `@shadcn/react` | 4.24.1 / 0.3.1 | MIT | shadcn 组件工具链与复制式 UI 依赖 |
| Radix UI（`radix-ui`） | 1.10.1 | MIT | 无障碍基础组件原语 |
| Tailwind CSS | 4.3.5 | MIT | 样式引擎（`@tailwindcss/vite` 为 MIT） |
| `class-variance-authority` | 0.7.1 | Apache-2.0 | 组件变体样式工具 |
| `tw-animate-css` | 1.5.0 | MIT | Tailwind 动画扩展 |
| `lucide-react` | 1.96.0 | ISC | 图标 |
| `@fontsource-variable/geist` | 6.0.1 | OFL-1.1 | 界面字体（SIL Open Font License 1.1） |
| `@xyflow/react` | 13.1.0 | MIT | World Canvas 无限画布 |
| `open-bot-avatar` | 0.5.2 | MIT | Bot 动态头像（六状态） |
| `@dagrejs/dagre` | 3.1.5 | MIT | Issues 依赖图自动布局 |
| `@dnd-kit/core` | 6.3.1 | MIT | Issues 看板拖拽 |
| `@codemirror/*`（`lang-css` 6.3.1、`lang-javascript` 6.2.5、`lang-markdown` 6.5.3、`merge` 6.13.0、`state` 6.7.6、`view` 6.44.5） | 见左 | MIT | 文件只读查看与版本 diff |
| `codemirror` | 6.0.2 | MIT | CodeMirror 元包 |
| `@uiw/react-codemirror` | 4.25.16 | MIT | CodeMirror React 封装 |
| `shiki` | 4.8.2 | MIT | 代码高亮 |
| `@tanstack/react-query` | 5.109.0 | MIT | 服务端状态/缓存 |
| `zustand` | 5.1.1 | MIT | 客户端 UI 状态 |
| `zod` | 4.6.7 | MIT | 运行时校验/类型 |
| `react-hook-form` / `@hookform/resolvers` | 7.94.0 / 7.0.35 | MIT | 表单与校验 |
| `eventsource-parser` | 4.1.4 | MIT | SSE 解析 |
| `cn` | 0.5.2 | MIT | 类名合并工具（项目配置为 `cn` 包；请以 lockfile 中的实际包为准） |

**前端开发/构建依赖**：Vite 8.4.6（MIT）、Vitest 5.1.2（MIT）、TypeScript 7.1.2（Apache-2.0）、Tailwind CSS Vite 插件 4.3.5（MIT）、`@vitejs/plugin-react` 6.4.0（MIT）、jsdom 31.3.0（MIT）、oxlint 1.99.0（MIT）、`@testing-library/react` 16.3.3 / `jest-dom` 8.0.0 / `user-event` 14.6.15（均 MIT）、`@types/*`（MIT）。开发依赖不随生产前端产物分发。

**需要人工确认的条目**：`cn` 0.5.2 在 npm registry 显示 MIT；`@shadcn/react` 0.3.1、`shadcn` 4.24.1 通过 pnpm registry 元数据核对为 MIT。若最终分发包包含其源码/字体/图标，请附带对应许可证全文。`@fontsource-variable/geist` 为 OFL-1.1，字体分发需保留 OFL 文本与版权声明。

## 4. 构建沙箱（`builder_sandbox/`）

| 组件 | 版本 | 许可证 | 说明 |
|---|---:|---|---|
| `playwright-core` | 1.63.0 | Apache-2.0 | 在沙箱内驱动无头 Chromium 做页面验证 |
| Chromium（headless shell） | 由 Playwright 1.63.0 安装 | BSD-3-Clause 及第三方许可证（Chromium 自带 `LICENSE`/`NOTICE`） | 仅在镜像/本机运行时安装，不提交入仓库；分发镜像需保留 Chromium 与 Playwright 的许可证/公告文件 |
| Vite React-TS starter 模板文件 | 上游 Vite 模板 | MIT | `builder_sandbox/fixtures/starter/` 作为真实构建/契约测试 fixture；遵循 Vite MIT 许可 |

沙箱依赖 `npm`、Node.js（MIT 及第三方许可）作为构建工具；容器基础镜像（Node slim / Python slim / Debian 系统库）各自保留其许可证，不在此逐项列出。

## 5. 工具、运行时与基础设施

| 项目 | 许可证 | 说明 |
|---|---|---|
| PostgreSQL | PostgreSQL License（BSD/MIT 风格） | 外部数据库服务，不随仓库分发 |
| Python | PSF License 2.0 | 运行时 |
| Node.js | MIT 及第三方许可 | 前端构建与沙箱运行时 |
| `uv` | Apache-2.0 / MIT（按上游仓库声明） | Python 包管理器/构建工具 |
| `pnpm` | MIT | 前端包管理器 |
| `npm` | Artistic-2.0 | 沙箱依赖安装/构建工具 |
| Kubernetes / k3s / ingress-nginx / Cloudflare | 各自上游许可证 | 部署基础设施，不随本仓库分发 |

## 6. 设计参考（未复制代码/素材）

以下公开资料仅用于架构与交互设计参考，未将代码或受版权保护的素材复制进本仓库：

- Anthropic — *Building always-on agents*（公开文章）：Inbox / Timers / Memory / Permissions / Outbox 五原语。
- DeepSeek Harness — Super-agent 设计文章与 MIT 原型（`dsh-superagent-prototype`）：Router/Worker、工单阶段、observe/auto 领域语义。
- OpenAI Codex App Server / Intelligent UI 文章：双向请求、卡片协议与服务端持久化思路。
- xAI Grok Bot 与 Orca Bots 文档：Bot 名册、Needs you、Look around 等交互参考；未复制其商标、文案或素材。
- Composio Session MCP 文档：连接器接入协议设计参考（真实接入未验证）。
- Atoms 产品体验：仅用于独立体验观察与方向致敬；无隶属/背书关系，未使用其 Logo、图片或品牌视觉资产。

## 7. 联系与更新

- 新增直接依赖、复制上游代码或字体/图标资源时，请同步更新本文件与 `LICENSE` 归属说明。
- 本文件不构成法律意见；发布前请按实际分发形态复核许可证义务（特别是 LGPL 的 psycopg、OFL 字体、Chromium/Playwright 的 NOTICE）。
