import { useCallback, useEffect, useMemo, useState, type ChangeEvent, type FormEvent } from "react";
import { LayersIcon, RefreshCwIcon, UploadIcon, XIcon } from "lucide-react";

import { ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { describeWorkspaceError } from "@/lib/workspace-errors";
import { useCards, useOverview, useVersions } from "@/lib/queries";
import { useProjectEvents } from "@/lib/sse-store";
import { useCanvasController } from "@/lib/use-canvas-controller";
import { useNarrowViewport } from "@/lib/use-media-query";
import {
  useGenerateAsset,
  useProjectAssets,
  useRetryAsset,
  useUploadAsset,
} from "@/lib/workspace-queries";
import type { Card } from "@/lib/types";
import { CanvasFlow } from "./canvas/CanvasFlow";
import { CanvasListView } from "./canvas/CanvasListView";
import type { CanvasBotInfo, CanvasFlowNode, CanvasNodeActions } from "./canvas/canvas-types";

export interface CanvasTabProps {
  projectId: string;
  conversationId?: string | null;
  onOpenPreview?: (versionId: string) => void;
  onOpenCard?: (cardId: string, card?: Card) => void;
  onOpenBot?: (bot: CanvasBotInfo) => void;
}

const ACCEPTED_UPLOAD_TYPES =
  ".png,.jpg,.jpeg,.webp,.gif,.mp4,.webm,.mp3,.wav,.txt,.md,image/png,image/jpeg,image/webp,image/gif,video/mp4,video/webm,audio/mpeg,audio/wav,text/plain,text/markdown";

/**
 * World Canvas tab (ADR-0007, docs/api/06): loads GET /canvas (nodes, groups,
 * derived edges), renders custom nodes via @xyflow/react, persists drags and
 * viewport with base_revision conflict retry, uploads assets, and projects
 * pending/failed AIGC jobs as placeholder nodes. No live iframe/video inside
 * nodes; below 1024px it degrades to a list.
 */
export default function CanvasTab({
  projectId,
  conversationId,
  onOpenPreview,
  onOpenCard,
  onOpenBot,
}: CanvasTabProps) {
  const { controller, state } = useCanvasController(projectId);
  const narrow = useNarrowViewport();

  const versionsQuery = useVersions(projectId);
  const cardsQuery = useCards(projectId);
  const assetsQuery = useProjectAssets(projectId);
  const overviewQuery = useOverview(projectId, conversationId);
  const botStates = useProjectEvents((stream) => stream.bots);
  const streamCanvasRevision = useProjectEvents((stream) => stream.canvas.revision);

  const uploadMutation = useUploadAsset(projectId);
  const generateMutation = useGenerateAsset(projectId);
  const retryMutation = useRetryAsset(projectId);
  const { mutate: retryAssetMutate } = retryMutation;

  const [aigcKind, setAigcKind] = useState<"image" | "video">("image");
  const [aigcPrompt, setAigcPrompt] = useState("");
  const [aigcError, setAigcError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const versions = useMemo(() => versionsQuery.data ?? [], [versionsQuery.data]);
  const cards = useMemo(() => cardsQuery.data ?? [], [cardsQuery.data]);
  const assets = useMemo(() => assetsQuery.data ?? [], [assetsQuery.data]);
  const team = useMemo(() => overviewQuery.data?.team ?? [], [overviewQuery.data?.team]);

  useEffect(() => {
    if (streamCanvasRevision > 0) void controller.refreshIfStale(streamCanvasRevision);
  }, [controller, streamCanvasRevision]);

  const retryingAssetIds = useMemo(() => {
    const ids = new Set<string>();
    if (retryMutation.isPending && retryMutation.variables) ids.add(retryMutation.variables);
    return ids;
  }, [retryMutation.isPending, retryMutation.variables]);

  const actions = useMemo<CanvasNodeActions>(
    () => ({
      openPreview: (versionId) => onOpenPreview?.(versionId),
      openCard: (cardId, card) => onOpenCard?.(cardId, card),
      openBot: (bot) => onOpenBot?.(bot),
      retryAsset: (assetId) => {
        setActionError(null);
        setActionNotice(null);
        retryAssetMutate(assetId, {
          onSuccess: () => setActionNotice("已重新提交该素材的处理/生成任务。"),
          onError: (cause) => setActionError(describeWorkspaceError(cause)),
        });
      },
      retryingAssetIds,
    }),
    [onOpenPreview, onOpenCard, onOpenBot, retryAssetMutate, retryingAssetIds],
  );

  const handleNodeClick = useCallback(
    (node: CanvasFlowNode) => {
      const { kind, flowNode, card, bot } = node.data;
      if ((kind === "version" || kind === "preview") && flowNode?.ref_id) {
        onOpenPreview?.(flowNode.ref_id);
      } else if (kind === "card" && flowNode?.ref_id) {
        onOpenCard?.(flowNode.ref_id, card);
      } else if (kind === "bot" && bot) {
        onOpenBot?.(bot);
      }
    },
    [onOpenPreview, onOpenCard, onOpenBot],
  );

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploadError(null);
    setActionNotice(null);
    try {
      const response = await uploadMutation.mutateAsync({ file });
      setActionNotice(
        `已上传「${response.asset.original_filename ?? file.name}」，处理完成后会自动出现在画布上。`,
      );
    } catch (cause) {
      setUploadError(describeWorkspaceError(cause, "上传失败"));
    }
  }

  async function handleGenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const prompt = aigcPrompt.trim();
    if (!prompt) return;
    setAigcError(null);
    setActionNotice(null);
    try {
      const response = await generateMutation.mutateAsync({ kind: aigcKind, prompt });
      setAigcPrompt("");
      setActionNotice(
        `已提交 mock AIGC 任务（${response.asset.id.slice(0, 10)}…），生成中占位已出现在画布上。`,
      );
    } catch (cause) {
      setAigcError(describeWorkspaceError(cause, "提交生成任务失败"));
    }
  }

  const snapshot = state.snapshot;
  const isEmptyCanvas =
    snapshot !== null &&
    snapshot.nodes.length === 0 &&
    snapshot.groups.length === 0 &&
    assets.length === 0;

  return (
    <div className="flex min-w-0 flex-col gap-2.5" data-testid="canvas-tab">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-[13px] font-semibold">World Canvas</h2>
        {snapshot && (
          <Badge variant="outline" data-testid="canvas-revision">
            修订 {snapshot.revision}
          </Badge>
        )}
        {state.saving && (
          <span
            role="status"
            className="inline-flex items-center gap-1 text-[11px] text-muted-foreground"
            data-testid="canvas-saving"
          >
            <span
              className="size-3 animate-spin rounded-full border-2 border-border border-t-primary"
              aria-hidden="true"
            />
            保存中…
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-1">
          <Button
            type="button"
            variant="outline"
            size="xs"
            data-testid="canvas-add-group"
            disabled={!snapshot || state.status !== "ready"}
            onClick={() => void controller.createGroup("素材")}
          >
            <LayersIcon className="size-3" aria-hidden="true" />
            新建分组
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            data-testid="canvas-refresh"
            onClick={() => void controller.reload()}
          >
            <RefreshCwIcon className="size-3" aria-hidden="true" />
            刷新
          </Button>
        </div>
      </div>

      <section className="rounded-xl border border-border bg-card p-2.5" data-testid="canvas-asset-tools">
        <div className="flex flex-wrap items-center gap-2">
          <label
            className={`inline-flex h-7 cursor-pointer items-center gap-1 rounded-lg border border-border bg-background px-2.5 text-xs font-medium transition-colors hover:bg-muted ${
              uploadMutation.isPending ? "pointer-events-none opacity-60" : ""
            }`}
          >
            <UploadIcon className="size-3" aria-hidden="true" />
            {uploadMutation.isPending ? "上传中…" : "上传素材"}
            <input
              type="file"
              data-testid="canvas-upload-input"
              aria-label="上传素材"
              className="sr-only"
              accept={ACCEPTED_UPLOAD_TYPES}
              disabled={uploadMutation.isPending}
              onChange={(event) => void handleUpload(event)}
            />
          </label>
          <span className="text-[10px] leading-snug text-muted-foreground">
            PNG/JPEG/WebP/GIF、MP4/WebM、MP3/WAV、TXT/MD（≤25MB；拒绝 SVG/HTML/JS）
          </span>
        </div>
        <form className="mt-2 flex flex-wrap items-center gap-1.5" onSubmit={(event) => void handleGenerate(event)}>
          <select
            data-testid="canvas-aigc-kind"
            aria-label="AIGC 素材类型"
            value={aigcKind}
            onChange={(event) => setAigcKind(event.target.value === "video" ? "video" : "image")}
            className="h-7 rounded-lg border border-input bg-background px-1.5 text-xs text-foreground outline-none focus-visible:border-ring"
          >
            <option value="image">图片</option>
            <option value="video">视频</option>
          </select>
          <Input
            data-testid="canvas-aigc-prompt"
            aria-label="AIGC 提示词"
            value={aigcPrompt}
            onChange={(event) => setAigcPrompt(event.target.value)}
            placeholder="描述要生成的素材（mock AIGC 占位）"
            maxLength={4000}
            className="h-7 min-w-0 flex-1 text-xs"
          />
          <Button
            type="submit"
            size="xs"
            data-testid="canvas-aigc-submit"
            disabled={generateMutation.isPending || aigcPrompt.trim().length === 0}
          >
            {generateMutation.isPending ? "提交中…" : "生成（mock）"}
          </Button>
        </form>
        <p className="mt-1.5 text-[10px] text-muted-foreground">
          开发期使用 mock provider；提示词含「fail」时 mock 返回失败状态，可用于验证失败重试。生成中的素材先显示占位节点，就绪后替换为正式素材节点。
        </p>
      </section>

      {state.notice && (
        <div
          role="status"
          data-testid="canvas-notice"
          className="flex items-start gap-2 rounded-lg bg-warning-soft px-2.5 py-2 text-xs text-warning"
        >
          <span className="min-w-0 flex-1 break-words">{state.notice}</span>
          <button
            type="button"
            aria-label="关闭画布提示"
            className="shrink-0 rounded p-0.5 hover:bg-warning/10"
            onClick={() => controller.dismissNotice()}
          >
            <XIcon className="size-3" aria-hidden="true" />
          </button>
        </div>
      )}
      {state.error && (
        <div
          role="alert"
          data-testid="canvas-error"
          className="flex flex-wrap items-center gap-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive"
        >
          <span className="min-w-0 flex-1 break-words">{state.error}</span>
          {state.status === "error" && (
            <Button
              type="button"
              size="xs"
              variant="outline"
              data-testid="canvas-error-retry"
              onClick={() => void controller.reload()}
            >
              重试加载
            </Button>
          )}
          <button
            type="button"
            aria-label="关闭画布错误"
            className="shrink-0 rounded p-0.5 hover:bg-destructive/10"
            onClick={() => controller.dismissError()}
          >
            <XIcon className="size-3" aria-hidden="true" />
          </button>
        </div>
      )}
      {(uploadError ?? aigcError ?? actionError) && (
        <p
          role="alert"
          data-testid="canvas-action-error"
          className="rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive"
        >
          {uploadError ?? aigcError ?? actionError}
        </p>
      )}
      {actionNotice && (
        <p
          role="status"
          data-testid="canvas-action-notice"
          className="flex items-start gap-2 rounded-lg bg-success-soft px-2.5 py-2 text-xs text-success"
        >
          <span className="min-w-0 flex-1 break-words">{actionNotice}</span>
          <button
            type="button"
            aria-label="关闭素材提示"
            className="shrink-0 rounded p-0.5 hover:bg-success/10"
            onClick={() => setActionNotice(null)}
          >
            <XIcon className="size-3" aria-hidden="true" />
          </button>
        </p>
      )}

      {state.status === "loading" && !snapshot && (
        <LoadingState label="正在加载画布…" className="min-h-60" />
      )}
      {state.status === "error" && !snapshot && (
        <ErrorState
          title="画布加载失败"
          message={state.error ?? "无法加载画布，请重试。"}
          onRetry={() => void controller.reload()}
        />
      )}

      {snapshot && (
        <>
          {isEmptyCanvas && (
            <div
              data-testid="canvas-empty"
              className="rounded-xl border border-dashed border-border px-3 py-2 text-xs leading-relaxed text-muted-foreground"
            >
              画布为空：上传素材或使用 mock AIGC 生成后素材节点会出现在「素材」分组；已验证版本、卡片与 Bot 节点由服务端自动投影。
            </div>
          )}
          {assetsQuery.error && (
            <ErrorState
              title="素材列表加载失败"
              message={describeWorkspaceError(assetsQuery.error)}
              onRetry={() => void assetsQuery.refetch()}
            />
          )}
          {narrow ? (
            <CanvasListView
              snapshot={snapshot}
              assets={assets}
              versions={versions}
              cards={cards}
              team={team}
              botStates={botStates as Record<string, string>}
              actions={actions}
            />
          ) : (
            <CanvasFlow
              snapshot={snapshot}
              pendingNodes={state.pendingNodes}
              pendingGroups={state.pendingGroups}
              assets={assets}
              versions={versions}
              cards={cards}
              team={team}
              botStates={botStates as Record<string, string>}
              actions={actions}
              onNodePositionChange={(nodeId, x, y) => controller.moveNodeLocal(nodeId, x, y)}
              onGroupPositionChange={(groupId, x, y) => controller.moveGroupLocal(groupId, x, y)}
              onNodeDragStop={(nodeId) => void controller.saveNodePosition(nodeId)}
              onGroupDragStop={(groupId) => void controller.saveGroupPosition(groupId)}
              onViewportChange={(viewport) => void controller.saveViewport(viewport)}
              onNodeClick={handleNodeClick}
            />
          )}
        </>
      )}
    </div>
  );
}
