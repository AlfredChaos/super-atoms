import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import PreviewTab, { type PreviewTabProps } from "@/components/workspace/PreviewTab";
import { createQueryClient } from "@/lib/query-client";
import type { PublishState, VersionSummary } from "@/lib/types";
import { PROJECT, PROJECT_ID, PUBLISHED_STATE, PUBLISH_STATE, VERSION } from "./fixtures";
import { fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";

const MULTI_PAGE_VERSION: VersionSummary = {
  ...VERSION,
  pages: [
    { path: "/", title: "首页" },
    { path: "/menu", title: "菜单" },
  ],
};

const DRAFT_ONLY: VersionSummary = {
  ...VERSION,
  id: "v_draft",
  number: 4,
  status: "draft",
  preview_url: null,
  preview_enabled: false,
  parent_version_id: "v_3",
};

const UNPUBLISHED_NOTHING_VERIFIED: PublishState = {
  ...PUBLISH_STATE,
  slug: null,
  latest_verified_version_id: null,
  update_available: false,
};

interface PreviewApiOptions {
  versions?: VersionSummary[];
  publish?: PublishState;
  holdPublish?: Promise<PublishState>;
}

function installPreviewApi(options: PreviewApiOptions = {}) {
  const versions = options.versions ?? [MULTI_PAGE_VERSION];
  const publish = options.publish ?? PUBLISH_STATE;
  return installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse({ ...PROJECT, head_version_id: versions[0]?.id ?? null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: versions, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/publish`) {
      return jsonResponse(options.publish ?? publish);
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/publish`) {
      if (options.holdPublish) return options.holdPublish.then((state) => jsonResponse(state));
      return jsonResponse(publish);
    }
    if (method === "POST" && path.endsWith("/preview-link")) {
      return jsonResponse({
        version_id: MULTI_PAGE_VERSION.id,
        preview_slug: "abc123",
        preview_url: VERSION.preview_url,
        preview_enabled: true,
      });
    }
    return undefined;
  });
}

function renderPreview(options: PreviewApiOptions = {}, props: Partial<PreviewTabProps> = {}) {
  const fetchMock = installPreviewApi(options);
  const queryClient = createQueryClient();
  const view = render(
    <QueryClientProvider client={queryClient}>
      <PreviewTab projectId={PROJECT_ID} conversationId="c_1" {...props} />
    </QueryClientProvider>,
  );
  return { fetchMock, queryClient, ...view };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PreviewTab device frame + page selection", () => {
  it("switches between 1440×900 desktop and 390×844 mobile inside one preview window", async () => {
    renderPreview();
    await screen.findByTestId("preview-tab");

    const desktopIframe = await screen.findByTestId("preview-iframe");
    expect(desktopIframe).toHaveAttribute("data-device", "desktop");
    expect(desktopIframe).toHaveAttribute("data-preview-width", "1440");
    expect(desktopIframe).toHaveAttribute("data-preview-height", "900");
    expect(screen.getByTestId("preview-device-size")).toHaveTextContent("1440 × 900");
    expect(screen.queryByTestId("preview-phone-frame")).not.toBeInTheDocument();
    expect(screen.getByTestId("preview-device-desktop")).toHaveAttribute("aria-pressed", "true");

    // Single rounded window: no nested device shell/border, iframe fills the body.
    const stage = screen.getByTestId("preview-stage");
    expect(stage).toHaveClass("rounded-[16px]");
    const deviceFrame = screen.getByTestId("preview-device-frame");
    expect(deviceFrame.className).not.toContain("rounded");
    expect(deviceFrame.className).not.toContain("border");

    fireEvent.click(screen.getByTestId("preview-device-mobile"));
    await waitFor(() =>
      expect(screen.getByTestId("preview-iframe")).toHaveAttribute("data-device", "mobile"),
    );
    expect(screen.queryByTestId("preview-phone-frame")).not.toBeInTheDocument();
    const mobileIframe = screen.getByTestId("preview-iframe");
    expect(mobileIframe).toHaveAttribute("data-preview-width", "390");
    expect(mobileIframe).toHaveAttribute("data-preview-height", "844");
    expect(mobileIframe).toHaveAttribute("src", VERSION.preview_url);
    expect(screen.getByTestId("preview-device-size")).toHaveTextContent("390 × 844");
    expect(screen.getByTestId("preview-device-mobile")).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByTestId("preview-device-desktop"));
    await waitFor(() =>
      expect(screen.getByTestId("preview-iframe")).toHaveAttribute("data-device", "desktop"),
    );
  });

  it("shows LIVE only after the iframe loads and surfaces load failures with retry", async () => {
    renderPreview();
    const iframe = await screen.findByTestId("preview-iframe");
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("加载中");
    expect(screen.getByTestId("preview-loading")).toBeInTheDocument();

    fireEvent.load(iframe);
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("LIVE");
    expect(screen.queryByTestId("preview-loading")).not.toBeInTheDocument();

    fireEvent.error(iframe);
    expect(await screen.findByTestId("preview-frame-error")).toBeInTheDocument();
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("加载失败");
    expect(screen.getByTestId("open-preview-new-tab")).toHaveAttribute("href", VERSION.preview_url);

    fireEvent.click(screen.getByRole("button", { name: "重试加载" }));
    const retried = await screen.findByTestId("preview-iframe");
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("加载中");

    fireEvent.load(retried);
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("LIVE");

    // Switching page is a fresh document: LIVE drops until the new iframe loads.
    fireEvent.click(screen.getByTestId("preview-page-select"));
    fireEvent.click(screen.getAllByRole("option")[1]!);
    await waitFor(() =>
      expect(screen.getByTestId("preview-iframe")).toHaveAttribute(
        "src",
        `${VERSION.preview_url}/menu`,
      ),
    );
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("加载中");
    expect(screen.queryByTestId("preview-loading")).toBeInTheDocument();
  });

  it("surfaces a CSP frame-src block instead of showing LIVE", async () => {
    renderPreview();
    const iframe = await screen.findByTestId("preview-iframe");
    fireEvent.load(iframe);
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("LIVE");

    const violation = new Event("securitypolicyviolation");
    Object.assign(violation, {
      effectiveDirective: "frame-src",
      violatedDirective: "frame-src",
      blockedURI: new URL(iframe.getAttribute("src")!).origin,
    });
    // Dispatch the block and a late load in the same act while the iframe is
    // still mounted: without the onLoad guard, the load handler would
    // overwrite the recorded error and flip the status back to LIVE.
    act(() => {
      document.dispatchEvent(violation);
      fireEvent.load(iframe);
    });

    expect(await screen.findByTestId("preview-frame-error")).toHaveTextContent(
      "浏览器安全策略（CSP）拦截",
    );
    expect(screen.getByTestId("preview-frame-status")).toHaveTextContent("加载失败");
    expect(screen.getByTestId("open-preview-new-tab")).toHaveAttribute("href", VERSION.preview_url);
  });

  it("selects a discovered page route for the iframe/new-tab while sharing the base preview_url", async () => {
    renderPreview();
    await screen.findByTestId("preview-tab");
    const pageSelect = await screen.findByTestId("preview-page-select");
    fireEvent.click(pageSelect);
    const pageOptions = screen.getAllByRole("option");
    expect(pageOptions.map((option) => option.getAttribute("data-value"))).toEqual(["/", "/menu"]);
    expect(screen.getByTestId("preview-iframe")).toHaveAttribute("src", VERSION.preview_url);

    fireEvent.click(pageOptions[1]!);
    await waitFor(() =>
      expect(screen.getByTestId("preview-iframe")).toHaveAttribute(
        "src",
        `${VERSION.preview_url}/menu`,
      ),
    );
    expect(screen.getByTestId("open-preview-new-tab")).toHaveAttribute(
      "href",
      `${VERSION.preview_url}/menu`,
    );

    // Mobile keeps the selected page route (same single window, no phone shell).
    fireEvent.click(screen.getByTestId("preview-device-mobile"));
    await waitFor(() =>
      expect(screen.getByTestId("preview-iframe")).toHaveAttribute("data-device", "mobile"),
    );
    expect(screen.queryByTestId("preview-phone-frame")).not.toBeInTheDocument();
    expect(screen.getByTestId("preview-iframe")).toHaveAttribute(
      "src",
      `${VERSION.preview_url}/menu`,
    );

    fireEvent.click(screen.getByTestId("copy-preview-link"));
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(VERSION.preview_url),
    );
  });
});

