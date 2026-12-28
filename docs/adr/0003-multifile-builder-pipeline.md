# ADR-0003: Builder 交付多文件工程 + 沙箱构建 + 页面验证

## Status

Accepted — 2026-12-27

## Context

笔试要求「由智能体驱动完成代码/应用生成，并以可视化网页形式展示结果」，同时强调真实交互与数据持久化。Atoms 的默认形态是单工程师 + 完整云端 IDE + 多文件构建 + 浏览器验证。

原提案（v0.1）选择单文件 HTML + iframe `srcdoc`，理由是 8–10 小时窗口内稳妥、且把差异化放在 always-on、Router/Worker、Eval 2.0。但负责人决定以 150 分为目标（24 小时墙钟 + AI coding 并行施工），并确认：

- 允许新增独立的 `builder-sandbox` Deployment（Node + Chromium）；
- 允许时使用 `*.example.com` 的单级子域做预览/发布（通配 DNS 与通配证书已就绪）；
- Builder starter（Vite + React + TypeScript + Tailwind + `lucide-react` 等）与依赖白名单可接受。

可选方案：A. 单文件 HTML（天花板低、整文件重写）；B. 静态多文件无构建（折中）；C. 多文件工程 + 构建 + 预览/页面验证。选择 C 以支撑真实前端工程与「页面验证」这一差异化能力。

## Decision

采用方案 C：

- **产物**：Vite + React + TypeScript + Tailwind starter；依赖白名单（`react`, `react-dom`, `vite`, `@vitejs/plugin-react`, `typescript`, `tailwindcss`, `postcss`, `autoprefixer`, `lucide-react`, `clsx` 等），白名单外包一律拒绝；Nova 用文件工具（list/read/write/delete）修改 `src/` 等，使用 Skills（`react-vite-starter` / `tailwind-ui` / `atomsdb`），不执行 shell。
- **版本与构建**：`versions.files`（path→content 文件树）+ `entry_file`；`builds` 记录状态与结果；`artifacts` 保存 dist 产物。构建任务由 Procrastinate（Postgres 队列，ADR-0005）派发，worker 调沙箱，沙箱不直接读写数据库。
- **构建沙箱（负责人 2026-12-27 决策，见 ADR-0005）**：改造为**无数据库权限的 stateless HTTP 内部服务**——worker 提交文件树/配置，沙箱返回 dist 与验证报告（产物也经 HTTP 回传，worker 写入 artifacts）；独立 Deployment（Node + Vite starter 依赖离线缓存 + Chromium + Playwright），无业务密钥/无业务 DB 权限；非 root；无外网（或受限 egress）；`npm install --offline --ignore-scripts`；`npm run build` 默认 120s 超时；CPU/内存限制；临时目录每次清空；源文件 ≤ 200 / ≤ 2 MB，dist ≤ 10 MB / ≤ 500 文件；依赖白名单校验。
- **验证（Pip）**：硬规则（文件树/manifest 合规、构建通过、viewer 元数据、atomsdb 接入、体积/文件数）；无头 Chromium 打开预览收集 console/pageerror/失败请求、DOM 快照（可选截图）；LLM 清单 3–5 项逐项 judge 并给证据。失败则带结构化错误/失败清单回喂 Nova，构建失败最多修复 2 轮、交付验证失败最多修复 2 轮；仍失败交付警告卡并记录 eval。
- **预览 / 发布**：预览 `https://pv-<shortid>.example.com/`（单级子域、随机不可枚举、命名空间隔离）；发布 `https://<slug>.example.com`（见 ADR-0004）。预览 tab / 弹窗 iframe 指向预览子域（独立 origin，允许 same-origin 仅限自身 origin）；画布节点使用 Playwright 缩略图，不嵌入活 iframe。
- **回退**：builder Deployment 未就绪 → worker 容器内无密钥子进程执行同一构建（写入文档）；构建/页面验证彻底阻塞 → 静态多文件无构建（`index.html` + `styles.css` + `app.js`）兜底；子域 TLS/Ingress 不通 → 主域 path + iframe sandbox（无 `allow-same-origin`），记录限制。验收阶段真实的 Composio / 模型供应商配置不影响本管线的本地 mock 验证（模型配置见 ADR-0006）。

## Consequences

**更容易**

- 产出的应用是真正的前端工程（组件、依赖、构建），体验接近 Atoms 的 vibe coding；可展示文件树、版本 diff 与构建日志。
- 页面验证让「完成度/工程思维」可被机器检查（构建、运行时错误、DOM），比单文件 HTML 的静态规则更有说服力。
- 文件树数据模型使后续增量编辑、回滚、静态多文件降级都不需要重写发布层。

**更难 / 需承担**

- 新增构建沙箱 Deployment（stateless HTTP 服务，无数据库权限）、Node 依赖镜像、离线依赖缓存、Chromium/Playwright、临时目录清理与资源限制；T0 必须先验证 Vite+React 模板离线构建、无头浏览器验证与 TLS（沙箱接口见 ADR-0005）。
- 生成的代码是半可信输入：沙箱必须无密钥、非 root、无外网、`--ignore-scripts`、超时与资源限制；P2 才考虑每 build 独立 microVM（gVisor/Firecracker）。
- 依赖白名单会限制可生成应用的类型；白名单外的包需要人工/后续策略扩展。
- 构建与页面验证增加了延迟与失败面；需要修复轮次上限、超时、降级路径，且不能把失败伪装成成功。
- 多文件全量生成对 Nova 的 token/工具调用预算要求更高（≤ 40 次工具调用、≤ 2 轮修复）；需要 starter 模板来降低方差。

**状态**：构建/页面验证、Nova 文件工具、`versions/builds/artifacts` 进入 P0；用户自定义 Agent 的任意代码执行仍不在本轮。参考：`docs/proposal.md` 6.9、8.2。

## 实现状态补充（2026-12-28 W7 核对）

- 沙箱接口最终路径为 `POST /internal/build-and-verify`（另有 `GET /healthz`）；请求/响应与限制见 [`docs/api/11-internal-sandbox.md`](../api/11-internal-sandbox.md)。
- Nova 工具集：`file.list`/`file.read`/`file.write`/`file.delete` + `asset.use`（将项目资产钉入 `version_assets` 并交给构建烘焙）；Skills 实际为仓库内置的 `atomsdb-client`、`project-kickoff`、`project-brief`、`weekly-status` 及技能市场安装的技能（早期示例名 `react-vite-starter`/`tailwind-ui` 未作为内置技能存在）。
- 构建/验证由 `app/worker/version_pipeline.py` 编排：构建失败最多 2 轮修复、Pip 硬规则 + LLM judge（重试最多 3 次、失败降级 `uncertain`，见 API 08 §6.6）；恢复版本复用已存 artifact 不重新构建。

