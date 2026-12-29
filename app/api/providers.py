"""Provider Registry and LLM settings APIs (docs/api/07)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash
from app.api.schemas import ErrorEnvelope
from app.api.schemas_providers import (
    LlmSettingsPutRequest,
    LlmSettingsResponse,
    ProviderCreateRequest,
    ProviderDeleteResponse,
    ProviderListResponse,
    ProviderOut,
    ProviderPatchRequest,
    ProviderTestRequest,
    SecretRefsResponse,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.events import now_utc
from app.domain.providers import (
    clear_owner_default_provider,
    create_owner_provider,
    delete_provider,
    get_visible_provider_or_404,
    llm_settings_payload,
    provider_dict,
    provider_list_payload,
    require_owner_provider,
    secret_ref_items,
    set_owner_default_provider,
    update_owner_provider,
    validate_provider_fields,
)
from app.services.provider_probe import probe_provider

router = APIRouter(tags=["providers"])

READONLY_PROVIDER_FIELDS = ("kind", "scope", "adapter", "id", "is_default", "read_only")


def _reject_plaintext_api_key(payload) -> None:
    if "api_key" in payload.model_fields_set:
        raise AppError(
            "invalid_api_key_ref",
            "api_key is not accepted; provide only a secret reference via api_key_ref",
            status_code=422,
        )


def _validation_error(field: str, message: str, **details) -> AppError:
    return AppError(
        "validation_error",
        message,
        status_code=422,
        details={"field": field, **details},
    )


@router.get(
    "/api/providers",
    response_model=ProviderListResponse,
    responses={401: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
    summary="List visible system + owner providers for a kind",
)
def list_providers(
    kind: str = Query(default="llm"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    return provider_list_payload(session, owner_token_hash, kind)


@router.get(
    "/api/providers/secret-refs",
    response_model=SecretRefsResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="List operator-allowed Secret reference names (never values)",
)
def list_secret_refs(
    owner_token_hash: str = Depends(get_owner_token_hash),
) -> dict:
    del owner_token_hash
    return {"items": secret_ref_items(get_settings(), scope="owner")}


@router.post(
    "/api/providers",
    response_model=ProviderOut,
    status_code=201,
    responses={
        401: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create an owner-scope provider config (secret ref only)",
)
def create_provider(
    payload: ProviderCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    _reject_plaintext_api_key(payload)
    fields = validate_provider_fields(
        kind=payload.kind,
        adapter=payload.adapter,
        label=payload.label,
        base_url=payload.base_url,
        api_key_ref=payload.api_key_ref,
        default_model=payload.default_model,
        params=payload.params,
        capabilities=payload.capabilities,
        enabled=payload.enabled,
    )
    provider = create_owner_provider(session, owner_token_hash, fields)
    session.commit()
    return provider_dict(provider)


@router.get(
    "/api/providers/{provider_id}",
    response_model=ProviderOut,
    responses={401: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    summary="Get an owner or system (read-only) provider config",
)
def get_provider(
    provider_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    provider = get_visible_provider_or_404(session, owner_token_hash, provider_id)
    return provider_dict(provider)


@router.patch(
    "/api/providers/{provider_id}",
    response_model=ProviderOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Update an owner provider config (system rows are read-only)",
)
def patch_provider(
    provider_id: str,
    payload: ProviderPatchRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    provider = get_visible_provider_or_404(session, owner_token_hash, provider_id)
    require_owner_provider(provider)
    _reject_plaintext_api_key(payload)
    fields_set = set(payload.model_fields_set)
    readonly = [name for name in READONLY_PROVIDER_FIELDS if name in fields_set]
    if readonly:
        raise AppError(
            "readonly_field",
            f"Fields are read-only: {', '.join(readonly)}",
            status_code=422,
            details={"fields": readonly},
        )
    merged = {
        "kind": provider.kind,
        "adapter": provider.adapter,
        "label": payload.label if "label" in fields_set else provider.label,
        "base_url": payload.base_url if "base_url" in fields_set else provider.base_url,
        "api_key_ref": (
            payload.api_key_ref if "api_key_ref" in fields_set else provider.api_key_ref
        ),
        "default_model": (
            payload.default_model if "default_model" in fields_set else provider.default_model
        ),
        "params": payload.params if "params" in fields_set else provider.params,
        "capabilities": (
            payload.capabilities if "capabilities" in fields_set else provider.capabilities
        ),
        "enabled": payload.enabled if "enabled" in fields_set else provider.enabled,
    }
    for name in ("label", "default_model", "params", "capabilities", "enabled"):
        if name in fields_set and merged[name] is None:
            raise _validation_error(name, f"{name} must not be null")
    normalized = validate_provider_fields(**merged)
    update_owner_provider(session, provider, normalized)
    session.commit()
    return provider_dict(provider)


@router.delete(
    "/api/providers/{provider_id}",
    response_model=ProviderDeleteResponse,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
    summary="Delete an owner provider config (409 if referenced)",
)
def remove_provider(
    provider_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    provider = get_visible_provider_or_404(session, owner_token_hash, provider_id)
    require_owner_provider(provider)
    provider_id_str = str(provider.id)
    delete_provider(session, owner_token_hash, provider)
    session.commit()
    return {"deleted": True, "id": provider_id_str}


@router.post(
    "/api/providers/{provider_id}/test",
    response_model=None,
    responses={
        401: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Run a minimal provider connection test without returning secrets",
)
def test_provider(
    provider_id: str,
    payload: ProviderTestRequest | None = None,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    provider = get_visible_provider_or_404(session, owner_token_hash, provider_id)
    model_override: str | None = None
    if payload is not None and payload.model is not None:
        trimmed = payload.model.strip()
        if not trimmed or len(trimmed) > 200:
            raise _validation_error("model", "model must be 1-200 characters")
        model_override = trimmed
    return probe_provider(provider, model_override=model_override)


@router.post(
    "/api/providers/{provider_id}/set-default",
    response_model=ProviderOut,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
    },
    summary="Set an owner provider as the default for its kind",
)
def set_default_provider(
    provider_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    provider = get_visible_provider_or_404(session, owner_token_hash, provider_id)
    require_owner_provider(provider)
    set_owner_default_provider(session, owner_token_hash, provider)
    session.commit()
    return provider_dict(provider)


@router.get(
    "/api/settings/llm",
    response_model=LlmSettingsResponse,
    responses={401: {"model": ErrorEnvelope}},
    summary="Resolve owner/system default LLM provider settings",
)
def get_llm_settings(
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    return llm_settings_payload(session, owner_token_hash)


@router.put(
    "/api/settings/llm",
    response_model=LlmSettingsResponse,
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Set or clear the owner default LLM provider",
)
def put_llm_settings(
    payload: LlmSettingsPutRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    if payload.default_provider_id is None:
        if payload.default_model is not None:
            raise _validation_error(
                "default_model", "default_model requires default_provider_id"
            )
        clear_owner_default_provider(session, owner_token_hash, "llm")
        session.commit()
        return llm_settings_payload(session, owner_token_hash)

    provider = get_visible_provider_or_404(
        session, owner_token_hash, payload.default_provider_id
    )
    require_owner_provider(provider)
    if provider.kind != "llm":
        raise _validation_error(
            "default_provider_id", "default_provider_id must reference an llm provider"
        )
    if not provider.enabled:
        raise _validation_error(
            "default_provider_id",
            "default_provider_id must reference an enabled provider",
            reason="provider_disabled",
        )
    if payload.default_model is not None:
        if not isinstance(payload.default_model, str) or not 1 <= len(
            payload.default_model.strip()
        ) <= 200:
            raise _validation_error("default_model", "default_model must be 1-200 characters")
        provider.default_model = payload.default_model.strip()
        provider.updated_at = now_utc()
        session.flush()
    set_owner_default_provider(session, owner_token_hash, provider)
    session.commit()
    return llm_settings_payload(session, owner_token_hash)
