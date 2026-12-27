"""Domain layer (product truth: models, repositories, state machines).

Boundary rules (architecture §5.6): this package must not import ``agno``,
``app.api``, ``app.worker`` or ``app.agent_runtime``. S1-01 adds business
models and migrations on top of ``app.domain.base.Base``.
"""

from __future__ import annotations

from app.domain import models

__all__ = ["models"]
