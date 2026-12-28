import type { Extension } from "@codemirror/state";

import { languageForPath } from "@/lib/files";

/**
 * CodeMirror 6 language packs available in the project (ADR-0013).
 * Each language grammar is imported on demand so the FilesTab shell does not
 * pull every parser into one chunk (W3-02 performance).
 */
export async function loadEditorExtensions(path: string): Promise<Extension[]> {
  switch (languageForPath(path)) {
    case "tsx":
    case "ts": {
      const { javascript } = await import("@codemirror/lang-javascript");
      return [javascript({ jsx: true, typescript: true })];
    }
    case "jsx":
    case "js": {
      const { javascript } = await import("@codemirror/lang-javascript");
      return [javascript({ jsx: true, typescript: false })];
    }
    case "css":
    case "scss": {
      const { css } = await import("@codemirror/lang-css");
      return [css()];
    }
    case "md": {
      const { markdown } = await import("@codemirror/lang-markdown");
      return [markdown()];
    }
    default:
      return [];
  }
}
