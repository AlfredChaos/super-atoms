"""Minimal Composio REST client (v3.1) for real connector accounts.

Uses only the standard library (``urllib``) so ``app.domain`` keeps its
import boundaries. Every failure maps to ``AppError("connector_unavailable",
..., status_code=503)``; the API key is read from ``Settings`` at call time and
never logged, returned, or persisted.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError

logger = logging.getLogger("super_atoms.composio")

DEFAULT_API_BASE = "https://backend.composio.dev/api/v3.1"
REQUEST_TIMEOUT_SECONDS = 15

# Super Atoms toolkit name -> Composio toolkit slug.
TOOLKIT_SLUGS: dict[str, str] = {
    "gmail": "gmail",
    "google_calendar": "googlecalendar",
    "slack": "slack",
}

# (api_base, composio slug) -> auth_config_id
_AUTH_CONFIG_CACHE: dict[tuple[str, str], str] = {}


class ComposioError(AppError):
    """Upstream Composio failure (always 503 ``connector_unavailable``)."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        details: dict[str, Any] = {"provider": "composio"}
        if status is not None:
            details["upstream_status"] = status
        super().__init__(
            "connector_unavailable",
            message,
            status_code=503,
            details=details,
        )


def toolkit_slug(toolkit: str) -> str:
    value = str(toolkit or "").strip().lower().replace("-", "_")
    if value in TOOLKIT_SLUGS:
        return TOOLKIT_SLUGS[value]
    return value.replace("_", "")


def normalize_slug(slug: Any) -> str:
    return str(slug or "").strip().lower().replace("-", "").replace("_", "")


def clear_auth_config_cache() -> None:
    """Clear the in-process auth config cache (tests / config changes)."""
    _AUTH_CONFIG_CACHE.clear()


def _api_key(settings: Settings) -> str:
    secret = settings.composio_api_key
    value = secret.get_secret_value().strip() if secret is not None else ""
    if not value:
        raise ComposioError("Composio API key is not configured on this deployment.")
    return value


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _decode_body(raw: bytes) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ComposioError("Composio returned an invalid JSON response.") from exc
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        return {"items": parsed}
    return {"value": parsed}


