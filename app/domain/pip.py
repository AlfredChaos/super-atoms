# ruff: noqa: RUF001 - Chinese UI/evidence copy keeps its native punctuation.
"""Pip verification: deterministic hard rules + LLM judge aggregation (S1-05).

Pure domain logic (no DB, no runtime imports: ``app.domain`` must not import
``app.agent_runtime``/``app.worker``). Hard rules always run first and a hard
failure can never be overturned by the LLM judge. ``combine_assessment``
merges both into the version ``eval_detail`` / ``eval_score`` shape.

Frozen limits mirror ``docs/api/11-internal-sandbox.md`` §4.2.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from app.domain.profile import ACTIVE_PROFILE as ACTIVE_PROFILE
from app.domain.profile import ALLOWED_DEPENDENCIES as ALLOWED_DEPENDENCIES
from app.domain.profile import DIST_LIMITS as DIST_LIMITS
from app.domain.profile import ENTRY_FILE as ENTRY_FILE
from app.domain.profile import MAX_SOURCE_FILE_BYTES as MAX_SOURCE_FILE_BYTES
from app.domain.profile import SOURCE_LIMITS as SOURCE_LIMITS
from app.domain.profile import (
    SpecifierError,
    dependency_policies,
    get_profile,
    profile_for_files,
    specifier_covers,
)

MAX_PATH_LENGTH = 240

FORBIDDEN_MANIFEST_KEYS = (
    "workspaces",
    "overrides",
    "resolutions",
    "bundleDependencies",
    "bundledDependencies",
)
DEPENDENCY_SECTIONS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)
FORBIDDEN_SCRIPTS = frozenset(
    {
        "preinstall",
        "install",
        "postinstall",
        "prepare",
        "prepublish",
        "prepublishOnly",
        "prepack",
        "postpack",
        "preversion",
        "postversion",
    }
)
DANGEROUS_SCRIPT_TOKENS = (
    "rm -rf",
    "curl ",
    "wget ",
    "http://",
    "https://",
    "node -e",
    "bash -c",
    "sh -c",
    "chmod ",
    "sudo ",
    "eval(",
    "> /",
    "| sh",
    "| bash",
)
_SDK_SCRIPT_RE = re.compile(
    r"<script\b[^>]*\bsrc\s*=\s*[\"'](?:\.?/)?sdk\.js[\"'][^>]*>", re.IGNORECASE
)
_ATOMSDB_METHODS = ("get", "set", "remove", "list", "batch")
_ATOMSDB_TARGET = r"(?:window\s*(?:\?\.|\.)\s*)?atomsdb"
_ATOMSDB_CALL_RE = re.compile(
    rf"{_ATOMSDB_TARGET}\s*(?:\?\.|\.)\s*(get|set|remove|list|batch)\s*\("
)
_ATOMSDB_ALIAS_RE = re.compile(
    rf"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=;\n]+)?=\s*{_ATOMSDB_TARGET}(?![\w$])"
)
_ATOMSDB_DESTRUCTURE_RE = re.compile(
    rf"\b(?:const|let|var)\s*\{{([^{{}}]*)\}}\s*(?::[^=;\n]+)?=\s*{_ATOMSDB_TARGET}(?![\w$])"
)
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_$][\w$]*$")

DEFAULT_CHECKLIST: tuple[str, ...] = (
    "页面实现了用户任务描述的核心功能与内容",
    "界面完整可用，标题与正文清晰且无运行时报错",
    "应用通过 window.atomsdb 真实读写数据，刷新后数据仍在",
)

DEFAULT_LIMITATIONS: list[str] = [
    "页面验证为 P0 加载/console/DOM 检查，未做交互冒烟与截图对比",
    "LLM 清单 judge 基于版本文件摘要与构建/验证证据判断，未执行真实浏览器交互",
    "assets=[]，P0 生成应用不包含二进制资产烘焙",
]

L0_DEFAULT_CHECKLIST: tuple[str, ...] = (
    "页面实现了用户任务描述的核心功能与内容",
    "界面完整可用，标题与正文清晰且无运行时报错",
    "应用为纯静态 HTML/CSS/JS，交互与数据持久化可用（localStorage 或 /sdk.js atomsdb 均可）",
)

PWA_DEFAULT_CHECKLIST: tuple[str, ...] = (
    "页面实现了用户任务描述的核心功能与内容",
    "界面完整可用，标题与正文清晰且无运行时报错",
    "应用可安装到主屏（manifest 字段与图标完整）并支持离线访问（service worker 离线壳可用）",
)

_SW_REGISTER_RE = re.compile(
    r"""serviceWorker\s*\.\s*register\s*\(\s*['"]([^'"]+)['"]""", re.IGNORECASE
)

_L0_FORBIDDEN_EXTENSIONS = frozenset(
    {
        ".py", ".pyw", ".rb", ".php", ".go", ".rs", ".java", ".kt", ".kts", ".cs",
        ".c", ".cc", ".cpp", ".h", ".hpp", ".sh", ".bash", ".sql",
        ".ts", ".tsx", ".jsx", ".mts", ".cts", ".vue", ".svelte",
    }
)
_L0_FORBIDDEN_NAMES = frozenset(
    {
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "requirements.txt",
        "pyproject.toml", "pipfile", "pipfile.lock", "poetry.lock", "dockerfile",
        "docker-compose.yml", "vercel.json", "netlify.toml",
    }
)
_L0_BACKEND_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:from|import)\s+fastapi\b|\bFastAPI\s*\("), "FastAPI"),
    (re.compile(r"\b(?:from|import)\s+flask\b|\bFlask\s*\("), "Flask"),
    (re.compile(r"\b(?:from|import)\s+django\b"), "Django"),
    (
        re.compile(
            r"\brequire\s*\(\s*['\"]express['\"]\s*\)|\bfrom\s+['\"]express['\"]|\bexpress\s*\("
        ),
        "Express",
    ),
    (re.compile(r"\bcreateServer\s*\("), "Node HTTP 服务"),
    (
        re.compile(r"\bgetServerSideProps\b|\bgetStaticProps\b|\bnuxt\b|\bsveltekit\b", re.I),
        "SSR 框架",
    ),
    (
        re.compile(r"\bfetch\s*\(\s*['\"`]/api/|\baxios\.(?:get|post|put|delete|patch)\s*\("),
        "后端 API 调用",
    ),
    (re.compile(r"\b(?:app|server)\.listen\s*\("), "服务端监听"),
)


def _l0_incompatible_problems(
    files: dict[str, str], *, profile_label: str = "L0 纯静态档位"
) -> list[str]:
    problems: list[str] = []
    for path, content in files.items():
        pure = PurePosixPath(path)
        name = pure.name.lower()
        suffix = pure.suffix.lower()
        if name in _L0_FORBIDDEN_NAMES:
            problems.append(f"{path}：{profile_label}不支持 npm 锁文件或服务端/构建配置")
            continue
        if suffix in _L0_FORBIDDEN_EXTENSIONS:
            problems.append(f"{path}：{profile_label}只支持 HTML/CSS/JS，不支持 {suffix} 文件")
            continue
        for pattern, label in _L0_BACKEND_PATTERNS:
            if pattern.search(content):
                problems.append(f"{path}：检测到 {label} 后端/SSR 代码")
                break
    return problems


def _pwa_asset_path(src: Any) -> str | None:
    if not isinstance(src, str):
        return None
    value = src.strip().lstrip("/").removeprefix("./")
    if not value or ".." in value or "\\" in value or value.startswith("."):
        return None
    return value


def _pwa_problems(
    profile: Mapping[str, Any], files: Mapping[str, str], dist_paths: set[str]
) -> list[str]:
    pwa = profile["pwa"]
    raw = files.get(str(pwa["manifest"]))
    errors: list[str] = []
    manifest: Any = None
    if raw is None:
        errors.append(f"缺少 {pwa['manifest']}")
    else:
        try:
            manifest = json.loads(raw)
        except (TypeError, ValueError):
            errors.append("manifest 不是合法 JSON")
    if manifest is not None and not isinstance(manifest, dict):
        errors.append("manifest 顶层必须是对象")
        manifest = None
    if manifest is not None:
        for field in ("name", "short_name", "start_url"):
            if not str(manifest.get(field) or "").strip():
                errors.append(f"manifest 缺少 {field}")
        icons = manifest.get("icons") if isinstance(manifest.get("icons"), list) else []
        for icon in pwa["icons"]:
            match = (x for x in icons if isinstance(x, dict)
                     and _pwa_asset_path(x.get("src")) == icon["src"])
            item = next(match, None)
            if item is None:
                errors.append(f"manifest.icons 缺少 {icon['src']}")
            elif (item.get("sizes") != icon["sizes"] or item.get("type") != "image/png"
                  or str(item.get("purpose") or "any") != icon["purpose"]):
                errors.append(f"manifest.icons {icon['src']} 的 sizes/type/purpose 不正确")
    registered = any(
        _pwa_asset_path(m.group(1)) == pwa["service_worker"]
        for path, content in files.items() if path.endswith((".js", ".html", ".mjs"))
        for m in _SW_REGISTER_RE.finditer(content)
    )
    if not registered:
        errors.append(f'源码未找到 serviceWorker.register("./{pwa["service_worker"]}") 注册')
    for icon in pwa["icons"]:
        if icon["src"] not in dist_paths:
            errors.append(f'产物缺少 PWA 图标 {icon["src"]}（由构建按 profile.pwa.icons 生成）')
    return errors


def is_safe_relative_path(path: Any) -> bool:
    """Validate a normalized, relative draft/dist path (docs/api/11 §4.2)."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_LENGTH:
        return False
    if "\\" in path or "\x00" in path:
        return False
    if any(ord(char) < 32 for char in path):
        return False
    if path.startswith("/") or path.startswith("~"):
        return False
    for part in path.split("/"):
        if part in ("", ".", ".."):
            return False
        if part.startswith("."):
            return False
        if part.lower() in ("node_modules", "dist", ".git"):
            return False
    return True


def _truncate(value: Any, limit: int = 500) -> str:
    return str(value or "")[:limit]


def parse_manifest(
    files: dict[str, str], *, profile: Mapping[str, Any] | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate ``package.json`` against the active profile; returns ``(manifest, error)``."""
    raw = files.get("package.json")
    if not isinstance(raw, str):
        return None, "缺少 package.json"
    try:
        manifest = json.loads(raw)
    except ValueError as exc:
        return None, f"package.json 不是合法 JSON：{exc}"
    if not isinstance(manifest, dict):
        return None, "package.json 顶层必须是对象"
    active_profile = profile if profile is not None else profile_for_files(files)
    policies = dependency_policies(active_profile)
    errors: list[str] = []
    for key in FORBIDDEN_MANIFEST_KEYS:
        if key in manifest:
            errors.append(f"包含禁止字段 {key}")
    for section in DEPENDENCY_SECTIONS:
        deps = manifest.get(section)
        if deps is None:
            continue
        if not isinstance(deps, dict):
            errors.append(f"{section} 必须是对象")
            continue
        for name, spec in deps.items():
            policy = policies.get(name)
            if policy is None:
                errors.append(f"依赖不在白名单：{name}")
                continue
            if not isinstance(spec, str):
                errors.append(f"依赖版本不合法：{name}")
                continue
            try:
                covered = specifier_covers(spec, policy["pinned"])
            except SpecifierError as exc:
                if exc.reason == "prerelease_not_supported":
                    errors.append(f"依赖版本不支持预发布：{name}@{spec.strip()}")
                else:
                    errors.append(f"依赖版本不合法：{name}")
                continue
            if not covered:
                cached = policy["pinned"]
                errors.append(
                    f"依赖版本未被离线缓存覆盖：{name}@{spec.strip()}"
                    f"（缓存版本 {name}@{cached}，建议 {name}@{cached}）"
                )
    scripts = manifest.get("scripts")
    if scripts is not None:
        if not isinstance(scripts, dict):
            errors.append("scripts 必须是对象")
        else:
            for name, command in scripts.items():
                if name in FORBIDDEN_SCRIPTS:
                    errors.append(f"包含危险脚本：{name}")
                if not isinstance(command, str):
                    errors.append(f"脚本 {name} 必须是字符串")
                    continue
                lowered = command.lower()
                if any(token in lowered for token in DANGEROUS_SCRIPT_TOKENS):
                    errors.append(f"脚本 {name} 含危险命令")
    if errors:
        return manifest, "；".join(errors[:8])
    return manifest, None


def _mask_non_code(text: str) -> str:
    """Blank out comments and string literal contents while keeping newlines."""
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if char == "/" and nxt == "/":
            while index < length and text[index] != "\n":
                out.append(" ")
                index += 1
            continue
        if char == "/" and nxt == "*":
            out.append("  ")
            index += 2
            while index < length and not (
                text[index] == "*" and index + 1 < length and text[index + 1] == "/"
            ):
                out.append("\n" if text[index] == "\n" else " ")
                index += 1
            if index < length:
                out.append("  ")
                index += 2
            continue
        if text.startswith("<!--", index):
            while index < length and not text.startswith("-->", index):
                out.append("\n" if text[index] == "\n" else " ")
                index += 1
            if index < length:
                out.append("   ")
                index += 3
            continue
        if char in ("'", '"', "`"):
            quote = char
            out.append(quote)
            index += 1
            while index < length:
                current = text[index]
                if current == "\\" and index + 1 < length:
                    out.append("\n" if text[index + 1] == "\n" else "  ")
                    index += 2
                    continue
                if current == quote:
                    out.append(quote)
                    index += 1
                    break
                if current == "\n":
                    out.append("\n")
                    index += 1
                    if quote in ("'", '"'):
                        break
                    continue
                out.append(" ")
                index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _destructured_atomsdb_methods(members: str) -> list[tuple[str, str]]:
    """Map ``{ get, set: write }`` members to ``(sdk_method, local_name)`` pairs."""
    pairs: list[tuple[str, str]] = []
    for raw in members.split(","):
        item = raw.split("=", 1)[0].strip()
        if not item or item.startswith("..."):
            continue
        if ":" in item:
            source_name, local_name = (part.strip() for part in item.split(":", 1))
        else:
            source_name = local_name = item
        if source_name in _ATOMSDB_METHODS and _IDENTIFIER_RE.match(local_name):
            pairs.append((source_name, local_name))
    return pairs


def find_real_atomsdb_calls(text: str) -> list[str]:
    """Return atomsdb method names called in real code (not comments/strings).

    Recognizes direct calls (``window.atomsdb.set(...)``/``atomsdb.set(...)``),
    optional chaining (``window.atomsdb?.get(...)``), local aliases
    (``const db = window.atomsdb; db.get(...)``) and destructured methods
    (``const { get, list } = window.atomsdb; get(...)``).
    """
    code = _mask_non_code(text)
    hits: list[tuple[int, str]] = []

    for match in _ATOMSDB_CALL_RE.finditer(code):
        hits.append((match.start(), match.group(1)))

    aliases: set[str] = set()
    for match in _ATOMSDB_ALIAS_RE.finditer(code):
        aliases.add(match.group(1))
    for alias in aliases:
        pattern = re.compile(
            rf"\b{re.escape(alias)}\s*(?:\?\.|\.)\s*(get|set|remove|list|batch)\s*\("
        )
        for match in pattern.finditer(code):
            hits.append((match.start(), match.group(1)))

    for match in _ATOMSDB_DESTRUCTURE_RE.finditer(code):
        for method, local_name in _destructured_atomsdb_methods(match.group(1)):
            pattern = re.compile(rf"(?<![\w$.]){re.escape(local_name)}\s*\(")
            for call in pattern.finditer(code):
                hits.append((call.start(), method))

    hits.sort(key=lambda item: item[0])
    return [method for _, method in hits]


def _normalize_pwa_report(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    errors_raw = raw.get("errors")
    return {
        "ok": raw.get("ok") is True,
        "errors": (
            [str(item)[:500] for item in errors_raw[:20]]
            if isinstance(errors_raw, list)
            else []
        ),
    }


def _normalize_verify(
    verify: Any,
) -> tuple[
    list[Any], list[Any], list[Any], dict[str, str] | None, dict[str, Any] | None
]:
    if not isinstance(verify, dict):
        return [], [], [], None, None
    console = verify.get("console_errors")
    pages = verify.get("page_errors")
    failed = verify.get("failed_requests")
    dom_raw = verify.get("dom")
    dom = None
    if isinstance(dom_raw, dict):
        dom = {
            "title": _truncate(dom_raw.get("title"), 200),
            "text_excerpt": _truncate(dom_raw.get("text_excerpt"), 500),
        }
    return (
        list(console) if isinstance(console, list) else [],
        list(pages) if isinstance(pages, list) else [],
        list(failed) if isinstance(failed, list) else [],
        dom,
        _normalize_pwa_report(verify.get("pwa")),
    )


def run_hard_rules(
    *,
    files: dict[str, str] | None,
    build: dict[str, Any] | None,
    artifact: dict[str, Any] | None,
    verify: dict[str, Any] | None,
    profile_id: str | None = None,
) -> dict[str, Any]:
    """Run deterministic hard rules over source/build/artifact/verify evidence."""
    file_map: dict[str, str] = {}
    if isinstance(files, dict):
        file_map = {str(k): v for k, v in files.items() if isinstance(v, str)}
    profile = get_profile(profile_id) if profile_id else profile_for_files(file_map)
    static_profile = profile["build"]["kind"] == "static"
    pwa = profile.get("pwa")
    is_pwa_profile = isinstance(pwa, dict)
    pwa_label = "L2 PWA 档位" if is_pwa_profile else "L0 纯静态档位"
    short_label = "L2 PWA" if is_pwa_profile else "L0"
    entry = str(profile["entry"])
    limits = profile["limits"]
    source_limits = {
        "max_files": int(limits["max_files"]),
        "max_source_bytes": int(limits["max_source_bytes"]),
    }
    dist_limits = {
        "max_dist_files": int(limits["max_dist_files"]),
        "max_dist_bytes": int(limits["max_dist_bytes"]),
    }
    max_source_file_bytes = int(limits["max_source_file_bytes"])
    failures: list[str] = []
    evidence: list[str] = []

    # --- manifest / static acceptance ------------------------------
    static_acceptance = profile["acceptance"]["static"]
    build_acceptance = profile["acceptance"]["build"]
    playwright_acceptance = profile["acceptance"]["playwright"]
    manifest_errors: list[str] = []
    for required_file in static_acceptance["required_files"]:
        if required_file not in file_map:
            if static_profile and required_file == entry:
                if is_pwa_profile:
                    manifest_errors.append(
                        f"缺少根目录 {required_file}：L2 PWA 档位请在项目根目录创建 "
                        f"{required_file}，并包含 manifest 链接与 service worker 注册。"
                    )
                else:
                    manifest_errors.append(
                        f"缺少根目录 {required_file}：请在项目根目录创建 {required_file}，"
                        "并用相对路径引用本地 CSS/JS（如 ./styles.css、./app.js）。"
                    )
            elif is_pwa_profile and required_file == pwa["manifest"]:
                manifest_errors.append(
                    f"缺少根目录 {required_file}：L2 PWA 档位需要合法的 PWA manifest"
                )
            elif is_pwa_profile and required_file == pwa["service_worker"]:
                manifest_errors.append(
                    f"缺少根目录 {required_file}：L2 PWA 档位需要用于离线壳的 service worker"
                )
            else:
                manifest_errors.append(f"缺少 {required_file}")
    if static_profile:
        if "package.json" in file_map:
            if is_pwa_profile:
                manifest_errors.append(
                    "L2 PWA 档位不支持 package.json 或 npm 依赖；请删除 package.json，"
                    "仅保留静态 PWA 文件（index.html、manifest.webmanifest、sw.js 与 icons/ 等）。"
                )
            else:
                manifest_errors.append(
                    "L0 纯静态档位不支持 package.json 或 npm 依赖；请删除 package.json，"
                    "仅保留 index.html、CSS/JS 与静态资源（可配 localStorage 或 /sdk.js）。"
                )
        for problem in _l0_incompatible_problems(file_map, profile_label=pwa_label):
            manifest_errors.append(
                f"{problem}；{short_label} 仅支持静态 HTML/CSS/JS，"
                "后端/API 或 SSR 需要更高档位，请删除服务端代码。"
            )
    else:
        _manifest, manifest_error = parse_manifest(file_map, profile=profile)
        if manifest_error:
            manifest_errors.append(manifest_error)
    manifest_ok = not manifest_errors
    if manifest_ok:
        if static_profile:
            if is_pwa_profile:
                evidence.append(
                    "static：静态 PWA 文件完整（HTML/CSS/JS、manifest 与 sw.js），"
                    "无 package.json、npm 依赖或后端代码"
                )
            else:
                evidence.append(
                    "static：纯静态 HTML/CSS/JS 完整，无 package.json、npm 依赖或后端代码"
                )
        else:
            evidence.append("manifest：package.json 合法、依赖在白名单内且无危险脚本")
    else:
        failures.extend(f"manifest：{item}" for item in manifest_errors)

    # --- source paths / limits ------------------------------------
    path_errors: list[str] = []
    for path in file_map:
        if not is_safe_relative_path(path):
            path_errors.append(
                f"非法路径 {path}：请使用规范化相对路径，"
                "禁止 ..、绝对路径、隐藏路径、node_modules/dist"
                if static_profile
                else f"非法路径 {path}"
            )
    paths_ok = not path_errors
    if path_errors:
        failures.extend(f"files：{item}" for item in path_errors[:8])
    source_bytes = 0
    too_large = False
    for content in file_map.values():
        size = len(content.encode("utf-8"))
        source_bytes += size
        if size > max_source_file_bytes:
            too_large = True
    source_limit_errors: list[str] = []
    if len(file_map) > source_limits["max_files"]:
        source_limit_errors.append(
            f"文件数 {len(file_map)} 超过上限 {source_limits['max_files']}"
            + ("；请删除不必要文件或合并 CSS/JS 资源" if static_profile else "")
        )
    if source_bytes > source_limits["max_source_bytes"]:
        source_limit_errors.append(
            f"源码总大小 {source_bytes} 超过上限 {source_limits['max_source_bytes']}"
            + ("；请精简静态资源" if static_profile else "")
        )
    if too_large:
        source_limit_errors.append(
            f"存在超过单个文件上限（{max_source_file_bytes} 字节）的文件；请拆分或压缩该文件"
            if static_profile
            else "存在超过 2MB 的单个文件"
        )
    source_limits_ok = not source_limit_errors
    if source_limits_ok:
        evidence.append(f"files：{len(file_map)} 个文件，源码 {source_bytes} 字节")
    else:
        failures.extend(f"files：{item}" for item in source_limit_errors)

    # --- build / artifact -----------------------------------------
    build_status = str((build or {}).get("status") or "")
    build_error = (build or {}).get("error")
    build_error_code = (
        str(build_error.get("code") or "") if isinstance(build_error, dict) else ""
    )
    build_passed = (
        build_status == "passed"
        and build_error_code != "verify_failed"
        and not (isinstance(build_error, dict) and bool(build_error))
    )
    if not build_passed:
        detail = ""
        if isinstance(build_error, dict):
            detail = f"（{build_error.get('code')}: {build_error.get('message')}）"
        failures.append(f"build：沙箱构建未通过{detail}")

    artifact_files = (artifact or {}).get("files")
    artifact_ok = (
        isinstance(artifact_files, list)
        and len(artifact_files) > 0
        and isinstance((artifact or {}).get("file_count"), int)
        and isinstance((artifact or {}).get("total_bytes"), int)
    )
    if not artifact_ok:
        failures.append("build：缺少构建产物 Artifact")

    dist_errors: list[str] = []
    dist_paths: set[str] = set()
    dist_bytes = 0
    if artifact_ok:
        assert isinstance(artifact_files, list)
        for item in artifact_files:
            if not isinstance(item, dict):
                dist_errors.append("产物条目格式非法")
                continue
            path = item.get("path")
            if not isinstance(path, str) or not is_safe_relative_path(path):
                dist_errors.append(f"非法产物路径 {path}")
                continue
            if path in dist_paths:
                dist_errors.append(f"重复产物路径 {path}")
                continue
            dist_paths.add(path)
            encoding = item.get("encoding")
            content = item.get("content")
            if encoding == "utf8" and isinstance(content, str):
                dist_bytes += len(content.encode("utf-8"))
            elif encoding == "base64" and isinstance(content, str):
                import base64
                import binascii

                try:
                    dist_bytes += len(base64.b64decode("".join(content.split()), validate=True))
                except (binascii.Error, ValueError):
                    dist_errors.append(f"产物 base64 非法：{path}")
            else:
                dist_errors.append(f"产物编码非法：{path}")
        output_dir = str(profile["build"]["output_dir"])
        required_dist = [
            item[len(output_dir) + 1 :] if item.startswith(f"{output_dir}/") else item
            for item in profile["build"]["required_output"]
        ]
        for required_path in required_dist:
            if required_path not in dist_paths:
                dist_errors.append(
                    f"产物缺少 {required_path}"
                    + (f"；请确认根目录存在 {entry}" if static_profile else "")
                )
        file_count = len(artifact_files)
        if build_acceptance["dist_limits"]:
            if file_count > dist_limits["max_dist_files"]:
                dist_errors.append(
                    f"产物文件数 {file_count} 超过上限 {dist_limits['max_dist_files']}"
                )
            if dist_bytes > dist_limits["max_dist_bytes"]:
                dist_errors.append(
                    f"产物总大小 {dist_bytes} 超过上限 {dist_limits['max_dist_bytes']}"
                )
            recorded_bytes = (artifact or {}).get("total_bytes")
            recorded_count = (artifact or {}).get("file_count")
            if (
                isinstance(recorded_bytes, int)
                and recorded_bytes > dist_limits["max_dist_bytes"]
            ):
                dist_errors.append("Artifact.total_bytes 超出限额")
            if (
                isinstance(recorded_count, int)
                and recorded_count > dist_limits["max_dist_files"]
            ):
                dist_errors.append("Artifact.file_count 超出限额")
    else:
        dist_errors.append("缺少产物，无法校验 dist")
    dist_ok = not dist_errors
    if dist_ok:
        evidence.append(
            f"build/dist：构建通过，产物 {len(dist_paths)} 个文件 {dist_bytes} 字节"
            f"且含 {entry}"
        )
    else:
        failures.extend(f"dist：{item}" for item in dist_errors[:8])

    pwa_errors = _pwa_problems(profile, file_map, dist_paths) if is_pwa_profile else []

    limits_ok = source_limits_ok and not any(
        "超出" in item or "超过" in item for item in dist_errors
    )

    # --- page verify ----------------------------------------------
    console, page_errors, failed_requests, dom, verify_pwa = _normalize_verify(verify)
    console_errors_ok = verify is None or not (
        playwright_acceptance["fail_on_console_errors"] and console
    )
    page_error_list_ok = verify is None or not (
        playwright_acceptance["fail_on_page_errors"] and page_errors
    )
    failed_requests_ok = verify is None or not (
        playwright_acceptance["fail_on_failed_requests"] and failed_requests
    )
    if verify is None:
        page_ok = False
        failures.append("page：缺少页面验证报告")
    else:
        dom_title = (dom or {}).get("title", "").strip()
        dom_text = (dom or {}).get("text_excerpt", "").strip()
        dom_ok = (
            bool(dom_title) and bool(dom_text)
            if playwright_acceptance["require_dom_content"]
            else True
        )
        page_ok = (
            console_errors_ok and page_error_list_ok and failed_requests_ok and dom_ok
        )
        if not console_errors_ok:
            failures.append(f"page：console_errors={len(console)}")
        if not page_error_list_ok:
            failures.append(f"page：page_errors={len(page_errors)}")
        if not failed_requests_ok:
            failures.append(f"page：failed_requests={len(failed_requests)}")
        if not dom_ok:
            failures.append(
                "page：DOM 标题或正文为空；请确认 index.html 的 <title> 与页面主体有可见内容"
                if static_profile
                else "page：DOM 标题或正文为空"
            )
        if page_ok:
            evidence.append(
                f"page：console_errors=0, page_errors=0, failed_requests=0, "
                f"title={_truncate(dom_title, 80)}"
            )

    verify_pwa_ok = True
    pwa_runtime_errors: list[str] = []
    if is_pwa_profile:
        verify_pwa_ok = bool(verify_pwa and verify_pwa.get("ok") is True)
        if verify_pwa is None:
            pwa_runtime_errors.append("缺少 PWA 页面验证报告")
        elif not verify_pwa_ok:
            raw_pwa_errors = verify_pwa.get("errors") or []
            pwa_runtime_errors.extend(
                raw_pwa_errors[:8] if raw_pwa_errors else ["PWA 页面验证未通过"]
            )
    pwa_ok = not pwa_errors and verify_pwa_ok
    if is_pwa_profile:
        if pwa_ok:
            evidence.append(
                "pwa：manifest 字段、图标、service worker 注册、产物图标与离线壳验证通过"
            )
        else:
            failures.extend(f"pwa：{item}" for item in pwa_errors[:8])
            failures.extend(f"pwa：{item}" for item in pwa_runtime_errors[:8])

    # --- atomsdb ---------------------------------------------------
    index_html = file_map.get(entry, "")
    sdk_script_ok = (not static_acceptance["sdk_script_in_index"]) or bool(
        _SDK_SCRIPT_RE.search(index_html)
    )
    atomsdb_calls: dict[str, int] = {}
    for content in file_map.values():
        for method in find_real_atomsdb_calls(content):
            atomsdb_calls[method] = atomsdb_calls.get(method, 0) + 1
    atomsdb_ok = (not static_acceptance["atomsdb_calls_required"]) or bool(atomsdb_calls)
    if not sdk_script_ok:
        failures.append(f"atomsdb：{entry} 未引入 /sdk.js")
    if not atomsdb_ok:
        failures.append("atomsdb：源码中未找到真实 window.atomsdb 读写调用")
    if sdk_script_ok and atomsdb_ok:
        if static_profile:
            evidence.append(
                f"atomsdb：{short_label} 未强制要求 /sdk.js；"
                + (
                    "调用 "
                    + ", ".join(
                        f"{name}×{count}"
                        for name, count in sorted(atomsdb_calls.items())
                    )
                    if atomsdb_calls
                    else "可使用 localStorage 或 /sdk.js"
                )
            )
        else:
            evidence.append(
                f"atomsdb：{entry} 引入 /sdk.js，调用 "
                + ", ".join(f"{name}×{count}" for name, count in sorted(atomsdb_calls.items()))
            )

    all_passed = bool(
        manifest_ok
        and paths_ok
        and source_limits_ok
        and build_passed
        and artifact_ok
        and dist_ok
        and page_ok
        and sdk_script_ok
        and atomsdb_ok
        and pwa_ok
    )
    hard_checks: dict[str, Any] = {
        "manifest_ok": manifest_ok,
        "paths_ok": paths_ok,
        "source_limits_ok": source_limits_ok,
        "limits_ok": limits_ok,
        "build_passed": build_passed,
        "artifact_ok": artifact_ok,
        "dist_ok": dist_ok,
        "console_errors": len(console),
        "page_errors": len(page_errors),
        "failed_requests": len(failed_requests),
        "page_ok": page_ok,
        "sdk_script_ok": sdk_script_ok,
        "atomsdb_ok": atomsdb_ok,
        "pwa_ok": pwa_ok,
        "verify_pwa_ok": verify_pwa_ok,
        "all_passed": all_passed,
    }

    def _result(flag: bool) -> str:
        return "pass" if flag else "fail"

    def _evidence(errors: list[str], ok_text: str) -> str:
        if not errors:
            return ok_text
        return "；".join(errors)[:500]

    if static_profile and is_pwa_profile:
        manifest_item = (
            f"static：PWA 文件完整（{entry}、manifest 与 service worker），"
            "无 package.json/npm 依赖且无后端/SSR 代码"
        )
    elif static_profile:
        manifest_item = f"static：{entry} 完整，无 package.json/npm 依赖且无后端/SSR 代码"
    else:
        manifest_item = f"manifest：package.json/{entry} 完整、依赖白名单且无危险脚本"
    if static_profile and is_pwa_profile:
        manifest_ok_text = "PWA 静态文件校验通过"
    elif static_profile:
        manifest_ok_text = "纯静态 HTML/CSS/JS 校验通过"
    else:
        manifest_ok_text = "manifest 校验通过"
    checks = [
        {
            "item": manifest_item,
            "result": _result(manifest_ok),
            "evidence": _evidence(manifest_errors, manifest_ok_text),
        },
        {
            "item": "files：路径安全、文件数与源码大小在限额内",
            "result": _result(paths_ok and source_limits_ok),
            "evidence": _evidence(
                path_errors + source_limit_errors,
                f"{len(file_map)} 个文件，共 {source_bytes} 字节",
            ),
        },
        {
            "item": "build：沙箱构建通过且产物存在",
            "result": _result(build_passed and artifact_ok),
            "evidence": (
                "构建通过且存在 Artifact"
                if build_passed and artifact_ok
                else (
                    f"build.status={build_status or 'missing'}"
                    + (
                        f"，error={build_error.get('code')}"
                        if isinstance(build_error, dict)
                        else ""
                    )
                    + ("" if artifact_ok else "，缺少 Artifact")
                )
            ),
        },
        {
            "item": f"dist：产物含 {entry} 且文件数/大小在限额内",
            "result": _result(dist_ok),
            "evidence": _evidence(dist_errors, f"{len(dist_paths)} 个产物文件，{dist_bytes} 字节"),
        },
        {
            "item": "page：页面验证无 console/page/request 错误且 DOM 非空",
            "result": _result(page_ok),
            "evidence": (
                "console_errors=0, page_errors=0, failed_requests=0，DOM 标题与正文非空"
                if page_ok
                else (
                    "缺少页面验证报告"
                    if verify is None
                    else f"console={len(console)}, page={len(page_errors)}, "
                    f"failed_requests={len(failed_requests)}, "
                    f"dom_title={_truncate((dom or {}).get('title'), 60) or '<empty>'}"
                )
            ),
        },
        {
            "item": (
                f"atomsdb：可选（{short_label} 允许 localStorage 或 /sdk.js）"
                if static_profile
                else f"atomsdb：{entry} 引入 /sdk.js 且源码真实调用 window.atomsdb"
            ),
            "result": _result(sdk_script_ok and atomsdb_ok),
            "evidence": (
                (
                    f"{short_label} 未强制要求 /sdk.js；可使用 localStorage 或 /sdk.js"
                    if static_profile
                    else "sdk.js 已引入；调用 "
                    + ", ".join(
                        f"{name}×{count}" for name, count in sorted(atomsdb_calls.items())
                    )
                )
                if sdk_script_ok and atomsdb_ok
                else (
                    (f"{entry} 缺少 /sdk.js；" if not sdk_script_ok else "")
                    + ("源码未发现真实 atomsdb 调用" if not atomsdb_ok else "")
                )
            ),
        },
    ]
    if is_pwa_profile:
        checks.append({
            "item": "pwa：manifest 字段、图标、service worker 注册与离线壳验证完整",
            "result": _result(pwa_ok),
            "evidence": _evidence(
                [*pwa_errors, *pwa_runtime_errors],
                "manifest、图标、service worker 注册与离线壳验证通过",
            ),
        })
    return {
        "hard_checks": hard_checks,
        "checks": checks,
        "passed": all_passed,
        "failures": failures,
        "evidence": evidence,
        "build_error": build_error if isinstance(build_error, dict) else None,
    }


def build_checklist(
    acceptance: list[Any] | None, profile: dict[str, Any] | None = None
) -> list[str]:
    """Build a deterministic 3-5 item checklist for Pip's LLM judge."""
    items: list[str] = []
    for raw in acceptance or []:
        text = str(raw or "").strip()
        if text and text not in items:
            items.append(text[:500])
        if len(items) >= 5:
            break
    if profile is not None and isinstance(profile.get("pwa"), dict):
        defaults = PWA_DEFAULT_CHECKLIST
    elif profile is not None and profile["build"]["kind"] == "static":
        defaults = L0_DEFAULT_CHECKLIST
    else:
        defaults = DEFAULT_CHECKLIST
    for default in defaults:
        if len(items) >= 3:
            break
        if default not in items:
            items.append(default)
    return items[:5]


def combine_assessment(
    *, hard: dict[str, Any], judge: dict[str, Any]
) -> dict[str, Any]:
    """Merge hard-rule results and Pip's LLM judge into the final assessment."""
    checks: list[dict[str, Any]] = [dict(item) for item in hard.get("checks", [])]
    hard_check_count = len(checks)
    evidence: list[str] = [str(item) for item in hard.get("evidence", [])]
    hard_checks = (
        hard.get("hard_checks") if isinstance(hard.get("hard_checks"), dict) else {}
    )
    hard_build_error = (
        hard.get("build_error") if isinstance(hard.get("build_error"), dict) else {}
    )
    hard_failed = (
        not hard.get("passed", False)
        or hard_checks.get("build_passed") is False
        or hard_checks.get("pwa_ok") is False
        or hard_checks.get("verify_pwa_ok") is False
        or hard_build_error.get("code") == "verify_failed"
    )
    judge_status = str(judge.get("status") or "invalid")
    judge_verdict = str(judge.get("verdict") or "uncertain")
    degraded = judge_status in ("degraded", "unavailable", "invalid", "error")
    error = judge.get("error") if isinstance(judge.get("error"), dict) else {}
    message = _truncate(error.get("message") or "Pip 清单判断未产出合法结果", 500)

    if judge_status == "ok":
        judge_checks = [
            {
                "item": _truncate(item.get("item"), 500),
                "result": str(item.get("result") or "uncertain"),
                "evidence": _truncate(item.get("evidence"), 500),
            }
            for item in judge.get("checks", [])
            if isinstance(item, dict)
        ]
        checks.extend(judge_checks)
        evidence.extend(
            _truncate(item, 500) for item in judge.get("evidence", []) if str(item).strip()
        )
        results = [item["result"] for item in judge_checks]
        if judge_verdict == "fail" or "fail" in results:
            final_verdict = "fail"
        elif (
            judge_verdict == "uncertain"
            or "uncertain" in results
            or any(result != "pass" for result in results)
        ):
            final_verdict = "uncertain"
        else:
            final_verdict = "pass"
    elif degraded:
        # Retries are exhausted: hard rules remain authoritative and no judge
        # checks are fabricated. A clean hard pass still verifies with a
        # recorded limitation; any hard failure stays failed below.
        evidence.append(f"Pip judge degraded: {_truncate(message, 300)}")
        final_verdict = "pass"
    else:
        evidence.append(f"judge invalid: {_truncate(message, 300)}")
        final_verdict = "uncertain"

    if hard_failed:
        # Hard-rule failures (including verify_failed / PWA verification) are
        # authoritative and cannot be overturned by the LLM.
        final_verdict = "fail"

    pass_count = sum(1 for item in checks if item.get("result") == "pass")
    eval_score = f"{pass_count}/{len(checks)}" if checks else "0/0"

    judge_checks_payload = [
        {
            "item": _truncate(item.get("item"), 500),
            "result": str(item.get("result") or "uncertain"),
            "evidence": _truncate(item.get("evidence"), 500),
        }
        for item in judge.get("checks", [])
        if isinstance(item, dict)
    ]
    judge_summary: dict[str, Any] = {
        "status": judge_status,
        "verdict": judge_verdict,
        "checks": judge_checks_payload,
        "evidence": [_truncate(item, 500) for item in judge.get("evidence", [])][:20],
    }
    model = judge.get("model")
    if isinstance(model, dict):
        provider = model.get("adapter") or model.get("provider") or model.get("provider_id")
        judge_summary["model"] = {
            key: value
            for key, value in {
                "provider": provider,
                "model": model.get("model"),
                "source": model.get("source"),
            }.items()
            if value is not None
        }
    elif isinstance(model, str):
        judge_summary["model"] = {"model": model}
    if judge.get("run_id"):
        judge_summary["run_id"] = str(judge["run_id"])
    if judge.get("attempts"):
        judge_summary["attempts"] = int(judge["attempts"])
    if judge.get("error"):
        judge_summary["error"] = judge["error"]

    limitations = list(DEFAULT_LIMITATIONS)
    if degraded:
        limitations.append(
            "Pip LLM 清单判断不可用（重试后仍无合法输出），仅依据硬规则结果判定；"
            "LLM 软清单未验证。"
        )
    elif judge_status != "ok":
        limitations.append("Pip LLM 清单判断未产出合法结果，按 uncertain 处理。")

    eval_detail = {
        "verdict": final_verdict,
        "hard_checks": hard.get("hard_checks", {}),
        "checks": checks,
        "evidence": evidence[:40],
        "judge": judge_summary,
        "limitations": limitations,
    }

    failures: list[str] = list(hard.get("failures", []))
    if hard_failed and hard.get("passed", False):
        failures.append("硬规则未通过：构建或 PWA 页面验证失败")
    if judge_status == "ok":
        for item in judge_checks_payload:
            if item["result"] != "pass":
                failures.append(
                    f"Pip judge {item['result']}：{item['item']} — {item['evidence']}"
                )
    elif degraded:
        if final_verdict != "pass":
            failures.append(f"Pip judge unavailable：{_truncate(message, 300)}")
    else:
        failures.append(f"Pip judge invalid：{_truncate(message, 300)}")

    return {
        "verdict": final_verdict,
        "eval_score": eval_score,
        "eval_detail": eval_detail,
        "checks": checks,
        "evidence": eval_detail["evidence"],
        "hard_checks": hard.get("hard_checks", {}),
        "judge": judge_summary,
        "failures": failures,
        "hard_check_count": hard_check_count,
    }


def build_repair_guidance(
    *,
    assessment: dict[str, Any],
    build_error: dict[str, Any] | None,
    verify: dict[str, Any] | None,
    limit: int = 3500,
) -> str:
    """Compose concise failure feedback for the next Nova repair round."""
    lines: list[str] = []
    if isinstance(build_error, dict) and build_error:
        lines.append(
            f"- 构建/验证错误：{build_error.get('code')} — {build_error.get('message', '')}"
        )
    if isinstance(verify, dict):
        for item in verify.get("console_errors", [])[:5]:
            if isinstance(item, dict):
                lines.append(
                    f"- console error：{item.get('text', '')} @ {item.get('location', '')}"
                )
        for item in verify.get("page_errors", [])[:5]:
            if isinstance(item, dict):
                lines.append(f"- page error：{item.get('message', '')}")
        for item in verify.get("failed_requests", [])[:5]:
            if isinstance(item, dict):
                lines.append(
                    f"- failed request：{item.get('method', '')} {item.get('url', '')} "
                    f"({item.get('failure', '')})"
                )
        dom = verify.get("dom") if isinstance(verify.get("dom"), dict) else {}
        if not str(dom.get("title") or "").strip():
            lines.append("- 页面 DOM 标题为空")
        if not str(dom.get("text_excerpt") or "").strip():
            lines.append("- 页面 DOM 正文为空")
        pwa_report = verify.get("pwa") if isinstance(verify.get("pwa"), dict) else None
        if pwa_report is not None and pwa_report.get("ok") is False:
            for item in (pwa_report.get("errors") or [])[:5]:
                lines.append(f"- pwa：{item}")
    failures = assessment.get("failures") or []
    for item in failures[:12]:
        text = str(item)
        if text not in "".join(lines):
            lines.append(f"- {text}")
    if not lines:
        lines.append(
            f"- 验收未通过：verdict={assessment.get('verdict')} "
            f"eval_score={assessment.get('eval_score')}"
        )
    guidance = "\n".join(lines)
    return guidance[:limit]


def derive_failure_code(
    *,
    assessment: dict[str, Any],
    hard: dict[str, Any],
    build_error: dict[str, Any] | None,
) -> str:
    """Choose a stable failure error code for messages/tickets."""
    if isinstance(build_error, dict) and build_error.get("code"):
        return str(build_error["code"])[:64]
    hard_checks = hard.get("hard_checks") or {}
    hard_build_error = hard.get("build_error") if isinstance(hard.get("build_error"), dict) else {}
    hard_failed = (
        not hard.get("passed", False)
        or hard_checks.get("build_passed") is False
        or hard_checks.get("pwa_ok") is False
        or hard_checks.get("verify_pwa_ok") is False
        or hard_build_error.get("code") == "verify_failed"
    )
    if hard_failed:
        if (
            hard_checks.get("page_ok") is False
            or hard_checks.get("verify_pwa_ok") is False
            or hard_build_error.get("code") == "verify_failed"
        ):
            return "verify_failed"
        return "hard_rule_failed"
    if assessment.get("verdict") == "uncertain":
        return "eval_uncertain"
    return "eval_failed"


def failure_message(assessment: dict[str, Any], build_error: dict[str, Any] | None) -> str:
    """Human readable failure detail (redaction happens in the worker/pipeline)."""
    if isinstance(build_error, dict) and build_error.get("message"):
        return f"{build_error.get('code')}: {build_error.get('message')}"[:500]
    failures = assessment.get("failures") or []
    if failures:
        return "；".join(str(item) for item in failures[:4])[:500]
    return f"验收未通过（verdict={assessment.get('verdict')}）"
