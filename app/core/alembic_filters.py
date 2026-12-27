"""Alembic reflection filters (GATE-T0 freeze).

Procrastinate owns ``procrastinate_*`` tables, Agno owns the ``agno`` schema /
``agno_*`` tables, and only the ``public`` schema belongs to our Alembic
history. Autogenerate/compare must never see the framework-owned objects.
"""

from __future__ import annotations

from typing import Any

PUBLIC_SCHEMA = "public"
EXCLUDED_TABLE_PREFIXES = ("procrastinate_", "agno_")
EXCLUDED_TABLE_NAMES = frozenset({"alembic_version"})


def is_excluded_table(name: str | None) -> bool:
    if not name:
        return False
    return name in EXCLUDED_TABLE_NAMES or name.startswith(EXCLUDED_TABLE_PREFIXES)


def include_name(name: str | None, type_: str, parent_names: dict[str, Any]) -> bool:
    """Alembic ``include_name`` callback: only public schema + owned tables."""
    if type_ == "schema":
        return name in (None, PUBLIC_SCHEMA)
    if type_ == "table":
        schema = parent_names.get("schema_name") or parent_names.get("schema")
        if schema is not None and schema != PUBLIC_SCHEMA:
            return False
        return not is_excluded_table(name)
    return True


def include_object(
    obj: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object | None,
) -> bool:
    """Alembic ``include_object`` callback: defense-in-depth for reflection."""
    schema = getattr(obj, "schema", None)
    if getattr(obj, "schema", None) is None and hasattr(obj, "table"):
        schema = getattr(obj.table, "schema", None)
    if schema is not None and schema != PUBLIC_SCHEMA:
        return False

    if type_ == "table":
        return not is_excluded_table(name)

    table = getattr(obj, "table", None)
    if table is not None:
        table_schema = getattr(table, "schema", None)
        if table_schema is not None and table_schema != PUBLIC_SCHEMA:
            return False
        table_name = getattr(table, "name", None)
        if table_name is not None and is_excluded_table(table_name):
            return False

    return True
