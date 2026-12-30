# W10 质检后续清单（P1 / P2）

> 对应 `docs/quality/2026-12-29/SUMMARY.md` §3 的结构化版本，便于逐项跟踪。
> 已完成项（#102、#106–#110、#102）不在此重复，见 SUMMARY §2。
> 最后更新：2026-12-29（安全事件见下方「0. 密钥泄露风险确认与修复」）。

## 0. 密钥泄露风险确认与修复结果

| 项 | 结论 |
|---|---|
| 风险 | **线上公网演示 `main@fc27a49` 存在 F-01 密钥外带漏洞**：匿名 owner 可 `GET /api/providers/secret-refs`（返回 `SYSTEM_LLM_API_KEY`，`configured=true`），并在旧代码下把该 ref + 任意外部 `base_url` 配成 owner Provider 调 `/test`，服务端会把真实 DeepSeek key 作为 Bearer 发到攻击者主机。来源：`docs/quality/2026-12-29/01-backend-review.md` F-01（公开仓库内已有完整描述）。 |
| 仓库秘钥扫描 | 工作区 + 全部 git 历史扫描无真实密钥：仅测试夹具 `sk-abcdef1234567890`、文档记载的扫描命令/历史结果；GitHub secret scanning 0 alert；仅 `.env.example`（占位）与 spike 示例。 |
| 影响范围 | 真实值仅 `SYSTEM_LLM_API_KEY`；`COMPOSIO_API_KEY` / `GITHUB_TOKEN` 等不在 owner 可引用名单（DB `provider_configs` 仅 1 条 system 默认 DeepSeek）。 |
| 利用痕迹 | DB `provider_configs` 无 owner 行；web 日志窗口内 `/api/providers*` 仅 GET、无 POST/PUT/PATCH/DELETE。**无证据表明被利用，但不能排除**；建议轮换 DeepSeek key。 |
| 修复（代码） | `#106 W10-FIX-A`（`1bbf21a`，已合入 main `1ba2633`）：owner/system secret scope 分离（owner 不可引用 `SYSTEM_LLM_API_KEY` 与 `BASE_SECRET_REFS` 运维 ref）、owner `base_url` SSRF 校验（loopback/私网/metadata/DNS 解析）、`tests/test_w10_fix_security.py` 15 项回归。 |
| 修复（部署） | **已于 2026-12-29 11:44Z 上线 `main@1ba2633`（Bangkok；`deploy-log.md` §25、issue #111）**。实测复核：`GET /api/providers/secret-refs` 不再含 `SYSTEM_LLM_API_KEY`（7 项 owner ref 全部 `configured=false`）；`POST /api/providers` 用该 ref 返回 **422 `invalid_api_key_ref`**；`base_url` 指向 loopback / 169.254.169.254 均 **422 `invalid_base_url`**，未创建 probe provider；`/health/ready` ok；新 bundle `index-eiVR6eTW.js`；sandbox 新 securityContext + initContainer 且无 `COMPOSIO_API_KEY`；worker_id=19 周期任务 5 成功/0 失败、日志 0 ERROR/Traceback。 |
| 后续动作 | ① **轮换线上 DeepSeek key**（需 Alfred 在 DeepSeek console 操作，再更新 `llm-credentials` Secret）；② `WEBHOOK_SECRET_KEY` 纳入 Secret（见 P1-1）；③ 长期：给匿名/共享演示环境加访问控制，避免公开可写 demo。 |

## 1. P1（应尽快：安全、数据正确性、可靠性）

