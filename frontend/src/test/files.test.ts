import { describe, expect, it } from "vitest";

import {
  breadcrumbForPath,
  buildDiffViewModel,
  buildFileTree,
  defaultDiffAgainst,
  defaultFileForVersion,
  diffAgainstOptions,
  diffStatusLabel,
  fileNameForPath,
  languageForPath,
  languageLabel,
} from "@/lib/files";
import type { VersionSummary } from "@/lib/types";
import { VERSION } from "./fixtures";
import { VERSION_DIFF, VERSION_FILES } from "./workspace-fixtures";

function filesList(paths: string[]) {
  return paths.map((path) => ({ path, bytes: path.length }));
}

describe("file tree mapping", () => {
  it("nests folders recursively, sorts folders before files, and keeps full paths selectable", () => {
    const tree = buildFileTree(
      filesList([
        "README.md",
        "index.html",
        "src/App.tsx",
        "src/components/BookingForm.tsx",
        "src/components/Header.tsx",
        "src/data/menu.ts",
        "src/components/ui/Button.tsx",
      ]),
    );
    expect(tree.map((node) => `${node.type}:${node.path}`)).toEqual([
      "folder:src",
      "file:index.html",
      "file:README.md",
    ]);
    const src = tree[0];
    expect(src.type).toBe("folder");
    if (src.type !== "folder") return;
    expect(src.children.map((node) => node.path)).toEqual([
      "src/components",
      "src/data",
      "src/App.tsx",
    ]);
    const components = src.children[0];
    if (components.type !== "folder") return;
    expect(components.children.map((node) => node.path)).toEqual([
      "src/components/ui",
      "src/components/BookingForm.tsx",
      "src/components/Header.tsx",
    ]);
  });

  it("handles a flat root and empty file list", () => {
    expect(buildFileTree([])).toEqual([]);
    expect(buildFileTree(filesList(["a.txt", "b.txt"])).map((node) => node.name)).toEqual([
      "a.txt",
      "b.txt",
    ]);
  });
});

describe("language + path helpers", () => {
  it("maps extensions like the backend file_language", () => {
    expect(languageForPath("src/App.tsx")).toBe("tsx");
    expect(languageForPath("src/styles.css")).toBe("css");
    expect(languageForPath("README.md")).toBe("md");
    expect(languageForPath("src/data/menu.ts")).toBe("ts");
    expect(languageForPath("src/component.jsx")).toBe("jsx");
    expect(languageForPath("Makefile")).toBe("text");
    expect(languageForPath("file.unknown")).toBe("text");
    expect(languageLabel("tsx")).toBe("TSX");
    expect(languageLabel("md")).toBe("Markdown");
    expect(languageLabel("text")).toBe("文本");
  });

  it("derives file names, breadcrumbs and default file selection", () => {
    expect(fileNameForPath("src/components/BookingForm.tsx")).toBe("BookingForm.tsx");
    expect(breadcrumbForPath("src/components/BookingForm.tsx")).toEqual([
      "src",
      "components",
      "BookingForm.tsx",
    ]);
    const items = VERSION_FILES.items;
    expect(defaultFileForVersion(items, "index.html")).toBe("index.html");
    expect(defaultFileForVersion(items, "missing.txt")).toBe("index.html");
    const withoutIndex = items.filter((item) => item.path !== "index.html");
    expect(defaultFileForVersion(withoutIndex, "missing.txt")).toBe("README.md");
    expect(defaultFileForVersion([], "index.html")).toBeNull();
  });
});

describe("diff view model mapping", () => {
  it("maps status labels, counts and truncated flag from GET /versions/{id}/diff", () => {
    const model = buildDiffViewModel(VERSION_DIFF);
    expect(model.againstVersionId).toBe("v_1");
    expect(model.additions).toBe(50);
    expect(model.deletions).toBe(25);
    expect(model.truncated).toBe(false);
    expect(model.files.map((file) => [file.path, file.statusLabel, file.additions, file.deletions])).toEqual([
      ["src/App.tsx", "修改", 12, 4],
      ["src/components/BookingForm.tsx", "新增", 38, 0],
      ["src/legacy/OldForm.tsx", "删除", 0, 21],
    ]);
    expect(diffStatusLabel("renamed")).toBe("重命名");
    expect(diffStatusLabel("unexpected")).toBe("unexpected");
  });

  it("defaults missing counts/totals and handles null diff", () => {
    expect(buildDiffViewModel(null)).toEqual({
      againstVersionId: null,
      files: [],
      additions: 0,
      deletions: 0,
      truncated: false,
    });
    const model = buildDiffViewModel({
      version_id: "v_2",
      against_version_id: null,
      files: [
        { path: "a.ts", status: "added", additions: 3, deletions: 0 },
        { path: "b.ts", status: "added", additions: 2, deletions: 0 },
      ],
      additions: 5,
      deletions: 0,
      truncated: true,
    });
    expect(model.truncated).toBe(true);
    expect(model.againstVersionId).toBeNull();
    expect(model.files).toHaveLength(2);
    expect(model.files[0]?.statusLabel).toBe("新增");
  });

  it("offers parent first, other versions, and only exposes an empty baseline when no parent exists", () => {
    const v1: VersionSummary = { ...VERSION, id: "v1", number: 1, parent_version_id: null, summary: "初版" };
    const v2: VersionSummary = {
      ...VERSION,
      id: "v2",
      number: 2,
      parent_version_id: "v1",
      summary: "迭代",
    };
    const v3: VersionSummary = {
      ...VERSION,
      id: "v3",
      number: 3,
      parent_version_id: "v2",
      summary: "再迭代",
    };
    expect(diffAgainstOptions([v1, v2, v3], v2)).toEqual([
      { value: "v1", label: "父版本 · V1" },
      { value: "v3", label: "V3 · verified" },
    ]);
    expect(defaultDiffAgainst(v2, [v1, v2, v3])).toBe("v1");
    const v1Options = diffAgainstOptions([v1], v1);
    expect(v1Options).toEqual([{ value: "", label: "空基线（全部新增）" }]);
    expect(defaultDiffAgainst(v1, [v1])).toBe("");
    // Choosing another version (rather than the parent) is supported.
    expect(diffAgainstOptions([v1, v2, v3], v3).map((option) => option.value)).toEqual([
      "v2",
      "v1",
    ]);
  });
});
