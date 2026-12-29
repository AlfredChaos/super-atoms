"""Request/response schemas for W2-04 connector + tool-grant endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ConnectorConnectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    toolkit: str


class ToolGrantsPutRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    grants: list[Any]
