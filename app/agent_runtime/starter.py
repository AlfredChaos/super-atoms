# ruff: noqa: RUF001 - Chinese starter copy keeps its native punctuation.
"""Nova Vite + React + TypeScript starter baseline.

Files match the builder-sandbox frozen constraints (docs/api/11 §4.2):
dependencies are inside the sandbox whitelist, there are no scripts or
external URLs, ``package.json`` scripts mirror the sandbox rewrite, and the
tsconfig layout supports ``tsc -b && vite build`` offline.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.agent_runtime.tools import normalize_relative_path

# Frozen sandbox dependency whitelist (docs/api/11 §4.2).
SANDBOX_ALLOWED_DEPENDENCIES: frozenset[str] = frozenset(
    {
        "react",
        "react-dom",
        "vite",
        "@vitejs/plugin-react",
        "typescript",
        "@types/react",
        "@types/react-dom",
        "@types/node",
        "tailwindcss",
        "@tailwindcss/vite",
        "postcss",
        "autoprefixer",
        "lucide-react",
        "clsx",
    }
)

PACKAGE_JSON: dict[str, Any] = {
    "name": "super-atoms-starter",
    "private": True,
    "version": "0.0.0",
    "type": "module",
    "scripts": {
        "dev": "vite",
        "build": "tsc -b && vite build",
        "preview": "vite preview",
    },
    "dependencies": {
        "react": "^19.3.1",
        "react-dom": "^19.3.1",
    },
    "devDependencies": {
        "@types/node": "^26.6.12",
        "@types/react": "^19.3.4",
        "@types/react-dom": "^19.3.0",
        "@vitejs/plugin-react": "^6.3.1",
        "typescript": "~7.1.2",
        "vite": "^8.4.5",
    },
}

INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Super Atoms App</title>
  </head>
  <body>
    <div id="root"></div>
    <!-- /sdk.js is served by the platform host: do not create public/sdk.js or
         define window.atomsdb yourself. API (key/value):
         await window.atomsdb.set("bookings:" + id, row)
         const rows = await window.atomsdb.list("bookings:") -->
    <script src="/sdk.js"></script>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
"""

MAIN_TSX = """import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
"""

APP_TSX = """function App() {
  return (
    <main className="app">
      <h1>Super Atoms App</h1>
      <p>在聊天里描述你想要的页面，Nova 会在草稿版本中实现它。</p>
    </main>
  )
}

export default App
"""

STYLES_CSS = """:root {
  color-scheme: light;
  font-family: system-ui, -apple-system, 'Segoe UI', sans-serif;
  background: #f7f3ec;
  color: #2b2620;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  min-height: 100vh;
}

.app {
  max-width: 720px;
  margin: 0 auto;
  padding: 48px 24px;
}

.app h1 {
  font-size: 32px;
  line-height: 1.2;
  margin: 0 0 12px;
}

.app p {
  font-size: 16px;
  line-height: 1.6;
  margin: 0;
}
"""

VITE_CONFIG_TS = """import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
})
"""

TSCONFIG_JSON = """{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ]
}
"""

TSCONFIG_APP_JSON = """{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.app.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023", "DOM"],
    "module": "esnext",
    "types": ["vite/client"],
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "react-jsx",
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src"]
}
"""

TSCONFIG_NODE_JSON = """{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.node.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023"],
    "types": ["node"],
    "skipLibCheck": true,
    "module": "nodenext",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["vite.config.ts"]
}
"""

VITE_ENV_D_TS = """/// <reference types="vite/client" />
"""

STARTER_FILES: dict[str, str] = {
    "package.json": json.dumps(PACKAGE_JSON, ensure_ascii=False, indent=2) + "\n",
    "index.html": INDEX_HTML,
    "src/main.tsx": MAIN_TSX,
    "src/App.tsx": APP_TSX,
    "src/styles.css": STYLES_CSS,
    "src/vite-env.d.ts": VITE_ENV_D_TS,
    "vite.config.ts": VITE_CONFIG_TS,
    "tsconfig.json": TSCONFIG_JSON,
    "tsconfig.app.json": TSCONFIG_APP_JSON,
    "tsconfig.node.json": TSCONFIG_NODE_JSON,
}


def starter_files() -> dict[str, str]:
    """Return a fresh copy of the starter file map."""
    return dict(STARTER_FILES)


def write_starter(root: str | Path, *, overwrite: bool = False) -> list[str]:
    """Safely write starter files inside ``root``; returns written relative paths."""
    base = Path(root)
    base.mkdir(parents=True, exist_ok=True)
    base = base.resolve()
    written: list[str] = []
    for raw_path, content in STARTER_FILES.items():
        relative = normalize_relative_path(raw_path)
        target = base.joinpath(*relative.split("/"))
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        if not parent.resolve().is_relative_to(base):
            raise ValueError("starter path escapes root")
        if target.is_symlink():
            raise ValueError("starter destination must not be a symlink")
        if target.exists() and not overwrite:
            raise FileExistsError(f"starter file already exists: {relative}")
        target.write_text(content, encoding="utf-8")
        written.append(relative)
    return written


def validate_starter_dependencies(manifest: Mapping[str, Any]) -> list[str]:
    """Return dependency names that fall outside the sandbox whitelist."""
    declared: set[str] = set()
    for key in (
        "dependencies",
        "devDependencies",
        "optionalDependencies",
        "peerDependencies",
    ):
        section = manifest.get(key) or {}
        if isinstance(section, Mapping):
            declared.update(str(name) for name in section)
    return sorted(name for name in declared if name not in SANDBOX_ALLOWED_DEPENDENCIES)
