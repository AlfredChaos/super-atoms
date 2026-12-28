import {
  BotIcon,
  EyeIcon,
  ImageIcon,
  LayersIcon,
  RefreshCwIcon,
} from "lucide-react";

import { AVATAR_STATE_LABELS, avatarState } from "@/lib/avatar-state";
import { canvasAssetPlaceholders, sortNodesForList } from "@/lib/canvas-graph";
import { isHiddenChatCardKind } from "@/lib/card-filters";
import type { Card, OverviewTeamMember, VersionSummary } from "@/lib/types";
import type { Asset, CanvasNode, CanvasSnapshot } from "@/lib/workspace-types";
import { canvasBotInfo, type CanvasNodeActions } from "./canvas-types";

const ITEM_TYPE_LABELS: Record<string, string> = {
  version: "版本",
  preview: "焦点预览",
  card: "卡片",
  bot: "智能体",
  asset: "素材",
};

const ASSET_STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  processing: "处理中",
  ready: "就绪",
  failed: "失败",
  archived: "已归档",
};

export interface CanvasListViewProps {
  snapshot: CanvasSnapshot;
  assets: Asset[];
  versions: VersionSummary[];
  cards: Card[];
  team: OverviewTeamMember[];
  botStates: Record<string, string>;
  actions: CanvasNodeActions;
}

