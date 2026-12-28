# Super Atoms — 实施计划（Implementation Plan）

> **状态**：v1.0 · 2026-12-28 · 实施规划基线（尚未开始运行时实现；等负责人批准后进入 T0）。  
> **输入**：`docs/proposal.md` v0.5、`docs/architecture/` v1.4、`docs/adr/` ADR-0001–0016、`docs/api/` v1.0、`prototype/` v03。  
> **完整切片清单与验收**：[`issues.md`](issues.md)（38 个切片，含 Goal / Scope / Acceptance / 依赖 / 并行标记）。  
> **DAG 与并行波次**：见本文 §6 与本目录 [README](README.md)。  
> **跟踪状态（2026-12-28）**：Linear 工作区免费版 issue 配额已满（275/250），仅创建 **ALF-353（T0-01）** 与 **ALF-354（T0-02）**；负责人选择 **GitHub Issues** 作为其余 36 个切片的跟踪方式，已全部导入 [AlfredChaos/super-atoms Issues](https://github.com/AlfredChaos/super-atoms/issues)（#1–#36，映射见附录 A）。  
> **T0 门禁（2026-12-28）**：GATE-T0 已完成并通过（6/6 PASS，无回退触发），契约冻结清单与汇总见 [`spike-report.md`](spike-report.md)。  
> **约束**：24 小时墙钟硬上限（T0 = 施工开始时刻）；AI coding 并行；设计不保守，但验收与门禁证据不能省。  
> **执行终态（2026-12-28）**：本计划已执行完毕；生产站点 `https://super-atoms.alfred-develop.online` 运行 `main@741543e`（[`deploy.md`](deploy.md) §17；前置 `4580a4c` §16），仓库 `main`/`origin/main` 为 `d000458`（仅合并部署记录，代码与 `741543e` 相同）。LLM Provider 由 owner item 137 选定为 `opencode-go-gmail`（`openai_like` / `deepseek-v4.1-flash`，#43 / `03b0701`）；真实 LLM 线上主链 E2E 已于 2026-12-28 在生产 `4580a4c` 通过一次（#52：[`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)：`你好` 闲聊 + Nova→Pip 276.6s → V1 `已验证` 10/10 → 预览/发布/atomsdb 持久；D2/D3 通过）。#50/#51（D1/D2/D3）随 `4580a4c`、#53 活动卡文案随 `741543e` 部署，#47 watchdog 1800s 与 Nova 提示预算收紧。最终门禁结论 **GO（带残余风险）** 与剩余未验证项（真实 Composio、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级线上、真实 LLM Eval 套件/`planned` 套件）见 [`gate-final.md`](gate-final.md) §9；本文 §1–§8 保留原规划与历史过程，**附录 A 的状态列为导入时快照（后续已推进，最终状态以 gate-final.md 与 deploy.md 为准）**。

---

## 0. TL;DR

- **五阶段**：`T0` 2h spikes → `S0` 2h 脚手架 → `S1` 6h 唯一纵向主链（截至 T+10）→ `W2` 8h 并行铺开（T+10→T+18）→ `W3` 6h 加固与交付（T+18→T+24）。每个阶段末尾有一个**门禁 issue**（GATE-T0 / S0 / S1 / W2 / FINAL）。
- **38 个切片**：6 个 T0 spike + 4 个 S0 脚手架 + 7 个 S1 主链切片 + `verify-super-atoms` 验证 skill + 6 个 W2 后端 + 5 个 W2 前端 + 4 个 W3 收尾 + 5 个门禁。
- **主链唯一**：`bootstrap → home/chat → Inbox → Milo → Ticket → Nova（文件工具）→ builder-sandbox 构建 → Pip（硬规则 + Playwright + LLM 清单）→ Version → 预览 → 发布 → atomsdb 持久化`。S1 不通过，不进入 W2。
- **关键路径**：T0-01/T0-03/T0-04 → GATE-T0 → S0-01/S0-03/S0-04 → GATE-S0 → S1-01 → S1-03 → S1-04 → S1-05 → S1-06 → S1-08 → GATE-S1 → W2 最长链（W2-02/W2-06/W2-F1）→ GATE-W2 → W3-04 → GATE-FINAL。
- **并行前沿**：T0 六路并行；S0 四路并行；S1 后端管道 + 前端 S1 工作台并行；W2 十一项并行（6 后端 + 5 前端，按契约解耦）；W3 四路并行。
- **编排方式（灵活）**：单个 issue **只需实现到满足其验收标准 + 必要自测**，不做逐 issue 的 build→review→PR→QA 全流程；**集中 Code Review / QA 只在 5 个里程碑门禁跑**。合并走短路径，不额外加流程负担（详见 §3）。
- **验证脚手架**：S1-08 按 pstack `create-verification-skill` 生成项目内 **`verify-super-atoms`** skill；从 GATE-S1 起每个门禁都用它驱动真实应用留证。
- **下一步（批准后立即）**：并行启动 T0-01（Agno HITL）、T0-03（sandbox）、T0-04（K8s/TLS）三条关键路径 spike，同时启动 T0-02/T0-05/T0-06；2 小时后 GATE-T0 冻结契约。

---

## 1. 目标与约束（从已冻结基线继承）

| 维度 | 约束 / 目标 | 来源 |
|---|---|---|
| 时间 | 24h 墙钟（48h 提交窗口内）；**T0 必须 ≤2h**；T+10 主链必须通；T+21 功能冻结 | proposal §10、architecture §2.1 |
| 交付 | 线上可测试链接 + public GitHub 源码 + README/DESIGN + 飞书副本第 4 节 | proposal §1 |
| 形态 | **Python 单服务**（FastAPI + Agno SDK/AgentOS 机制 + 同镜像 Procrastinate worker）+ PostgreSQL + stateless `builder-sandbox` + React 19 SPA | ADR-0001/0002/0003/0005 |
| 生成 | Vite + React + TS + Tailwind 多文件工程；依赖白名单；构建 + Playwright 页面验证；修复 ≤2 轮；修复测试与构建/验收证据不可省 | ADR-0003 |
| 发布 | dashboard `super-atoms.alfred-develop.online`；预览 `pv-<slug>...`；发布 `<slug>...`；单级通配子域隔离 | ADR-0004/0015 |
| 数据 | 领域表真相 + Agno 运行表真相；`run_id/session_id/requirement_id` 关联；**domain 不 import Agno** | ADR-0002、architecture §5.6 |
| 身份 | 匿名 owner `sa_owner` Cookie（HttpOnly/Secure/SameSite=Lax/无 Domain）；无登录；首访 bootstrap；系统默认 Provider | ADR-0016 |
| 安全 | 跨 owner 全 404；应用子域不读 dashboard Cookie；沙箱无 DB/密钥/外网；连接器默认拒绝 + 写审批 | architecture §8.2、ADR-0008 |
| 配置后置 | Composio 真实 key/OAuth、真实 AIGC、owner 自定义 key 在验收阶段补；开发期 mock 必须标 `is_mock`，不得写成真实接通 | proposal §12、ADR-0010/0016 |
| 限额 | 预算/限流/并发硬限制**仅占位不执行**；保留字段/设置入口/记账；风险已接受并写入文档 | proposal §12、ADR-0016 |
| 范围 | P0 全量、P1 有余量再说、P2 只写文档；用户自定义 Agent 最小形态为 P1 | proposal §9、ADR-0002 |

**目标 150 分的关键抓手**（用于指导 issue 优先级与门禁）：真实 Agent loop / HITL / Skills / MCP grants、多文件构建与页面验证、World Canvas + 资产、Eval 2.0 双层评测、Always-on 运行时、子域隔离与匿名首访。

---

## 2. 阶段与里程碑（T0 → S0 → S1 → W2 → W3）

| 阶段 | 时间盒 | 目标 | 出口（Gate） | 并发面 | 失败/回退 |
|---|---|---|---|---|---|
| **T0** Spikes + 契约冻结 | T0–T+2h | 用可丢弃 spike 验证 6 个高风险集成点；冻结 API/DB/SSE/card/run↔ticket/Provider/Host/启动脚本 | **GATE-T0**：全部 spike 有证据或书面回退，契约冻结清单勾选 | 6 路（T0-01..06） | 每项有预置回退（见 §4.3）；不一致项在 gate 记录 |
| **S0** 脚手架 | T+2–T+4h | FastAPI+DB+Procrastinate 骨架；前端 Vite+React 19+AppShell；`builder-sandbox` 服务；CI/CD+K8s 冒烟 | **GATE-S0**：干净环境可启动所有组件 + 部署冒烟 + 集中 review | 4 路（S0-01..04） | 沙箱/部署未就绪不阻塞前端；按 T0 回退 |
| **S1** 唯一纵向主链 | T+4–T+10h | 一条真实可演示主链：匿名首访→首页提示→Milo→Nova→构建→Pip→版本→预览→发布→atomsdb | **GATE-S1（T+10）**：verify-super-atoms 主链通过 + 集中 review/QA；无 blocker | 后端关键链（S1-01→03→04→05→06）+ 前端 S1-07 并行 + verify skill | 按 proposal §10.2 砍单；主链不过不进入 W2 |
| **W2** 并行铺开 | T+10–T+18h | 补齐 P0：Issues、Canvas/资产、Always-on、连接器/grants、配置/技能、Eval 2.0、前端完整页面 | **GATE-W2（T+18）**：扩展 verify + 安全基线 + 集中 Code Review/QA；功能冻结范围确认 | 11 路（后端 6 + 前端 5）+ 前置依赖 | 未完成项明确 deferred；功能冻结 T+21 |
| **W3** 加固与交付 | T+18–T+24h | 安全/隔离测试、P0 bugfix、UX/性能打磨、最终部署、文档/Eval 报告/演示脚本 | **GATE-FINAL**：verify 全量 + review/QA 签字 + 提交材料检查 | 4 路（W3-01..04） | T+21 冻结功能；T+24 提交 |

### 2.1 时间线检查点

| 时间点 | 检查点 | 必须成立的事 |
|---|---|---|
| **T+2h** | GATE-T0 | Spikes 有报告；契约冻结；回退决定明确 |
| **T+4h** | GATE-S0 | 本地栈/部署 hello 跑通；CI 绿；sandbox 契约可用 |
| **T+10h** | GATE-S1 | 主链 E2E 可用；verify-super-atoms 已建立并证明过一次；无 blocker |
| **T+18h** | GATE-W2 | P0 功能完整；扩展 verify + 安全基线；集中 review/QA 完成 |
| **T+21h** | 功能冻结 | 不再加功能，只修 bug/文档/部署 |
| **T+24h** | GATE-FINAL | 线上演示、安全矩阵、文档、飞书提交清单完成 |

---

## 3. 切片原则与编排工作流

### 3.1 切分原则

1. **契约先行**：T0-GATE 后 `docs/api/*` 是冻结契约；任何路径/字段/枚举变更须改 API 文档 + 通知受影响 issue（小变更可在 issue 评论记录；破坏性变更回 ADR）。
2. **纵向可验收**：每个 issue 都以用户/系统可观察结果验收（API 测试、UI journey、命令输出、DB 行、事件），不以“写了代码”算完成。
3. **按领域/文件归属拆分**：每个 issue 明确拥有的目录/文件范围，避免并行冲突（见 §3.4）。
4. **硬依赖进 Linear，软依赖只标注**：真正阻止开工的写 `blocked-by`；只需契约对齐、可并行开发的写“软依赖”（如前端按冻结 API 先写，后端完成后联调）。
5. **默认 1 个切片 ≤ 一个 worker 2–4 小时的产出**；超过 4h 的切片必须能再拆（或明确由同一 owner 连续完成）。
6. **不写“接线/回声”式验收**：测试覆盖行为与失败路径；不以仅编译通过作为核心验收。

### 3.2 单 issue 快车道（不做逐 issue 全流程）

- **实现者**：领取 issue → 在 Orca worktree/短分支实现 → 运行该 issue 的验收命令/自测 → 提交/合并到 `main`（CI 绿即可）。
- **不要求**每个 issue 单独开 Review bot / QA bot / 演示文档；**合并门禁从简**：CI 绿 + issue 验收清单勾选 + 证据贴 issue 评论。
- **例外**：安全/权限/沙箱/迁移类改动若遇到不确定，可请求一次快速 review 或直接等到最近的门禁集中处理。
- **记录**：每个 issue 结束时在 Linear（或 issues.md/issue 评论）贴：提交/分支、验收命令输出、已知缺口/未做。

### 3.3 里程碑门禁（集中 Code Review / QA）

每个 GATE issue 由 Conductor 组织，**只在这一层运行完整流程**：

1. **verify-super-atoms**：启动/doctor/驱动核心 journey/证据/清理（从 GATE-S1 起使用）。
2. **自动检查**：后端 pytest、前端 build+vitest、sandbox tests、契约测试；安全矩阵（从 W3-01 起变为必需）。
3. **集中 Code Review**：Reviewer 聚焦本阶段新增/改动的高风险模块（auth/Host/HITL/连接器 grants/沙箱调用/数据一致性/提示注入），输出 blocker / should-fix / defer。
4. **集中 QA**：QA 按 `docs/architecture/06 §10.2` 的质量场景（Q1–Q14）做阶段适用项；输出 PASS / PASS WITH RISK / FAIL。
5. **分诊**：blocker 立即修并重跑；should-fix 在下一阶段 issue 或 W3 修；defer 记录 owner 与到期；零发现不建 issue。
6. **Go/No-Go**：门禁评论记录结论、证据路径、砍单/延期决定；未过门禁不进入下一阶段（除非明确声明降级路径）。

### 3.4 文件/模块所有权与冲突防止

- `S0-01` 固定目录布局与模块边界（见 §5.0）；`S1-01` 拥有初始 Alembic 迁移；后续 migration 各自新增文件（时间戳前缀），不修改他人已合并迁移。
- API 路由按 domain 分文件（`app/api/routers/<domain>.py`）；共享 `app/api/deps.py`、`app/core/*` 只由 S0-01/S1-01 owner 维护；如新增共享 helper，先小 PR/提交并在 issue 评论说明。
- 前端共享壳层（`frontend/src/app/`、`AppShell`、`lib/api.ts`、`lib/sse.ts`、CardRegistry 基础）由 S0-02 / S1-07 建立；W2-F* 各自新增 feature 目录（`features/canvas`、`features/issues`、`features/agents`、`features/console`、`features/chat`），只读共享壳层，避免多人同时改同一文件。
- 并行 issue 若必须改同一文件：先约定顺序/靠后 rebase，或合并给同一 owner 顺序完成。
- 共享事件枚举、卡片 payload schema、Provider/Agent 类型由 S1-01/S1-03 固定；变更须同步 `docs/api/`。

### 3.5 Definition of Done（每个切片）

- [ ] issue 验收清单逐项可验证（命令/输出/截图/测试）。
- [ ] 相关单测/契约测试通过；CI 绿。
- [ ] 契约变更（如有）已更新 `docs/api/` 或 ADR 注记。
- [ ] 无密钥/无敏感信息进入仓库或日志；mock 标记正确。
- [ ] issue 评论记录：分支/提交、验收命令/证据、已知限制。

---

## 4. T0 — Spikes 与契约冻结（0–2h）

### 4.1 T0 切片

| ID | 主题 | 优先级 | 关键验收（详见 issues.md） | 回退 |
|---|---|---|---|---|
| **T0-01** | Agno 运行时 spike：AgentOS 共存 / HITL 跨重启 / structured output / Skills 物化 / 动态 Agent / 迁移共存 | urgent | 杀进程重启后 `continue_run` 成功；重复回答幂等；DeepSeek `output_schema`；Skills 目录注入 + 按需正文；pin `agno>=3.3.6,<3.4` | HITL 失败 → SDK-only 自管 requirements；AgentOS 不适配 → 仅用 SDK 执行层，`agent_runtime` 契约不变 |
| **T0-02** | Procrastinate + Alembic spike：任务/锁/重试/周期扫描/迁移共存 | high | 任务执行、重试、周期触发、重复投递幂等；`python -m app.worker`；迁移共存 | 退回 `FOR UPDATE SKIP LOCKED` 轻量 worker |
| **T0-03** | builder-sandbox spike：离线 Vite 构建 + Playwright 验证 + stateless HTTP | urgent | 示例工程离线 build+verify 通过；坏路径/依赖/超时结构化失败；耗时与体积实测 | 静态多文件无构建；或 worker 内无密钥子进程构建 |
| **T0-04** | Bangkok 基建 spike：K8s/Postgres/PVC/单级通配 TLS/Host 路由 | urgent | 主域 + 发布类 + 预览类 Host HTTPS 可达且路由不同；PVC/DB 可用性记录 | 主域 `/s/<slug>` + iframe sandbox（安全降级，文档写明） |
| **T0-05** | Provider Registry + mock MCP + 本地资产存储 spike | high | 解析矩阵（agent/owner/system/missing）；mock MCP `tools/list`/`tools/call`/hook/close；AssetStore 路径安全/MIME 拒绝 | 固定 DeepSeek 适配（接口不变）；mock MCP 兜底 |
| **T0-06** | 前端开源栈 spike：AI Elements / @xyflow/react / open-bot-avatar / CodeMirror / SSE | high | `pnpm build/test` 通过且无 Next/AI SDK 运行时依赖；组件/画布/头像/diff/SSE 样例与版本 pin | AI Elements → assistant-ui external store 或自建极简组件；画布 → 列表视图 |
| **GATE-T0** | 契约冻结与回退决策 | urgent | 汇总 `spike-report.md`；冻结 API/DB/SSE/cards/run↔ticket/Provider/Host/启动脚本；回退写入 ADR/文档 | 未通过项显式决策；阻断 S0 验收 |

### 4.2 契约冻结清单（GATE-T0 必须逐项确认）

- [ ] **API 基线**：`docs/api/*` 端点/字段/错误码作为实现契约；FastAPI OpenAPI 差异检查机制确定。
- [ ] **DB 基线**：`projects`/`agent_definitions`/`provider_configs`/conversations/messages/cards/requests/inbox/decisions/tickets/assignments/versions/builds/artifacts/policies/memory/project_events/app_state/schedules/webhooks/... 表与关键约束对齐 architecture §5.4。
- [ ] **SSE 协议**：事件信封、seq、hello/replay/resync、事件目录与 payload 摘要。
- [ ] **卡片协议**：10 类 kind 的 payload schema、状态机（pending→answered/completed/dismissed/expired/cancelled）、请求回答幂等。
- [ ] **run↔ticket seam**：`assignments.run_id/session_id`、`requests.run_id/requirement_id`、`tickets.issue_id`、`conversation_id`、幂等键。
- [ ] **Provider / secret**：`provider_configs` 结构、secret-ref 命名、解析顺序 Agent→owner→system、能力校验、缺失失败行为。
- [ ] **Host 路由**：dashboard / `pv-*` / `<slug>` 三类 Host 与 namespace 校验、Cookie 域隔离。
- [ ] **开发启动脚本**：本地启动/迁移/worker/sandbox/frontend 命令确定（S0 落地）。

### 4.3 全局回退矩阵（T0 失败时按此走）

| 失败点 | 触发信号 | 立即降级 | 受影响接口/契约 | 需要更新文档 |
|---|---|---|---|---|
| Agno HITL 跨重启 | `continue_run` 不能恢复或事件丢失 | 退回 SDK-only，自管 requirements 持久化（`requests` 表 + worker 恢复） | `requests.requirement_id` 仍保留；`agent_runtime` 门面不变 | ADR-0002 注记、spike report |
| Procrastinate 与 Alembic 冲突/任务不工作 | 任务不能领取/迁移冲突 | `FOR UPDATE SKIP LOCKED` 轻量 worker + 自建任务表 | 任务语义不变（至少一次/幂等） | ADR-0005 注记、spike report |
| builder-sandbox 不可用/超时/不安全 | 构建或页面验证无法在限额内完成 | 先 worker 子进程无密钥构建；彻底阻塞则静态多文件无构建 | `versions` 文件树/artifact 仍可用；`builder-sandbox` 接口保留 | ADR-0003/0005、README/eval report |
| 通配子域 TLS/Ingress 不通 | `hello`/`pv-test` 子域证书失败 | 主域 `/s/<slug>` 预览/发布；iframe `sandbox` 无 `allow-same-origin`；atomsdb 限制写明 | Host 路由回退分支；slug/preview 路径形态变化 | ADR-0004、proposal §6.9、README |
| Provider Registry 失败/缺依赖 | 模型不能解析或能力校验异常 | 先固定 DeepSeek 原生适配（保留 `provider_configs` 接口） | API 返回结构不变 | ADR-0006、spike report |
| Composio 真实不可用 | 无 key/协议不符 | mock MCP（同协议、`is_mock=true`）；真实 key/OAuth 验收阶段补 | `connector_accounts.is_mock`、toolkits availability | proposal §12、README 如实标注 |
| AI Elements / @xyflow 不兼容 | Vite 下不能 build 或运行时崩 | 自建极简卡片组件/列表画布 | 卡片协议/Canvas API 不变 | ADR-0005/0007、README |

---

## 5. S0 / S1 / W2 / W3 阶段说明

### 5.0 目标仓库布局（S0-01 固定）

```
super-atoms/
  pyproject.toml            # uv / ruff / pytest / pydantic-settings
  alembic/                  # 领域表迁移（自有）
  app/
    api/                    # FastAPI routers、SSE、webhook、host 路由、bootstrap、OpenAPI
    domain/                 # models、repo、services、状态机、cards/requests、eval 记录
    agent_runtime/          # factory、dispatch、events、hitl、mcp、models(provider)、skills/materialize
    worker/                 # Procrastinate tasks：process_inbox / run_ticket_attempt / build_version / asset_job / run_eval / dispatch_outbox / watchdog
    eval/                   # suites、datasets、runner、metrics
    core/                   # settings、db、logging、request id、错误信封
  builder_sandbox/          # Node stateless HTTP 服务（Hono/Fastify + Vite 离线缓存 + Chromium/Playwright）
  frontend/                 # Vite + React 19 + TS + Tailwind + shadcn/ui + AI Elements + @xyflow/react
  skills/builtin/           # 内置技能（SKILL.md + references/scripts 快照源）
  tests/                    # pytest + security + contract
  scripts/                  # dev.sh / make / smoke / verify 辅助
  docs/implementation/      # plan.md / issues.md / spike-report.md / deploy.md / evidence/
```

> `spikes/` 可在 T0 建，S0 后归档或删除；不要带入生产运行时。`builder-sandbox` 与 `frontend` 各自独立测试与构建，但同仓库维护。

### 5.1 S0 脚手架（T+2–T+4h）

| ID | 产物 | 依赖 | 并行 |
|---|---|---|---|
| **S0-01** 后端脚手架 | `app/` 模块骨架、FastAPI + health、Alembic、Procrastinate worker 入口、`uv/pytest/ruff`、导入边界测试、dev 命令 | GATE-T0 | 与 S0-02/03/04 |
| **S0-02** 前端脚手架 | Vite+React 19+Tailwind+shadcn/AI Elements、三栏 AppShell 占位、路由/页面占位、API/SSE 客户端骨架、build/vitest | GATE-T0 | 与 S0-01/03/04 |
| **S0-03** builder-sandbox 服务 | docs/api/11 契约实现、Node 服务 + Dockerfile（离线依赖+Chromium）、错误路径测试、安全限制 | GATE-T0 | 与 S0-01/02/04 |
| **S0-04** CI/CD + K8s 部署 | Actions（lint/test/build images）、web/worker/sandbox Deployments、Ingress Host 路由、Postgres/PVC、`deploy.md`、hello 部署冒烟 | GATE-T0（软依赖 S0-01/03 镜像） | 与前面并行 |
| **GATE-S0** | 干净环境启动/健康/队列/沙箱/前端构建/部署冒烟；集中 code review | 以上 4 个 | 阻塞 S1 |

### 5.2 S1 唯一纵向主链（T+4–T+10h）

**唯一目标**：一条可演示、可复现的真实链路（不追求所有页面/所有卡片）。

| ID | 产物（主链环节） | 硬依赖 | 说明 / 并行 |
|---|---|---|---|
| **S1-01** | DB 全量 P0 schema + migrations；匿名 owner bootstrap / Cookie / 默认项目 / 系统 Provider seed / `/health/ready`；projects 基础 API；内置技能安装 | GATE-S0 | 后端基础；S1-02/S1-03 共享 schema |
| **S1-02** | conversations/messages 队列/编辑/取消/停止/附件引用；cards/requests + 幂等回答；needs-you；`project_events` + SSE（hello/replay/resync） | S1-01 | 与 S1-03 并行（schema 就绪后） |
| **S1-03** | Agent runtime 核心：模板克隆（Milo/Nova/Pip/Scout）+ Provider 解析 + Agno 门面（factory/dispatch/events/hitl）+ 文件工具 + Skills 物化 + HITL 映射 | S1-01 | 与 S1-02 并行；S1-04/05 依赖 |
| **S1-04** | Inbox → Fast Path → Milo 决策（structured）→ Ticket/Assignment → worker `run_ticket_attempt`；observe/auto；thread 直通；失败 system_problem | S1-02, S1-03 | 主链关键路径 |
| **S1-05** | Nova 文件工具循环（Vite starter 基线）→ builder-sandbox 构建 → Pip 硬规则/Playwright/LLM 清单 → 修复 ≤2 轮 → verified Version + artifacts + 卡片/事件/指针 | S1-04 | 主链关键路径；S0-03 已就绪 |
| **S1-06** | Preview link / publish / unpublish / slug 规则；Host 路由（dashboard/pv/slug）与 dist 服务；`/sdk.js` + `/api/apps/{namespace}/state`；CSP/Cookie 隔离 | S1-05 | 主链最后一个后端环节 |
| **S1-07** | 前端 S1 主链工作台：bootstrap/Home 输入 → 三栏壳层 → 聊天队列/停止/核心卡片 → 头像状态 → 预览 iframe → 发布按钮 → SSE 重连重放 | S0-02（软依赖 S1-02/05/06） | 与后端链并行开发，GATE-S1 前联调 |
| **S1-08** | pstack `verify-super-atoms` 项目验证 skill + features map（5 个用户旅程）+ 真实跑通一次留证 | S1-05, S1-06, S1-07 | 主链可运行后立即可做 |
| **GATE-S1** | 主链 E2E 证据 + verify skill + 集中 Review/QA + 砍单决定 | S1-01..S1-08 | T+10 检查点；阻塞 W2 |

**S1 关键路径**：`S1-01 → S1-03 → S1-04 → S1-05 → S1-06 → S1-08 → GATE-S1`（S1-02 与 S1-01/S1-03 并行，S1-07 前端与后端并行）。  
**S1 验收证据（GATE-S1）**：新 profile 首页输入 → 生成 → 预览 → 发布 `<slug>` → atomsdb 写入/刷新持久化；HITL 暂停/恢复跨重启；`verify-super-atoms` 驱动并保存证据。

### 5.3 W2 并行铺开（T+10–T+18h）

> 入口：GATE-S1 通过。**后端 6 项 + 前端 5 项并行**；前端按冻结 API 契约开发，硬依赖只标注真正阻塞开工的接口（见下表）。文件目录分治（§3.4）。

| ID | 主题 | 硬依赖 | 并行说明 |
|---|---|---|---|
| **W2-01** | Issues 工作项：API/依赖 DAG/派发/状态汇总 + Issue 事件→Ticket | GATE-S1 | 后端；W2-F2 前端依赖 |
| **W2-02** | 资产 + AIGC mock + World Canvas 后端 + `use_asset`/`version_assets` | GATE-S1 | 后端；W2-F1/W2-F5 依赖 |
| **W2-03** | Always-on：schedules/webhooks/memory/policy/outbox/watchdog/look around + 控制台 API | GATE-S1 | 后端；W2-F3/F4 依赖 |
| **W2-04** | 连接器权限：mock MCP + accounts/grants + OAuth mock + MCPTools/写审批/审计 | GATE-S1 | 后端；W2-F3/F5 依赖 |
| **W2-05** | Agents / Skills / Provider 配置 API（含技能快照安装/绑定） | GATE-S1 | 后端；W2-F3 依赖 |
| **W2-06** | Eval 2.0 后端：triage-20 / judge-12 / runs / report / disagreements / feedback / CLI 与门禁 | GATE-S1 | 后端；W2-F4 依赖 |
| **W2-F1** | World Canvas + 文件 tab + 预览 tab 完整化 | W2-02 | 前端；`@xyflow/react` / CodeMirror / 手机框 |
| **W2-F2** | 项目列表 + Issues 看板/DAG/抽屉 | W2-01 | 前端；dnd-kit + dagre |
| **W2-F3** | 智能体 / 技能 / 定时 / 连接器页面 | W2-03, W2-04, W2-05 | 前端；配置/授权 UI |
| **W2-F4** | 控制台 + Eval 页面 | W2-03, W2-06 | 前端；三问面板 + Eval runs/gates |
| **W2-F5** | 会话/全量 10 类卡片/头像/队列/附件完整化 | W2-02, W2-04 | 前端；CardRegistry + open-bot-avatar |
| **GATE-W2** | 扩展 verify + 安全基线 + 集中 Code Review / QA + 功能冻结范围 | 以上 11 项 | T+18 检查点；阻塞 W3 |

**W2 并行度**：理论上 11 路同时开工；建议实际并发按资源限制在 **6–8 个 worker**，优先：W2-02、W2-06、W2-F1、W2-F5、W2-04、W2-03（关键/依赖最多）。  
**W2 前的砍单规则**：如果 T+18 某些 W2 项未完成，必须让 GATE-W2 判断是「带缺口继续 W3」还是「延期到 P1 并写文档」；不允许静默缺失。

### 5.4 W3 加固与交付（T+18–T+24h）

| ID | 内容 | 依赖 |
|---|---|---|
| **W3-01** | 安全与隔离验收套件（跨 owner / Cookie / Host / 沙箱 / 上传 / Webhook / 提示注入 / 未批准写入=0）+ 关键修复 | GATE-W2 |
| **W3-02** | P0 bugfix 与 UX/性能打磨（响应式、加载/错误/空态、SSE 重连、可访问性、画布性能）；T+21 功能冻结 | GATE-W2 |
| **W3-03** | README / DESIGN / `docs/eval-report.md` / `THIRD_PARTY_NOTICES` / 演示脚本与（可选）录屏 / 飞书副本清单 | GATE-W2（与 W2-06 评测结果联动） |
| **W3-04** | 最终线上部署：web/worker/sandbox、迁移、Secrets/Provider seed、PVC、三类 Host TLS、冒烟 | GATE-W2（W3-02 修复后重部署） |
| **GATE-FINAL** | verify 全量 + review/QA 签字 + 安全矩阵 + 提交材料检查 + 负责人提交确认 | W3-01..04 |

---

## 6. 依赖 DAG、并行波次与关键路径

### 6.1 里程碑级依赖

```mermaid
flowchart LR
  T0["T0 Spikes<br/>0–2h"] --> G0["GATE-T0<br/>契约冻结"]
  G0 --> S0["S0 脚手架<br/>2–4h"]
  S0 --> G1["GATE-S0"]
  G1 --> S1["S1 唯一纵向主链<br/>4–10h"]
  S1 --> G2["GATE-S1<br/>T+10"]
  G2 --> W2["W2 并行铺开<br/>10–18h"]
  W2 --> G3["GATE-W2<br/>T+18"]
  G3 --> W3["W3 加固与交付<br/>18–24h"]
  W3 --> G4["GATE-FINAL<br/>T+24"]
  G1 -. 前端 S1 并行开工 .-> S1
```

### 6.2 切片 DAG（硬依赖）

```mermaid
flowchart LR
  subgraph T0["T0 · Spikes 0–2h"]
    t01["T0-01 Agno 运行时"]
    t02["T0-02 Procrastinate"]
    t03["T0-03 builder-sandbox"]
    t04["T0-04 K8s/TLS"]
    t05["T0-05 Provider/MCP/Asset"]
    t06["T0-06 前端开源栈"]
    g0["GATE-T0"]
  end
  subgraph S0["S0 · 脚手架 2–4h"]
    s01["S0-01 后端脚手架"]
    s02["S0-02 前端脚手架"]
    s03["S0-03 sandbox 服务"]
    s04["S0-04 CI/CD + K8s"]
    g1["GATE-S0"]
  end
  subgraph S1["S1 · 纵向主链 4–10h"]
    s101["S1-01 基础领域/API"]
    s102["S1-02 会话/卡片/SSE"]
    s103["S1-03 Agent 运行时"]
    s104["S1-04 Inbox/Milo/Ticket"]
    s105["S1-05 Nova→构建→Pip→Version"]
    s106["S1-06 预览/发布/atomsdb"]
    s107["S1-07 前端主链工作台"]
    s108["S1-08 verify-super-atoms"]
    g2["GATE-S1"]
  end
  subgraph W2["W2 · 并行铺开 10–18h"]
    w01["W2-01 Issues"]
    w02["W2-02 资产/画布后端"]
    w03["W2-03 Always-on/控制台"]
    w04["W2-04 连接器/grants"]
    w05["W2-05 Agents/Skills/Provider API"]
    w06["W2-06 Eval 2.0 后端"]
    f1["W2-F1 Canvas/文件/预览"]
    f2["W2-F2 Projects/Issues"]
    f3["W2-F3 Agents/Skills/Schedules/Connectors UI"]
    f4["W2-F4 控制台/Eval UI"]
    f5["W2-F5 会话/卡片/头像"]
    g3["GATE-W2"]
  end
  subgraph W3["W3 · 加固与交付 18–24h"]
    w301["W3-01 安全/隔离"]
    w302["W3-02 P0 bugfix/UX"]
    w303["W3-03 文档/Eval 报告"]
    w304["W3-04 最终部署"]
    g4["GATE-FINAL"]
  end

  t01 --> g0
  t02 --> g0
  t03 --> g0
  t04 --> g0
  t05 --> g0
  t06 --> g0
  g0 --> s01
  g0 --> s02
  g0 --> s03
  g0 --> s04
  s01 --> g1
  s02 --> g1
  s03 --> g1
  s04 --> g1
  g1 --> s101
  g1 --> s107
  s101 --> s102
  s101 --> s103
  s102 --> s104
  s103 --> s104
  s104 --> s105
  s105 --> s106
  s106 --> s108
  s107 --> s108
  s102 --> g2
  s105 --> g2
  s108 --> g2
  g2 --> w01
  g2 --> w02
  g2 --> w03
  g2 --> w04
  g2 --> w05
  g2 --> w06
  w02 --> f1
  w01 --> f2
  w03 --> f3
  w04 --> f3
  w05 --> f3
  w03 --> f4
  w06 --> f4
  w02 --> f5
  w04 --> f5
  w01 --> g3
  w02 --> g3
  w03 --> g3
  w04 --> g3
  w05 --> g3
  w06 --> g3
  f1 --> g3
  f2 --> g3
  f3 --> g3
  f4 --> g3
  f5 --> g3
  g3 --> w301
  g3 --> w302
  g3 --> w303
  g3 --> w304
  w301 --> g4
  w302 --> g4
  w303 --> g4
  w304 --> g4
```

> 说明：图中只画硬依赖；`S1-07 前端` 按冻结 API 契约与 S1-01..03 并行开发（软依赖 S1-02/05/06），GATE-S1 前完成联调；`S0-04` 可在 GATE-T0 后立即写 manifests/CI（软依赖 S0-01/03 镜像）；`W2-06` 依赖 S1-05 已记录 artifact eval。  
> 完整依赖与验收见 [`issues.md`](issues.md)。

### 6.3 并行波次

| 波次 | 启动条件 | 可并行前沿（最多） | 退出条件 |
|---|---|---|---|
| Wave 0 · T0 | 负责人批准开工 | T0-01..06（6 路） | GATE-T0 通过 |
| Wave 1 · S0 | GATE-T0 通过 | S0-01..04（4 路） | GATE-S0 通过 |
| Wave 2 · S1 | GATE-S0 通过 | 后端链 + S1-07 前端 + S1-02/03 分叉（实际 2–3 路）+ verify skill | GATE-S1 通过（T+10） |
| Wave 3 · W2 | GATE-S1 通过 | W2-01..06 + W2-F1..F5（11 个可并行；建议 6–8 worker） | GATE-W2 通过（T+18） |
| Wave 4 · W3 | GATE-W2 通过 | W3-01..04（4 路） | GATE-FINAL 通过（T+24） |

### 6.4 关键路径与瓶颈

**关键路径**（最长硬依赖链）：

`T0-01/T0-03/T0-04` → `GATE-T0` → `S0-01/S0-03/S0-04` → `GATE-S0` → `S1-01` → `S1-03` → `S1-04` → `S1-05` → `S1-06` → `S1-08` → `GATE-S1` → `W2-02` / `W2-06` / `W2-F1`（W2 最长并行支）→ `GATE-W2` → `W3-04` → `GATE-FINAL`。

**瓶颈与守护**：

| 瓶颈 | 风险 | 守护动作 |
|---|---|---|
| T0 Agno HITL / sandbox / 基建三条线 | 2h 内任一失败会阻塞全部 S0 | 三线高优并行；各自预置回退（§4.3）；T0-GATE 强制决策，不带着未知进入 S0 |
| S1 后端串联链（S1-01→03→04→05→06） | 一个环节慢会推迟 T+10 | 给 S1 关键 issue 最高优、独立 worker；S1-02 与前端并行；拒绝让低优任务占关键 worker |
| W2 资产/Canvas 与 Eval 2.0 | 两者工作量最大（3.5h）且多前端依赖 | W2 开始就让强 worker 先做 W2-02/W2-06；W2-F1/F4 基于契约并行；必要时按 GATE-W2 砍单 |
| 前端共享壳层/卡片注册表 | 多条前端 issue 改同一文件 | S0-02/S1-07 冻结壳层与 CardRegistry 基础；W2-F* 各自 feature 目录；冲突由 Conductor 排序 |
| 部署与 TLS | 验收最后才发现路由/证书问题 | T0-04 先验证三类子域；S0-04 部署 hello；W3-04 之前每次部署都跑 `/health/ready` 冒烟 |
| 评测/文档的数据真实性 | 最后补文档时出现未测数字或虚构结果 | W2-06 产真实 `eval_runs`；W3-03 只从实际运行生成 eval-report；门禁检查 |

---

## 7. 验证脚手架与门禁

### 7.1 `verify-super-atoms`（pstack 项目验证 skill）

- **创建方式**：S1-08 按 pstack `/create-verification-skill` 规范生成，放在项目 skill 目录（优先 `.agents/skills/verify-super-atoms/`，或仓库实际 harness 约定路径）。
- **必须内容**：`SKILL.md` 含 frontmatter（name: verify-super-atoms, description 说明 app/surface/何时使用）与以下小节：
  - **Launch**：从空数据目录启动 web + worker + Postgres + builder-sandbox + frontend 的精确命令、迁移/seed、就绪判断、teardown。
  - **Doctor**：只读诊断（进程/端口/版本/DB/system Provider/owner 会话）；异常处理。
  - **Drive**：Playwright（或等价 CDP）真实选择器/aria label/路由；API curl 辅助；**不调用内部 setter/测试专用端点**。
  - **Evidence**：每次证明的必采项（截图/日志/响应/DB 查询）与存放路径 `docs/implementation/evidence/<milestone>/<run>/`；清理后证据保留。
  - **Cleanup**：只杀自己启动的进程/端口，不删证据，清理临时数据。
  - **Helpers**：随 skill 交付的脚本可执行且调用方式明确。
- **Feature map（种子 5 个）**：`features/README.md` + 每个功能文件包含 `Sub-features` / `How to get to it (user POV)` / `Driving it with <harness>` / `Gotchas`：
  1. 首页生成 → 构建 → 预览（主链）；
  2. 同一会话迭代 + 版本历史/恢复；
  3. 发布 → `<slug>` 公网访问 + atomsdb 刷新持久化；
  4. 审批/提问卡片（HITL）与 Needs you；
  5. 画布/资产上传或 Eval 页面（任选其一落 feature map，另一个 W2 补齐）。
- **证明**：S1-08 必须真实执行一遍（launch → doctor → drive 一个 feature → evidence → cleanup），确认证据仍在；未执行的 skill 只是草稿。
- **现状（S1-08 / S1-09 复核）**：已建立于 `.agents/skills/verify-super-atoms/`（`SKILL.md`、`features/` 5 个旅程、`scripts/` 可执行 helpers）；S1 实跑证据在 `docs/implementation/evidence/s1/verify-skill/`（launch/doctor 正反例、`eval-or-canvas` 与主链 `publish-atomsdb` 真跑、cleanup 验证）。S1-08 首次真跑发现 S1 后端缺 `GET /api/projects/{id}/versions` 等版本读接口导致 PreviewTab 报 `版本列表加载失败 / Not Found`；S1-09（merge `b588728`）合入版本 list/tree/detail/files/diff/restore API 后基于最新 main 复跑 `publish-atomsdb` 全 12 步通过（真实 UI 完成预览→发布→应用域→atomsdb 写入/刷新持久化→下线 404），证据与历史阻断记录见该证据目录的 `run.md` 与 `history-pre-s1-09/`。
- **维护**：按 pstack `/maintain-verification-skill` 的建议，在每个门禁更新 feature map/选择器/证据。

### 7.2 里程碑门禁矩阵

| 门禁 | 必跑检查 | 集中 Code Review 范围 | QA / 质量场景 | 证据位置 | 出口 |
|---|---|---|---|---|---|
| **GATE-T0** | T0 spike scripts/tests；`spike-report.md`；契约冻结清单 | 无（spike 不做 code review）；决策评审 | 无 | `docs/implementation/spike-report.md` + issue 评论 | 契约冻结；全部失败项有回退 |
| **GATE-S0** | clean 启动脚本；`/health/live`；迁移/队列/沙箱示例；CI 绿；部署冒烟 | 脚手架/模块边界/配置与密钥/文件路径 | 无完整 QA；启动与安全基础 | `evidence/s0/` + 门禁评论 | 本地栈可重复启动；可部署 |
| **GATE-S1** | pytest；前端 build/vitest；sandbox tests；verify-super-atoms 主链；HITL 集成测试 | auth/bootstrap/Host 路由/HITL/主链数据一致性/sandbox 调用 | Q1、Q3、Q8、Q12、Q13 主链项 | `evidence/s1/` + 门禁评论 | 主链 E2E 成立；无 blocker |
| **GATE-W2** | 扩展 verify；全量 pytest/vitest；安全基线（跨 owner/Cookie/mock connector 负样本） | 权限/提示注入/数据一致性/画布并发/Eval 真实性 | Q1–Q14 适用 P0 项 | `evidence/w2/` + 门禁评论 | P0 功能完整；finding 分诊 |
| **GATE-FINAL** | 最终 verify（生产 URL）；安全矩阵；回归测试 | 最终风险复核（blocker 关闭确认） | QA 最终签字 | `evidence/final/` + 门禁评论 + eval-report | 提交材料齐备；负责人 go |

> **门禁评审执行**：GATE-S1/W2/FINAL 由 Conductor 组织 Reviewer + QA（可用 Orca worker 或 bot）；GATE-T0/S0 至少由 Conductor 自检 + 一次集中 review。所有 findings 必须分诊（fix now / 下一阶段 issue / defer 有 owner & 期限）；零发现不新建 issue。

### 7.3 质量场景映射（architecture §10.2）

| 场景 | 关键质量 | 主要在哪个门禁/issue 验证 |
|---|---|---|
| Q1 完整交付 | 生成→构建→验证→预览→发布 | S1-05/06/07 + GATE-S1 |
| Q2 安全隔离 | 跨 owner / 应用页读不到 dashboard token | W3-01 + GATE-W2（基线） |
| Q3 可恢复性 | HITL 暂停后 worker 崩溃重启继续 | T0-01 + S1-03 + GATE-S1 |
| Q4 故障处理 | 沙箱失败结构化错误 + 修复≤2 轮 | S1-05 + W3-02 |
| Q5 安全写入 | 写工具必须审批，未批准写入=0 | W2-04 + W3-01 + GATE-W2 |
| Q6 可审计 | 事件→决策→Ticket→run→Eval 可追溯 | S1-03/04/05 + W2-06 |
| Q7 可演化 | 改 prompt/rubric 跑回归，门禁阻断 | W2-06 + GATE-W2 |
| Q8 可用性 | 队列/构建中可停止；SSE 重连补事件 | S1-02/07 + W3-02 |
| Q9 资产一致性 | 删画布节点不影响已发布版本；被引用资产归档 | W2-02 + W3-01 |
| Q10 授权正确性 | 授权 A 可用、未授权 B 不可见 | W2-04 + W3-01 |
| Q11 会话可靠性 | 运行中连发按序、无丢失、STOP 保 draft | S1-02 + W3-01/02 |
| Q12 首访可用性 | 无痕首次无需 key 即可生成 | S1-01 + GATE-S1 + W3-04 |
| Q13 版本边界 | 恢复生成新版本不发布；预览可轮换/关闭 | S1-06 + GATE-S1 + W3-01 |
| Q14 画布一致性 | 并发拖动 409 重取；删节点不删资产 | W2-02 + W2-F1 + W3-01 |

### 7.4 测试与命令约定（实现时按此）

- 后端：`uv run ruff check`、`uv run pytest`（unit/integration；安全测试放 `tests/security/`）；数据库测试用临时 schema 或 docker Postgres；mock 模型/provider 让 CI 无密钥可跑。
- 前端：`pnpm build`、`pnpm test`（Vitest + Testing Library）；契约类型由生成/手写 forms 校验。
- 沙箱：Node test + 契约样例（离线构建/坏路径/超时）。
- 证据：命令输出片段、截图/录屏、关键 API 响应、DB 查询结果；存入 `docs/implementation/evidence/<milestone>/<run>/`（不得含密钥/个人数据）；门禁评论链接证据。

---

## 8. 风险、检查点与砍单

| 风险 | 触发信号 | 应对 / 回退 | 负责切片 |
|---|---|---|---|
| Agno 3.x 集成/HITL 跨重启失败 | T0-01 失败 | SDK-only 自管 requirements；契约不变 | T0-01/GATE-T0 |
| Procrastinate 迁移/任务问题 | T0-02 失败 | `FOR UPDATE SKIP LOCKED` worker | T0-02/T0-GATE |
| 多文件生成质量/修复失控 | build-5 首次通过率低、修复轮数高 | starter + 白名单 + 修复 ≤2 + 静态多文件兜底 | S1-05/W3-02 |
| 沙箱逃逸/资源耗尽 | 超时/拒绝样本失败 | 无 DB/无密钥/无外网/非 root/限制；P2 microVM | S0-03/W3-01 |
| 通配 TLS/Ingress 不通 | 子域证书/路由失败 | 主域 path 回退（文档安全降级） | T0-04/S0-04 |
| 24h 并行集成漂移 | T+10 主链未通 | 契约冻结 + 类型/接口测试 + 砍单线（proposal §10.2） | GATE-S1 |
| 匿名公网无配额消耗 | 大量匿名请求/Token 消耗 | 已接受残余风险；字段占位不执行；输入/上传限制；可人工暂停 | architecture §11 R5；W3-03 文档写明 |
| 提示注入/越权 | triage-20 注入样本失败/tool_calls 异常 | 外部输入不可信；Milo 无执行权；grant+写审批；W3-01 验证 | W2-04/W3-01 |
| Composio/真实 provider 验收阶段才发现问题 | 验收时鉴权/协议不一致 | 开发期 mock 同协议；接口先行；验收清单与真实 key 申请提前列明 | T0-05/W2-04/W3-04 |
| 评测/指标夸大失真 | 文档出现未跑数字/自证 | 真实 eval_runs + n/model/date/limitations；报告公开局限 | W2-06/W3-03 |
| 时间不够 | 任一检查点落后 | 严格按砍单线：先保主链与发布，再保扩展；T+21 冻结功能 | Conductor |

**T+10 / T+18 / T+21 硬规则**：

- **T+10** 主链必须成立；若未成立，砍掉 W2 中非必要项（如 W2-F2/F3 细节、Look around、部分资产），只保 GATE-W2 必需项，并把替代说明写入文档。
- **T+18** 功能冻结范围确定；未完成 issue 要么在 W3 修完，要么明确移到 P1/P2 文档；不得带着半成品上线。
- **T+21** 功能冻结：只修 bug、文档、部署与提交材料。

---

## 9. 下一步（负责人批准后）

1. **立即启动 Wave 0（T0）**：优先 T0-01（Agno HITL）、T0-03（builder-sandbox）、T0-04（K8s/TLS）三条关键路径；同时 T0-02、T0-05、T0-06。每个 spike ≤2h，产出 `docs/implementation/spike-report.md`。
2. **2h 后 GATE-T0**：冻结契约与回退，更新 ADR/契约。
3. **进入 S0**：4 路并行；GATE-S0 后启动 S1。
4. **跟踪方式已定（2026-12-28）**：GitHub Issues #1–#36 已创建并互相链接依赖（T0-01/T0-02 仍为 Linear ALF-353/354，并在 GitHub 依赖中已引用）；开工时直接领取对应 GitHub/Linear issue。
5. **每个门禁**：按 §7.2 执行 verify-super-atoms + 集中 Code Review/QA，证据落盘。

> 当前尚未派单、尚未写实现代码（等负责人确认本计划与 T0 启动）。  
> **跟踪状态（2026-12-28）**：36 个切片已导入 [GitHub Issues #1–#36](https://github.com/AlfredChaos/super-atoms/issues)并完成依赖交叉链接；T0-01/T0-02 保留在 Linear（ALF-353、ALF-354），并在 GitHub 依赖中引用。原 Linear 免费版配额限制（275/250）不再阻塞。

---

## 附录 A：跟踪映射与状态（2026-12-28）

> GitHub issue 正文的“阻塞于”行已替换为真实 issue 链接（T0-01/T0-02 用 Linear 链接）；工作流见 [GitHub Issues](https://github.com/AlfredChaos/super-atoms/issues)。

| 切片 | 跟踪 | Issue | 状态 |
|---|---|---|---|
| T0-01 | Linear | [ALF-353](https://linear.app/alfred-office/issue/ALF-353) | Todo / urgent |
| T0-02 | Linear | [ALF-354](https://linear.app/alfred-office/issue/ALF-354) | Todo / high |
| T0-03 | GitHub | [#1](https://github.com/AlfredChaos/super-atoms/issues/1) | open |
| T0-04 | GitHub | [#2](https://github.com/AlfredChaos/super-atoms/issues/2) | open |
| T0-05 | GitHub | [#3](https://github.com/AlfredChaos/super-atoms/issues/3) | open |
| T0-06 | GitHub | [#4](https://github.com/AlfredChaos/super-atoms/issues/4) | open |
| GATE-T0 | GitHub | [#5](https://github.com/AlfredChaos/super-atoms/issues/5) | open |
| S0-01 | GitHub | [#6](https://github.com/AlfredChaos/super-atoms/issues/6) | open |
| S0-02 | GitHub | [#7](https://github.com/AlfredChaos/super-atoms/issues/7) | open |
| S0-03 | GitHub | [#8](https://github.com/AlfredChaos/super-atoms/issues/8) | open |
| S0-04 | GitHub | [#9](https://github.com/AlfredChaos/super-atoms/issues/9) | open |
| GATE-S0 | GitHub | [#10](https://github.com/AlfredChaos/super-atoms/issues/10) | open |
| S1-01 | GitHub | [#11](https://github.com/AlfredChaos/super-atoms/issues/11) | open |
| S1-02 | GitHub | [#12](https://github.com/AlfredChaos/super-atoms/issues/12) | open |
| S1-03 | GitHub | [#13](https://github.com/AlfredChaos/super-atoms/issues/13) | open |
| S1-04 | GitHub | [#14](https://github.com/AlfredChaos/super-atoms/issues/14) | open |
| S1-05 | GitHub | [#15](https://github.com/AlfredChaos/super-atoms/issues/15) | open |
| S1-06 | GitHub | [#16](https://github.com/AlfredChaos/super-atoms/issues/16) | open |
| S1-07 | GitHub | [#17](https://github.com/AlfredChaos/super-atoms/issues/17) | open |
| S1-08 | GitHub | [#18](https://github.com/AlfredChaos/super-atoms/issues/18) | open |
| GATE-S1 | GitHub | [#19](https://github.com/AlfredChaos/super-atoms/issues/19) | open |
| W2-01 | GitHub | [#20](https://github.com/AlfredChaos/super-atoms/issues/20) | open |
| W2-02 | GitHub | [#21](https://github.com/AlfredChaos/super-atoms/issues/21) | open |
| W2-03 | GitHub | [#22](https://github.com/AlfredChaos/super-atoms/issues/22) | open |
| W2-04 | GitHub | [#23](https://github.com/AlfredChaos/super-atoms/issues/23) | open |
| W2-05 | GitHub | [#24](https://github.com/AlfredChaos/super-atoms/issues/24) | open |
| W2-06 | GitHub | [#25](https://github.com/AlfredChaos/super-atoms/issues/25) | open |
| W2-F1 | GitHub | [#26](https://github.com/AlfredChaos/super-atoms/issues/26) | open |
| W2-F2 | GitHub | [#27](https://github.com/AlfredChaos/super-atoms/issues/27) | open |
| W2-F3 | GitHub | [#28](https://github.com/AlfredChaos/super-atoms/issues/28) | open |
| W2-F4 | GitHub | [#29](https://github.com/AlfredChaos/super-atoms/issues/29) | open |
| W2-F5 | GitHub | [#30](https://github.com/AlfredChaos/super-atoms/issues/30) | open |
| GATE-W2 | GitHub | [#31](https://github.com/AlfredChaos/super-atoms/issues/31) | open |
| W3-01 | GitHub | [#32](https://github.com/AlfredChaos/super-atoms/issues/32) | open |
| W3-02 | GitHub | [#33](https://github.com/AlfredChaos/super-atoms/issues/33) | open |
| W3-03 | GitHub | [#34](https://github.com/AlfredChaos/super-atoms/issues/34) | open |
| W3-04 | GitHub | [#35](https://github.com/AlfredChaos/super-atoms/issues/35) | open |
| GATE-FINAL | GitHub | [#36](https://github.com/AlfredChaos/super-atoms/issues/36) | open（规划导入时快照；最终结论见 [`gate-final.md`](gate-final.md) §9：GO 带残余风险） |
