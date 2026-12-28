# 提交清单（W3-03）

> **日期**：2026-12-28（GATE-FINAL 更新） · **分支**：`gate-final`（原始 W3-03 文档基线 `main@1497b5f`）  
> **范围**：本分支只新增/修改文档、`THIRD_PARTY_NOTICES.md`、`.env.example`，不修改业务代码/前端/测试/部署；不 push、不提交 PR、不修改飞书云端文档。  
> **原则**：每项都给出实际路径或链接；未实测项明确写“未验证”；不写虚构指标或“已接通”声明。

## 1. 交付物核对

| # | 交付物 | 位置/链接 | 状态与说明 |
|---|---|---|---|
| 1 | 线上可测试链接 | <https://super-atoms.alfred-develop.online> | GATE-FINAL（2026-12-28）只读复测 `/health/ready` 返回 **200**（`database/migrations/system_provider/asset_store` 全 `ok`）；最后部署记录为 `main@d5457c0`（[`deploy.md`](implementation/deploy.md) §14，W3-04 最终部署与非 LLM 线上冒烟已完成）。GATE-FINAL 文档提交未重新部署（部署代码与当前 `main` 一致，差异仅部署记录文档）；真实 LLM 主链 E2E 仍 BLOCKED（owner item 137 待决策），不声称已完成 LLM 验证。 |
| 2 | GitHub public 源码 | <https://github.com/AlfredChaos/super-atoms> | 链接来自 `docs/proposal.md`；已确认仓库为 **PUBLIC**；截至 GATE-FINAL `main` 与 `origin/main` 同步（`805a10a`），本次未 push/未开 PR。 |
| 3 | 简明说明文档（README / DESIGN） | [`../README.md`](../README.md)；DESIGN 主体：[`proposal.md`](proposal.md) + [`architecture/README.md`](architecture/README.md) + [`adr/README.md`](adr/README.md) + [`api/README.md`](api/README.md) | 已重写 README：一句话/五支柱、线上链接、quickstart、架构与文档索引、已实现 vs 简化/未实现、后续扩展、安全与限额、独立声明、license。DESIGN 以提案 + ARC42/C4 架构 + ADR + API 契约为索引（README §4）。 |
| 4 | 评测报告 | [`eval-report.md`](eval-report.md)；原始输出 [`implementation/evidence/w3/eval-mock.json`](implementation/evidence/w3/eval-mock.json) | 基于实际本地 `--mock` 运行：运行 ID `8889212e-b930-425e-b1af-275661a8247d`（triage-20）、`879612b0-ba50-4492-9573-f6cf8b44dafc`（judge-12）；含日期、provider/model（mock）、n、指标、0 失败、limitations、`--compare` 复核与未运行项。**真实 LLM / loopback 运行未进行**，报告中明确标注。复用并引用 W2 证据 [`implementation/evidence/w2/logs/eval-mock.txt`](implementation/evidence/w2/logs/eval-mock.txt)（同为 mock，不编造真实模型数字）。 |
| 5 | 演示脚本（5 分钟）+ 可选录屏 | [`demo-script.md`](demo-script.md) | 覆盖 首页 → 一句话生成或 seed → 预览 → HITL/审批 → 发布 → 应用域 atomsdb → Console/Eval 2.0 → Canvas/Issues；每步标注路由/当前 UI 文案、前置条件与真实/mock 区分；附 2–3 分钟录屏大纲与 fallback。真实录制视频未制作（可选，由负责人决定）。 |
| 6 | 第三方许可与 LICENSE | [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)；[`../LICENSE`](../LICENSE) | LICENSE 为 MIT © 2026 Alfred Chaos（与 proposal §12 决定一致，未改动）。THIRD_PARTY_NOTICES 登记 shadcn/ui、AI Elements 复制改编组件、open-bot-avatar、@xyflow/react、CodeMirror、@dnd-kit、dagre、Agno、Procrastinate、FastAPI、Playwright 等；版本/许可证来自 `pyproject.toml`/`uv.lock`/本机 `.venv` 元数据、`frontend/package.json`/`pnpm-lock.yaml`、registry 元数据；未确认/传递依赖与 OFL/LGPL/Chromium 义务已标注需分发前复核。 |
| 7 | 全仓库 secret/敏感信息扫描 | 见 §2；`.env.example` 已完善 | 无真实密钥/token/Cookie/个人数据入库；详见下方命令与命中说明。 |
| 8 | 文档链接检查 | 见 §3 | 新增/修改文档的相对链接与显式本地路径已检查；结果见 §3。 |
| 9 | 飞书副本第 4 节字段 | 见 §4 | 仅列出字段与可复制值，**未打开/未修改飞书云端文档**；需负责人按飞书原文填写。 |

## 2. Secret / 敏感信息扫描记录

