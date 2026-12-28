# ADR-0013: 预览用 iframe + CSS 手机框；文件查看用 CodeMirror 6，不引入 Monaco

## Status

Accepted — 2026-12-28（负责人确认）。

## Context

- 原型 v03 的预览 tab 有桌面/手机切换，但手机模式只改宽度，没有手机模拟图框；生产需要让手机预览看起来像设备，并要保证 390px 宽度的真实响应式布局。
- 原型文件 tab 采用 VS Code 布局：文件树、打开文件 tab、面包屑、行号、语法高亮、minimap、状态栏；当前是只读展示。
- 需要决定：预览本身是否需要开源组件、手机框是否引库、文件编辑器用 CodeMirror 还是 Monaco、是否需要其他开源工具。
- ADR-0005 已选定 `@uiw/react-codemirror`（CodeMirror 6）并否决 Monaco；需要确认与原型/生产需求一致。

## Decision

### 1. 预览：不引入“预览框架”，用浏览器 iframe + 我们的 Host 路由

- 预览 tab 直接使用 iframe 指向 `https://pv-<shortid>.example.com/`；桌面模式 1440×900（可自适应缩放），手机模式 **390×844**；设备切换只是 UI 状态，不改变构建产物。
- 手机模式**加纯 CSS/SVG 手机外框**：圆角机身、边框、顶部听筒/灵动岛、状态栏留白；iframe 实际宽度固定为 390px，外层按右栏空间等比缩放（`transform: scale` 或 CSS zoom），不改变 iframe 内部 CSS 视口。
- 不引入手机框依赖；若必须引库，候选 `react-device-frameset`（MIT，但较旧）只作备选，不作为 P0 依赖。不使用 `srcdoc`、不传 owner token；phone frame 只属于 dashboard 预览 chrome，不进入发布产物。
- Pip 页面验证使用同一组断点：桌面 1440×900、手机 390×844；截图可选；手机框本身不参与生成应用的 DOM/CSS。

### 2. 文件：CodeMirror 6 只读查看 + diff，不引 Monaco

- 采用 `@uiw/react-codemirror`（MIT）+ CodeMirror 6 语言包；只读模式展示源码；使用 `@codemirror/merge` 做 v1→v2 diff（MIT，官方合并视图）。
- 文件树使用自建轻量递归树（shadcn/ui + `lucide-react` 图标）；文件数量大时 P1 再考虑 `react-arborist` 等虚拟化库。
- 不引入 Monaco Editor：MIT 但体积/worker 配置重，当前只需要只读审计与 diff；若未来开放“用户手动编辑文件 + IntelliSense/补全”，再单独评估 Monaco。
- 原型中的 minimap 是视觉参考；P0 不做 minimap（CodeMirror 无内置 minimap，不为了装饰加依赖）；VS Code 的布局、面包屑、状态栏用 CSS 自建。
- Shiki 不用于文件 tab；CodeMirror 自带高亮即可，避免重复高亮依赖（若后续需要静态代码截图再单独引入）。
- P0 文件 tab 保持只读；编辑通过聊天/Agent 完成；若以后开放手动编辑，需要增加版本并发控制、保存草稿与重新构建流程，不在本轮范围。

## Consequences

**更容易**

- 预览复用现有子域隔离与静态服务，无额外依赖；手机框纯 CSS 可随设计 token 调整，不影响 iframe 真实视口。
- CodeMirror 体积小、MIT、只读与 diff 足够；与现有 Vite/React 19 集成经验多。
- 不引 Monaco/Shiki 重复包，前端包体与构建复杂度低。

**更难 / 需承担**

- 手机外框是装饰性 chrome，不同设备尺寸只能做 1–2 个预设（390×844）；不模拟真实设备手势/状态栏交互。
- 缩放 iframe 时需注意 `transform` 对指针坐标/滚动的影响，可能需要调整预览工具栏；移动端预览在小屏右栏内可能需水平滚动/适配按钮。
- CodeMirror 没有 VS Code 的 minimap/IntelliSense；原型视觉中的 minimap 不实现，需向评审说明。
- `@codemirror/merge` 的 diff 交互和超长文件性能需要 T0 验证；大文件只读加载/截断策略要定。

**T0 验证**

1. `pv-*` iframe 在桌面 1440×900 与手机 390×844 下真实响应式断点生效；CSS 手机框缩放不改变 iframe 宽度。
2. Playwright 在 390×844 视口截图/页面检查可用；不嵌 owner token。
3. CodeMirror 只读打开文件、切换文件、切换 diff；20+ 文件树与长文件性能可接受。
4. 手机框在右栏窄宽/全屏模式下布局正常；无外部 CDN/资源请求。

**参考**：ADR-0003（构建与页面验证）、ADR-0004（子域隔离）、ADR-0005（CodeMirror 选型、否决 Monaco）；原型 v03 `prototype/CONCEPT.md`（预览设备切换、VS Code 风格文件 tab）。

## 实现状态补充（2026-12-28 W7 核对）

- 已实现：`frontend/src/components/workspace/PreviewTab.tsx` 内嵌 `pv-*` iframe、桌面/手机（390×844 + CSS 手机框）切换、刷新/新标签/页面选择/分享/发布/下线；verified 版本缺少预览链接时前端自动调用幂等 `POST .../preview-link`（失败显示错误与重试），不伪造预览。
- 已实现：`FilesTab`/`files/` 用 CodeMirror 6 只读 + `@codemirror/merge` diff，文件树自建；Shiki 仅在聊天消息 `Markdown` 代码块高亮中使用，文件 tab 不重复引入。
- 未实现（仍按决定）：Monaco、minimap、手动编辑文件。

