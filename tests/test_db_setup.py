from __future__ import annotations

import os
import subprocess
import time

import psycopg
import pytest
from support import PYTHON, ROOT, execute, query, run_cmd


def test_setup_is_idempotent_and_alembic_upgrade_is_repeatable(db_url: str) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "alembic: head; procrastinate: installed" in first.stdout

    second = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "procrastinate: already-present" in second.stdout

    for _ in range(2):
        upgrade = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
        assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr

    tables = {
        row[0]
        for row in query(db_url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    }
    domain_tables = {
        "owners",
        "projects",
        "issues",
        "issue_dependencies",
        "agent_definitions",
        "provider_configs",
        "conversations",
        "conversation_agents",
        "messages",
        "message_attachments",
        "cards",
        "requests",
        "inbox_events",
        "decisions",
        "tickets",
        "assignments",
        "versions",
        "builds",
        "artifacts",
        "policies",
        "memory_files",
        "schedules",
        "webhook_endpoints",
        "project_events",
        "app_state",
        "assets",
        "asset_jobs",
        "canvas_items",
        "canvas_groups",
        "version_assets",
        "tool_calls",
        "llm_calls",
        "feedback",
        "eval_runs",
        "eval_disagreements",
        "skill_catalog",
        "owner_skills",
        "skill_files",
        "agent_skill_bindings",
        "connector_accounts",
        "agent_tool_grants",
        "outbox_messages",
        "idempotency_keys",
        "token_usage_daily",
        "runtime_instances",
    }
    assert tables == {
        "alembic_version",
        "procrastinate_jobs",
        "procrastinate_events",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    } | domain_tables


def test_upgrade_from_existing_0000_baseline_is_incremental(db_url: str) -> None:
    baseline = run_cmd([PYTHON, "-m", "alembic", "upgrade", "0000_baseline"])
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    assert query(db_url, "SELECT version_num FROM alembic_version") == [("0000_baseline",)]

    upgrade = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr
    assert query(db_url, "SELECT version_num FROM alembic_version") == [
        ("0010_runtime_lifecycle",)
    ]

    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr


def test_runtime_lifecycle_migration_roundtrip(db_url: str) -> None:
    upgrade = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr
    downgrade = run_cmd([PYTHON, "-m", "alembic", "downgrade", "0009_retention_gc"])
    assert downgrade.returncode == 0, downgrade.stdout + downgrade.stderr
    assert query(db_url, "SELECT to_regclass('runtime_instances') IS NULL") == [(True,)]
    assert query(db_url, "SELECT version_num FROM alembic_version") == [
        ("0009_retention_gc",)
    ]
    again = run_cmd([PYTHON, "-m", "alembic", "upgrade", "head"])
    assert again.returncode == 0, again.stdout + again.stderr
    assert query(db_url, "SELECT version_num FROM alembic_version") == [
        ("0010_runtime_lifecycle",)
    ]
    constraints = {
        row[0]
        for row in query(
            db_url,
            "SELECT conname FROM pg_constraint WHERE conrelid = 'runtime_instances'::regclass",
        )
    }
    for name in (
        "ck_runtime_instances_state_valid",
        "ck_runtime_instances_tier_valid",
        "ck_runtime_instances_usage_non_negative",
        "uq_runtime_instances_project_id",
        "fk_runtime_instances_project_id_projects",
    ):
        assert name in constraints, name
    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr


def test_p0_constraints_and_partial_unique_indexes_exist(db_url: str) -> None:
    result = run_cmd([PYTHON, "-m", "app.db", "migrate"])
    assert result.returncode == 0, result.stdout + result.stderr

    index_defs = {
        name: definition
        for name, definition in query(
            db_url,
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
        )
    }
    assert "WHERE is_default" in index_defs["uq_projects_owner_default"]
    assert "UNIQUE" in index_defs["uq_projects_owner_default"]
    assert "WHERE ((scope = 'system'::text) AND is_default)" in index_defs[
        "uq_provider_configs_system_default"
    ] or "WHERE" in index_defs["uq_provider_configs_system_default"]
    assert "WHERE" in index_defs["uq_provider_configs_owner_default"]
    assert "WHERE (role = 'user'::text)" in index_defs["uq_messages_conversation_queue_order"]
    assert "WHERE is_template" in index_defs["uq_agent_definitions_template_key"]

    foreign_keys = {
        row[0]
        for row in query(
            db_url,
            "SELECT conname FROM pg_constraint WHERE contype = 'f'",
        )
    }
    for name in (
        "fk_projects_head_version_id_versions",
        "fk_projects_published_version_id_versions",
        "fk_conversations_current_version_id_versions",
        "fk_issues_source_ticket_id_tickets",
        "fk_inbox_events_decision_id_decisions",
        "fk_requests_card_id_cards",
    ):
        assert name in foreign_keys, name

    # The partial unique index rejects a second default project for one owner.
    execute(db_url, "INSERT INTO owners(token_hash) VALUES ('hash-a')")
    execute(
        db_url,
        "INSERT INTO projects(id, owner_token_hash, key, name, is_default) "
        "VALUES (gen_random_uuid(), 'hash-a', 'SA', 'Default', true)",
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        execute(
            db_url,
            "INSERT INTO projects(id, owner_token_hash, key, name, is_default) "
            "VALUES (gen_random_uuid(), 'hash-a', 'P01', 'Other', true)",
        )


def test_procrastinate_first_then_setup_also_works(db_url: str) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "ensure-procrastinate"])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "procrastinate: installed" in first.stdout

    second = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "procrastinate: already-present" in second.stdout


def test_existing_procrastinate_jobs_skips_apply_schema(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = run_cmd([PYTHON, "-m", "app.db", "ensure-procrastinate"])
    assert first.returncode == 0, first.stdout + first.stderr

    from procrastinate.schema import SchemaManager

    def _fail_apply_schema(self: object, *args: object, **kwargs: object) -> None:
        raise AssertionError("apply_schema must not run when procrastinate_jobs exists")

    monkeypatch.setattr(SchemaManager, "apply_schema", _fail_apply_schema)

    from app.db import ensure_procrastinate_schema

    assert ensure_procrastinate_schema() == "already-present"


def test_procrastinate_install_is_serialized_by_advisory_lock(db_url: str) -> None:
    from app.db import SCHEMA_LOCK_KEY

    blocker = psycopg.connect(db_url, autocommit=True)
    blocker.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK_KEY,))
    proc: subprocess.Popen[str] | None = None
    try:
        env = os.environ.copy()
        env["DATABASE_URL"] = db_url
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            [PYTHON, "-m", "app.db", "ensure-procrastinate"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.5)
        assert proc.poll() is None, "installer must wait for the advisory lock"
        assert query(db_url, "SELECT to_regclass('procrastinate_jobs') IS NULL") == [(True,)]

        blocker.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK_KEY,))
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, out + err
        assert "procrastinate: installed" in out
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        blocker.close()
