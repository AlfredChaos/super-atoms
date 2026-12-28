import type { FileNode } from "@/components/ai-elements/file-tree";
import type { VersionSummary } from "@/lib/types";
import type {
  VersionDiffFile,
  VersionDiffResponse,
  VersionFileEntry,
} from "@/lib/workspace-types";

export const FILE_LANGUAGE_BY_EXTENSION: Record<string, string> = {
  tsx: "tsx",
  ts: "ts",
  jsx: "jsx",
  js: "js",
  mjs: "js",
  cjs: "js",
  json: "json",
  css: "css",
  scss: "scss",
  html: "html",
  htm: "html",
  md: "md",
  mdx: "md",
  py: "py",
  sh: "sh",
  bash: "sh",
  yaml: "yaml",
  yml: "yml",
  toml: "toml",
  sql: "sql",
};

const LANGUAGE_LABELS: Record<string, string> = {
  tsx: "TSX",
  ts: "TS",
  jsx: "JSX",
  js: "JS",
  json: "JSON",
  css: "CSS",
  scss: "SCSS",
  html: "HTML",
  md: "Markdown",
  py: "Python",
  sh: "Shell",
  yaml: "YAML",
  yml: "YAML",
  toml: "TOML",
  sql: "SQL",
  text: "文本",
};

/** Mirrors backend `file_language` (app/domain/versions.py). */
export function languageForPath(path: string): string {
  const filename = path.split("/").pop() ?? path;
  const dot = filename.lastIndexOf(".");
  if (dot <= 0) return "text";
  const extension = filename.slice(dot + 1).toLowerCase();
  return FILE_LANGUAGE_BY_EXTENSION[extension] ?? "text";
}

export function languageLabel(language: string): string {
  return LANGUAGE_LABELS[language.toLowerCase()] ?? (language || "文本");
}

export function fileNameForPath(path: string): string {
  return path.split("/").filter(Boolean).pop() ?? path;
}

export function breadcrumbForPath(path: string): string[] {
  return path.split("/").filter(Boolean);
}

interface FolderAccumulator {
  folders: Map<string, FolderAccumulator>;
  files: Array<{ name: string; path: string }>;
}

function createFolder(): FolderAccumulator {
  return { folders: new Map(), files: [] };
}

function accumulateFolder(root: FolderAccumulator, entry: VersionFileEntry): void {
  const segments = entry.path.split("/").filter(Boolean);
  if (segments.length === 0) return;
  let current = root;
  for (let index = 0; index < segments.length - 1; index += 1) {
    const name = segments[index] ?? "";
    let next = current.folders.get(name);
    if (!next) {
      next = createFolder();
      current.folders.set(name, next);
    }
    current = next;
  }
  current.files.push({ name: segments[segments.length - 1] ?? entry.path, path: entry.path });
}

function folderToNodes(acc: FolderAccumulator, prefix: string): FileNode[] {
  const folders = [...acc.folders.entries()].sort(([a], [b]) => a.localeCompare(b));
  const files = [...acc.files].sort((a, b) => a.name.localeCompare(b.name));
  const nodes: FileNode[] = [];
  for (const [name, child] of folders) {
    const path = prefix ? `${prefix}/${name}` : name;
    nodes.push({
      type: "folder",
      name,
      path,
      children: folderToNodes(child, path),
    });
  }
  for (const file of files) {
    nodes.push({ type: "file", name: file.name, path: file.path });
  }
  return nodes;
}

/** Turn the flat `/versions/{id}/files` item list into the collapsible tree. */
export function buildFileTree(items: VersionFileEntry[]): FileNode[] {
  const root = createFolder();
  for (const item of items) accumulateFolder(root, item);
  return folderToNodes(root, "");
}

export const DIFF_STATUS_LABELS: Record<string, string> = {
  added: "新增",
  modified: "修改",
  deleted: "删除",
  renamed: "重命名",
};

export function diffStatusLabel(status: string): string {
  return DIFF_STATUS_LABELS[status] ?? status;
}

export interface DiffFileItem extends VersionDiffFile {
  additions: number;
  deletions: number;
  statusLabel: string;
}

export interface DiffViewModel {
  againstVersionId: string | null;
  files: DiffFileItem[];
  additions: number;
  deletions: number;
  truncated: boolean;
}

export function buildDiffViewModel(
  diff: VersionDiffResponse | null | undefined,
): DiffViewModel {
  if (!diff) {
    return {
      againstVersionId: null,
      files: [],
      additions: 0,
      deletions: 0,
      truncated: false,
    };
  }
  const files = (diff.files ?? []).map((file) => ({
    ...file,
    additions: typeof file.additions === "number" ? file.additions : 0,
    deletions: typeof file.deletions === "number" ? file.deletions : 0,
    statusLabel: diffStatusLabel(file.status),
  }));
  const additions =
    typeof diff.additions === "number"
      ? diff.additions
      : files.reduce((sum, file) => sum + file.additions, 0);
  const deletions =
    typeof diff.deletions === "number"
      ? diff.deletions
      : files.reduce((sum, file) => sum + file.deletions, 0);
  return {
    againstVersionId: diff.against_version_id ?? null,
    files,
    additions,
    deletions,
    truncated: Boolean(diff.truncated),
  };
}

export interface DiffAgainstOption {
  value: string;
  label: string;
}

/**
 * Version choices for the diff base. Parent is the default; other versions
 * are available; "" compares against an empty baseline (all files added).
 */
export function diffAgainstOptions(
  versions: VersionSummary[],
  selected: VersionSummary | null | undefined,
): DiffAgainstOption[] {
  if (!selected) return [];
  const options: DiffAgainstOption[] = [];
  const others = [...versions]
    .filter((version) => version.id !== selected.id)
    .sort((a, b) => b.number - a.number);
  const parent = selected.parent_version_id
    ? versions.find((version) => version.id === selected.parent_version_id)
    : null;
  if (parent) {
    options.push({ value: parent.id, label: `父版本 · V${parent.number}` });
  }
  for (const version of others) {
    if (parent && version.id === parent.id) continue;
    options.push({ value: version.id, label: `V${version.number}${version.status ? ` · ${version.status}` : ""}` });
  }
  // The API defaults to parent when present; an empty baseline is only
  // reachable when the version has no parent.
  if (!parent) options.push({ value: "", label: "空基线（全部新增）" });
  return options;
}

export function defaultDiffAgainst(
  selected: VersionSummary | null | undefined,
  versions: VersionSummary[],
): string {
  if (!selected) return "";
  if (
    selected.parent_version_id &&
    versions.some((version) => version.id === selected.parent_version_id)
  ) {
    return selected.parent_version_id;
  }
  return "";
}

export function defaultFileForVersion(
  items: VersionFileEntry[],
  entryFile?: string | null,
): string | null {
  const paths = items.map((item) => item.path);
  if (entryFile && paths.includes(entryFile)) return entryFile;
  if (paths.includes("index.html")) return "index.html";
  return paths[0] ?? null;
}