**扫描对象**：当前分支 tracked 文件（`git grep` 默认只扫索引/跟踪文件）；扫描日期 2026-12-28。  
**扫描范围**：真实密钥/token、云密钥、私钥、Cookie、数据库连接串、可疑邮箱/手机号、`.env` 是否被跟踪。  
**声明**：这是仓库静态扫描，不是专业安全审计；`git grep` 不检查 git 历史或未跟踪文件。

### 2.1 执行的命令与结果

| 检查 | 命令（摘要） | 结果 |
|---|---|---|
| 跟踪的 env 文件 | `git ls-files \| grep -E '(^\|/)\.env'` | 仅 `.env.example` 与 `spikes/t0-02-procrastinate/.env.example`；`.env` / `.env.*` 被 `.gitignore` 忽略（`!.env.example` 例外） |
| 云/私钥/常见 token | `git grep -nE "sk-[A-Za-z0-9]{16,}\|ghp_[A-Za-z0-9]{20,}\|github_pat_\|AIza[0-9A-Za-z_-]{20,}\|xox[baprs]-\|-----BEGIN ... PRIVATE KEY-----\|AKIA[0-9A-Z]{16}"`（排除 lockfile） | 无真实命中；唯一普通命中为 `tests/test_logging_redaction.py:17` 的测试夹具 `sk-abcdef1234567890`（脱敏测试用假值） |
| Cookie / Bearer header | `git grep -nE "sa_owner=[A-Za-z0-9_.-]{10,}\|Bearer [A-Za-z0-9_.-]{15,}\|Set-Cookie:.*sa_owner=..."` | 仅测试/日志脱敏夹具（`tests/test_logging_redaction.py`、`tests/test_errors_and_middleware.py` 的 `leak-token-...`/`secret-token-...`）；证据无真实 Cookie/token |
| 连接串/密钥赋值 | `git grep -nE "DATABASE_URL=postgresql://[^U]\|SYSTEM_LLM_API_KEY=[^[:space:]]{12,}\|COMPOSIO_API_KEY=[^[:space:]]{8,}"` | 仅本地文档/验证脚本中的占位符（`local-verify-placeholder-not-a-real-key`、`127.0.0.1` 临时库）；无真实凭据 |
| 个人邮箱 | `git grep -nE "[A-Za-z0-9._%+-]+@(gmail\|qq\|163\|outlook\|hotmail\|icloud\|proton)\.com"` | 无命中；仓库中的邮箱均为 `example.com` 合成 mock 数据（如 `mock.gmail@example.com`、`billing@example.com`） |
| 手机号/身份证形态 | `git grep -nE "1[3-9][0-9]{9}\|[0-9]{17}[0-9Xx]"`（排除 lockfile/证据/原型） | 仅 lockfile 中 sha256 哈希/版本串的误报；无真实手机号/证件号 |
| 本地路径/合成个人信息（说明） | `git grep -l "/Users/alfredchaos"`；`git grep "林小满..."` | 既有门禁证据/脚本记录了作者本机工作目录 `/Users/alfredchaos/...`（公开仓库 owner 用户名，非密钥）和合成演示名 `林小满`/`山野咖啡`（固定 fixture 数据）。未发现真实个人隐私数据；若介意可在发布前统一脱敏证据日志。 |

### 2.2 结论

- **无真实密钥、token、Cookie、数据库密码或真实个人邮箱/手机号入库**。
- 命中项仅为**测试夹具/占位符/example.com 合成数据/本地工作目录路径**，不构成泄漏；证据中的 `llm_calls=0`/`tool_calls=0` 与占位 key 口径一致。
- `.env.example` 已补充 `CONNECTOR_PROVIDER`、`COMPOSIO_*`、`MOCK_MCP_*`、`CONNECTOR_OAUTH_TTL_SECONDS`、`WEBHOOK_SECRET_KEY`、`ASSET_MAX_BYTES`、`BUILDER_SANDBOX_TIMEOUT_SECONDS` 等配置项，全部为占位符/空值；未写入任何真实值。

## 3. 文档链接检查

