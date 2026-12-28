"""atomsdb app data API (S1-06, docs/api/09 §2).

Host-derived namespace: dashboard hosts and namespace mismatches return
``404 namespace_host_mismatch``; invisible apps return ``404 app_not_found``.
No owner cookie/CORS is involved: data is partitioned only by anonymous
``client_id``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas import (
    AppStateBatchResponse,
    AppStateDeleteResponse,
    AppStateItemOut,
    AppStateListResponse,
    ErrorEnvelope,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.app_state import (
    apply_batch,
    delete_state,
    get_state,
    list_state,
    put_state,
    validate_client_id,
    validate_key,
)
from app.domain.host import classify_host, resolve_app_version

router = APIRouter(tags=["apps"])

_ERROR_RESPONSES = {
    400: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    413: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
}


def _authorize_namespace(request: Request, session: Session, namespace: str) -> None:
    route = classify_host(request.headers.get("host"), get_settings())
    if route.kind != "app" or route.label != namespace:
        raise AppError(
            "namespace_host_mismatch",
            "Host does not match namespace",
            status_code=404,
        )
    if resolve_app_version(session, route) is None:
        raise AppError("app_not_found", "App not found", status_code=404)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _commit(session: Session) -> None:
    try:
        session.commit()
    except AppError:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise AppError(
            "conflict", "Concurrent app state update, please retry", status_code=409
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise AppError("internal_error", "Internal server error", status_code=500) from exc


def _json_object(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise AppError(
            "validation_error", "JSON body must be an object", status_code=422
        )
    return payload


@router.get(
    "/api/apps/{namespace}/state",
    response_model=AppStateListResponse,
    responses=_ERROR_RESPONSES,
    summary="List app state keys for a client_id",
)
def list_app_state(
    namespace: str,
    request: Request,
    response: Response,
    client_id: str | None = Query(default=None),
    prefix: str = Query(default=""),
    limit: int = Query(default=200),
    session: Session = Depends(get_db),
) -> dict:
    _authorize_namespace(request, session, namespace)
    cid = validate_client_id(client_id)
    result = list_state(
        session, namespace, cid, prefix=prefix or "", limit=limit
    )
    _no_store(response)
    return result


@router.post(
    "/api/apps/{namespace}/state/batch",
    response_model=AppStateBatchResponse,
    responses=_ERROR_RESPONSES,
    summary="Apply an atomic batch of state operations",
)
def batch_app_state(
    namespace: str,
    request: Request,
    response: Response,
    payload: Any = Body(default=None),
    session: Session = Depends(get_db),
) -> dict:
    _authorize_namespace(request, session, namespace)
    body = _json_object(payload)
    cid = validate_client_id(body.get("client_id"))
    result = apply_batch(session, namespace, cid, body.get("operations"))
    _commit(session)
    _no_store(response)
    return result


@router.get(
    "/api/apps/{namespace}/state/{key}",
    response_model=AppStateItemOut,
    responses=_ERROR_RESPONSES,
    summary="Get one app state key",
)
def get_app_state(
    namespace: str,
    key: str,
    request: Request,
    response: Response,
    client_id: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> dict:
    _authorize_namespace(request, session, namespace)
    cid = validate_client_id(client_id)
    validated_key = validate_key(key)
    result = get_state(session, namespace, cid, validated_key)
    _no_store(response)
    return result


@router.put(
    "/api/apps/{namespace}/state/{key}",
    response_model=AppStateItemOut,
    responses=_ERROR_RESPONSES,
    summary="Upsert one app state key",
)
def put_app_state(
    namespace: str,
    key: str,
    request: Request,
    response: Response,
    payload: Any = Body(default=None),
    session: Session = Depends(get_db),
) -> dict:
    _authorize_namespace(request, session, namespace)
    body = _json_object(payload)
    cid = validate_client_id(body.get("client_id"))
    validated_key = validate_key(key)
    if "value" not in body:
        raise AppError("validation_error", "value is required", status_code=422)
    result = put_state(session, namespace, cid, validated_key, body["value"])
    _commit(session)
    _no_store(response)
    return result


@router.delete(
    "/api/apps/{namespace}/state/{key}",
    response_model=AppStateDeleteResponse,
    responses=_ERROR_RESPONSES,
    summary="Delete one app state key (idempotent)",
)
def delete_app_state(
    namespace: str,
    key: str,
    request: Request,
    response: Response,
    client_id: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> dict:
    _authorize_namespace(request, session, namespace)
    cid = validate_client_id(client_id)
    validated_key = validate_key(key)
    result = delete_state(session, namespace, cid, validated_key)
    _commit(session)
    _no_store(response)
    return result
