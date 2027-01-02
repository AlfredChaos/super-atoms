"""Single-source capability profile loader (ADR-0021).

The JSON profile lives in ``builder_sandbox/profiles/`` so the sandbox image
(Docker build context = ``builder_sandbox/``) and the Python app consume the
same file. This module is pure domain logic (stdlib only): it must not import
``app.agent_runtime`` / ``app.worker`` / ``app.api``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

DEFAULT_PROFILE_ID = "l1-react-vite-ts"
VUE_PROFILE_ID = "l1-vue-vite-ts"
PWA_PROFILE_ID = "l2-pwa"
PROFILE_ID = DEFAULT_PROFILE_ID
PROFILES_DIR = Path(__file__).resolve().parents[2] / "builder_sandbox" / "profiles"
PROFILE_PATH = PROFILES_DIR / f"{PROFILE_ID}.json"

_TOP_KEYS = (
    "schema_version",
    "id",
    "display_name",
    "tier",
    "status",
    "app_shapes",
    "runtime",
    "entry",
    "build",
    "deps",
    "offline_cache",
    "acceptance",
    "limits",
    "security",
)
_BUILD_COMMON_KEYS = ("kind", "output_dir", "required_output")
_BUILD_VITE_KEYS = ("kind", "command", "output_dir", "required_output", "scripts")
_BUILD_STATIC_KEYS = _BUILD_COMMON_KEYS
_BUILD_KINDS = frozenset({"vite", "static"})
_DEPS_KEYS = ("version_policy", "allow")
_DEP_KEYS = ("name", "range")
_STARTER_KEYS = ("section", "range")
_ACCEPTANCE_KEYS = ("static", "build", "playwright")
# Only fields actually consumed by sandbox/Pip/verify live here. Baseline
# security checks (path rules, whitelist, dangerous APIs, offline install,
# external-network/WS blocking) are fixed invariants, not profile toggles.
_STATIC_ACCEPTANCE_KEYS = (
    "required_files",
    "sdk_script_in_index",
    "atomsdb_calls_required",
)
_BUILD_ACCEPTANCE_KEYS = ("dist_limits",)
_PLAYWRIGHT_ACCEPTANCE_KEYS = (
    "fail_on_console_errors",
    "fail_on_page_errors",
    "fail_on_failed_requests",
    "require_dom_content",
)
_PWA_KEYS = ("manifest", "service_worker", "display", "theme_color", "background_color", "icons")
_PWA_ICON_KEYS = ("src", "sizes", "purpose")
_PWA_DISPLAYS = frozenset({"standalone", "fullscreen", "minimal-ui"})
_PWA_PURPOSES = frozenset({"any", "maskable"})
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PWA_REQUEST_SIGNALS = (
    "pwa", "渐进式web", "渐进式应用", "serviceworker", "service worker", "离线壳",
    "可安装到主屏", "安装到主屏", "添加到主屏", "添加到主屏幕", "添加到桌面", "manifest.json",
)
_EXPLICIT_FRAMEWORK_TOKENS = (
    "react",
    "reactjs",
    "react-dom",
    "vue",
    "svelte",
    "sveltekit",
    "angular",
    "solidjs",
    "solid.js",
    "qwik",
    "ember",
    "astro",
    "backbone",
    "preact",
)
_MANIFEST_LINK_RE = re.compile(
    r"""<link\b[^>]*\brel\s*=\s*["']manifest["']""", re.IGNORECASE
)
_SW_REGISTER_RE = re.compile(
    r"""serviceWorker\s*\.\s*register\s*\(\s*['"]([^'"]+)['"]""", re.IGNORECASE
)


def has_explicit_frontend_framework(lower: str, compact: str) -> bool:
    """Whether request text explicitly names a known frontend framework."""
    return any(token in lower or token in compact for token in _EXPLICIT_FRAMEWORK_TOKENS)


_LIMIT_KEYS = (
    "max_body_bytes",
    "max_files",
    "max_source_bytes",
    "max_source_file_bytes",
    "max_dist_bytes",
    "max_dist_files",
    "timeout_ms",
    "verify_timeout_ms",
    "sandbox_concurrency",
    "max_assets",
    "max_assets_bytes",
)
_SECURITY_KEYS = (
    "network",
    "non_root_uid",
    "read_only_rootfs",
    "secrets_injected",
    "tmp_size_limit",
    "cache_size_limit",
)

