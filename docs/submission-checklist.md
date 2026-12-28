# 提交清单（W3-03）

> **日期**：2026-12-28（GATE-FINAL 终态更新） · **分支**：`gate-final-2`（base `origin/main@d000458`；W3-03 基线 `main@1497b5f`）  
> **范围**：本次只更新文档（README / eval-report / demo-script / submission-checklist / gate-final / plan），不修改 `app/`、`frontend/`、`builder_sandbox/`、`tests/`、`alembic/`、`deploy/`；不 push、不提交 PR、不修改飞书云端文档、不调用真实 LLM。  
> **原则**：每项都给出实际路径或链接；未实测项明确写“未验证”；不写虚构指标或“已接通”声明。

## 1. 交付物核对

| # | 交付物 | 位置/链接 | 状态与说明 |
|---|---|---|---|
| 1 | 线上可测试链接 | <https://super-atoms.alfred-develop.online> | 生产运行 `main@741543e`（[`deploy.md`](implementation/deploy.md) §17；前置 `4580a4c` 见 §16），`GET /health/ready` **200**（`database/migrations/system_provider/asset_store` 全 `ok`，系统 Provider `openai_like` / `deepseek-v4.1-flash`，`openai_like` 来自 owner item 137 选定的 `opencode-go-gmail`，#43 / `03b0701`）。**真实 LLM 线上主链 E2E 已于 2026-12-28 在生产 `4580a4c` 通过一次**（#52：[`evidence/w4/e2e-retest/README.md`](implementation/evidence/w4/e2e-retest/README.md)：`你好` 闲聊 + Nova→Pip 276.6s → V1 `verified` 10/10 → 预览 → 发布 `w4-retest-oky4` → atomsdb 跨刷新持久；D2/D3 通过）；#53 活动卡文案修复随 `741543e` 上线，冒烟见 [`evidence/w4/followup-deploy/smoke.txt`](implementation/evidence/w4/followup-deploy/smoke.txt)。 |
| 2 | GitHub public 源码 | <https://github.com/AlfredChaos/super-atoms> | 链接来自 `docs/proposal.md`；已确认仓库为 **PUBLIC**；截至本次 `main` 与 `origin/main` 同步（`d000458`，为 `main@741543e` 的部署记录合并，代码与 `741543e` 相同），本次 `gate-final-2` 未 push/未开 PR。 |
| 3 | 简明说明文档（README / DESIGN） | [`../README.md`](../README.md)；DESIGN 主体：[`proposal.md`](proposal.md) + [`architecture/README.md`](architecture/README.md) + [`adr/README.md`](adr/README.md) + [`api/README.md`](api/README.md) | 已重写 README：一句话/五支柱、线上链接、quickstart、架构与文档索引、已实现 vs 简化/未实现、后续扩展、安全与限额、独立声明、license。DESIGN 以提案 + ARC42/C4 架构 + ADR + API 契约为索引（README §4）。 |
| 4 | 评测报告 | [`eval-report.md`](eval-report.md)；原始输出 [`implementation/evidence/w3/eval-mock.json`](implementation/evidence/w3/eval-mock.json) | 基于实际本地 `--mock` 运行：运行 ID `8889212e-b930-425e-b1af-275661a8247d`（triage-20）、`879612b0-ba50-4492-9573-f6cf8b44dafc`（judge-12）；含日期、provider/model（mock）、n、指标、0 失败、limitations、`--compare` 复核与未运行项。**Eval 套件全部为 mock，未用真实 LLM 跑套件**；报告 §8 单独记录 2026-12-28 生产 `4580a4c` 一次真实 LLM 生成主链 E2E 通过（[`evidence/w4/e2e-retest/README.md`](implementation/evidence/w4/e2e-retest/README.md)，非 Eval 套件指标，不编造真实 LLM 数字）；复用并引用 W2 证据 [`implementation/evidence/w2/logs/eval-mock.txt`](implementation/evidence/w2/logs/eval-mock.txt)。 |
| 5 | 演示脚本（5 分钟）+ 可选录屏 | [`demo-script.md`](demo-script.md) | 覆盖 首页 → 一句话生成（真实路径生产已验证一次）或 seed → 预览 → HITL/审批 → 发布 → 应用域 atomsdb → Console/Eval 2.0 → Canvas/Issues；每步标注路由/当前 UI 文案、前置条件与真实/mock 区分；注明真实 LLM 只测过 1 次生成（276.6s）且额度有限、建议提前生成；仍明确标注未验证项。真实录制视频未制作（可选，由负责人决定）。 |
| 6 | 第三方许可与 LICENSE | [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)；[`../LICENSE`](../LICENSE) | LICENSE 为 MIT © 2026 Alfred Chaos（与 proposal §12 决定一致，未改动）。THIRD_PARTY_NOTICES 登记 shadcn/ui、AI Elements 复制改编组件、open-bot-avatar、@xyflow/react、CodeMirror、@dnd-kit、dagre、Agno、Procrastinate、FastAPI、Playwright 等；版本/许可证来自 `pyproject.toml`/`uv.lock`/本机 `.venv` 元数据、`frontend/package.json`/`pnpm-lock.yaml`、registry 元数据；未确认/传递依赖与 OFL/LGPL/Chromium 义务已标注需分发前复核。 |
| 7 | 全仓库 secret/敏感信息扫描 | 见 §2；`.env.example` 已完善 | 无真实密钥/token/Cookie/个人数据入库；详见下方命令与命中说明。 |
| 8 | 文档链接检查 | 见 §3 | 新增/修改文档的相对链接与显式本地路径已检查；结果见 §3。 |
| 9 | 飞书副本第 4 节字段 | 见 §4 | 已按当前状态（生产 `741543e`、真实 LLM E2E 通过、剩余未验证项）更新可复制值，**未打开/未修改飞书云端文档**；需负责人填写并提交。 |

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
- 命中项仅为**测试夹具/占位符/example.com 合成数据/本地工作目录路径**，不构成泄漏；首轮证据中的 `llm_calls=0`/`tool_calls=0` 与占位 key 口径一致；后续真实 LLM 线上 E2E（#52）只记录脱敏结果（截图中不含 Cookie/API key/Secret）。
- **2026-12-28 `gate-final-2` 终态复扫**：对当前 tracked 文件（排除 lockfile）执行同一组模式：常见云/私钥/token 模式原始命中 13 行（7 个文件），全部为文档中记载的扫描命令/历史结果或测试夹具 `sk-abcdef1234567890`；Cookie/Bearer 命中仅为测试夹具（`not-a-real-token`、`secret-token-...`、`header-secret-value-999` 等）；个人邮箱 0 命中；tracked env 仅 `.env.example` 与 `spikes/t0-02-procrastinate/.env.example`。结果：**无真实密钥**。详细命令与结果同步记录在 [`implementation/gate-final.md`](implementation/gate-final.md) §9.3。
- `.env.example` 已补充 `CONNECTOR_PROVIDER`、`COMPOSIO_*`、`MOCK_MCP_*`、`CONNECTOR_OAUTH_TTL_SECONDS`、`WEBHOOK_SECRET_KEY`、`ASSET_MAX_BYTES`、`BUILDER_SANDBOX_TIMEOUT_SECONDS` 等配置项，全部为占位符/空值；未写入任何真实值。

