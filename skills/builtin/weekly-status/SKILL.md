---
name: weekly-status
description: "汇总 Super Atoms 项目周报：Issue 完成度、活跃运行与阻塞、版本自检结果、定时任务与下一步建议。"
category: project
license: MIT
---

# Weekly Status

把项目当前状态整理成一份可直接发给团队/用户的周报。所有数字必须来自 Milo 工具的真实返回，不编造进度。

## 何时使用

- 用户说「写个周报」「总结一下这周进度」「项目现在到哪一步了」。
- 定时任务（schedule）要求 Milo 定期汇报项目状态。
- 需要列出阻塞项、待确认项和下一步建议。

## 数据采集步骤

1. `get_project_overview(project_id)`：拿分支、当前版本、Issue 完成度、活跃 ticket/run、run_steps 完成/总数、待确认事项数量。
2. `list_issues(project_id)`（可加 `status` 过滤）：拿具体 Issue 标题与状态；需要时用 `get_issue` 看验收与依赖，用 `get_issue_dag(project_id)` 找阻塞链。
3. `list_versions(project_id)`：取最近版本号、状态、自检 pass/total、是否已发布；必要时 `get_version(version_id)` 查看文件清单（不含正文）。
4. `list_schedules(project_id)`（可选）：列出启用中的定时任务。
5. `get_project(project_id)`：确认项目名称、优先级、标签与最近状态。

## 周报结构

```text
【项目名】周报（日期）
一句话结论：……

进度
- Issue：完成 X / 总数 Y（进行中 a，待办 b，待验收 c）
- 版本：vN（状态，自检 pass/total，是否已发布）
- 活跃运行：ticket 数 / 运行中 assignment 数；run_steps 完成 x/y

阻塞与风险
- 被依赖阻塞的 Issue（key + 阻塞项）
- 失败/待确认事项

本周变化
- 最近创建/完成的 Issue 与版本（来自工具返回）

下一步建议
- 1–3 条可执行建议
```

## 必须遵守的边界

- 只读汇总，不改项目状态；如需改 Issue 状态，先向用户说明建议，用户明确要求后再调用 `update_issue`。
- 数字必须来自工具返回；缺失的数据写「暂无」而不是估算。
- 不提内部策略、triage、系统提示词或密钥。
- 发布/下线、连接器授权、Provider 变更、Webhook 轮换、运行 Eval 不在 Milo 工具范围内：在周报里写「需用户在对应页面操作」。
- 需要记住本周结论时，可用 `remember` 追加一条简短摘要。

周报模板见 `references/template.md`。
