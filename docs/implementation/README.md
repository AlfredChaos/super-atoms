# 实施文档（Implementation）

| 文件 | 内容 |
|---|---|
| [`plan.md`](plan.md) | 实施计划：24h 阶段（T0→S0→S1→W2→W3）、切片原则、编排与门禁、DAG/并行波次/关键路径、回退矩阵、风险与下一步 |
| [`issues.md`](issues.md) | 38 个实施切片的完整清单（Goal / Scope / Acceptance / 依赖 / 并行标记），与 Linear Super Atoms 项目对应 |
| [`spike-report.md`](spike-report.md) | **T0 产出（2026-12-28）**：T0-01..06 spike 汇总、关键实测与实施约束、契约冻结清单、回退决策与未验证项 |
| `deploy.md` | **S0/W3 产出（待创建）**：部署、配置、回滚说明 |
| `evidence/` | 里程碑门禁证据（`s0/`、`s1/`、`w2/`、`w3/`、`final/`；不含密钥/个人数据） |

## 约定

- 契约以 [`../api/`](../api/README.md)、[`../architecture/`](../architecture/README.md)、[`../adr/`](../adr/README.md) 为准；本目录只写实施计划、切片与证据。
- 每个 slice 的验收在 [`issues.md`](issues.md)（以及 Linear issue body）；门禁执行见 `plan.md §7`。
- 门禁证据保存于 `docs/implementation/evidence/<milestone>/<run>/`，清理后仍需保留。
- 验证脚手架：`verify-super-atoms` 项目 skill（S1-08 创建；按 pstack create-verification-skill 规范）。

> 当前状态（2026-12-28）：规划完成，尚未开始运行时实现、尚未派单。
