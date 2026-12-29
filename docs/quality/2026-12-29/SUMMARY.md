# W10 质检总览与遗留清单（2026-12-29）

> **这是什么**：交卷后一次完整研发流程质检的收口记录：10 份审计报告（`01`–`10`，见 [`README.md`](README.md)）、修复轮（#102、#106–#110）、最终验证数字，以及仍未修的缺陷 / 后续迭代与功能列表。
> **基线**：`main@f69bf9f`（审计）→ 修复后 `main@21f6652`（本文件提交后 main 进一步前进）。
> **任务范围**：代码评审 / 文档差异 / 潜在 bug / TLA+ / 冗余与 pstack / 性能 / 冗余削减 / 微动效 / 人物志测试 / 历史 bug 测试化与隐含前提。

## 0. 最终验证（最后一次改动后实跑）

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端 lint | `uv run ruff check .` | All checks passed |
| 后端测试 | `uv run pytest -q` | **640 passed, 1 skipped**（235.22s） |
| 前端 | `pnpm typecheck` / `pnpm test` / `pnpm build` / `pnpm lint` | 通过；**43 files / 332 tests**；build 通过；lint exit 0（仅既有 warning） |
| 沙箱 | `cd builder_sandbox && npm test` | **76 passed / 0 failed**（含新增 6 项安全回归） |
| K8s manifests | `kubectl kustomize deploy/k8s` | 渲染 14 个资源 |
| 线上 | `https://super-atoms.alfred-develop.online` | 仍部署 `main@fc27a49`（W10 合并**未部署**）；`/health/ready` 200 |

## 1. 审计产物（9 路并行 + Muse 复审）

| 报告 | 内容 | 关键结论 |
|---|---|---|
| [`01-backend-review.md`](01-backend-review.md) | 后端独立评审（25 findings：2 P0、3 P1、…） | P0：owner Provider 可用系统 key 打任意 base_url（密钥外带/SSRF）；watchdog 30 分钟误杀 awaiting_answer HITL 工单；P1：任务默认不重试/无 stalled 恢复、Milo 流式崩溃永停 processing、asset_job 永停 running、同 assignment 可并发双 Nova run |
| [`02-frontend-infra-review.md`](02-frontend-infra-review.md) | 前端 + builder_sandbox + K8s/CI（18 findings） | P1：沙箱构建期 `process.getBuiltinModule` 可跨请求读写 /tmp/build（PoC 证实）；P2：Pod 加固缺口、web readiness 探针未切 `/health/ready`、SSE 15s 后永久停用、无自动备份 |
| [`03-formal-gaps.md`](03-formal-gaps.md) + `formal/TicketLifecycle.tla`、`formal/IssueDag.tla` | TLA+ 覆盖评估（18 类状态机）+ 新增 2 个规格；5 个规格 TLC 实测通过，5 组变异检查报反例 | 现有 3 个规格核心一致但有陈旧（HitlResume 缺 watchdog failed/两步 STOP；PublishPointer 缺 failed 版本/preview link）；Issue DAG 与 Ticket 生命周期为最大缺口 |
| [`04-pstack-scan.md`](04-pstack-scan.md) | pstack 18 个 SKILL 透镜扫描（33 findings / 10 类）+ Top10 便宜修复 | 主要风险：`types.ts` 1288 行手写契约已漂移、`ACTIVE_TICKET_STAGES` 4 份分叉、`get_db` 异常不 rollback 导致 26 处补偿；无 TODO/FIXME、无 any/ts-ignore |
| [`05-assumptions.md`](05-assumptions.md) + [`lessons-and-pitfalls.md`](../../engineering/lessons-and-pitfalls.md) + [`hidden-assumptions.md`](../../engineering/hidden-assumptions.md) | 36 历史坑 → 14 新回归测试（其中 3 个 strict xfail 暴露 P1）；36 条隐含前提（18 证明 / 11 反例 / 7 风险） | 3 个 P1 暴露：Milo 可写 done、memory notes 未注入、dispatch 幂等顺序；7 条待定风险（多副本、备份、atomsdb 鉴权等） |
| [`06-perf.md`](06-perf.md) + [`performance-round2.md`](../../engineering/performance-round2.md) | 性能第二轮 + 6 项优化 | 确定性收益：messages payload -89.3%、projects -89.9%、SPA entry JS -68.2%、并发 50 错误率 0%；延迟受共享机器噪声影响仅方向性；100x 端到端不可达（单进程/PG/JSON 下限） |
| [`07-redundancy.md`](07-redundancy.md) | 冗余削减：88 文件，+235 / -3,921，**净 -3,686 行** | 40+ 死符号、8 组重复 helper、18 个孤立前端模块（~2,600 行）、29 未用导出、6 个未用 npm 依赖 |
| [`08-ux-motion.md`](08-ux-motion.md) | Muse 复审 12 条（P0×5/P1×6/P2×1）+ 实现 | 7 条完整落地 + 4 条部分（motion token、骨架屏/延迟加载、StatusToast、Button loading、中文错误映射、预览切设备不重载、拖拽去橡皮筋、抽屉焦点陷阱、回到最新胶囊、运行态标题…） |
| [`09-persona-ux-test.md`](09-persona-ux-test.md) | 4 种人物（小白/逻辑混乱/暴躁吹毛求疵/专业）线上走查；18 缺陷（P1×1 P2×10 P3×7） | P1：无项目删除 API；P2：新建项目双入口、术语混用、附件按钮开发术语、空项目可发布、静默 32k 截断、英文原始错误、新会话不可删、移动端 89 个 <28px 触控目标、页签不进 URL |
| [`10-doc-drift.md`](10-doc-drift.md) | 文档 vs 实现 26 条差异（0 P0 / 4 P1 / 14 P2 / 8 P3） | OpenAPI 漏 201/202/302 与 media type；.env.example/Settings/ConfigMap 四套 LLM 配置；deploy.md S0 残留；ADR 状态过期；README 限流描述相反 |
| Muse 复审（清单并入 `08`） | UX/微动效线上复核 | reduced-motion 进度条满格、预览切设备重载 iframe、拖拽橡皮筋、英文错误、无骨架屏、toast 只进不出、抽屉无焦点管理、无回到底部入口、折叠硬跳、loading 不统一、窄屏运行态缺失 |

