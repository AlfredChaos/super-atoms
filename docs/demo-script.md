# Super Atoms 5 分钟演示脚本

> **适用对象**：`https://super-atoms.alfred-develop.online` 当前工作台（路由与文案以 `frontend/src` 为准，2026-12-28）。  
> **核心口径**：演示必须明确区分 **真实运行** 与 **mock/seed 前置数据**；不要声称未验证的外部服务“已接通”。生产 LLM 为 owner item 137 选定的 `opencode-go-gmail`（`openai_like` / `deepseek-v4.1-flash`，#43）；**真实 LLM 线上主链 E2E 已于 2026-12-28 在生产 `4580a4c` 通过一次**（#52：`你好` 闲聊 + 生成 276.6s → V1 已验证 10/10 → 预览/发布/atomsdb 持久；证据 [`implementation/evidence/w4/e2e-retest/README.md`](implementation/evidence/w4/e2e-retest/README.md)），因此真实路径可用，但**只测过 1 次生成 + 1 次闲聊，模型额度/耗时有限**。仍未验证：真实 Composio OAuth/连接器、真实 GitHub 技能安装、真实 AIGC、浏览器内真实 HITL 暂停/恢复、D1 降级分支线上（仅离线测试）、`build-5`/`concierge-8`/`connector-6` 套件（详见 [`../README.md`](../README.md) §5、[`implementation/gate-w2.md`](implementation/gate-w2.md) 与 [`implementation/gate-final.md`](implementation/gate-final.md)）。

## 0. 演示前准备（约 3 分钟，不计入 5 分钟）

1. **窗口**：优先使用 ≥ 1024px 宽桌面浏览器（推荐 1440×900）；W3-02 起 <1024px 改为紧凑顶栏 + 滑出式导航，工作区用「聊天 / 工作区」切换，390×844 可用（已移除旧“需要更宽的窗口”占位）；画布/表格等复杂页面在桌面视图更完整。
2. **健康检查**：打开 `https://super-atoms.alfred-develop.online/health/ready`，确认 `200` 且 `database/migrations/system_provider/asset_store=ok`。
3. **准备一个“可发布”的项目与 V1**（二选一，务必在演示时说明是哪一种）：
   - **真实生成路径（生产已验证一次，2026-12-28）**：生产 `4580a4c` 上真实生成 `你好` 与待办应用均跑通：Nova→Pip 约 **276.6s** 产出 `V1 · 已验证`（自检 10/10），预览/发布/atomsdb 持久化通过（#52，证据见上）。**额度/耗时注意**：只测过 1 次真实生成，模型额度/限流有限，建议**提前**在 `/` 输入一句话并等待生成，不要现场等 4–5 分钟或反复重试；完成后再演示。若 key 无效、超时或失败，会显示错误/系统问题卡，准备 fallback。后续 #53 活动卡文案修复已随 `main@741543e` 部署（[`implementation/deploy.md`](implementation/deploy.md) §17）。
   - **Seed/前置数据路径（验收已用）**：本地栈用 `.agents/skills/verify-super-atoms/scripts/seed_precondition.py` 写入 `V1(verified)` + dist artifact（这是 Nova/Pip 的 stand-in，演示时明确说“这是为演示准备的前置版本，不是本次现场生成”）。线上若没有真实生成成功的版本，不要用未标注的假数据；改用本地栈演示或提前说明限制。
4. **准备审批/HITL 场景**（二选一，说明来源）：
   - 真实：某次 Agent run 因工具审批/提问暂停生成 `approval`/`question` 卡片（需要可用模型与触发条件；**2026-12-28 真实 LLM 线上 E2E 未走到该分支，浏览器内真实 HITL 暂停/恢复仍未验证**）。
   - Stand-in：本地栈把一条 pending `request` + `card` 写入项目会话（或使用 Connectors 页的 mock OAuth 授权请求，卡片出现在工作区主聊天）；可展示卡片渲染、`/api/requests/{id}/respond` 幂等与 `待你处理` 更新，但**不能证明真实 paused run 被恢复**。
5. **准备应用演示数据**：确认 `V1` 的示例应用含 `window.atomsdb` 表单。仓库验证 fixture 是“山野咖啡预约页”（字段 `你的名字`、`预约时段`，按钮 `提交预约`，状态 `预约已保存`）；线上演示请使用你已发布且可交互的应用。
6. **另一个标签页**：登录/匿名会话是浏览器 Cookie 自动建立；发布后可直接点面板链接，无需手工复制。
7. **不要暴露**：DevTools 里不要展示 Cookie、任何 `.env`、真实 API key；不打开线上数据库/集群终端。

---

## 1. 5 分钟主流程

