# ruff: noqa: RUF001 - Chinese user-facing copy keeps its native punctuation.
"""CAP-2 (#160) entry capability routing.

Milo calls this deterministic router before a ticket/version is created for a
request (chat/home and project conversations). Only profiles whose ADR-0021
``status`` is ``implemented`` can be routed; planned/unopened tiers (L3/L4
backend, other frontend frameworks) and non-goals (native app packaging)
are rejected with curated Chinese copy and a concrete alternative. Accepted
routes persist on the ticket mandate; every route/rejection is stored on the
Decision in ``capability_route`` so Eval (#167) can measure routing accuracy
and misaccept rate.

User copy lives in ``docs/engineering/capability-entry-routing.md``. Keep it
Chinese, free of raw worker error codes and free of duplicated codes in prose
(#156).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from app.domain.profile import (
    PROFILES,
    PWA_PROFILE_ID,
    PWA_REQUEST_SIGNALS,
    has_explicit_frontend_framework,
    profile_for_request_text,
    strip_negated_unsupported,
)

CapabilityAction = Literal["route", "reject", "clarify"]
CapabilityCategory = Literal[
    "static_html",
    "react",
    "vue",
    "pwa",
    "native_app",
    "backend",
    "other_framework",
    "unknown",
]

PROFILE_L0_STATIC = "l0-static"
PROFILE_L1_REACT = "l1-react-vite-ts"
PROFILE_L1_VUE = "l1-vue-vite-ts"
PROFILE_L2_PWA = PWA_PROFILE_ID

# Failure codes that resending the same request cannot recover from (#154/#156).
# Single source: ``fail_attempt`` stores the computed ``retryable`` on message,
# ticket mandate and system_problem card so clients never duplicate this list.
NON_RETRYABLE_FAILURE_CODES = frozenset(
    {"dependency_not_allowed", "source_limits_exceeded"}
)

COPY_OTHER_FRAMEWORK = (
    "目前只支持 React、Vue 3 和纯静态 HTML/CSS/JS，暂不支持 Svelte、Angular 等其他前端框架。"
    "可以改用 React、Vue 3 或纯静态 HTML/CSS/JS 实现。"
)
COPY_PWA_FRAMEWORK_PLANNED = (
    "目前 PWA 档位只支持用纯静态 HTML/CSS/JS 制作可安装到主屏、支持离线的 PWA，"
    "暂不支持 React 或 Vue 3 等前端框架搭配 PWA（框架 + PWA 档位尚未开放）。"
    "可以改用纯静态 HTML/CSS/JS 做 PWA，或者先用 React、Vue 3 做普通网页应用。"
)
COPY_NATIVE_APP = (
    "目前不支持打包原生手机 App（iOS/Android）。"
    "可以先做适配手机的网页应用，也可以做成可安装到主屏、支持离线的 PWA 应用，"
    "或者导出源码后自行打包。"
)
COPY_BACKEND_PLANNED = (
    "目前不支持独立后端服务（如 Python、FastAPI 或需要服务端运行的接口），"
    "平台暂时只能生成静态网页应用。"
    "可以先用浏览器本地存储或平台数据能力（atomsdb）保存数据；"
    "需要定时或服务端动作的能力还在准备中，也可以导出源码自行部署后端。"
)
_PROFILE_USER_LABELS = {
    PROFILE_L0_STATIC: "纯静态 HTML/CSS/JS",
    PROFILE_L1_REACT: "React",
    PROFILE_L1_VUE: "Vue 3",
    PROFILE_L2_PWA: "PWA 可安装应用",
}
_CN_COUNT_WORDS = {1: "一", 2: "两", 3: "三"}
COPY_VAGUE_REQUEST = (
    "我还需要确认一下需求：你想做什么页面或功能？"
    "希望用 React、Vue 3 还是纯静态 HTML/CSS/JS？"
    "数据需要保存在哪里（浏览器本地或平台数据）？"
)

_NATIVE_TOKENS = (
    "原生app",
    "原生应用",
    "原生开发",
    "原生客户端",
    "手机app",
    "手机应用",
    "手机客户端",
    "移动app",
    "应用商店",
    "上架",
    "打包成app",
    "打包为app",
    "打包app",
)
# Style adjectives like "iOS 风格" describe a web page, not a native app.
_NATIVE_STYLE_RE = re.compile(r"(?:ios|android|安卓)\s*(?:风格|样式|风)")
# Frameworks/tooling that unambiguously target native packaging.
_NATIVE_STACK_WORD_RE = re.compile(
    r"(?<![a-z0-9])(flutter|kotlin|swiftui|reactnative|react-native|apk|ipa)(?![a-z0-9])"
)
# OS names only imply a native app when paired with app/native-development words
# ("iOS App", "Android 应用", "安卓客户端", "iOS 版本的 App"); bare mentions such
# as "适配 iOS 和安卓手机的响应式页面" remain supported web requests.
_NATIVE_OS_APP_RE = re.compile(
    r"(?<![a-z0-9])(?:ios|android|安卓)(?:手机)?"
    r"(?:\s|的|版本|版|做|原生|开发)*"
    r"(?:app(?![a-z])|应用|客户端|软件|程序|开发)"
)
_BACKEND_FRAMEWORKS = (
    "nuxt",
    "fastapi",
    "flask",
    "django",
    "tornado",
    "nestjs",
    "springboot",
    "spring boot",
    "rubyonrails",
    "ruby on rails",
    "laravel",
    "fastify",
    "next.js",
    "nextjs",
    "express",
    "koa",
)
_BACKEND_WORDS = (
    "后端",
    "服务端",
    "服务器端",
    "server-side",
    "serverside",
    "backend",
    "全栈",
    "fullstack",
    "full-stack",
    "数据库服务",
    "数据库后端",
    "api服务",
    "restapi",
    "rest api",
    "接口服务",
    "服务端接口",
)
# "SSR" is a backend signal only as a standalone ASCII word (or attached to
# "Vue"/"Vue3" in compact text); bare substring matching wrongly rejects
# ordinary words like "classroom", "pass rate", "class roster" and "crossroad".
_BACKEND_SSR_RE = re.compile(r"(?<![a-z0-9])ssr(?![a-z0-9])")
_BACKEND_VUE_SSR_RE = re.compile(r"vue\s*3?[\s-]*ssr")
_BACKEND_RUNTIMES = ("python", "nodejs", "node.js")
_BACKEND_CUES = (
    "服务",
    "接口",
    "api",
    "脚本",
    "爬虫",
    "后端",
    "服务端",
    "数据库",
    "命令行",
    "cli",
    "定时任务",
    "webhook",
    "框架",
)
_TEACHING_CUES = ("教程", "学习", "课程", "文档", "介绍", "科普", "面试题")
_PWA_TOKENS = PWA_REQUEST_SIGNALS
_VUE_TOKENS = ("vue", "element-plus", "elementplus", "vuetify", "pinia")
_OTHER_FRAMEWORK_RE = re.compile(
    r"(?<![a-z0-9])(svelte|sveltekit|angular|solidjs|solid\.js|qwik|ember|astro|backbone|preact)"
    r"(?![a-z0-9])"
)
_REACT_TOKENS = (
    "react",
    "reactjs",
    "vite",
    "typescript",
    "tsx",
    "jsx",
    "tailwind",
    "lucide",
    "npm",
    "pnpm",
    "yarn",
)
# Only clearly content-free requests are clarified deterministically; generic
# but actionable requests (e.g. "做一个页面") keep the default L1 route.
_VAGUE_PATTERNS = (
    re.compile(
        r"^(?:帮我|给我|请|麻烦)?(?:做|写|建|开发|搞|弄|生成|创建)"
        r"(?:一些|一个|个|点)?(?:东西|玩意|好玩的)(?:吧|吗|啊|呢|。|！|!|？|\?)*$"
    ),
    re.compile(
        r"^(?:帮我|给我|请|麻烦)?(?:随便|你看着办)(?:做|写|建|搞|弄)?"
        r"(?:一些|一个|个|点)?(?:什么|东西|网页|网站|页面|应用|程序|项目|软件)?"
        r"(?:吧|吗|啊|呢|。|！|!|？|\?)*$"
    ),
    re.compile(
        r"^(?:帮我|给我|请|麻烦)?(?:做|写|建|搞)(?:一个|个)?"
        r"(?:网页|网站|应用|程序|项目|软件)(?:吧|吗|啊|呢|。|！|!|？|\?)*$"
    ),
)


@dataclass(frozen=True)
class CapabilityRoute:
    """One entry-routing result (deterministic, no LLM/worker imports)."""

    action: CapabilityAction
    category: CapabilityCategory
    profile_id: str | None
    reason_code: str
    reason: str
    reply: str | None = None

    def observable(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "category": self.category,
            "profile_id": self.profile_id,
            "reason_code": self.reason_code,
            "reason": self.reason,
        }


def _implemented(profile_id: str) -> bool:
    profile = PROFILES.get(profile_id)
    return isinstance(profile, dict) and profile.get("status") == "implemented"


def _reject(
    category: CapabilityCategory,
    reason_code: str,
    reason: str,
    reply: str,
) -> CapabilityRoute:
    return CapabilityRoute(
        action="reject",
        category=category,
        profile_id=None,
        reason_code=reason_code,
        reason=reason,
        reply=reply,
    )


def _clarify(reason_code: str, reason: str, reply: str) -> CapabilityRoute:
    return CapabilityRoute(
        action="clarify",
        category="unknown",
        profile_id=None,
        reason_code=reason_code,
        reason=reason,
        reply=reply,
    )


def _route(
    category: CapabilityCategory,
    profile_id: str,
    reason_code: str,
    reason: str,
) -> CapabilityRoute:
    if not _implemented(profile_id):
        return _reject(
            category,
            "reject_profile_planned",
            "目标能力档位尚未实现，不能接单。",
            profile_planned_copy(),
        )
    return CapabilityRoute(
        action="route",
        category=category,
        profile_id=profile_id,
        reason_code=reason_code,
        reason=reason,
    )


def profile_planned_copy() -> str:
    """Rejection copy for a planned profile, listing only currently implemented ones."""
    implemented = [
        pid
        for pid in (PROFILE_L1_REACT, PROFILE_L1_VUE, PROFILE_L0_STATIC, PROFILE_L2_PWA)
        if _implemented(pid)
    ]
    if not implemented:
        return "这个能力档位尚未开放。目前没有已开放的应用档位，请稍后再试。"
    names = [
        _PROFILE_USER_LABELS.get(pid, str(PROFILES[pid]["display_name"]))
        for pid in implemented
    ]
    if len(names) == 1:
        return f"这个能力档位尚未开放。目前只支持 {names[0]}，可以改用 {names[0]} 实现。"
    joined = "、".join(names[:-1]) + f" 和{names[-1]}"
    count = _CN_COUNT_WORDS.get(len(names), str(len(names)))
    return (
        f"这个能力档位尚未开放。目前只支持 {joined} {count}类应用，"
        f"可以改用这{count}类方案实现。"
    )


# Backwards-compatible default for importers; routing computes the live copy.
COPY_PROFILE_PLANNED = profile_planned_copy()


def _normalized(text: Any) -> tuple[str, str]:
    raw = text.strip().lower() if isinstance(text, str) else ""
    if not raw:
        return "", ""
    cleaned = strip_negated_unsupported(raw)
    return cleaned, re.sub(r"\s+", "", cleaned)


def _is_native_app(lower: str, compact: str) -> bool:
    stripped_lower = _NATIVE_STYLE_RE.sub(" ", lower)
    stripped_compact = re.sub(r"\s+", "", _NATIVE_STYLE_RE.sub(" ", compact))
    if any(token in stripped_compact for token in _NATIVE_TOKENS):
        return True
    return bool(
        _NATIVE_STACK_WORD_RE.search(stripped_lower)
        or _NATIVE_STACK_WORD_RE.search(stripped_compact)
        or _NATIVE_OS_APP_RE.search(stripped_lower)
        or _NATIVE_OS_APP_RE.search(stripped_compact)
    )


def _is_backend(lower: str, compact: str) -> bool:
    if any(token in lower or token in compact for token in _BACKEND_FRAMEWORKS):
        return True
    if any(token in lower or token in compact for token in _BACKEND_WORDS):
        return True
    if (
        _BACKEND_SSR_RE.search(lower)
        or _BACKEND_SSR_RE.search(compact)
        or _BACKEND_VUE_SSR_RE.search(lower)
        or _BACKEND_VUE_SSR_RE.search(compact)
    ):
        return True
    for runtime in _BACKEND_RUNTIMES:
        if runtime not in lower and runtime not in compact:
            continue
        if runtime in ("python", "nodejs", "node.js") and any(
            cue in lower or cue in compact for cue in _TEACHING_CUES
        ):
            continue
        if runtime in ("python", "nodejs", "node.js"):
            return True
        if any(cue in lower or cue in compact for cue in _BACKEND_CUES):
            return True
    return False


def _is_pwa(lower: str, compact: str) -> bool:
    return any(token in lower or token in compact for token in _PWA_TOKENS)


def _is_vue(lower: str, compact: str) -> bool:
    return any(token in lower or token in compact for token in _VUE_TOKENS)


def _is_other_framework(lower: str, compact: str) -> bool:
    return bool(_OTHER_FRAMEWORK_RE.search(lower) or _OTHER_FRAMEWORK_RE.search(compact))


def _is_vague(compact: str) -> bool:
    return any(pattern.match(compact) for pattern in _VAGUE_PATTERNS)


def route_request_capability(text: Any) -> CapabilityRoute:
    """Classify request stack/shape before Milo accepts or creates a version."""
    lower, compact = _normalized(text)
    if not compact:
        return _clarify(
            "clarify_vague_request",
            "请求内容为空或无法识别，需要先澄清。",
            COPY_VAGUE_REQUEST,
        )
    if _is_native_app(lower, compact):
        return _reject(
            "native_app",
            "reject_native_app",
            "请求需要原生手机 App 打包，属于明确非目标。",
            COPY_NATIVE_APP,
        )
    if _is_backend(lower, compact):
        return _reject(
            "backend",
            "reject_backend_planned",
            "请求需要独立后端服务，后端档位尚未开放（计划中的 L3/L4）。",
            COPY_BACKEND_PLANNED,
        )
    if _is_other_framework(lower, compact):
        return _reject(
            "other_framework",
            "reject_other_framework",
            "请求要求使用当前未支持的前端框架。",
            COPY_OTHER_FRAMEWORK,
        )
    if _is_pwa(lower, compact):
        if has_explicit_frontend_framework(lower, compact):
            return _reject(
                "pwa",
                "reject_pwa_framework_planned",
                "请求要求用前端框架实现 PWA；框架 + PWA 档位尚未实现。",
                COPY_PWA_FRAMEWORK_PLANNED,
            )
        return _route(
            "pwa",
            PROFILE_L2_PWA,
            "route_pwa",
            "请求需要 PWA（可安装/离线壳），路由到 L2 PWA 档位。",
        )
    if _is_vue(lower, compact):
        return _route(
            "vue",
            PROFILE_L1_VUE,
            "route_vue",
            "请求明确要求使用 Vue 3，路由到 L1 Vue 档位。",
        )
    if _is_vague(compact):
        return _clarify(
            "clarify_vague_request",
            "请求过于含糊，无法确定要做什么，需要先澄清。",
            COPY_VAGUE_REQUEST,
        )
    if profile_for_request_text(lower)["id"] == PROFILE_L0_STATIC:
        return _route(
            "static_html",
            PROFILE_L0_STATIC,
            "route_static_html",
            "请求明确要求纯静态 HTML/CSS/JS，路由到 L0 纯静态档位。",
        )
    if any(token in compact for token in _REACT_TOKENS):
        return _route(
            "react",
            PROFILE_L1_REACT,
            "route_react",
            "请求明确要求 React，路由到 L1 React 档位。",
        )
    return _route(
        "unknown",
        PROFILE_L1_REACT,
        "route_unknown_default",
        "未识别到具体技术栈，沿用项目现有档位或默认 React 档位。",
    )


def explicit_route_profile(route: Any) -> str | None:
    """Profile id the router explicitly chose (only for explicit stack signals).

    ``unknown`` defaults stay on the project's existing profile provenance so a
    generic follow-up on an L0 project is not silently upgraded to L1.
    """
    if not isinstance(route, dict) or route.get("action") != "route":
        return None
    if route.get("category") not in ("static_html", "react", "vue", "pwa"):
        return None
    profile_id = route.get("profile_id")
    if isinstance(profile_id, str) and profile_id in PROFILES:
        return profile_id
    return None


def capability_prompt_summary() -> str:
    """Capability boundary text shared by Milo's triage and chat prompts."""
    implemented = sorted(
        f"{PROFILES[pid]['tier']} {PROFILES[pid]['display_name']}（{pid}）"
        for pid in (PROFILE_L0_STATIC, PROFILE_L1_REACT, PROFILE_L1_VUE, PROFILE_L2_PWA)
        if _implemented(pid)
    )
    return (
        "当前可交付的档位只有："
        + "、".join(implemented)
        + "。尚未开放、不要接单："
        "独立后端（Python/FastAPI/服务端接口）、原生手机 App 打包和其他前端框架"
        "（如 Svelte/Angular）。遇到未开放请求时用中文说明支持范围和最近替代方案"
        "（如改用 React、Vue 3、纯静态 HTML、PWA 或导出源码），不要创建版本或进入修复循环。"
    )


def failure_is_retryable(error_code: str | None) -> bool:
    """Only recoverable failures can be retried as-is (#154/#156)."""
    return (error_code or "").strip() not in NON_RETRYABLE_FAILURE_CODES