## 2. 本轮已修复（#106–#110、#102）

| Issue | 修复内容 |
|---|---|
| **#106 FIX-A 安全** | **F-01（P0）** owner 与 system 的 secret scope 分离（owner 不能引用 `SYSTEM_LLM_API_KEY` 等运维密钥；owner `resolve_secret` 不读 `os.environ`）；owner `base_url` SSRF 校验（私网/loopback/metadata/域名解析）；**F-12** webhook 超长时间戳 → 401；**Dashboard CSP** 补 `default-src`/`frame-ancestors 'none'`/nosniff/referrer-policy；Markdown 图片 `referrerPolicy=no-referrer`；`tests/test_w10_fix_security.py` |
| **#107 FIX-B 可靠性** | **F-15（P0）** watchdog 跳过 `awaiting_answer/awaiting_review` + 以 `max(started_at, resumed_at)` 计时；**F-02** 幂等任务有界重试 + 周期 `recover_stalled_jobs`；**F-03** stale Milo processing 回收 + watchdog 收敛 processing 消息/事件；**F-04** asset_job running 租约回收；**F-16** ticket 级 run claim/lease + per-ticket queueing_lock + requirement 去重；**F-17** working 路径走准入；**F-18** inbox retry 加锁并拒绝已取消工单；**F-22** watchdog 保留 STOP；**P1-2** memory notes 注入 Milo 提示词（移除对应 xfail）；`tests/regressions/test_w10_reliability.py` |
| **#108 FIX-C 状态/完整性** | **P1-1** Milo `update_issue` 拒绝 `status=done`（人工验收门）+ ADR-0018/文档同步；**P1-3** dispatch 幂等重放在前置检查之前；**F-05** Eval 全局 run 取消/裁决仅创建者或 CLI owner；**F-06** `add_dependency` 加 `lock_project` 防并发成环；**F-29** `Idempotency-Key` 比较 `request_hash` → 409；**F-10** ensure_main_conversation 加锁；**F-21** respond 过期不再提前 commit |
| **#109 FIX-D 沙箱/SSE/基建** | **S-01** 构建期危险 API 静态拦截（`process.getBuiltinModule`/`binding`/`dlopen`/`createRequire`/child_process/动态 import 等）+ 0700 目录 + 回归测试（残余：同进程同 uid，仍非完全隔离）；**S-02** sandbox.yaml 安全上下文/readOnlyRootFilesystem/emptyDir/资源限制/initContainer seed 缓存；**S-03** verify 拦截 WebSocket + 收窄 localhost 端口；**S-05** 并发信号量 2 + 断连取消；**F-01 SSE** 无限退避重连 + online/visibilitychange 即时重连 + EventsBadge 恢复 + 12s 降级轮询；**I-02** backup CronJob manifest（未部署）；**I-03** CI 加 `pnpm lint`；**I-04** migrate 去 llm-credentials、Pod 关 SA token |
| **#110 FIX-E 文档/OpenAPI** | D01–D26：OpenAPI 补 201/202/302、二进制/SSE media type、206/304/416/429、公共错误响应；.env.example / deploy.md / web.yaml readiness → `/health/ready` / ingress note / ADR-0015/0016 / README 限流说明 / 质量索引 |
| **#102 冗余削减** | 净 -3,686 行 / 88 文件；测试全过（前端 43/332、沙箱 76/76、后端 640 passed） |

