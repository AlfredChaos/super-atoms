"""World Canvas endpoints (docs/api/06): snapshot, viewport, nodes, groups."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.canvas import (
    canvas_snapshot,
    create_group,
    create_node,
    delete_group,
    delete_node,
    patch_group,
    patch_node,
    update_viewport,
)
from app.domain.conversations import project_agents

router = APIRouter(tags=["canvas"])


class ViewportPatchRequest(BaseModel):
    x: float
    y: float
    zoom: float
    base_revision: int


class NodeCreateRequest(BaseModel):
    item_type: str
    ref_id: str
    x: float = 0
    y: float = 0
    width: float = 160
    height: float = 100
    z_index: int = 0
    group_id: str | None = None
    data: dict[str, Any] | None = None
    base_revision: int


class NodePatchRequest(BaseModel):
    x: float | None = None
    y: float | None = None
    width: float | None = None
    height: float | None = None
    z_index: int | None = None
    group_id: str | None = None
    data: dict[str, Any] | None = None
    base_revision: int


class GroupCreateRequest(BaseModel):
    label: str
    x: float = 0
    y: float = 0
    width: float = 300
    height: float = 200
    z_index: int = 0
    base_revision: int


class GroupPatchRequest(BaseModel):
    label: str | None = None
    x: float | None = None
    y: float | None = None
    width: float | None = None
    height: float | None = None
    z_index: int | None = None
    base_revision: int


@router.get("/api/projects/{project_id}/canvas", summary="Get the canvas snapshot")
def get_canvas(
    project_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    project_agents(session, project.id)
    snapshot = canvas_snapshot(session, project)
    session.commit()
    return snapshot


@router.patch("/api/projects/{project_id}/canvas/viewport", summary="Save canvas viewport")
def patch_canvas_viewport(
    project_id: str,
    payload: ViewportPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        result = update_viewport(
            session,
            project,
            x=payload.x,
            y=payload.y,
            zoom=payload.zoom,
            base_revision=payload.base_revision,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result


@router.post(
    "/api/projects/{project_id}/canvas/nodes", status_code=201, summary="Place a canvas node"
)
def create_canvas_node(
    project_id: str,
    payload: NodeCreateRequest,
    response: Response,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        node, created, revision = create_node(
            session,
            project,
            item_type=payload.item_type,
            ref_id=payload.ref_id,
            x=payload.x,
            y=payload.y,
            width=payload.width,
            height=payload.height,
            z_index=payload.z_index,
            group_id=payload.group_id,
            data=payload.data,
            base_revision=payload.base_revision,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    if not created:
        response.status_code = 200
    return {"revision": revision, "node": node}


@router.patch("/api/projects/{project_id}/canvas/nodes/{node_id}", summary="Update a canvas node")
def patch_canvas_node(
    project_id: str,
    node_id: str,
    payload: NodePatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    fields = payload.model_dump(exclude_unset=True)
    base_revision = fields.pop("base_revision")
    try:
        result = patch_node(
            session, project, node_id, fields=fields, base_revision=base_revision
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result


@router.delete("/api/projects/{project_id}/canvas/nodes/{node_id}", summary="Delete a canvas node")
def delete_canvas_node(
    project_id: str,
    node_id: str,
    base_revision: int = Query(...),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        result = delete_node(session, project, node_id, base_revision=base_revision)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result


@router.post(
    "/api/projects/{project_id}/canvas/groups", status_code=201, summary="Create a canvas group"
)
def create_canvas_group(
    project_id: str,
    payload: GroupCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        group, revision = create_group(
            session,
            project,
            label=payload.label,
            x=payload.x,
            y=payload.y,
            width=payload.width,
            height=payload.height,
            z_index=payload.z_index,
            base_revision=payload.base_revision,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return {"revision": revision, "group": group}


@router.patch(
    "/api/projects/{project_id}/canvas/groups/{group_id}", summary="Update a canvas group"
)
def patch_canvas_group(
    project_id: str,
    group_id: str,
    payload: GroupPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    fields = payload.model_dump(exclude_unset=True)
    base_revision = fields.pop("base_revision")
    try:
        result = patch_group(
            session, project, group_id, fields=fields, base_revision=base_revision
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result


@router.delete(
    "/api/projects/{project_id}/canvas/groups/{group_id}", summary="Delete a canvas group"
)
def delete_canvas_group(
    project_id: str,
    group_id: str,
    base_revision: int = Query(...),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        result = delete_group(session, project, group_id, base_revision=base_revision)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return result
