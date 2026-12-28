---
name: project-kickoff
description: "把一句产品想法拆成 Super Atoms 项目（名称/描述/标签/优先级）+ Issues（标题/范围/验收）+ 依赖 DAG，并按顺序调用 Milo 工具落盘。"
category: project
license: MIT
---

# Project Kickoff

用户只给一句模糊想法时，用它把想法变成可执行的项目骨架：一个项目、若干可验收的 Issue、清楚的依赖顺序。你负责结构化与落盘，不负责直接写代码。

## 何时使用

- 用户说「帮我做一个……」「新建一个项目并拆一下任务」「把这个想法排个优先级和先后顺序」。
- 需要把一句需求变成 2–8 个 Issue，并明确哪些能并行、哪些必须先做。
- 已有项目需要补充 Issue 或重排依赖时，跳过创建项目，从 `get_project` 开始。

## 必须遵守的边界

1. 先用 `list_projects` 查重：同名项目存在时优先在已有项目上补 Issue，不要重复建项目。
2. 新建项目只调用 `create_project(name, description)`，随后用 `update_project` 补 `tags`、`priority`、`description`（description ≤ 4000 字）；优先级只用 `P0`–`P3`。
3. 每个 Issue 必须有一条可验证的验收标准：用 `create_issue(project_id, title, description, priority?, stage?)` 创建，description 里写清范围 + 验收；创建后再用 `update_issue(..., acceptance=...)` 补齐验收清单（如果创建时没写全）。
4. 依赖方向别弄反：`add_issue_dependency(issue_id, depends_on_issue_id)` 表示前者依赖后者（后者先完成）。只加真实先后关系，不要造环。
5. 落盘后必须调用 `get_issue_dag(project_id)` 复核，向用户总结项目 key、Issue key/标题、依赖链和并行项；只根据工具真实返回作答。
6. 需要长期记住的偏好/约束，用 `remember(fact)` 追加到当前项目 notes（一条短事实，不写密钥）。

## 推荐调用顺序

1. `list_projects()`
2. `create_project(name, description)`（仅当需要新项目）
3. `update_project(project_id, name?, description?, tags?, priority?)`
4. `create_issue(project_id, title, description, priority?)` × N
5. `update_issue(issue_id, acceptance=..., labels=..., assignee?)`
6. `add_issue_dependency(child_id, parent_id)` × 需要的边
7. `get_issue_dag(project_id)`
8. `remember(fact)`（可选）

## 拆解规则

- 先用一句话写项目目标，再拆 3–7 个 Issue；每个 Issue 粒度是「一个可演示结果」，避免「优化一切」这类无法验收的标题。
- 依赖 DAG 先找地基（数据/页面骨架/核心交互/验收），再排增强项。
- 优先级只在确实紧急时用 `high`/`P0`，默认 `medium`/`P1`。
- 用户要求改动某条 Issue 时用 `update_issue`；要删依赖用 `remove_issue_dependency`；不要假装删除 Issue/项目（工具不支持）。
- 涉及发布、下线、连接器授权、Provider/密钥、Webhook 或运行 Eval 时，告诉用户到对应页面操作或用卡片确认。

## 示例（咖啡店预约）

用户：帮我做一个山野咖啡预约页，带菜单和到店预约。

1. `create_project(name="山野咖啡预约", description="品牌菜单展示与到店预约表单，刷新后预约数据仍在")`
2. `update_project(project_id, tags=["咖啡","预约"], priority="P1")`
3. Issues：
   - `菜单与品牌首屏`：展示菜单与门店信息；验收=首屏可读、移动端不溢出。
   - `预约表单与校验`：姓名/电话/时间/人数校验；验收=非法输入有提示。
   - `预约持久化`：写入 atomsdb 并刷新后仍在；验收=刷新后列表仍显示。
   - `发布前自检`：页面与持久化验收；验收=构建通过且核心流程可复现。
4. 依赖：`预约持久化 <- 预约表单与校验 <- 菜单与品牌首屏`。
5. `get_issue_dag` 复核后向用户汇总。

完整示例见 `references/example.md`。
