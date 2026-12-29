"""Request/response models for agent configuration endpoints (docs/api/04)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AgentSkillSummary(BaseModel):
    owner_skill_id: str
    slug: str
    name: str


class EffectiveModel(BaseModel):
    provider_id: str
    adapter: str
    model: str
    source: str


class AgentModelConfigOut(BaseModel):
    provider_config_id: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class ToolGrantOut(BaseModel):
    id: str
    agent_definition_id: str
    kind: str
    connector_account_id: str | None = None
    provider_config_id: str | None = None
    toolkit: str
    tools: list[str]
    write_policy: str
    enabled: bool


class AgentSummaryOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    project_id: str | None = None
    key: str
    name: str
    role: str
    description: str
    avatar: str
    instructions: str
    soul: str = ""
    agent_model_config: AgentModelConfigOut = Field(alias="model_config")
    effective_model: EffectiveModel | None = None
    tools_whitelist: list[str]
    revision: int
    skills: list[AgentSkillSummary] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class AgentOut(AgentSummaryOut):
    tool_grants: list[ToolGrantOut] = Field(default_factory=list)


class AgentListResponse(BaseModel):
    items: list[AgentSummaryOut]


class AgentPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    instructions: Any = None
    soul: Any = None
    agent_model_config: Any = Field(default=None, alias="model_config")
    # Declared read-only fields so PATCH can return 422 readonly_field explicitly.
    key: Any = None
    name: Any = None
    role: Any = None
    description: Any = None
    avatar: Any = None
    tools_whitelist: Any = None
    revision: Any = None
    skills: Any = None
    tool_grants: Any = None
    project_id: Any = None
    is_template: Any = None
    template_key: Any = None
    owner_token_hash: Any = None
    created_at: Any = None
    updated_at: Any = None
    api_key: Any = None


class AgentSkillsPutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_ids: list[Any]


class AgentSkillsPutResponse(BaseModel):
    items: list[AgentSkillSummary]
    revision: int