describe("PreviewTab publish state machine", () => {
  it("disables preview and publish for unverified-only projects and explains why", async () => {
    const { fetchMock } = renderPreview({
      versions: [DRAFT_ONLY],
      publish: UNPUBLISHED_NOTHING_VERIFIED,
    });
    await screen.findByTestId("preview-tab");
    expect(await screen.findByTestId("preview-not-verified")).toHaveTextContent("该版本尚未通过验证");
    expect(screen.queryByTestId("preview-iframe")).not.toBeInTheDocument();
    expect(screen.queryByTestId("preview-page-select")).not.toBeInTheDocument();
    expect(
      fetchCalls(fetchMock).some(([url]) => url.endsWith("/preview-link")),
    ).toBe(false);

    fireEvent.click(screen.getByTestId("publish-toggle"));
    const submit = screen.getByTestId("publish-submit") as HTMLButtonElement;
    expect(submit).toBeDisabled();
    expect(submit).toHaveAttribute("title", "没有已验证版本，无法发布");
    expect(screen.getByTestId("publish-disabled-reason")).toHaveTextContent("项目还没有已验证");
    fireEvent.click(submit);
    expect(
      fetchCalls(fetchMock).some(
        ([url, init]) => url.endsWith("/publish") && init.method === "POST",
      ),
    ).toBe(false);
  });

  it("shows 发布中… disabled while the request is pending, then 更新线上（V1） after publishing", async () => {
    const { promise: holdPublish, resolve: resolvePublish } =
      Promise.withResolvers<PublishState>();
    renderPreview({
      versions: [MULTI_PAGE_VERSION],
      publish: PUBLISH_STATE,
      holdPublish,
    });
    await screen.findByTestId("preview-tab");
    await waitFor(() => expect(screen.getByTestId("published-state")).toHaveTextContent("未发布"));

    fireEvent.click(screen.getByTestId("publish-toggle"));
    const submit = screen.getByTestId("publish-submit") as HTMLButtonElement;
    expect(submit).toHaveTextContent("发布 V1");
    expect(submit).toBeEnabled();
    fireEvent.click(submit);

    await waitFor(() => expect(submit).toHaveTextContent("发布中…"));
    expect(submit).toBeDisabled();

    resolvePublish(PUBLISHED_STATE);
    await waitFor(() => expect(screen.getByTestId("published-state")).toHaveTextContent("已发布"));
    await waitFor(() => expect(submit).toHaveTextContent("更新线上（V1）"));
    expect(submit).toBeEnabled();
    expect(screen.getByTestId("published-link")).toHaveAttribute(
      "href",
      PUBLISHED_STATE.published_url,
    );
  });
});
