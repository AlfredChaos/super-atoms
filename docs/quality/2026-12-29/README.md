# W10 质量审计报告索引（2026-12-29）

> **这是什么**：W10 阶段（2026-12-29）对 `main@f69bf9f` 做的独立质量审计与回归证据索引。每份报告独立成文，结论与证据以原文为准。
> **基线**：审计基于 `main` @ `f69bf9f`；修复已合入 `main@21f6652`（总览与遗留清单见 [`SUMMARY.md`](SUMMARY.md)）。
>
> **部署状态**：W10 修复（含 #106 W10-FIX-A 安全修复）已于 2026-12-29 11:44 UTC 上线 `main@1ba2633`（Bangkok；部署记录见 [`../../implementation/deploy-log.md`](../../implementation/deploy-log.md) §25）。
> **文档地图**：见 [`../../README.md`](../../README.md)。

## 1. 报告一览

| 编号 | 报告 | 主题 | Issue | 结论摘要 |
|---|---|---|---|---|
| W10-1 | [`01-backend-review.md`](01-backend-review.md) | 后端独立评审（只读） | #96 | 25 findings（2 P0 / 3 P1…）；Top5 风险与修复建议 |
| W10-2 | [`02-frontend-infra-review.md`](02-frontend-infra-review.md) | 前端 + 构建沙箱 + 基础设施评审 | #97 | 评审前端交互/可访问性、沙箱隔离与 K8s/CI 配置 |
| W10-3 | [`03-formal-gaps.md`](03-formal-gaps.md) | TLA+ 形式化验证覆盖评估与缺口 | #98 | 3 个 TLA 规格可运行且核心协议一致，标出规格陈旧/遗漏 |
| W10-4 | [`04-pstack-scan.md`](04-pstack-scan.md) | pstack 技能静态扫描 | #99 | 对 `app/`、`frontend/src/`、`builder_sandbox/`、`tests/`、`skills/`、`docs/` 的自定义质量扫描与清理清单 |
| W10-5 | [`05-assumptions.md`](05-assumptions.md) | 历史坑回归测试 + 隐含前提审计 | #100 | 补充回归测试与非量化教训，列出隐含前提 |
| W10-6 | [`06-perf.md`](06-perf.md) | 性能第二轮摘要 | #101 | 排除第三方 LLM 时延后的业务层单请求优化与量化（完整表见 [`../../engineering/performance-round2.md`](../../engineering/performance-round2.md)） |
| W10-7 | [`07-redundancy.md`](07-redundancy.md) | 冗余削减（死代码/重复/未用导出） | #102 | 88 文件，+235/-3,921，净 **-3,686 行**；18 个孤立前端模块、29 未用导出、6 个未用 npm 依赖 |
| W10-8 | [`08-ux-motion.md`](08-ux-motion.md) | UX / 微动效与加载机制提升 | #103 | 19 条前端加载/微动效改动与验证结果（`pnpm typecheck/test/build`） |
| W10-9 | [`09-persona-ux-test.md`](09-persona-ux-test.md) | 人物志 UX 测试（线上站点） | #104 | 多角色线上走查、缺陷与截图证据 |
| W10-10 | [`10-doc-drift.md`](10-doc-drift.md) | 文档 vs 实现一致性核对 | #105 | 26 条差异 D01–D26（API 契约、工程常量、部署手册、ADR 状态、README 文案） |

> 总览与遗留清单见 [`SUMMARY.md`](SUMMARY.md)（本轮已修项 + 仍存在缺陷/后续迭代列表）；P1 / P2 结构化跟踪表见 [`follow-ups.md`](follow-ups.md)（含 §0 密钥泄露风险确认与修复结果）。

## 2. 证据目录

| 路径 | 内容 |
|---|---|
| [`evidence/persona/`](evidence/persona/) | W10-9 人物志 UX 测试截图（首页/项目/Issue DAG/移动端/错误态等） |

其他报告的证据保存在各自正文或对应的 `docs/implementation/evidence/w10/` 等路径，按报告内链接查阅。

## 3. 修复跟踪

| 修复 | 范围 | 跟踪 |
|---|---|---|
| #102 W10-7 | 冗余削减（净 -3,686 行） | issue #102 |
| #106 W10-FIX-A | 安全：owner/system secret scope + SSRF、webhook 时间戳、Dashboard 响应头 | issue #106 |
| #107 W10-FIX-B | 可靠性：watchdog HITL、任务重试/stalled 恢复、并发 run claim、memory notes | issue #107 |
| #108 W10-FIX-C | 状态/完整性：Milo `update_issue(status=done)` 拒绝、dispatch 幂等、eval 全局写、依赖锁、request_hash | issue #108 |
| #109 W10-FIX-D | 沙箱/基础设施加固 + SSE 重连 | issue #109 |
| #110 W10-FIX-E | 文档与 OpenAPI 契约对齐（本目录 D01–D26 的文档侧修复） | issue #110 |
| #111 SEC-LIVE | 公网演示 `fc27a49` 仍暴露 F-01（#106 修复未部署）——紧急部署 `1ba2633` + 复核 | issue #111 |

## 4. 使用方式

- 先看各报告的「结论先行 / Top 10」；具体 finding 与验证命令在正文表格中。
- 文档与代码当前状态以活文档（[`../../api/README.md`](../../api/README.md)、[`../../engineering/`](../../engineering/README.md)、[`../../adr/`](../../adr/README.md)）为准；本目录是 2026-12-29 基线上的审计快照，不随后续实现改写。
