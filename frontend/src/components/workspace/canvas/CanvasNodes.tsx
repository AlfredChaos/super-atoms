import { useContext } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertCircleIcon,
  BotIcon,
  EyeIcon,
  FileTextIcon,
  FilmIcon,
  ImageIcon,
  LayersIcon,
  MusicIcon,
  PlayIcon,
  RefreshCwIcon,
} from "lucide-react";
import { cn } from "cn";

import { AVATAR_STATE_LABELS, avatarState } from "@/lib/avatar-state";
import { botProfileFor } from "@/lib/agent";
import { CARD_STATE_LABELS, VERSION_STATUS_LABELS } from "@/lib/format";
import type { Asset } from "@/lib/workspace-types";
import {
  CanvasNodeActionsContext,
  type CanvasFlowNode,
  type CanvasNodeActions,
} from "./canvas-types";

const CARD_KIND_LABELS: Record<string, string> = {
  approval: "审批",
  question: "提问",
  preview: "版本预览",
  eval_report: "验收报告",
  connector_auth: "连接器授权",
  tool_result: "工具结果",
  schedule_created: "定时任务",
  system_problem: "系统问题",
  suggestion_chips: "建议",
  decision: "决策",
};

const ASSET_KIND_LABELS: Record<string, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
  text: "文本",
  other: "文件",
};

const ASSET_SOURCE_LABELS: Record<string, string> = {
  upload: "上传",
  aigc: "AIGC",
  app: "应用",
};

const ASSET_STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  processing: "处理中",
  ready: "就绪",
  failed: "失败",
  archived: "已归档",
};

function hiddenHandleClass(): string {
  return "!h-1.5 !w-1.5 !min-w-0 !border-0 !bg-transparent !opacity-0";
}

function NodeHandles() {
  return (
    <>
      <Handle
        type="target"
        position={Position.Left}
        isConnectable={false}
        className={hiddenHandleClass()}
      />
      <Handle
        type="source"
        position={Position.Right}
        isConnectable={false}
        className={hiddenHandleClass()}
      />
    </>
  );
}