> 另：合入 FIX-D 后原有的 `tests/test_w3_security_sandbox_upload.py` 2 处 manifest 断言按新口径更新（emptyDir 允许、env allowlist 新增 `SANDBOX_MAX_CONCURRENCY`）。

## 3. 仍存在的缺陷 / 后续迭代与功能（按优先级）

### P1 / 应尽快（与安全、数据正确性、可靠性相关）

1. **`WEBHOOK_SECRET_KEY` 生产未配置**：未设时回退 `SHA256("super-atoms:webhook-master:" + DATABASE_URL)`；拿到 DATABASE_URL 即可伪造 webhook。需 SRE 建 Secret 并在 ConfigMap 引用 + 文档列为必配（F-23）。
2. **owner 没有自己的密钥存储**：FIX-A 后 owner Provider 只能引用未配置的非运维 ref（运行期 `provider_key_missing`）——若产品要支持 owner 自带模型 key，需要真正的 owner secret store（加密存储/按 owner 隔离）。
3. **沙箱同 uid/同进程**：S-01 仅静态拦截，仍无法阻止未知绕过的 Node 代码访问同容器 `/tmp/build` 兄弟目录；根治需每请求 Pod/独立 uid/gVisor/nsjail；WebSocket 已拦但只验证静态；真实容器/K8s 未验证（本地无 Docker/集群）。
4. **多副本失效前提**：限流/事件锁/SSE 槽位/run 并发信号量为**进程内**；web/worker 扩到多副本会 N× 限流并绕过 run 准入（HA-01/19/36）；ticket run claim 已 DB 化，但全局/owner run 配额仍未 DB 化。
5. **无自动备份（已提供 manifest 未部署）**：`backup-cronjob.yaml` 未 apply，PVC 仍是节点本地（无离节点副本）；演示 owner 公开可写——误删/节点故障不可恢复。
6. **孤儿 inbox 事件停在 received 无周期重扫**（非 transactional outbox；`_enqueue_*` 失败只 warning）——FIX-B 的 `recover_stalled_jobs` 覆盖 doing job，但 received 事件仍未周期收敛。
7. **`formal/HitlResume.tla` 与 `PublishPointer.tla` 未刷新**（watchdog failed、两步 STOP、failed 版本、preview link）；Version/Build 管线与 Idempotency 尚无 TLA 模型。
8. **`app/domain/versions.py` 与 `version_pipeline.py` 锁序不一致**（restore vs manual edit 落库）可致死锁 40P01，未修（F-08）。
9. **owner API 仍可任意状态迁移 Issue**（`patch_issue` 无 `in_review→done` 迁移矩阵）；仅 Milo 工具被禁止写 done。
10. **默认沙箱测试需联网 warm-cache**（新 worktree `npm test` 直接失败）；CI 的预热逻辑与本地两条路径；本地无法一条命令跑沙箱测试。

### P2 / 明显摩擦、体验、质量债

1. **产品缺陷（人物志，未修）**：
   - 无项目删除/归档（P1 唯一；DELETE 405）；
   - 新建项目两入口两套表单；术语混用（工作台/工作区/会话/概要）；
   - 首页附件按钮 disabled 且提示开发术语；
   - 空项目预览仍可点“发布”；
   - 输入 32,000 字静默截断无提示；
   - 新建会话无确认/命名、不可删（仅本地隐藏）；
   - 不存在的项目 UUID 发 6 个 404；`/todo` 404 文案开发者化；
   - 工作台页签不进 URL，刷新回概要；
   - 移动端工作台 89 个可点元素 <28px（18×18 关闭按钮等）；首页 9.5–10.5px 小字；
   - 定时成功 toast 13s 不消失（UX 轮已做统一 StatusToast，该页待回归验证）；
   - 预览页 Cloudflare beacon CSP 报错（应用子域严格 CSP 有意拦截，但控制台噪音）；
   - 重复 API 请求：3 分钟流程 164 个响应（conversations 39 次、projects 15 次等）。
