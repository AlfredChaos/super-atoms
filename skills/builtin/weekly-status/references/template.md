# 周报模板

```text
【{project.name}】周报（{date}）
一句话结论：{一句话}

进度
- Issue：完成 {done}/{total}（进行中 {in_progress}，待办 {todo}，待验收 {in_review}）
- 版本：{最近版本号}（{status}，自检 {check_passed}/{check_total}，{已发布/未发布}）
- 活跃运行：{active_tickets} 个 ticket，{running} 个运行中 assignment；run_steps 完成 {completed}/{total}

阻塞与风险
- {被阻塞 Issue key} ← {阻塞项}
- {待确认/失败事项；没有则写“无”}

本周变化
- {最近 Issue/版本变化摘要}

下一步建议
1. {建议一}
2. {建议二}
3. {建议三}
```

## 填写提示

- 所有数字直接取自 `get_project_overview` / `list_issues` / `list_versions` 的返回。
- `run_steps` 来自 overview 的 `run_steps.completed` 与 `run_steps.total`。
- 待确认事项来自 overview 的 `needs_you_count`；超过 0 时在风险里提醒用户处理卡片。
- 没有数据的板块写「暂无」，不要留空或编造。
