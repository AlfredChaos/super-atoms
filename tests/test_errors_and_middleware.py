from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import AppError
from app.main import create_app


class EchoBody(BaseModel):
    n: int


def _app_with_test_routes() -> FastAPI:
    application = create_app()

    @application.get("/_test/app-error")
    def _app_error() -> dict[str, str]:
        raise AppError(
            "request_already_answered",
            "Request was already answered",
            status_code=409,
            details={"request_id": "r_1"},
        )

    @application.get("/_test/boom")
    def _boom() -> dict[str, str]:
        raise RuntimeError(
            "boom Authorization: Bearer leak-token-123456 and sk-secret-123456"
        )

    @application.post("/_test/validate")
    def _validate(payload: EchoBody) -> dict[str, int]:
        return {"n": payload.n}

    return application


def test_health_live_returns_expected_body_and_request_id() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "alive", "service": "super-atoms"}
        request_id = response.headers.get("X-Request-Id")
        assert request_id and request_id.startswith("req_")

        echoed = client.get("/health/live", headers={"X-Request-Id": "client.req-123"})
        assert echoed.headers["X-Request-Id"] == "client.req-123"

        replaced = client.get("/health/live", headers={"X-Request-Id": "bad id space"})
        assert replaced.headers["X-Request-Id"] != "bad id space"
        assert replaced.headers["X-Request-Id"].startswith("req_")


def test_unknown_route_returns_error_envelope_with_matching_request_id() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/does-not-exist")
        assert response.status_code == 404
        body = response.json()
        assert body["error"]["code"] == "not_found"
        assert isinstance(body["error"]["message"], str)
        assert body["request_id"] == response.headers["X-Request-Id"]


def test_app_error_returns_envelope_with_details() -> None:
    with TestClient(_app_with_test_routes()) as client:
        response = client.get("/_test/app-error", headers={"X-Request-Id": "req_app_error"})
        assert response.status_code == 409
        assert response.headers["X-Request-Id"] == "req_app_error"
        body = response.json()
        assert body == {
            "error": {
                "code": "request_already_answered",
                "message": "Request was already answered",
                "details": {"request_id": "r_1"},
            },
            "request_id": "req_app_error",
        }


def test_unhandled_exception_returns_generic_internal_error() -> None:
    with TestClient(_app_with_test_routes(), raise_server_exceptions=False) as client:
        response = client.get("/_test/boom")
        assert response.status_code == 500
        body = response.json()
        assert body["error"]["code"] == "internal_error"
        assert body["error"]["message"] == "Internal server error"
        assert body["request_id"] == response.headers["X-Request-Id"]
        assert "boom" not in response.text
        assert "leak-token" not in response.text
        assert "sk-secret" not in response.text


def test_validation_error_returns_envelope_without_echoing_input() -> None:
    with TestClient(_app_with_test_routes()) as client:
        response = client.post("/_test/validate", json={"n": "not-a-number"})
        assert response.status_code == 422
        body = response.json()
        assert body["error"]["code"] == "validation_error"
        assert body["error"]["details"]["errors"]
        assert body["request_id"] == response.headers["X-Request-Id"]
        assert "not-a-number" not in response.text
