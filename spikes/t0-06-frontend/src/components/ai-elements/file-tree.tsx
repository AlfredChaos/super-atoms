// Adapted from shadcn/ui AI Elements — File Tree (radix), MIT License.
// Source: https://ui.shadcn.com/docs/ai-elements/radix/file-tree
// Changes: no "use client"; accepts nodes/selection via props.
import { ChevronRightIcon, FileIcon, FolderIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"

export type FileNode =
  | { type: "file"; name: string; path: string }
  | { type: "folder"; name: string; path: string; children: FileNode[] }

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
            <Button
              variant="ghost"
              size="sm"
              className="w-full justify-start font-normal aria-expanded:bg-transparent aria-expanded:hover:bg-muted dark:aria-expanded:hover:bg-muted/50"
            >
              <ChevronRightIcon className="transition-transform group-data-[state=open]/folder:rotate-90" />
              <FolderIcon />
              {node.name}
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent>
            <div className="ml-4 flex flex-col">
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
    case "file":
      return (
        <Button
          variant="ghost"
          size="sm"
          className={`w-full justify-start font-normal ${
            selected === node.path ? "bg-accent text-accent-foreground" : ""
          }`}
          aria-current={selected === node.path ? "true" : undefined}
          onClick={() => onSelect(node.path)}
        >
          <FileIcon />
          {node.name}
        </Button>
      )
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
    <div className={`flex w-full flex-col text-sm ${className ?? ""}`}>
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
