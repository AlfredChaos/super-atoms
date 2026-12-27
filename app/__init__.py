"""Super Atoms backend application package.

The package import hard-disables Agno telemetry before any module can import
Agno (GATE-T0 freeze: ``AGNO_TELEMETRY=false``). ``app.core.config`` repeats
the same assignment so direct imports of that module are safe too.
"""

from __future__ import annotations

import os

os.environ["AGNO_TELEMETRY"] = "false"
