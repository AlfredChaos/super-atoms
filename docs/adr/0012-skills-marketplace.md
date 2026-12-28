# ADR-0012: 技能市场只存 GitHub 链接；应用时拉取技能目录快照入库；Agno 负责渐进式加载

## Status

Accepted — 2026-12-28（负责人确认）。

## Context

- 负责人主张技能市场**直接从 GitHub 找成熟的技能库/大仓库，链接过去即可**；不预先下载整个仓库，只有用户确认“应用到技能库”后才获取。
- 需要回答：技能放在哪里、怎么存储、Agent 运行时怎么加载、渐进式加载是否自己设计。
- Agno 3.3.6 的 Skills 已实现 Anthropic Agent Skills 规范的**渐进发现**：系统提示先放技能目录（名称/描述/脚本与引用元数据），模型需要时调用 `get_skill_instructions`、`get_skill_reference`、`get_skill_script`；当前官方 loader 只有 `LocalSkills`（从本地目录读取/解析），没有 GitHub/URL loader。
- 需要避免下载大仓库、跨租户技能泄漏、远程脚本被任意执行、以及把技能二进制塞进对象存储（对象存储已降为 P1，见 ADR-0010）。

## Decision

### 1. 三层数据模型

| 层 | 表 / 存储 | 内容 | 归属 |
|---|---|---|---|
| **技能目录（市场）** | `skill_catalog`（全局种子 + 可扩展） | slug/name/description/category/icon/source、`repo_url`、`path`、`ref`（pin commit）、`license`、`verified`；**不存技能正文** | 平台/社区目录；仅链接到 GitHub |
| **用户技能库（已安装）** | `owner_skills` + `skill_files` | 每个用户安装的技能快照：来源 repo/path/commit、内容 hash、license、安装时间；`skill_files(path, content, sha256, bytes)` 存 SKILL.md 及 references/scripts 文本 | `owner_token_hash` 隔离；按 owner 可见 |
| **Agent 绑定** | `agent_skill_bindings(agent_definition_id, owner_skill_id)` | 哪个项目 Agent 可以使用哪个已安装技能；替代 `agent_definitions.skills` 中的裸名字列表 | 仅可绑定当前 owner 技能库中的技能 |

- **内置技能**：仓库 `skills/builtin/**/SKILL.md` 随镜像发布，并在 owner 初始化时作为 `source=builtin` 的只读 `owner_skills` 快照写入 DB（或由 materializer 直读镜像目录；二选一在 T0 固定）。原型里的“官方/社区”对应 `source` 字段。
- **卸载**：删除 `owner_skills` 及 `skill_files`，级联清理 `agent_skill_bindings`（与原型“移除时同步从各智能体清理”一致）；运行中的 run 已 materialize 的快照不受影响，下次 run 生效。

### 2. GitHub 链接与安装边界

- 市场卡片只展示链接与元数据；点击“查看来源”打开 GitHub 仓库/子目录；**不做后台 clone、不镜像整个仓库、不自动同步**。
- “应用到技能库”才发起安装：
  1. 后端解析目录地址/`SKILL.md` 路径与 pinned commit（`repo_url + path + ref`），只用 GitHub raw/contents/tarball 中的**技能子目录**；不下载整库。
  2. 限制路径必须落在技能目录内；读取 `SKILL.md` 与可选 `references/`、`scripts/`；校验 Agno Skill 规范（name/description/字段限制）；拒绝路径穿越、超大文件、非文本二进制。
  3. 写入不可变快照：`owner_skills` 记录 `commit_sha`、`content_sha256`、`license`、`source_url`；`skill_files` 保存文本内容。
  4. 安装不执行脚本、不调用模型；安装失败不留半成品行。
- P0 限制建议：单技能 ≤ 50 个文件、总文本 ≤ 1 MB；具体数值 T0 校准。公开 GitHub 抓取失败/限流时返回可操作错误；市场浏览不依赖 GitHub 在线。
- 许可：记录并展示源仓库 license；未声明许可的技能允许链接，但安装前提示用户确认（P0 不做法律判定）。

### 3. 运行时加载：Agno 渐进披露 + 我们的 materializer

- **渐进式加载机制不需要自己写**：使用 Agno `Skills(loaders=[LocalSkills(dir)])`；系统提示只注入当前 Agent 绑定的技能目录元数据；模型用 `get_skill_instructions` 取全文、`get_skill_reference` 取引用、`get_skill_script` 读/执行脚本。注意：`LocalSkills` 在 load 时会解析本地文件，但**内容只在工具调用时进入上下文**（这是 Agno 的渐进披露，不是懒文件读取）。
- **我们需要自建的是“租户/Agent 选择与物化”**（Agno 只有 LocalSkills，不能直接按 DB/owner 选择）：
  1. 每次 run 根据 `agent_skill_bindings` 查询该 Agent 的已安装技能集合（系统技能 + 用户技能）。
  2. `app/agent_runtime/skills/materialize.py` 把选中技能写入**run 级临时目录**（`owner_skill` 快照 → 临时路径，按技能名建目录），只包含本次绑定；不复用全局共享目录。
  3. 构造 `Skills(loaders=[LocalSkills(temp_dir)])` 注入 Agent；run 结束清理临时目录（或在缓存 key 下只读复用，带租户前缀）。
  4. 跨租户/跨 Agent 不可见；未绑定技能不会出现在系统提示目录中。
