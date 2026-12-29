# ruff: noqa: RUF001 - Chinese copy keeps its native punctuation.
"""Connector accounts, OAuth state flow, and per-agent tool grants (ADR-0008).

Owner-level ``connector_accounts`` + project-agent ``agent_tool_grants`` with
default-deny semantics. Tokens/secrets never enter DB metadata or API output;
mock accounts are always flagged ``is_mock=true``. Real Composio mode without
key/config fails explicitly (``connector_unavailable``), never faking a
connection.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain import composio_client
from app.domain.connector_catalog import (
    MEDIA_TOOLS,
    TOOL_CATALOG,
    TOOLKIT_DEFINITIONS,
    media_tool_names,
    normalize_toolkit,
    supported_tool_names,
)
from app.domain.events import append_event
from app.domain.models import (
    AgentDefinition,
    AgentToolGrant,
    Card,
    ConnectorAccount,
    Project,
    ProviderConfig,
    Request,
)
from app.domain.serialize import INTERNAL_PAYLOAD_KEY, card_dict, iso, request_dict

MAX_GRANTS_PER_AGENT = 20
MAX_TOOLS_PER_GRANT = 50
OAUTH_KIND = "oauth"
CONNECTOR_AUTH_CARD_KIND = "connector_auth"

_SENSITIVE_METADATA_KEYS = frozenset(
    {
        "session_token",
        "headers",
        "access_token",
        "refresh_token",
        "api_key",
        "composio_api_key",
        "token",
        "secret",
        "mcp_url",
        "session_id",
        "link_token",
    }
)


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------- #
# Serialization
# ---------------------------------------------------------------------- #
def connector_account_dict(account: ConnectorAccount) -> dict[str, Any]:
    metadata = account.metadata_json if isinstance(account.metadata_json, dict) else {}
    public_metadata = {
        str(key): value
        for key, value in metadata.items()
        if str(key).lower() not in _SENSITIVE_METADATA_KEYS
    }
    return {
        "id": str(account.id),
        "toolkit": account.toolkit,
        "display_name": account.display_name,
        "external_account_id": account.external_account_id,
        "status": account.status,
        "scopes": list(account.scopes or []),
        "is_mock": bool(account.is_mock),
        "metadata": public_metadata,
        "created_at": iso(account.created_at),
        "updated_at": iso(account.updated_at),
    }


def tool_grant_dict(grant: AgentToolGrant) -> dict[str, Any]:
    return {
        "id": str(grant.id),
        "agent_definition_id": str(grant.agent_definition_id),
        "kind": grant.kind,
        "connector_account_id": (
            str(grant.connector_account_id) if grant.connector_account_id else None
        ),
        "provider_config_id": (
            str(grant.provider_config_id) if grant.provider_config_id else None
        ),
        "toolkit": grant.toolkit,
        "tools": list(grant.tools or []),
        "write_policy": grant.write_policy,
        "enabled": bool(grant.enabled),
        "created_at": iso(grant.created_at),
        "updated_at": iso(grant.updated_at),
    }


# ---------------------------------------------------------------------- #
# Toolkit catalog
# ---------------------------------------------------------------------- #
def composio_ready(settings: Settings) -> bool:
    key = settings.composio_api_key
    return bool(
        settings.connector_provider == "composio"
        and key is not None
        and key.get_secret_value().strip()
    )


def list_toolkits(settings: Settings) -> dict[str, Any]:
    real_available = composio_ready(settings)
    items: list[dict[str, Any]] = []
    for toolkit, definition in TOOLKIT_DEFINITIONS.items():
        items.append(
            {
                "toolkit": toolkit,
                "name": definition["name"],
                "description": definition["description"],
                "auth_type": definition["auth_type"],
                "available": bool(real_available or settings.connector_provider == "mock"),
                "is_mock": not real_available,
                "tools": [
                    {
                        "name": tool["name"],
                        "kind": tool["kind"],
                        "description": tool["description"],
                    }
                    for tool in definition["tools"]  # type: ignore[union-attr]
                ],
            }
        )
    return {"items": items}


# ---------------------------------------------------------------------- #
# Accounts
# ---------------------------------------------------------------------- #
def _parse_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def list_accounts(session: Session, owner_token_hash: str) -> dict[str, Any]:
    rows = list(
        session.scalars(
            select(ConnectorAccount)
            .where(ConnectorAccount.owner_token_hash == owner_token_hash)
            .order_by(ConnectorAccount.toolkit.asc(), ConnectorAccount.display_name.asc())
        ).all()
    )
    return {"items": [connector_account_dict(row) for row in rows]}


def get_account_or_404(
    session: Session, owner_token_hash: str, account_id: str
) -> ConnectorAccount:
    parsed = _parse_uuid(account_id)
    account = (
        session.scalar(
            select(ConnectorAccount).where(
                ConnectorAccount.id == parsed,
                ConnectorAccount.owner_token_hash == owner_token_hash,
            )
        )
        if parsed is not None
        else None
    )
    if account is None:
        raise AppError(
            "connector_account_not_found", "Connector account not found", status_code=404
        )
    return account


def _owner_project(session: Session, owner_token_hash: str) -> Project:
    project = session.scalar(
        select(Project)
        .where(Project.owner_token_hash == owner_token_hash)
        .order_by(Project.is_default.desc(), Project.created_at.asc())
        .limit(1)
    )
    if project is None:
        raise AppError("project_not_found", "Project not found", status_code=404)
    return project


def _require_known_toolkit(toolkit: str) -> str:
    normalized = normalize_toolkit(toolkit)
    if normalized not in TOOLKIT_DEFINITIONS:
        raise AppError(
            "unsupported_toolkit",
            f"Toolkit {toolkit!r} is not supported",
            status_code=422,
            details={"toolkit": toolkit},
        )
    return normalized


def _require_composio_ready(settings: Settings, toolkit: str) -> None:
    if settings.connector_provider != "composio":
        return
    if not composio_ready(settings):
        raise AppError(
            "connector_unavailable",
            "Real Composio connectors are not configured on this deployment.",
            status_code=503,
            details={"provider": "composio", "toolkit": toolkit},
        )


def _mock_account_metadata(settings: Settings, toolkit: str) -> dict[str, Any]:
    return {
        "mcp_url": settings.mock_mcp_url,
        "session_token": settings.mock_mcp_session_token,
        "toolkit": toolkit,
        "provider": "mock",
    }


def connect_account(
    session: Session,
    owner_token_hash: str,
    toolkit: str,
    *,
    settings: Settings,
) -> tuple[int, dict[str, Any]]:
    normalized = _require_known_toolkit(toolkit)
    definition = TOOLKIT_DEFINITIONS[normalized]
    if settings.demo_tools_enabled:
        account = ConnectorAccount(
            owner_token_hash=owner_token_hash,
            toolkit=normalized,
            external_account_id=f"mock_{normalized}_{uuid.uuid4().hex[:8]}",
            display_name=f"mock.{normalized}@example.com（mock）",
            status="connected",
            scopes=list(definition.get("scopes") or []),
            metadata_json=_mock_account_metadata(settings, normalized),
            is_mock=True,
        )
        session.add(account)
        session.flush()
        return 201, {
            "mode": "mock",
            "account": connector_account_dict(account),
            "auth_url": None,
        }

    provider = settings.connector_provider
    if provider == "composio":
        _require_composio_ready(settings, normalized)
    return 202, _create_oauth_connect(session, owner_token_hash, normalized, settings=settings)


def _auth_url_for(settings: Settings, toolkit: str, state: str) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/api/connectors/oauth/mock-authorize?state={quote(state, safe='')}"


def _composio_user_id(owner_token_hash: str) -> str:
    """Stable per-owner Composio user id; never the raw owner token/hash."""
    return f"sa-{owner_token_hash[:24]}"


def _composio_metadata(account: ConnectorAccount) -> dict[str, Any]:
    return dict(account.metadata_json) if isinstance(account.metadata_json, dict) else {}


def _create_oauth_connect(
    session: Session, owner_token_hash: str, toolkit: str, *, settings: Settings
) -> dict[str, Any]:
    provider = settings.connector_provider
    project = _owner_project(session, owner_token_hash)
    now = _now()
    expires_at = now + timedelta(seconds=settings.connector_oauth_ttl_seconds)

    account = session.scalar(
        select(ConnectorAccount)
        .where(
            ConnectorAccount.owner_token_hash == owner_token_hash,
            ConnectorAccount.toolkit == toolkit,
            ConnectorAccount.status == "pending",
            ConnectorAccount.is_mock.is_(provider == "mock"),
        )
        .order_by(ConnectorAccount.created_at.desc())
        .limit(1)
    )
    if account is None:
        account = ConnectorAccount(
            owner_token_hash=owner_token_hash,
            toolkit=toolkit,
            external_account_id=f"pending_{toolkit}_{uuid.uuid4().hex[:8]}",
            display_name=f"{TOOLKIT_DEFINITIONS[toolkit]['name']}（待授权）",
            status="pending",
            scopes=list(TOOLKIT_DEFINITIONS[toolkit].get("scopes") or []),  # type: ignore[arg-type]
            metadata_json={"provider": provider, "toolkit": toolkit},
            is_mock=(provider == "mock"),
        )
        session.add(account)
        session.flush()

    composio_meta: dict[str, Any] = {}
    if provider == "composio":
        composio_meta = {
            "provider": "composio",
            "toolkit": toolkit,
            "composio_user_id": _composio_user_id(owner_token_hash),
            "composio_slug": composio_client.toolkit_slug(toolkit),
            "auth_config_id": composio_client.resolve_auth_config(settings, toolkit),
        }
        metadata = _composio_metadata(account)
        metadata.update(composio_meta)
        account.metadata_json = metadata
        account.is_mock = False
        account.updated_at = now
        session.flush()

    nonce = secrets.token_urlsafe(24)
    # State lookup needs the request id -> create the request first with a
    # placeholder state hash, then sign it with the request id + nonce.
    internal = {
        "oauth": {
            "provider": provider,
            "toolkit": toolkit,
            "account_id": str(account.id),
            "state_hash": "",
            "expires_at": iso(expires_at),
        }
    }
    request = Request(
        project_id=project.id,
        kind=OAUTH_KIND,
        status="pending",
        payload={"title": f"连接 {TOOLKIT_DEFINITIONS[toolkit]['name']}", _INTERNAL_KEY: internal},
        expires_at=expires_at,
    )
    session.add(request)
    session.flush()
    state = f"{request.id}.{nonce}"
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    internal["oauth"]["state_hash"] = state_hash
    if provider == "composio":
        base = settings.public_base_url.rstrip("/")
        callback_url = f"{base}/api/connectors/oauth/callback?state={quote(state, safe='')}"
        link = composio_client.create_connect_link(
            settings,
            toolkit=toolkit,
            composio_user_id=str(composio_meta["composio_user_id"]),
            callback_url=callback_url,
        )
        auth_url = str(link["redirect_url"])
        metadata = _composio_metadata(account)
        metadata["link_token"] = link.get("link_token")
        if link.get("connected_account_id"):
            metadata["connected_account_id"] = str(link["connected_account_id"])
        if link.get("expires_at"):
            metadata["link_expires_at"] = str(link["expires_at"])
        account.metadata_json = metadata
        account.updated_at = now
        session.flush()
    else:
        auth_url = _auth_url_for(settings, toolkit, state)
    internal["oauth"]["auth_url"] = auth_url
    request.payload = {
        "title": f"完成 {TOOLKIT_DEFINITIONS[toolkit]['name']} 授权",
        "toolkit": toolkit,
        "account_id": str(account.id),
        "auth_url": auth_url,
        "expires_at": iso(expires_at),
        _INTERNAL_KEY: internal,
    }
    session.flush()

    card = Card(
        project_id=project.id,
        request_id=request.id,
        kind=CONNECTOR_AUTH_CARD_KIND,
        state="pending",
        payload={
            "title": f"连接 {TOOLKIT_DEFINITIONS[toolkit]['name']}",
            "toolkit": toolkit,
            "account_id": str(account.id),
            "auth_url": auth_url,
            "expires_at": iso(expires_at),
            "actions": [
                {"id": "complete", "label": "已完成", "style": "primary"},
                {"id": "cancel", "label": "取消", "style": "danger"},
            ],
        },
    )
    session.add(card)
    session.flush()
    request.card_id = card.id
    session.flush()

    append_event(
        session,
        project.id,
        "request.created",
        data={"request": request_dict(request), "summary": "连接器授权请求"},
    )
    append_event(
        session,
        project.id,
        "card.created",
        data={"card": card_dict(card), "summary": "连接器授权卡片"},
    )
    return {
        "mode": "oauth",
        "request_id": str(request.id),
        "card_id": str(card.id),
        "auth_url": auth_url,
        "expires_at": iso(expires_at),
    }


_INTERNAL_KEY = INTERNAL_PAYLOAD_KEY


def _oauth_state_error() -> AppError:
    return AppError(
        "invalid_oauth_state",
        "OAuth state is invalid or has expired",
        status_code=400,
    )


def _load_callback_request(
    session: Session, state: str | None
) -> tuple[Request, ConnectorAccount, dict[str, Any]]:
    if not state or "." not in state:
        raise _oauth_state_error()
    raw_request_id, _, _nonce = state.partition(".")
    request_uuid = _parse_uuid(raw_request_id)
    if request_uuid is None:
        raise _oauth_state_error()
    request = session.scalar(
        select(Request)
        .where(Request.id == request_uuid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if request is None or request.kind != OAUTH_KIND:
        raise _oauth_state_error()
    payload = request.payload if isinstance(request.payload, dict) else {}
    internal = payload.get(INTERNAL_PAYLOAD_KEY)
    oauth = internal.get("oauth") if isinstance(internal, dict) else None
    if not isinstance(oauth, dict):
        raise _oauth_state_error()
    expected = str(oauth.get("state_hash") or "")
    actual = hashlib.sha256(state.encode("utf-8")).hexdigest()
    if not expected or not hmac.compare_digest(expected, actual):
        raise _oauth_state_error()
    if request.status != "pending":
        raise _oauth_state_error()
    expires_at = request.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= _now():
            request.status = "expired"
            request.updated_at = _now()
            card = session.get(Card, request.card_id) if request.card_id else None
            if card is not None and card.state == "pending":
                card.state = "expired"
                card.completed_at = _now()
                card.updated_at = _now()
                append_event(
                    session,
                    request.project_id,
                    "request.updated",
                    data={"request": request_dict(request), "summary": "授权请求已过期"},
                )
            session.flush()
            raise _oauth_state_error()
    account_uuid = _parse_uuid(oauth.get("account_id"))
    account = session.get(ConnectorAccount, account_uuid) if account_uuid else None
    if account is None:
        raise _oauth_state_error()
    if account.owner_token_hash != _project_owner_hash(session, request.project_id):
        raise _oauth_state_error()
    return request, account, oauth


def _project_owner_hash(session: Session, project_id: uuid.UUID) -> str | None:
    project = session.get(Project, project_id)
    return project.owner_token_hash if project is not None else None


def _finish_oauth_failure(
    session: Session,
    request: Request,
    account: ConnectorAccount,
    *,
    error_code: str,
) -> None:
    now = _now()
    account.status = "error"
    account.updated_at = now
    request.status = "cancelled"
    request.action = "cancel"
    request.value = {"error": error_code}
    request.answered_at = now
    request.updated_at = now
    card = session.get(Card, request.card_id) if request.card_id else None
    if card is not None:
        card.state = "cancelled"
        card.completed_at = now
        card.updated_at = now
        append_event(
            session,
            request.project_id,
            "card.updated",
            data={"card": card_dict(card), "summary": "连接器授权已取消"},
        )
    append_event(
        session,
        request.project_id,
        "request.updated",
        data={"request": request_dict(request), "summary": "连接器授权失败"},
    )


def _mark_oauth_completed(
    session: Session, request: Request, account: ConnectorAccount, *, toolkit: str
) -> None:
    now = _now()
    request.status = "answered"
    request.action = "complete"
    request.value = {"account_id": str(account.id), "toolkit": toolkit}
    request.answered_at = now
    request.updated_at = now
    card = session.get(Card, request.card_id) if request.card_id else None
    if card is not None:
        card.state = "completed"
        card.completed_at = now
        card.updated_at = now
        append_event(
            session,
            request.project_id,
            "card.updated",
            data={"card": card_dict(card), "summary": "连接器授权已完成"},
        )
    append_event(
        session,
        request.project_id,
        "request.updated",
        data={"request": request_dict(request), "summary": "连接器授权已完成"},
    )


def _finish_oauth_success(
    session: Session,
    request: Request,
    account: ConnectorAccount,
    oauth: dict[str, Any],
    *,
    settings: Settings,
) -> None:
    toolkit = normalize_toolkit(str(oauth.get("toolkit") or account.toolkit))
    now = _now()
    metadata = _mock_account_metadata(settings, toolkit)
    metadata["provider"] = "mock"
    account.status = "connected"
    account.is_mock = True
    account.toolkit = toolkit
    account.metadata_json = metadata
    account.external_account_id = f"mock_{toolkit}_{account.id.hex[:8]}"
    account.display_name = f"mock.{toolkit}@example.com（mock）"
    account.updated_at = now
    _mark_oauth_completed(session, request, account, toolkit=toolkit)


def _verify_composio_connected_account(
    settings: Settings, *, connected_account_id: str, expected_slug: str
) -> str | None:
    payload = composio_client.get_connected_account(settings, connected_account_id)
    if composio_client.is_active_connected_account(payload, expected_slug=expected_slug):
        return None
    status = str(payload.get("status") or "").strip().upper()
    if status != "ACTIVE":
        return "connected_account_not_active"
    return "toolkit_mismatch"


def _activate_composio_account(
    session: Session,
    account: ConnectorAccount,
    *,
    toolkit: str,
    connected_account_id: str,
    settings: Settings,
) -> None:
    metadata = _composio_metadata(account)
    composio_user_id = str(metadata.get("composio_user_id") or "")
    if not composio_user_id:
        raise AppError(
            "connector_unavailable",
            "Composio user mapping is missing for this connector account.",
            status_code=503,
            details={"provider": "composio", "toolkit": toolkit},
        )
    expected_slug = str(
        metadata.get("composio_slug") or composio_client.toolkit_slug(toolkit)
    )
    tools = list(TOOL_CATALOG.get(toolkit, {}).keys())
    session_info = composio_client.create_session(
        settings,
        toolkit=toolkit,
        composio_user_id=composio_user_id,
        connected_account_id=connected_account_id,
        tools=tools,
    )
    metadata.pop("link_token", None)
    metadata.pop("link_expires_at", None)
    metadata.update(
        {
            "provider": "composio",
            "toolkit": toolkit,
            "composio_user_id": composio_user_id,
            "composio_slug": expected_slug,
            "connected_account_id": connected_account_id,
            "session_id": session_info["session_id"],
            "mcp_url": session_info["mcp_url"],
        }
    )
    now = _now()
    account.toolkit = toolkit
    account.status = "connected"
    account.is_mock = False
    account.external_account_id = connected_account_id
    account.display_name = f"{toolkit}@composio"
    account.metadata_json = metadata
    account.updated_at = now
    session.flush()


def _finish_composio_oauth_success(
    session: Session,
    request: Request,
    account: ConnectorAccount,
    *,
    toolkit: str,
    connected_account_id: str,
    settings: Settings,
) -> str | None:
    metadata = _composio_metadata(account)
    expected_slug = str(
        metadata.get("composio_slug") or composio_client.toolkit_slug(toolkit)
    )
    problem = _verify_composio_connected_account(
        settings,
        connected_account_id=connected_account_id,
        expected_slug=expected_slug,
    )
    if problem is not None:
        return problem
    _activate_composio_account(
        session,
        account,
        toolkit=toolkit,
        connected_account_id=connected_account_id,
        settings=settings,
    )
    _mark_oauth_completed(session, request, account, toolkit=toolkit)
    return None


def _composio_callback_failure(
    *,
    toolkit: str,
    error_code: str,
    message: str,
    wants_json: bool,
    settings: Settings,
) -> tuple[int, dict[str, Any] | str]:
    if wants_json:
        return 200, {
            "ok": False,
            "status": "error",
            "error": {"code": error_code, "message": message},
        }
    return 302, f"{settings.public_base_url.rstrip('/')}/?connector={toolkit}&status=error"


def _handle_composio_callback(
    session: Session,
    request: Request,
    account: ConnectorAccount,
    *,
    toolkit: str,
    connected_account_id: str | None,
    status: str | None,
    error: str | None,
    wants_json: bool,
    settings: Settings,
) -> tuple[int, dict[str, Any] | str]:
    if (
        error
        or str(status or "").strip().lower() != "success"
        or not connected_account_id
    ):
        _finish_oauth_failure(
            session,
            request,
            account,
            error_code=str(error or status or "missing_connected_account")[:80],
        )
        session.commit()
        if error:
            return _composio_callback_failure(
                toolkit=toolkit,
                error_code="oauth_denied",
                message="Connector authorization was not completed.",
                wants_json=wants_json,
                settings=settings,
            )
        return _composio_callback_failure(
            toolkit=toolkit,
            error_code="oauth_failed",
            message="Composio authorization did not complete successfully.",
            wants_json=wants_json,
            settings=settings,
        )
    problem = _finish_composio_oauth_success(
        session,
        request,
        account,
        toolkit=toolkit,
        connected_account_id=connected_account_id,
        settings=settings,
    )
    if problem is not None:
        _finish_oauth_failure(session, request, account, error_code=problem)
        session.commit()
        return _composio_callback_failure(
            toolkit=toolkit,
            error_code="oauth_failed",
            message=f"Composio connected account was not activated ({problem}).",
            wants_json=wants_json,
            settings=settings,
        )
    session.commit()
    if wants_json:
        return 200, {"ok": True, "account": connector_account_dict(account)}
    return 302, f"{settings.public_base_url.rstrip('/')}/?connector={toolkit}&status=connected"


def _latest_active_composio_account(
    settings: Settings, *, metadata: dict[str, Any], toolkit: str
) -> str | None:
    composio_user_id = str(metadata.get("composio_user_id") or "")
    expected_slug = str(
        metadata.get("composio_slug") or composio_client.toolkit_slug(toolkit)
    )
    stored_id = metadata.get("connected_account_id")
    if stored_id:
        try:
            stored = composio_client.get_connected_account(settings, str(stored_id))
        except AppError:
            stored = None
        if stored is not None and composio_client.is_active_connected_account(
            stored, expected_slug=expected_slug
        ):
            return str(stored_id)
    if not composio_user_id:
        return None
    accounts = composio_client.list_connected_accounts(
        settings, composio_user_id=composio_user_id, toolkit=expected_slug
    )
    active = [
        item
        for item in accounts
        if composio_client.is_active_connected_account(item, expected_slug=expected_slug)
    ]
    if not active:
        return None
    active.sort(
        key=lambda item: (
            str(item.get("created_at") or item.get("created") or ""),
            str(item.get("id") or item.get("connected_account_id") or ""),
        ),
        reverse=True,
    )
    chosen = active[0]
    chosen_id = chosen.get("id") or chosen.get("connected_account_id")
    return str(chosen_id) if chosen_id else None


def finalize_connector_oauth_request(
    session: Session, request: Request, *, action: str, settings: Settings
) -> None:
    """Apply connector-side effects when an OAuth card is answered directly.

    Composio accounts need an ACTIVE connected account plus a fresh Session MCP
    before they can be marked ``connected``; when none exists the caller gets an
    explicit error and nothing is faked.
    """
    if request.kind != OAUTH_KIND:
        return
    payload = request.payload if isinstance(request.payload, dict) else {}
    internal = payload.get(INTERNAL_PAYLOAD_KEY)
    oauth = internal.get("oauth") if isinstance(internal, dict) else None
    oauth_dict = oauth if isinstance(oauth, dict) else {}
    account_ref = payload.get("account_id") or oauth_dict.get("account_id")
    account_uuid = _parse_uuid(account_ref)
    account = session.get(ConnectorAccount, account_uuid) if account_uuid else None
    if account is None:
        return
    metadata = _composio_metadata(account)
    provider = str(oauth_dict.get("provider") or metadata.get("provider") or "")
    if provider != "composio":
        return
    toolkit = normalize_toolkit(str(oauth_dict.get("toolkit") or account.toolkit))
    if action == "cancel":
        if account.status == "pending":
            account.status = "error"
            account.updated_at = _now()
            session.flush()
        return
    if action != "complete":
        return
    if not composio_ready(settings):
        raise AppError(
            "connector_unavailable",
            "Real Composio connectors are not configured on this deployment.",
            status_code=503,
            details={"provider": "composio", "toolkit": toolkit},
        )
    if account.status == "connected" and metadata.get("mcp_url"):
        return
    if not metadata.get("composio_user_id"):
        metadata["composio_user_id"] = _composio_user_id(account.owner_token_hash)
    if not metadata.get("composio_slug"):
        metadata["composio_slug"] = composio_client.toolkit_slug(toolkit)
    account.metadata_json = metadata
    connected_account_id = _latest_active_composio_account(
        settings, metadata=metadata, toolkit=toolkit
    )
    if connected_account_id is None:
        raise AppError(
            "connector_account_not_connected",
            "No active Composio connection found for this toolkit; "
            "complete the authorization link first.",
            status_code=422,
            details={"toolkit": toolkit},
        )
    _activate_composio_account(
        session,
        account,
        toolkit=toolkit,
        connected_account_id=connected_account_id,
        settings=settings,
    )


def handle_oauth_callback(
    session: Session,
    *,
    state: str | None,
    code: str | None,
    error: str | None,
    wants_json: bool,
    settings: Settings,
    connected_account_id: str | None = None,
    status: str | None = None,
) -> tuple[int, dict[str, Any] | str]:
    """Process the provider redirect. Returns (status, json_body or redirect_url)."""
    request, account, oauth = _load_callback_request(session, state)
    toolkit = normalize_toolkit(str(oauth.get("toolkit") or account.toolkit))
    provider = str(oauth.get("provider") or settings.connector_provider)
    if provider == "composio":
        return _handle_composio_callback(
            session,
            request,
            account,
            toolkit=toolkit,
            connected_account_id=connected_account_id,
            status=status,
            error=error,
            wants_json=wants_json,
            settings=settings,
        )
    if error:
        _finish_oauth_failure(session, request, account, error_code=str(error)[:80])
        session.commit()
        if wants_json:
            return 200, {
                "ok": False,
                "status": "error",
                "error": {
                    "code": "oauth_denied",
                    "message": "Connector authorization was not completed.",
                },
            }
        return 302, f"{settings.public_base_url.rstrip('/')}/?connector={toolkit}&status=error"
    if not code:
        _finish_oauth_failure(session, request, account, error_code="missing_code")
        session.commit()
        if wants_json:
            return 400, {
                "ok": False,
                "status": "error",
                "error": {
                    "code": "invalid_oauth_callback",
                    "message": "Authorization code is missing.",
                },
            }
        return 302, f"{settings.public_base_url.rstrip('/')}/?connector={toolkit}&status=error"
    _finish_oauth_success(session, request, account, oauth, settings=settings)
    session.commit()
    if wants_json:
        return 200, {"ok": True, "account": connector_account_dict(account)}
    return 302, f"{settings.public_base_url.rstrip('/')}/?connector={toolkit}&status=connected"


# ---------------------------------------------------------------------- #
# Verify / delete
# ---------------------------------------------------------------------- #
def verify_account(
    session: Session, owner_token_hash: str, account_id: str, *, settings: Settings
) -> dict[str, Any]:
    account = get_account_or_404(session, owner_token_hash, account_id)
    checked_at = iso(_now())
    if account.status != "connected":
        return {
            "ok": False,
            "checked_at": checked_at,
            "error": {
                "code": "connector_auth_failed",
                "message": f"Connector account status is {account.status}.",
            },
        }
    if account.is_mock:
        return {"ok": True, "checked_at": checked_at}
    metadata = account.metadata_json if isinstance(account.metadata_json, dict) else {}
    mcp_url = metadata.get("mcp_url")
    if not mcp_url:
        return {
            "ok": False,
            "checked_at": checked_at,
            "error": {
                "code": "connector_auth_failed",
                "message": "Connector account has no MCP endpoint configured.",
            },
        }
    headers: dict[str, str] = {
        "x-connector-account": str(account.id),
        "x-mock-connector": "false",
    }
    token = metadata.get("session_token")
    if token:
        headers["x-mock-session"] = str(token)
    if (
        not account.is_mock
        and settings.connector_provider == "composio"
        and settings.composio_api_key
    ):
        key = settings.composio_api_key.get_secret_value().strip()
        if key:
            headers["x-api-key"] = key
    from app.connector_probe import probe_mcp_endpoint

    ok, error_message = probe_mcp_endpoint(str(mcp_url), headers)
    if ok:
        return {"ok": True, "checked_at": checked_at}
    return {
        "ok": False,
        "checked_at": checked_at,
        "error": {
            "code": "connector_auth_failed",
            "message": error_message or "Connector health check failed.",
        },
    }


def _cleanup_composio_account(account: ConnectorAccount, settings: Settings | None) -> None:
    """Best-effort removal of the Composio-side connected account on delete."""
    metadata = _composio_metadata(account)
    if metadata.get("provider") != "composio":
        return
    connected_account_id = str(
        account.external_account_id or metadata.get("connected_account_id") or ""
    )
    if not connected_account_id or connected_account_id.startswith("pending_"):
        return
    active_settings = settings or get_settings()
    if not composio_ready(active_settings):
        return
    with contextlib.suppress(Exception):
        composio_client.delete_connected_account(active_settings, connected_account_id)


def delete_account(
    session: Session,
    owner_token_hash: str,
    account_id: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    account = get_account_or_404(session, owner_token_hash, account_id)
    _cleanup_composio_account(account, settings)
    grants = list(
        session.scalars(
            select(AgentToolGrant).where(AgentToolGrant.connector_account_id == account.id)
        ).all()
    )
    affected_ids = sorted({grant.agent_definition_id for grant in grants})
    agents = {
        agent.id: agent
        for agent in session.scalars(
            select(AgentDefinition).where(AgentDefinition.id.in_(affected_ids))
        ).all()
    } if affected_ids else {}
    for grant in grants:
        session.delete(grant)
    session.flush()
    now = _now()
    for agent_id in affected_ids:
        agent = agents.get(agent_id)
        if agent is None:
            continue
        agent.revision = int(agent.revision or 1) + 1
        agent.updated_at = now
        append_event(
            session,
            agent.project_id,
            "agent.updated",
            data={
                "agent_id": str(agent.id),
                "agent_key": agent.key,
                "revision": agent.revision,
                "changed": ["tool_grants"],
                "summary": "连接器账号已删除，工具授权已级联移除",
            },
        )
    session.delete(account)
    session.flush()
    return {
        "removed": True,
        "account_id": str(account.id),
        "affected_agent_ids": [str(agent_id) for agent_id in affected_ids],
    }


# ---------------------------------------------------------------------- #
# Grants
# ---------------------------------------------------------------------- #
def get_agent_or_404(
    session: Session, owner_token_hash: str, agent_id: str
) -> AgentDefinition:
    parsed = _parse_uuid(agent_id)
    agent = (
        session.scalar(
            select(AgentDefinition)
            .join(Project, Project.id == AgentDefinition.project_id)
            .where(
                AgentDefinition.id == parsed,
                AgentDefinition.is_template.is_(False),
                Project.owner_token_hash == owner_token_hash,
            )
        )
        if parsed is not None
        else None
    )
    if agent is None:
        raise AppError("agent_not_found", "Agent not found", status_code=404)
    return agent


def list_tool_grants(
    session: Session, owner_token_hash: str, agent_id: str
) -> dict[str, Any]:
    agent = get_agent_or_404(session, owner_token_hash, agent_id)
    rows = list(
        session.scalars(
            select(AgentToolGrant)
            .where(AgentToolGrant.agent_definition_id == agent.id)
            .order_by(AgentToolGrant.created_at.asc(), AgentToolGrant.id.asc())
        ).all()
    )
    return {
        "items": [tool_grant_dict(row) for row in rows],
        "revision": int(agent.revision),
    }


def _invalid_grant(message: str, *, field: str | None = None, **details: Any) -> AppError:
    payload = dict(details)
    if field:
        payload["field"] = field
    return AppError("invalid_grant", message, status_code=422, details=payload or None)


def _validate_and_normalize_grants(
    session: Session,
    owner_token_hash: str,
    raw_grants: list[Any],
) -> list[dict[str, Any]]:
    if len(raw_grants) > MAX_GRANTS_PER_AGENT:
        raise _invalid_grant(
            f"At most {MAX_GRANTS_PER_AGENT} grants are allowed per agent",
            field="grants",
            count=len(raw_grants),
        )
    merged: list[dict[str, Any]] = []
    index: dict[tuple[str, str, str], dict[str, Any]] = {}
    for position, raw in enumerate(raw_grants):
        if not isinstance(raw, dict):
            raise _invalid_grant("Each grant must be an object", field=f"grants[{position}]")
        kind = str(raw.get("kind") or "").strip()
        if kind not in ("connector", "media"):
            raise _invalid_grant(
                "Grant kind must be 'connector' or 'media'",
                field=f"grants[{position}].kind",
            )
        tools_raw = raw.get("tools")
        if not isinstance(tools_raw, list) or not tools_raw:
            raise _invalid_grant(
                "tools must be a non-empty list of tool names",
                field=f"grants[{position}].tools",
            )
        if len(tools_raw) > MAX_TOOLS_PER_GRANT:
            raise _invalid_grant(
                f"At most {MAX_TOOLS_PER_GRANT} tools per grant",
                field=f"grants[{position}].tools",
            )
        tools: list[str] = []
        for item in tools_raw:
            if not isinstance(item, str) or not item.strip():
                raise _invalid_grant(
                    "tools entries must be non-empty strings",
                    field=f"grants[{position}].tools",
                )
            name = item.strip()
            if "*" in name:
                raise _invalid_grant(
                    "Wildcard tools are not allowed", field=f"grants[{position}].tools"
                )
            if name not in tools:
                tools.append(name)
        write_policy = raw.get("write_policy")
        if write_policy is None:
            write_policy = "approval"
        if write_policy not in ("approval", "deny"):
            raise _invalid_grant(
                "write_policy must be 'approval' or 'deny'",
                field=f"grants[{position}].write_policy",
            )
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise _invalid_grant(
                "enabled must be a boolean", field=f"grants[{position}].enabled"
            )
        account_ref = raw.get("connector_account_id")
        provider_ref = raw.get("provider_config_id")

        if kind == "connector":
            if provider_ref:
                raise _invalid_grant(
                    "connector grants must not set provider_config_id",
                    field=f"grants[{position}].provider_config_id",
                )
            if not isinstance(account_ref, str) or not account_ref.strip():
                raise _invalid_grant(
                    "connector grants require connector_account_id",
                    field=f"grants[{position}].connector_account_id",
                )
            account_uuid = _parse_uuid(account_ref)
            account = (
                session.scalar(
                    select(ConnectorAccount).where(
                        ConnectorAccount.id == account_uuid,
                        ConnectorAccount.owner_token_hash == owner_token_hash,
                    )
                )
                if account_uuid
                else None
            )
            if account is None:
                raise AppError(
                    "connector_account_not_found",
                    "Connector account not found",
                    status_code=404,
                )
            if account.status != "connected":
                raise AppError(
                    "connector_account_not_connected",
                    f"Connector account status is {account.status}",
                    status_code=422,
                    details={"connector_account_id": str(account.id)},
                )
            toolkit = normalize_toolkit(account.toolkit)
            catalog = TOOL_CATALOG.get(toolkit, {})
            unknown = [tool for tool in tools if tool not in catalog]
            if unknown:
                raise AppError(
                    "tool_not_allowed",
                    f"Tools not supported by toolkit {toolkit}: {', '.join(unknown)}",
                    status_code=422,
                    details={"toolkit": toolkit, "tools": unknown},
                )
            target_id = str(account.id)
            toolkit_value = toolkit
        else:
            if account_ref:
                raise _invalid_grant(
                    "media grants must not set connector_account_id",
                    field=f"grants[{position}].connector_account_id",
                )
            if not isinstance(provider_ref, str) or not provider_ref.strip():
                raise _invalid_grant(
                    "media grants require provider_config_id",
                    field=f"grants[{position}].provider_config_id",
                )
            provider_uuid = _parse_uuid(provider_ref)
            provider = (
                session.scalar(
                    select(ProviderConfig).where(
                        ProviderConfig.id == provider_uuid,
                        ProviderConfig.kind == "media",
                        ProviderConfig.enabled.is_(True),
                        (ProviderConfig.owner_token_hash == owner_token_hash)
                        | (ProviderConfig.scope == "system"),
                    )
                )
                if provider_uuid
                else None
            )
            if provider is None:
                raise AppError(
                    "provider_not_found", "Media provider not found", status_code=404
                )
            allowed = media_tool_names()
            unknown = [tool for tool in tools if tool not in allowed]
            if unknown:
                raise AppError(
                    "tool_not_allowed",
                    f"Tools not supported by media provider: {', '.join(unknown)}",
                    status_code=422,
                    details={"kind": "media", "tools": unknown},
                )
            target_id = str(provider.id)
            toolkit_value = "media"

        key = (kind, target_id, toolkit_value)
        existing = index.get(key)
        if existing is not None:
            # Same account/provider: merge tools; stricter policy wins.
            for tool in tools:
                if tool not in existing["tools"]:
                    existing["tools"].append(tool)
            if write_policy == "deny":
                existing["write_policy"] = "deny"
            existing["enabled"] = bool(existing["enabled"] and enabled)
            continue
        entry = {
            "kind": kind,
            "connector_account_id": target_id if kind == "connector" else None,
            "provider_config_id": target_id if kind == "media" else None,
            "toolkit": toolkit_value,
            "tools": tools,
            "write_policy": write_policy,
            "enabled": enabled,
        }
        index[key] = entry
        merged.append(entry)
    if len(merged) > MAX_GRANTS_PER_AGENT:
        raise _invalid_grant(
            f"At most {MAX_GRANTS_PER_AGENT} grants are allowed per agent",
            field="grants",
        )
    return merged


def replace_tool_grants(
    session: Session,
    owner_token_hash: str,
    agent_id: str,
    raw_grants: list[Any],
) -> dict[str, Any]:
    agent = get_agent_or_404(session, owner_token_hash, agent_id)
    normalized = _validate_and_normalize_grants(session, owner_token_hash, raw_grants)
    for old in session.scalars(
        select(AgentToolGrant).where(AgentToolGrant.agent_definition_id == agent.id)
    ).all():
        session.delete(old)
    session.flush()
    now = _now()
    created: list[AgentToolGrant] = []
    for entry in normalized:
        grant = AgentToolGrant(
            agent_definition_id=agent.id,
            kind=entry["kind"],
            connector_account_id=_parse_uuid(entry["connector_account_id"]),
            provider_config_id=_parse_uuid(entry["provider_config_id"]),
            toolkit=entry["toolkit"],
            tools=entry["tools"],
            write_policy=entry["write_policy"],
            enabled=entry["enabled"],
        )
        session.add(grant)
        created.append(grant)
    agent.revision = int(agent.revision or 1) + 1
    agent.updated_at = now
    session.flush()
    append_event(
        session,
        agent.project_id,
        "agent.updated",
        data={
            "agent_id": str(agent.id),
            "agent_key": agent.key,
            "revision": agent.revision,
            "changed": ["tool_grants"],
            "summary": "工具授权已更新",
        },
    )
    session.flush()
    return {
        "items": [tool_grant_dict(row) for row in created],
        "revision": int(agent.revision),
    }


__all__ = [
    "MEDIA_TOOLS",
    "composio_ready",
    "connect_account",
    "connector_account_dict",
    "delete_account",
    "finalize_connector_oauth_request",
    "get_account_or_404",
    "get_agent_or_404",
    "handle_oauth_callback",
    "list_accounts",
    "list_tool_grants",
    "list_toolkits",
    "replace_tool_grants",
    "supported_tool_names",
    "tool_grant_dict",
    "verify_account",
]
