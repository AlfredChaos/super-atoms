import { css } from "@codemirror/lang-css";
import { javascript } from "@codemirror/lang-javascript";
import { markdown } from "@codemirror/lang-markdown";
import type { Extension } from "@codemirror/state";

import { languageForPath } from "@/lib/files";

/** CodeMirror 6 language packs available in the project (ADR-0013). */
export function editorExtensionsForPath(path: string): Extension[] {
  switch (languageForPath(path)) {
    case "tsx":
    case "ts":
      return [javascript({ jsx: true, typescript: true })];
    case "jsx":
    case "js":
      return [javascript({ jsx: true, typescript: false })];
    case "css":
    case "scss":
      return [css()];
    case "md":
      return [markdown()];
    default:
      return [];
  }
}