## 3. 文档链接检查

- 检查对象：本次新增/修改的 `README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`THIRD_PARTY_NOTICES.md`，以及其引用的 `docs/` 相对路径。
- 检查方式：提取 Markdown 链接与相对路径，按仓库根/文档所在目录解析并确认目标文件存在（外部链接为 GitHub/文档站点地址，不依赖本仓库内文件）。
- 结果：**全部相对链接解析到现有文件**。W3-03 首轮检查 5 个文档 56 条（`checked=56 bad=0`）；GATE-FINAL 首轮全量 67 文件 277 条 0 缺失；本次 `gate-final-2` 对更新的 6 个文档（`README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`docs/implementation/gate-final.md`、`docs/implementation/plan.md`）复扫：**`checked=104 bad=0`**，覆盖 `LICENSE`、`docs/**`、`THIRD_PARTY_NOTICES.md`、`evidence/w4/**` 等证据路径。若后续移动证据目录，请同步更新 README/eval-report 链接。

## 4. 飞书副本第 4 节填写字段（准备清单）

> 参考：`docs/proposal.md` §1.1（笔试来源与提交方式）与飞书原文：<https://my.feishu.cn/wiki/LBwawTFJqivJSykJm4LccT5sneg?from=from_copylink>。  
> **本任务未打开或修改飞书云端文档**；以下字段名以飞书「4. 笔试结果回收通道」原文为准，需负责人复制文档、标题标注姓名后逐项填写。

