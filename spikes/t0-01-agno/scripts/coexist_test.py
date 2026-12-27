#!/usr/bin/env python3
"""Verify AgentOS app + custom FastAPI /health, cookie session, and custom SSE coexist."""

from __future__ import annotations

import os
import sys

import httpx

BASE = os.environ.get("SPIKE_URL", "http://127.0.0.1:8765")


def main() -> int:
    results: list[str] = []
    with httpx.Client(base_url=BASE, timeout=30) as client:
        r = client.get("/health")
        assert r.status_code == 200, (r.status_code, r.text)
        health = r.json()
        assert health["status"] == "ok" and health["custom_route"] is True and health["db"] == "ok", health
        results.append(f"GET /health -> {r.status_code} {health}")

        r = client.get("/spike/session")
        assert r.status_code == 401, (r.status_code, r.text)
        results.append("GET /spike/session without cookie -> 401 (expected)")

        r = client.post("/spike/session/bootstrap")
        assert r.status_code == 200, (r.status_code, r.text)
        owner = r.json()["owner"]
        set_cookie = r.headers.get("set-cookie", "")
        assert "sa_owner=" in set_cookie and "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie, set_cookie
        assert client.cookies.get("sa_owner") == owner
        results.append(f"POST /spike/session/bootstrap -> owner={owner}; Set-Cookie contains sa_owner/HttpOnly/SameSite=lax")

        r = client.get("/spike/session")
        assert r.status_code == 200 and r.json()["owner"] == owner, (r.status_code, r.text)
        results.append("GET /spike/session with cookie -> 200 same owner (cookie survives AgentOS middleware)")

        r = client.get("/agents")
        assert r.status_code == 200, (r.status_code, r.text)
        agents = r.json()
        assert isinstance(agents, list) and any(a.get("id") == "milo" for a in agents), agents
        results.append(f"AgentOS GET /agents -> {r.status_code}, agents={[a.get('id') for a in agents]}")

        r = client.get("/agents/milo")
        assert r.status_code == 200, (r.status_code, r.text)
        results.append("AgentOS GET /agents/milo -> 200")

        r = client.get("/spike/runs/nonexistent/events")
        assert r.status_code == 200, (r.status_code, r.text)
        assert r.headers.get("content-type", "").startswith("text/event-stream"), r.headers
        assert "event: end" in r.text, r.text
        results.append("Custom SSE GET /spike/runs/nonexistent/events -> 200 text/event-stream with end event")

        r = client.get("/docs")
        assert r.status_code == 404, (r.status_code, r.text)
        results.append("GET /docs -> 404 (AgentOS docs_enabled=False disabled FastAPI docs on shared base_app)")

    print("\n".join(f"PASS: {line}" for line in results))
    print("COEXIST_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
