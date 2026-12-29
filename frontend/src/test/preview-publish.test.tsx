import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import PreviewTab, { type PreviewTabProps } from "@/components/workspace/PreviewTab";
import { createQueryClient } from "@/lib/query-client";
import { previewSandboxFor, truncateSummary } from "@/lib/preview";
import type { PublishState, VersionSummary } from "@/lib/types";
import {
  PROJECT,
  PROJECT_ID,
  PUBLISHED_STATE,
  PUBLISH_STATE,
  VERSION,
} from "./fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse } from "./mock-api";
import { chooseSelectOption } from "./select-helpers";

/** PreviewTab gates its body on versions + publish queries; CI can be slower than the 1s default. */
const QUERY_TIMEOUT = { timeout: 5_000 } as const;

const V2: VersionSummary = {
  ...VERSION,
  id: "v_2",
  number: 2,
  summary: "新增菜单区块",
  preview_url: null,
  preview_enabled: false,
};

const V3: VersionSummary = {
  ...VERSION,
  id: "v_3",
  number: 3,
  status: "draft",
  summary: "草稿版本",
  preview_url: null,
};

interface PreviewMockState {
  project?: typeof PROJECT;
  versions: VersionSummary[];
  publish: PublishState;
  publishError?: () => Response | undefined;
  unpublishError?: () => Response | undefined;
  previewLinkError?: (versionId: string) => Response | undefined;
  holdPreviewLink?: Promise<void>;
}

function parsePublishBody(value: unknown): { version_id?: string; entry_route?: string; slug?: string } {
  if (!value || typeof value !== "object") return {};
  const result: { version_id?: string; entry_route?: string; slug?: string } = {};
  if ("version_id" in value && typeof value.version_id === "string") result.version_id = value.version_id;
  if ("entry_route" in value && typeof value.entry_route === "string") result.entry_route = value.entry_route;
  if ("slug" in value && typeof value.slug === "string") result.slug = value.slug;
  return result;
}

