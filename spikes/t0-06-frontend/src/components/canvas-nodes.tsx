import { Handle, Position, type NodeProps } from "@xyflow/react"
import { Badge } from "@/components/ui/badge"
import type { AssetNodeData, VersionNodeData } from "@/lib/canvas-model"

const VERSION_STATUS_LABEL: Record<string, string> = {
  draft: "草稿",
  verified: "已通过自检",
  failed: "自检失败",
}

const ASSET_STATUS_LABEL: Record<string, string> = {
  pending: "排队中",
  processing: "生成中",
  ready: "就绪",
  failed: "失败",
  archived: "已归档",
}

const KIND_LABEL: Record<string, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
  text: "文本",
  other: "其他",
}

export function VersionNode({ data, selected }: NodeProps) {
  const { version, isHead } = data as VersionNodeData
  const parentLabel = version.parentVersionId
    ? `V${version.parentVersionId.replace(/^v/i, "")}`
    : null
  return (
    <div
      className={`w-56 rounded-xl border bg-card p-3 text-left shadow-xs transition-shadow ${
        selected ? "border-[#B04619] ring-2 ring-[#B04619]/25" : "border-border"
      }`}
      data-testid={`version-node-${version.id}`}
    >
      <Handle type="target" position={Position.Left} id="parent" className="size-2! bg-[#B04619]!" />
      <Handle type="source" position={Position.Right} id="child" className="size-2! bg-[#B04619]!" />
      <Handle type="target" position={Position.Bottom} id="asset-in" className="size-2! bg-muted-foreground!" />

      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold tracking-wide text-[#B04619]">V{version.number}</span>
        <div className="flex items-center gap-1">
          {isHead && <Badge variant="secondary">当前</Badge>}
          <Badge variant={version.status === "failed" ? "destructive" : "outline"}>
            {VERSION_STATUS_LABEL[version.status] ?? version.status}
          </Badge>
        </div>
      </div>
      <div className="mt-1.5 text-sm font-medium leading-snug text-foreground">{version.title}</div>
      <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
        <span>
          自检 {version.selfCheck.passed}/{version.selfCheck.total}
        </span>
        <span>{parentLabel ? `← ${parentLabel}` : "根版本"}</span>
      </div>
      <div className="mt-2 flex h-20 items-center justify-center rounded-lg bg-[#FAF6F1] text-xs text-muted-foreground">
        {version.thumbnailUrl ? (
          <img src={version.thumbnailUrl} alt="" className="h-full w-full rounded-lg object-cover" />
        ) : (
          "Playwright 缩略图占位"
        )}
      </div>
    </div>
  )
}

export function AssetNode({ data, selected }: NodeProps) {
  const { asset } = data as AssetNodeData
  const referenced = asset.usedByVersionIds.length > 0
  return (
    <div
      className={`w-48 rounded-xl border bg-card p-3 text-left shadow-xs transition-shadow ${
        selected ? "border-[#B04619] ring-2 ring-[#B04619]/25" : "border-border"
      }`}
      data-testid={`asset-node-${asset.id}`}
    >
      <Handle type="source" position={Position.Top} id="asset-out" className="size-2! bg-muted-foreground!" />

      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-sm font-medium text-foreground">{asset.name}</span>
        <Badge variant={asset.status === "failed" ? "destructive" : "outline"}>
          {ASSET_STATUS_LABEL[asset.status] ?? asset.status}
        </Badge>
      </div>
      <div className="mt-2 flex h-24 items-center justify-center overflow-hidden rounded-lg bg-[#FAF6F1] text-xs text-muted-foreground">
        {asset.status === "processing" ? (
          <div className="w-full px-3">
            <p className="line-clamp-2 text-[11px] leading-snug">{asset.prompt ?? "AIGC 生成中"}</p>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-black/10">
              <div
                className="h-full rounded-full bg-[#B04619]"
                style={{ width: `${asset.progress ?? 0}%` }}
              />
            </div>
            <p className="mt-1 text-right text-[11px] tabular-nums">{asset.progress ?? 0}%</p>
          </div>
        ) : asset.kind === "video" ? (
          <div className="flex flex-col items-center gap-1">
            <span className="flex size-8 items-center justify-center rounded-full bg-black/75 text-xs text-white">
              ▶
            </span>
            <span>视频 poster</span>
          </div>
        ) : asset.previewUrl ? (
          <img src={asset.previewUrl} alt={asset.name} className="h-full w-full object-cover" />
        ) : (
          `${KIND_LABEL[asset.kind] ?? asset.kind} 缩略图`
        )}
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{referenced ? `已用于 ${asset.usedByVersionIds.map((id) => `V${id.replace(/^v/, "")}`).join("、")}` : "未引用"}</span>
        <span>{KIND_LABEL[asset.kind] ?? asset.kind}</span>
      </div>
    </div>
  )
}