| 字段（按飞书原文核对） | 建议填写值 / 可复制内容 |
|---|---|
| 标题/姓名 | `Super Atoms — <你的姓名>`（飞书副本标题标注姓名） |
| 项目名称 | Super Atoms — Always-on Super-agent App Studio |
| 一句话定位 | 用 Super-agent 的常驻运行时架构（Inbox/Timers/Memory/Permissions/Outbox）重新组织 Atoms 式“一句话生成应用 → 预览 → 迭代 → 发布”闭环，并用 Eval 2.0 同时评测产物与平台 Agent。 |
| 线上可测试链接 | <https://super-atoms.alfred-develop.online>（生产 `main@741543e`，`/health/ready` 200 四 ok；2026-12-28 真实 LLM 主链 E2E 已在生产 `4580a4c` 通过一次：`你好` 闲聊 + 276.6s 生成 V1 已验证 10/10 → 预览/发布/atomsdb 持久，#52） |
| GitHub public 源码链接 | <https://github.com/AlfredChaos/super-atoms>（PUBLIC；`main@d000458` 为 `741543e` 的部署记录合并，代码与 `741543e` 相同） |
| 简明说明文档（README / DESIGN） | <https://github.com/AlfredChaos/super-atoms/blob/main/README.md>（DESIGN 索引：`docs/proposal.md`、`docs/architecture/README.md`、`docs/adr/README.md`、`docs/api/README.md`） |
| 评测报告 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/eval-report.md>（mock 运行：`triage-20` f1=1.0，`judge-12` agreement=1.0，misrelease=0.0，均标注 mock；§8 另记录 2026-12-28 生产真实 LLM 生成主链 E2E 通过一次，非 Eval 套件指标） |
| 演示脚本 / 录屏 | <https://github.com/AlfredChaos/super-atoms/blob/main/docs/demo-script.md>；录屏为可选项，当前未制作，若录制后补链接 |
| 完成度说明 | 主链、匿名首访、三栏工作区、sandbox 构建/页面验证、版本/预览/发布/atomsdb、Console、Eval mock、Canvas/Issues、连接器 mock/grants 已实现并验证；**生产已通过一次真实 LLM 主链 E2E**（2026-12-28，生产 `4580a4c`，#52：`你好` 闲聊 + Nova→Pip 276.6s → V1 `verified` 10/10 → 预览 → 发布 `w4-retest-oky4` → atomsdb 跨刷新持久；D2/D3 通过；证据 `docs/implementation/evidence/w4/e2e-retest/README.md`）；#50/#51 随 `4580a4c`、#53 随 `741543e` 部署，#47 watchdog 1800s。**仍未验证**：真实 Composio OAuth/连接器、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级分支线上（仅离线测试）、真实 LLM Eval 套件、`planned` 套件与 P1/P2。真实调用仅 1 次生成 + 1 次闲聊。 |
| 工程取舍与未实现项 | 单 Python 服务 + React SPA + stateless Node sandbox；匿名 owner 无登录；P0 本地资产存储；限额/限流/预算仅占位不执行（模型额度有限，演示前准备）；mock/真实边界严格区分（见 README §5/§7）。 |
| 后续扩展优先级 | ① 真实 LLM 多次稳定性/费用预算、真实暂停 HITL 浏览器恢复、D1 降级线上验证；② 真实 Composio 连接器与审批；③ `build-5`/`concierge-8`/`connector-6` Eval 与 CI 回归；④ 真实 AIGC/对象存储；⑤ 自定义 Agent 最小形态；⑥ 窄屏/编辑/性能；⑦ Always-on 深化（详见 README §6）。 |
| 安全与限额说明 | 匿名 owner Cookie（HttpOnly/Secure/SameSite=Lax/无 Domain）、Origin+CSRF、跨 owner 404、应用子域隔离/CSP、沙箱无 DB/密钥/外网、连接器默认拒绝+写审批、Webhook HMAC+64KB、上传白名单/大小限制；产品级限流/预算拦截未实现（README §7）。 |
| 许可 / 第三方声明 | MIT（`LICENSE`）；第三方依赖与 shadcn/ui、AI Elements 复制组件许可见 `THIRD_PARTY_NOTICES.md`；独立项目，非 DeepWisdom/Atoms 官方，致敬 Atoms 且未使用其品牌资产。 |
| AI 工具账单截图（可选加分） | 由负责人按实际使用情况补充；本仓库不包含账单/账户信息，不代填。 |
| 已知限制/备注 | 线上部署 `main@741543e`（`docs/implementation/deploy.md` §17；前置 `4580a4c` §16）；仓库头 `d000458` 仅合并部署记录，代码与 `741543e` 相同。真实 LLM 主链 E2E 已在生产 `4580a4c` 通过一次（#52，仅 1 次生成 + 1 次闲聊，额度有限）；仍未验证：真实 Composio OAuth/连接器、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级分支线上（仅离线测试）、真实 LLM Eval 套件与 `planned` 套件；SRE 待办（deploy §7 #6/#7/#8/#10）仍待办；未配置的服务显式失败，不伪造成功。 |

