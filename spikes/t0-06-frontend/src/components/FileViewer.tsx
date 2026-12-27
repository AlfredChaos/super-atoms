import { useEffect, useMemo, useRef, useState } from "react"
import CodeMirror from "@uiw/react-codemirror"
import { javascript } from "@codemirror/lang-javascript"
import { markdown } from "@codemirror/lang-markdown"
import { css } from "@codemirror/lang-css"
import { MergeView } from "@codemirror/merge"
import { EditorState, type Extension } from "@codemirror/state"
import { EditorView } from "@codemirror/view"

import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { DEMO_CODE_FILES, type DemoCodeFile } from "@/lib/demo-data"

function languageExtension(language: DemoCodeFile["language"]): Extension {
  switch (language) {
    case "tsx":
      return javascript({ jsx: true, typescript: true })
    case "css":
      return css()
    case "markdown":
      return markdown()
    default:
      return []
  }
}

export function FileViewer() {
  const [filePath, setFilePath] = useState(DEMO_CODE_FILES[0].path)
  const [mode, setMode] = useState<"read" | "diff">("read")
  const file = useMemo(
    () => DEMO_CODE_FILES.find((item) => item.path === filePath) ?? DEMO_CODE_FILES[0],
    [filePath],
  )
  const mergeHostRef = useRef<HTMLDivElement>(null)
  const [chunkCount, setChunkCount] = useState<number | null>(null)
  const language = useMemo(() => languageExtension(file.language), [file.language])

  useEffect(() => {
    if (mode !== "diff") return
    const host = mergeHostRef.current
    if (!host) return
    host.replaceChildren()
    const readOnlyExtensions = [language, EditorState.readOnly.of(true), EditorView.editable.of(false)]
    const view = new MergeView({
      a: { doc: file.previous, extensions: readOnlyExtensions },
      b: { doc: file.current, extensions: readOnlyExtensions },
      parent: host,
      highlightChanges: true,
      gutter: true,
      collapseUnchanged: { margin: 2, minSize: 4 },
    })
    setChunkCount(view.chunks.length)
    return () => {
      view.destroy()
      host.replaceChildren()
    }
  }, [mode, file, language])

  const lineCount = file.current.split("\n").length

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        {DEMO_CODE_FILES.map((item) => (
          <Button
            key={item.path}
            size="sm"
            variant={item.path === file.path ? "secondary" : "ghost"}
            onClick={() => setFilePath(item.path)}
          >
            {item.path}
          </Button>
        ))}
        <div className="ml-auto flex items-center gap-2">
          <Button
            size="sm"
            variant={mode === "read" ? "default" : "outline"}
            onClick={() => setMode("read")}
          >
            只读查看
          </Button>
          <Button
            size="sm"
            variant={mode === "diff" ? "default" : "outline"}
            onClick={() => setMode("diff")}
          >
            Diff v1 → v2
          </Button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="flex items-center gap-2 border-b px-3 py-1.5 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{file.path}</span>
          <Badge variant="outline">{file.language}</Badge>
          <Badge variant="outline">只读</Badge>
          {mode === "diff" && chunkCount !== null && (
            <Badge variant="secondary">{chunkCount} 处差异</Badge>
          )}
          <span className="ml-auto tabular-nums">
            {mode === "read" ? `CodeMirror 6 · ${lineCount} 行` : `@codemirror/merge · ${lineCount} 行`}
          </span>
        </div>

        {mode === "read" ? (
          <CodeMirror
            value={file.current}
            readOnly
            editable={false}
            height="360px"
            extensions={[language]}
            basicSetup={{
              lineNumbers: true,
              foldGutter: false,
              highlightActiveLine: false,
              highlightActiveLineGutter: false,
              autocompletion: false,
              allowMultipleSelections: false,
            }}
            className="text-[12.5px]"
          />
        ) : (
          <div className="cm-merge-demo" ref={mergeHostRef} />
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        文件 tab 保持只读：CodeMirror 6 渲染单个文件；@codemirror/merge 的 MergeView 渲染 v1→v2
        并高亮变更块（两侧均只读，关闭 revertControls）。
      </p>
    </div>
  )
}
