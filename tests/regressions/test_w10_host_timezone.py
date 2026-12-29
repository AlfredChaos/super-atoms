"""W10-5 regression tests: host timezone independence + single-level subdomains.

Two hidden assumptions made explicit:

* cron/schedule computation uses the explicit IANA zone (``ZoneInfo``), never
  the host/process local timezone (``TZ``); changing ``TZ`` must not move a
  schedule's UTC trigger time;
* app subdomains are a single-level wildcard: only ``<label>.<domain>`` maps to
  an app, and a nested label (``a.b.<domain>``) must never resolve an app.
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.domain.schedules import next_run_after
from app.main import create_app


def test_cron_next_run_is_independent_of_host_timezone() -> None:
    # 2027-01-01 00:00 Asia/Shanghai == 2026-12-31 16:00 UTC.
    after = datetime(2026, 12, 31, 16, 0, tzinfo=UTC)
    expected = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
    baseline = next_run_after("30 8 * * *", "Asia/Shanghai", after=after)
    assert baseline == expected

    previous = os.environ.get("TZ")
    try:
        os.environ["TZ"] = "America/New_York"
        if hasattr(time, "tzset"):
            time.tzset()
        assert next_run_after("30 8 * * *", "Asia/Shanghai", after=after) == expected
        # A naive `after` is still interpreted as UTC, not as host-local time.
        naive_after = datetime(2026, 12, 31, 16, 0)  # noqa: DTZ001 - intentionally naive
        assert next_run_after("30 8 * * *", "Asia/Shanghai", after=naive_after) == expected
        # The explicit zone still follows its own DST rules, unaffected by TZ.
        # US spring-forward 2027-03-14: 02:30 does not exist in New York, so
        # croniter shifts it to 03:00 EDT (07:00Z).
        ny_spring = next_run_after(
            "30 2 * * *",
            "America/New_York",
            after=datetime(2027, 3, 13, 12, 0, tzinfo=UTC),
        )
        assert ny_spring == datetime(2027, 3, 14, 7, 0, tzinfo=UTC)
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        if hasattr(time, "tzset"):
            time.tzset()


def test_multi_level_subdomain_never_resolves_to_an_app(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        # Single-level labels still go through the app-host path (unknown -> 404).
        nested = client.get("/", headers={"Host": "a.b.alfred-develop.online"})
        assert nested.status_code == 404, nested.text
        assert nested.json()["error"]["code"] == "app_not_found"
        # Owner APIs are not served on the nested host either.
        owner_api = client.get(
            "/api/session", headers={"Host": "a.b.alfred-develop.online"}
        )
        assert owner_api.status_code == 404