| 时间 | 步骤 | 页面/路由 | 操作与当前 UI 文案 | 真实/mock 标注 | 前置条件 |
|---|---|---|---|---|---|
| 0:00–0:20 | 开场：是什么 | 任意 | “Super Atoms 是一个 Always-on Super-agent App Studio：一句话做应用、不关机运行时、Milo/Nova/Pip/Scout 团队、Eval 2.0、连接器。今天 5 分钟走主链；明确区分真实能力和 mock/未验证项。” | — | — |
| 0:20–0:50 | 首页 | `/` | 指认大标题「**不与 Bug 鏖战，只与创意同行**」、副标题「从需求到可运行代码，Milo 帮你持续迭代，让你的想法真正落地」、输入框「描述你想做的产品」、按钮「发送需求」、服务端建议 chips（当前文案：「做一个可添加和勾选待办的网页」「做一个咖啡店预约页」「做一个活动报名落地页」）、「由 Milo 接待 · 默认项目：未命名项目」；可展开「新建项目」。 | 首页/建议/新建项目是真实 API；无需登录（首访 bootstrap 匿名 owner Cookie）。 | `/health/ready` 200 |
| 0:50–1:40 | 一句话生成或 seed 说明 | `/` → `/projects/<id>?conversation=<cid>` | **A（真实路径，生产已验证一次）**：输入例如“做一个山野咖啡预约页，包含姓名和预约时段，提交后保存到 atomsdb”，点「发送需求」→ 跳转三栏工作区；在聊天区观察步骤/版本卡（真实 Nova→Pip 实测约 276.6s 产出 V1 `已验证` 10/10，#52）。**建议演示前提前跑好**，现场只展示已生成版本并说明真实生成已验证一次、耗时约 4.6 分钟、额度有限。<br>**B（fallback/已准备）**：说明“本次使用已准备的 `V1 · 已验证` 前置版本（seed stand-in），没有现场调用 LLM”，直接点左导航项目进入工作区；展示版本卡「预览」/「发布」。 | A=真实 LLM（已验证一次，2026-12-28，生产 `4580a4c`；额度/耗时有限）；B=seed 前置数据（已标注）。sandbox 构建/验证本身是真实 Playwright 能力（单测 69 项通过）。 | 项目存在；B 需已 seed 的 verified V1 |
| 1:40–2:10 | 工作区与预览 | `/projects/<id>` | 三栏：左导航 / 中间聊天 `/projects/<id>?conversation=…` / 右侧 `概要 / 预览 / 画布 / 文件`。点「概要」指认 Bot 名册（Milo/Nova/Pip/Scout 动态头像与状态）、版本树、`需要你`（待处理请求）。切「预览」：选版本下拉 `V1 · 已验证`；若显示「预览链接尚未生成」点「生成预览链接」；iframe「应用预览」加载 `pv-<random>.*` 子域（沙箱 `allow-scripts allow-forms allow-same-origin`）；可点手机/桌面设备切换、页面选择、刷新/新标签打开。 | 预览链接、Host 路由、版本 API 为真实后端；本地无需真实网络 DNS（验证用 Host 路由映射）；线上走真实通配子域。 | 已验证版本 + 可生成 preview link |
| 2:10–2:45 | 人工审批 / HITL | `/projects/<id>` 聊天区（及 `/console`「待你处理」） | 指认聊天中的 `approval` 卡：标题、影响范围（「影响范围…」）、证据折叠、备注输入框、按钮「批准 / 总是允许 / 拒绝」；点「批准」→ 状态「已提交：批准」/重复提交显示幂等提示，卡片变为已响应「已响应，等待 Agent 继续执行。」<br>问答题卡：选择/填写后点「提交回答」。<br>切 `/console` →「待你处理」查看同一 pending 请求；可补充：运行中聊天底部显示「运行中 · 新消息会排队」，STOP 按钮 `aria-label="停止当前运行"`。 | **审批卡渲染与 `/api/requests/{id}/respond`、`always_allow` 写入规则、幂等/过期/并发由 API/集成测试覆盖**；真实暂停 Agno run 的浏览器 resume 与 worker 重启恢复**未在真实栈验证**。若用 seed 卡请明说“卡片是预置的，不演示真实 resume”；mock OAuth 请求也明确标注 `is_mock=true`。 | 存在 pending request/card（见准备 4） |
| 2:45–3:20 | 发布到线上 | `/projects/<id>` →「预览」→「发布到线上」面板 | 选「发布版本（仅已验证）」= `V1`、入口路由 `/`；在「发布 slug」输入如 `shanye-demo`（3–24 位 `[a-z0-9-]`；首次发布后锁定）；点「发布 V1」→ 状态「已发布」，出现链接 `https://<slug>.<app-domain>` 与「复制链接」；点开链接展示已发布应用。可展示「更新线上」/「下线」：点「下线」→ 弹窗「确认下线」→「确认下线」→ 线上链接立即 404，应用数据保留。 | 发布/下线/Host 隔离/应用 CSP/`/sdk.js` 为真实后端；本地真实浏览器 journey `publish-atomsdb` **12/12**（见 [`implementation/evidence/w2/publish-atomsdb/result.json`](implementation/evidence/w2/publish-atomsdb/result.json)，使用标注 seed + 本地 Host 映射）；线上部署走 Ingress/Cloudflare 通配子域。 | 已验证版本；线上域名可用；slug 未被占用 |
| 3:20–3:45 | 应用域 atomsdb 读写 | `https://<slug>.<app-domain>` | 在已发布应用中填写 `你的名字`（如 `林小满`）与 `预约时段`（如 `19:30`），点「提交预约」→ 状态「预约已保存」，列表出现「林小满 · 19:30」；刷新页面，记录仍在（`localStorage` 中匿名 `client_id` 保持，数据经 `/api/apps/<namespace>/state` 持久化）。可在 DevTools 控制台执行 `window.atomsdb.list("booking:")` 展示 1 条记录（只读检查，不改页面）。说明应用域不携带 owner Cookie、无法调用工作台 API。 | 真实 API + PostgreSQL `app_state`（journey 已实测）；本地浏览器旅程用 Host 映射作为传输 stand-in，未 mock 应用数据；线上走真实域名。示例表单以你演示应用的字段为准。 | 已发布应用可访问；应用实现 atomsdb 表单 |
| 3:45–4:25 | Console 与 Eval 2.0 | `/console`、`/eval` | `/console`：顶部「系统健康」+「刷新健康」；tabs「待你处理 / Inbox / Tickets / 决策 / 策略与记忆」；在 Inbox 展示由定时/Webhook/手动触发写入的真实事件；在「策略与记忆」展示 `observe（观察）` / `auto（自动）`、暂停开关与四个记忆文件（`instructions/notes/progress/reported`，只读/编辑按 UI）。<br>`/eval`：标题「评测」，副标题「Eval 2.0：产物评测 / Agent 评测套件、运行报告、门禁、裁判分歧与人工反馈」；勾选「使用 mock 运行」；tabs「产物评测 / Agent 评测」；「门禁总览」说明“阈值是暂定目标（未实测）；未运行显示「未知」，不能视为通过”；「评测套件」中 `triage-20`、`judge-12` 为 ready，`build-5`/`concierge-8`/`connector-6` 为 planned；点「运行评测」→ 运行历史出现新运行 → 查看运行详情（指标、case 表、limitations）、导出 Markdown、裁判分歧、人工反馈。 | Console API/SSE 与 Eval 运行写 `eval_runs` 为真实后端；**Eval 必须明确说勾选了 mock：确定性规则，不调用 LLM**（本报告/证据：[`eval-report.md`](eval-report.md)）；planned 套件不可运行（409 `suite_not_ready`）；真实 LLM 未用于 Eval 套件（线上真实 LLM 生成 E2E 见 `eval-report.md` §8，非套件指标）。 | 项目已迁移/种子；`/console` 有事件可展示；`/eval` 页面可访问 |
| 4:25–5:00 | World Canvas 与 Issues | `/projects/<id>` →「画布」；`/projects/<id>/issues` | 切「画布」：标题「World Canvas」、修订号与保存状态；`新建分组` / `刷新`；`上传素材`（PNG/JPEG/WebP/GIF、MP4/WebM、MP3/WAV、TXT/MD，≤25MB，拒绝 SVG/HTML/JS）；选择「图片/视频」+ `AIGC 提示词` → 点「生成（mock）」展示占位/素材节点（提示词含 `fail` 可演示失败重试）；画布包含 Bot 节点（Milo/Nova/Pip/Scout，默认项目已自动投影）、已验证版本/卡片节点与资产节点；可平移/缩放/分组/拖动，乐观锁 `base_revision` 冲突会提示刷新。<br>从项目列表点「Issues」进入 `/projects/<id>/issues`：标题 Issues，切换「看板」/「依赖图」；点「新建 Issue」创建；点击卡片打开抽屉，展示状态/优先级/负责人/验收清单/依赖/阻塞横幅（「已阻塞：等待 N 项依赖完成」或「依赖已全部完成，可派发。」）与「派发 Issue」。 | Canvas 数据/乐观锁/资产上传/Mock AIGC 均为真实 API，**AIGC 明确为 mock（`is_mock=true`）**；Issues 看板/DAG/抽屉为真实 API；画布小地图/粒子动画/Bot 跟随为 P1 未实现；本地验证用真实页面会话（W2 页面 14/14），线上页面可能受数据影响。 | 项目含画布/资产/Issue 可展示；窗口 ≥1024px |