| # | 主题 | 现状 / 风险 | 依据 | 建议动作与验收 | 规模 |
|---|---|---|---|---|---|
| P1-1 | `WEBHOOK_SECRET_KEY` 生产未配置 | 未设时回退 `SHA256("super-atoms:webhook-master:" + DATABASE_URL)`；拿到 DATABASE_URL 即可推导全部 webhook 签名密钥并伪造入站事件；ConfigMap 无该键 | F-23、`app/domain/webhooks.py:50-60` | 生产建 Secret 并在 web/worker 引用（缺失时 fail-fast）；写进部署检查清单；回归测试 | S |
| P1-2 | owner 没有自己的密钥存储 | FIX-A 后 owner Provider 只能引用「未配置」的非运维 ref（运行期 `provider_key_missing`）；要支持自带模型 key 需真正的 owner secret store | F-01 修复副作用 | 设计 owner secret store（加密存储/按 owner 隔离），或系统代理 endpoint 白名单；补迁移与 API | L |
| P1-3 | 沙箱隔离不彻底 | S-01 只做构建期静态拦截，同 uid 同进程仍可访问 `/tmp/build` 兄弟目录；WebSocket 仅静态校验；Pod 加固 manifest 未部署验证 | S-01、FIX-D 残余 | 每请求 Pod / 独立 uid / gVisor/nsjail；部署后验证 sandbox Pod securityContext | L |
| P1-4 | 多副本前提失效 | 限流、事件锁、SSE 槽位、run 并发信号量均为**进程内**；扩到多副本会 N× 限流并绕过 run 准入（ticket 级 run claim 已 DB 化） | HA-01/19/36 | 限流/锁/槽位迁到 DB 或 Redis；加副本=2 集成测试 | M |
| P1-5 | 自动备份未落地 | **已修复**（issue #112，deploy-log §26）：init 容器改非 root（依赖 `fsGroup: 10001`）+ `timeZone: Asia/Shanghai`；手动 Job `pg-backup-verify-20261230041238` 产出 `super-atoms-20261230T041244Z.dump`（7,702,878 B，`pg_restore --list` TOC 414 条，可恢复性抽检通过）；**离节点副本仍未解决**（PVC 与 `pvc/data` 同节点） | I-02、FIX-D 未完成部分 | 补离节点副本 + 定期恢复演练；纳入部署检查 | S |
| P1-6 | 孤儿 inbox 事件停在 `received` | 非 transactional outbox；`_enqueue_*` 失败只 warning；`recover_stalled_jobs` 只覆盖 `doing` job | FIX-B 残余、F-03 | 周期重扫 `received` 事件 + 指标；回归测试 | S |
| P1-7 | TLA+ 规格陈旧 / 缺模型 | `HitlResume.tla`（缺 watchdog failed、两步 STOP）、`PublishPointer.tla`（缺 failed 版本/preview link）未刷新；Version/Build 管线与 Idempotency 无模型；CI 未跑 TLC | `03-formal-gaps.md` | 刷新 2 个规格 + 新增 2 个模型；CI 跑 TLC（或 nightly） | M |
| P1-8 | 锁序不一致可致 40P01 死锁 | `restore_version` 与 manual edit 落库路径锁序相反 | F-08 | 统一锁获取顺序（先 version 后 project 等）并加并发回归测试 | S |
| P1-9 | owner API 可任意迁移 Issue 状态 | `PATCH /api/issues/{id}` 无 `in_review→done` 硬约束；只有 Milo 工具被禁止写 done | P1-1 部分 | 加状态迁移矩阵校验（409/422）；ADR-0018 同步；回归测试 | S |
| P1-10 | 沙箱测试不自包含 | 新 worktree `npm test` 需先联网 `warm-cache`；本地与 CI 两条路径 | `02-frontend-infra-review` | 测试脚本自动预热/离线缓存随仓；`npm test` 一条命令 | S |

## 2. P2（体验、质量债、边界）

