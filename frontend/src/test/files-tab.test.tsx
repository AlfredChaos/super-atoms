import { QueryClientProvider } from "@tanstack/react-query";
import { EditorView } from "@codemirror/view";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import FilesTab from "@/components/workspace/FilesTab";
import { createQueryClient } from "@/lib/query-client";
import { describeBuildError } from "@/lib/workspace-errors";
import type { VersionDetail, VersionSummary } from "@/lib/types";
import { PROJECT, PROJECT_ID, VERSION, VERSION_DETAIL } from "./fixtures";
import { apiError, installFetch, jsonResponse, type MockRequest } from "./mock-api";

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

const SOURCE_PATH = "src/App.tsx";
const README_PATH = "README.md";
const BASELINE = "export default function App() {\n  return <div>Hello</div>;\n}\n";
const README_CONTENT = "# 山野咖啡\n";
const SOURCE_VERSION: VersionSummary = { ...VERSION, entry_file: SOURCE_PATH };

function installEditableFilesApi(options: {
  put?: (request: MockRequest) => Response | Promise<Response> | undefined;
} = {}) {
  let versions: VersionSummary[] = [SOURCE_VERSION];
  const versionFiles = new Map<string, Record<string, string>>([
    [SOURCE_VERSION.id, { [SOURCE_PATH]: BASELINE, [README_PATH]: README_CONTENT }],
  ]);
  const versionDetails = new Map<string, VersionDetail>([
    [SOURCE_VERSION.id, { ...VERSION_DETAIL, ...SOURCE_VERSION }],
  ]);
  const putRequests: MockRequest[] = [];

  const fetchMock = installFetch((request: MockRequest) => {
    const { method, path } = request;
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}`) {
      return jsonResponse({ ...PROJECT, head_version_id: versions[0]?.id ?? SOURCE_VERSION.id });
    }
    if (method === "GET" && path === `/api/projects/${PROJECT_ID}/versions`) {
      return jsonResponse({ items: versions, next_cursor: null });
    }
    const detailMatch = path.match(/^\/api\/versions\/([^/]+)$/);
    if (method === "GET" && detailMatch) {
      const id = decodeURIComponent(detailMatch[1] ?? "");
      const detail = versionDetails.get(id);
      if (!detail) return apiError(404, "version_not_found");
      return jsonResponse(detail);
    }
    const filesMatch = path.match(/^\/api\/versions\/([^/]+)\/files$/);
    if (method === "GET" && filesMatch) {
      const id = decodeURIComponent(filesMatch[1] ?? "");
      const files = versionFiles.get(id);
      if (!files) return apiError(404, "version_not_found");
      const items = Object.keys(files)
        .sort()
        .map((filePath) => ({
          path: filePath,
          bytes: files[filePath]?.length ?? 0,
        }));
      return jsonResponse({
        version_id: id,
        items,
        file_count: items.length,
        total_bytes: items.reduce((sum, item) => sum + item.bytes, 0),
      });
    }
    const fileMatch = path.match(/^\/api\/versions\/([^/]+)\/files\/(.+)$/);
    if (fileMatch) {
      const id = decodeURIComponent(fileMatch[1] ?? "");
      const filePath = decodeURIComponent(fileMatch[2] ?? "");
      if (method === "GET") {
        const files = versionFiles.get(id);
        if (!files) return apiError(404, "version_not_found");
        if (!(filePath in files)) return apiError(404, "file_not_found");
        const content = files[filePath] ?? "";
        return jsonResponse({
          version_id: id,
          path: filePath,
          content,
          bytes: content.length,
        });
      }
      if (method === "PUT") {
        putRequests.push(request);
        const custom = options.put?.(request);
        if (custom) return custom;
        const source = versions.find((version) => version.id === id);
        if (!source) return apiError(404, "version_not_found");
        const files = versionFiles.get(id);
        if (!files || !(filePath in files)) return apiError(404, "file_not_found");
        const body = request.body as { content?: string };
        const nextId = `v_${versions.length + 1}`;
        const nextVersion: VersionSummary = {
          ...SOURCE_VERSION,
          id: nextId,
          number: source.number + 1,
          status: "draft",
          parent_version_id: source.id,
          summary: `编辑 ${filePath}`,
          preview_url: null,
          preview_slug: null,
          preview_enabled: false,
          verified_at: null,
        };
        versions = [nextVersion, ...versions];
        versionFiles.set(nextId, { ...files, [filePath]: body.content ?? "" });
        versionDetails.set(nextId, {
          ...VERSION_DETAIL,
          ...nextVersion,
          build: { id: "b_edit", status: "pending", error: null },
          eval_detail: null,
        });
        return jsonResponse(
          { version: nextVersion, source_version_id: id, path: filePath },
          202,
        );
      }
    }
    return undefined;
  });

  return { fetchMock, putRequests, versions: () => versions };
}

async function waitForEditor(): Promise<EditorView> {
  await waitFor(() => {
    expect(document.querySelector('[data-testid="file-editor"] .cm-editor')).not.toBeNull();
  });
  const dom = document.querySelector('[data-testid="file-editor"] .cm-editor') as HTMLElement;
  const view = EditorView.findFromDOM(dom);
  if (!view) throw new Error("CodeMirror view not found");
  return view;
}

function editorText(): string {
  const dom = document.querySelector('[data-testid="file-editor"] .cm-editor') as HTMLElement | null;
  const view = dom ? EditorView.findFromDOM(dom) : null;
  return view?.state.doc.toString() ?? "";
}

async function appendToEditor(text: string) {
  const view = await waitForEditor();
  act(() => {
    view.dispatch({ changes: { from: view.state.doc.length, insert: text } });
  });
}

function treeButton(path: string): HTMLElement {
  const button = document.querySelector(`[role="tree"] [data-path="${path}"]`);
  if (!button) throw new Error(`file tree button not found: ${path}`);
  return button as HTMLElement;
}

describe("FilesTab editing", () => {
  it("marks edits dirty and saves via PUT, then switches to the new version", async () => {
    const api = installEditableFilesApi();
    renderFilesTab();
    await waitForEditor();

    expect(screen.getByTestId("file-save")).toBeDisabled();
    await appendToEditor("\n// edited");

    await waitFor(() => {
      expect(screen.getByTestId("file-save")).toBeEnabled();
    });
    expect(screen.getByTestId("tab-dirty-dot")).toBeInTheDocument();
    expect(screen.getByTestId("file-dirty-badge")).toHaveTextContent("未保存");

    fireEvent.click(screen.getByTestId("file-save"));

    await waitFor(() => expect(api.putRequests).toHaveLength(1));
    const put = api.putRequests[0]!;
    expect(put.method).toBe("PUT");
    expect(put.path).toBe(
      `/api/versions/${SOURCE_VERSION.id}/files/${encodeURIComponent(SOURCE_PATH)}`,
    );
    expect(put.body).toEqual({ content: `${BASELINE}\n// edited` });

    const notice = await screen.findByTestId("files-save-notice");
    expect(notice).toHaveTextContent("已保存，正在构建新版本");
    await waitFor(() => {
      expect(screen.getByTestId("files-version-selector")).toHaveTextContent("V2");
    });
    await waitFor(() => {
      expect(screen.queryByTestId("tab-dirty-dot")).not.toBeInTheDocument();
    });
    expect(screen.queryByTestId("file-dirty-badge")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(editorText()).toContain("// edited");
    });
  });

  it("keeps the dirty draft and shows a Chinese banner when PUT fails", async () => {
    const api = installEditableFilesApi({
      put: () => apiError(409, "edit_in_progress", "edit in progress"),
    });
    renderFilesTab();
    await waitForEditor();
    await appendToEditor("\n// keep me");

    fireEvent.click(screen.getByTestId("file-save"));

    const banner = await screen.findByTestId("file-save-error");
    expect(banner).toHaveTextContent("保存失败：");
    expect(banner).toHaveTextContent("当前版本已有保存操作正在进行");
    expect(api.putRequests).toHaveLength(1);
    expect(screen.getByTestId("tab-dirty-dot")).toBeInTheDocument();
    expect(screen.getByTestId("file-save")).toBeEnabled();
    expect(editorText()).toContain("// keep me");
  });

  it("saves with Cmd/Ctrl+S and disables duplicate submits while saving", async () => {
    const pendingPut = Promise.withResolvers<Response>();
    const api = installEditableFilesApi({
      put: () => pendingPut.promise,
    });
    renderFilesTab();
    await waitForEditor();
    await appendToEditor("\n// shortcut");

    fireEvent.keyDown(window, { key: "s", metaKey: true });

    await waitFor(() => expect(api.putRequests).toHaveLength(1));
    expect(screen.getByTestId("file-save")).toBeDisabled();
    expect(screen.getByTestId("file-saving")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("file-save"));
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });
    expect(api.putRequests).toHaveLength(1);

    await act(async () => {
      pendingPut.resolve(
        jsonResponse(
          {
            version: {
              ...SOURCE_VERSION,
              id: "v_2",
              number: 2,
              status: "draft",
              parent_version_id: SOURCE_VERSION.id,
            },
          },
          202,
        ),
      );
    });
    expect(await screen.findByTestId("files-save-notice")).toHaveTextContent(
      "已保存，正在构建新版本",
    );
  });

  it("resets the draft back to the current version content", async () => {
    installEditableFilesApi();
    renderFilesTab();
    await waitForEditor();
    await appendToEditor("\n// discard me");
    expect(await screen.findByTestId("file-dirty-badge")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("file-reset"));

    await waitFor(() => {
      expect(screen.queryByTestId("file-dirty-badge")).not.toBeInTheDocument();
    });
    expect(screen.queryByTestId("tab-dirty-dot")).not.toBeInTheDocument();
    expect(screen.getByTestId("file-save")).toBeDisabled();
    await waitFor(() => {
      expect(editorText()).toBe(BASELINE);
    });
  });

  it("asks before switching or closing a file with unsaved changes and keeps drafts", async () => {
    installEditableFilesApi();
    renderFilesTab();
    await waitForEditor();
    await appendToEditor("\n// draft");

    fireEvent.click(treeButton(README_PATH));
    const confirm = await screen.findByTestId("unsaved-confirm");
    expect(confirm).toHaveTextContent("切换文件前请确认");
    expect(screen.getByTestId("file-breadcrumb")).toHaveTextContent("App.tsx");

    fireEvent.click(screen.getByTestId("unsaved-cancel"));
    expect(screen.queryByTestId("unsaved-confirm")).not.toBeInTheDocument();

    fireEvent.click(treeButton(README_PATH));
    fireEvent.click(await screen.findByTestId("unsaved-keep"));
    await waitFor(() => {
      expect(screen.getByTestId("file-breadcrumb")).toHaveTextContent("README.md");
    });
    expect(screen.getByTestId("tab-dirty-dot")).toBeInTheDocument();

    fireEvent.click(treeButton(SOURCE_PATH));
    await waitFor(() => {
      expect(editorText()).toContain("// draft");
    });

    fireEvent.click(screen.getByRole("button", { name: `关闭 ${SOURCE_PATH}` }));
    const closeConfirm = await screen.findByTestId("unsaved-confirm");
    expect(closeConfirm).toHaveTextContent("关闭标签页前请确认");
    fireEvent.click(screen.getByTestId("unsaved-discard"));
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: `关闭 ${SOURCE_PATH}` })).not.toBeInTheDocument();
    });

    fireEvent.click(treeButton(SOURCE_PATH));
    await waitFor(() => {
      expect(editorText()).toBe(BASELINE);
    });
    expect(screen.queryByTestId("tab-dirty-dot")).not.toBeInTheDocument();
  });
});