**Owner 待办（提交前，未自动执行）**：
1. 填写并提交飞书副本第 4 节（复制上表字段，标题标注姓名）。
2. 可选：录制 2–3 分钟演示视频、补充 AI 工具账单截图（按实际使用情况）。
3. 最终 review 本批文档变更；如满意，由 owner 执行 commit/push/开 PR（本分支未 push、未开 PR）。
4. 确认接受剩余未验证项与残余风险（真实 Composio/真实 GitHub 技能安装/真实 AIGC/浏览器真实 HITL 暂停恢复/D1 降级线上/真实 LLM Eval 套件与 `planned` 套件/SRE 待办/安全矩阵 5 项 accepted risk）。
5. 演示前确认模型额度充足并提前生成示例版本（真实生成实测约 276.6s，仅验证过 1 次）。

## 5. 本分支改动范围与提交前确认

- [x] 文档：`README.md`（重写）、`docs/eval-report.md`（新增）、`docs/demo-script.md`（新增）、`docs/submission-checklist.md`（新增）、`THIRD_PARTY_NOTICES.md`（新增）、`docs/implementation/evidence/w3/eval-mock.json`（本次实测输出）。
- [x] 配置示例：`.env.example`（补充占位符；无真实值）。
- [x] `LICENSE` 核对（MIT 保留，无改动）。
- [x] 本次 `gate-final-2` 仅改文档：`README.md`、`docs/eval-report.md`、`docs/demo-script.md`、`docs/submission-checklist.md`、`docs/implementation/gate-final.md`、`docs/implementation/plan.md`（按终态事实更新，未改业务代码）。
- [x] 未修改 `app/`、`frontend/`、`builder_sandbox/`、`tests/`、`alembic/`、`deploy/`；未 push、未开 PR、未改飞书。
- [x] item 137 已解决：owner 选定 `opencode-go-gmail`（`openai_like` / `deepseek-v4.1-flash`，#43 / `03b0701`）；真实 LLM 线上主链 E2E 已在生产 `4580a4c` 通过（#52）；#50/#51、#53、#47 已修复部署（`4580a4c` / `741543e`）。
- [ ] 负责人最终确认：填写飞书副本第 4 节并提交；可选录制演示视频与 AI 工具账单截图；最终 review、commit/push 与开 PR（本分支未 push）；确认接受剩余未验证项与残余风险（真实 Composio/GitHub 技能/AIGC/浏览器真实 HITL/D1 降级线上/Eval planned 套件/SRE 待办/5 项安全 accepted risk）。