> 时间不够时：优先保留 首页 → 生成/seed 说明 → 预览 → 发布/atomsdb → Eval mock；Canvas/Issues 可各用 10 秒口头带过。

---

## 2. 可选 2–3 分钟录屏大纲

录屏只展示已准备好的确定性路径，不依赖现场网络/LLM；开始前打开录屏软件与两个标签页（工作台项目 + 已发布应用）。

| 时间 | 画面 | 内容/字幕 |
|---|---|---|
| 0:00–0:15 | 工作台首页 `/` | 标题 + 一句话定位；字幕：“独立笔试项目，致敬 Atoms；如实区分真实/mock。” |
| 0:15–0:50 | 工作区 `/projects/<id>` | 三栏布局、Bot 名册、版本卡；切「预览」展示已验证 `V1` iframe；字幕：“本版本由真实 LLM 生成（2026-12-28 线上 E2E 验证一次）”或“本版本为前置 seed（已标注）”，按实际来源写，不混用。 |
| 0:50–1:20 | 聊天卡片 → `/console` | 审批卡（批准/拒绝/总是允许 + 幂等）→ 待处理列表更新；字幕：“真实暂停 run 的浏览器恢复未验证；卡片/respond 由 API 与集成测试覆盖。” |
| 1:20–1:55 | 预览 tab 发布面板 → 已发布应用 | 发布 `V1` 到 `<slug>` → 打开链接 → 表单提交 → 刷新仍保留；字幕：“真实 atomsdb API + PostgreSQL；`pv-*`/`<slug>` 子域隔离；真实生成产物已在线验证发布到 `w4-retest-oky4` 且跨刷新持久（#52）。” |
| 1:55–2:25 | `/eval` | 勾选 mock → 运行 `triage-20`/`judge-12` → 门禁通过/未知状态；字幕：“mock 确定性规则，不代表真实 LLM；阈值暂定。” |
| 2:25–2:50 | 「画布」→ `/projects/<id>/issues` | World Canvas 资产/分组 + Issues 看板/依赖图抽屉；结尾字幕：“真实 LLM 主链已验证一次（生产 `4580a4c`）；真实 Composio/AIGC/暂停 HITL/真实 LLM Eval 未验证；扩展优先级见 README。” |

