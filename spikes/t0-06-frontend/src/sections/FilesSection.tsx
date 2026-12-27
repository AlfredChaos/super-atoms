import { FileViewer } from "@/components/FileViewer"

export function FilesSection() {
  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-xl border bg-card p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">文件查看与 Diff（CodeMirror 6 + @codemirror/merge）</h2>
          <span className="text-xs text-muted-foreground">
            @uiw/react-codemirror@4.25.16 · @codemirror/merge@6.13.0
          </span>
        </div>
        <FileViewer />
      </section>
    </div>
  )
}
