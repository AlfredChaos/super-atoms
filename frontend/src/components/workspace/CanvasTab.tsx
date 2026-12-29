import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  LayersIcon,
  RefreshCwIcon,
  SparklesIcon,
  UploadIcon,
  XIcon,
} from "lucide-react";

import { ErrorState, LoadingState } from "@/components/states";
import { StatusToast } from "@/components/status-ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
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
 * World Canvas tab (ADR-0007, docs/api/06): the whole panel is the canvas.
 * The top toolbar mirrors the prototype (title, zoom, fit, upload, generate,
 * refresh), while nodes, groups and derived edges are projected by the server.
 * Below 1024px it degrades to a list.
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

  const [aigcOpen, setAigcOpen] = useState(false);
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
      setAigcOpen(false);
      setActionNotice(
        `已提交生成任务（${response.asset.id.slice(0, 10)}…），生成中占位已出现在画布上。`,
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

  const projectLabel = useMemo(() => {
    const name = overviewQuery.data?.project.name || "";
    // The versions API returns newest first; sort defensively and show the
    // two most recent versions (e.g. "V3 / V2") instead of the oldest pair.
    const versionLabels = [...versions]
      .sort((a, b) => b.number - a.number)
      .slice(0, 2)
      .map((version) => `V${version.number}`)
      .join(" / ");
    return [name, versionLabels].filter(Boolean).join(" · ");
  }, [overviewQuery.data?.project.name, versions]);

  const uploadControl = (
    <label
      className={`inline-flex h-7 cursor-pointer items-center gap-1 rounded-full border border-[#EDE4DA] bg-white px-2.5 text-[11.5px] font-semibold text-foreground transition-colors hover:border-[#E2D0BE] hover:bg-muted ${
        uploadMutation.isPending ? "pointer-events-none opacity-60" : ""
      }`}
    >
      <UploadIcon className="size-3" aria-hidden="true" />
      {uploadMutation.isPending ? "上传中…" : "上传"}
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
  );

  const toolbarActions: ReactNode = (
    <>
      <Button
        type="button"
        size="xs"
        variant="outline"
        data-testid="canvas-aigc-toggle"
        aria-expanded={aigcOpen}
        onClick={() => setAigcOpen((open) => !open)}
        className="bg-white"
      >
        <SparklesIcon className="size-3" aria-hidden="true" />
        生成
      </Button>
      {uploadControl}
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label="新建分组"
        title="新建分组"
        data-testid="canvas-add-group"
        disabled={!snapshot || state.status !== "ready"}
        onClick={() => void controller.createGroup("素材")}
      >
        <LayersIcon className="size-3.5" aria-hidden="true" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label="刷新画布"
        title="刷新画布"
        data-testid="canvas-refresh"
        onClick={() => void controller.reload()}
      >
        <RefreshCwIcon className="size-3.5" aria-hidden="true" />
      </Button>
    </>
  );

  const aigcStrip = aigcOpen && (
    <form
      data-testid="canvas-aigc-panel"
      className="mx-3 mt-2 flex flex-wrap items-center gap-1.5 rounded-xl border border-[#EDE4DA] bg-card px-2.5 py-2"
      onSubmit={(event) => void handleGenerate(event)}
    >
      <SparklesIcon className="size-3.5 text-primary" aria-hidden="true" />
      <Select
        data-testid="canvas-aigc-kind"
        aria-label="AIGC 素材类型"
        className="h-7 w-auto text-xs"
        value={aigcKind}
        onChange={(value) => setAigcKind(value === "video" ? "video" : "image")}
      >
        <option value="image">图片</option>
        <option value="video">视频</option>
      </Select>
      <Input
        data-testid="canvas-aigc-prompt"
        aria-label="AIGC 提示词"
        value={aigcPrompt}
        onChange={(event) => setAigcPrompt(event.target.value)}
        placeholder="描述要生成的素材"
        maxLength={4000}
        className="h-7 min-w-0 flex-1 text-xs"
      />
      <Button
        type="submit"
        size="xs"
        data-testid="canvas-aigc-submit"
        disabled={generateMutation.isPending || aigcPrompt.trim().length === 0}
      >
        {generateMutation.isPending ? "提交中…" : "生成"}
      </Button>
      <button
        type="button"
        aria-label="关闭生成"
        className="rounded p-0.5 text-muted-foreground hover:bg-muted"
        onClick={() => setAigcOpen(false)}
      >
        <XIcon className="size-3" aria-hidden="true" />
      </button>
    </form>
  );

  const narrowToolbar = (
    <div className="flex flex-wrap items-center gap-2 px-3 pb-2 pt-3">
      <div className="min-w-0">
        <div className="kicker text-muted-foreground">WORLD CANVAS</div>
        {projectLabel && (
          <div className="truncate text-[11px] text-muted-foreground">{projectLabel}</div>
        )}
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-1.5">{toolbarActions}</div>
    </div>
  );

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col" data-testid="canvas-tab">
      {narrow && narrowToolbar}
      {aigcStrip}

      {state.notice && (
        <div
          role="status"
          data-testid="canvas-notice"
          className="mx-3 mt-2 flex items-start gap-2 rounded-lg bg-warning-soft px-2.5 py-1.5 text-xs text-warning"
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
          className="mx-3 mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-destructive/8 px-2.5 py-1.5 text-xs text-destructive"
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
          className="ux-toast mx-3 mt-2 rounded-lg bg-destructive/8 px-2.5 py-1.5 text-xs text-destructive"
        >
          {uploadError ?? aigcError ?? actionError}
        </p>
      )}
      {actionNotice && (
        <StatusToast
          tone="success"
          data-testid="canvas-action-notice"
          onDismiss={() => setActionNotice(null)}
          className="mx-3 mt-2 flex items-start gap-2 px-2.5 py-1.5"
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
        </StatusToast>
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
              className="px-3 pt-2 text-xs text-muted-foreground"
            >
              画布为空：上传素材或生成后，节点会出现在「素材」分组。
            </div>
          )}
          {assetsQuery.error && (
            <div className="px-3 pt-2">
              <ErrorState
                title="素材列表加载失败"
                message={describeWorkspaceError(assetsQuery.error)}
                onRetry={() => void assetsQuery.refetch()}
              />
            </div>
          )}
          {narrow ? (
            <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-3 pb-3">
              <CanvasListView
                snapshot={snapshot}
                assets={assets}
                versions={versions}
                cards={cards}
                team={team}
                botStates={botStates as Record<string, string>}
                actions={actions}
              />
            </div>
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
              projectLabel={projectLabel}
              toolbarActions={toolbarActions}
              onNodePositionChange={(nodeId, x, y) => controller.moveNodeLocal(nodeId, x, y)}
              onGroupPositionChange={(groupId, x, y) => controller.moveGroupLocal(groupId, x, y)}
              onNodeDragStop={(nodeId) => void controller.saveNodePosition(nodeId)}
              onGroupDragStop={(groupId) => void controller.saveGroupPosition(groupId)}
              onViewportChange={(viewport) => void controller.saveViewport(viewport)}
              onNodeClick={handleNodeClick}
            />
          )}
          <div
            data-testid="canvas-hint"
            className="flex h-7 shrink-0 items-center border-t border-[#EDE4DA] px-3 font-mono text-[9.5px] text-muted-foreground"
          >
            拖动画布平移 · 滚轮缩放 · 拖动节点调整位置 · 点击节点查看
          </div>
        </>
      )}
    </div>
  );
}