- 检查对象：本次新增/修改的 `README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`THIRD_PARTY_NOTICES.md`，以及其引用的 `docs/` 相对路径。
- 检查方式：提取 Markdown 链接与相对路径，按仓库根/文档所在目录解析并确认目标文件存在（外部链接为 GitHub/文档站点地址，不依赖本仓库内文件）。
- 结果：**全部相对链接解析到现有文件**：本次检查 5 个新增/修改文档共 56 条相对链接，0 条缺失（`checked=56 bad=0`），覆盖 `LICENSE`、`docs/**`、`THIRD_PARTY_NOTICES.md`、`frontend/package.json`、`builder_sandbox/package.json`、`.agents/skills/...` 与证据 JSON/日志路径。若后续移动证据目录，请同步更新 README/eval-report 链接。

## 4. 飞书副本第 4 节填写字段（准备清单）

> 参考：`docs/proposal.md` §1.1（笔试来源与提交方式）与飞书原文：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>。  
> **本任务未打开或修改飞书云端文档**；以下字段名以飞书「4. 笔试结果回收通道」原文为准，需负责人复制文档、标题标注姓名后逐项填写。

| 字段（按飞书原文核对） | 建议填写值 / 可复制内容 |
|---|---|
| 标题/姓名 | `Super Atoms — <你的姓名>`（飞书副本标题标注姓名） |
| 项目名称 | Super Atoms — Always-on Super-agent App Studio |
| 一句话定位 | 用 Super-agent 的常驻运行时架构（Inbox/Timers/Memory/Permissions/Outbox）重新组织 Atoms 式“一句话生成应用 → 预览 → 迭代 → 发布”闭环，并用 Eval 2.0 同时评测产物与平台 Agent。 |
| 线上可测试链接 | <https://super-atoms.alfred-develop.online> |
| GitHub public 源码链接 | <https://github.com/AlfredChaos/super-atoms> |
| 简明说明文档（README / DESIGN） | <https://github.com/AlfredChaos/super-atoms/blob/main/README.md>（DESIGN 索引：`docs/proposal.md`、`docs/architecture/README.md`、`docs/adr/README.md`、`docs/api/README.md`） |
| 评测报告 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/eval-report.md>（实际 mock 运行：`triage-20` f1=1.0，`judge-12` agreement=1.0，misrelease=0.0；真实 LLM 未运行已标注） |
| 演示脚本 / 录屏 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/demo-script.md>；录屏为可选项，当前未制作，若录制后补链接 |
| 完成度说明 | 主链、匿名首访、三栏工作区、sandbox 构建/页面验证、版本/预览/发布/atomsdb、Console、Eval mock、Canvas/Issues、连接器 mock/grants 已实现并验证（详见 README §5、`docs/implementation/gate-w2.md` 与 `docs/implementation/gate-final.md`）；真实 LLM 生成、真实 Composio、真实暂停 HITL 浏览器旅程、真实 GitHub 技能安装、真实 AIGC 未验证（真实 LLM 主链待 owner item 137 决策）；P1/P2 与 `planned` Eval 套件明确未实现。 |
| 工程取舍与未实现项 | 单 Python 服务 + React SPA + stateless Node sandbox；匿名 owner 无登录；P0 本地资产存储；限额/限流/预算仅占位不执行；mock/loopback 与真实边界严格区分（见 README §5/§7）。 |
| 后续扩展优先级 | ① 真实 Provider/loopback 与真实暂停 HITL 验证；② 真实 Composio 连接器与审批；③ `build-5`/`concierge-8`/`connector-6` Eval 与 CI 回归；④ 真实 AIGC/对象存储；⑤ 自定义 Agent 最小形态；⑥ 窄屏/编辑/性能；⑦ Always-on 深化（详见 README §6）。 |
| 安全与限额说明 | 匿名 owner Cookie（HttpOnly/Secure/SameSite=Lax/无 Domain）、Origin+CSRF、跨 owner 404、应用子域隔离/CSP、沙箱无 DB/密钥/外网、连接器默认拒绝+写审批、Webhook HMAC+64KB、上传白名单/大小限制；产品级限流/预算拦截未实现（README §7）。 |
| 许可 / 第三方声明 | MIT（`LICENSE`）；第三方依赖与 shadcn/ui、AI Elements 复制组件许可见 `THIRD_PARTY_NOTICES.md`；独立项目，非 DeepWisdom/Atoms 官方，致敬 Atoms 且未使用其品牌资产。 |
| AI 工具账单截图（可选加分） | 由负责人按实际使用情况补充；本仓库不包含账单/账户信息，不代填。 |
| 已知限制/备注 | 线上部署最后记录为 `main@d5457c0`（`docs/implementation/deploy.md` §14）；GATE-FINAL 文档提交未重新部署。真实 LLM 主链 E2E / 真实暂停 HITL / 真实 Composio / 真实 GitHub 技能安装 / 真实 AIGC 未验证（真实 LLM 待 owner item 137 决策）；真实 LLM/Composio 等需真实凭据，未配置时显式失败，不伪造成功。 |

## 5. 本分支改动范围与提交前确认

- [x] 文档：`README.md`（重写）、`docs/eval-report.md`（新增）、`docs/demo-script.md`（新增）、`docs/submission-checklist.md`（新增）、`THIRD_PARTY_NOTICES.md`（新增）、`docs/implementation/evidence/w3/eval-mock.json`（本次实测输出）。
- [x] 配置示例：`.env.example`（补充占位符；无真实值）。
- [x] `LICENSE` 核对（MIT 保留，无改动）。
- [x] 未修改 `app/`、`frontend/`、`builder_sandbox/`、`tests/`、`alembic/`、`deploy/`；未 push、未开 PR、未改飞书。
- [ ] 负责人最终确认：真实 LLM E2E（item 137）决策/补验；录制可选演示视频（如需）；填写飞书第 4 节并提交。（GATE-FINAL 文档提交未重新部署；线上已用 `main@d5457c0` 最终部署并完成非 LLM 冒烟，见 `deploy.md` §14。）
