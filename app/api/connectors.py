"""Connector toolkits, accounts, OAuth (mock/Composio) and callbacks (docs/api/07)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash
from app.api.schemas import ErrorEnvelope
from app.api.schemas_connectors import (
    ConnectorConnectMockResponse,
    ConnectorConnectOAuthResponse,
    ConnectorConnectRequest,
    ConnectorOAuthCallbackResponse,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.domain.connectors import (
    connect_account,
    connector_account_dict,
    delete_account,
    get_account_or_404,
    handle_oauth_callback,
    list_accounts,
    list_toolkits,
    verify_account,
)

router = APIRouter(tags=["connectors"])

_UNAUTH = {401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}}
_VALIDATION = {422: {"model": ErrorEnvelope}}


def _wants_json(request: Request) -> bool:
    accept = str(request.headers.get("accept") or "").lower()
    if "application/json" in accept:
        return True
    if "text/html" in accept:
        return False
    return False


@router.get(
    "/api/connectors/toolkits",
    responses=_UNAUTH,
    summary="List supported connector toolkits and their tools",
)
def get_toolkits(owner_token_hash: str = Depends(get_owner_token_hash)) -> dict[str, Any]:
    return list_toolkits(get_settings())


@router.get(
    "/api/connectors/accounts",
    responses=_UNAUTH,
    summary="List the current owner's connector accounts",
)
def get_accounts(
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_accounts(session, owner_token_hash)


@router.get(
    "/api/connectors/accounts/{account_id}",
    responses=_UNAUTH,
    summary="Get a connector account",
)
def get_account(
    account_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    account = get_account_or_404(session, owner_token_hash, account_id)
    return connector_account_dict(account)


@router.post(
    "/api/connectors/accounts/connect",
    status_code=201,
    responses={
        **_UNAUTH,
        **_VALIDATION,
        201: {
            "model": ConnectorConnectMockResponse,
            "description": "Mock mode: account connected immediately (DEMO_TOOLS_ENABLED=true)",
        },
        202: {
            "model": ConnectorConnectOAuthResponse,
            "description": "OAuth flow started; open auth_url",
        },
        503: {"model": ErrorEnvelope},
    },
    summary="Start a connector connection (mock immediate or OAuth 202)",
)
def post_connect(
    payload: ConnectorConnectRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    status_code, body = connect_account(
        session, owner_token_hash, payload.toolkit, settings=settings
    )
    session.commit()
    return JSONResponse(status_code=status_code, content=body)


@router.get(
    "/api/connectors/oauth/mock-authorize",
    summary="Mock OAuth consent screen (redirects to the callback)",
)
def mock_authorize(
    state: str = Query(default=""),
    action: str = Query(default="approve"),
) -> RedirectResponse:
    settings = get_settings()
    base = settings.public_base_url.rstrip("/")
    encoded_state = quote(state, safe="")
    if action == "deny":
        target = f"{base}/api/connectors/oauth/callback?state={encoded_state}&error=access_denied"
    else:
        target = f"{base}/api/connectors/oauth/callback?state={encoded_state}&code=mock-code"
    return RedirectResponse(url=target, status_code=302)


@router.get(
    "/api/connectors/oauth/callback",
    responses={
        200: {
            "model": ConnectorOAuthCallbackResponse,
            "description": (
                "JSON branch (Accept: application/json): ok=true with account, "
                "or ok=false with error"
            ),
        },
        302: {
            "description": (
                "Browser branch: redirect to dashboard with "
                "?connector=<toolkit>&status=<connected|error>"
            ),
            "headers": {
                "Location": {
                    "description": "Dashboard URL with connector status query params",
                    "schema": {"type": "string"},
                }
            },
        },
        400: {"model": ErrorEnvelope},
        503: {"model": ErrorEnvelope},
    },
    summary="Public OAuth callback (state-bound, one-time)",
)
def oauth_callback(
    request: Request,
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    connected_account_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> Any:
    settings = get_settings()
    status_code, body = handle_oauth_callback(
        session,
        state=state,
        code=code,
        error=error,
        connected_account_id=connected_account_id,
        status=status,
        wants_json=_wants_json(request),
        settings=settings,
    )
    if isinstance(body, str):
        return RedirectResponse(url=body, status_code=status_code)
    return JSONResponse(status_code=status_code, content=body)


@router.post(
    "/api/connectors/accounts/{account_id}/verify",
    responses={**_UNAUTH, 401: {"model": ErrorEnvelope}},
    summary="Verify a connector account with a lightweight tools/list probe",
)
def post_verify(
    account_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    return verify_account(
        session, owner_token_hash, account_id, settings=get_settings()
    )


@router.delete(
    "/api/connectors/accounts/{account_id}",
    responses={**_UNAUTH, 409: {"model": ErrorEnvelope}},
    summary="Delete a connector account and cascade its tool grants",
)
def delete_connector_account(
    account_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    result = delete_account(
        session, owner_token_hash, account_id, settings=get_settings()
    )
    session.commit()
    return result
