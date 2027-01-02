"""World Canvas domain: snapshots, optimistic writes and derived edges (docs/api/06).

Canvas stores only placement (``canvas_items``), groups (``canvas_groups``) and
the per-project viewport/revision on ``projects``. Edges are always derived from
domain relations (versions, version_assets, cards, tickets, assignments) and are
never persisted.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domain.events import append_event
from app.domain.locks import lock_project
from app.domain.models import (
    AgentDefinition,
    Assignment,
    CanvasGroup,
    CanvasItem,
    Card,
    Project,
    Ticket,
    Version,
    VersionAsset,
)
from app.domain.serialize import iso

CANVAS_ITEM_TYPES = ("version", "preview", "card", "bot", "asset")
MATERIAL_GROUP_LABEL = "素材"
ACTIVE_TICKET_STAGES = ("queued", "working", "awaiting_answer", "awaiting_review", "blocked")

X_MIN, X_MAX = -100000.0, 100000.0
NODE_WIDTH_MIN, NODE_WIDTH_MAX = 40.0, 2000.0
NODE_HEIGHT_MIN, NODE_HEIGHT_MAX = 40.0, 2000.0
GROUP_WIDTH_MIN, GROUP_WIDTH_MAX = 80.0, 4000.0
GROUP_HEIGHT_MIN, GROUP_HEIGHT_MAX = 80.0, 4000.0
Z_MIN, Z_MAX = 0, 10000
ZOOM_MIN, ZOOM_MAX = 0.25, 4.0


def _now() -> datetime:
    return datetime.now(UTC)


def _num(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AppError(
            "validation_error",
            f"{field} must be a number",
            status_code=422,
            details={"field": field},
        )
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise AppError(
            "validation_error",
            f"{field} must be finite",
            status_code=422,
            details={"field": field},
        )
    return number


def _int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AppError(
            "validation_error",
            f"{field} must be an integer",
            status_code=422,
            details={"field": field},
        )
    return int(value)


def _validate_xy(x: Any, y: Any) -> tuple[float, float]:
    fx = _num(x, "x")
    fy = _num(y, "y")
    for name, value in (("x", fx), ("y", fy)):
        if value < X_MIN or value > X_MAX:
            raise AppError(
                "validation_error",
                f"{name} must be within {int(X_MIN)}..{int(X_MAX)}",
                status_code=422,
                details={"field": name},
            )
    return fx, fy


def _validate_size(width: Any, height: Any, *, group: bool = False) -> tuple[float, float]:
    w = _num(width, "width")
    h = _num(height, "height")
    wmin, wmax = (GROUP_WIDTH_MIN, GROUP_WIDTH_MAX) if group else (NODE_WIDTH_MIN, NODE_WIDTH_MAX)
    hmin, hmax = (
        (GROUP_HEIGHT_MIN, GROUP_HEIGHT_MAX) if group else (NODE_HEIGHT_MIN, NODE_HEIGHT_MAX)
    )
    if w < wmin or w > wmax:
        raise AppError(
            "validation_error",
            f"width must be within {int(wmin)}..{int(wmax)}",
            status_code=422,
            details={"field": "width"},
        )
    if h < hmin or h > hmax:
        raise AppError(
            "validation_error",
            f"height must be within {int(hmin)}..{int(hmax)}",
            status_code=422,
            details={"field": "height"},
        )
    return w, h


def _validate_z(value: Any) -> int:
    z = _int(value, "z_index")
    if z < Z_MIN or z > Z_MAX:
        raise AppError(
            "validation_error",
            f"z_index must be within {Z_MIN}..{Z_MAX}",
            status_code=422,
            details={"field": "z_index"},
        )
    return z


def _validate_data(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AppError(
            "validation_error",
            "data must be an object",
            status_code=422,
            details={"field": "data"},
        )
    import json

    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 8 * 1024:
        raise AppError(
            "validation_error",
            "data must not exceed 8KB",
            status_code=422,
            details={"field": "data"},
        )
    return value


def normalize_viewport(raw: Any) -> dict[str, float]:
    source = raw if isinstance(raw, dict) else {}
    try:
        x = float(source.get("x", 0))
    except (TypeError, ValueError):
        x = 0.0
    try:
        y = float(source.get("y", 0))
    except (TypeError, ValueError):
        y = 0.0
    try:
        zoom = float(source.get("zoom", 1))
    except (TypeError, ValueError):
        zoom = 1.0
    return {"x": x, "y": y, "zoom": zoom}


def group_dict(group: CanvasGroup) -> dict[str, Any]:
    return {
        "id": str(group.id),
        "project_id": str(group.project_id),
        "label": group.label,
        "x": float(group.x),
        "y": float(group.y),
        "width": float(group.width),
        "height": float(group.height),
        "z_index": int(group.z_index),
        "created_at": iso(group.created_at),
        "updated_at": iso(group.updated_at),
    }


def node_dict(node: CanvasItem) -> dict[str, Any]:
    return {
        "id": str(node.id),
        "project_id": str(node.project_id),
        "item_type": node.item_type,
        "ref_id": str(node.ref_id),
        "x": float(node.x),
        "y": float(node.y),
        "width": float(node.width),
        "height": float(node.height),
        "z_index": int(node.z_index),
        "group_id": str(node.group_id) if node.group_id else None,
        "data": node.data if isinstance(node.data, dict) else {},
        "created_at": iso(node.created_at),
        "updated_at": iso(node.updated_at),
    }


# --------------------------------------------------------------------------- #
# Snapshot + derived edges
# --------------------------------------------------------------------------- #
def derived_edges(session: Session, project_id: uuid.UUID) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []

    versions = list(
        session.scalars(
            select(Version).where(
                Version.project_id == project_id, Version.deleted_at.is_(None)
            )
        ).all()
    )
    version_ids = {version.id for version in versions}
    for version in versions:
        if version.parent_version_id and version.parent_version_id in version_ids:
            edges.append(
                {
                    "id": f"e:version_parent:{version.id}:{version.parent_version_id}",
                    "source": {"type": "version", "id": str(version.id)},
                    "target": {"type": "version", "id": str(version.parent_version_id)},
                    "edge_type": "version_parent",
                    "label": None,
                    "derived": True,
                }
            )

    preview_nodes = list(
        session.scalars(
            select(CanvasItem)
            .where(CanvasItem.project_id == project_id, CanvasItem.item_type == "preview")
            .order_by(CanvasItem.created_at.asc(), CanvasItem.id.asc())
        ).all()
    )
    for node in preview_nodes:
        if node.ref_id in version_ids:
            edges.append(
                {
                    "id": f"e:preview_version:{node.ref_id}:{node.ref_id}",
                    "source": {"type": "preview", "id": str(node.ref_id)},
                    "target": {"type": "version", "id": str(node.ref_id)},
                    "edge_type": "preview_version",
                    "label": None,
                    "derived": True,
                }
            )

    usage_rows = session.execute(
        select(VersionAsset, Version)
        .join(Version, Version.id == VersionAsset.version_id)
        .where(Version.project_id == project_id, Version.deleted_at.is_(None))
        .order_by(VersionAsset.asset_id.asc(), Version.number.asc(), VersionAsset.path.asc())
    ).all()
    seen_usage: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for version_asset, version in usage_rows:
        key = (version_asset.asset_id, version.id)
        if key in seen_usage:
            continue
        seen_usage.add(key)
        edges.append(
            {
                "id": f"e:asset_version:{version_asset.asset_id}:{version.id}",
                "source": {"type": "asset", "id": str(version_asset.asset_id)},
                "target": {"type": "version", "id": str(version.id)},
                "edge_type": "asset_version",
                "label": f"用于 V{int(version.number)}",
                "derived": True,
            }
        )

    card_rows = session.execute(
        select(Card, Ticket)
        .join(Ticket, Ticket.id == Card.ticket_id)
        .where(Card.project_id == project_id, Ticket.project_id == project_id)
        .order_by(Card.created_at.asc(), Card.id.asc())
    ).all()
    for card, ticket in card_rows:
        edges.append(
            {
                "id": f"e:card_ticket:{card.id}:{ticket.id}",
                "source": {"type": "card", "id": str(card.id)},
                "target": {"type": "ticket", "id": str(ticket.id)},
                "edge_type": "card_ticket",
                "label": None,
                "derived": True,
            }
        )

    bot_rows = session.execute(
        select(Assignment.agent_definition_id, Ticket.id)
        .join(Ticket, Ticket.id == Assignment.ticket_id)
        .where(
            Assignment.project_id == project_id,
            Assignment.agent_definition_id.is_not(None),
            Ticket.project_id == project_id,
            Ticket.stage.in_(ACTIVE_TICKET_STAGES),
        )
        .order_by(Ticket.id.asc(), Assignment.agent_definition_id.asc())
    ).all()
    seen_bots: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for agent_id, ticket_id in bot_rows:
        key = (agent_id, ticket_id)
        if key in seen_bots:
            continue
        seen_bots.add(key)
        edges.append(
            {
                "id": f"e:bot_ticket:{agent_id}:{ticket_id}",
                "source": {"type": "bot", "id": str(agent_id)},
                "target": {"type": "ticket", "id": str(ticket_id)},
                "edge_type": "bot_ticket",
                "label": None,
                "derived": True,
            }
        )
    return edges


def canvas_snapshot(session: Session, project: Project) -> dict[str, Any]:
    groups = list(
        session.scalars(
            select(CanvasGroup)
            .where(CanvasGroup.project_id == project.id)
            .order_by(CanvasGroup.z_index.asc(), CanvasGroup.created_at.asc(), CanvasGroup.id.asc())
        ).all()
    )
    raw_nodes = list(
        session.scalars(
            select(CanvasItem)
            .where(CanvasItem.project_id == project.id)
            .order_by(CanvasItem.z_index.asc(), CanvasItem.created_at.asc(), CanvasItem.id.asc())
        ).all()
    )
    live_version_ids = set(
        session.scalars(
            select(Version.id).where(
                Version.project_id == project.id, Version.deleted_at.is_(None)
            )
        ).all()
    )
    nodes = [
        node
        for node in raw_nodes
        if node.item_type not in ("version", "preview") or node.ref_id in live_version_ids
    ]
    return {
        "project_id": str(project.id),
        "revision": int(project.canvas_revision),
        "viewport": normalize_viewport(project.canvas_viewport),
        "groups": [group_dict(group) for group in groups],
        "nodes": [node_dict(node) for node in nodes],
        "edges": derived_edges(session, project.id),
    }


# --------------------------------------------------------------------------- #
# Optimistic concurrency + event helpers
# --------------------------------------------------------------------------- #
def _lock_project(session: Session, project_id: uuid.UUID) -> Project:
    project = session.scalar(
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def _require_revision(project: Project, base_revision: Any) -> None:
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        raise AppError(
            "validation_error",
            "base_revision must be an integer",
            status_code=422,
            details={"field": "base_revision"},
        )
    current = int(project.canvas_revision)
    if int(base_revision) != current:
        raise AppError(
            "canvas_revision_conflict",
            "Canvas revision is stale; reload and retry",
            status_code=409,
            details={"base_revision": int(base_revision), "current_revision": current},
        )


def _bump_and_emit(
    session: Session,
    project: Project,
    changed: dict[str, Any],
    *,
    emit: bool = True,
) -> int:
    project.canvas_revision = int(project.canvas_revision) + 1
    session.flush()
    if emit:
        append_event(
            session,
            project.id,
            "canvas.updated",
            data={"revision": int(project.canvas_revision), "changed": changed},
        )
    return int(project.canvas_revision)


def _delete_projected_nodes_locked(
    session: Session,
    locked: Project,
    nodes: list[CanvasItem],
    *,
    reason: str,
) -> list[str]:
    if not nodes:
        return []
    node_ids = [str(node.id) for node in nodes]
    session.execute(delete(CanvasItem).where(CanvasItem.id.in_([node.id for node in nodes])))
    session.flush()
    _bump_and_emit(
        session,
        locked,
        {
            "node_ids": node_ids,
            "group_ids": [],
            "change": "node_deleted",
            "reason": reason,
        },
    )
    return node_ids


def remove_projected_nodes(
    session: Session,
    project: Project,
    *,
    item_types: tuple[str, ...],
    ref_ids: set[uuid.UUID],
    reason: str,
) -> list[str]:
    """Delete canvas nodes for refs removed by retention/cleanup.

    Locks the ``projects`` row BEFORE touching ``canvas_items`` so the global
    order stays ``versions -> projects -> canvas_items``; callers invoke this
    only after their version-row writes. When nodes are removed, bumps
    ``canvas_revision`` and emits ``canvas.updated`` in the same transaction.
    """
    locked = _lock_project(session, project.id)
    if not ref_ids:
        return []
    nodes = list(
        session.scalars(
            select(CanvasItem)
            .where(
                CanvasItem.project_id == locked.id,
                CanvasItem.item_type.in_(item_types),
                CanvasItem.ref_id.in_(ref_ids),
            )
            .order_by(CanvasItem.id.asc())
        ).all()
    )
    return _delete_projected_nodes_locked(session, locked, nodes, reason=reason)


def remove_deleted_version_nodes(
    session: Session,
    project: Project,
    *,
    reason: str = "version_deleted",
) -> list[str]:
    """Remove version/preview nodes whose version is soft-deleted or gone."""
    locked = _lock_project(session, project.id)
    live_ids = select(Version.id).where(
        Version.project_id == locked.id, Version.deleted_at.is_(None)
    )
    nodes = list(
        session.scalars(
            select(CanvasItem)
            .where(
                CanvasItem.project_id == locked.id,
                CanvasItem.item_type.in_(("version", "preview")),
                CanvasItem.ref_id.notin_(live_ids),
            )
            .order_by(CanvasItem.id.asc())
        ).all()
    )
    return _delete_projected_nodes_locked(session, locked, nodes, reason=reason)


# --------------------------------------------------------------------------- #
# Public write operations (base_revision enforced)
# --------------------------------------------------------------------------- #
def update_viewport(
    session: Session,
    project: Project,
    *,
    x: Any,
    y: Any,
    zoom: Any,
    base_revision: Any,
) -> dict[str, Any]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    fx, fy = _validate_xy(x, y)
    fzoom = _num(zoom, "zoom")
    if fzoom < ZOOM_MIN or fzoom > ZOOM_MAX:
        raise AppError(
            "validation_error",
            f"zoom must be within {ZOOM_MIN}..{ZOOM_MAX}",
            status_code=422,
            details={"field": "zoom"},
        )
    viewport = {"x": fx, "y": fy, "zoom": fzoom}
    locked.canvas_viewport = viewport
    locked.updated_at = _now()
    revision = _bump_and_emit(
        session, locked, {"viewport_changed": True, "change": "viewport"}
    )
    return {"revision": revision, "viewport": dict(viewport)}


def _validate_ref(
    session: Session,
    project: Project,
    item_type: str,
    ref_id: Any,
) -> uuid.UUID:
    if item_type not in CANVAS_ITEM_TYPES:
        raise AppError(
            "item_type_not_supported",
            f"Canvas item_type {item_type!r} is not supported",
            status_code=422,
            details={"field": "item_type", "item_type": item_type},
        )
    if isinstance(ref_id, uuid.UUID):
        parsed = ref_id
    else:
        try:
            parsed = uuid.UUID(str(ref_id))
        except (TypeError, ValueError):
            parsed = None
    if parsed is None:
        code = {
            "version": "version_not_found",
            "preview": "version_not_found",
            "card": "card_not_found",
            "bot": "agent_not_found",
            "asset": "asset_not_found",
        }[item_type]
        raise AppError(code, f"{item_type} not found", status_code=404)
    if item_type in ("version", "preview"):
        version = session.scalar(
            select(Version).where(
                Version.id == parsed,
                Version.project_id == project.id,
                Version.deleted_at.is_(None),
            )
        )
        if version is None:
            raise AppError("version_not_found", "Version not found", status_code=404)
        if item_type == "preview" and version.status != "verified":
            raise AppError(
                "validation_error",
                "Preview node requires a verified version",
                status_code=422,
                details={"field": "ref_id", "reason": "preview_requires_verified_version"},
            )
    elif item_type == "card":
        card = session.scalar(
            select(Card).where(Card.id == parsed, Card.project_id == project.id)
        )
        if card is None:
            raise AppError("card_not_found", "Card not found", status_code=404)
    elif item_type == "bot":
        agent = session.scalar(
            select(AgentDefinition).where(
                AgentDefinition.id == parsed,
                AgentDefinition.project_id == project.id,
                AgentDefinition.is_template.is_(False),
            )
        )
        if agent is None:
            raise AppError("agent_not_found", "Agent not found", status_code=404)
    elif item_type == "asset":
        from app.domain.models import Asset

        asset = session.scalar(
            select(Asset).where(Asset.id == parsed, Asset.project_id == project.id)
        )
        if asset is None:
            raise AppError("asset_not_found", "Asset not found", status_code=404)
    return parsed


def validate_canvas_group(
    session: Session, project: Project, group_id: Any
) -> uuid.UUID | None:
    if group_id is None or group_id == "":
        return None
    try:
        parsed = uuid.UUID(str(group_id))
    except (TypeError, ValueError) as exc:
        raise AppError(
            "canvas_group_not_found", "Canvas group not found", status_code=404
        ) from exc
    group = session.scalar(
        select(CanvasGroup).where(
            CanvasGroup.id == parsed, CanvasGroup.project_id == project.id
        )
    )
    if group is None:
        raise AppError("canvas_group_not_found", "Canvas group not found", status_code=404)
    return parsed


def create_node(
    session: Session,
    project: Project,
    *,
    item_type: str,
    ref_id: Any,
    x: Any = 0,
    y: Any = 0,
    width: Any = 160,
    height: Any = 100,
    z_index: Any = 0,
    group_id: Any = None,
    data: Any = None,
    base_revision: Any,
) -> tuple[dict[str, Any], bool, int]:
    """Place an existing object on the canvas.

    Returns ``(node_dict, created, revision)``. Idempotent for existing
    non-preview nodes; posting ``preview`` updates the single preview node.
    """
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    if item_type not in CANVAS_ITEM_TYPES:
        raise AppError(
            "item_type_not_supported",
            f"Canvas item_type {item_type!r} is not supported",
            status_code=422,
            details={"field": "item_type", "item_type": item_type},
        )
    ref_uuid = _validate_ref(session, locked, item_type, ref_id)
    fx, fy = _validate_xy(x, y)
    fw, fh = _validate_size(width, height)
    fz = _validate_z(z_index)
    fdata = _validate_data(data)
    fgroup = validate_canvas_group(session, locked, group_id)

    if item_type == "preview":
        existing_preview = session.scalar(
            select(CanvasItem)
            .where(CanvasItem.project_id == locked.id, CanvasItem.item_type == "preview")
            .order_by(CanvasItem.created_at.asc(), CanvasItem.id.asc())
            .limit(1)
            .with_for_update()
        )
        if existing_preview is not None:
            changed = False
            if existing_preview.ref_id != ref_uuid:
                existing_preview.ref_id = ref_uuid
                changed = True
            # Explicitly provided placement fields are applied on preview POST.
            if existing_preview.group_id != fgroup:
                existing_preview.group_id = fgroup
                changed = True
            if changed:
                existing_preview.updated_at = _now()
                session.flush()
                revision = _bump_and_emit(
                    session,
                    locked,
                    {
                        "node_ids": [str(existing_preview.id)],
                        "group_ids": [],
                        "change": "node_updated",
                    },
                )
            else:
                revision = int(locked.canvas_revision)
            return node_dict(existing_preview), False, revision

    existing = session.scalar(
        select(CanvasItem).where(
            CanvasItem.project_id == locked.id,
            CanvasItem.item_type == item_type,
            CanvasItem.ref_id == ref_uuid,
        )
    )
    if existing is not None:
        return node_dict(existing), False, int(locked.canvas_revision)

    node = CanvasItem(
        project_id=locked.id,
        item_type=item_type,
        ref_id=ref_uuid,
        x=fx,
        y=fy,
        width=fw,
        height=fh,
        z_index=fz,
        group_id=fgroup,
        data=fdata,
    )
    session.add(node)
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {"node_ids": [str(node.id)], "group_ids": [], "change": "node_created"},
    )
    return node_dict(node), True, revision


def _get_node(session: Session, project: Project, node_id: str) -> CanvasItem:
    try:
        parsed = uuid.UUID(str(node_id))
    except (TypeError, ValueError) as exc:
        raise AppError(
            "canvas_node_not_found", "Canvas node not found", status_code=404
        ) from exc
    node = session.scalar(
        select(CanvasItem)
        .where(CanvasItem.id == parsed, CanvasItem.project_id == project.id)
        .with_for_update()
    )
    if node is None:
        raise AppError("canvas_node_not_found", "Canvas node not found", status_code=404)
    return node


def patch_node(
    session: Session,
    project: Project,
    node_id: str,
    *,
    fields: dict[str, Any],
    base_revision: Any,
) -> dict[str, Any]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    node = _get_node(session, locked, node_id)
    mutable = {"x", "y", "width", "height", "z_index", "group_id", "data"}
    updates = {key: value for key, value in fields.items() if key in mutable}
    if not updates:
        raise AppError(
            "validation_error",
            "At least one mutable node field is required",
            status_code=422,
            details={"fields": sorted(mutable)},
        )
    if "x" in updates or "y" in updates:
        node.x, node.y = _validate_xy(
            updates.get("x", node.x), updates.get("y", node.y)
        )
    if "width" in updates or "height" in updates:
        node.width, node.height = _validate_size(
            updates.get("width", node.width), updates.get("height", node.height)
        )
    if "z_index" in updates:
        node.z_index = _validate_z(updates["z_index"])
    if "group_id" in updates:
        node.group_id = validate_canvas_group(session, locked, updates["group_id"])
    if "data" in updates:
        node.data = _validate_data(updates["data"])
    node.updated_at = _now()
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {"node_ids": [str(node.id)], "group_ids": [], "change": "node_updated"},
    )
    return {"revision": revision, "node": node_dict(node)}


def delete_node(
    session: Session, project: Project, node_id: str, *, base_revision: Any
) -> dict[str, Any]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    node = _get_node(session, locked, node_id)
    node_pk = node.id
    session.delete(node)
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {"node_ids": [str(node_pk)], "group_ids": [], "change": "node_deleted"},
    )
    return {"revision": revision, "deleted_node_id": str(node_pk)}


def _validate_label(value: Any) -> str:
    if not isinstance(value, str):
        raise AppError(
            "validation_error",
            "label must be a string",
            status_code=422,
            details={"field": "label"},
        )
    label = value.strip()
    if not 1 <= len(label) <= 60:
        raise AppError(
            "validation_error",
            "label must be 1-60 characters",
            status_code=422,
            details={"field": "label"},
        )
    return label


def create_group(
    session: Session,
    project: Project,
    *,
    label: Any,
    x: Any = 0,
    y: Any = 0,
    width: Any = 300,
    height: Any = 200,
    z_index: Any = 0,
    base_revision: Any,
) -> tuple[dict[str, Any], int]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    clean_label = _validate_label(label)
    fx, fy = _validate_xy(x, y)
    fw, fh = _validate_size(width, height, group=True)
    fz = _validate_z(z_index)
    group = CanvasGroup(
        project_id=locked.id,
        label=clean_label,
        x=fx,
        y=fy,
        width=fw,
        height=fh,
        z_index=fz,
    )
    session.add(group)
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {"node_ids": [], "group_ids": [str(group.id)], "change": "group_created"},
    )
    return group_dict(group), revision


def _get_group(session: Session, project: Project, group_id: str) -> CanvasGroup:
    try:
        parsed = uuid.UUID(str(group_id))
    except (TypeError, ValueError) as exc:
        raise AppError(
            "canvas_group_not_found", "Canvas group not found", status_code=404
        ) from exc
    group = session.scalar(
        select(CanvasGroup)
        .where(CanvasGroup.id == parsed, CanvasGroup.project_id == project.id)
        .with_for_update()
    )
    if group is None:
        raise AppError("canvas_group_not_found", "Canvas group not found", status_code=404)
    return group


def patch_group(
    session: Session,
    project: Project,
    group_id: str,
    *,
    fields: dict[str, Any],
    base_revision: Any,
) -> dict[str, Any]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    group = _get_group(session, locked, group_id)
    mutable = {"label", "x", "y", "width", "height", "z_index"}
    updates = {key: value for key, value in fields.items() if key in mutable}
    if not updates:
        raise AppError(
            "validation_error",
            "At least one mutable group field is required",
            status_code=422,
            details={"fields": sorted(mutable)},
        )
    if "label" in updates:
        group.label = _validate_label(updates["label"])
    if "x" in updates or "y" in updates:
        group.x, group.y = _validate_xy(
            updates.get("x", group.x), updates.get("y", group.y)
        )
    if "width" in updates or "height" in updates:
        group.width, group.height = _validate_size(
            updates.get("width", group.width),
            updates.get("height", group.height),
            group=True,
        )
    if "z_index" in updates:
        group.z_index = _validate_z(updates["z_index"])
    group.updated_at = _now()
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {"node_ids": [], "group_ids": [str(group.id)], "change": "group_updated"},
    )
    return {"revision": revision, "group": group_dict(group)}


def delete_group(
    session: Session, project: Project, group_id: str, *, base_revision: Any
) -> dict[str, Any]:
    locked = _lock_project(session, project.id)
    _require_revision(locked, base_revision)
    group = _get_group(session, locked, group_id)
    group_pk = group.id
    ungrouped = list(
        session.scalars(
            select(CanvasItem.id).where(
                CanvasItem.project_id == locked.id, CanvasItem.group_id == group_pk
            )
        ).all()
    )
    session.execute(
        update(CanvasItem)
        .where(CanvasItem.project_id == locked.id, CanvasItem.group_id == group_pk)
        .values(group_id=None)
    )
    session.delete(group)
    session.flush()
    revision = _bump_and_emit(
        session,
        locked,
        {
            "node_ids": [str(node_id) for node_id in ungrouped],
            "group_ids": [str(group_pk)],
            "change": "group_deleted",
        },
    )
    return {
        "revision": revision,
        "deleted_group_id": str(group_pk),
        "ungrouped_node_ids": [str(node_id) for node_id in ungrouped],
    }


# --------------------------------------------------------------------------- #
# Automatic node projection (domain events)
# --------------------------------------------------------------------------- #
def _ensure_item(
    session: Session,
    project: Project,
    *,
    item_type: str,
    ref_id: uuid.UUID,
    x: float,
    y: float,
    width: float,
    height: float,
    z_index: int,
    group_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> CanvasItem | None:
    existing = session.scalar(
        select(CanvasItem).where(
            CanvasItem.project_id == project.id,
            CanvasItem.item_type == item_type,
            CanvasItem.ref_id == ref_id,
        )
    )
    if existing is not None:
        return None
    item = CanvasItem(
        project_id=project.id,
        item_type=item_type,
        ref_id=ref_id,
        x=float(x),
        y=float(y),
        width=float(width),
        height=float(height),
        z_index=int(z_index),
        group_id=group_id,
        data=data or {},
    )
    session.add(item)
    session.flush()
    return item


def _existing_bot_ref_ids(session: Session, project_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        session.scalars(
            select(CanvasItem.ref_id).where(
                CanvasItem.project_id == project_id,
                CanvasItem.item_type == "bot",
            )
        ).all()
    )


def ensure_bot_nodes(
    session: Session, project: Project, agents: list[AgentDefinition]
) -> list[CanvasItem]:
    """Create Milo/Nova/Pip/Scout dock nodes (idempotent for creation and lazy repair)."""
    order = {"milo": 0, "nova": 1, "pip": 2, "scout": 3}
    candidates = sorted(
        (agent for agent in agents if agent.key in order),
        key=lambda item: (order[item.key], item.key),
    )
    if not candidates:
        return []
    existing = _existing_bot_ref_ids(session, project.id)
    if all(agent.id in existing for agent in candidates):
        return []
    lock_project(session, project.id)
    existing = _existing_bot_ref_ids(session, project.id)
    created: list[CanvasItem] = []
    for agent in candidates:
        if agent.id in existing:
            continue
        index = order[agent.key]
        node = _ensure_item(
            session,
            project,
            item_type="bot",
            ref_id=agent.id,
            x=40.0 + index * 180.0,
            y=40.0,
            width=160.0,
            height=100.0,
            z_index=index + 1,
            data={"agent_key": agent.key},
        )
        if node is not None:
            created.append(node)
    if created:
        locked = _lock_project(session, project.id)
        _bump_and_emit(
            session,
            locked,
            {
                "node_ids": [str(node.id) for node in created],
                "group_ids": [],
                "change": "auto_nodes",
                "reason": "project_created",
            },
            emit=False,
        )
    return created


def ensure_version_nodes(
    session: Session,
    project: Project,
    version: Version,
    *,
    reason: str = "version_verified",
    update_preview: bool = True,
) -> list[CanvasItem]:
    """Project a verified version node.

    The project's single ``preview`` node is created if missing; it is moved
    to ``version`` only when ``update_preview`` is true (verification, manual
    edit, head restore). Restoring an older non-head version must pass false
    so it does not hijack the preview node from the current head.
    """
    locked = _lock_project(session, project.id)
    changed_nodes: list[str] = []
    version_node = _ensure_item(
        session,
        locked,
        item_type="version",
        ref_id=version.id,
        x=60.0,
        y=80.0,
        width=200.0,
        height=140.0,
        z_index=10,
        data={"number": int(version.number), "label": f"V{int(version.number)}"},
    )
    if version_node is not None:
        changed_nodes.append(str(version_node.id))
    preview_node = session.scalar(
        select(CanvasItem)
        .where(CanvasItem.project_id == locked.id, CanvasItem.item_type == "preview")
        .order_by(CanvasItem.created_at.asc(), CanvasItem.id.asc())
        .limit(1)
    )
    if preview_node is None:
        preview_node = _ensure_item(
            session,
            locked,
            item_type="preview",
            ref_id=version.id,
            x=300.0,
            y=80.0,
            width=180.0,
            height=120.0,
            z_index=11,
            data={},
        )
        if preview_node is not None:
            changed_nodes.append(str(preview_node.id))
    elif update_preview and preview_node.ref_id != version.id:
        preview_node.ref_id = version.id
        preview_node.updated_at = _now()
        session.flush()
        changed_nodes.append(str(preview_node.id))
    if changed_nodes:
        _bump_and_emit(
            session,
            locked,
            {
                "node_ids": changed_nodes,
                "group_ids": [],
                "change": "auto_nodes",
                "reason": reason,
            },
        )
    return []


def ensure_card_node(session: Session, project: Project, card: Card) -> CanvasItem | None:
    node = _ensure_item(
        session,
        project,
        item_type="card",
        ref_id=card.id,
        x=60.0,
        y=260.0,
        width=200.0,
        height=120.0,
        z_index=5,
        data={"kind": card.kind},
    )
    if node is None:
        return None
    locked = _lock_project(session, project.id)
    _bump_and_emit(
        session,
        locked,
        {
            "node_ids": [str(node.id)],
            "group_ids": [],
            "change": "auto_nodes",
            "reason": "card_created",
        },
    )
    return node


def _material_group(session: Session, project: Project) -> tuple[CanvasGroup, bool]:
    group = session.scalar(
        select(CanvasGroup)
        .where(CanvasGroup.project_id == project.id, CanvasGroup.label == MATERIAL_GROUP_LABEL)
        .order_by(CanvasGroup.created_at.asc(), CanvasGroup.id.asc())
        .limit(1)
    )
    if group is not None:
        return group, False
    group = CanvasGroup(
        project_id=project.id,
        label=MATERIAL_GROUP_LABEL,
        x=40.0,
        y=320.0,
        width=420.0,
        height=300.0,
        z_index=0,
    )
    session.add(group)
    session.flush()
    return group, True


def ensure_asset_node(
    session: Session,
    project: Project,
    *,
    asset_id: uuid.UUID,
    group_id: uuid.UUID | None = None,
) -> CanvasItem | None:
    """Place a ready asset in the material group (or the requested group)."""
    locked = _lock_project(session, project.id)
    existing = session.scalar(
        select(CanvasItem).where(
            CanvasItem.project_id == locked.id,
            CanvasItem.item_type == "asset",
            CanvasItem.ref_id == asset_id,
        )
    )
    if existing is not None:
        return existing
    target_group: CanvasGroup | None = None
    created_group = False
    if group_id is not None:
        target_group = session.scalar(
            select(CanvasGroup).where(
                CanvasGroup.id == group_id, CanvasGroup.project_id == locked.id
            )
        )
    if target_group is None:
        target_group, created_group = _material_group(session, locked)
    count = len(
        session.scalars(
            select(CanvasItem.id).where(
                CanvasItem.project_id == locked.id, CanvasItem.item_type == "asset"
            )
        ).all()
    )
    node = CanvasItem(
        project_id=locked.id,
        item_type="asset",
        ref_id=asset_id,
        x=60.0 + (count % 4) * 190.0,
        y=350.0 + (count // 4) * 125.0,
        width=180.0,
        height=110.0,
        z_index=2,
        group_id=target_group.id,
        data={},
    )
    session.add(node)
    session.flush()
    changed: dict[str, Any] = {
        "node_ids": [str(node.id)],
        "group_ids": [str(target_group.id)] if created_group else [],
        "change": "auto_nodes",
        "reason": "asset_ready",
    }
    _bump_and_emit(session, locked, changed)
    return node


def remove_asset_node(
    session: Session, project: Project, asset_id: uuid.UUID
) -> list[str]:
    locked = _lock_project(session, project.id)
    nodes = list(
        session.scalars(
            select(CanvasItem).where(
                CanvasItem.project_id == locked.id,
                CanvasItem.item_type == "asset",
                CanvasItem.ref_id == asset_id,
            )
        ).all()
    )
    if not nodes:
        return []
    node_ids = [str(node.id) for node in nodes]
    session.execute(
        delete(CanvasItem).where(
            CanvasItem.project_id == locked.id,
            CanvasItem.item_type == "asset",
            CanvasItem.ref_id == asset_id,
        )
    )
    session.flush()
    _bump_and_emit(
        session,
        locked,
        {
            "node_ids": node_ids,
            "group_ids": [],
            "change": "node_deleted",
            "reason": "asset_deleted",
        },
    )
    return node_ids
