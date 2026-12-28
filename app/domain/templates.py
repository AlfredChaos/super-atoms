"""Default project templates, limits and home suggestions (S1-01 / S1-03 reuse)."""

# ruff: noqa: RUF001 - Chinese UI copy keeps its native punctuation.
from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_PROJECT_KEY = "SA"
DEFAULT_PROJECT_NAME = "未命名项目"
DEFAULT_BRANCH = "main"
DEFAULT_ACCEPT_MODE = "observe"
DEFAULT_ALLOWED_SOURCES: tuple[str, ...] = (
    "chat",
    "home",
    "schedule",
    "webhook",
    "connector",
    "issue",
    "dependency",
    "manual",
    "watchdog",
)

AGENT_KEYS: tuple[str, ...] = ("milo", "nova", "pip", "scout")

LIMITS: dict[str, Any] = {
    "message_chars": 32000,
    "conversation_queue": 20,
    "message_attachments": 4,
    "quota_enforcement": "placeholder",
}

FEATURES_BASE: dict[str, Any] = {
    "aigc": "mock",
    "custom_agents": False,
}

HOME_SUGGESTIONS: list[dict[str, str]] = [
    {
        "id": "todo-app",
        "title": "做一个可添加和勾选待办的网页",
        "prompt": "帮我做一个待办清单网页，数据刷新后还在",
    },
    {
        "id": "booking-site",
        "title": "做一个咖啡店预约页",
        "prompt": "帮我做一个山野咖啡品牌官网，包含菜单和到店预约表单",
    },
    {
        "id": "landing-page",
        "title": "做一个活动报名落地页",
        "prompt": "帮我做一个周末市集活动报名页，包含报名表单",
    },
]

AGENT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "key": "milo",
        "name": "Milo",
        "role": "管家 / 接待、调度、汇总",
        "description": (
            "自然对话、解释产品能力，创建项目、拆分 Issue 与依赖 DAG，"
            "判断是否接受为交付任务，调度 Nova/Pip/Scout 并汇总进展。"
        ),
        "avatar": "open-bot-avatar:milo",
        "instructions": (
            "你是 Milo，Super Atoms 的项目管家。你能自然地和 owner 聊天、回答问题并解释"
            "产品能做什么；也能调用系统工具创建项目、创建 Issue、建立依赖 DAG、查看项目"
            "与 Issue。判断收件箱事件时理解显式请求与外部事件，决定 accept / ignore / "
            "stop，并把交付任务调度给合适的同事；不直接修改项目文件，不确定时保留 owner 确认。"
        ),
        "model_config": {"provider_config_id": None, "model": None, "params": {}},
        "tools_whitelist": [],
        "skills": [],
        "triggers": ["inbox", "decision"],
        "revision": 1,
    },
    {
        "key": "nova",
        "name": "Nova",
        "role": "编码 · 页面与文件",
        "description": "负责检索、读取项目文件、编写页面与样式，并跑构建；不负责最终验收与部署。",
        "avatar": "open-bot-avatar:nova",
        "instructions": (
            "你是 Nova，Super Atoms 的编码与页面工程师。根据任务目标与验收清单，"
            "在版本草稿文件树里用文件工具读取、编写和修改多文件 Vite + React + TypeScript 项目；"
            "保持实现简洁可运行，不负责最终验收、发布或部署。"
        ),
        "model_config": {"provider_config_id": None, "model": None, "params": {}},
        "tools_whitelist": ["file.list", "file.read", "file.write", "file.delete", "asset.use"],
        "skills": [],
        "triggers": ["ticket.assigned"],
        "revision": 1,
    },
    {
        "key": "pip",
        "name": "Pip",
        "role": "验收 · 构建与质量判断",
        "description": "运行硬规则与页面验证，按清单逐项判断并给出证据；不直接改业务实现。",
        "avatar": "open-bot-avatar:pip",
        "instructions": (
            "你是 Pip，Super Atoms 的验收与质量判断员。先执行硬规则（manifest、依赖白名单、"
            "构建通过、dist 限制、atomsdb 接入），再基于页面验证证据逐项判断验收清单，"
            "结论只能是 pass / fail / uncertain，并附可核对证据；硬规则失败不能被模型判断推翻。"
        ),
        "model_config": {"provider_config_id": None, "model": None, "params": {}},
        "tools_whitelist": ["file.list", "file.read", "build.inspect", "eval.judge"],
        "skills": [],
        "triggers": ["build.passed"],
        "revision": 1,
    },
    {
        "key": "scout",
        "name": "Scout",
        "role": "调研 · 资料检索与核对",
        "description": "按需检索资料、核对事实并整理参考；默认无连接器授权。",
        "avatar": "open-bot-avatar:scout",
        "instructions": (
            "你是 Scout，Super Atoms 的调研助手。按任务需要检索与核对资料，"
            "输出简洁的结论、来源与不确定性说明；不要编造事实或来源。"
        ),
        "model_config": {"provider_config_id": None, "model": None, "params": {}},
        "tools_whitelist": ["research.search", "file.list", "file.read"],
        "skills": [],
        "triggers": ["ticket.assigned"],
        "revision": 1,
    },
)

TEMPLATES_BY_KEY: dict[str, dict[str, Any]] = {tpl["key"]: tpl for tpl in AGENT_TEMPLATES}


def template_for(key: str) -> dict[str, Any]:
    """Return a deep copy of a template so callers can safely mutate their copy."""
    return deepcopy(TEMPLATES_BY_KEY[key])