function installPreviewApi(state: PreviewMockState) {
  return installFetch((request) => {
    const { method, path } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse(state.project ?? PROJECT);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: state.versions, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/publish`) {
      return jsonResponse(state.publish);
    }
    if (method === "POST" && /^\/api\/projects\/[^/]+\/versions\/[^/]+\/preview-link$/.test(path)) {
      const versionId = decodeURIComponent(path.split("/")[5] ?? "");
      const respond = () => {
        const linkError = state.previewLinkError?.(versionId);
        if (linkError) return linkError;
        const target = state.versions.find((version) => version.id === versionId);
        const body = request.body as { rotate?: boolean } | null;
        const rotate = Boolean(body && typeof body === "object" && body.rotate === true);
        const keepExisting = Boolean(
          !rotate && target?.preview_url && target.preview_slug && target.preview_enabled !== false,
        );
        const previewSlug = keepExisting
          ? (target?.preview_slug as string)
          : `${versionId}abcdef`;
        const previewUrl = keepExisting
          ? (target?.preview_url as string)
          : `https://pv-${versionId}abcdef.alfred-develop.online`;
        if (target && !keepExisting) {
          state.versions = state.versions.map((version) =>
            version.id === versionId
              ? {
                  ...version,
                  preview_url: previewUrl,
                  preview_enabled: true,
                  preview_slug: previewSlug,
                }
              : version,
          );
        }
        return jsonResponse({
          version_id: versionId,
          preview_slug: previewSlug,
          preview_url: previewUrl,
          preview_enabled: true,
        });
      };
      return state.holdPreviewLink ? state.holdPreviewLink.then(respond) : respond();
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/publish`) {
      const error = state.publishError?.();
      if (error) return error;
      const body = parsePublishBody(request.body);
      const versionId = body.version_id ?? state.versions[0]?.id ?? "v_1";
      state.publish = {
        ...state.publish,
        slug: body.slug ?? state.publish.slug ?? "shanye-coffee",
        published_version_id: versionId,
        published_url: `https://${body.slug ?? state.publish.slug ?? "shanye-coffee"}.alfred-develop.online`,
        published_entry_route: body.entry_route ?? "/",
        published_at: "2026-12-28T04:30:00Z",
        update_available: false,
      };
      return jsonResponse(state.publish);
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/unpublish`) {
      const error = state.unpublishError?.();
      if (error) return error;
      state.publish = {
        ...state.publish,
        published_version_id: null,
        published_url: null,
        published_entry_route: null,
      };
      return jsonResponse(state.publish);
    }
    return undefined;
  });
}

function renderPreview(props: Partial<PreviewTabProps> = {}, state?: PreviewMockState) {
  const mockState: PreviewMockState = state ?? {
    versions: [VERSION, V2, V3],
    publish: PUBLISH_STATE,
  };
  const fetchMock = installPreviewApi(mockState);
  const queryClient = createQueryClient();
  const onSelectVersion = props.onSelectVersion ?? vi.fn();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <PreviewTab projectId={PROJECT_ID} conversationId="c_1" {...props} onSelectVersion={onSelectVersion} />
    </QueryClientProvider>,
  );
  return { queryClient, fetchMock, onSelectVersion, state: mockState, ...view };
}

function openPublishPanel() {
  if (!screen.queryByTestId("publish-panel")) {
    fireEvent.click(screen.getByTestId("publish-toggle"));
  }
  const details = screen.queryByTestId("publish-settings");
  if (details && !(details as HTMLDetailsElement).open) {
    fireEvent.click(within(details).getByText("发布设置"));
  }
  return screen.getByTestId("publish-panel");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PreviewTab", () => {
  it("selects versions, renders a sandboxed iframe, supports refresh/new-tab/copy and preview-link generation", async () => {
    const { fetchMock, onSelectVersion } = renderPreview();
    await waitFor(
      () => {
        const urls = fetchCalls(fetchMock).map(([url]) => url);
        expect(urls.some((url) => url.startsWith(`/api/projects/${PROJECT_ID}/versions`))).toBe(true);
        expect(urls).toContain(`/api/projects/${PROJECT_ID}/publish`);
      },
      QUERY_TIMEOUT,
    );
    expect(
      await screen.findByTestId("preview-tab", undefined, QUERY_TIMEOUT),
    ).toBeInTheDocument();

    const selector = await screen.findByTestId("version-selector", undefined, QUERY_TIMEOUT);
    await waitFor(() => expect(selector).toHaveAttribute("data-value", "v_1"));
    fireEvent.click(selector);
    expect(screen.getAllByRole("option")).toHaveLength(3);
    fireEvent.keyDown(selector, { key: "Escape" });
    expect(screen.getByTestId("selected-eval-score")).toHaveTextContent("自检 5/5");

    const iframe = screen.getByTestId("preview-iframe");
    expect(iframe).toHaveAttribute("src", VERSION.preview_url);
    expect(iframe).toHaveAttribute("title", "应用预览");
    const sandbox = iframe.getAttribute("sandbox") ?? "";
    expect(sandbox).toContain("allow-scripts");
    expect(sandbox).toContain("allow-forms");
    expect(sandbox).toContain("allow-same-origin");
    expect(sandbox).not.toContain("allow-top-navigation");
    expect(sandbox).not.toContain("allow-popups");

    const newTab = screen.getByTestId("open-preview-new-tab");
    expect(newTab).toHaveAttribute("href", VERSION.preview_url);
    expect(newTab).toHaveAttribute("target", "_blank");
    expect(newTab).toHaveAttribute("rel", "noopener noreferrer");

    fireEvent.click(screen.getByTestId("refresh-preview"));
    await waitFor(() =>
      expect(fetchCalls(fetchMock).some(([url]) => url.endsWith("/v_1/preview-link"))).toBe(true),
    );
    const linkCall = fetchCalls(fetchMock).find(([url]) => url.endsWith("/v_1/preview-link"))!;
    expect(JSON.parse(linkCall[1].body as string)).toEqual({ rotate: false });

    fireEvent.click(screen.getByTestId("copy-preview-link"));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(VERSION.preview_url));
    expect(await screen.findByText("已复制")).toBeInTheDocument();

    // Draft version: not previewable.
    chooseSelectOption(selector, /^V3/);
    expect(await screen.findByTestId("preview-not-verified")).toHaveTextContent("该版本尚未通过验证");
    expect(screen.queryByTestId("preview-iframe")).not.toBeInTheDocument();
    expect(onSelectVersion).toHaveBeenCalledWith("v_3");

    // Verified version without preview_url: switching to it auto-creates the
    // preview link and renders the iframe inline without any manual step.
    chooseSelectOption(selector, /^V2/);
    const generated = await screen.findByTestId("preview-iframe");
    expect(generated).toHaveAttribute("src", "https://pv-v_2abcdef.alfred-develop.online");
    const v2Links = fetchCalls(fetchMock).filter(([url]) => url.endsWith("/v_2/preview-link"));
    expect(v2Links).toHaveLength(1);
    expect(JSON.parse(v2Links[0]![1].body as string)).toEqual({ rotate: false });
    expect(screen.queryByTestId("preview-placeholder")).not.toBeInTheDocument();
    expect(screen.queryByTestId("generate-preview-link")).not.toBeInTheDocument();
  });

  it("shows loading while the automatic preview link is pending, then renders the iframe", async () => {
    const { promise: holdPreviewLink, resolve: releasePreviewLink } =
      Promise.withResolvers<void>();
    renderPreview(
      {},
      {
        project: { ...PROJECT, head_version_id: "v_2" },
        versions: [VERSION, V2, V3],
        publish: PUBLISH_STATE,
        holdPreviewLink,
      },
    );
    expect(await screen.findByTestId("preview-link-loading")).toHaveTextContent(
      "正在准备应用预览",
    );
    expect(screen.queryByTestId("preview-iframe")).not.toBeInTheDocument();
    releasePreviewLink();
    expect(await screen.findByTestId("preview-iframe")).toHaveAttribute(
      "src",
      "https://pv-v_2abcdef.alfred-develop.online",
    );
  });

  it("shows the automatic preview-link error and retries on demand", async () => {
    let attempts = 0;
    const { fetchMock } = renderPreview(
      {},
      {
        project: { ...PROJECT, head_version_id: "v_2" },
        versions: [VERSION, V2, V3],
        publish: PUBLISH_STATE,
        previewLinkError: (versionId) => {
          if (versionId === "v_2" && attempts === 0) {
            attempts += 1;
            return apiError(500, "internal_error", "preview link failed", "req_pl");
          }
          return undefined;
        },
      },
    );
    await screen.findByTestId("preview-tab");
    const errorPanel = await screen.findByTestId("preview-link-error");
    expect(errorPanel).toHaveTextContent("preview link failed");
    expect(screen.queryByTestId("preview-iframe")).not.toBeInTheDocument();
    expect(
      fetchCalls(fetchMock).filter(([url]) => url.endsWith("/v_2/preview-link")),
    ).toHaveLength(1);

    fireEvent.click(screen.getByTestId("retry-preview-link"));
    expect(await screen.findByTestId("preview-iframe")).toHaveAttribute(
      "src",
      "https://pv-v_2abcdef.alfred-develop.online",
    );
    expect(
      fetchCalls(fetchMock).filter(([url]) => url.endsWith("/v_2/preview-link")),
    ).toHaveLength(2);
  });

  it("does not request a preview link when the verified version already has a preview URL", async () => {
    const { fetchMock } = renderPreview();
    await screen.findByTestId("preview-tab");
    expect(await screen.findByTestId("preview-iframe")).toHaveAttribute(
      "src",
      VERSION.preview_url,
    );
    expect(
      fetchCalls(fetchMock).some(([url]) => url.endsWith("/preview-link")),
    ).toBe(false);
  });

  it("keeps the unverified notice for draft versions and never auto-creates a preview link", async () => {
    const { fetchMock } = renderPreview(
      {},
      {
        project: { ...PROJECT, head_version_id: "v_3" },
        versions: [VERSION, V2, V3],
        publish: PUBLISH_STATE,
      },
    );
    await screen.findByTestId("preview-tab");
    expect(await screen.findByTestId("preview-not-verified")).toHaveTextContent(
      "该版本尚未通过验证",
    );
    expect(screen.queryByTestId("preview-iframe")).not.toBeInTheDocument();
    expect(screen.queryByTestId("preview-link-loading")).not.toBeInTheDocument();
    expect(screen.queryByTestId("preview-link-error")).not.toBeInTheDocument();
    expect(screen.queryByTestId("preview-auto-note")).not.toBeInTheDocument();
    expect(
      fetchCalls(fetchMock).some(([url]) => url.endsWith("/preview-link")),
    ).toBe(false);
  });

  it("never grants allow-same-origin to same-origin fallback preview URLs", () => {
    expect(previewSandboxFor("/s/shanye", "https://super-atoms.alfred-develop.online")).toBe(
      "allow-scripts allow-forms",
    );
    expect(
      previewSandboxFor("https://pv-abc.alfred-develop.online", "https://super-atoms.alfred-develop.online"),
    ).toBe("allow-scripts allow-forms allow-same-origin");
    expect(previewSandboxFor("/s/shanye")).toBe("allow-scripts allow-forms");
  });

  it("publishes with version/entry_route/slug, shows the public link and supports copy", async () => {
    const { fetchMock } = renderPreview();
    await screen.findByTestId("preview-tab");
    await waitFor(() => expect(screen.getByTestId("published-state")).toHaveTextContent("未发布"));

    openPublishPanel();
    const slugInput = screen.getByTestId("slug-input");
    fireEvent.change(slugInput, { target: { value: "shanye-coffee" } });
    const entry = screen.getByTestId("entry-route-select");
    expect(entry).toHaveAttribute("data-value", "/");

    fireEvent.click(screen.getByTestId("publish-submit"));
    const link = await screen.findByTestId("published-link");
    expect(link).toHaveAttribute("href", PUBLISHED_STATE.published_url);
    expect(screen.getByTestId("published-state")).toHaveTextContent("已发布");
    expect(screen.getByText(/发布成功/)).toBeInTheDocument();
    expect(screen.getByText(/线上版本：V1/)).toBeInTheDocument();
    expect(slugInput).toHaveAttribute("readonly");

    const call = fetchCalls(fetchMock).find(
      ([url, init]) => url === `/api/projects/${PROJECT_ID}/publish` && init.method === "POST",
    )!;
    expect(JSON.parse(call[1].body as string)).toEqual({
      version_id: "v_1",
      entry_route: "/",
      slug: "shanye-coffee",
    });

    fireEvent.click(screen.getByTestId("copy-published-link"));
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(PUBLISHED_STATE.published_url),
    );
  });

  it("updates an already published app with a newer verified version without sending locked slug", async () => {
    const state: PreviewMockState = {
      project: { ...PROJECT, head_version_id: "v_2", slug: "shanye-coffee", published_version_id: "v_1" },
      versions: [VERSION, { ...V2, preview_url: "https://pv-v_2.alfred-develop.online", preview_enabled: true }, V3],
      publish: UPDATE_AVAILABLE_STATE,
    };
    const { fetchMock } = renderPreview({ selectedVersionId: "v_2" }, state);
    await screen.findByTestId("preview-tab");
    await screen.findByTestId("published-link");
    expect(screen.getByText("有可更新的已验证版本")).toBeInTheDocument();

    openPublishPanel();
    const submit = screen.getByTestId("publish-submit");
    await waitFor(() => expect(submit).toHaveTextContent("更新线上"));
    fireEvent.click(submit);

    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).some(
          ([url, init]) => url.endsWith("/publish") && init.method === "POST",
        ),
      ).toBe(true),
    );
    const call = fetchCalls(fetchMock).find(
      ([url, init]) => url.endsWith("/publish") && init.method === "POST",
    )!;
    expect(JSON.parse(call[1].body as string)).toEqual({
      version_id: "v_2",
      entry_route: "/",
    });
    await waitFor(() => expect(screen.queryByText("有可更新的已验证版本")).not.toBeInTheDocument());
  });

  it("asks for confirmation before unpublishing and restores state on error", async () => {
    const { fetchMock } = renderPreview(
      {},
      { versions: [VERSION], publish: PUBLISHED_STATE },
    );
    await screen.findByTestId("preview-tab");
    openPublishPanel();
    const unpublish = await screen.findByTestId("unpublish-button");
    fireEvent.click(unpublish);
    expect(screen.getByRole("alertdialog", { name: "确认下线" })).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("cancel-unpublish"));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(fetchCalls(fetchMock).some(([url]) => url.endsWith("/unpublish"))).toBe(false);

    fireEvent.click(screen.getByTestId("unpublish-button"));
    fireEvent.click(screen.getByTestId("confirm-unpublish"));
    await waitFor(() => expect(screen.getByTestId("published-state")).toHaveTextContent("未发布"));
    expect(screen.queryByTestId("published-link")).not.toBeInTheDocument();
    expect(screen.getByText(/已下线/)).toBeInTheDocument();
    expect(screen.getByTestId("slug-input")).toHaveValue("shanye-coffee");
    expect(screen.getByTestId("slug-input")).toHaveAttribute("readonly");
  });

  it("keeps the published state when unpublish fails (no optimistic rollback drift)", async () => {
    renderPreview(
      {},
      {
        versions: [VERSION],
        publish: PUBLISHED_STATE,
        unpublishError: () => apiError(500, "internal_error", "unpublish failed", "req_unpub"),
      },
    );
    await screen.findByTestId("preview-tab");
    openPublishPanel();
    fireEvent.click(await screen.findByTestId("unpublish-button"));
    fireEvent.click(screen.getByTestId("confirm-unpublish"));
    expect(await screen.findByTestId("publish-error")).toHaveTextContent("unpublish failed");
    expect(screen.getByTestId("published-state")).toHaveTextContent("已发布");
    expect(screen.getByTestId("published-link")).toHaveAttribute("href", PUBLISHED_STATE.published_url);
  });

  it.each([
    [409, "version_not_verified", "该版本尚未通过验证，不能预览或发布。"],
    [409, "slug_locked", "首次发布后 slug 已锁定，不能再修改。"],
    [409, "slug_taken", "该 slug 已被占用，请换一个。"],
    [422, "invalid_slug", "slug 格式不合法：需为 3–24 位小写字母、数字或连字符，且首尾不能是连字符。"],
    [422, "slug_reserved", "该 slug 是保留词，请换一个。"],
    [409, "entry_route_not_found", "入口路由不在该版本的页面列表中。"],
  ])("surfaces publish error %s %s from the envelope and keeps the form usable", async (status, code, expected) => {
    renderPreview(
      {},
      {
        versions: [VERSION],
        publish: PUBLISH_STATE,
        publishError: () => apiError(status, code, `server says ${code}`, "req_pub"),
      },
    );
    await screen.findByTestId("preview-tab");
    openPublishPanel();
    const submit = screen.getByTestId("publish-submit");
    await waitFor(() => expect(submit).toBeEnabled());
    fireEvent.click(submit);

    const error = await screen.findByTestId("publish-error");
    expect(error).toHaveTextContent(expected);
    expect(screen.getByTestId("published-state")).toHaveTextContent("未发布");
    expect(submit).toBeEnabled();
  });
});

describe("PreviewTab publish panel states", () => {
  it("labels the publish toggle as collapsed/expanded with matching icons and active styling", async () => {
    renderPreview();
    await screen.findByTestId("preview-tab");

    const toggle = await screen.findByTestId("publish-toggle");
    expect(toggle).toHaveTextContent("发布");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("data-variant", "default");
    expect(toggle.querySelector(".lucide-chevron-down")).not.toBeNull();
    expect(toggle.querySelector(".lucide-chevron-up")).toBeNull();

    fireEvent.click(toggle);
    expect(await screen.findByTestId("publish-panel")).toBeInTheDocument();
    expect(toggle).toHaveTextContent("收起发布");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveAttribute("data-variant", "secondary");
    expect(toggle).toHaveClass("ring-1");
    expect(toggle.querySelector(".lucide-chevron-up")).not.toBeNull();
    expect(toggle.querySelector(".lucide-chevron-down")).toBeNull();

    fireEvent.click(toggle);
    expect(screen.queryByTestId("publish-panel")).not.toBeInTheDocument();
    expect(toggle).toHaveTextContent("发布");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle.querySelector(".lucide-chevron-down")).not.toBeNull();
  });

  it("keeps 更新发布 as the collapsed label when a version is already published", async () => {
    renderPreview({}, { versions: [VERSION], publish: PUBLISHED_STATE });
    await screen.findByTestId("preview-tab");

    const toggle = await screen.findByTestId("publish-toggle");
    expect(toggle).toHaveTextContent("更新发布");
    expect(toggle.querySelector(".lucide-chevron-down")).not.toBeNull();
    fireEvent.click(toggle);
    expect(await screen.findByTestId("publish-panel")).toBeInTheDocument();
    expect(toggle).toHaveTextContent("收起发布");
    expect(toggle.querySelector(".lucide-chevron-up")).not.toBeNull();
  });

  it("truncates long version summaries in publish settings and keeps the full text as title", async () => {
    const longSummary = "长摘要".repeat(12);
    const truncatedSummary = `${"长摘要".repeat(6)}…`;
    const longVersion: VersionSummary = {
      ...VERSION,
      id: "v_5",
      number: 5,
      preview_url: null,
      preview_enabled: false,
      summary: longSummary,
    };
    renderPreview({}, { versions: [VERSION, longVersion], publish: PUBLISH_STATE });
    await screen.findByTestId("preview-tab");
    openPublishPanel();

    const select = screen.getByTestId("publish-version-select");
    expect(select).toHaveClass("max-w-[190px]");
    fireEvent.click(select);
    const option = screen.getByRole("option", { name: `V5 · ${truncatedSummary}` });
    expect(option).toHaveAttribute("title", `V5 · ${longSummary}`);
    fireEvent.click(option);

    expect(select).toHaveTextContent(`V5 · ${truncatedSummary}`);
    expect(select).toHaveAttribute("title", `V5 · ${longSummary}`);
  });

  it("truncates summaries at the 18-character boundary and collapses whitespace", () => {
    expect(truncateSummary(null)).toBe("");
    expect(truncateSummary("   ")).toBe("");
    expect(truncateSummary("a".repeat(18))).toBe("a".repeat(18));
    expect(truncateSummary("a".repeat(19))).toBe(`${"a".repeat(18)}…`);
    expect(truncateSummary("  两段   摘要  ")).toBe("两段 摘要");
  });
});

const UPDATE_AVAILABLE_STATE: PublishState = {
  ...PUBLISHED_STATE,
  head_version_id: "v_2",
  latest_verified_version_id: "v_2",
  update_available: true,
};
