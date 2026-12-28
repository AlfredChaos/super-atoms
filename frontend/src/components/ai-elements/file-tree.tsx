// Adapted from shadcn/ui AI Elements — File Tree (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/file-tree
// Changes: no "use client"; accepts nodes/selection via props; compact
// VS Code-style rows with extension badges matching the prototype.
import { ChevronRightIcon, FolderIcon } from "lucide-react"

import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"

export type FileNode =
  | { type: "file"; name: string; path: string }
  | { type: "folder"; name: string; path: string; children: FileNode[] }

const EXT_TONES: Record<string, string> = {
  TSX: "text-[#2E6FD8]",
  TS: "text-[#2E6FD8]",
  JSX: "text-[#2E6FD8]",
  JS: "text-[#855800]",
  CSS: "text-[#7A5AF8]",
  HTML: "text-[#B04619]",
  JSON: "text-[#855800]",
  MD: "text-[#2A6E52]",
}

function extensionBadge(name: string): string {
  const dot = name.lastIndexOf(".")
  if (dot <= 0) return "TXT"
  return name.slice(dot + 1).toUpperCase().slice(0, 4)
}

function FileTreeNode({
  node,
  selected,
  onSelect,
}: {
  node: FileNode
  selected: string
  onSelect: (path: string) => void
}) {
  switch (node.type) {
    case "folder":
      return (
        <Collapsible
          defaultOpen
          className="group/folder"
          data-path={node.path}
        >
          <CollapsibleTrigger asChild>
            <button
              type="button"
              className="flex w-full items-center gap-1 rounded-md px-1.5 py-1 text-left text-[11.5px] text-body transition-colors hover:bg-black/5 hover:text-foreground"
            >
              <ChevronRightIcon className="size-3 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/folder:rotate-90" />
              <FolderIcon className="size-3.5 shrink-0 text-[#C39A6B]" />
              <span className="truncate">{node.name}</span>
            </button>
          </CollapsibleTrigger>
          <CollapsibleContent className="overflow-hidden">
            <div className="ml-3 flex flex-col gap-px">
              {node.children.map((child) => (
                <FileTreeNode
                  key={child.path}
                  node={child}
                  selected={selected}
                  onSelect={onSelect}
                />
              ))}
            </div>
          </CollapsibleContent>
        </Collapsible>
      )
    case "file": {
      const ext = extensionBadge(node.name)
      const active = selected === node.path
      return (
        <button
          type="button"
          className={`flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-[11.5px] transition-colors ${
            active
              ? "bg-secondary font-semibold text-foreground"
              : "text-body hover:bg-black/5 hover:text-foreground"
          }`}
          aria-current={active ? "true" : undefined}
          data-path={node.path}
          onClick={() => onSelect(node.path)}
        >
          <span
            className={`w-[22px] shrink-0 text-center font-mono text-[7.5px] font-semibold tracking-[0.02em] ${
              EXT_TONES[ext] ?? "text-muted-foreground"
            }`}
            aria-hidden="true"
          >
            {ext}
          </span>
          <span className="truncate">{node.name}</span>
        </button>
      )
    }
    default: {
      const unreachable: never = node
      return unreachable
    }
  }
}

export function FileTree({
  nodes,
  selectedPath,
  onSelect,
  className,
}: {
  nodes: FileNode[]
  selectedPath: string
  onSelect: (path: string) => void
  className?: string
}) {
  return (
    <div
      role="tree"
      aria-label="文件"
      className={`flex w-full flex-col gap-px text-sm ${className ?? ""}`}
    >
      {nodes.map((node) => (
        <FileTreeNode
          key={node.path}
          node={node}
          selected={selectedPath}
          onSelect={onSelect}
        />
      ))}
    </div>
  )
}
