"""Unified API error envelope and FastAPI exception handlers (docs/api/12)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id

logger = logging.getLogger("super_atoms.errors")


class AppError(Exception):
    """Expected application error carrying a stable API error code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = headers


def error_envelope(
    code: str,
    message: str,
    *,
    details: Any | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error, "request_id": request_id}


def _request_id(request: Request) -> str | None:
    value = get_request_id()
    if value:
        return value
    state_value = getattr(request.state, "request_id", None)
    return state_value if isinstance(state_value, str) else None


def _json_error(
    *,
    status_code: int,
    code: str,
    message: str,
    request: Request,
    details: Any | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    response_headers = dict(headers or {})
    if request_id:
        response_headers["X-Request-Id"] = request_id
    return JSONResponse(
        status_code=status_code,
        content=error_envelope(code, message, details=details, request_id=request_id),
        headers=response_headers,
    )


def _code_for_status(status_code: int) -> str:
    if status_code == 404:
        return "not_found"
    if status_code == 422:
        return "validation_error"
    if status_code in (400, 405):
        return "bad_request"
    if status_code == 401:
        return "unauthenticated"
    if status_code == 403:
        return "forbidden"
    if status_code == 409:
        return "conflict"
    if status_code == 413:
        return "payload_too_large"
    if status_code == 503:
        return "service_unavailable"
    if status_code >= 500:
        return "internal_error"
    return "bad_request"


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return _json_error(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        request=request,
        details=exc.details,
        headers=exc.headers,
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    headers = dict(exc.headers) if exc.headers else None
    return _json_error(
        status_code=exc.status_code,
        code=_code_for_status(exc.status_code),
        message=message,
        request=request,
        headers=headers,
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Omit pydantic's raw "input" values: request bodies may contain secrets.
    errors = [
        {
            "loc": list(error.get("loc", [])),
            "msg": str(error.get("msg", "Invalid value")),
            "type": str(error.get("type", "value_error")),
        }
        for error in exc.errors()
    ]
    return _json_error(
        status_code=422,
        code="validation_error",
        message="Request validation failed",
        request=request,
        details={"errors": errors},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled exception while processing request", exc_info=exc)
    return _json_error(
        status_code=500,
        code="internal_error",
        message="Internal server error",
        request=request,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
