import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CanvasTab from "@/components/workspace/CanvasTab";
import { createQueryClient } from "@/lib/query-client";
import type { Asset, CanvasSnapshot } from "@/lib/workspace-types";
import { chooseSelectOption } from "./select-helpers";
import {
  CARDS,
  OVERVIEW,
  PROJECT_ID,
  VERSION,
} from "./fixtures";
import { apiError, fetchCalls, installFetch, jsonResponse, type MockRequest } from "./mock-api";
import {
  ASSET_FAILED,
  ASSET_HERO,
  ASSET_PENDING,
  CANVAS_SNAPSHOT,
} from "./workspace-fixtures";

function mockNarrowViewport(matches: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    matches: matches && query.includes("max-width: 1023px"),
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

function installCanvasApi(
  options: { snapshot?: CanvasSnapshot; versions?: typeof VERSION[] } = {},
) {
  const assets = new Map<string, Asset>([
    [ASSET_HERO.id, ASSET_HERO],
    [ASSET_FAILED.id, ASSET_FAILED],
    [ASSET_PENDING.id, ASSET_PENDING],
  ]);
  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/canvas`) {
      return jsonResponse(options.snapshot ?? CANVAS_SNAPSHOT);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({
        items: options.versions ?? [
          VERSION,
          { ...VERSION, id: "v_2", number: 2, summary: "新增预约表单" },
        ],
        next_cursor: null,
      });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/cards`) {
      return jsonResponse({ items: CARDS, next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/assets`) {
      return jsonResponse({ items: [...assets.values()], next_cursor: null });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/overview`) {
      return jsonResponse(OVERVIEW);
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse({ id: PROJECT_ID, name: "山野咖啡" });
    }
    if (method === "POST" && path === "/api/assets/as_failed/retry") {
      const current = assets.get("as_failed") ?? ASSET_FAILED;
      const updated: Asset = { ...current, status: "pending" };
      assets.set(updated.id, updated);
      return jsonResponse({ asset: updated, job_id: "aj_retry" });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/assets/generate`) {
      const body = request.body as { kind?: string; prompt?: string } | undefined;
      const created: Asset = {
        ...ASSET_PENDING,
        id: "as_generated",
        status: "pending",
        source: "aigc",
        meta: {
          purpose: "canvas",
          place_on_canvas: true,
          prompt: body?.prompt ?? "",
          provider: "mock",
          model: "mock-media-v1",
        },
      };
      assets.set(created.id, created);
      return jsonResponse({ asset: created, job_id: "aj_generated" });
    }
    if (method === "POST" && path === `/api/projects/${PROJECT_ID}/assets`) {
      return apiError(
        415,
        "unsupported_media_type",
        "Unsupported media type; SVG/HTML/JS are rejected",
      );
    }
    return undefined;
  });
  return { fetchMock, assets };
}

function renderCanvasTab(
  props: Partial<Parameters<typeof CanvasTab>[0]> = {},
  options: { snapshot?: CanvasSnapshot; versions?: typeof VERSION[] } = {},
) {
  const queryClient = createQueryClient();
  const onOpenPreview = vi.fn();
  const onOpenCard = vi.fn();
  const onOpenBot = vi.fn();
  const api = installCanvasApi(options);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <CanvasTab
        projectId={PROJECT_ID}
        conversationId="c_1"
        onOpenPreview={onOpenPreview}
        onOpenCard={onOpenCard}
        onOpenBot={onOpenBot}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { queryClient, onOpenPreview, onOpenCard, onOpenBot, ...api, ...view };
}

function listItemsOfType(type: string): HTMLElement[] {
  return screen
    .getAllByTestId("canvas-list-item")
    .filter((element) => element.dataset.itemType === type);
}

beforeEach(() => {
  mockNarrowViewport(true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("CanvasTab narrow list fallback (<1024px)", () => {
  it("shows the two newest versions in the title label when three or more exist", async () => {
    renderCanvasTab(
      {},
      {
        versions: [
          { ...VERSION, id: "v_3", number: 3, summary: "第三版" },
          { ...VERSION, id: "v_2", number: 2, summary: "第二版" },
          { ...VERSION, id: "v_1", number: 1, summary: "第一版" },
        ],
      },
    );
    await screen.findByTestId("canvas-list-fallback");
    expect(await screen.findByText(/山野咖啡.*V3 \/ V2/)).toBeInTheDocument();
    expect(screen.queryByText(/V2 \/ V1/)).not.toBeInTheDocument();
  });

  it("renders nodes/groups as a list and routes version/card/bot clicks to their surfaces", async () => {
    const { onOpenPreview, onOpenCard, onOpenBot } = renderCanvasTab();
    const list = await screen.findByTestId("canvas-list-fallback");
    expect(list).toHaveTextContent("窗口宽度 < 1024px");
    expect(screen.getByTestId("canvas-hint")).toHaveTextContent("拖动画布平移");
    expect(await screen.findByText(/分组框/)).toBeInTheDocument();
    expect(list).toHaveTextContent("素材");
    expect(list).toHaveTextContent("40,280");
    expect(list).toHaveTextContent("620×300");

    const versions = listItemsOfType("version");
    expect(versions).toHaveLength(2);
    fireEvent.click(within(versions[0] as HTMLElement).getByRole("button", { name: /打开预览/ }));
    expect(onOpenPreview).toHaveBeenCalledWith("v_1");

    const previews = listItemsOfType("preview");
    expect(previews).toHaveLength(1);
    fireEvent.click(within(previews[0] as HTMLElement).getByRole("button", { name: /打开预览/ }));
    expect(onOpenPreview).toHaveBeenCalledWith("v_2");

    const cards = listItemsOfType("card");
    expect(cards).toHaveLength(1);
    fireEvent.click(within(cards[0] as HTMLElement).getByRole("button", { name: /打开会话/ }));
    expect(onOpenCard).toHaveBeenCalledWith("card_preview", expect.objectContaining({ id: "card_preview" }));

    const bots = listItemsOfType("bot");
    expect(bots).toHaveLength(1);
    fireEvent.click(
      within(bots[0] as HTMLElement).getByRole("button", { name: /打开智能体配置/ }),
    );
    expect(onOpenBot).toHaveBeenCalledWith(
      expect.objectContaining({ id: "a_nova", key: "nova", name: "Nova" }),
    );
  });

  it("shows pending/failed asset placeholders and retries a failed AIGC asset", async () => {
    const { fetchMock } = renderCanvasTab();
    await screen.findByTestId("canvas-list-fallback");
    const placeholders = listItemsOfType("asset-placeholder");
    expect(placeholders.map((element) => element.textContent)).toEqual([
      expect.stringContaining("fail test image"),
      expect.stringContaining("正在生成的山景"),
    ]);
    const retry = await screen.findByTestId("list-asset-retry-as_failed");
    fireEvent.click(retry);
    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).some(
          ([url, init]) => url === "/api/assets/as_failed/retry" && init.method === "POST",
        ),
      ).toBe(true),
    );
    expect(await screen.findByTestId("canvas-action-notice")).toHaveTextContent("已重新提交");
    await waitFor(() => expect(screen.queryByTestId("list-asset-retry-as_failed")).not.toBeInTheDocument());
  });

  it("submits mock AIGC jobs from the canvas toolbar and projects the pending placeholder", async () => {
    const { fetchMock } = renderCanvasTab();
    await screen.findByTestId("canvas-list-fallback");

    fireEvent.click(screen.getByTestId("canvas-aigc-toggle"));
    chooseSelectOption(screen.getByTestId("canvas-aigc-kind"), "视频");
    fireEvent.change(screen.getByTestId("canvas-aigc-prompt"), {
      target: { value: "山间晨雾" },
    });
    fireEvent.click(screen.getByTestId("canvas-aigc-submit"));

    await waitFor(() => {
      const call = fetchCalls(fetchMock).find(([url]) =>
        url.endsWith("/assets/generate"),
      );
      expect(call).toBeDefined();
      expect(JSON.parse(call?.[1].body as string)).toEqual({
        kind: "video",
        prompt: "山间晨雾",
      });
    });
    expect(await screen.findByTestId("canvas-action-notice")).toHaveTextContent("已提交生成任务");
    expect(screen.queryByTestId("canvas-aigc-prompt")).not.toBeInTheDocument();
    expect(await screen.findByText(/素材 · 山间晨雾/)).toBeInTheDocument();
  });

  it("hides decision card nodes from canvas rendering while keeping preview card nodes", async () => {
    const decisionCard = CARDS.find((card) => card.kind === "decision")!;
    const snapshot: CanvasSnapshot = {
      ...CANVAS_SNAPSHOT,
      nodes: [
        ...CANVAS_SNAPSHOT.nodes,
        {
          ...CANVAS_SNAPSHOT.nodes[0],
          id: "cn_card_decision",
          item_type: "card",
          ref_id: decisionCard.id,
          x: 300,
          y: 610,
        },
      ],
    };
    renderCanvasTab({}, { snapshot });
    await screen.findByTestId("canvas-list-fallback");
    const cards = listItemsOfType("card");
    expect(cards).toHaveLength(1);
    expect(cards[0]).toHaveTextContent("初始化山野咖啡官网与预约表单");
    expect(screen.queryByText(/仅闲聊|已忽略|准入决策/)).not.toBeInTheDocument();
  });

  it("surfaces upload API errors (415 unsupported media type) instead of swallowing them", async () => {
    const { fetchMock } = renderCanvasTab();
    await screen.findByTestId("canvas-list-fallback");
    const input = screen.getByTestId("canvas-upload-input") as HTMLInputElement;
    const file = new File(["<svg></svg>"], "bad.svg", { type: "image/svg+xml" });
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() =>
      expect(
        fetchCalls(fetchMock).some(
          ([url, init]) => url === `/api/projects/${PROJECT_ID}/assets` && init.method === "POST",
        ),
      ).toBe(true),
    );
    expect(await screen.findByTestId("canvas-action-error")).toHaveTextContent(
      "不支持的文件类型",
    );
  });
});
