import { useEffect, useRef } from "react";
import { MergeView } from "@codemirror/merge";
import { EditorState } from "@codemirror/state";
import { EditorView, lineNumbers } from "@codemirror/view";

import { editorExtensionsForPath } from "./editor-setup";

export interface DiffMergeViewProps {
  original: string;
  modified: string;
  path: string;
}

/**
 * `@codemirror/merge` two-way read-only merge view for version file diffs
 * (ADR-0013). Reverts/accepts are intentionally not exposed: files are read-only.
 */
export function DiffMergeView({ original, modified, path }: DiffMergeViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const parent = containerRef.current;
    if (!parent) return;
    const extensions = [
      lineNumbers(),
      EditorView.lineWrapping,
      EditorView.editable.of(false),
      EditorState.readOnly.of(true),
      ...editorExtensionsForPath(path),
    ];
    const view = new MergeView({
      a: { doc: original, extensions },
      b: { doc: modified, extensions },
      parent,
      gutter: true,
      highlightChanges: true,
      collapseUnchanged: { margin: 3, minSize: 4 },
    });
    return () => view.destroy();
  }, [original, modified, path]);

  return (
    <div
      ref={containerRef}
      data-testid="diff-merge-view"
      className="min-h-[280px] overflow-auto [&_.cm-editor]:text-xs [&_.cm-mergeView]:max-h-[420px] [&_.cm-mergeView]:overflow-auto"
    />
  );
}
