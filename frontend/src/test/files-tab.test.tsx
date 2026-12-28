import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import FilesTab from "@/components/workspace/FilesTab";
import { createQueryClient } from "@/lib/query-client";
import { describeBuildError } from "@/lib/workspace-errors";
import type { VersionDetail } from "@/lib/types";
import { PROJECT, PROJECT_ID, VERSION, VERSION_DETAIL } from "./fixtures";
import { installFetch, jsonResponse, type MockRequest } from "./mock-api";

const BUILD_ERROR = {
  code: "build_failed",
  details: { stderr: "error during build: Could not resolve entry" },
  message: "Vite 构建失败：index.html 缺少入口脚本",
};

const FAILED_DETAIL: VersionDetail = {
  ...VERSION_DETAIL,
  build: {
    id: "b_failed",
    status: "failed",
    duration_ms: 1200,
    error: BUILD_ERROR,
  },
};

function installFilesApi(detail: VersionDetail) {
  return installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse({ ...PROJECT, head_version_id: detail.id });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: [VERSION], next_cursor: null });
    }
    if (method === "GET" && path === `/api/versions/${detail.id}`) {
      return jsonResponse(detail);
    }
    if (method === "GET" && path === `/api/versions/${detail.id}/files`) {
      return jsonResponse({
        version_id: detail.id,
        items: [],
        file_count: 0,
        total_bytes: 0,
      });
    }
    return undefined;
  });
}

function renderFilesTab() {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <FilesTab projectId={PROJECT_ID} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("describeBuildError", () => {
  it("renders object build errors via message/code, keeps strings, and stringifies other shapes", () => {
    expect(describeBuildError(BUILD_ERROR)).toBe(
      "build_failed: Vite 构建失败：index.html 缺少入口脚本",
    );
    expect(describeBuildError({ message: "只有消息" })).toBe("只有消息");
    expect(describeBuildError("纯字符串错误")).toBe("纯字符串错误");
    expect(describeBuildError({ details: { step: "vite build", exit: 1 } })).toBe(
      '{"details":{"step":"vite build","exit":1}}',
    );
    expect(describeBuildError(null)).toBeNull();
    expect(describeBuildError(undefined)).toBeNull();
    expect(describeBuildError("   ")).toBeNull();
    expect(describeBuildError({})).toBeNull();
    const circular: Record<string, unknown> = {};
    circular.self = circular;
    expect(describeBuildError(circular)).toBe("[object Object]");
  });
});

describe("FilesTab build error rendering", () => {
  it("renders without crashing when build.error is an object and shows its message", async () => {
    installFilesApi(FAILED_DETAIL);
    renderFilesTab();

    expect(await screen.findByTestId("files-tab")).toBeInTheDocument();
    const buildError = await screen.findByTestId("build-error");
    expect(buildError).toHaveTextContent("构建错误：");
    expect(buildError).toHaveTextContent("Vite 构建失败：index.html 缺少入口脚本");
    expect(buildError).toHaveTextContent("build_failed");
    expect(screen.getByTestId("files-build-eval")).toBeInTheDocument();
  });
});
