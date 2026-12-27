from __future__ import annotations

from fastapi.testclient import TestClient

ORIGIN = "http://testserver"


def bootstrap_cookie(client: TestClient) -> tuple[dict, str]:
    response = client.post("/api/session/bootstrap")
    assert response.status_code == 200, response.text
    set_cookie = response.headers.get("set-cookie", "")
    pair = set_cookie.split(";", 1)[0]
    assert pair.startswith("sa_owner=")
    return response.json(), pair


def owner_headers(cookie: str) -> dict[str, str]:
    return {"Cookie": cookie, "Origin": ORIGIN}
