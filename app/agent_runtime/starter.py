# ruff: noqa: RUF001 - Chinese starter copy keeps its native punctuation.
"""Nova Vite + React/Vue + TypeScript starter baseline.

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
from app.domain.profile import (
    ACTIVE_PROFILE,
    ALLOWED_DEPENDENCIES,
    DEFAULT_PROFILE_ID,
    ENTRY_FILE,
    VUE_PROFILE_ID,
    get_profile,
)

# Sandbox dependency whitelist from the single-source profile (ADR-0021).
SANDBOX_ALLOWED_DEPENDENCIES: frozenset[str] = ALLOWED_DEPENDENCIES


def _starter_package_json(profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    active = profile or ACTIVE_PROFILE
    manifest: dict[str, Any] = {
        "name": "super-atoms-starter",
        "private": True,
        "version": "0.0.0",
        "type": "module",
        "scripts": dict(active["build"]["scripts"]),
        "dependencies": {},
        "devDependencies": {},
    }
    for dep in active["deps"]["allow"]:
        starter = dep.get("starter")
        if not starter:
            continue
        manifest[starter["section"]][dep["name"]] = starter["range"]
    return manifest


PACKAGE_JSON: dict[str, Any] = _starter_package_json()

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
    ENTRY_FILE: INDEX_HTML,
    "src/main.tsx": MAIN_TSX,
    "src/App.tsx": APP_TSX,
    "src/styles.css": STYLES_CSS,
    "src/vite-env.d.ts": VITE_ENV_D_TS,
    "vite.config.ts": VITE_CONFIG_TS,
    "tsconfig.json": TSCONFIG_JSON,
    "tsconfig.app.json": TSCONFIG_APP_JSON,
    "tsconfig.node.json": TSCONFIG_NODE_JSON,
}

# L1 Vue 3 starter: SFC + @vitejs/plugin-vue + vue-tsc; same sandbox contract
# (whitelist deps, /sdk.js in index.html, no React imports).
VUE_PACKAGE_JSON: dict[str, Any] = _starter_package_json(get_profile(VUE_PROFILE_ID))

VUE_INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Super Atoms App</title>
  </head>
  <body>
    <div id="app"></div>
    <!-- /sdk.js is served by the platform host: do not create public/sdk.js or
         define window.atomsdb yourself. API (key/value):
         await window.atomsdb.set("todos:" + id, row)
         const rows = await window.atomsdb.list("todos:") -->
    <script src="/sdk.js"></script>
    <script type="module" src="/src/main.ts"></script>
  </body>
</html>
"""

VUE_MAIN_TS = """import { createApp } from 'vue'
import App from './App.vue'
import './styles.css'

createApp(App).mount('#app')
"""

VUE_APP_VUE = """<script setup lang="ts">
import { ref } from 'vue'

const count = ref(0)
</script>

<template>
  <main class="app">
    <h1>Super Atoms App</h1>
    <p>在聊天里描述你想要的页面，Nova 会在草稿版本中实现它。</p>
    <button type="button" @click="count += 1">点击次数：{{ count }}</button>
  </main>
</template>
"""

VUE_VITE_CONFIG_TS = """import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [vue()],
})
"""

VUE_TSCONFIG_APP_JSON = """{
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
    "jsx": "preserve",
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src/**/*.ts", "src/**/*.vue"]
}
"""

VUE_STARTER_FILES: dict[str, str] = {
    "package.json": json.dumps(VUE_PACKAGE_JSON, ensure_ascii=False, indent=2) + "\n",
    ENTRY_FILE: VUE_INDEX_HTML,
    "src/main.ts": VUE_MAIN_TS,
    "src/App.vue": VUE_APP_VUE,
    "src/styles.css": STYLES_CSS,
    "src/vite-env.d.ts": VITE_ENV_D_TS,
    "vite.config.ts": VUE_VITE_CONFIG_TS,
    "tsconfig.json": TSCONFIG_JSON,
    "tsconfig.app.json": VUE_TSCONFIG_APP_JSON,
    "tsconfig.node.json": TSCONFIG_NODE_JSON,
}

# L0 pure-static starter: no package.json, no TypeScript, no build step. All
# references are local relative paths so dist copying and offline verify work.
STATIC_INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Super Atoms App</title>
    <link rel="stylesheet" href="./styles.css" />
  </head>
  <body>
    <main id="app">
      <h1>Super Atoms App</h1>
      <p>这是一个纯静态 HTML/CSS/JS 应用；在聊天里描述你要实现的功能，Nova 会补全它。</p>
    </main>
    <!-- /sdk.js 由平台宿主提供：不要创建 public/sdk.js 或自己定义 window.atomsdb。
         可按需使用 localStorage，或通过 /sdk.js 使用 window.atomsdb 键值存储：
         await window.atomsdb.set("todos:1", row)
         const rows = await window.atomsdb.list("todos:") -->
    <script src="/sdk.js"></script>
    <script type="module" src="./app.js"></script>
  </body>
</html>
"""

STATIC_STYLES_CSS = """:root {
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

#app {
  max-width: 720px;
  margin: 0 auto;
  padding: 48px 24px;
}

#app h1 {
  font-size: 32px;
  line-height: 1.2;
  margin: 0 0 12px;
}

#app p {
  font-size: 16px;
  line-height: 1.6;
  margin: 0;
}
"""

STATIC_APP_JS = """// 纯静态脚本：可用 localStorage 或 window.atomsdb（/sdk.js）读写数据。
document.documentElement.dataset.ready = 'true'
"""

STATIC_STARTER_FILES: dict[str, str] = {
    ENTRY_FILE: STATIC_INDEX_HTML,
    "styles.css": STATIC_STYLES_CSS,
    "app.js": STATIC_APP_JS,
}


def starter_files(profile_id: str = DEFAULT_PROFILE_ID) -> dict[str, str]:
    """Return a fresh copy of the starter file map for ``profile_id``."""
    profile = get_profile(profile_id)
    if profile["build"]["kind"] == "static":
        return dict(STATIC_STARTER_FILES)
    if profile["id"] == VUE_PROFILE_ID:
        return dict(VUE_STARTER_FILES)
    return dict(STARTER_FILES)


def write_starter(
    root: str | Path, *, overwrite: bool = False, profile_id: str = DEFAULT_PROFILE_ID
) -> list[str]:
    """Safely write starter files inside ``root``; returns written relative paths."""
    base = Path(root)
    base.mkdir(parents=True, exist_ok=True)
    base = base.resolve()
    written: list[str] = []
    for raw_path, content in starter_files(profile_id).items():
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


def validate_starter_dependencies(
    manifest: Mapping[str, Any], *, profile_id: str = DEFAULT_PROFILE_ID
) -> list[str]:
    """Return dependency names that fall outside the profile's sandbox whitelist."""
    profile = get_profile(profile_id)
    allowed = {dep["name"] for dep in profile["deps"]["allow"]}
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
    return sorted(name for name in declared if name not in allowed)
