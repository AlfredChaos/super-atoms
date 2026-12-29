# 实施文档（Implementation）

| 文件 | 内容 |
|---|---|
| [`plan.md`](plan.md) | 实施计划：24h 阶段（T0→S0→S1→W2→W3 及后续 W4–W6）、切片原则、编排与门禁、DAG/并行波次/关键路径、回退矩阵、风险与下一步 |
| [`issues.md`](issues.md) | 38 个实施切片的完整清单（Goal / Scope / Acceptance / 依赖 / 并行标记），与 Linear Super Atoms 项目对应 |
| [`spike-report.md`](spike-report.md) | **T0 产出（2026-12-28）**：T0-01..06 spike 汇总、关键实测与实施约束、契约冻结清单、回退决策与未验证项 |
| [`deploy.md`](deploy.md) | 部署、配置、密钥、回滚与上线记录（含 W4–W6 部署/冒烟结果；不含密钥） |
| [`gate-s0.md`](gate-s0.md)、[`gate-s1.md`](gate-s1.md)、[`gate-w2.md`](gate-w2.md)、[`gate-final.md`](gate-final.md) | 各里程碑门禁结论与证据索引（GATE-FINAL 为最终结论，含残余风险与未验证项） |
| `evidence/` | 里程碑门禁证据（`s0/`、`s1/`、`s2/`、`w2/`、`w3/`、`w4/`、`w6/`、`final/`；不含密钥/个人数据） |

## 约定

- 契约以 [`../api/`](../api/README.md)、[`../architecture/`](../architecture/README.md)、[`../adr/`](../adr/README.md) 为准；本目录只写实施计划、切片与证据。
- 每个 slice 的验收在 [`issues.md`](issues.md)（以及 Linear issue body）；门禁执行见 `plan.md §7`。
- 门禁证据保存于 `docs/implementation/evidence/<milestone>/<run>/`，清理后仍需保留。
- 验证脚手架：`verify-super-atoms` 项目 skill（S1-08 创建；按 pstack create-verification-skill 规范）。

> 当前状态（2026-12-28）：P0 运行时实现、W2–W6 迭代与 GATE-FINAL 已完成（结论 GO 带残余风险）；真实 LLM 主链 E2E 通过一次，真实暂停 run 的 HITL、真实 Composio/AIGC 仍未验证（详见 [`gate-final.md`](gate-final.md) §9）。架构/ADR/API 文档已于 W7-DOCS 与实现核对，记录见 [`../engineering/docs-audit.md`](../engineering/docs-audit.md)。
>
> 延伸阅读（W9-D #93）：[工程深潜索引](../engineering/README.md)、[项目复盘](../retrospective.md)、[演示视频提案](../video-proposal.md)。