录屏注意：录前清理敏感数据/通知；不要展示 `.env`、Cookie、API key；若使用 seed，画面上字幕明确标注 `seed precondition stand-in`。

---

## 3. 常见问题与现场 fallback

| 现象 | 原因 | 处理 |
|---|---|---|
| 首页/接口返回 `503 provider_not_configured` | 系统默认 Provider 未配置/密钥缺失 | 检查 `/health/ready` 与部署 Secret；演示改用已准备的 seed 路径并说明限制 |
| 发送需求后长时间无版本 / 失败卡 | 模型额度/网络失败、耗时偏长或生成未通过 Pip（真实生成实测约 276.6s，watchdog 1800s） | 真实 LLM 主链已验证一次（#52），单次约 4.6 分钟且额度有限；等待或刷新（D2/D3 已修复），若仍失败则说明原因并切到已准备的 `V1`（seed/先前产物）继续演示后段 |
| 刷新页面后 `401 unauthenticated` | 匿名 owner Cookie 丢失/被清理 | 重新加载页面触发 `POST /api/session/bootstrap`；不要展示 Cookie 值 |
| 预览 iframe 超时 | 预览链接过期/未生成/Host 路由失败 | 点「刷新」或「生成预览链接」重试；本地确认 Host 映射 |
| 发布 slug 报错 | slug 已被占用/触发保留词/格式不符 | 换一个 3–24 位小写字母数字连字符 slug；首次发布后 slug 锁定 |
| 已发布链接打不开 | DNS/TLS/Ingress 未就绪或已下线 | 先确认 `/health/ready`；检查是否已点「下线」；本地用 `curl -H 'Host: <slug>.<app-domain>'` 辅助验证 |
| `/eval` 无门禁通过 | 未运行或 `planned` 套件 | 勾选「使用 mock 运行」运行 `triage-20`/`judge-12`；`planned` 套件保持「未知」，不伪造通过 |
| 窄屏布局与预期不同 | W3-02 已改为紧凑顶栏/滑出导航抽屉与工作区「聊天 / 工作区」切换（无“需要更宽的窗口”占位） | 点左上角菜单打开导航抽屉（Esc 关闭）；工作区点「聊天 / 工作区」切换；演示推荐调宽到 ≥1024px 以看到完整画布/表格 |
| 审批卡不存在 | 没有真实暂停 run，也未预置 | 不伪造“已批准恢复”；改讲 API/集成测试覆盖与 OpenAPI 契约，或使用准备 4 的 stand-in 并标注 |
