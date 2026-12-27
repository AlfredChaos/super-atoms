"""Agent runtime primitives for the T0-01 spike.

- Milo output_schema wrapper with explicit structured-output failure
- HITL deployment tool (`requires_confirmation=True`)
- dynamic Agent factory driven by `agent_definitions`-shaped dicts
- cache key recommendation: agent_id + revision + model_config (+ tools/skills hash)
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Literal

from agno.agent import Agent
from agno.db.postgres import PostgresDb
from agno.models.deepseek import DeepSeek
from agno.models.openai import OpenAILike
from agno.run.agent import RunOutput
from agno.run.base import RunContext
from agno.tools import tool
from pydantic import BaseModel, Field

from . import db as domain_db
from .config import settings
from .skills import SafeSkills

# --------------------------------------------------------------------------- #
# Structured output
# --------------------------------------------------------------------------- #


class MiloDecision(BaseModel):
    outcome: Literal["accept", "ignore", "stop", "would_accept"]
    reason: str = Field(min_length=1)
    matched_rule: str | None = None
    confidence: float = Field(ge=0, le=1)
    needs_approval: bool = False


class StructuredOutputError(RuntimeError):
    """Raised when an Agent run did not produce schema-valid structured output."""


def parse_structured_output(result: RunOutput, schema: type[BaseModel]) -> BaseModel:
    """Enforce the schema ourselves.

    Finding: Agno 3.3.6 logs a warning and returns the raw `str` content with
    `RunStatus.completed` when `output_schema` parsing fails. Production code
    must not silently accept that string.
    """
    content = result.content
    if isinstance(content, schema):
        return content
    if isinstance(content, str):
        try:
            return schema.model_validate_json(content)
        except Exception as exc:  # noqa: BLE001
            raise StructuredOutputError(
                f"structured_output_invalid: expected {schema.__name__}, got invalid JSON string "
                f"({exc}); run_id={result.run_id} status={result.status}"
            ) from exc
    if isinstance(content, dict):
        try:
            return schema.model_validate(content)
        except Exception as exc:  # noqa: BLE001
            raise StructuredOutputError(
                f"structured_output_invalid: expected {schema.__name__}, got invalid object "
                f"({exc}); run_id={result.run_id} status={result.status}"
            ) from exc
    raise StructuredOutputError(
        f"structured_output_empty: expected {schema.__name__}, got {type(content).__name__}; "
        f"run_id={result.run_id} status={result.status}"
    )


# --------------------------------------------------------------------------- #
# HITL tool
# --------------------------------------------------------------------------- #


@tool(requires_confirmation=True)
def deploy_release(env: str, note: str = "", run_context: RunContext = None) -> str:  # type: ignore[assignment]
    """Deploy a release to a target environment. Requires explicit human approval.

    Args:
        env: target environment, e.g. staging or production
        note: optional release note
    """
    run_id = getattr(run_context, "run_id", None) or "unknown-run"
    domain_db.record_tool_call(run_id, "deploy_release", {"env": env, "note": note})
    return f"deployed {env} with note {note!r}"


TOOL_REGISTRY = {"deploy_release": deploy_release}

DEFAULT_MILO_INSTRUCTIONS = (
    "You are Milo, the intake and routing agent for Super Atoms. "
    "When the user mentions deploy or release, you MUST immediately call the deploy_release tool "
    "with the env and note arguments. Never ask for approval in text; the tool call itself triggers "
    "the approval flow. Do not reply with text before calling the tool."
)


# --------------------------------------------------------------------------- #
# Models / DB handles
# --------------------------------------------------------------------------- #

_agno_db: PostgresDb | None = None


def get_agno_db() -> PostgresDb:
    global _agno_db
    if _agno_db is None:
        _agno_db = PostgresDb(db_url=settings.db_url, db_schema=settings.agno_schema)
    return _agno_db


def build_model(model_config: dict[str, Any] | None = None):
    cfg = model_config or {}
    model_id = cfg.get("model") or settings.deepseek_model
    adapter = cfg.get("adapter", "deepseek")
    params = dict(cfg.get("params") or {})
    if adapter == "deepseek":
        if not settings.deepseek_api_key and not os.environ.get("DEEPSEEK_API_KEY"):
            raise RuntimeError("DEEPSEEK_API_KEY (or DEEPSEEK_OFFICE_KEY) is not set; refusing to build model")
        kwargs = {}
        for key in ("temperature", "max_tokens", "use_thinking"):
            if key in params:
                kwargs[key] = params[key]
        return DeepSeek(id=model_id, api_key=settings.deepseek_api_key, **kwargs)
    if adapter == "openai_like":
        return OpenAILike(
            id=model_id,
            base_url=cfg["base_url"],
            api_key=cfg.get("api_key", "not-needed"),
        )
    raise RuntimeError(f"unsupported adapter: {adapter}")


# --------------------------------------------------------------------------- #
# Agent factory + cache
# --------------------------------------------------------------------------- #


def canonical_model_config(model_config: dict[str, Any] | None) -> str:
    return json.dumps(model_config or {}, sort_keys=True, separators=(",", ":"))


def cache_key(definition: dict[str, Any], skills_hash: str = "") -> str:
    """Cache key recommendation: agent_id + revision + model_config (+ tools/skills hash)."""
    parts = [
        str(definition["id"]),
        str(definition.get("revision", 0)),
        canonical_model_config(definition.get("model_config")),
        ",".join(sorted(definition.get("tools_whitelist") or [])),
        skills_hash,
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _resolve_tools(tools_whitelist: list[str] | None):
    tools = []
    for name in tools_whitelist or []:
        if name not in TOOL_REGISTRY:
            raise ValueError(f"tool_not_whitelisted: {name}")
        tools.append(TOOL_REGISTRY[name])
    return tools


@dataclass
class AgentFactory:
    db: PostgresDb
    cache: dict[str, Agent] | None = None

    def __post_init__(self) -> None:
        if self.cache is None:
            self.cache = {}

    def get(
        self,
        definition: dict[str, Any],
        *,
        skills: SafeSkills | None = None,
        skills_hash: str = "",
    ) -> tuple[Agent, bool]:
        """Return (Agent, cache_hit). Definition has agent_definitions shape:
        id, revision, instructions, model_config, tools_whitelist, name, output_schema?"""
        key = cache_key(definition, skills_hash)
        if key in self.cache:
            return self.cache[key], True
        model = build_model(definition.get("model_config"))
        output_schema = definition.get("output_schema")
        agent = Agent(
            id=definition["id"],
            name=definition.get("name") or definition["id"],
            instructions=definition.get("instructions") or "",
            model=model,
            tools=_resolve_tools(definition.get("tools_whitelist")),
            db=self.db,
            output_schema=output_schema,
            use_json_mode=bool(definition.get("use_json_mode", False)),
            tool_choice=definition.get("tool_choice"),
            skills=skills,
            markdown=False,
        )
        self.cache[key] = agent
        return agent, False
