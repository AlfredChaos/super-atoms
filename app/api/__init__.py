"""HTTP API layer.

Boundary rule (architecture §5.6): this package must not import ``agno`` or
``app.agent_runtime``. Debug-only entries, if ever added, live in
``debug*.py`` files and are excluded from the boundary test.
"""
