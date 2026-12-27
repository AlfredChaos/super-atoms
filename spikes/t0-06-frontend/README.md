# T0-06 — 前端开源栈 spike

可丢弃的验证工程（对应 GitHub #4）。验证前端选型在 **Vite 8 + React 19 + TypeScript 7（无 Next.js / AI SDK 运行时）** 下可用，并冻结版本 pin 与可复制组件基础。报告见 [`docs/implementation/spikes/T0-06.md`](../../docs/implementation/spikes/T0-06.md)。

## 运行

```bash
cd spikes/t0-06-frontend
pnpm install
pnpm dev        # http://localhost:5173
pnpm build      # tsc -b && vite build
pnpm test       # vitest run
pnpm typecheck
pnpm lint
```

需要 Node >= 22.12、pnpm 10.11。

## 演示分区（左侧导航）

| 分区 | 源码 | 验证点 |
|---|---|---|
| AI Elements | `src/components/ai-elements/` + `src/components/ui/` | Message / Chat Thread（Message Scroller）、Prompt Input、Confirmation、Tool、File Tree；shadcn radix 注册表组件 + 复制式 AI Elements 模式，无 Next.js / AI SDK |
| World Canvas | `src/components/WorldCanvas.tsx`、`src/components/canvas-nodes.tsx`、`src/lib/canvas-model.ts` | `@xyflow/react` 自定义节点（版本卡、资产节点）＋ `deriveCanvasEdges` 只读派生边＋缩放/平移/拖动 |
| Bot 头像 | `src/components/BotAvatar.tsx`、`src/lib/avatar-state.ts`、`src/lib/use-prefers-reduced-motion.ts` | `open-bot-avatar@0.5.2` React wrapper；六状态切换、`avatarState()` 映射、`prefers-reduced-motion` 静态 SVG 回退、卸载 `destroy()` |
| 文件 Diff | `src/components/FileViewer.tsx` | `@uiw/react-codemirror` 只读 + `@codemirror/merge` `MergeView` v1→v2 diff |
| SSE 状态 | `src/lib/sse.ts`、`src/lib/sse-store.ts`、`src/components/SSEPanel.tsx` | `eventsource-parser` + fetch 流；`Last-Event-ID` 重连、`resync` 快照重取、seq 去重/缺口检测、Zustand 项目隔离 |

## 目录

```
src/
  components/
    ai-elements/   # 从 shadcn/ui AI Elements 复制的模式（已去掉 "use client" 与 AI SDK 依赖）
    ui/            # shadcn CLI（radix-nova）生成的注册表组件
    BotAvatar.tsx  # open-bot-avatar React wrapper
    WorldCanvas.tsx + canvas-nodes.tsx
    FileViewer.tsx
    SSEPanel.tsx
  lib/
    avatar-state.ts        # 六状态 + 业务状态映射
    canvas-model.ts        # 画布节点/派生边模型
    sse.ts                 # SseClient（fetch + eventsource-parser）
    sse-store.ts           # Zustand store
    sse-demo.ts / mock-sse.ts
  sections/        # 演示页（按 nav 懒加载）
  test/            # Vitest + Testing Library
```

## 许可与归属

见 [`ATTRIBUTION.md`](ATTRIBUTION.md)。`src/components/ui/*` 与 `src/components/ai-elements/*` 为 shadcn/ui 与 AI Elements（MIT）的复制代码，保留出处；进入 `frontend/` 时需在 `THIRD_PARTY_NOTICES` 登记。
