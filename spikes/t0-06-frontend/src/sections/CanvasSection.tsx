import { WorldCanvas } from "@/components/WorldCanvas"

export function CanvasSection() {
  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-xl border bg-card p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">World Canvas（@xyflow/react@13.1.0）</h2>
          <span className="text-xs text-muted-foreground">
            自定义节点：版本卡 / 资产节点（图片、视频 poster、生成中进度）· 派生边 · 缩放平移拖动
          </span>
        </div>
        <WorldCanvas />
        <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
          边由 <code>deriveCanvasEdges(model)</code> 从领域关系实时计算（版本谱系{" "}
          <code>parent_version_id</code>、资产引用 <code>version_assets</code>），全部带{" "}
          <code>derived: true</code>，不写入数据库；拖拽只更新节点位置（真实实现 PATCH{" "}
          <code>canvas_items</code>，视口存 <code>projects.canvas_viewport</code>）。未引用/已引用徽标来自资产状态。
        </p>
      </section>
    </div>
  )
}