_TIERS = frozenset({"L0", "L1", "L2", "L3", "L4"})
_STATUSES = frozenset({"implemented", "planned"})
_RUNTIMES = frozenset({"static", "function", "container"})
_APP_SHAPES = frozenset({"spa", "static-site", "pwa", "platform-actions", "managed-backend"})
_DEP_SECTIONS = frozenset({"dependencies", "devDependencies"})
_SIZE_LIMIT_RE = re.compile(r"^\d+(?:Mi|Gi)$")
_EXACT_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
# Simple semver ranges only: exact, ^, ~, >=, <=, >, <, x-ranges (19.x, *).
# Prerelease tags, aliases, git/file/http URLs, dist-tags and hyphen/compound
# ranges are rejected before any cache lookup.
_SPECIFIER_RE = re.compile(
    r"^(\^|~|>=|<=|>|<)?\s*(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:(-[0-9A-Za-z.-]+))?$"
)
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class ProfileValidationError(ValueError):
    """Raised when a profile file is malformed or internally inconsistent."""


class SpecifierError(ValueError):
    """Raised when a dependency specifier is outside the semver-only subset."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _fail(message: str) -> None:
    raise ProfileValidationError(message)


def _expect_object(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        _fail(f"{label} must be an object")
    return value


def _expect_exact_keys(
    obj: Mapping[str, Any], expected: tuple[str, ...], label: str
) -> None:
    actual = set(obj.keys())
    unknown = sorted(actual - set(expected))
    missing = [key for key in expected if key not in actual]
    if unknown:
        _fail(f"{label} has unknown field(s): {', '.join(unknown)}")
    if missing:
        _fail(f"{label} is missing required field(s): {', '.join(missing)}")


def _expect_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{label} must be a non-empty string")
    return value


def _expect_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        _fail(f"{label} must be a boolean")
    return value


def _expect_positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        _fail(f"{label} must be a positive integer")
    return value


def _expect_string_list(
    value: Any, label: str, *, non_empty: bool = False
) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item for item in value
    ):
        _fail(f"{label} must be an array of non-empty strings")
    if non_empty and not value:
        _fail(f"{label} must not be empty")
    return value


def parse_exact_version(value: Any) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = _EXACT_VERSION_RE.match(value.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _is_wildcard(part: str | None) -> bool:
    return part is None or part in ("x", "X", "*")


def analyze_specifier(spec: Any) -> dict[str, Any]:
    """Parse a semver-only specifier into ``{ok, reason?, operator, parts}``."""
    if not isinstance(spec, str):
        return {"ok": False, "reason": "unsupported_version_specifier"}
    trimmed = spec.strip()
    match = _SPECIFIER_RE.match(trimmed)
    if not match:
        return {"ok": False, "reason": "unsupported_version_specifier"}
    if match.group(5):
        return {"ok": False, "reason": "prerelease_not_supported"}
    parts: list[int | None] = []
    seen_wildcard = False
    for raw in (match.group(2), match.group(3), match.group(4)):
        if _is_wildcard(raw):
            seen_wildcard = True
            parts.append(None)
        elif seen_wildcard:
            return {"ok": False, "reason": "unsupported_version_specifier"}
        else:
            parts.append(int(raw))
    return {
        "ok": True,
        "operator": match.group(1) or "",
        "parts": (parts[0], parts[1], parts[2]),
    }


def _compare(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return (a > b) - (a < b)


def _covers(parsed: Mapping[str, Any], version: tuple[int, int, int]) -> bool:
    operator = str(parsed["operator"])
    major, minor, patch = parsed["parts"]
    has_major = major is not None
    has_minor = has_major and minor is not None
    has_patch = has_minor and patch is not None
    lower = (major or 0, minor or 0, patch or 0)
    if not operator:
        if not has_major:
            return True
        if not has_minor:
            return version[0] == lower[0]
        if not has_patch:
            return version[0] == lower[0] and version[1] == lower[1]
        return version == lower
    if operator == "^":
        if lower[0] > 0:
            return version >= lower and version[0] == lower[0]
        if has_minor and lower[1] > 0:
            return version >= lower and version[0] == 0 and version[1] == lower[1]
        if has_minor:
            if not has_patch:
                return version >= lower and version[0] == 0 and version[1] == 0
            return (
                version >= lower
                and version[0] == 0
                and version[1] == 0
                and version[2] == lower[2]
            )
        return version >= lower and version[0] == 0
    if operator == "~":
        if version < lower:
            return False
        if not has_major:
            return True
        if has_minor:
            return version[0] == lower[0] and version[1] == lower[1]
        return version[0] == lower[0]
    if operator == ">=":
        return version >= lower
    if operator == ">":
        if has_patch:
            return version > lower
        if has_minor:
            return version >= (lower[0], lower[1] + 1, 0)
        return version >= (lower[0] + 1, 0, 0)
    if operator == "<=":
        if has_patch:
            return version <= lower
        if has_minor:
            return version < (lower[0], lower[1] + 1, 0)
        return version < (lower[0] + 1, 0, 0)
    if operator == "<":
        return version < lower
    return False


def specifier_covers(spec: str, version: str) -> bool:
    """Return whether ``version`` satisfies the supported subset ``spec``."""
    parsed = analyze_specifier(spec)
    if not parsed["ok"]:
        raise SpecifierError(str(parsed["reason"]))
    parsed_version = parse_exact_version(version)
    if parsed_version is None:
        raise SpecifierError("invalid_version")
    return _covers(parsed, parsed_version)


def _validate_range(spec: str, label: str) -> None:
    parsed = analyze_specifier(spec)
    if not parsed["ok"]:
        _fail(f"{label} must be a supported semver range ({parsed['reason']})")


def _expect_relative_path(value: Any, label: str, suffix: str) -> str:
    path = _expect_string(value, label)
    bad = ".." in path or path.startswith("/") or "\\" in path or not path.endswith(suffix)
    if bad or path[0] == ".":
        _fail(f"{label} must be a normalized relative {suffix} path")
    return path


def _validate_pwa(profile: Mapping[str, Any]) -> None:
    if profile["runtime"] != "static":
        _fail("profile.pwa requires runtime static")
    if "pwa" not in profile["app_shapes"]:
        _fail("profile.app_shapes must include pwa when profile.pwa is set")
    pwa = _expect_object(profile["pwa"], "profile.pwa")
    _expect_exact_keys(pwa, _PWA_KEYS, "profile.pwa")
    _expect_relative_path(pwa["manifest"], "profile.pwa.manifest", ".webmanifest")
    _expect_relative_path(pwa["service_worker"], "profile.pwa.service_worker", ".js")
    if pwa["display"] not in _PWA_DISPLAYS:
        _fail(f"profile.pwa.display must be one of {', '.join(sorted(_PWA_DISPLAYS))}")
    for key in ("theme_color", "background_color"):
        if not isinstance(pwa[key], str) or not _COLOR_RE.match(pwa[key]):
            _fail(f"profile.pwa.{key} must be a #RRGGBB color")
    icons = pwa["icons"]
    if not isinstance(icons, list) or not icons:
        _fail("profile.pwa.icons must be a non-empty array")
    sizes: set[str] = set()
    maskable = False
    for index, raw_icon in enumerate(icons):
        label = f"profile.pwa.icons[{index}]"
        icon = _expect_object(raw_icon, label)
        _expect_exact_keys(icon, _PWA_ICON_KEYS, label)
        _expect_relative_path(icon["src"], f"{label}.src", ".png")
        sizes.add(_expect_string(icon["sizes"], f"{label}.sizes"))
        if icon["purpose"] not in _PWA_PURPOSES:
            _fail(f"{label}.purpose must be any or maskable")
        maskable = maskable or icon["purpose"] == "maskable"
    if "192x192" not in sizes or "512x512" not in sizes or not maskable:
        _fail("profile.pwa.icons must include 192x192, 512x512 and a maskable icon")


def validate_profile(profile: Any) -> dict[str, Any]:
    """Validate the profile schema and internal consistency; return the dict."""
    data = _expect_object(profile, "profile")
    top_keys = _TOP_KEYS + (("pwa",) if "pwa" in data else ())
    _expect_exact_keys(data, top_keys, "profile")
    if data["schema_version"] != 1 or isinstance(data["schema_version"], bool):
        _fail("profile.schema_version must be 1")
    if not _ID_RE.match(_expect_string(data["id"], "profile.id")):
        _fail("profile.id must be lowercase letters, digits and hyphens")
    _expect_string(data["display_name"], "profile.display_name")
    if data["tier"] not in _TIERS:
        _fail(f"profile.tier must be one of {', '.join(sorted(_TIERS))}")
    if data["status"] not in _STATUSES:
        _fail("profile.status must be implemented or planned")
    shapes = _expect_string_list(data["app_shapes"], "profile.app_shapes", non_empty=True)
    bad_shape = next((shape for shape in shapes if shape not in _APP_SHAPES), None)
    if bad_shape:
        _fail(f"profile.app_shapes contains unknown shape: {bad_shape}")
    if data["runtime"] not in _RUNTIMES:
        _fail("profile.runtime must be static, function or container")
    if "pwa" in data:
        _validate_pwa(data)
    entry = _expect_string(data["entry"], "profile.entry")
    if ".." in entry or entry.startswith("/") or "\\" in entry:
        _fail("profile.entry must be a normalized relative path")

    build = _expect_object(data["build"], "profile.build")
    if build.get("kind") not in _BUILD_KINDS:
        _fail("profile.build.kind must be vite or static")
    static_build = build["kind"] == "static"
    _expect_exact_keys(
        build, _BUILD_STATIC_KEYS if static_build else _BUILD_VITE_KEYS, "profile.build"
    )
    output_dir = _expect_string(build["output_dir"], "profile.build.output_dir")
    if "/" in output_dir or "\\" in output_dir or output_dir.startswith("."):
        _fail("profile.build.output_dir must be a single relative directory name")
    required_output = _expect_string_list(
        build["required_output"], "profile.build.required_output", non_empty=True
    )
    for item in required_output:
        if not item.startswith(f"{output_dir}/") or ".." in item or item.startswith("/"):
            _fail(f"profile.build.required_output entry must be inside {output_dir}/: {item}")
    if f"{output_dir}/{entry}" not in required_output:
        _fail(f"profile.build.required_output must include {output_dir}/{entry}")
    if not static_build:
        command = _expect_string(build["command"], "profile.build.command")
        scripts = _expect_object(build["scripts"], "profile.build.scripts")
        if not scripts:
            _fail("profile.build.scripts must not be empty")
        for name, value in scripts.items():
            _expect_string(value, f"profile.build.scripts.{name}")
        if scripts.get("build") != command:
            _fail("profile.build.scripts.build must equal profile.build.command")

    deps = _expect_object(data["deps"], "profile.deps")
    _expect_exact_keys(deps, _DEPS_KEYS, "profile.deps")
    if deps["version_policy"] != "semver-only":
        _fail("profile.deps.version_policy must be semver-only")
    allow = deps["allow"]
    if not isinstance(allow, list):
        _fail("profile.deps.allow must be an array")
    if static_build and allow:
        _fail("profile.deps.allow must be empty for static profiles")
    if not static_build and not allow:
        _fail("profile.deps.allow must be a non-empty array")

    offline_cache = _expect_object(data["offline_cache"], "profile.offline_cache")
    if static_build and offline_cache:
        _fail("profile.offline_cache must be empty for static profiles")
    for name, version in offline_cache.items():
        if not isinstance(version, str) or parse_exact_version(version) is None:
            _fail(f"profile.offline_cache.{name} must be an exact X.Y.Z version")

    allow_names: set[str] = set()
    for index, raw_dep in enumerate(allow):
        label = f"profile.deps.allow[{index}]"
        dep = _expect_object(raw_dep, label)
        expected_keys = _DEP_KEYS + (("starter",) if "starter" in dep else ())
        _expect_exact_keys(dep, expected_keys, label)
        name = _expect_string(dep["name"], f"{label}.name")
        if name in allow_names:
            _fail(f"profile.deps.allow lists {name} more than once")
        allow_names.add(name)
        dep_range = _expect_string(dep["range"], f"{label}.range")
        _validate_range(dep_range, f"{label}.range")
        pinned = offline_cache.get(name)
        if pinned is None:
            _fail(f"profile.offline_cache is missing pinned version for {name}")
        if not specifier_covers(dep_range, pinned):
            _fail(f'{label}.range "{dep_range}" does not cover cached version {name}@{pinned}')
        if "starter" in dep:
            starter = _expect_object(dep["starter"], f"{label}.starter")
            _expect_exact_keys(starter, _STARTER_KEYS, f"{label}.starter")
            if starter["section"] not in _DEP_SECTIONS:
                _fail(f"{label}.starter.section must be dependencies or devDependencies")
            starter_range = _expect_string(starter["range"], f"{label}.starter.range")
            _validate_range(starter_range, f"{label}.starter.range")
            if not specifier_covers(starter_range, pinned):
                _fail(
                    f'{label}.starter.range "{starter_range}" does not cover '
                    f"cached version {name}@{pinned}"
                )
    for name in offline_cache:
        if name not in allow_names:
            _fail(f"profile.offline_cache contains {name} which is not in deps.allow")

    acceptance = _expect_object(data["acceptance"], "profile.acceptance")
    _expect_exact_keys(acceptance, _ACCEPTANCE_KEYS, "profile.acceptance")
    static_checks = _expect_object(acceptance["static"], "profile.acceptance.static")
    _expect_exact_keys(static_checks, _STATIC_ACCEPTANCE_KEYS, "profile.acceptance.static")
    required_files = _expect_string_list(
        static_checks["required_files"],
        "profile.acceptance.static.required_files",
        non_empty=True,
    )
    if static_build:
        if "package.json" in required_files:
            _fail(
                "profile.acceptance.static.required_files must not include "
                "package.json for static profiles"
            )
    elif "package.json" not in required_files:
        _fail("profile.acceptance.static.required_files must include package.json")
    if entry not in required_files:
        _fail(f"profile.acceptance.static.required_files must include {entry}")
    if "pwa" in data:
        for pwa_file in (data["pwa"]["manifest"], data["pwa"]["service_worker"]):
            if pwa_file not in required_files:
                _fail(f"profile.acceptance.static.required_files must include {pwa_file} for pwa")
            if f"{output_dir}/{pwa_file}" not in required_output:
                _fail(f"profile.build.required_output must include {output_dir}/{pwa_file} for pwa")
    for key in _STATIC_ACCEPTANCE_KEYS:
        if key != "required_files":
            _expect_bool(static_checks[key], f"profile.acceptance.static.{key}")
    build_acceptance = _expect_object(acceptance["build"], "profile.acceptance.build")
    _expect_exact_keys(build_acceptance, _BUILD_ACCEPTANCE_KEYS, "profile.acceptance.build")
    _expect_bool(build_acceptance["dist_limits"], "profile.acceptance.build.dist_limits")
    playwright = _expect_object(acceptance["playwright"], "profile.acceptance.playwright")
    _expect_exact_keys(playwright, _PLAYWRIGHT_ACCEPTANCE_KEYS, "profile.acceptance.playwright")
    for key in _PLAYWRIGHT_ACCEPTANCE_KEYS:
        _expect_bool(playwright[key], f"profile.acceptance.playwright.{key}")

    limits = _expect_object(data["limits"], "profile.limits")
    _expect_exact_keys(limits, _LIMIT_KEYS, "profile.limits")
    for key in _LIMIT_KEYS:
        _expect_positive_int(limits[key], f"profile.limits.{key}")
    if limits["max_source_file_bytes"] > limits["max_source_bytes"]:
        _fail(
            "profile.limits.max_source_file_bytes must not exceed "
            "profile.limits.max_source_bytes"
        )

    security = _expect_object(data["security"], "profile.security")
    _expect_exact_keys(security, _SECURITY_KEYS, "profile.security")
    if security["network"] != "none":
        _fail("profile.security.network must be none")
    _expect_positive_int(security["non_root_uid"], "profile.security.non_root_uid")
    if security["read_only_rootfs"] is not True:
        _fail("profile.security.read_only_rootfs must be true")
    if security["secrets_injected"] is not False:
        _fail("profile.security.secrets_injected must be false")
    for key in ("tmp_size_limit", "cache_size_limit"):
        if not isinstance(security[key], str) or not _SIZE_LIMIT_RE.match(security[key]):
            _fail(f"profile.security.{key} must be a size like 2Gi or 512Mi")
    return dict(data)


def load_profile(path: str | Path | None = None) -> dict[str, Any]:
    """Read and validate a profile JSON file (default: active profile)."""
    target = Path(path) if path is not None else PROFILE_PATH
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProfileValidationError(f"cannot read profile {target}: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ProfileValidationError(f"profile {target} is not valid JSON: {exc}") from exc
    return validate_profile(data)


def load_profiles(profiles_dir: str | Path = PROFILES_DIR) -> dict[str, dict[str, Any]]:
    base = Path(profiles_dir)
    loaded: dict[str, dict[str, Any]] = {}
    for path in sorted(base.glob("*.json")):
        profile = load_profile(path)
        if profile["id"] != path.stem:
            raise ProfileValidationError(
                f"profile id {profile['id']} does not match filename {path.name}"
            )
        if profile["id"] in loaded:
            raise ProfileValidationError(f"duplicate profile id: {profile['id']}")
        loaded[profile["id"]] = profile
    if not loaded:
        raise ProfileValidationError(f"no profiles found in {base}")
    return loaded


PROFILES: dict[str, dict[str, Any]] = load_profiles()


def get_profile(profile_id: str | None = None) -> dict[str, Any]:
    pid = profile_id or DEFAULT_PROFILE_ID
    profile = PROFILES.get(pid)
    if profile is None:
        available = ", ".join(sorted(PROFILES))
        raise ProfileValidationError(
            f'unknown profile id "{pid}"; available: {available}'
        )
    return profile


_L1_MARKER_EXTENSIONS = frozenset({".ts", ".tsx", ".jsx", ".mts", ".cts", ".vue"})
_VUE_DEPENDENCY_NAMES = frozenset({"vue", "@vitejs/plugin-vue", "vue-tsc"})


def _package_json_mentions_vue(files: Mapping[str, Any]) -> bool:
    raw = files.get("package.json")
    if not isinstance(raw, str):
        return False
    try:
        manifest = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(manifest, Mapping):
        return False
    for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        deps = manifest.get(section)
        if isinstance(deps, Mapping) and any(name in deps for name in _VUE_DEPENDENCY_NAMES):
            return True
    scripts = manifest.get("scripts")
    return isinstance(scripts, Mapping) and any(
        isinstance(command, str) and "vue-tsc" in command for command in scripts.values()
    )


def _looks_like_vite_project_path(path: str) -> bool:
    lower = path.lower()
    name = PurePosixPath(lower).name
    suffix = PurePosixPath(lower).suffix
    return (
        name == "package.json"
        or suffix in _L1_MARKER_EXTENSIONS
        or name.startswith("vite.config.")
        or name.startswith("tsconfig")
    )


def _looks_like_pwa_tree(files: Mapping[str, Any]) -> bool:
    """Combined PWA features; manifest/sw names alone must not imply L2 PWA."""
    pwa = PROFILES.get(PWA_PROFILE_ID, {}).get("pwa")
    if not isinstance(pwa, Mapping):
        return False
    manifest_path = str(pwa.get("manifest") or "")
    sw_path = str(pwa.get("service_worker") or "")
    manifest_raw = files.get(manifest_path)
    sw_raw = files.get(sw_path)
    index_raw = files.get("index.html")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (manifest_raw, sw_raw, index_raw)
    ):
        return False
    try:
        manifest = json.loads(str(manifest_raw))
    except ValueError:
        return False
    if not isinstance(manifest, Mapping):
        return False
    if any(
        not str(manifest.get(field) or "").strip()
        for field in ("name", "short_name", "start_url")
    ):
        return False
    icons = manifest.get("icons")
    if not isinstance(icons, list) or not icons:
        return False
    if not _MANIFEST_LINK_RE.search(str(index_raw)):
        return False
    sw_name = PurePosixPath(sw_path).name
    registered = False
    for path, content in files.items():
        if not isinstance(path, str) or not isinstance(content, str):
            continue
        if not path.lower().endswith((".js", ".mjs", ".html", ".htm")):
            continue
        for match in _SW_REGISTER_RE.finditer(content):
            target = match.group(1).strip().lstrip("/").removeprefix("./")
            if PurePosixPath(target).name == sw_name:
                registered = True
                break
        if registered:
            break
    if not registered:
        return False
    return "caches." in str(sw_raw)


def profile_for_files(files: Mapping[str, Any] | None) -> dict[str, Any]:
    """Pick the profile for a version from its file tree.

    ``.vue`` files or a ``package.json`` naming Vue/Vite-Vue tooling mean L1
    Vue; other package.json or TS/JSX/Vite/tsconfig files mean L1 React; a pure
    static tree with combined PWA features (valid manifest + linked manifest +
    registered service worker with cache shell) means L2 PWA; other pure
    HTML/CSS/JS means L0 static. Empty maps keep the L1 default so legacy
    missing-manifest errors stay unchanged.

    Only for trees that already passed verification under some profile (a parent
    version) or whose profile is known by construction (starter files). The worker
    never runs it on the current draft: Nova may drop ``package.json``/``.tsx`` into
    an L0 draft, and sniffing those would silently upgrade the build to npm/vite
    instead of raising the L0 rejection (``worker.profile_id_for_ticket``).
    """
    paths = [str(key).replace("\\", "/") for key in (files or {}) if isinstance(key, str)]
    if not paths:
        return get_profile(DEFAULT_PROFILE_ID)
    if any(path.lower().endswith(".vue") for path in paths) or (
        "package.json" in (files or {}) and _package_json_mentions_vue(files or {})
    ):
        return get_profile(VUE_PROFILE_ID)
    if any(_looks_like_vite_project_path(path) for path in paths):
        return get_profile("l1-react-vite-ts")
    if _looks_like_pwa_tree(files or {}):
        return get_profile(PWA_PROFILE_ID)
    return get_profile("l0-static")


_STATIC_REQUEST_SIGNALS = (
    "纯静态",
    "纯html",
    "html/css/js",
    "html+css+js",
    "htmlcssjs",
    "vanillahtml",
    "vanillajs",
    "statichtml",
    "无框架",
    "不用框架",
    "不使用框架",
    "不用任何框架",
    "不用npm",
    "无需npm",
    "不需要npm",
    "零依赖",
)
_L1_REQUEST_HINTS = (
    "react",
    "vue",
    "vite",
    "typescript",
    "tsx",
    "svelte",
    "nuxt",
    "next.js",
    "tailwind",
    "npm",
)


# Negated unsupported mentions (e.g. "不需要后端" / "不要用 Vue" / "无需 SSR"
# / "do not use Vue" / "without Vue" / "不要用 React 和 Vue" / "不用 Svelte
# 和 Angular") must not trip rejection signals or starter selection. Shared
# with entry capability routing so both consumers agree on quoted/negated
# wording. A single negation can govern a coordinated list of stacks (separated
# by Chinese/English conjunctions or list punctuation such as 、), but commas
# separate clauses (e.g. a comma after the negated stack) and must not be consumed.
_NEGATED_STACK_TOKEN = (
    r"(?<![a-z])(?:"
    r"vue(?:\.?js)?\d*|nuxt\d*|ssr|pwa|"
    r"react[\s-]*native|react(?:\.?js|[- ]?dom)?\d*|"
    r"svelte(?:kit)?\d*|angular\d*|solid(?:\.?js)?\d*|"
    r"qwik\d*|ember\d*|astro\d*|backbone\d*|preact\d*|"
    r"python|fastapi|flask|django|node(?:\.?js)?|express|koa|"
    r"后端(?:服务)?|服务端(?:接口)?|backend|"
    r"原生(?:app|应用)?|flutter|android|ios|安卓|手机[\s]*app|上架|应用商店"
    r")(?![a-z])"
)
_NEGATED_STACK_REPEAT = (
    r"(?:\s*(?:以及|或者|和|与|及|或|、|/|&|\+|"
    r"(?<![a-z])(?:and|or)(?![a-z]))\s*"
    + _NEGATED_STACK_TOKEN
    + r")*"
)
_NEGATED_UNSUPPORTED_RE = re.compile(
    r"(?:不需要|不想要|不想做|不想用|不想|不打算|不必|不用|不带|无需|无须|"
    r"没有|不含|不要|不做|去掉|别用|别再|禁止|不能使用|不能|不可|不得|"
    r"不使用|不采用|不是|无|零|"
    r"(?<![a-z])(?:do\s+not|does\s+not|don['\u2019]t|doesn['\u2019]t|cannot|"
    r"can['\u2019]t|won['\u2019]t|never|avoid|not|without|no)(?![a-z])"
    r")"
    r"\s*(?:(?:用|使用|带|做|要|加|引入|写|开发|搭建|use|using|include)\s*)?"
    + _NEGATED_STACK_TOKEN
    + _NEGATED_STACK_REPEAT,
    re.IGNORECASE,
)


def strip_negated_unsupported(text: str) -> str:
    """Drop negated unsupported-stack mentions before routing/starter checks."""
    return _NEGATED_UNSUPPORTED_RE.sub(" ", text)


def profile_for_request_text(text: Any) -> dict[str, Any]:
    """Pick the L1 Vue/React starter or L0 static from request text.

    Explicit Vue requests use the Vue 3 starter; explicit pure-static /
    no-framework requests (or a localStorage request with no framework/tooling
    hint) use the L0 starter; everything else keeps the L1 React default.
    Negated mentions (``不要用 Vue``) are stripped before matching so a
    rejected stack never selects its starter.
    """
    if isinstance(text, str) and text.strip():
        lowered = strip_negated_unsupported(text.strip().lower())
        compact = re.sub(r"\s+", "", lowered)
        if any(
            signal in lowered or signal in compact for signal in PWA_REQUEST_SIGNALS
        ) and not has_explicit_frontend_framework(lowered, compact):
            return get_profile(PWA_PROFILE_ID)
        if "vue" in lowered or "vue" in compact:
            return get_profile(VUE_PROFILE_ID)
        for signal in _STATIC_REQUEST_SIGNALS:
            if signal in lowered or signal in compact:
                return get_profile("l0-static")
        if ("localstorage" in lowered or "localstorage" in compact) and not any(
            hint in lowered for hint in _L1_REQUEST_HINTS
        ):
            return get_profile("l0-static")
    return get_profile(DEFAULT_PROFILE_ID)


def dependency_policies(profile: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    active = dict(profile) if profile is not None else get_profile(DEFAULT_PROFILE_ID)
    return {
        dep["name"]: {
            **dep,
            "pinned": active["offline_cache"][dep["name"]],
        }
        for dep in active["deps"]["allow"]
    }


ACTIVE_PROFILE: dict[str, Any] = get_profile(DEFAULT_PROFILE_ID)
DEPENDENCY_POLICIES: dict[str, dict[str, Any]] = dependency_policies(ACTIVE_PROFILE)
ALLOWED_DEPENDENCIES: frozenset[str] = frozenset(DEPENDENCY_POLICIES)
CACHED_VERSIONS: dict[str, str] = dict(ACTIVE_PROFILE["offline_cache"])
BUILD_SCRIPTS: dict[str, str] = dict(ACTIVE_PROFILE["build"]["scripts"])
ENTRY_FILE: str = str(ACTIVE_PROFILE["entry"])
SOURCE_LIMITS: dict[str, int] = {
    "max_files": int(ACTIVE_PROFILE["limits"]["max_files"]),
    "max_source_bytes": int(ACTIVE_PROFILE["limits"]["max_source_bytes"]),
}
DIST_LIMITS: dict[str, int] = {
    "max_dist_files": int(ACTIVE_PROFILE["limits"]["max_dist_files"]),
    "max_dist_bytes": int(ACTIVE_PROFILE["limits"]["max_dist_bytes"]),
}
MAX_SOURCE_FILE_BYTES: int = int(ACTIVE_PROFILE["limits"]["max_source_file_bytes"])
SANDBOX_REQUEST_LIMITS: dict[str, int] = {
    key: int(ACTIVE_PROFILE["limits"][key])
    for key in (
        "max_files",
        "max_source_bytes",
        "max_dist_bytes",
        "max_dist_files",
        "timeout_ms",
        "max_assets_bytes",
        "max_assets",
    )
}
# Worker-side HTTP budget: build timeout + fixed verify budget + transport margin.
SANDBOX_HTTP_TIMEOUT_SECONDS: float = (
    int(ACTIVE_PROFILE["limits"]["timeout_ms"])
    + int(ACTIVE_PROFILE["limits"]["verify_timeout_ms"])
) / 1000
SANDBOX_HTTP_TIMEOUT_SECONDS += 10.0
