import { useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { javascript } from "@codemirror/lang-javascript";

import { FileTree, type FileNode } from "@/components/ai-elements/file-tree";

const FILE_TREE: FileNode[] = [
  {
    type: "folder",
    name: "src",
    path: "src",
    children: [
      { type: "file", name: "App.tsx", path: "src/App.tsx" },
      { type: "file", name: "index.css", path: "src/index.css" },
    ],
  },
  { type: "file", name: "package.json", path: "package.json" },
];

const SAMPLE_SOURCE = `// 文件占位：CodeMirror 只读查看器
// 真实项目文件、版本 diff 与构建状态在 S1-07 / W2-F1 接入。
export function Hello() {
  return "Super Atoms";
}
`;

/**
 * 文件 tab placeholder. CodeMirror + language package live only in this lazy
 * chunk (ADR-0013: P0 read-only, no Monaco, no minimap).
 */
export default function FilesTab() {
  const [selectedPath, setSelectedPath] = useState("src/App.tsx");

  return (
    <div className="flex flex-col gap-3" data-testid="files-tab">
      <div className="flex min-h-[320px] gap-3">
        <div className="w-40 shrink-0 rounded-xl border border-border bg-card p-2">
          <FileTree
            nodes={FILE_TREE}
            selectedPath={selectedPath}
            onSelect={setSelectedPath}
          />
        </div>
        <div className="min-w-0 flex-1 overflow-hidden rounded-xl border border-border bg-card">
          <div className="border-b border-border px-3 py-2 text-xs text-muted-foreground">
            只读占位 · {selectedPath}
          </div>
          <CodeMirror
            value={SAMPLE_SOURCE}
            height="280px"
            readOnly
            editable={false}
            extensions={[javascript({ jsx: true, typescript: true })]}
            basicSetup={{
              lineNumbers: true,
              foldGutter: false,
              highlightActiveLine: false,
              autocompletion: false,
            }}
          />
        </div>
      </div>
      <div className="rounded-xl border border-dashed border-border px-3 py-2 text-xs leading-relaxed text-muted-foreground">
        文件树 / 只读代码 / 版本 diff 占位。CodeMirror 已从首屏入口拆出，仅在打开本 tab 时加载。
      </div>
    </div>
  );
}