function cardTitle(card: NonNullable<CanvasFlowNode["data"]["card"]>): string {
  const payload = card.payload ?? {};
  for (const key of ["title", "summary", "question", "verdict", "tool", "decision_id"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  const questions = payload.questions;
  if (Array.isArray(questions) && questions.length > 0) {
    const first = questions[0] as { text?: unknown; title?: unknown; question?: unknown };
    const text = first.text ?? first.title ?? first.question;
    if (typeof text === "string" && text.trim()) return text.trim();
  }
  return CARD_KIND_LABELS[card.kind] ?? card.kind;
}

function VersionNodeBody({ data }: { data: CanvasFlowNode["data"] }) {
  const version = data.version;
  const preview = data.kind === "preview";
  const status = version?.status;
  if (preview) {
    return (
      <>
        <div className="flex items-center justify-between gap-1 px-2 pt-1.5">
          <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
            <EyeIcon className="size-2.5" aria-hidden="true" />
            焦点预览
          </span>
          <span className="text-[10px] font-semibold text-foreground">
            {version ? `V${version.number}` : "预览"}
          </span>
        </div>
        <div className="mx-2 mt-1 flex min-h-0 flex-1 items-center justify-center rounded-md border border-border/70 bg-[linear-gradient(135deg,rgba(176,70,25,0.14),rgba(227,218,208,0.55),rgba(42,110,82,0.12))]">
          <div className="flex flex-col items-center gap-0.5 text-[10px] text-muted-foreground">
            <span className="flex gap-1" aria-hidden="true">
              <span className="size-1 rounded-full bg-primary/50" />
              <span className="size-1 rounded-full bg-warning/50" />
              <span className="size-1 rounded-full bg-success/50" />
            </span>
            <span>点击打开预览</span>
          </div>
        </div>
        <div className="truncate px-2 pb-1.5 pt-1 text-[10px] text-muted-foreground">
          {version?.summary ?? "最新已验证版本"}
        </div>
      </>
    );
  }
  return (
    <>
      <div className="flex items-center justify-between gap-1 px-2 pt-1.5">
        <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
          {version ? `V${version.number}` : "版本"}
        </span>
        <span
          className={cn(
            "rounded-full px-1.5 py-0.5 text-[10px]",
            status === "verified"
              ? "bg-success-soft text-success"
              : status === "failed"
                ? "bg-destructive/10 text-destructive"
                : "bg-secondary text-muted-foreground",
          )}
        >
          {status ? VERSION_STATUS_LABELS[status] ?? status : "未知"}
        </span>
      </div>
      <p className="line-clamp-2 px-2 pt-1 text-[11px] leading-snug text-body">
        {version?.summary ?? "版本摘要"}
      </p>
      <div className="mt-auto flex items-center justify-between gap-1 px-2 pb-1.5 pt-1 text-[10px] text-muted-foreground">
        <span className="truncate">{version?.eval_score ? `自检 ${version.eval_score}` : "—"}</span>
        <EyeIcon className="size-3 shrink-0" aria-hidden="true" />
      </div>
    </>
  );
}

function CardNodeBody({ data }: { data: CanvasFlowNode["data"] }) {
  const card = data.card;
  return (
    <>
      <div className="flex items-center justify-between gap-1 px-2 pt-1.5">
        <span className="rounded-full bg-warning-soft px-1.5 py-0.5 text-[10px] font-medium text-warning">
          {CARD_KIND_LABELS[card?.kind ?? ""] ?? card?.kind ?? "卡片"}
        </span>
        {card?.state && (
          <span className="truncate text-[10px] text-muted-foreground">
            {CARD_STATE_LABELS[card.state] ?? card.state}
          </span>
        )}
      </div>
      <p className="line-clamp-2 px-2 pt-1 text-[11px] leading-snug text-foreground">
        {card ? cardTitle(card) : `卡片 ${data.flowNode?.ref_id ?? ""}`}
      </p>
      <div className="mt-auto truncate px-2 pb-1.5 pt-1 text-[10px] text-muted-foreground">
        点击打开会话与卡片
      </div>
    </>
  );
}

function BotNodeBody({ data }: { data: CanvasFlowNode["data"] }) {
  const bot = data.bot;
  const status = avatarState(bot?.status);
  const profile = bot ? botProfileFor(bot.key) : null;
  return (
    <>
      <div className="flex items-center gap-2 px-2 pt-2">
        <span
          className="flex size-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold text-white"
          style={{ backgroundColor: profile?.color ?? "#70665d" }}
          aria-hidden="true"
        >
          {(bot?.name ?? "B").slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12px] font-semibold text-foreground">
            {bot?.name ?? "智能体"}
          </div>
          <div className="truncate text-[10px] text-muted-foreground">
            {bot?.role ?? "点击打开智能体配置"}
          </div>
        </div>
      </div>
      <div className="mt-auto flex items-center justify-between px-2 pb-2 pt-1">
        <span
          className={cn(
            "rounded-full px-1.5 py-0.5 text-[10px] font-medium",
            status === "working"
              ? "bg-warning-soft text-warning"
              : status === "blocked"
                ? "bg-destructive/10 text-destructive"
                : status === "waiting"
                  ? "bg-warning-soft text-warning"
                  : status === "done"
                    ? "bg-success-soft text-success"
                    : "bg-secondary text-muted-foreground",
          )}
        >
          {AVATAR_STATE_LABELS[status]}
        </span>
        <BotIcon className="size-3 text-muted-foreground" aria-hidden="true" />
      </div>
    </>
  );
}

function AssetIcon({ kind }: { kind: string }) {
  if (kind === "video") return <FilmIcon className="size-5" aria-hidden="true" />;
  if (kind === "image") return <ImageIcon className="size-5" aria-hidden="true" />;
  if (kind === "audio") return <MusicIcon className="size-5" aria-hidden="true" />;
  return <FileTextIcon className="size-5" aria-hidden="true" />;
}

function assetDisplayName(asset: Asset): string {
  if (asset.original_filename) return asset.original_filename;
  const prompt = asset.meta?.prompt;
  if (typeof prompt === "string" && prompt.trim()) return prompt.trim();
  return `${ASSET_KIND_LABELS[asset.kind] ?? "素材"}素材`;
}

function AssetNodeBody({
  data,
  actions,
}: {
  data: CanvasFlowNode["data"];
  actions: CanvasNodeActions | null;
}) {
  const asset = data.asset;
  const assetId = asset?.id ?? data.assetId ?? data.flowNode?.ref_id ?? "";
  if (!asset) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-1 px-2 text-center text-[11px] text-muted-foreground">
        <ImageIcon className="size-5" aria-hidden="true" />
        <span>素材加载中…</span>
      </div>
    );
  }
  const status = asset.status;
  const kind = asset.kind;
  const failed = status === "failed";
  const busy = status === "pending" || status === "processing";
  const retrying = assetId ? actions?.retryingAssetIds.has(assetId) ?? false : false;
  const mediaThumb =
    status === "ready" && (kind === "image" || kind === "video") && asset.thumbnail_url
      ? asset.thumbnail_url
      : null;

  if (busy) {
    return (
      <div
        className="flex h-full flex-col rounded-xl border border-dashed border-border bg-card/80 p-2"
        data-testid="canvas-asset-progress"
      >
        <div className="flex items-center gap-1.5 text-[10px] font-medium text-warning">
          <span
            className="size-3 animate-spin rounded-full border-2 border-warning/30 border-t-warning"
            aria-hidden="true"
          />
          {status === "pending" ? "排队生成中…" : "生成处理中…"}
        </div>
        <div className="mt-2 flex-1 animate-pulse rounded-md bg-[linear-gradient(110deg,var(--secondary),var(--muted),var(--secondary))]" />
        <div className="mt-1.5 truncate text-[10px] text-muted-foreground">
          {assetDisplayName(asset)}
        </div>
      </div>
    );
  }

  if (failed) {
    return (
      <div className="flex h-full flex-col rounded-xl border border-destructive/40 bg-destructive/5 p-2">
        <div className="flex items-center gap-1 text-[10px] font-semibold text-destructive">
          <AlertCircleIcon className="size-3" aria-hidden="true" />
          生成失败
        </div>
        <div className="mt-1 line-clamp-2 flex-1 text-[10px] leading-snug text-muted-foreground">
          {assetDisplayName(asset)}
        </div>
        <button
          type="button"
          className="nodrag nopan mt-1 inline-flex h-6 w-full items-center justify-center gap-1 rounded-md border border-destructive/30 bg-card px-1.5 text-[10px] font-medium text-destructive transition-colors hover:bg-destructive/10 disabled:opacity-50"
          data-testid={`asset-retry-${assetId}`}
          disabled={!actions || retrying}
          onClick={(event) => {
            event.stopPropagation();
            actions?.retryAsset(assetId);
          }}
        >
          <RefreshCwIcon className={cn("size-3", retrying && "animate-spin")} aria-hidden="true" />
          {retrying ? "重试中…" : "重试"}
        </button>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-xl border border-border bg-card">
      <div className="relative min-h-0 flex-1 overflow-hidden bg-[linear-gradient(135deg,#f3e7dc,#e8ddd1)]">
        {mediaThumb ? (
          <img
            src={mediaThumb}
            alt={assetDisplayName(asset)}
            loading="lazy"
            draggable={false}
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-muted-foreground">
            <AssetIcon kind={kind} />
          </div>
        )}
        {kind === "video" && (
          <span className="absolute inset-0 flex items-center justify-center">
            <span className="flex size-7 items-center justify-center rounded-full bg-black/55 text-white">
              <PlayIcon className="size-3.5" aria-hidden="true" />
            </span>
          </span>
        )}
        <span className="absolute left-1 top-1 rounded bg-card/90 px-1 py-0.5 text-[9px] font-medium text-body">
          {ASSET_KIND_LABELS[kind] ?? kind} · {ASSET_SOURCE_LABELS[asset.source] ?? asset.source}
        </span>
        {status === "archived" && (
          <span className="absolute right-1 top-1 rounded bg-secondary px-1 py-0.5 text-[9px] text-muted-foreground">
            已归档
          </span>
        )}
      </div>
      <div className="flex items-center gap-1 px-1.5 py-1">
        <span className="truncate text-[10px] text-foreground">{assetDisplayName(asset)}</span>
        <span className="ml-auto shrink-0 text-[9px] text-muted-foreground">
          {ASSET_STATUS_LABELS[status] ?? status}
        </span>
      </div>
    </div>
  );
}

function UnknownNodeBody({ data }: { data: CanvasFlowNode["data"] }) {
  return (
    <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-border bg-card px-2 text-[11px] text-muted-foreground">
      {data.flowNode?.item_type ?? "未知"} 节点
    </div>
  );
}

export function CanvasNodeView({ id, data, selected, dragging }: NodeProps<CanvasFlowNode>) {
  const actions = useContext(CanvasNodeActionsContext);
  const kind = data.kind;
  return (
    <div
      data-testid={kind === "asset" ? "canvas-asset-node" : `canvas-node-${kind}`}
      data-canvas-node-id={id}
      data-node-kind={kind}
      data-placeholder={data.placeholder ? "true" : undefined}
      className={cn(
        "flex h-full w-full min-w-0 flex-col rounded-xl bg-card text-xs shadow-sm transition-shadow",
        kind === "preview" ? "border-2 border-primary/45" : "border border-border",
        kind === "asset" && data.placeholder && "border-dashed",
        kind === "bot" && "border-warning/40",
        (selected || dragging) && "shadow-md ring-2 ring-primary/30",
        kind === "asset" && data.asset?.status === "failed" && "border-destructive/40",
      )}
    >
      <NodeHandles />
      {kind === "version" || kind === "preview" ? (
        <VersionNodeBody data={data} />
      ) : kind === "card" ? (
        <CardNodeBody data={data} />
      ) : kind === "bot" ? (
        <BotNodeBody data={data} />
      ) : kind === "asset" ? (
        <AssetNodeBody data={data} actions={actions} />
      ) : (
        <UnknownNodeBody data={data} />
      )}
    </div>
  );
}

export function CanvasGroupNodeView({ data, dragging }: NodeProps<CanvasFlowNode>) {
  return (
    <div
      data-testid="canvas-group-node"
      data-group-label={data.groupLabel ?? ""}
      className={cn(
        "h-full w-full rounded-2xl border-2 border-dashed border-border bg-secondary/25",
        dragging && "border-primary/50 bg-primary/5",
      )}
    >
      <NodeHandles />
      <div className="pointer-events-none m-2 inline-flex items-center gap-1 rounded-full border border-border bg-card px-2 py-0.5 text-[10px] font-medium text-body shadow-sm">
        <LayersIcon className="size-3 text-primary" aria-hidden="true" />
        {data.groupLabel ?? "分组"}
      </div>
    </div>
  );
}
