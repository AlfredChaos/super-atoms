"""Request/response models for skill catalog and owner skills (docs/api/04)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SkillFileMeta(BaseModel):
    path: str
    bytes: int
    sha256: str


class SkillCatalogItemOut(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    category: str
    icon: str | None = None
    source_type: str
    repo_url: str | None = None
    path: str
    ref: str | None = None
    license: str | None = None
    verified: bool
    installed: bool
    installed_skill_id: str | None = None


class SkillCatalogItemDetailOut(SkillCatalogItemOut):
    files_preview: list[SkillFileMeta] = Field(default_factory=list)


class SkillCatalogListResponse(BaseModel):
    items: list[SkillCatalogItemOut]
    next_cursor: str | None = None


class OwnerSkillOut(BaseModel):
    id: str
    catalog_id: str | None = None
    slug: str
    name: str
    description: str
    source_type: str | None = None
    source: dict[str, Any] = Field(default_factory=dict)
    content_sha256: str | None = None
    license: str | None = None
    file_count: int
    total_bytes: int
    files: list[dict[str, Any]] = Field(default_factory=list)
    installed_at: str | None = None
    updated_at: str | None = None


class OwnerSkillListResponse(BaseModel):
    items: list[OwnerSkillOut]


class SkillFileContentOut(BaseModel):
    path: str
    content: str
    bytes: int
    sha256: str


class OwnerSkillDeleteResponse(BaseModel):
    removed: bool
    owner_skill_id: str
    affected_agents: list[str]
