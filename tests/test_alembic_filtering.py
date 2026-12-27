from __future__ import annotations

import psycopg
from sqlalchemy import Column, Index, Integer, MetaData, Table
from support import PYTHON, run_cmd

from app.core.alembic_filters import include_name, include_object


def test_include_name_filters_framework_objects_and_non_public_schemas() -> None:
    assert include_name("public", "schema", {}) is True
    assert include_name(None, "schema", {}) is True
    assert include_name("agno", "schema", {}) is False
    assert include_name("custom", "schema", {}) is False
    assert include_name("projects", "table", {"schema_name": "public"}) is True
    assert include_name("projects", "table", {"schema_name": "agno"}) is False
    assert include_name("procrastinate_jobs", "table", {"schema_name": "public"}) is False
    assert include_name("agno_sessions", "table", {"schema_name": "public"}) is False
    assert include_name("agno_sessions", "table", {"schema_name": "agno"}) is False
    assert include_name("alembic_version", "table", {"schema_name": "public"}) is False


def test_include_object_filters_tables_columns_and_indexes() -> None:
    md = MetaData()
    owned = Table("projects", md, Column("id", Integer, primary_key=True))
    assert include_object(owned, "projects", "table", True, None) is True
    assert include_object(owned.c.id, "id", "column", True, None) is True

    proc = Table("procrastinate_jobs", md, Column("id", Integer, primary_key=True))
    assert include_object(proc, "procrastinate_jobs", "table", True, None) is False
    assert include_object(proc.c.id, "id", "column", True, None) is False
    proc_index = Index("ix_procrastinate_jobs_id", proc.c.id)
    assert include_object(proc_index, "ix_procrastinate_jobs_id", "index", True, None) is False

    agno = Table(
        "agno_sessions", md, Column("id", Integer, primary_key=True), schema="agno"
    )
    assert include_object(agno, "agno_sessions", "table", True, None) is False

    other = Table(
        "other_table", md, Column("id", Integer, primary_key=True), schema="custom"
    )
    assert include_object(other, "other_table", "table", True, None) is False


def test_alembic_check_ignores_agno_procrastinate_and_other_schemas(db_url: str) -> None:
    setup = run_cmd([PYTHON, "-m", "app.db", "setup"])
    assert setup.returncode == 0, setup.stdout + setup.stderr

    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA agno")
        conn.execute("CREATE TABLE agno.agno_sessions (id int)")
        conn.execute("CREATE SCHEMA custom")
        conn.execute("CREATE TABLE custom.other_table (id int)")
        conn.execute("CREATE TABLE public.agno_extra (id int)")
        conn.execute("CREATE TABLE public.procrastinate_extra (id int)")

    check = run_cmd([PYTHON, "-m", "alembic", "check"])
    assert check.returncode == 0, check.stdout + check.stderr
    assert "No new upgrade operations detected" in check.stdout + check.stderr
