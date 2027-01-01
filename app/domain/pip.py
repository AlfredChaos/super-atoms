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
from typing import Any

from app.domain.profile import (
    ACTIVE_PROFILE,
    DEPENDENCY_POLICIES,
    DIST_LIMITS,
    ENTRY_FILE,
    MAX_SOURCE_FILE_BYTES,
    SOURCE_LIMITS,
    SpecifierError,
    specifier_covers,
)
from app.domain.profile import ALLOWED_DEPENDENCIES as ALLOWED_DEPENDENCIES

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


def parse_manifest(files: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    """Validate ``package.json``; returns ``(manifest, error_message)``."""
    raw = files.get("package.json")
    if not isinstance(raw, str):
        return None, "缺少 package.json"
    try:
        manifest = json.loads(raw)
    except ValueError as exc:
        return None, f"package.json 不是合法 JSON：{exc}"
    if not isinstance(manifest, dict):
        return None, "package.json 顶层必须是对象"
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
            policy = DEPENDENCY_POLICIES.get(name)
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


def _normalize_verify(
    verify: Any,
) -> tuple[list[Any], list[Any], list[Any], dict[str, str] | None]:
    if not isinstance(verify, dict):
        return [], [], [], None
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
    )


def run_hard_rules(
    *,
    files: dict[str, str] | None,
    build: dict[str, Any] | None,
    artifact: dict[str, Any] | None,
    verify: dict[str, Any] | None,
) -> dict[str, Any]:
    """Run deterministic hard rules over source/build/artifact/verify evidence."""
    file_map: dict[str, str] = {}
    if isinstance(files, dict):
        file_map = {str(k): v for k, v in files.items() if isinstance(v, str)}
    failures: list[str] = []
    evidence: list[str] = []

    # --- manifest --------------------------------------------------
    static_acceptance = ACTIVE_PROFILE["acceptance"]["static"]
    build_acceptance = ACTIVE_PROFILE["acceptance"]["build"]
    playwright_acceptance = ACTIVE_PROFILE["acceptance"]["playwright"]
    manifest_errors: list[str] = []
    for required_file in static_acceptance["required_files"]:
        if required_file not in file_map:
            manifest_errors.append(f"缺少 {required_file}")
    _manifest, manifest_error = parse_manifest(file_map)
    if manifest_error:
        manifest_errors.append(manifest_error)
    manifest_ok = not manifest_errors
    if manifest_ok:
        evidence.append("manifest：package.json 合法、依赖在白名单内且无危险脚本")
    else:
        failures.extend(f"manifest：{item}" for item in manifest_errors)

    # --- source paths / limits ------------------------------------
    path_errors: list[str] = []
    for path in file_map:
        if not is_safe_relative_path(path):
            path_errors.append(f"非法路径 {path}")
    paths_ok = not path_errors
    if path_errors:
        failures.extend(f"files：{item}" for item in path_errors[:8])
    source_bytes = 0
    too_large = False
    for content in file_map.values():
        size = len(content.encode("utf-8"))
        source_bytes += size
        if size > MAX_SOURCE_FILE_BYTES:
            too_large = True
    source_limit_errors: list[str] = []
    if len(file_map) > SOURCE_LIMITS["max_files"]:
        source_limit_errors.append(
            f"文件数 {len(file_map)} 超过上限 {SOURCE_LIMITS['max_files']}"
        )
    if source_bytes > SOURCE_LIMITS["max_source_bytes"]:
        source_limit_errors.append(
            f"源码总大小 {source_bytes} 超过上限 {SOURCE_LIMITS['max_source_bytes']}"
        )
    if too_large:
        source_limit_errors.append("存在超过 2MB 的单个文件")
    source_limits_ok = not source_limit_errors
    if source_limits_ok:
        evidence.append(f"files：{len(file_map)} 个文件，源码 {source_bytes} 字节")
    else:
        failures.extend(f"files：{item}" for item in source_limit_errors)

    # --- build / artifact -----------------------------------------
    build_status = str((build or {}).get("status") or "")
    build_passed = build_status == "passed"
    build_error = (build or {}).get("error")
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
        output_dir = str(ACTIVE_PROFILE["build"]["output_dir"])
        required_dist = [
            item[len(output_dir) + 1 :] if item.startswith(f"{output_dir}/") else item
            for item in ACTIVE_PROFILE["build"]["required_output"]
        ]
        for required_path in required_dist:
            if required_path not in dist_paths:
                dist_errors.append(f"产物缺少 {required_path}")
        file_count = len(artifact_files)
        if build_acceptance["dist_limits"]:
            if file_count > DIST_LIMITS["max_dist_files"]:
                dist_errors.append(
                    f"产物文件数 {file_count} 超过上限 {DIST_LIMITS['max_dist_files']}"
                )
            if dist_bytes > DIST_LIMITS["max_dist_bytes"]:
                dist_errors.append(
                    f"产物总大小 {dist_bytes} 超过上限 {DIST_LIMITS['max_dist_bytes']}"
                )
            recorded_bytes = (artifact or {}).get("total_bytes")
            recorded_count = (artifact or {}).get("file_count")
            if (
                isinstance(recorded_bytes, int)
                and recorded_bytes > DIST_LIMITS["max_dist_bytes"]
            ):
                dist_errors.append("Artifact.total_bytes 超出限额")
            if (
                isinstance(recorded_count, int)
                and recorded_count > DIST_LIMITS["max_dist_files"]
            ):
                dist_errors.append("Artifact.file_count 超出限额")
    else:
        dist_errors.append("缺少产物，无法校验 dist")
    dist_ok = not dist_errors
    if dist_ok:
        evidence.append(
            f"build/dist：构建通过，产物 {len(dist_paths)} 个文件 {dist_bytes} 字节"
            f"且含 {ENTRY_FILE}"
        )
    else:
        failures.extend(f"dist：{item}" for item in dist_errors[:8])

    limits_ok = source_limits_ok and not any(
        "超出" in item or "超过" in item for item in dist_errors
    )

    # --- page verify ----------------------------------------------
    console, page_errors, failed_requests, dom = _normalize_verify(verify)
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
            failures.append("page：DOM 标题或正文为空")
        if page_ok:
            evidence.append(
                f"page：console_errors=0, page_errors=0, failed_requests=0, "
                f"title={_truncate(dom_title, 80)}"
            )

    # --- atomsdb ---------------------------------------------------
    index_html = file_map.get(ACTIVE_PROFILE["entry"], "")
    sdk_script_ok = (not static_acceptance["sdk_script_in_index"]) or bool(
        _SDK_SCRIPT_RE.search(index_html)
    )
    atomsdb_calls: dict[str, int] = {}
    for content in file_map.values():
        for method in find_real_atomsdb_calls(content):
            atomsdb_calls[method] = atomsdb_calls.get(method, 0) + 1
    atomsdb_ok = (not static_acceptance["atomsdb_calls_required"]) or bool(atomsdb_calls)
    if not sdk_script_ok:
        failures.append(f"atomsdb：{ENTRY_FILE} 未引入 /sdk.js")
    if not atomsdb_ok:
        failures.append("atomsdb：源码中未找到真实 window.atomsdb 读写调用")
    if sdk_script_ok and atomsdb_ok:
        evidence.append(
            f"atomsdb：{ENTRY_FILE} 引入 /sdk.js，调用 "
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
        "all_passed": all_passed,
    }

    def _result(flag: bool) -> str:
        return "pass" if flag else "fail"

    def _evidence(errors: list[str], ok_text: str) -> str:
        if not errors:
            return ok_text
        return "；".join(errors)[:500]

    checks = [
        {
            "item": f"manifest：package.json/{ENTRY_FILE} 完整、依赖白名单且无危险脚本",
            "result": _result(manifest_ok),
            "evidence": _evidence(manifest_errors, "manifest 校验通过"),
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
            "item": f"dist：产物含 {ENTRY_FILE} 且文件数/大小在限额内",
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
            "item": f"atomsdb：{ENTRY_FILE} 引入 /sdk.js 且源码真实调用 window.atomsdb",
            "result": _result(sdk_script_ok and atomsdb_ok),
            "evidence": (
                "sdk.js 已引入；调用 "
                + ", ".join(f"{name}×{count}" for name, count in sorted(atomsdb_calls.items()))
                if sdk_script_ok and atomsdb_ok
                else (
                    (f"{ENTRY_FILE} 缺少 /sdk.js；" if not sdk_script_ok else "")
                    + ("源码未发现真实 atomsdb 调用" if not atomsdb_ok else "")
                )
            ),
        },
    ]
    return {
        "hard_checks": hard_checks,
        "checks": checks,
        "passed": all_passed,
        "failures": failures,
        "evidence": evidence,
    }


def build_checklist(acceptance: list[Any] | None) -> list[str]:
    """Build a deterministic 3-5 item checklist for Pip's LLM judge."""
    items: list[str] = []
    for raw in acceptance or []:
        text = str(raw or "").strip()
        if text and text not in items:
            items.append(text[:500])
        if len(items) >= 5:
            break
    for default in DEFAULT_CHECKLIST:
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

    if not hard.get("passed", False):
        # Hard-rule failures are authoritative and cannot be overturned by the LLM.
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
    if not hard.get("passed", False):
        if hard_checks.get("page_ok") is False:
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