| # | 主题 | 现状 / 风险 | 依据 | 建议动作 | 规模 |
|---|---|---|---|---|---|
| P2-1 | 无项目删除/归档 | DELETE 返回 405；人物志唯一 P1 | `09-persona-ux-test.md` | 补 DELETE/归档 API + 前端确认；级联清理设计 | M |
| P2-2 | 新建项目双入口两套表单 | 首页「新建项目」与侧栏 `+` 行为不一致 | 人物志 | 统一为一个创建流程（同一组件/同一 API 调用） | S |
| P2-3 | 术语混用 | 工作台/工作区/会话/概要等交替出现 | 人物志、Muse | 统一 glossary（文档 + UI 文案） | S |
| P2-4 | 首页附件按钮 disabled + 开发术语 | 提示「上传附件（开发中）」等 | 人物志 | 隐藏/置灰不提示开发术语，或实现上传 | S |
| P2-5 | 空项目预览仍可点「发布」 | 无版本时空预览显示可发布 | 人物志 | 无 verified version 时禁用并提示下一步 | S |
| P2-6 | 32k 输入静默截断 | 超出长度无提示/计数 | 人物志 | 前端计数 + 超限校验提示 | S |
| P2-7 | 新会话无确认/命名、不可删 | 关闭仅 `sessionStorage` 本地隐藏，后端无 DELETE | 人物志、W6-1b 已知限制 | 会话删除/重命名 API + UI | M |
| P2-8 | 无效项目 UUID → 6 个 404；`/todo` 文案开发者化 | 错误页文案/数量不友好 | 人物志 | 统一 404 页 + 单次请求收敛 | S |
| P2-9 | 工作台页签不进 URL | 刷新回到概要 | 人物志 | tabs 同步 query param | S |
| P2-10 | 移动端触控目标过小 | 89 个 <28px（18×18 关闭按钮等）；9.5–10.5px 小字 | 人物志 | 最小 28–32px 触控目标、字号下限 11px | M |
| P2-11 | 预览页 Cloudflare beacon CSP console 报错 | 应用子域严格 CSP 有意拦截，但控制台噪音 + 指标丢失 | 视觉回归 | 文档说明 or 应用页也放开 cloudflareinsights（评估） | S |
| P2-12 | 重复 API 请求 | 3 分钟流程 164 响应（conversations 39、projects 15） | 人物志 | 合并查询/cache/去重 | M |
| P2-13 | 首页消息在 HTTP 线程同步调 LLM 路由 | 慢 LLM 会占用事务/连接池 | F-09 | 移到 worker/短事务 + 占位消息 | M |
| P2-14 | webhook 先判 enabled 再验签 | 仅凭 UUID 可探测 enabled/disabled；垃圾请求耗限流桶 | F-24 | 先验签再判 enabled；失败签名独立限流 | S |
| P2-15 | bootstrap 只按 IP 限流 600/min | 可批量创建 owner | F-25 | 更严的 bootstrap 限流 + 检测 | S |
| P2-16 | `get_db` 异常不 rollback | 26 处 handler 补偿代码 | pstack F12 | 统一 session 生命周期/自动 rollback，删补偿 | M |
| P2-17 | `milo_tools.py` 样板重复 | 23 个工具重复包装 | pstack | 抽出通用工具工厂 | S |
| P2-18 | 常量/逻辑分叉 | `ACTIVE_TICKET_STAGES` 4 份（canvas 含 blocked）；`project.updated` payload 4 份；`_now()` 5 份；`asRecord` 多处 | pstack F1/F4/F7/F25 | 单一来源（constants/helper） | S |
| P2-19 | `types.ts` 手写契约已漂移 | 1288 行手写；缺 conversation_id、phantom owner_name；无契约测试 | pstack F13/F16/F18 | 从 OpenAPI 生成或加 schema 契约测试 | M |
| P2-20 | 类型弱化 / 强转 | 响应模型枚举退化为 `str`；事件边界 `as` 强转、`as unknown as` 多处 | pstack F17/F19 | 恢复枚举 + zod 校验边界 | M |
| P2-21 | 测试脆弱 | monkeypatch 私有函数 30+；提示词整句断言 | pstack F30/F32 | 公开接口/行为断言规范 | M |
| P2-22 | 既有 flaky 测试 | `test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted` 真实时钟边界（两次命中） | W8/W10 | 冻结时钟或 ±360s 容差 | S |
| P2-23 | Muse 复核 4 条部分完成 | 抽屉/弹窗退出动画、折叠真实高度过渡、全量 Button loading 统一、发布确认条统一、工作区分段控件运行角标、EventsBadge 12s 计时测试 | `08-ux-motion.md` | 逐条补齐 | S |
| P2-24 | a11y 缺口 + 死代码 | Issue 抽屉无 `aria-modal` 等；`applySnapshot` 未用 | F-05、pstack | aria 属性 + 焦点管理；删/用 `applySnapshot` | S |
| P2-25 | 入口 bundle 偏大 + 首测偶发 33s | 入口 ~122KB gzip；sandbox 首测 33s 一次未复现 | perf、visual | 路由级代码分割继续瘦身；观测 sandbox 首请求 | M |
| P2-26 | ≥5 个 env 绕开 Settings | `WATCHDOG` 等直接 `os.environ` | pstack | 收拢到 Settings + `.env.example` | S |
| P2-27 | 镜像供应链固定/非 root init 部分完成 | I-05 仅部分 | FIX-D | 固定 digest、非 root initContainer | S |
| P2-28 | 文档/契约持续守护 | W10 修了 26 条差异，但无 CI 守护（文档链接检查 / OpenAPI 快照） | `10-doc-drift.md` | CI 加 markdown link check + OpenAPI schema snapshot | S |

## 3. 后续功能（Roadmap，摘要）

1. 账号体系 + 配额（注册/登录、账号级配额、网关限流、多副本共享限流存储）。
2. 项目/会话管理：删除、归档、重命名、回收站、会话命名确认、页签入 URL。
3. owner 自带模型密钥安全存储或受控代理 endpoint。
4. 真实外部集成实测：Composio 浏览器 OAuth 同意往返、真实 AIGC 媒体、真实 GitHub 技能安装。
5. Scout 独立路由（当前 Ticket 仍以 nova 启动）；`awaiting_review` 接线或移除；Issue owner 验收流硬约束。
6. 可观测性/运维：OTel 指标、SLO、告警、自动备份 + 离节点副本 + 恢复演练。
7. 真实 LLM Eval（当前 eval mock；真实 LLM 仅单次主链样本）。
8. 性能续项：sandbox 浏览器复用、owner auth cache、token-budget 查询合并、SSE 轮询优化、前端入口拆分。
9. 协作/富媒体：多用户协作、评论、分享权限、AIGC 视频。
