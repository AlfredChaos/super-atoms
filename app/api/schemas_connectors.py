"""Request/response schemas for W2-04 connector + tool-grant endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ConnectorConnectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    toolkit: str


class ConnectorConnectMockResponse(BaseModel):
    mode: str
    account: dict[str, Any]
    auth_url: str | None = None


class ConnectorConnectOAuthResponse(BaseModel):
    mode: str
    request_id: str
    card_id: str
    auth_url: str
    expires_at: str


class ConnectorOAuthCallbackError(BaseModel):
    code: str
    message: str


class ConnectorOAuthCallbackResponse(BaseModel):
    ok: bool
    status: str | None = None
    account: dict[str, Any] | None = None
    error: ConnectorOAuthCallbackError | None = None


class ToolGrantInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kind: str
    connector_account_id: str | None = None
    provider_config_id: str | None = None
    toolkit: str | None = None
    tools: list[str] = []
    write_policy: str | None = None
    enabled: bool = True


class ToolGrantsPutRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    grants: list[Any]
