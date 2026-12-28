"""W7 cron/timezone boundary tests for schedule next-run computation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.errors import AppError
from app.domain.schedules import (
    MAX_PREVIEW_COUNT,
    next_run_after,
    preview_next_runs,
)


def test_next_run_shanghai_cross_year_conversion() -> None:
    result = next_run_after(
        "30 8 * * *",
        "Asia/Shanghai",
        after=datetime(2026, 12, 31, 23, 0, tzinfo=UTC),
    )
    assert result == datetime(2027, 1, 1, 0, 30, tzinfo=UTC)


def test_next_run_naive_after_is_treated_as_utc() -> None:
    result = next_run_after(
        "0 0 * * *",
        "UTC",
        after=datetime(2026, 12, 31, 23, 59, 59),  # noqa: DTZ001 - intentionally naive
    )
    assert result == datetime(2027, 1, 1, 0, 0, tzinfo=UTC)


def test_cron_dst_spring_forward_clamps_nonexistent_local_time() -> None:
    runs = preview_next_runs(
        "30 2 * * *",
        "America/New_York",
        3,
        after=datetime(2026, 3, 7, 12, 0, tzinfo=UTC),
    )
    # 2026-03-08 02:30 does not exist in New York; croniter shifts it to
    # 03:00 EDT (07:00Z). Subsequent days return to 02:30 local (06:30Z).
    assert runs == [
        "2026-03-08T07:00:00Z",
        "2026-03-09T06:30:00Z",
        "2026-03-10T06:30:00Z",
    ]


def test_cron_dst_fall_back_emits_one_local_wall_time() -> None:
    runs = preview_next_runs(
        "30 1 * * *",
        "America/New_York",
        4,
        after=datetime(2026, 10, 31, 12, 0, tzinfo=UTC),
    )
    # 2026-11-01 01:30 happens twice in New York (EDT 05:30Z then EST 06:30Z);
    # the local wall-clock schedule fires once, keeping the first occurrence.
    assert runs == [
        "2026-11-01T05:30:00Z",
        "2026-11-02T06:30:00Z",
        "2026-11-03T06:30:00Z",
        "2026-11-04T06:30:00Z",
    ]

    # After dispatching the first fold, the repeated fold is skipped.
    assert next_run_after(
        "30 1 * * *",
        "America/New_York",
        after=datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
    ) == datetime(2026, 11, 2, 6, 30, tzinfo=UTC)
    # A scheduler created between the folds still catches the once-only 01:30 EST.
    assert next_run_after(
        "30 1 * * *",
        "America/New_York",
        after=datetime(2026, 11, 1, 6, 0, tzinfo=UTC),
    ) == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)


def test_cron_leap_day_and_preview_count_clamping() -> None:
    leap = next_run_after(
        "0 0 29 2 *",
        "UTC",
        after=datetime(2026, 3, 1, tzinfo=UTC),
    )
    assert leap == datetime(2028, 2, 29, tzinfo=UTC)

    runs = preview_next_runs(
        "0 0 29 2 *",
        "UTC",
        3,
        after=datetime(2026, 3, 1, tzinfo=UTC),
    )
    assert runs == [
        "2028-02-29T00:00:00Z",
        "2032-02-29T00:00:00Z",
        "2036-02-29T00:00:00Z",
    ]

    assert MAX_PREVIEW_COUNT == 50
    assert len(preview_next_runs("0 0 * * *", "UTC", 0)) == 1
    assert len(preview_next_runs("0 0 * * *", "UTC", 100)) == 50


def test_cron_validation_rejects_unknown_timezone_and_bad_cron() -> None:
    with pytest.raises(AppError) as exc:
        next_run_after("0 0 29 2 *", "Mars/Olympus")
    assert exc.value.code == "invalid_schedule"

    with pytest.raises(AppError) as exc:
        preview_next_runs("0 0 8 * * *", "UTC", 3)
    assert exc.value.code == "invalid_schedule"
