# 实施文档（Implementation）

> 实施计划、切片、门禁结论、部署证据与复盘。文档宏观地图见 [`../README.md`](../README.md)。

## 1. 文档一览

| 阶段 | 文档 | 内容 |
|---|---|---|
| 计划（历史） | [`plan.md`](plan.md) | 24h 阶段（T0→S0→S1→W2→W3）、切片原则、编排与门禁、DAG/并行波次/关键路径、回退矩阵；**已执行完毕** |
| 切片（历史） | [`issues.md`](issues.md) | 38 个实施切片的 Goal / Scope / Acceptance / 依赖 / 并行标记 |
| T0 | [`spike-report.md`](spike-report.md) · [`spikes/`](spikes/) | 六路 spike 结论、关键实测、契约冻结清单、回退决策 |
| 门禁 | [`gate-s0.md`](gate-s0.md) · [`gate-s1.md`](gate-s1.md) · [`gate-w2.md`](gate-w2.md) · [`gate-final.md`](gate-final.md) | 各里程碑结论、finding 分诊与证据索引（`gate-final` 为最终结论） |
| 部署 | [`deploy.md`](deploy.md) · [`deploy-log.md`](deploy-log.md) | 运行手册（配置 / 流程 / 回滚 / SRE 待办）与按时间顺序的部署历史 |
| 证据 | [`evidence/`](evidence/) | 门禁证据：`s0/ s1/ s2/ w2/ w3/ w4/ w6/ w7/ w8/ final/`（不含密钥与个人数据） |
| 复盘 | [`../retrospective.md`](../retrospective.md) | 对照笔试要求、完成度自评、时间线、后续优先级、已知缺口 |

## 2. 执行流程与状态（2026-12-29）

```mermaid
flowchart LR
  T0["T0 Spikes<br/>契约冻结"] --> S0["S0 脚手架"] --> S1["S1 纵向主链"] --> W2["W2 并行铺开"] --> W3["W3 加固交付"] --> W4["W4–W9<br/>真实 LLM · 迭代 · 深潜"]
```

| 项 | 状态 |
|---|---|
| GATE-T0 / S0 / S1 / W2 / FINAL | 通过；FINAL 结论 **GO（带残余风险）**，见 [`gate-final.md`](gate-final.md) §9 |
| 生产部署 | Bangkok k3s；最新部署 SHA 与验证见 [`deploy-log.md`](deploy-log.md) §24 与 [`gate-final.md`](gate-final.md) |
| 真实 LLM 主链 E2E | 通过一次（#52，证据 [`evidence/w4/e2e-retest/README.md`](evidence/w4/e2e-retest/README.md)） |
| 未验证项 | 真实 Composio 浏览器 OAuth 同意往返、真实 AIGC、真实 GitHub 技能安装、浏览器内真实 HITL 暂停/恢复等——见 [`../retrospective.md`](../retrospective.md) §5 |
| 文档一致性核对 | 2026-12-28 W7-DOCS 完成，记录见 [`../engineering/docs-audit.md`](../engineering/docs-audit.md) |

## 3. 约定

- 契约以 [`../api/`](../api/README.md)、[`../architecture/`](../architecture/README.md)、[`../adr/`](../adr/README.md) 为准；本目录只写计划、执行记录与证据。
- 门禁与切片验收见 [`plan.md`](plan.md) §7 与 [`issues.md`](issues.md)；证据存放在 `evidence/<milestone>/<run>/`，清理后保留。
- 验证脚手架：`verify-super-atoms` 项目 skill（`.agents/skills/verify-super-atoms/`，按 pstack `create-verification-skill` 规范）。
- 延伸阅读：[工程深潜](../engineering/README.md) · [复盘](../retrospective.md) · [演示视频提案](../video-proposal.md)
