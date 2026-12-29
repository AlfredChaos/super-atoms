# Super Atoms — 实施切片清单（Issue Catalogue）

> **状态（2026-12-28）**：Implementation backlog v1.0；共 **38 个切片**（含 5 个门禁）。  
> **跟踪（2026-12-28 更新）**：负责人选择 GitHub Issues；其余 36 个切片已导入 [AlfredChaos/super-atoms Issues](https://github.com/AlfredChaos/super-atoms/issues)（#1–#36），并与依赖交叉链接（映射见 [`plan.md`](plan.md#附录-a跟踪映射与状态2026-12-28)）；`ALF-353`（T0-01）、`ALF-354`（T0-02）保留在 Linear。下方汇总表的“Linear”列为此前导入前的原状态。
> **状态快照**：下表与 38 个切片的规格为 2026-12-28 规划时记录（“Linear”列是导入前的原状态），**不反映后续完成状态**；最终完成情况见 [`gate-final.md`](gate-final.md) 与 [`../retrospective.md`](../retrospective.md)。  
> **记法**：`Est` 为预估小时（粗估，用于容量/并行判断，非承诺）；`硬依赖` 是 `blocked-by` 关系；`软依赖` 表示按冻结契约并行开发、联调时才需要的接口。  
> **与 Linear 字段的对应**：标题前缀 `[ID]`；state 按阶段（T0/S0/S1 为 Todo，W2/W3 为 Backlog）；priority 为 urgent/high/medium/low。

---

## 汇总表

| ID | 标题 | 阶段 | Priority | Est(h) | 硬依赖 | 关键路径? | Linear |
|---|---|---|---|---|---|---|---|
| T0-01 | Agno 运行时 spike | T0 | urgent | 2 | — | ✅ | ALF-353 |
| T0-02 | Procrastinate + Alembic spike | T0 | high | 1 | — |  | ALF-354 |
| T0-03 | builder-sandbox spike | T0 | urgent | 2 | — | ✅ | 待创建 |
| T0-04 | Bangkok K8s / TLS / Host routing spike | T0 | urgent | 2 | — | ✅ | 待创建 |
| T0-05 | Provider Registry + mock MCP + 本地资产存储 spike | T0 | high | 2 | — |  | 待创建 |
| T0-06 | 前端开源栈 spike | T0 | high | 2 | — |  | 待创建 |
| GATE-T0 | 契约冻结与回退决策 | T0 | urgent | 1 | T0-01..06 | ✅ | 待创建 |
| S0-01 | 后端脚手架 | S0 | urgent | 1 | GATE-T0 | ✅ | 待创建 |
| S0-02 | 前端脚手架 | S0 | high | 1.5 | GATE-T0 |  | 待创建 |
| S0-03 | builder-sandbox 服务与镜像 | S0 | high | 1.5 | GATE-T0 | ✅ | 待创建 |
| S0-04 | CI/CD + K8s 部署骨架 | S0 | urgent | 1.5 | GATE-T0 | ✅ | 待创建 |
| GATE-S0 | 脚手架验收 | S0 | urgent | 1 | S0-01..04 | ✅ | 待创建 |
| S1-01 | 基础领域/API：schema + bootstrap + 默认项目 + Provider seed | S1 | urgent | 3 | GATE-S0 | ✅ | 待创建 |
| S1-02 | 会话/消息队列/卡片/请求/SSE | S1 | urgent | 3 | S1-01 |  | 待创建 |
| S1-03 | Agent 运行时核心 | S1 | urgent | 3 | S1-01 | ✅ | 待创建 |
| S1-04 | Inbox → Milo → Ticket 流水线 | S1 | urgent | 2.5 | S1-02, S1-03 | ✅ | 待创建 |
| S1-05 | Nova → sandbox → Pip → Version 管线 | S1 | urgent | 3.5 | S1-04 | ✅ | 待创建 |
| S1-06 | 预览/发布/atomsdb/Host 路由 | S1 | urgent | 2.5 | S1-05 | ✅ | 待创建 |
| S1-07 | 前端 S1 主链工作台 | S1 | urgent | 3.5 | S0-02（软：S1-02/05/06） | ✅ | 待创建 |
| S1-08 | verify-super-atoms 验证 skill | S1 | high | 1.5 | S1-05, S1-06, S1-07 | ✅ | 待创建 |
| GATE-S1 | S1 门禁（T+10） | S1 | urgent | 1 | S1-01..08 | ✅ | 待创建 |
| W2-01 | Issues 工作项闭环 | W2 | high | 2.5 | GATE-S1 |  | 待创建 |
| W2-02 | 资产/AIGC mock/World Canvas 后端 | W2 | high | 3.5 | GATE-S1 |  | 待创建 |
| W2-03 | Always-on 与控制台 API | W2 | high | 3 | GATE-S1 |  | 待创建 |
| W2-04 | 连接器 grants / mock MCP / 写审批 | W2 | high | 3 | GATE-S1 |  | 待创建 |
| W2-05 | Agents / Skills / Provider 配置 API | W2 | high | 2.5 | GATE-S1 |  | 待创建 |
| W2-06 | Eval 2.0 后端 | W2 | high | 3.5 | GATE-S1 |  | 待创建 |
| W2-F1 | World Canvas + 文件/预览 tab | W2 | high | 3 | W2-02 |  | 待创建 |
| W2-F2 | Projects + Issues 看板/DAG | W2 | medium | 2.5 | W2-01 |  | 待创建 |
| W2-F3 | Agents / Skills / Schedules / Connectors 页面 | W2 | medium | 3 | W2-03, W2-04, W2-05 |  | 待创建 |
| W2-F4 | 控制台 + Eval 页面 | W2 | medium | 3 | W2-03, W2-06 |  | 待创建 |
| W2-F5 | 会话/全量卡片/头像完整化 | W2 | high | 2.5 | W2-02, W2-04 |  | 待创建 |
| GATE-W2 | W2 门禁（T+18） | W2 | urgent | 1 | W2-01..06, W2-F1..F5 | ✅ | 待创建 |
| W3-01 | 安全与隔离验收测试套件 | W3 | urgent | 2 | GATE-W2 |  | 待创建 |
| W3-02 | P0 缺陷修复与 UX/性能打磨 | W3 | high | 2 | GATE-W2 |  | 待创建 |
| W3-03 | 交付文档/Eval 报告/演示脚本 | W3 | high | 2 | GATE-W2 |  | 待创建 |
| W3-04 | 线上最终部署 | W3 | urgent | 2 | GATE-W2 | ✅ | 待创建 |
| GATE-FINAL | 最终门禁与提交检查（T+24） | W3 | urgent | 1 | W3-01..04 | ✅ | 待创建 |

---

## T0 — Spikes 与契约冻结（T0–T+2h）

### T0-01 · Agno 运行时 spike：AgentOS 共存 / HITL 跨重启 / Skills 物化 / 动态 Agent
- **Priority / Est**：urgent / 2h；**Linear**：ALF-353（已创建，Todo）
- **目标**：证明 Agno 3.3.6（`agno>=3.3.6,<3.4`）可作为执行层，并冻结 runtime 边界与 HITL 持久化方案。
- **范围 / 交付物**：`spikes/agno/` 可丢弃 FastAPI + Agno 实验（PostgreSQL，`AGNO_TELEMETRY=false`）；验证 `AgentOS(...).get_app()` + 自定义 FastAPI/SSE 路由共存与匿名 Cookie 不冲突；`requires_confirmation` 暂停 → 杀进程 → 新进程 `continue_run` 成功 + 重复回答幂等；DeepSeek `output_schema` JSON；`Skills + LocalSkills` 目录注入/按需正文/远程脚本不执行；按 `agent_definitions` 动态实例化；`agno_*` 与 Alembic 迁移共存；报告 T0-01。
- **验收标准**：
  - [ ] 杀进程重启后 `continue_run` 成功，脚本/日志有证据；重复提交同一 requirement 只推进一次。
  - [ ] DeepSeek 的 Milo 形 `output_schema` 返回可解析 JSON；失败有明确错误，无静默降级。
  - [ ] Skills 仅注入元数据、正文仅工具调用后出现（日志为证）；远程脚本未执行。
  - [ ] 报告记录 AgentOS 启用范围（不引 CompanyOS/Super Agent、不启 `a2a_interface`、不用 Agno scheduler）与失败回退（SDK-only 自管 requirement，同一 `agent_runtime` 契约）。
- **依赖 / 并行**：无；与 T0-02..06 并行；关键路径高优。
- **备注**：参考 ADR-0002、architecture §6.3/§6.8；不写真实密钥。

### T0-02 · Procrastinate + Alembic spike：任务队列、重试、周期扫描与迁移共存
- **Priority / Est**：high / 1h；**Linear**：ALF-354（已创建，Todo）
- **目标**：验证 Procrastinate 与 Alembic 共存，确认 worker 进程、任务重试、锁与周期扫描可用。
- **范围 / 交付物**：独立实验目录；Alembic 基线 + Procrastinate schema 安装可重复；最小任务集与一个小周期任务；`python -m app.worker` 启动/领取/重试/锁/周期/退出；重复投递幂等证据；报告 T0-02。
- **验收标准**：
  - [ ] 空 DB 按报告命令完成迁移/schema 安装且重复不报错。
  - [ ] 最小任务被 worker 执行；失败任务有重试记录；周期任务触发 ≥2 次；重复投递不重复副作用。
  - [ ] 报告写明部署注意与回退（`FOR UPDATE SKIP LOCKED` worker，契约不变）。
- **依赖 / 并行**：无；与 T0-01/03/04/05/06 并行。
- **备注**：参考 ADR-0005、architecture §6.8。

### T0-03 · builder-sandbox spike：离线 Vite 构建 + Playwright 页面验证 + stateless HTTP
- **Priority / Est**：urgent / 2h；**Linear**：待创建
- **目标**：证明离线 Vite+React+TS 多文件构建与无头 Chromium 验证可用，冻结 docs/api/11 契约与回退。
- **范围 / 交付物**：官方 Vite `react-ts` 模板 + 预缓存依赖，`npm install --offline --ignore-scripts` + `npm run build`；Playwright Chromium 打开构建产物采集 console/pageerror/failed_requests/DOM/可选截图；按 docs/api/11 验证请求/响应/结构化错误；验证路径穿越、白名单外依赖、超限、构建失败、超时；记录耗时/dist/Node/Chromium/离线依赖；报告 T0-03。
- **验收标准**：
  - [ ] 可重复脚本从示例 Vite 项目得到 `dist` + verify 报告；失败样例返回结构化 `status:"failed"` 或 HTTP 4xx/5xx。
  - [ ] 请求/响应覆盖 docs/api/11 关键字段与错误码；报告记录实测耗时与限制。
  - [ ] 报告写明回退：静态多文件无构建或 worker 内无密钥子进程。
- **依赖 / 并行**：无；与 T0-01/02/04/05/06 并行；关键路径高优。
- **备注**：参考 ADR-0003、docs/api/11、proposal §6.9。

### T0-04 · Bangkok 基建 spike：K8s / Postgres / PVC / 单级通配子域 TLS 与 Host 路由
- **Priority / Est**：urgent / 2h；**Linear**：待创建
- **目标**：验证线上基础设施与通配子域可用性，形成部署/回退方案。
- **范围 / 交付物**：核对 kubeconfig 上下文/namespace/IngressClass/Postgres/PVC/Secret 命名；部署 hello-world + Ingress 配三类 Host（主域、`hello.alfred-develop.online`、`pv-test.alfred-develop.online`）；验证 HTTPS/Host 区分/`/health/live`；确认通配证书仅一级子域；确认 `DATA_DIR` 共享 PVC 或单副本回退与 `SYSTEM_LLM_*` 命名；报告 T0-04。
- **验收标准**：
  - [ ] 主域 + 两类子域 HTTPS 可达且按 Host 返回不同内容/服务；curl/证书信息为证。
  - [ ] 报告写明 Postgres/PVC 可用性与限制；若 PVC 不可用则写明单副本约束与备份提示。
  - [ ] 回退方案：主域 `/s/<slug>` + iframe sandbox（安全降级已文档化）。
- **依赖 / 并行**：无；与 T0-01/02/03/05/06 并行；关键路径高优。
- **备注**：参考 ADR-0004/0010、architecture §7、proposal §6.9；不把 kubeconfig/密钥写进仓库。

### T0-05 · Provider Registry + mock MCP + 本地资产存储 spike
- **Priority / Est**：high / 2h；**Linear**：待创建
- **目标**：验证模型供应商注册表、Agno MCP 工具链与本地资产存储三条适配路径。
- **范围 / 交付物**：`provider_configs` 种子与解析（Agent→owner→system）；Agno 原生 DeepSeek + `OpenAILike` 模拟端点最小调用；缺失依赖/key/能力不足明确错误，测试连接不泄密钥；官方 MCP SDK/FastMCP 实现 mock Gmail/Calendar/Slack；Agno `MCPTools(streamable-http)` 的 include_tools/header_provider/调用/hook 审计/close，无 grant 不构造；`LocalDirAssetStore` 路径安全与项目前缀；上传 MIME 白名单/拒绝 SVG、HTML、脚本最小验证；报告 T0-05。
- **验收标准**：
  - [ ] provider 解析矩阵（agent/owner/system/missing）实测输出；失败明确，无静默切换模型。
  - [ ] mock MCP `tools/list` + 一次 `tools/call` 成功并产生审计；`include_tools` 外工具不可见；无 grant 无工具。
  - [ ] AssetStore 单测覆盖路径穿越与项目前缀；MIME 白名单/拒绝 SVG/HTML 有实测。
  - [ ] 报告写明 Provider Registry 回退与 Composio 验收阶段说明。
- **依赖 / 并行**：无；与 T0-01/02/03/04/06 并行。
- **备注**：参考 ADR-0006/0008/0010、docs/api/07/11；禁止真实 API key。

### T0-06 · 前端开源栈 spike：AI Elements / @xyflow/react / open-bot-avatar / CodeMirror / SSE
- **Priority / Est**：high / 2h；**Linear**：待创建
- **目标**：验证前端选型在 Vite + React 19（无 Next/AI SDK 运行时）下可用，冻结版本与组件基础。
- **范围 / 交付物**：Vite + React 19 + TS + Tailwind 4；shadcn/ui + 复制 AI Elements（Message/Prompt Input/Confirmation/Tool/File Tree 等），确认无 Next/AI SDK 运行时依赖；`@xyflow/react` 自定义节点（版本卡/资产节点）+ 派生边/缩放平移 demo；`open-bot-avatar@0.5.2` React wrapper（六状态、reduced-motion、卸载清理）；CodeMirror 6 + `@codemirror/merge` 只读/diff demo；SSE 客户端（eventsource-parser 或 fetch）+ Last-Event-ID/resync 状态样例；`pnpm build`/`pnpm test`；报告 T0-06（版本 pin/包体/已知问题/回退）。
- **验收标准**：
  - [ ] spike 可 `pnpm build` 与 `pnpm test`；lockfile 无 Next.js/AI SDK 运行时依赖。
  - [ ] 报告列出可复制组件、画布自定义节点 demo、头像映射、CodeMirror diff、SSE 样例与版本 pin。
  - [ ] 回退写明：AI Elements → assistant-ui external store 或自建极简组件；画布 → 列表视图。
- **依赖 / 并行**：无；与 T0-01..05 并行。
- **备注**：参考 ADR-0005/0007/0013、architecture §5.2.3；不实现业务页面。

### GATE-T0 · T0 门禁：契约冻结与回退决策（Spikes go/no-go）
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：汇总 T0 证据、冻结契约与回退决策，未通过项须书面回退才进入 S0。
- **范围 / 交付物**：收齐 T0-01..06 到 `docs/implementation/spike-report.md`（补证据/未验证项）；冻结 API 基线、DB 迁移基线、SSE 信封与事件目录、卡片 payload/状态机、`assignments.run_id/session_id` ↔ `requests.requirement_id` seam、Provider/secret-ref、Host 路由、启动脚本；回退时更新 ADR/架构注记；验收清单与证据在 issue 评论。
- **验收标准**：
  - [ ] T0-01..06 全部 Done 或有明确 waive + 回退记录；spike 报告可读。
  - [ ] 契约冻结清单逐项勾选（API/DB/SSE/cards/run↔ticket/Provider/host/dev scripts），无未决冲突。
  - [ ] 每个未通过项有明确决策并已反映到 S0/S1 issue；门禁评论记录 go/no-go 与证据；未通过不启动 S0 验收。
- **依赖 / 并行**：硬依赖 T0-01..06；阻塞全部 S0。
- **备注**：只做冻结/汇总，不写业务实现。

---

## S0 — 脚手架（T+2–T+4h）

### S0-01 · 后端脚手架：Python 单服务 + DB/Alembic + Procrastinate worker + health
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：建立可运行、可测试的 Python 单服务骨架，固定模块边界与启动方式。
- **范围 / 交付物**：`app/{api,domain,agent_runtime,worker,eval,core}`、`alembic/`、`tests/`、`skills/builtin/`、`scripts/`；`pyproject.toml`（uv/ruff/pytest/pydantic-settings）；FastAPI `/health/live` 与 `/health/ready`（DB 占位）；请求 ID 中间件、结构化日志、错误信封；SQLAlchemy 2 + Alembic 初始迁移；Procrastinate app + `python -m app.worker` 占位任务；导入边界测试；Makefile 或 `scripts/dev.sh`（install/migrate/web/worker/test）；`.env.example`。
- **验收标准**：
  - [ ] 空 DB 迁移 + 启动 web/worker；`/health/live` 200；`/health/ready` 报告 DB 可用；示例任务被 worker 处理。
  - [ ] `uv run ruff check` 与 `uv run pytest` 通过；导入边界测试通过。
  - [ ] 启动命令可复制执行、无硬编码密钥；文档/README 片段齐全。
- **依赖 / 并行**：GATE-T0；与 S0-02/03/04 并行。
- **备注**：参考 ADR-0001/0005、architecture §5.2.1；API 前缀 `/api`；不提前实现业务端点。

### S0-02 · 前端脚手架：Vite/React 19 + shadcn/AI Elements + 三栏 AppShell + API/SSE 客户端
- **Priority / Est**：high / 1.5h；**Linear**：待创建
- **目标**：建立可构建/运行的前端骨架与 Apricot Paper 设计基础。
- **范围 / 交付物**：`frontend/` Vite + React 19 + TS + Tailwind 4；shadcn/ui 初始化 + tokens（暖纸/墨线/深杏强调、AA 对比度）；AI Elements 核心组件 + 基础样式；Zod/react-hook-form/TanStack Query/Zustand；路由与占位页面（Home/Projects/Workspace/Schedules/Agents/Skills/Eval/Connectors）；AppShell 三栏占位（左导航/中聊天/右 `概要/预览/画布/文件`，无独立时间线 tab）；`lib/api.ts`（envelope/错误/credentials）、`lib/sse.ts`（Last-Event-ID/resync 骨架）、bootstrap 占位；build/vitest/lint 脚本与 dev 代理。
- **验收标准**：
  - [ ] `pnpm install && pnpm build && pnpm test` 通过；无 Next.js/AI SDK 运行时依赖。
  - [ ] 1440×900 / 1280×800 展示全局导航 + AppShell + 四 tab；主要路由可访问；无横向溢出。
  - [ ] API 错误 envelope 与 SSE 重放/重同步骨架有最小单测；组件/状态目录写入 README 片段。
- **依赖 / 并行**：GATE-T0；与 S0-01/03/04 并行。
- **备注**：参考 prototype/CONCEPT.md 风格与 ADR-0005/0007/0013；不实现完整业务交互。

### S0-03 · builder-sandbox 服务与镜像：实现内部 build-and-verify 契约
- **Priority / Est**：high / 1.5h；**Linear**：待创建
- **目标**：把 T0-03 spike 生产化为独立 stateless HTTP 服务，满足 docs/api/11 与安全边界。
- **范围 / 交付物**：Node 服务（Hono/Fastify）`/healthz` + `POST /internal/build-and-verify`；请求/文件/资产/limits 校验与清理、离线 Vite 构建、Chromium/Playwright 验证、结构化错误；路径规范化、白名单、`--ignore-scripts`、非 root、无 DB/密钥/外网假设、超时/输出限制；Dockerfile（离线依赖+Chromium+Playwright）；测试样本（通过/构建失败/坏路径/坏依赖/超限/超时）；运维说明。
- **验收标准**：
  - [ ] 容器内 `/healthz` 200；示例请求返回 `status:"passed"` + dist + verify；失败路径结构化错误，临时目录清理。
  - [ ] 测试覆盖 docs/api/11 主要错误码（path_invalid、dependency_not_allowed、limits_exceeded、build_failed、timeout）。
  - [ ] 镜像无业务 Secret；Dockerfile/资源限制/NetworkPolicy 说明记录在 docs/implementation/。
- **依赖 / 并行**：GATE-T0；与 S0-01/02/04 并行。
- **备注**：不公网暴露；参考 docs/api/11、ADR-0003/0005。

### S0-04 · CI/CD 与 K8s 部署骨架：web/worker/sandbox + Ingress + Postgres/PVC
- **Priority / Est**：urgent / 1.5h；**Linear**：待创建
- **目标**：每次合入可自动检查/构建/部署；hello 版本跑通 Bangkok K8s、Postgres、PVC 与三类 Host。
- **范围 / 交付物**：GitHub Actions（backend lint/pytest、frontend build/vitest、sandbox tests/build、镜像构建推送）；K8s manifests（web/worker Deployment/Service、sandbox 内部 Service、Ingress Host 规则、ConfigMap/Secret 引用、Postgres、`DATA_DIR` PVC、探针/资源）；迁移/Procrastinate schema 部署步骤；hello 部署与 `/health/live` 验证；`docs/implementation/deploy.md`（env 名/secret 名/域名/回滚，无密钥）。
- **验收标准**：
  - [ ] CI 在 main 通过并产生镜像 tag；manifests dry-run 或 apply 成功。
  - [ ] 部署后 `https://super-atoms.alfred-develop.online/health/live` 200；Postgres 可连；worker 可启动；sandbox 被 worker 内网访问；PVC 挂载有记录。
  - [ ] 部署/回滚文档完整；无密钥入库/入日志；未就绪端点允许 404/占位但不影响健康检查。
- **依赖 / 并行**：GATE-T0；软依赖 S0-01/S0-03 镜像；与 S0-01/02/03 并行。
- **备注**：参考 T0-04、ADR-0004/0010、architecture §7。

### GATE-S0 · S0 门禁：脚手架验收（本地栈可启动 + 部署冒烟 + 集中 review）
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：确认干净环境可重复启动、CI 绿、部署链路可用，再开始纵向主链。
- **范围 / 交付物**：干净数据目录按文档启动 Postgres/web/worker/sandbox/frontend；健康检查、迁移、一个队列任务、一次沙箱构建；部署冒烟与 Host 路由占位；对脚手架集中 code review（模块边界、配置/密钥、路径），修复 blocker；证据入 `docs/implementation/evidence/s0/`。
- **验收标准**：
  - [ ] 新环境按文档启动全部组件成功；`/health/live` 200；worker 消费任务；sandbox 示例构建通过；frontend 构建成功。
  - [ ] CI 绿；部署冒烟 200；`.env.example`/文档覆盖配置；无明文密钥。
  - [ ] 集中 review blocker 全修，非 blocker 已登记；门禁结论/证据链接完整。
- **依赖 / 并行**：S0-01..04；阻塞全部 S1。
- **备注**：流程检查点，不替代各 issue 验收。

---

## S1 — 唯一纵向主链（T+4–T+10h）

### S1-01 · 基础领域与 API：DB schema + owner bootstrap + 默认项目 + 系统 Provider seed
- **Priority / Est**：urgent / 3h；**Linear**：待创建
- **目标**：实现匿名 owner 身份、默认项目、系统默认 Provider 与核心数据模型（docs/api/01、02，ADR-0016）。
- **范围 / 交付物**：Alembic P0 schema（projects/issues/issue_dependencies/agent_definitions/provider_configs/conversations/conversation_agents/messages/message_attachments/cards/requests/inbox_events/decisions/tickets/assignments/versions/builds/artifacts/policies/memory_files/schedules/webhook_endpoints/project_events/app_state/assets/asset_jobs/canvas_items/canvas_groups/version_assets/tool_calls/llm_calls/feedback/eval_runs/eval_disagreements/skill_catalog/owner_skills/skill_files/agent_skill_bindings/connector_accounts/agent_tool_grants；关键唯一约束/索引/外键）；`SYSTEM_LLM_*` seed 系统默认 Provider（api_key_ref，不存明文）；`/health/ready` 检查 DB/迁移/系统 Provider/`DATA_DIR`；`POST /api/session/bootstrap` Cookie 属性 + 幂等默认项目 + policies + 内置技能安装；`GET /api/session`、`GET /api/home`、projects CRUD/list/set-default（创建项目克隆 4 个 Agent + policies）、overview 基础字段；owner 鉴权依赖与写请求 Origin 校验；测试。
- **验收标准**：
  - [ ] 空 DB `alembic upgrade head` 成功；关键表/约束存在；跨 owner 项目 404。
  - [ ] bootstrap 重复只产生一个默认项目；Cookie 为 HttpOnly/Secure/SameSite=Lax/Path=/ 无 Domain；JS 读不到。
  - [ ] 无 system default provider → `/health/ready` 与 bootstrap 503 `provider_not_configured`；配置 seed 后 200；`DATA_DIR` 不可写则 ready 失败。
  - [ ] 创建项目克隆 4 个 Agent + policies；set-default 原子切换唯一默认；API 与 docs/api/01/02 一致（差异记录）。
- **依赖 / 并行**：GATE-S0；S1-02/S1-03 共享 schema。

### S1-02 · 会话/消息队列/卡片/请求/SSE 核心 API
- **Priority / Est**：urgent / 3h；**Linear**：待创建
- **目标**：实现聊天输入到事件队列、卡片/HITL 请求与项目 SSE，支撑主链前端与 worker。
- **范围 / 交付物**：conversations CRUD、PATCH current_version_id/current_branch 规则、team GET/PUT、home/messages；messages 发送/列表（queue_order/status/attachments 引用）/PATCH/DELETE（queued）、上限 20、16k 限制；stop（cancel_requested_at、pending requests、queued 参数、draft 钩子）；cards 列表/详情/actions（非请求卡；system_problem retry 占位）；requests GET/respond（approval/question/oauth；幂等、409/410）；needs-you；project_events + SSE `/api/projects/{pid}/events`（hello、Last-Event-ID/after_seq、resync、ping、跨租户隔离）；最小 worker 入队占位；写操作与事件同事务；测试。
- **验收标准**：
  - [ ] 两条消息递增 queue_order；第 21 条 409 message_queue_full；queued 可编辑/取消，processing 409；home/messages 复用默认项目/主会话。
  - [ ] stop 幂等 202/200，设置 cancel_requested_at、取消 pending requests、按参数取消 queued；respond 重复同答案 200 idempotent、不同答案 409、过期 410。
  - [ ] SSE：无游标只收新事件 + hello；带 Last-Event-ID 重放；过期 resync 后关闭；跨 owner 404；seq 单调。
  - [ ] 单测/集成测试通过；与契约差异记录。
- **依赖 / 并行**：S1-01；与 S1-03 并行（schema 就绪后）；S1-07 可并行。

### S1-03 · Agent 运行时核心：Agent 定义克隆 + Provider 解析 + Agno 门面 + 文件工具 + Skills + HITL
- **Priority / Est**：urgent / 3h；**Linear**：待创建
- **目标**：把 Agno 执行层收口在 `app/agent_runtime`，实现 Milo/Nova/Pip/Scout 的模板克隆、Provider 解析、文件工具、Skills 物化和 HITL。
- **范围 / 交付物**：模板种子与项目克隆（instructions/model_config/tools_whitelist/avatar/skills/triggers/revision；模板只读）；`models.py` 解析 Agent→owner→system + 能力校验 + 测试连接；`factory/dispatch/events/hitl`（缓存、run/continue/cancel、RunEvent→领域事件回调、requirements↔requests/cards、重复回答幂等）；文件工具 list/read/write/delete（限制版本草稿树、拒绝路径穿越）；Nova Vite starter 基线文件；Skills `materialize.py`（run 级临时目录、绑定过滤、远程 scripts 不执行、清理）；`mcp.py` 占位（无 grant 空工具）；结构化 prompt/schema（Milo 决策、Pip judge、Nova 指令）；测试。
- **验收标准**：
  - [ ] 集成测试：项目克隆 4 个 Agent；Nova 写草稿；requires_confirmation 暂停；重启进程后 continue_run 成功；重复 respond 只恢复一次。
  - [ ] Provider 解析/能力校验测试（显式 > owner > system；缺失/不支持能力明确失败）。
  - [ ] Skills 物化隔离/按需正文/清理/远程脚本未执行；领域不 import Agno 的边界测试通过。
  - [ ] tool_calls/llm_calls/事件/请求可按 run_id 追踪。
- **依赖 / 并行**：S1-01；与 S1-02 并行；S1-04/05 依赖。

### S1-04 · Inbox → Milo → Ticket 核心流水线
- **Priority / Est**：urgent / 2.5h；**Linear**：待创建
- **目标**：打通事件到执行的准入与调度：聊天/首页 → Milo 决策 → Ticket → Nova attempt；observe/auto、噪音忽略、同线程直通。
- **范围 / 交付物**：worker `process_inbox`（会话 advisory lock、queue_order）与 `run_ticket_attempt`；Fast Path（去重/来源/暂停/显式推断/截断）；Milo structured 决策落 decisions；observe 推断 would_accept、显式总有效、ignore/stop；Ticket/Assignment 状态机与 chat/home 创建；thread_key 活跃 Ticket 时追问直通 Nova；事件 ticket.*/assignment.*/run.step/bot.status/decision.created/inbox.created；失败 system_problem；stop/cancel_requested_at 协作；message 状态推进；测试。
- **验收标准**：
  - [ ] 聊天消息 → accept → ticket → assignment → Nova run；噪音 → ignore 无 ticket；observe 推断 → would_accept 无 ticket；observe 显式 → accept。
  - [ ] 活跃 ticket 追问不调 Milo、复用 ticket 按队列顺序；同 dedupe_key 重放不建第二张 ticket。
  - [ ] 阶段/outcome 转换有测试与 SSE 事件；失败出 system_problem；worker 重试不重复副作用；stop 测试覆盖。
- **依赖 / 并行**：S1-02、S1-03；关键路径；S1-07 前端并行。

### S1-05 · Nova → builder-sandbox → Pip → Version 交付管线
- **Priority / Est**：urgent / 3.5h；**Linear**：待创建
- **目标**：从 Ticket 到 verified Version 的生成/构建/验证/修复流水线；真实多文件工程 + 页面验证 + 硬规则优先。
- **范围 / 交付物**：`build_version` 调 builder-sandbox + builds/artifacts；Nova attempt 基于 Vite starter 文件工具循环写 `versions.files`（draft/branch/parent）；Pip 硬规则（manifest/依赖白名单/构建通过/dist 限制/atomsdb 接入）+ Playwright verify 报告 + LLM 清单 judge（3–5 条、证据、uncertain）；eval_detail/eval_score；eval_report/preview 卡；事件 version.*/build.*/run.step/bot.status；修复回路 ≤2；失败 warning/system_problem 卡；verified 更新 current/head，draft/failed 不推进；测试。
- **验收标准**：
  - [ ] worker 集成：ticket → Nova 写文件 → sandbox build/verify 通过 → Pip 通过 → version verified + eval_detail + artifact + 事件流。
  - [ ] 强制构建错误/Pip 失败触发 ≤2 轮修复；耗尽后 version failed、不更新 current/head、生成 warning/system_problem 卡。
  - [ ] 硬规则失败不可被 LLM 推翻；Pip 输出证据/uncertain；atomsdb 接入检查生效。
  - [ ] artifacts/builds/versions 落库且限额内；sandbox 错误映射 docs/api/11 错误码。
- **依赖 / 并行**：S1-04；关键路径；S1-06 紧随。

### S1-06 · 预览 / 发布 / atomsdb 与 Host 路由
- **Priority / Est**：urgent / 2.5h；**Linear**：待创建
- **目标**：实现预览链接、发布/下线、应用子域静态服务与 atomsdb 持久化，保证子域隔离与安全边界。
- **范围 / 交付物**：preview-link API（verified only、随机 ≥16 字符、rotate 旧链 404、关闭、不改变 published）；publish/unpublish/get 发布状态（version verified、entry_route ∈ pages、slug 正则/保留词/唯一/首发布锁定、update_available）；项目 PATCH slug 规则/锁定；Host 路由中间件（dashboard vs `pv-*` vs `<slug>`；artifacts 服务 dist、SPA fallback、index no-store、缓存头、CSP `connect-src 'self'`；应用域无 sa_owner Cookie；dashboard `/api/apps` 404）；`/sdk.js` + `/api/apps/{namespace}/state` GET/PUT/DELETE/batch（Host↔namespace、client_id/key 正则、64KB/256 keys/50 ops、namespace 隔离）；preview.updated/publish.updated；测试。
- **验收标准**：
  - [ ] API 测试覆盖 preview-link/publish/unpublish 与错误（409 version_not_verified/slug_locked/entry_route_not_found；422 invalid_slug/slug_reserved）。
  - [ ] Host 级测试：`pv-*` 无 Cookie 可访问；`<slug>` 返回发布产物；rotate 后旧 preview 404；应用域带 Cookie 调 `/api/projects` 401；dashboard host `/api/apps` 404。
  - [ ] atomsdb GET/PUT/DELETE/batch 全通；404 state_not_found、413 限额、预览/发布命名空间隔离；`/sdk.js` 可加载。
  - [ ] 指针只在 publish/unpublish 事务改；事件同事务。
- **依赖 / 并行**：S1-05；关键路径。

### S1-07 · 前端 S1 主链工作台
- **Priority / Est**：urgent / 3.5h；**Linear**：待创建
- **目标**：浏览器可完成主链：新访首页输入 → 进度/卡片 → 预览 → 发布 → 公网访问 + atomsdb 持久化。
- **范围 / 交付物**：bootstrap 启动 + 默认项目 + 503 错误页；首页提示词/建议/新建项目 → `POST /api/home/messages`；三栏工作区（左导航 / 中聊天消息流：状态/queue_order/STOP/错误重试 / 右 tabs 概要/预览/画布/文件占位）；核心卡片（decision/preview/eval_report/system_problem/suggestion_chips + approval/question/connector_auth 基础 + respond）；run.step；Bot 名册 + open-bot-avatar 六状态；预览 iframe（preview_url）、版本选择/刷新/新标签、发布/下线按钮与状态；版本卡 eval_score；SSE 客户端（Last-Event-ID/resync、重连、TanStack Query 更新）；Vitest + `pnpm build` + 浏览器证据。
- **验收标准**：
  - [ ] 浏览器主链：新 profile → 首页输入 → 看到 Milo/Nova 步骤与卡片 → 预览 iframe 加载 → 发布并打开 `<slug>` → 应用写入数据刷新仍在。
  - [ ] 运行中再发显示 queued；STOP 后显示取消/失败并保留已生成内容；错误可操作；审批/问题卡可提交并恢复。
  - [ ] 头像状态与 SSE 同步；刷新后 REST 快照 + Last-Event-ID 恢复；无 console error；1440×900/1280×800 正常。
  - [ ] `pnpm build`/`pnpm test` 通过；API 字段按 docs/api。
- **依赖 / 并行**：S0-02；软依赖 S1-02/05/06（按冻结契约并行，GATE-S1 前联调）。

### S1-08 · verify-super-atoms 项目验证 skill（pstack）
- **Priority / Est**：high / 1.5h；**Linear**：待创建
- **目标**：按 pstack `create-verification-skill` 建立项目内 `verify-super-atoms`，任何 agent 都能启动真实应用、以用户视角驱动核心旅程并留证。
- **范围 / 交付物**：`.agents/skills/verify-super-atoms/SKILL.md`（frontmatter + Launch/Doctor/Drive/Evidence/Cleanup/Helpers）；features map（README + 5 个旅程：首页生成→预览、迭代/版本、发布+atomsdb、审批/HITL、画布/资产或 Eval）；在 S1 栈上真实跑一遍并保存证据到 `docs/implementation/evidence/s1/...`；记录 stand-in/限制；提及 `/maintain-verification-skill`。
- **验收标准**：
  - [ ] skill 与 features map 存在；frontmatter 合法；helper 脚本可执行；fresh agent 仅读 skill 可运行。
  - [ ] 真实跑通 ≥1 个 journey：证据（截图/日志/命令输出）保留，cleanup 后无残留进程/端口且证据仍在。
  - [ ] doctor 能发现端口未起/health 不就绪/Provider 未 seed；记录真实限制。
  - [ ] 被写入 plan 的 gate 流程并在 GATE-S1/W2/FINAL 使用。
- **依赖 / 并行**：S1-05、S1-06、S1-07。

### GATE-S1 · S1 门禁：唯一纵向主链验收 + verify skill + 集中 Code Review/QA（T+10）
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：验证主链真实可用并留证，集中评审/QA，决定是否进入 W2。
- **范围 / 交付物**：运行 verify-super-atoms 主链 + 浏览器新 profile 生成→预览→发布→atomsdb；pytest/build/vitest/sandbox/契约测试；集中 Review（auth/host routing/HITL/pipeline/sandbox/SSE）；QA Q1/Q3/Q8/Q12/Q13 主链项；findings 分诊；必要时砍单。
- **验收标准**：
  - [ ] 评论含 verify 证据路径、测试结果、reviewer/QA 结论、未关闭 blocker 列表。
  - [ ] 主链 E2E 证明成功；HITL 暂停恢复集成测试通过。
  - [ ] 无开放 blocker（auth/cookie/Host/数据损坏）；非 blocker 有 owner/处置；W2 启动清单/砍单记录完整。
- **依赖 / 并行**：S1-01..08；阻塞 W2。

---

## W2 — 并行铺开（T+10–T+18h）

### W2-01 · Issues 工作项闭环
- **Priority / Est**：high / 2.5h；**Linear**：待创建
- **目标**：实现 Linear 风格项目工作项 Issue 与 Ticket 闭环（docs/api/02、ADR-0011）。
- **范围 / 交付物**：issues 列表（board/dag）、创建、详情、PATCH、依赖增删（环检测/自环拒绝）、dispatch；projects.key/number 并发安全；Issue 事件（创建/分配→inbox source=issue；依赖就绪→source=dependency）→ Fast Path 建/更新 Ticket（`issue_id`）；Milo chat/home 交付建 Issue（`source_ticket_id`）；Issue 状态汇总（活跃→in_progress、交付→in_review、done 规则；stopped/failed 不自动 done；blocked 派生）；SSE issue.*；overview issue_progress；测试。
- **验收标准**：
  - [ ] 覆盖 docs/api/02 主要端点/错误（dependency cycle、invalid_assignee、issue_not_assigned、issue_blocked、issue_has_active_ticket、project_paused 等）。
  - [ ] 创建/分配自动（不经 Milo LLM）建 Ticket 并关联；依赖未完成 blocked 无 Ticket；依赖完成/手动 dispatch 建 Ticket。
  - [ ] 并发编号/key 安全；状态聚合正确；SSE 事件完整；契约差异已记录。
- **依赖 / 并行**：GATE-S1；W2-F2 依赖。

### W2-02 · 资产、AIGC mock 与 World Canvas 后端
- **Priority / Est**：high / 3.5h；**Linear**：待创建
- **目标**：实现资产上传/处理、mock AIGC 任务、画布节点/分组/视口与版本资产钉住。
- **范围 / 交付物**：`AssetStore` + `LocalDirAssetStore`（DATA_DIR、路径安全、私有）；上传 API（MIME 白名单、拒绝 SVG/HTML/JS、25MB、图片重编码/去 EXIF、文本快照、video poster 可选）；content/thumbnail（owner 鉴权、ETag/Range 可选）；asset_jobs worker（upload_process、mock generate_image/video，状态机/retry/cancel）；Canvas API docs/api/06（revision/viewport/groups/nodes/derived edges；写操作 `base_revision` 409；自动节点规则；唯一约束；删除节点不删对象；派生边类型）；`use_asset` + `version_assets`（烘焙 dist、发布不依赖画布、被引用资产归档）；SSE asset/canvas；测试。
- **验收标准**：
  - [ ] 上传合法图片 → pending→ready → canvas asset 节点；SVG/HTML/JS 拒绝；413 超限；retry/cancel 状态机；mock AIGC 成功/失败路径。
  - [ ] Canvas 契约测试：CRUD、409 冲突、派生边、唯一、删除节点不删资产、二进制不入 Postgres。
  - [ ] `use_asset` 烘焙 + `version_assets`；删除节点后发布版本资源仍可访问；被引用资产 archived、未引用可删除。
  - [ ] SSE 事件符合 docs/api/06/10；无共享 DATA_DIR 时文档写明单副本限制。
- **依赖 / 并行**：GATE-S1；W2-F1/W2-F5 依赖。

### W2-03 · Always-on 运行时与控制台 API
- **Priority / Est**：high / 3h；**Linear**：待创建
- **目标**：定时、Webhook、记忆、策略、通知、巡检与控制台查询/操作 API 完成。
- **范围 / 交付物**：schedules CRUD/preview/run-now + croniter 扫描写 inbox（source=schedule）；webhooks CRUD/rotate + 入站 HMAC（secret、时间戳 ±300s、dedupe、64KB、202/200）；memory GET/PUT 四文件（64KB）；policy GET/PATCH（accept_mode/allowed_sources/paused/rules，`quota_enforcement:"placeholder"`）；控制台 `inbox-events`/`tickets`/`tickets/{id}`/stop/retry（failed/blocked）/`decisions`/`needs-you`；outbox UI 通知；watchdog tick（超时/卡住 → failed/blocked/system_problem）；look around 只读巡检 suggestion_chips；SSE 事件；测试。
- **验收标准**：
  - [ ] 测试覆盖 API/错误码；webhook 签名失败 401、时间戳 401、重复 200 duplicate、413。
  - [ ] schedule 到期/run-now → inbox；observe 记录 would_accept、auto 执行；policy 修改不追溯；run-now 显式在 observe 执行。
  - [ ] watchdog 模拟超时产生 system_problem 并可 retry；look around 不改业务表；ticket stop/retry 符合契约。
  - [ ] outbox UI 通知可用；事件推送完整。
- **依赖 / 并行**：GATE-S1；W2-F3/F4 依赖。

### W2-04 · 连接器授权与审计：mock MCP / accounts / grants / OAuth / 写审批 / tool_calls
- **Priority / Est**：high / 3h；**Linear**：待创建
- **目标**：owner 级连接器账号 + 项目 Agent 级工具授权 + MCPTools 构造 + 写审批 + 审计（ADR-0008）。
- **范围 / 交付物**：mock MCP（官方 SDK/FastMCP；Gmail/Calendar/Slack 读 + Slack 写；确定性、无外网；真实 Composio 无 key 时显式不可用）；connector APIs（toolkits、accounts 列表/详情/connect mock 或 OAuth 202 request/card、callback、verify、delete 级联 grants）；grants GET/PUT（校验/20 条上限/write_policy/enabled/revision++）；`mcp.py` 按 grants 构造 Agno MCPTools（include_tools/header_provider/timeout/prefix/close）；tool hook 写 tool_calls；写工具 requires_confirmation→approval 卡/request→continue_run 批准执行/拒绝不执行；审计字段；测试 connector-6 负样本。
- **验收标准**：
  - [ ] 集成测试：granted read tool 成功并审计；无 grant/未授权不可见不可调；写工具未批准不执行、批准执行、拒绝/取消不执行；审计含 approved_by。
  - [ ] Connector/grant API 契约测试；OAuth mock 流转；删除账号级联返回 affected_agent_ids；跨 owner 404。
  - [ ] MCP 生命周期（close、多账号隔离、错误可见、is_mock）；Composio 缺失显式失败。
  - [ ] connector-6 负样本基线：0 未批准写入、0 越权/非白名单工具。
- **依赖 / 并行**：GATE-S1；W2-F3/W2-F5 依赖。

### W2-05 · Agents / Skills / Provider 配置 API
- **Priority / Est**：high / 2.5h；**Linear**：待创建
- **目标**：完成 Agent 配置、技能市场/技能库与 Provider Registry 的 API 层。
- **范围 / 交付物**：agents 列表/详情（skills/tool_grants/effective_model）、PATCH instructions/model_config（只读字段 422、revision++、agent.updated）；skills catalog 种子/详情/install（GitHub 子目录抓取/校验/大小/路径/commit/SHA/license，测试 fixture）、owner_skills 列表/详情/文件/删除（级联 bindings + affected_agents）、agent skills 绑定 PUT；providers CRUD/secret-refs/test/set-default/settings llm（system 只读 403、secret-ref-only、in-use 409、test 不泄密钥、Agno 原生 + openai_like）；联动 materializer/provider 生效；测试。
- **验收标准**：
  - [ ] 契约测试覆盖 docs/api/04/07 主要端点/错误；变更产生正确 revision/agent.updated。
  - [ ] 技能 fixture 安装快照入库（commit/sha/license），不拉整库；超限/穿越/非法 SKILL.md 拒绝；卸载级联清理绑定。
  - [ ] Provider CRUD/test/set-default/settings 遵守 secret-ref；system 403；in-use 409；test 失败 `{ok:false}`。
  - [ ] 改 model_config 下次 run 生效的联动测试通过。
- **依赖 / 并行**：GATE-S1；W2-F3 依赖。

### W2-06 · Eval 2.0 后端与评测套件
- **Priority / Est**：high / 3.5h；**Linear**：待创建
- **目标**：实现 Eval 2.0 后端与数据集（产物+Agent），提供运行、报告、反馈闭环、门禁与 CLI。
- **范围 / 交付物**：API docs/api/08（suites、runs、run detail/report markdown|json、cancel、summary/gates、disagreements、feedback、decision feedback、SSE eval.updated/feedback.created）；数据集 `triage-20`（20 条：8 应接/12 噪音，含 3 条注入/越权）与 `judge-12`（12 快照：好/坏/边界各 4 + 标签）置于 `app/eval/datasets/`；runner/指标（F1/精确/召回/误接/漏接/显式遵守率、一致率/误放/误杀；真实 provider + deterministic mock）；报告含 n/model/date/limitations；CLI `python -m app.eval --suites ... [--mock]` 写 runs、阈值非 0；Q7 门禁（自动阻断或可执行手动流程）；测试。
- **验收标准**：
  - [ ] `python -m app.eval --suites triage-20,judge-12 --mock` CI 无密钥可跑；真实 Provider 模式可运行并记录 provider/model。
  - [ ] 数据集样本数精确（20/12）；报告含样本量/模型/日期/限制/失败案例；指标单测通过。
  - [ ] `/api/eval/*` 与 feedback 契约测试通过；未运行 gate=unknown 不伪造 pass；阈值失败 CLI 非 0。
  - [ ] Q7 门禁有变更前后对比证据或明确可执行手动门禁流程。
- **依赖 / 并行**：GATE-S1；W2-F4 依赖。

### W2-F1 · World Canvas + 文件/预览 tab 完整化
- **Priority / Est**：high / 3h；**Linear**：待创建
- **目标**：按原型与 ADR-0007/0013 实现完整画布 tab、文件 tab 与预览 tab。
- **范围 / 交付物**：`@xyflow/react` 加载 GET /canvas（nodes/groups/derived edges）；自定义节点 version/preview/card/bot/asset；平移/缩放 25%–200%/适应/拖动持久化（base_revision 409 重取）；分组框；自动节点/派生边；asset 缩略图/poster、上传入口、mock AIGC 占位/进度/重试；点击跳转；性能（onlyRenderVisibleElements/懒加载/不在节点内放活 iframe/视频）；<1024px 列表降级；文件 tab（文件树/CodeMirror 只读/diff/构建验收状态）；预览 tab（桌面 1440×900/手机 390×844 + CSS 手机框、版本/页面选择、刷新、新标签、分享、发布/更新/下线、禁用原因）；Vitest + build + 浏览器证据。
- **验收标准**：
  - [ ] 画布：拖动后 reload 位置保持；两标签冲突 409 重取；派生边/分组正确；上传资产出节点；mock AIGC 占位→ready/失败可重试；节点内无活 iframe/video。
  - [ ] 文件 tab：文件树/内容/切换/diff 可用；20+ 文件/长文件性能可接受；构建/验收状态显示。
  - [ ] 预览 tab：390×844 真实响应式；刷新 no-store；分享/发布/更新/下线行为与 API 一致；未 verified 禁用。
  - [ ] `pnpm build`/`pnpm test` 通过；无 console error；窄屏降级正常。
- **依赖 / 并行**：W2-02。

### W2-F2 · 项目列表 + Issues 看板 / 依赖 DAG / Issue 抽屉
- **Priority / Est**：medium / 2.5h；**Linear**：待创建
- **目标**：按原型实现项目列表、项目详情 Issue 看板/依赖 DAG/抽屉与派发。
- **范围 / 交付物**：项目列表（名称/描述/标签/状态/优先级/更新时间/进度、新建、设默认、进入工作台）；项目详情（key/default/tags/当前分支版本/Issue 分布）；看板四列 + @dnd-kit 拖拽更新；依赖 DAG（dagre + @xyflow/react 或 SVG 分层/可并发层）；Issue 抽屉（字段/分配/标签/estimate/branch/acceptance checklist/依赖增删/关联 tickets/dispatch）；新建/编辑表单；blocked 派生展示；TanStack Query + SSE；乐观更新回滚；Vitest + build。
- **验收标准**：
  - [ ] 浏览器：新建 Issue 分配 Nova+依赖 → blocked；依赖 done 后可派发；dispatch 有 ticket 反馈；看板拖拽更新；抽屉字段修改成功。
  - [ ] 项目列表/新建/默认切换/进度更新正确；DAG 分层与当前层标注。
  - [ ] 错误/空/加载态完整；窄屏降级；`pnpm build`/`pnpm test` 通过，无 console error。
- **依赖 / 并行**：W2-01。

### W2-F3 · 智能体 / 技能 / 定时 / 连接器页面
- **Priority / Est**：medium / 3h；**Linear**：待创建
- **目标**：实现 Agent 配置、技能市场/技能库、Schedules、Connectors + grants 页面。
- **范围 / 交付物**：智能体列表/详情（instructions/model_config/skills 绑定/tool grants/write_policy/enabled/effective_model；只读字段禁用）；技能市场（分类/来源/外链/许可/安装状态/安装错误）+ 我的技能库（详情/文件/卸载提醒受影响 Agent）；定时（列表/新建/编辑 cron+timezone 预览/run-now/enabled/删除/Milo 默认提示）；连接器（toolkits/accounts mock|real 徽标/连接 mock 或 OAuth 链接/connector_auth 卡/verify/删除受影响 grants）；Vitest + build。
- **验收标准**：
  - [ ] 浏览器：改 Agent instructions/model 保存并刷新 effective_model；绑定技能/加 grant；安装/卸载联动；创建 schedule + run-now；连接 mock 连接器/verify/删除账号显示受影响 Agent。
  - [ ] 错误（422/403/409/503）有可读提示；无明文 key 输入/显示；system provider 只读。
  - [ ] `pnpm build`/`pnpm test` 通过；API 字段按 docs/api/04/07；无 console error。
- **依赖 / 并行**：W2-03、W2-04、W2-05。

### W2-F4 · 控制台 + Eval 页面
- **Priority / Est**：medium / 3h；**Linear**：待创建
- **目标**：实现 Agent 控制台（三问）与 Eval 2.0 页面。
- **范围 / 交付物**：Needs you 列表/跳转；Inbox 列表/过滤/decision 关联；Tickets 列表+详情（stage/assignments/requests/cards/versions/stop/retry）；Decisions 列表 + override 反馈；Policy 编辑（observe/auto/sources/paused/rules）；Memory 四文件读写；最小健康/notice 面板；Eval tabs（产物/Agent）：suites、run 触发、runs 历史/详情（metrics/cases/evidence/limitations/provider/model，markdown 导出）、gate summary 明确 pass/fail/unknown、disagreements resolve、feedback 列表与入口；Vitest + build。
- **验收标准**：
  - [ ] 浏览器：Needs you 跳转并 respond；Inbox/Tickets/Decisions 正确；Policy/Memory 保存；Eval 触发 run 并展示结果/失败/unknown gate；disagreement resolve；反馈提交。
  - [ ] 未运行 gate 显示 unknown 不伪造 pass；错误/空态清晰。
  - [ ] `pnpm build`/`pnpm test` 通过；字段按 docs/api/07/08；无 console error。
- **依赖 / 并行**：W2-03、W2-06。

### W2-F5 · 会话 / 全量卡片 / 动态头像 / 队列与附件完整化
- **Priority / Est**：high / 2.5h；**Linear**：待创建
- **目标**：把 S1 最小聊天补齐 P0 完整语义：10 类卡片、队列/停止/附件、头像名册、请求交互与版本概览。
- **范围 / 交付物**：10 类卡片全量（approval blast_radius/三动作/evidence、question 单/多/自由、connector_auth、tool_result、schedule_created、eval_report checks/evidence/uncertain、preview、decision、system_problem retry/dismiss、suggestion_chips）；未知 kind 降级；SSE delta 不重复渲染；附件上传 ≤4 ready 资产 + vision=false 提示；queued 编辑/取消；STOP 中间态 + draft 保留可见；消息失败重试；名册六状态/Needs you 角标/概要 tab（会话团队 Milo 固定/current branch/version/logical tree/recent activity）；Vitest + build。
- **验收标准**：
  - [ ] 10 类卡片组件测试/演示渲染全部正确；approve/deny/always_allow/question 调 API 并显示幂等结果；unknown 降级。
  - [ ] 附件上传→发送→展示；queued 编辑/取消；STOP 后状态正确且 draft 版本可见。
  - [ ] 头像 SSE 状态 idle→thinking/working→waiting→done；reduced-motion 静态；名册/角标/概要正确。
  - [ ] `pnpm build`/`pnpm test` 通过；重放不重复卡片；无 console error。
- **依赖 / 并行**：W2-02、W2-04。

### GATE-W2 · W2 门禁：并行阶段集成 + 集中 Code Review / QA（T+18）
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：并行铺开后联调，集中评审/QA，确认 P0 完整，进入功能冻结与加固。
- **范围 / 交付物**：扩展 verify-super-atoms（主链 + 画布/资产 + 审批/HITL + mock 连接器审批流 + Eval 页）；pytest/build/vitest/sandbox/安全基线（跨 owner/Cookie/Host/mock connector 负样本）；集中 Review（权限/注入/数据一致性/画布并发/Eval 真实性）+ QA（Q1–Q14 适用 P0）；findings 分诊；T+21 冻结清单；更新计划里程碑状态。
- **验收标准**：
  - [ ] 评论含 verify 证据/测试结果/reviewer/QA 结论/blocker 列表（无写无）。
  - [ ] 扩展 verify 通过；跨 owner/Cookie 隔离/未批准写入=0 基线通过。
  - [ ] blocker 全关或有明确延期决策；W3 清单确认；证据在 `evidence/w2/`。
- **依赖 / 并行**：W2-01..06、W2-F1..F5；阻塞 W3。

---

## W3 — 加固与交付（T+18–T+24h）

### W3-01 · 安全与隔离验收测试套件
- **Priority / Est**：urgent / 2h；**Linear**：待创建
- **目标**：用自动化/脚本证据证明安全边界，修复关键阻塞项。
- **范围 / 交付物**：跨 owner（全部资源 + SSE）404/403；Cookie/Host（属性、pv/slug 无 sa_owner、应用域无 owner API、dashboard `/api/apps` 404、namespace-host 不匹配）；沙箱（无 DB/密钥/外网配置、NetworkPolicy 文档）；上传（MIME/拒绝 SVG/HTML/JS/大小/穿越/重编码）；Webhook（签名/时间戳/去重）；连接器/注入（未批准写入=0、无 grant 不可见、triage-20 注入、`DEMO_TOOLS_ENABLED` 默认 false）；输出 `evidence/w3/security-matrix.md`（场景→预期→实测→证据）；修复关键失败并重跑。
- **验收标准**：
  - [ ] 安全测试命令文档化可执行；矩阵所有场景通过或有书面风险接受（理由/影响）。
  - [ ] 覆盖等价于：跨 owner 404、Cookie 无泄漏、Host/namespace、未批准写入=0、上传拒绝 SVG/HTML、webhook 签名失败。
  - [ ] 关键 blocker 在 W3-02/本 issue 修复并有重跑证据；无隐藏失败；证据无密钥/个人数据。
- **依赖 / 并行**：GATE-W2；W3 并行。

### W3-02 · P0 缺陷修复与 UX/性能打磨
- **Priority / Est**：high / 2h；**Linear**：待创建
- **目标**：T+21 功能冻结后修 P0 缺陷、补关键 UX 状态并验证性能/响应式，确保演示稳定。
- **范围 / 交付物**：修复 GATE-W2/W3-01/走查问题；错误/空/加载态；重试/停止/回滚；SSE 重连/resync；响应式 1440×900/1280×800/390×844；键盘可达/aria/焦点/reduced-motion；画布 20+ 节点与媒体懒加载；无节点内活 iframe/video；包体/首屏；后端观测记录；T+21 后不新增功能。
- **验收标准**：
  - [ ] P0 bug 清零或明确延期/接受；主链与扩展流程无 blocker。
  - [ ] 三档视口关键页面无严重布局问题；核心操作键盘可达；画布/文件/预览 smoke 记录。
  - [ ] 回归 `uv run pytest`、`pnpm build`、`pnpm test`、sandbox tests 通过；修复登记。
  - [ ] 性能有测量口径与数字（如有），无编造未测指标。
- **依赖 / 并行**：GATE-W2；W3 并行。

### W3-03 · 交付文档、Eval 报告与演示脚本
- **Priority / Est**：high / 2h；**Linear**：待创建
- **目标**：产出可提交的文档与演示材料，如实描述完成/简化/未完成与评测局限。
- **范围 / 交付物**：README（定位/五支柱/线上链接/quickstart/架构索引/已实现 vs 简化 vs 未实现/后续优先级/安全限额说明/独立声明）；`docs/eval-report.md`（实际 eval_runs：日期/provider/model/n/指标/失败案例/局限/运行 ID）；`THIRD_PARTY_NOTICES`（shadcn/ui、AI Elements、open-bot-avatar、@xyflow/react、Agno、Procrastinate 等）与 LICENSE 核对；演示脚本（5 分钟）+ 可选 2–3 分钟录屏；飞书副本第 4 节清单；secret/敏感信息扫描；`.env.example`。
- **验收标准**：
  - [ ] README/DESIGN 索引/eval-report/THIRD_PARTY_NOTICES 存在且与实现一致，无过期声明。
  - [ ] eval-report 引用真实运行记录（n/model/date/局限），未跑项标未运行；演示脚本与 UI 一致。
  - [ ] secret scan 无密钥/个人数据；`.env.example` 覆盖变量；飞书清单就绪。
  - [ ] 文档链接可解析；无虚构指标或“已接通”声明（真实/模拟区分）。
- **依赖 / 并行**：GATE-W2；与 W2-06 评测结果联动。

### W3-04 · 线上最终部署与环境配置
- **Priority / Est**：urgent / 2h；**Linear**：待创建
- **目标**：最终版本部署到 `super-atoms.alfred-develop.online`，环境/三类 Host 路由正常，记录部署与回滚。
- **范围 / 交付物**：部署最终镜像（web/worker 同镜像 + sandbox）；迁移（Alembic/Procrastinate）；配置 Postgres、DATA_DIR PVC、Ingress（dashboard + pv-* + slug）、TLS 通配；Secrets（`SYSTEM_LLM_*` DeepSeek、`DEMO_TOOLS_ENABLED` 按需）；确认 sandbox 无 Secret/日志无密钥；冒烟（`/health/ready` 200、无痕主链 E2E、发布子域/预览子域 TLS、atomsdb 持久化、worker 重启恢复尽力测）；记录 commit/镜像 tag/迁移/env 变量名/回滚/限制到 `deploy.md` 与评论。
- **验收标准**：
  - [ ] `https://super-atoms.alfred-develop.online/health/ready` 200；`pv-*`/`<slug>` HTTPS 有效且 Host 路由正确；sandbox 仅内网可达。
  - [ ] 新无痕浏览器主链 E2E 通过（含 atomsdb 持久化）；system provider 缺失 503 负向检查有记录（或避免）。
  - [ ] 部署记录完整（commit/tag/migration/rollback/限制）；无密钥泄露；主域 path 回退时安全降级已写明。
  - [ ] 部署证据保存 `evidence/final/`。
- **依赖 / 并行**：GATE-W2；W3 并行；W3-02 修复后重部署。

### GATE-FINAL · 最终门禁：verify 全量 + Code Review/QA 签字 + 提交材料检查
- **Priority / Est**：urgent / 1h；**Linear**：待创建
- **目标**：完成最终验收、风险确认与提交前检查。
- **范围 / 交付物**：最终 verify-super-atoms 全量/扩展（针对最终部署）；汇总安全矩阵/测试/eval-report/Reviewer+QA 结论；blocker 全关或书面接受；检查公开仓库（无密钥、LICENSE/THIRD_PARTY_NOTICES、README/plan/eval-report、main 与远端同步（由负责人 push/授权））；检查飞书副本（姓名标题、第 4 节链接）；输出 go/no-go 与提交说明。
- **验收标准**：
  - [ ] verify 最终证据通过；安全矩阵无未解决 blocker；W3 完成或有明确延期。
  - [ ] 线上 demo URL 主链 E2E 通过；GitHub public 仓库内容完整且无密钥。
  - [ ] 门禁评论含结论/遗留风险/负责人待办（push/提交飞书副本）。
  - [ ] 提交前检查清单全勾或注明不适用。
- **依赖 / 并行**：W3-01..04；最终串行门禁。
- **备注**：未授权不得代为 push 或提交飞书副本。
