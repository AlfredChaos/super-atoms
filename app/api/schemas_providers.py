"""Request/response models for provider registry and LLM settings (docs/api/07)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ProviderOut(BaseModel):
    id: str
    kind: str
    scope: str
    is_default: bool
    adapter: str
    label: str
    base_url: str | None = None
    api_key_ref: str
    default_model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    enabled: bool
    read_only: bool
    created_at: str | None = None
    updated_at: str | None = None


class ProviderListResponse(BaseModel):
    kind: str
    items: list[ProviderOut]
    system_default_provider_id: str | None = None
    owner_default_provider_id: str | None = None


class SecretRefOut(BaseModel):
    ref: str
    configured: bool
    kind: str


class SecretRefsResponse(BaseModel):
    items: list[SecretRefOut]


class ProviderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["llm", "media"] = "llm"
    label: str
    adapter: str
    base_url: str | None = None
    # Optional only for kind=media + adapter=mock; real adapters still require it.
    api_key_ref: str | None = None
    default_model: str
    params: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, Any] | None = None
    enabled: bool = True
    # Declared so we can reject plaintext keys explicitly without echoing them.
    api_key: Any = None


class ProviderPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    base_url: str | None = None
    api_key_ref: str | None = None
    default_model: str | None = None
    params: dict[str, Any] | None = None
    capabilities: dict[str, Any] | None = None
    enabled: bool | None = None
    kind: Any = None
    scope: Any = None
    adapter: Any = None
    id: Any = None
    is_default: Any = None
    read_only: Any = None
    api_key: Any = None


class ProviderTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str | None = None


class ProviderDeleteResponse(BaseModel):
    deleted: bool
    id: str


class LlmSettingsResponse(BaseModel):
    owner_default_provider_id: str | None = None
    system_default_provider_id: str | None = None
    effective_provider_id: str | None = None
    effective_model: str | None = None


class LlmSettingsPutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_provider_id: str | None
    default_model: str | None = None
