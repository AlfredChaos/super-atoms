import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  CopyIcon,
  ExternalLinkIcon,
  EyeIcon,
  MonitorIcon,
  RefreshCwIcon,
  SmartphoneIcon,
} from "lucide-react";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { newIdempotencyKey } from "@/lib/contract";
import { describeError } from "@/lib/error-text";
import { formatDateTime, VERSION_STATUS_LABELS } from "@/lib/format";
import {
  PREVIEW_DEVICE_DIMENSIONS,
  previewSandboxFor,
  previewUrlForPage,
  truncateSummary,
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
 * 预览 tab: compact toolbar (version / self-check / share / publish) above a
 * large inline iframe. Selecting a verified version automatically ensures a
 * preview link (no publish step, no new page); publishing is a compact
 * collapsible strip so the iframe stays the focus.
 */
export default function PreviewTab({
  projectId,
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
  const [publishOpen, setPublishOpen] = useState(false);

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
  // Device switches only resize/reposition the stage; the iframe document must
  // survive so desktop ↔ mobile keeps scroll/form state (no reload flash).
  const frameIdentity = `${previewFrameUrl ?? ""}#${frameKey}`;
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

  // A CSP `frame-src` block (issue #153) does not reliably fire iframe error
  // events; listen for the parent document's securitypolicyviolation instead.
  useEffect(() => {
    if (!previewFrameUrl) return;
    const identity = frameIdentity;
    let frameOrigin: string;
    try {
      frameOrigin = new URL(previewFrameUrl, window.location.origin).origin;
    } catch {
      return;
    }
    function handleViolation(event: SecurityPolicyViolationEvent) {
      const directive = event.effectiveDirective || event.violatedDirective || "";
      if (!directive.startsWith("frame-src")) return;
      let blockedOrigin: string;
      try {
        blockedOrigin = new URL(event.blockedURI, window.location.origin).origin;
      } catch {
        return;
      }
      if (blockedOrigin !== frameOrigin) return;
      setFrameState({
        key: identity,
        loaded: false,
        error: "预览被浏览器安全策略（CSP）拦截，请刷新页面或在新标签打开。",
      });
    }
    document.addEventListener("securitypolicyviolation", handleViolation);
    return () =>
      document.removeEventListener("securitypolicyviolation", handleViolation);
  }, [previewFrameUrl, frameIdentity]);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(null), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);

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
  const effectiveEntryRoute = pageOptions.includes(entryRoute)
    ? entryRoute
    : (pageOptions[0] ?? "/");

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
    return (
      <ListSkeleton
        rows={2}
        label="正在加载版本与发布状态…"
        className="min-h-60 p-3"
      />
    );
  }
  if (versionsQuery.error) {
    return (
      <div data-testid="preview-tab" className="flex flex-col gap-3 p-3">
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
  const hostLabel = (() => {
    if (!previewUrl) return "";
    try {
      return new URL(previewUrl, window.location.origin).host;
    } catch {
      return previewUrl;
    }
  })();
  const pageLabel =
    effectivePreviewPage === "/"
      ? "首页"
      : previewPages.length > 1
        ? (selectedVersion?.pages?.find((page) => page.path === effectivePreviewPage)?.title ||
          effectivePreviewPage)
        : effectivePreviewPage;

  return (
    <div data-testid="preview-tab" className="flex min-h-0 min-w-0 flex-1 flex-col">
      {/* Compact toolbar: version / self-check / share / publish (pv-head) */}
      <div className="flex flex-wrap items-center gap-1.5 px-[14px] pb-1 pt-3">
        {versions.length === 0 ? (
          <span className="text-xs text-muted-foreground">暂无版本</span>
        ) : (
          <Select
            id="preview-version-select"
            data-testid="version-selector"
            aria-label="选择版本"
            className="h-7 w-auto min-w-[96px] max-w-[140px] shrink-0 gap-1 border-[#EDE4DA] bg-white px-2 text-xs font-semibold"
            value={selectedId ?? ""}
            onChange={selectVersion}
          >
            {versions.map((version) => (
              <option
                key={version.id}
                value={version.id}
                title={`V${version.number} · ${VERSION_STATUS_LABELS[version.status] ?? version.status}${version.branch ? ` · ${version.branch}` : ""}${version.summary ? ` · ${version.summary}` : ""}`}
              >
                V{version.number} · {VERSION_STATUS_LABELS[version.status] ?? version.status}
              </option>
            ))}
          </Select>
        )}
        {selectedVersion && (
          <>
            {selectedVersion.eval_score && (
              <span
                data-testid="selected-eval-score"
                className="pill pill-ok"
              >
                自检 {selectedVersion.eval_score}
              </span>
            )}
            {selectedVersion.status !== "verified" && (
              <Badge
                variant="outline"
                data-testid="version-status-badge"
              >
                {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
              </Badge>
            )}
            {selectedVersion.status === "verified" && (
              <span data-testid="version-status-badge" className="sr-only">
                {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
              </span>
            )}
          </>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {publish?.update_available && (
            <span className="pill" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
              有可更新的已验证版本
            </span>
          )}
          {publish?.published_version_id ? (
            <>
              <span data-testid="published-state" className="pill pill-ok">
                已发布
              </span>
              {publish.published_url && (
                <a
                  href={publish.published_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-testid="published-link"
                  className="inline-flex max-w-[150px] items-center gap-1 truncate font-mono text-[10px] text-primary underline-offset-2 hover:underline"
                  title={publish.published_url}
                >
                  <span className="truncate">{publish.slug ?? publish.published_url}</span>
                  <ExternalLinkIcon className="size-2.5 shrink-0" aria-hidden="true" />
                </a>
              )}
            </>
          ) : (
            <span data-testid="published-state" className="pill">
              未发布
            </span>
          )}
          {previewUrl && (
            <Button
              size="xs"
              variant="outline"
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
          )}
          <Button
            size="xs"
            variant={publishOpen ? "secondary" : "default"}
            data-testid="publish-toggle"
            aria-expanded={publishOpen}
            className={publishOpen ? "ring-1 ring-primary/35" : undefined}
            onClick={() => {
              setPublishOpen((value) => !value);
              setPublishError(null);
            }}
          >
            {publishOpen ? "收起发布" : publish?.published_version_id ? "更新发布" : "发布"}
            {publishOpen ? (
              <ChevronUpIcon className="size-3" aria-hidden="true" />
            ) : (
              <ChevronDownIcon className="size-3" aria-hidden="true" />
            )}
          </Button>
        </div>
      </div>

      {publishOpen && (
        <section
          data-testid="publish-panel"
          className="mx-[14px] mb-2 flex min-w-0 max-w-full flex-col gap-2 rounded-[14px] border border-[#EDE4DA] bg-card px-3 py-2.5"
        >
          {publishQuery.error ? (
            <ErrorState
              title="发布状态加载失败"
              message={describeError(publishQuery.error)}
              onRetry={() => void publishQuery.refetch()}
            />
          ) : (
            <>
              {publish?.published_version_id && publish.published_url && (
                <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                  <a
                    href={publish.published_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex min-w-0 max-w-full items-center gap-1 break-all font-medium text-primary underline-offset-2 hover:underline"
                  >
                    {publish.published_url}
                    <ExternalLinkIcon className="size-3 shrink-0" aria-hidden="true" />
                  </a>
                  <span>
                    线上版本：{publishedVersion ? `V${publishedVersion.number}` : "—"}
                  </span>
                  {publish.published_at && <span>{formatDateTime(publish.published_at)}</span>}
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
                </div>
              )}
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                <span className="text-[11px] text-muted-foreground">
                  {publish?.published_version_id ? "更新线上版本" : "发布到线上"}
                  {targetVersionNumber ? ` · V${targetVersionNumber}` : ""}
                </span>
                <div className="ml-auto flex min-w-0 flex-wrap items-center gap-1.5">
                  <Button
                    size="sm"
                    loading={publishMutation.isPending}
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
              </div>
              <details
                data-testid="publish-settings"
                className="min-w-0 rounded-lg border border-border bg-background/60 px-2.5 py-1.5"
              >
                <summary className="cursor-pointer select-none text-[11px] font-medium text-body hover:text-foreground">
                  发布设置
                </summary>
                <div className="flex min-w-0 flex-wrap items-end gap-2 pt-2">
                  <label className="block min-w-0 max-w-full text-[11px] text-muted-foreground">
                    <span className="mb-0.5 block">版本</span>
                    <Select
                      data-testid="publish-version-select"
                      aria-label="发布版本"
                      className="h-7 w-auto min-w-[110px] max-w-[190px] text-xs"
                      value={targetVersion?.id ?? ""}
                      onChange={(value) => {
                        setPublishTargetId(value);
                        setPublishError(null);
                      }}
                      disabled={verifiedVersions.length === 0 || publishMutation.isPending}
                    >
                      {verifiedVersions.length === 0 && <option value="">没有已验证版本</option>}
                      {verifiedVersions.map((version) => {
                        const fullLabel = `V${version.number}${
                          version.summary ? ` · ${version.summary}` : ""
                        }`;
                        const shortSummary = truncateSummary(version.summary);
                        return (
                          <option key={version.id} value={version.id} title={fullLabel}>
                            V{version.number}
                            {shortSummary ? ` · ${shortSummary}` : ""}
                          </option>
                        );
                      })}
                    </Select>
                  </label>
                  <label className="block min-w-0 max-w-full text-[11px] text-muted-foreground">
                    <span className="mb-0.5 block">入口</span>
                    <Select
                      data-testid="entry-route-select"
                      aria-label="入口路由"
                      className="h-7 w-auto min-w-[90px] max-w-[150px] text-xs"
                      value={effectiveEntryRoute}
                      onChange={setEntryRoute}
                      disabled={publishMutation.isPending}
                    >
                      {pageOptions.map((path) => (
                        <option key={path} value={path} title={path}>
                          {path}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="block min-w-[110px] flex-1 text-[11px] text-muted-foreground">
                    <span className="mb-0.5 block">slug</span>
                    <Input
                      data-testid="slug-input"
                      aria-label="发布 slug"
                      value={slugValue}
                      readOnly={Boolean(publishedAt)}
                      disabled={publishMutation.isPending}
                      onChange={(event) => setSlugInput(event.target.value)}
                      placeholder="my-app"
                      className="h-7 font-mono text-xs"
                    />
                  </label>
                </div>
              </details>
              {confirmingUnpublish && (
                <div
                  role="alertdialog"
                  aria-label="确认下线"
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-2 text-xs"
                >
                  <span className="text-body">
                    确认下线当前发布？线上链接会立即失效，应用数据与版本保留。
                  </span>
                  <Button
                    size="xs"
                    variant="destructive"
                    loading={unpublishMutation.isPending}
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
              )}
              {publishNotice && (
                <p role="status" className="ux-toast rounded-lg bg-success-soft px-2.5 py-1.5 text-xs break-all text-success">
                  {publishNotice}
                </p>
              )}
              {publishError && (
                <p
                  role="alert"
                  data-testid="publish-error"
                  className="rounded-lg bg-destructive/8 px-2.5 py-1.5 text-xs break-words text-destructive"
                >
                  {publishError}
                </p>
              )}
              {verifiedVersions.length === 0 && (
                <p
                  data-testid="publish-disabled-reason"
                  className="text-[11px] text-muted-foreground"
                >
                  发布不可用：项目还没有已验证版本。
                </p>
              )}
            </>
          )}
        </section>
      )}

      {/* Preview toolbar: device / page / size (pv-toolbar) */}
      <div className="flex flex-wrap items-center gap-2 px-[14px] pb-2.5 pt-2">
        <div
          role="group"
          aria-label="预览设备"
          className="inline-flex rounded-full bg-secondary p-0.5"
        >
          <button
            type="button"
            aria-pressed={device === "desktop"}
            data-testid="preview-device-desktop"
            onClick={() => setDevice("desktop")}
            className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-semibold transition-colors ${
              device === "desktop"
                ? "bg-card text-foreground shadow-sm"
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
            className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-semibold transition-colors ${
              device === "mobile"
                ? "bg-card text-foreground shadow-sm"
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
            <Select
              data-testid="preview-page-select"
              aria-label="选择预览页面"
              className="h-6 w-auto text-[11px]"
              value={effectivePreviewPage}
              onChange={setSelectedPage}
            >
              {previewPages.map((path) => (
                <option key={path} value={path}>
                  {path}
                </option>
              ))}
            </Select>
          </label>
        )}
      </div>

      {/* Single rounded preview window: chrome bar + edge-to-edge iframe */}
      <section
        className="mx-[14px] mb-[14px] flex min-h-[260px] flex-1 flex-col overflow-hidden rounded-[16px] border border-[#EDE4DA] bg-white shadow-[0_10px_28px_rgba(104,62,38,0.06)]"
        data-testid="preview-stage"
      >
        <div className="flex h-[34px] shrink-0 items-center gap-2.5 border-b border-[#EDE4DA] bg-[#F8F3ED] px-3">
          <span className="flex shrink-0 gap-[5px]" aria-hidden="true">
            <span className="size-2 rounded-full bg-[rgba(42,35,32,0.18)]" />
            <span className="size-2 rounded-full bg-[rgba(42,35,32,0.18)]" />
            <span className="size-2 rounded-full bg-[rgba(42,35,32,0.18)]" />
          </span>
          <span
            className="min-w-0 flex-1 truncate font-mono text-[10px] text-muted-foreground"
            title={previewFrameUrl ?? previewUrl ?? undefined}
          >
            {hostLabel ? `${hostLabel} / ${pageLabel}` : "暂无预览"}
          </span>
          {previewUrl && selectedVersion?.status === "verified" ? (
            frameError ? (
              <span
                data-testid="preview-frame-status"
                className="shrink-0 font-mono text-[9.5px] tracking-[0.08em] text-destructive"
              >
                加载失败
              </span>
            ) : frameLoaded ? (
              <span
                data-testid="preview-frame-status"
                className="inline-flex shrink-0 items-center gap-1 font-mono text-[9.5px] tracking-[0.08em] text-success"
              >
                <i className="size-[5px] rounded-full bg-success" aria-hidden="true" />
                LIVE
              </span>
            ) : (
              <span
                data-testid="preview-frame-status"
                className="shrink-0 font-mono text-[9.5px] tracking-[0.08em] text-muted-foreground"
              >
                加载中
              </span>
            )
          ) : (
            <span className="shrink-0 font-mono text-[9.5px] tracking-[0.08em] text-muted-foreground">
              预览
            </span>
          )}
          {previewUrl && (
            <div className="flex shrink-0 items-center gap-0.5">
              <Button
                size="icon-xs"
                variant="ghost"
                aria-label="新标签打开"
                title="在新标签页打开"
                data-testid="open-preview-new-tab"
                asChild
              >
                <a
                  href={previewFrameUrl ?? previewUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLinkIcon className="size-3.5" aria-hidden="true" />
                </a>
              </Button>
              <Button
                size="icon-xs"
                variant="ghost"
                aria-label="刷新预览"
                title="刷新预览"
                data-testid="refresh-preview"
                disabled={createPreviewLink.isPending}
                onClick={() => void refreshPreview()}
              >
                <RefreshCwIcon className="size-3.5" aria-hidden="true" />
              </Button>
            </div>
          )}
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">
          {!selectedVersion ? (
            <EmptyState
              className="h-full min-h-[200px]"
              icon={<EyeIcon className="size-4" />}
              title="暂无可预览版本"
              description="在聊天中发送需求，生成并通过 Pip 验收后即可在此预览应用。"
            />
          ) : selectedVersion.status !== "verified" ? (
            <div
              data-testid="preview-not-verified"
              className="flex h-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-background p-6 text-center"
            >
              <p className="text-sm font-medium">该版本尚未通过验证</p>
              <p className="max-w-xs text-xs text-muted-foreground">
                V{selectedVersion.number} 当前为「
                {VERSION_STATUS_LABELS[selectedVersion.status] ?? selectedVersion.status}
                」，仅已验证版本可预览或发布。
              </p>
            </div>
          ) : autoLinkFailure ? (
            <div
              data-testid="preview-link-error"
              role="alert"
              className="flex h-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-destructive/40 bg-background p-6 text-center"
            >
              <p className="text-sm font-medium">预览准备失败</p>
              <p className="max-w-xs text-xs text-muted-foreground">{autoLinkFailure.message}</p>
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
              className="flex h-full min-h-[220px] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-background p-6 text-center"
            >
              <span
                className="size-4 animate-spin rounded-full border-2 border-border border-t-primary"
                aria-hidden="true"
              />
              <p className="text-sm font-medium">正在准备应用预览…</p>
            </div>
          ) : (
            <div data-testid="preview-frame-wrap" className="h-full min-h-0 overflow-hidden">
              <DevicePreview
                url={previewFrameUrl ?? previewUrl}
                device={device}
                frameKey={frameKey}
                sandbox={sandbox}
                loaded={frameLoaded}
                error={frameError}
                onLoad={() =>
                  setFrameState((previous) =>
                    previous.key === frameIdentity && previous.error
                      ? previous
                      : { key: frameIdentity, loaded: true, error: null },
                  )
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
        </div>
        {previewError && (
          <p
            role="alert"
            className="mx-2 mb-2 rounded-[10px] bg-destructive/8 px-2.5 py-1.5 text-xs text-destructive"
          >
            {previewError}
          </p>
        )}
      </section>
    </div>
  );
}