2. **后端**：
   - 首页 `POST /api/home/messages` 在 HTTP 线程内同步调 LLM 路由（事务/连接占用，慢 LLM 会耗尽连接池）——F-09；
   - webhook 先判 enabled 再验签（状态探测 + 垃圾请求占限流桶）——F-24；bootstrap 仅 IP 600/min，可批量建 owner——F-25；
   - `get_db` 异常不 rollback + 26 处 handler 补偿（根因修复会大幅简化）——F-12/pstack；
   - `milo_tools.py` 23 个工具重复样板/type ignore；`ACTIVE_TICKET_STAGES` 4 份分叉（canvas 含 blocked）；`project.updated` payload 4 份；`_now()` 5 份——pstack F1/F4/F7/F25；
   - 响应模型枚举退化为 `str`；`types.ts` 1288 行手写与后端已漂移（缺 conversation_id、phantom owner_name/owner）；无契约测试——pstack F13/F16/F18/F11；
   - 事件边界 `as` 强转 + 逐字段猜；`as unknown as` 多处——pstack F17/F19；
   - 测试 monkeypatch 私有函数 30+ 处；提示词整句断言脆——pstack F30/F32；
   - `formal` 模型未与代码生成关联；`WATCHDOG` 等 ≥5 个 env 绕开 Settings；
   - 既有 flaky：`tests/test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted`（真实时钟边界，W8/W10 两次命中）——应用冻结时钟重写。
3. **前端 / UX（Muse 部分完成项 + 其他）**：
   - 抽屉/弹窗退出动画、折叠高度过渡、全量按钮 loading 统一、发布确认条统一、工作区分段控件运行角标（Muse 4 条部分）；
   - `fatal` 等少量文案仍可读性一般；EventsBadge 12s 轮询无专项 timer 测试；
   - `applySnapshot` 未用；a11y Issue 抽屉无 `aria-modal` 等（F-05）；
   - bundle 入口仍 380–390KB（gzip 122KB）；sandbox 初测页面首次加载 33s 一次未复现（需再观测）。
4. **基础设施 / 文档**：
   - I-05 镜像供应链固定/非 root init（部分）；
   - 沙箱 Pod 加固/readOnlyRootFilesystem 改了 manifest 但**未部署验证**（kustomize OK，Docker 无 daemon）；
   - `.env.example`/Settings 默认值/文档示例的 LLM 配置是否已完全统一待部署复核；
   - `docs/quality/2026-12-29/` 26 条差异修复后需 CI 文档链接与 OpenAPI 快照持续守护。

### 后续功能（Roadmap / Product）

1. 账号体系与配额（匿名 owner 之外的注册/登录、账号级配额、网关限流、多副本共享限流存储）。
2. 项目/会话管理：删除、归档、重命名、回收站；会话命名/确认；工作台页签入 URL。
3. owner 自带模型密钥的安全存储（或系统代理白名单 endpoint）。
4. 真实外部集成完成度：Composio 浏览器 OAuth 同意往返实测、真实 AIGC 媒体 provider、真实 GitHub 技能安装（此前多被 mock/stand-in 覆盖）。
5. Scout 独立路由（当前 Ticket 只以 nova 启动）；`awaiting_review` 阶段接线或移除；Issue 验收流（owner `in_review→done` 硬约束）。
6. 完整可观测性：OpenTelemetry/指标、备份自动演练、离节点备份、告警；SLO。
7. 真实 LLM eval（当前 triage-20/judge-12 为 mock 跑分；真实 LLM 只有单次主链样本）与多次稳定性回归。
8. 大画布/长会话性能（前端虚拟化、请求去重与缓存、sandbox 浏览器复用、owner auth cache、token 预算查询合并、入口 split）。
9. 富媒体与协作：多用户协作、评论、分享权限；AIGC 资产生成/视频导出（roadmap 已列）。
10. 文档/形式化：HitlResume/PublishPointer 刷新，Version/Build 与 Idempotency TLA+，CI 中 `formal/run-tlc.sh` 常跑。

## 4. 口径与边界

- 所有数字来自本机实跑（`uv run pytest -q` 等）与报告中的明确证据；延迟为共享机器单次样本，仅方向性。
- 线上未部署 W10 改动（仍 `main@fc27a49`）；W10 合并的修复、UX 与性能尚未在 Bangkok 生效，需下一次部署 + 线上回归复核。
- QA 误留的共享演示项目「QA-小白待办」已从 Bangkok `super_atoms` 库删除（cascade）。