def _request(
    settings: Settings,
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    key = _api_key(settings)
    base = (settings.composio_api_base or DEFAULT_API_BASE).rstrip("/")
    url = f"{base}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "x-api-key": key,
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        snippet = ""
        try:
            snippet = _redact(exc.read().decode("utf-8", "replace")[:300], key)
        except Exception:
            snippet = ""
        logger.warning(
            "Composio %s %s failed with HTTP %s: %s", method, path, exc.code, snippet
        )
        raise ComposioError(
            f"Composio {method} {path} failed with HTTP {exc.code}.",
            status=exc.code,
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        message = _redact(str(exc), key)
        logger.warning("Composio %s %s request failed: %s", method, path, message)
        raise ComposioError(f"Composio {method} {path} request failed.") from None
    return _decode_body(raw)


def resolve_auth_config(settings: Settings, toolkit: str) -> str:
    """Return a Composio-managed auth config id for the toolkit, creating one if needed."""
    slug = toolkit_slug(toolkit)
    cache_key = ((settings.composio_api_base or DEFAULT_API_BASE).rstrip("/"), slug)
    cached = _AUTH_CONFIG_CACHE.get(cache_key)
    if cached:
        return cached
    payload = _request(
        settings,
        "GET",
        "/auth_configs",
        params={"toolkit_slug": slug, "is_composio_managed": "true"},
    )
    items = payload.get("items")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            config_id = item.get("id")
            if not config_id:
                continue
            if item.get("is_composio_managed") is False:
                continue
            toolkit_info = item.get("toolkit")
            if (
                isinstance(toolkit_info, dict)
                and toolkit_info.get("slug")
                and normalize_slug(toolkit_info["slug"]) != normalize_slug(slug)
            ):
                continue
            _AUTH_CONFIG_CACHE[cache_key] = str(config_id)
            return str(config_id)
    created = _request(
        settings,
        "POST",
        "/auth_configs",
        body={
            "toolkit": {"slug": slug},
            "auth_config": {
                "type": "use_composio_managed_auth",
                "name": f"super-atoms {slug}",
            },
        },
    )
    auth_config = created.get("auth_config")
    config_id = auth_config.get("id") if isinstance(auth_config, dict) else None
    if not config_id:
        config_id = created.get("id")
    if not config_id:
        raise ComposioError("Composio did not return an auth config id.")
    _AUTH_CONFIG_CACHE[cache_key] = str(config_id)
    return str(config_id)


def create_connect_link(
    settings: Settings,
    *,
    toolkit: str,
    composio_user_id: str,
    callback_url: str,
) -> dict[str, Any]:
    """Create a Composio OAuth connect link bound to the owner's Composio user id."""
    auth_config_id = resolve_auth_config(settings, toolkit)
    payload = _request(
        settings,
        "POST",
        "/connected_accounts/link",
        body={
            "auth_config_id": auth_config_id,
            "user_id": composio_user_id,
            "callback_url": callback_url,
        },
    )
    redirect_url = payload.get("redirect_url")
    if not redirect_url:
        raise ComposioError("Composio did not return a connect link.")
    return {
        "redirect_url": str(redirect_url),
        "link_token": payload.get("link_token"),
        "connected_account_id": payload.get("connected_account_id"),
        "expires_at": payload.get("expires_at"),
    }


def get_connected_account(settings: Settings, connected_account_id: str) -> dict[str, Any]:
    """Fetch a single Composio connected account."""
    ca_id = urllib.parse.quote(str(connected_account_id), safe="")
    payload = _request(settings, "GET", f"/connected_accounts/{ca_id}")
    if not payload:
        raise ComposioError("Composio did not return a connected account.")
    return payload


def list_connected_accounts(
    settings: Settings,
    *,
    composio_user_id: str,
    toolkit: str,
) -> list[dict[str, Any]]:
    """List the user's connected accounts for one toolkit slug."""
    slug = toolkit_slug(toolkit)
    payload = _request(
        settings,
        "GET",
        "/connected_accounts",
        params={"user_ids": composio_user_id, "toolkit_slugs": slug},
    )
    items = payload.get("items")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def connected_account_slug(account: dict[str, Any]) -> str:
    toolkit_info = account.get("toolkit")
    if isinstance(toolkit_info, dict):
        return normalize_slug(toolkit_info.get("slug"))
    if isinstance(toolkit_info, str):
        return normalize_slug(toolkit_info)
    return normalize_slug(account.get("toolkit_slug"))


def is_active_connected_account(account: dict[str, Any], *, expected_slug: str) -> bool:
    status = str(account.get("status") or "").strip().upper()
    if status != "ACTIVE":
        return False
    return connected_account_slug(account) == normalize_slug(expected_slug)


def create_session(
    settings: Settings,
    *,
    toolkit: str,
    composio_user_id: str,
    connected_account_id: str,
    tools: list[str],
) -> dict[str, str]:
    """Create a Composio Session MCP bound to one connected account and tool subset."""
    slug = toolkit_slug(toolkit)
    payload = _request(
        settings,
        "POST",
        "/tool_router/session",
        body={
            "user_id": composio_user_id,
            "toolkits": {"enable": [slug]},
            "tools": {slug: {"enable": list(tools)}},
            "connected_accounts": {slug: [connected_account_id]},
            "manage_connections": {"enable": False},
            "workbench": {"enable": False},
            "preload": {"tools": "all"},
            "search": {"enable": False},
            "execute": {"enable_multi_execute": False},
        },
    )
    session_id = payload.get("session_id")
    mcp_info = payload.get("mcp")
    mcp_url = mcp_info.get("url") if isinstance(mcp_info, dict) else None
    if not session_id or not mcp_url:
        raise ComposioError("Composio did not return a session MCP endpoint.")
    return {"session_id": str(session_id), "mcp_url": str(mcp_url)}


def delete_connected_account(settings: Settings, connected_account_id: str) -> bool:
    """Best-effort removal of a Composio connected account; never raises."""
    ca_id = str(connected_account_id or "").strip()
    if not ca_id:
        return False
    try:
        _request(
            settings,
            "DELETE",
            f"/connected_accounts/{urllib.parse.quote(ca_id, safe='')}",
        )
    except AppError:
        return False
    except Exception:
        return False
    return True


__all__ = [
    "ComposioError",
    "clear_auth_config_cache",
    "connected_account_slug",
    "create_connect_link",
    "create_session",
    "delete_connected_account",
    "get_connected_account",
    "is_active_connected_account",
    "list_connected_accounts",
    "normalize_slug",
    "resolve_auth_config",
    "toolkit_slug",
]