function cardTitle(card: Card): string {
  const payload = card.payload ?? {};
  for (const key of ["title", "summary", "question", "verdict"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return card.kind;
}

function assetName(asset: Asset): string {
  if (asset.original_filename) return asset.original_filename;
  const prompt = asset.meta?.prompt;
  if (typeof prompt === "string" && prompt.trim()) return prompt.trim();
  return `${asset.kind} 素材`;
}

/** Narrow (<1024px) canvas degradation: grouped read-only list instead of React Flow. */
export function CanvasListView({
  snapshot,
  assets,
  versions,
  cards,
  team,
  botStates,
  actions,
}: CanvasListViewProps) {
  const versionById = new Map(versions.map((version) => [version.id, version]));
  const assetById = new Map(assets.map((asset) => [asset.id, asset]));
  const cardById = new Map(cards.map((card) => [card.id, card]));
  const placeholders = canvasAssetPlaceholders(snapshot, assets);
  const sortedNodes = sortNodesForList(snapshot.nodes).filter(
    (node) => !(node.item_type === "card" && isHiddenChatCardKind(cardById.get(node.ref_id)?.kind)),
  );

  return (
    <div className="flex flex-col gap-3" data-testid="canvas-list-fallback">
      <div className="rounded-xl border border-dashed border-border px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
        当前窗口宽度 &lt; 1024px，画布降级为列表视图（数据模型与持久化不变；窄屏恢复后回到画布）。
      </div>

      {sortedNodes.length === 0 && placeholders.length === 0 && (
        <div className="rounded-xl border border-dashed border-border p-4 text-xs text-muted-foreground">
          画布为空：上传素材或使用 mock AIGC 生成后，占位节点会出现在这里。
        </div>
      )}

      <ul className="flex flex-col gap-1.5">
        {sortedNodes.map((node: CanvasNode) => {
          const typeLabel = ITEM_TYPE_LABELS[node.item_type] ?? node.item_type;
          let title = `${typeLabel} · ${node.ref_id}`;
          let detail: string | null = null;
          let actionLabel: string | null = null;
          let onAction: (() => void) | null = null;
          let asset: Asset | undefined;

          if (node.item_type === "version" || node.item_type === "preview") {
            const version = versionById.get(node.ref_id);
            title = `${node.item_type === "preview" ? "焦点预览" : "版本"} · ${
              version ? `V${version.number}` : node.ref_id
            }`;
            detail = version?.summary ?? null;
            actionLabel = "打开预览";
            onAction = () => actions.openPreview(node.ref_id);
          } else if (node.item_type === "card") {
            const card = cardById.get(node.ref_id);
            title = `卡片 · ${card ? cardTitle(card) : node.ref_id}`;
            detail = card ? `${card.kind} · ${card.state}` : null;
            actionLabel = "打开会话";
            onAction = () => actions.openCard(node.ref_id, card);
          } else if (node.item_type === "bot") {
            const bot = canvasBotInfo(
              { refId: node.ref_id, data: node.data ?? {} },
              team,
              botStates,
            );
            title = `智能体 · ${bot.name}`;
            detail = `${bot.role ?? ""} · ${AVATAR_STATE_LABELS[avatarState(bot.status)]}`.replace(
              /^ · /,
              "",
            );
            actionLabel = "打开智能体配置";
            onAction = () => actions.openBot(bot);
          } else if (node.item_type === "asset") {
            asset = assetById.get(node.ref_id);
            title = `素材 · ${asset ? assetName(asset) : node.ref_id}`;
            detail = asset
              ? `${asset.kind} · ${ASSET_STATUS_LABELS[asset.status] ?? asset.status}`
              : "素材详情加载中…";
          }

          return (
            <li
              key={node.id}
              data-testid="canvas-list-item"
              data-item-type={node.item_type}
              className="flex items-center gap-2.5 rounded-xl border border-border bg-card p-2.5"
            >
              <span className="flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-secondary text-muted-foreground">
                {node.item_type === "bot" ? (
                  <BotIcon className="size-4" aria-hidden="true" />
                ) : asset?.thumbnail_url && asset.status === "ready" ? (
                  <img
                    src={asset.thumbnail_url}
                    alt={assetName(asset)}
                    loading="lazy"
                    className="size-full object-cover"
                  />
                ) : (
                  <ImageIcon className="size-4" aria-hidden="true" />
                )}
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-medium text-foreground">{title}</div>
                {detail && (
                  <div className="truncate text-[11px] text-muted-foreground">{detail}</div>
                )}
              </div>
              {asset?.status === "failed" && (
                <button
                  type="button"
                  className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md border border-destructive/30 px-2 text-[11px] text-destructive disabled:opacity-50"
                  data-testid={`list-asset-retry-${asset.id}`}
                  disabled={actions.retryingAssetIds.has(asset.id)}
                  onClick={() => actions.retryAsset(asset.id)}
                >
                  <RefreshCwIcon
                    className={`size-3 ${actions.retryingAssetIds.has(asset.id) ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  重试
                </button>
              )}
              {onAction && actionLabel && (
                <button
                  type="button"
                  className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md border border-border px-2 text-[11px] text-body hover:bg-muted"
                  onClick={onAction}
                >
                  <EyeIcon className="size-3" aria-hidden="true" />
                  {actionLabel}
                </button>
              )}
            </li>
          );
        })}

        {placeholders.map((placeholder) => {
          const asset = assetById.get(placeholder.assetId);
          if (!asset) return null;
          return (
            <li
              key={placeholder.id}
              data-testid="canvas-list-item"
              data-item-type="asset-placeholder"
              className="flex items-center gap-2.5 rounded-xl border border-dashed border-border bg-card/70 p-2.5"
            >
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-secondary text-muted-foreground">
                <ImageIcon className="size-4" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-medium text-foreground">
                  素材 · {assetName(asset)}
                </div>
                <div className="truncate text-[11px] text-muted-foreground">
                  {asset.kind} · {ASSET_STATUS_LABELS[asset.status] ?? asset.status}
                </div>
              </div>
              {asset.status === "failed" && (
                <button
                  type="button"
                  className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md border border-destructive/30 px-2 text-[11px] text-destructive disabled:opacity-50"
                  data-testid={`list-asset-retry-${asset.id}`}
                  disabled={actions.retryingAssetIds.has(asset.id)}
                  onClick={() => actions.retryAsset(asset.id)}
                >
                  <RefreshCwIcon
                    className={`size-3 ${actions.retryingAssetIds.has(asset.id) ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  重试
                </button>
              )}
            </li>
          );
        })}
      </ul>

      {snapshot.groups.length > 0 && (
        <section className="rounded-xl border border-border bg-card p-3">
          <h3 className="mb-1.5 flex items-center gap-1 text-xs font-semibold">
            <LayersIcon className="size-3.5 text-primary" aria-hidden="true" />
            分组框
          </h3>
          <ul className="flex flex-col gap-1">
            {snapshot.groups.map((group) => (
              <li key={group.id} className="text-[11px] text-muted-foreground">
                {group.label} · {Math.round(group.x)},{Math.round(group.y)} ·{" "}
                {Math.round(group.width)}×{Math.round(group.height)}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
