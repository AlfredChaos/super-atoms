# Project Kickoff 示例

## 输入

> 帮我做一个周末市集活动报名页，能看摊位介绍、填报名表，刷新后报名信息还在。

## 工具调用序列

```text
list_projects()
create_project(name="周末市集报名", description="展示摊位介绍，支持在线报名并在刷新后保留报名信息")
update_project(project_id, tags=["活动","报名"], priority="P1")
create_issue(project_id, title="摊位介绍页", description="展示摊位名称、品类与介绍文案；验收=首屏可见 3 个摊位且移动端排版正常", priority="medium")
create_issue(project_id, title="活动报名表单", description="姓名、联系方式、报名场次；验收=必填校验与提交成功提示", priority="high")
create_issue(project_id, title="报名数据持久化", description="使用 window.atomsdb 写入报名记录；验收=刷新页面后已提交记录仍在", priority="high")
add_issue_dependency(issue2, issue1)
add_issue_dependency(issue3, issue2)
get_issue_dag(project_id)
```

## 输出要点

- 项目 key 与名称
- 每个 Issue 的 key、标题、状态
- 依赖顺序与可并行项
- 需要用户补充的信息（如果有）
- 需要发布/连接器授权等高风险操作时，提示用户去对应页面操作