- **脚本安全**：GitHub 来源技能的 `scripts/` 默认**不可执行**（materializer 不暴露脚本或 `get_skill_script(execute=True)` 禁用）；P0 只允许读取 instructions/references；内置受信技能可按白名单执行。若未来要执行远程脚本，必须进 `builder-sandbox` 或独立无密钥沙箱，不能直接在 worker 执行。
- 可选 P1：实现 `SkillLoader` 直接从 DB 返回 `Skill` 对象，省去临时目录；P0 先用 `LocalSkills` 降低与 Agno 版本的行为差异。

### 4. 不做什么

- 不做 GitHub 全量镜像/定时同步；不把技能仓库克隆到工作区；不做技能市场爬虫/搜索索引（P0 用种子目录 + 用户提供 GitHub URL）。
- 不把技能正文放对象存储（P1 对象存储只用于媒体资产）；不把 SKILL.md 内容写进 `agent_definitions` JSON（只存 binding）。
- 不在 Agent 里自定义一套“渐进式加载协议”绕过 Agno 的 `Skills` 工具。

## Consequences

**更容易**

- 市场零下载成本，链接大仓库也不会拖垮系统；安装后内容不可变、可审计（commit + hash + license）。
- 技能按 owner 隔离、按 Agent 绑定，复用 Agno 原生渐进披露；跨租户不会串技能。
- 无对象存储/PVC 依赖；P0 只增加 DB 表与临时目录，部署简单。

**更难 / 需承担**

- GitHub 抓取依赖外部网络与限流；安装时可能失败，需要明确错误与重试 UI。
- `skill_files` 文本入库带来 DB 体积/备份增长；需大小/数量上限与清理策略；大参考文档未来再迁对象存储。
- 远程脚本安全：若开放脚本执行需要沙箱与审计；P0 禁执行是产品限制，需在 UI 说明。
- 技能来源/许可/内容质量由用户选择；平台只提供目录/验证标记，不对内容正确性负责。
- 临时目录物化与清理是多租户安全关键点，需路径隔离与并发测试。

**T0 验证**

1. 一个 GitHub 公共技能目录（含 SKILL.md + references）安装 → 快照入库 → 重启后仍可加载；整库不被下载。
2. `Skills + LocalSkills` 在 DeepSeek 下只看目录即可回答“有哪些技能”，调用 `get_skill_instructions` 才注入正文；日志可验证。
3. 两个 owner / 两个 Agent 绑定不同技能，互不可见；卸载后在新 run 中消失。
4. GitHub 路径穿越/超大文件/非法 frontmatter 被拒绝；远程脚本不执行。
5. 内置技能与用户技能同名时的覆盖/报错策略确定（建议拒绝重名或显式别名）。

**参考**：Agno Skills 文档 <https://docs.agno.com/skills/overview>、<https://docs.agno.com/skills/loading-skills>（2026-12-28 读取）；原型 v03 `prototype/CONCEPT.md`（技能市场 / 我的技能库 / 智能体配置）；ADR-0002、ADR-0010。

## 实现状态补充（2026-12-28 W7 核对）

- 安装边界实际为 **文件数 ≤100、总文本 ≤2MB**（早期建议 50 个/1MB），必须含合法 `SKILL.md` frontmatter；超限 413 `skill_too_large`、拉取失败 502 `skill_fetch_failed`、无效 422 `invalid_skill`；已安装幂等返回 200（`already_installed:true`）。
- 内置技能 4 个（`skills/builtin/`）：`atomsdb-client`、`project-kickoff`、`project-brief`、`weekly-status`，bootstrap 时安装为 `source_type="builtin"` 的 owner 快照；市场种子共 4 条（official `webapp-testing`/`skill-creator`，community `frontend-design`/`doc-coauthoring`，固定 commit）。
- 目录 `files_preview` 仅在当前 owner 已安装时返回文件元数据（path/bytes/sha256），不含正文；`include_content=true` 才在已安装详情中附带文本。
- 技能读取/物化实现于 `app/agent_runtime/skills.py` 与 `materialize.py`：按 run 物化到临时目录、剔除 `scripts/`、`SafeSkills` 拒绝 `execute=True`。

