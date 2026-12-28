import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckIcon,
  CopyIcon,
  ExternalLinkIcon,
  EyeIcon,
  MonitorIcon,
  RefreshCwIcon,
  SmartphoneIcon,
} from "lucide-react";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { formatDateTime, VERSION_STATUS_LABELS } from "@/lib/format";
import {
  PREVIEW_DEVICE_DIMENSIONS,
  previewSandboxFor,
  previewUrlForPage,
  type PreviewDevice,
} from "@/lib/preview";
import { DevicePreview } from "@/components/workspace/preview/DevicePreview";
import {
  useCreatePreviewLink,
  useProject,
  usePublishProject,
  usePublishState,
  useUnpublishProject,
  useVersions,
} from "@/lib/queries";

export interface PreviewTabProps {
  projectId: string;
  conversationId?: string | null;
  selectedVersionId?: string | null;
  onSelectVersion?: (versionId: string) => void;
}

/**
 * 预览 tab: selecting a verified version automatically ensures a preview link
 * and renders the app inline (iframe `preview_url`), with refresh/new-tab/copy
 * and publish / update / unpublish with frozen error-code handling
 * (docs/api/05-versions-preview-publish.md).
 */
export default function PreviewTab({
  projectId,
  conversationId,
  selectedVersionId,
  onSelectVersion,
}: PreviewTabProps) {
  const projectQuery = useProject(projectId);
  const versionsQuery = useVersions(projectId);
  const publishQuery = usePublishState(projectId);
  const createPreviewLink = useCreatePreviewLink(projectId);
  const { mutateAsync: createPreviewLinkAsync } = createPreviewLink;
  const publishMutation = usePublishProject(projectId);
  const unpublishMutation = useUnpublishProject(projectId);

  const project = projectQuery.data;
  const versions = useMemo(() => versionsQuery.data ?? [], [versionsQuery.data]);
  const publish = publishQuery.data;

  const [internalSelected, setInternalSelected] = useState<string | null>(null);
  const [device, setDevice] = useState<PreviewDevice>("desktop");
  const [selectedPage, setSelectedPage] = useState("/");
  const [frameKey, setFrameKey] = useState(0);
  const [frameState, setFrameState] = useState<{
    key: string;
    loaded: boolean;
    error: string | null;
  }>({ key: "", loaded: false, error: null });
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [autoLinkError, setAutoLinkError] = useState<{
    versionId: string;
    message: string;
  } | null>(null);
  const autoAttemptedRef = useRef<Set<string>>(new Set());
  const [copied, setCopied] = useState<"preview" | "published" | null>(null);
  const [publishTargetId, setPublishTargetId] = useState<string | null>(null);
  const [entryRoute, setEntryRoute] = useState("/");
  const [slugInput, setSlugInput] = useState("");
  const [publishError, setPublishError] = useState<string | null>(null);
  const [publishNotice, setPublishNotice] = useState<string | null>(null);
  const [confirmingUnpublish, setConfirmingUnpublish] = useState(false);

  const verifiedVersions = useMemo(
    () => versions.filter((version) => version.status === "verified"),
    [versions],
  );

  const fallbackSelectedId = useMemo(() => {
    const headId = project?.head_version_id ?? null;
    if (headId && versions.some((version) => version.id === headId)) return headId;
    if (verifiedVersions.length > 0) return verifiedVersions[0].id;
    return versions[0]?.id ?? null;
  }, [project?.head_version_id, versions, verifiedVersions]);

  const explicitSelection = selectedVersionId ?? internalSelected;
  const selectedId =
    explicitSelection && versions.some((version) => version.id === explicitSelection)
      ? explicitSelection
      : fallbackSelectedId;
  const selectedVersion = versions.find((version) => version.id === selectedId) ?? null;

  function selectVersion(versionId: string) {
    setInternalSelected(versionId);
    onSelectVersion?.(versionId);
    setSelectedPage("/");
    setFrameKey((value) => value + 1);
    setPreviewError(null);
    setCopied(null);
  }

  const previewUrl = selectedVersion?.preview_url ?? null;
  const selectedVersionKey = selectedVersion?.id ?? null;
  const selectedVersionStatus = selectedVersion?.status ?? null;

  // Verified versions render inline without a manual step: when no preview
  // link exists yet, create (or re-enable) the idempotent preview link once.
  useEffect(() => {
    if (!selectedVersionKey || selectedVersionStatus !== "verified") return;
    if (previewUrl) {
      autoAttemptedRef.current.delete(selectedVersionKey);
      setAutoLinkError((previous) =>
        previous?.versionId === selectedVersionKey ? null : previous,
      );
      return;
    }
    if (autoAttemptedRef.current.has(selectedVersionKey)) return;
    autoAttemptedRef.current.add(selectedVersionKey);
    setAutoLinkError((previous) =>
      previous?.versionId === selectedVersionKey ? null : previous,
    );
    void createPreviewLinkAsync({ versionId: selectedVersionKey, rotate: false }).catch(
      (cause) => {
        setAutoLinkError({ versionId: selectedVersionKey, message: describeError(cause) });
      },
    );
  }, [selectedVersionKey, selectedVersionStatus, previewUrl, createPreviewLinkAsync]);

  const previewPagePaths = (selectedVersion?.pages ?? [])
    .map((page) => page.path)
    .filter(Boolean);
  const previewPages = previewPagePaths.length > 0 ? previewPagePaths : ["/"];
  const effectivePreviewPage = previewPages.includes(selectedPage)
    ? selectedPage
    : (previewPages[0] ?? "/");
  const previewFrameUrl = previewUrlForPage(previewUrl, effectivePreviewPage);
  const sandbox = previewSandboxFor(previewFrameUrl ?? previewUrl);
  // Frame load/error state is keyed by URL + device + reload counter so a new
  // frame starts loading without synchronously resetting state in an effect.
  const frameIdentity = `${previewFrameUrl ?? ""}#${device}#${frameKey}`;
  const frameLoaded = frameState.key === frameIdentity && frameState.loaded;
  const frameError = frameState.key === frameIdentity ? frameState.error : null;

  useEffect(() => {
    if (!previewFrameUrl) return;
    const identity = frameIdentity;
    const timer = window.setTimeout(() => {
      setFrameState((previous) =>
        previous.key === identity
          ? previous
          : { key: identity, loaded: false, error: "预览加载超时，请检查链接或点击刷新重试。" },
      );
    }, 12_000);
    return () => window.clearTimeout(timer);
  }, [previewFrameUrl, frameIdentity]);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(null), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);

  // When the project has been published before, slug is locked to the server value.
  const publishedAt = publish?.published_at ?? null;
  const lockedSlug = publishedAt ? publish?.slug ?? "" : "";
  const slugValue = publishedAt ? lockedSlug : slugInput;

  const explicitTarget = publishTargetId
    ? verifiedVersions.find((version) => version.id === publishTargetId) ?? null
    : null;
  const targetVersion =
    explicitTarget ??
    (selectedVersion?.status === "verified" ? selectedVersion : (verifiedVersions[0] ?? null));
  const targetPagePaths = (targetVersion?.pages ?? [])
    .map((page) => page.path)
    .filter(Boolean);
  const pageOptions = targetPagePaths.length > 0 ? targetPagePaths : ["/"];
  const effectiveEntryRoute = pageOptions.includes(entryRoute) ? entryRoute : (pageOptions[0] ?? "/");

  async function retryAutoPreviewLink() {
    if (!selectedVersion || selectedVersion.status !== "verified") return;
    const versionId = selectedVersion.id;
    setAutoLinkError((previous) => (previous?.versionId === versionId ? null : previous));
    try {
      await createPreviewLinkAsync({ versionId, rotate: false });
    } catch (cause) {
      setAutoLinkError({ versionId, message: describeError(cause) });
    }
  }

  async function refreshPreview() {
    if (!selectedVersion) return;
    setPreviewError(null);
    try {
      // Idempotent preview-link call re-reads the current URL/status, then reload the iframe.
      await createPreviewLink.mutateAsync({ versionId: selectedVersion.id, rotate: false });
    } catch (cause) {
      setPreviewError(describeError(cause));
    } finally {
      setFrameKey((value) => value + 1);
    }
  }

  async function copyLink(url: string, kind: "preview" | "published") {
    try {
      await navigator.clipboard?.writeText(url);
      setCopied(kind);
    } catch {
      setPreviewError("复制失败，请手动选择链接复制。");
    }
  }

  async function submitPublish() {
    if (!targetVersion || publishMutation.isPending) return;
    setPublishError(null);
    setPublishNotice(null);
    try {
      const body: { version_id: string; entry_route: string; slug?: string } = {
        version_id: targetVersion.id,
        entry_route: effectiveEntryRoute,
      };
      if (!publishedAt && slugValue.trim()) body.slug = slugValue.trim();
      const result = await publishMutation.mutateAsync({
        ...body,
        idempotencyKey: newIdempotencyKey(),
      });
      setPublishNotice(
        result.published_url ? `发布成功：${result.published_url}` : "发布成功。",
      );
      setSlugInput("");
    } catch (cause) {
      setPublishError(describeError(cause));
    }
  }

  async function confirmUnpublish() {
    if (unpublishMutation.isPending) return;
    setPublishError(null);
    setPublishNotice(null);
    try {
      await unpublishMutation.mutateAsync({ idempotencyKey: newIdempotencyKey() });
      setConfirmingUnpublish(false);
      setPublishNotice("已下线：线上链接立即失效，应用数据保留，可随时重新发布。");
    } catch (cause) {
      setPublishError(describeError(cause));
    }
  }

  if (versionsQuery.isLoading || publishQuery.isLoading) {
    return <LoadingState label="正在加载版本与发布状态…" className="min-h-60" />;
  }
  if (versionsQuery.error) {
    return (
      <div data-testid="preview-tab" className="flex flex-col gap-3">
        <ErrorState
          title="版本列表加载失败"
          message={describeError(versionsQuery.error)}
          onRetry={() => void versionsQuery.refetch()}
        />
      </div>
    );
  }

  const targetVersionNumber = targetVersion?.number;
  const autoLinkFailure =
    selectedVersion && autoLinkError?.versionId === selectedVersion.id ? autoLinkError : null;
  const publishedVersion = publish?.published_version_id
    ? versions.find((version) => version.id === publish.published_version_id)
    : null;

  return (
    <div className="flex min-w-0 flex-col gap-3" data-testid="preview-tab">
      <section className="rounded-[16px] border border-[#EDE4DA] bg-card p-3.5 shadow-[0_10px_28px_rgba(104,62,38,0.07)]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="preview-version-select" className="text-[13px] font-semibold">
            版本
          </label>
          {selectedVersion && (
            <Badge
              variant={selectedVersion.status === "verified" ? "secondary" : "outline"}
              data-testid="version-status-badge"
            >
              {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
            </Badge>
          )}
        </div>
        {versions.length === 0 ? (
          <p className="mt-2 text-xs text-muted-foreground">项目还没有版本；生成并通过验收后会出现在这里。</p>
        ) : (
          <>
            <select
              id="preview-version-select"
              data-testid="version-selector"
              aria-label="选择版本"
              value={selectedId ?? ""}
              onChange={(event) => selectVersion(event.target.value)}
              className="mt-2 h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring"
            >
              {versions.map((version) => (
                <option key={version.id} value={version.id}>
                  V{version.number} · {VERSION_STATUS_LABELS[version.status] ?? version.status}
                  {version.branch ? ` · ${version.branch}` : ""}
                  {version.summary ? ` · ${version.summary}` : ""}
                </option>
              ))}
            </select>
            {selectedVersion && (
              <div className="mt-2 space-y-1 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  {selectedVersion.eval_score && (
                    <span
                      data-testid="selected-eval-score"
                      className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success"
                    >
                      自检 {selectedVersion.eval_score}
                    </span>
                  )}
                  {selectedVersion.branch && (
                    <span className="font-mono text-[11px] text-muted-foreground">{selectedVersion.branch}</span>
                  )}
                  {selectedVersion.verified_at && (
                    <span className="text-[11px] text-muted-foreground">
                      验证于 {formatDateTime(selectedVersion.verified_at)}
                    </span>
                  )}
                </div>
                {selectedVersion.summary && (
                  <p className="break-words leading-relaxed text-body">{selectedVersion.summary}</p>
                )}
                {selectedVersion.pages && selectedVersion.pages.length > 0 && (
                  <p className="break-all text-[11px] text-muted-foreground">
                    页面：{selectedVersion.pages.map((page) => page.path).join(" · ")}
                  </p>
                )}
              </div>
            )}
          </>
        )}
      </section>

      <section className="rounded-[16px] border border-[#EDE4DA] bg-card p-3.5 shadow-[0_10px_28px_rgba(104,62,38,0.07)]" data-testid="preview-stage">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="text-[13px] font-semibold">应用预览</h2>
          <div
            role="group"
            aria-label="预览设备"
            className="inline-flex rounded-lg border border-border bg-background p-0.5"
          >
            <button
              type="button"
              aria-pressed={device === "desktop"}
              data-testid="preview-device-desktop"
              onClick={() => setDevice("desktop")}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] transition-colors ${
                device === "desktop"
                  ? "bg-card font-medium text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <MonitorIcon className="size-3" aria-hidden="true" />
              桌面
            </button>
            <button
              type="button"
              aria-pressed={device === "mobile"}
              data-testid="preview-device-mobile"
              onClick={() => setDevice("mobile")}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] transition-colors ${
                device === "mobile"
                  ? "bg-card font-medium text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <SmartphoneIcon className="size-3" aria-hidden="true" />
              手机
            </button>
          </div>
          <span
            data-testid="preview-device-size"
            className="text-[10px] tabular-nums text-muted-foreground"
          >
            {device === "desktop"
              ? `${PREVIEW_DEVICE_DIMENSIONS.desktop.width} × ${PREVIEW_DEVICE_DIMENSIONS.desktop.height}`
              : `${PREVIEW_DEVICE_DIMENSIONS.mobile.width} × ${PREVIEW_DEVICE_DIMENSIONS.mobile.height}`}
          </span>
          {selectedVersion?.status === "verified" && (
            <label className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
              <span>页面</span>
              <select
                data-testid="preview-page-select"
                aria-label="选择预览页面"
                value={effectivePreviewPage}
                onChange={(event) => setSelectedPage(event.target.value)}
                className="h-6 rounded-md border border-input bg-background px-1.5 text-[11px] text-foreground outline-none focus-visible:border-ring"
              >
                {previewPages.map((path) => (
                  <option key={path} value={path}>
                    {path}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-1">
            {previewUrl && (
              <>
                <Button
                  size="xs"
                  variant="outline"
                  data-testid="refresh-preview"
                  disabled={createPreviewLink.isPending}
                  onClick={() => void refreshPreview()}
                >
                  <RefreshCwIcon className="size-3" aria-hidden="true" />
                  刷新
                </Button>
                <Button size="xs" variant="outline" asChild>
                  <a
                    href={previewFrameUrl ?? previewUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    data-testid="open-preview-new-tab"
                  >
                    <ExternalLinkIcon className="size-3" aria-hidden="true" />
                    新标签打开
                  </a>
                </Button>
                <Button
                  size="xs"
                  variant="ghost"
                  data-testid="copy-preview-link"
                  onClick={() => void copyLink(previewUrl, "preview")}
                >
                  {copied === "preview" ? (
                    <CheckIcon className="size-3" aria-hidden="true" />
                  ) : (
                    <CopyIcon className="size-3" aria-hidden="true" />
                  )}
                  {copied === "preview" ? "已复制" : "分享"}
                </Button>
              </>
            )}
          </div>
        </div>

        {!selectedVersion ? (
          <EmptyState
            className="min-h-[200px]"
            icon={<EyeIcon className="size-4" />}
            title="暂无可预览版本"
            description="在聊天中发送需求，生成并通过 Pip 验收后即可在此预览应用。"
          />
        ) : selectedVersion.status !== "verified" ? (
          <div
            data-testid="preview-not-verified"
            className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-background p-6 text-center"
          >
            <p className="text-sm font-medium">该版本尚未通过验证</p>
            <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
              V{selectedVersion.number} 状态为「{VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}」，
              只有已验证（verified）版本可以预览或发布。
            </p>
          </div>
        ) : autoLinkFailure ? (
          <div
            data-testid="preview-link-error"
            role="alert"
            className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-destructive/40 bg-background p-6 text-center"
          >
            <div className="flex size-10 items-center justify-center rounded-xl bg-destructive/10 text-destructive">
              <MonitorIcon className="size-5" aria-hidden="true" />
            </div>
            <p className="text-sm font-medium">预览准备失败</p>
            <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
              {autoLinkFailure.message}
            </p>
            <Button
              size="sm"
              variant="outline"
              data-testid="retry-preview-link"
              onClick={() => void retryAutoPreviewLink()}
            >
              重试
            </Button>
          </div>
        ) : !previewUrl ? (
          <div
            data-testid="preview-link-loading"
            role="status"
            className="flex min-h-[220px] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-background p-6 text-center"
          >
            <span
              className="size-4 animate-spin rounded-full border-2 border-border border-t-primary"
              aria-hidden="true"
            />
            <p className="text-sm font-medium">正在准备应用预览…</p>
            <p className="max-w-xs text-xs leading-relaxed text-muted-foreground">
              打开预览时会自动生成隔离的 pv-* 预览链接；确认无误后再单独发布上线。
            </p>
          </div>
        ) : (
          <div data-testid="preview-frame-wrap" className="relative">
            <DevicePreview
              url={previewFrameUrl ?? previewUrl}
              device={device}
              frameKey={frameKey}
              sandbox={sandbox}
              loaded={frameLoaded}
              error={frameError}
              onLoad={() =>
                setFrameState({ key: frameIdentity, loaded: true, error: null })
              }
              onError={() =>
                setFrameState({
                  key: frameIdentity,
                  loaded: false,
                  error: "无法加载预览页面，请检查预览链接或稍后重试。",
                })
              }
              onRetry={() => setFrameKey((value) => value + 1)}
            />
          </div>
        )}
        {selectedVersion?.status === "verified" && (
          <p
            data-testid="preview-auto-note"
            className="mt-2 text-[11px] leading-relaxed text-muted-foreground"
          >
            预览会自动生成不可枚举的 pv-* 链接，并使用与线上发布隔离的数据命名空间；确认无误后再在下方发布上线。
          </p>
        )}
        {previewError && (
          <p role="alert" className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive">
            {previewError}
          </p>
        )}
      </section>

      <section className="rounded-[16px] border border-[#EDE4DA] bg-card p-3.5 shadow-[0_10px_28px_rgba(104,62,38,0.07)]" data-testid="publish-panel">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[13px] font-semibold">发布到线上</h2>
          {publish?.published_version_id ? (
            <span
              data-testid="published-state"
              className="rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-medium text-success"
            >
              已发布
            </span>
          ) : (
            <span
              data-testid="published-state"
              className="rounded-full bg-secondary px-2 py-0.5 text-[11px] text-muted-foreground"
            >
              未发布
            </span>
          )}
        </div>

        {publishQuery.error ? (
          <ErrorState
            title="发布状态加载失败"
            message={describeError(publishQuery.error)}
            onRetry={() => void publishQuery.refetch()}
          />
        ) : (
          <>
            {publish?.published_version_id && publish.published_url ? (
              <div className="mb-3 space-y-1.5 rounded-lg border border-border bg-background p-2.5">
                <a
                  href={publish.published_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-testid="published-link"
                  className="flex items-center gap-1 break-all text-xs font-medium text-primary underline-offset-2 hover:underline"
                >
                  {publish.published_url}
                  <ExternalLinkIcon className="size-3 shrink-0" aria-hidden="true" />
                </a>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                  <span>
                    slug：<span className="font-mono text-body">{publish.slug ?? "—"}</span>
                  </span>
                  <span>
                    线上版本：
                    {publishedVersion ? `V${publishedVersion.number}` : (publish.published_version_id ?? "—")}
                  </span>
                  {publish.published_entry_route && <span>入口：{publish.published_entry_route}</span>}
                  {publish.published_at && <span>发布于 {formatDateTime(publish.published_at)}</span>}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button
                    size="xs"
                    variant="outline"
                    data-testid="copy-published-link"
                    onClick={() => void copyLink(publish.published_url as string, "published")}
                  >
                    {copied === "published" ? (
                      <CheckIcon className="size-3" aria-hidden="true" />
                    ) : (
                      <CopyIcon className="size-3" aria-hidden="true" />
                    )}
                    {copied === "published" ? "已复制" : "复制链接"}
                  </Button>
                  {publish.update_available && (
                    <Badge variant="secondary">有可更新的已验证版本</Badge>
                  )}
                </div>
              </div>
            ) : (
              <p className="mb-3 text-xs leading-relaxed text-muted-foreground">
                尚未发布到线上。发布后可通过公网子域链接访问；应用数据按 slug 命名空间持久化。
              </p>
            )}

            <div className="grid gap-2 sm:grid-cols-2">
              <label className="block text-xs">
                <span className="mb-1 block text-[11px] text-muted-foreground">发布版本（仅已验证）</span>
                <select
                  data-testid="publish-version-select"
                  aria-label="发布版本"
                  value={targetVersion?.id ?? ""}
                  onChange={(event) => {
                    setPublishTargetId(event.target.value);
                    setPublishError(null);
                  }}
                  disabled={verifiedVersions.length === 0 || publishMutation.isPending}
                  className="h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring disabled:opacity-60"
                >
                  {verifiedVersions.length === 0 && <option value="">没有已验证版本</option>}
                  {verifiedVersions.map((version) => (
                    <option key={version.id} value={version.id}>
                      V{version.number}
                      {version.summary ? ` · ${version.summary}` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs">
                <span className="mb-1 block text-[11px] text-muted-foreground">入口路由</span>
                <select
                  data-testid="entry-route-select"
                  aria-label="入口路由"
                  value={effectiveEntryRoute}
                  onChange={(event) => setEntryRoute(event.target.value)}
                  disabled={publishMutation.isPending}
                  className="h-8 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring disabled:opacity-60"
                >
                  {pageOptions.map((path) => (
                    <option key={path} value={path}>
                      {path}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <label className="mt-2 block text-xs">
              <span className="mb-1 block text-[11px] text-muted-foreground">
                slug（首次发布可选，留空自动生成；首次发布后锁定）
              </span>
              <Input
                data-testid="slug-input"
                aria-label="发布 slug"
                value={slugValue}
                readOnly={Boolean(publishedAt)}
                disabled={publishMutation.isPending}
                onChange={(event) => setSlugInput(event.target.value)}
                placeholder="shanye-coffee"
                className="h-8 font-mono text-xs"
              />
              <span className="mt-1 block text-[11px] text-muted-foreground">
                3–24 位小写字母/数字/连字符；保留词与 pv- 前缀不可用。
              </span>
            </label>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                data-testid="publish-submit"
                disabled={!targetVersion || publishMutation.isPending}
                title={!targetVersion ? "没有已验证版本，无法发布" : undefined}
                onClick={() => void submitPublish()}
              >
                {publishMutation.isPending
                  ? "发布中…"
                  : publish?.published_version_id
                    ? `更新线上${targetVersionNumber ? `（V${targetVersionNumber}）` : ""}`
                    : `发布${targetVersionNumber ? ` V${targetVersionNumber}` : ""}`}
              </Button>
              {publish?.published_version_id && !confirmingUnpublish && (
                <Button
                  size="sm"
                  variant="outline"
                  data-testid="unpublish-button"
                  disabled={unpublishMutation.isPending}
                  onClick={() => {
                    setConfirmingUnpublish(true);
                    setPublishError(null);
                    setPublishNotice(null);
                  }}
                >
                  下线
                </Button>
              )}
            </div>
            {confirmingUnpublish && (
              <div
                role="alertdialog"
                aria-label="确认下线"
                className="mt-2 rounded-lg border border-border bg-background p-2.5 text-xs"
              >
                <p className="text-body">
                  确认下线当前发布？线上链接会立即失效（404），应用数据与版本保留，可随时重新发布。
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Button
                    size="xs"
                    variant="destructive"
                    data-testid="confirm-unpublish"
                    disabled={unpublishMutation.isPending}
                    onClick={() => void confirmUnpublish()}
                  >
                    {unpublishMutation.isPending ? "下线中…" : "确认下线"}
                  </Button>
                  <Button
                    size="xs"
                    variant="ghost"
                    data-testid="cancel-unpublish"
                    disabled={unpublishMutation.isPending}
                    onClick={() => setConfirmingUnpublish(false)}
                  >
                    取消
                  </Button>
                </div>
              </div>
            )}
            {publishNotice && (
              <p role="status" className="mt-2 rounded-lg bg-success-soft px-2.5 py-2 text-xs text-success">
                {publishNotice}
              </p>
            )}
            {publishError && (
              <p
                role="alert"
                data-testid="publish-error"
                className="mt-2 rounded-lg bg-destructive/8 px-2.5 py-2 text-xs text-destructive"
              >
                {publishError}
              </p>
            )}
            {verifiedVersions.length === 0 && (
              <p
                data-testid="publish-disabled-reason"
                className="mt-2 rounded-lg bg-secondary px-2.5 py-2 text-[11px] leading-relaxed text-muted-foreground"
              >
                发布不可用：项目还没有已验证（verified）版本。草稿/失败版本可以查看，但不能预览或发布；请先在聊天中完成构建与验收。
              </p>
            )}
            {conversationId && (
              <p className="mt-2 text-[11px] text-muted-foreground">
                正在预览会话上下文；点击聊天中的版本卡「预览」会同步选中该版本。
              </p>
            )}
          </>
        )}
      </section>
    </div>
  );
}
