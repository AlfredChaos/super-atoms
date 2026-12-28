"""Worker entry for async Eval 2.0 runs (``run_eval`` task)."""

from __future__ import annotations

import logging
from typing import Any

from app.eval.service import execute_eval_run

logger = logging.getLogger("super_atoms.worker.eval")


def run_eval(run_id: str) -> dict[str, Any]:
    """Execute one queued/running EvalRun; returns the final run dict."""
    outcome = execute_eval_run(run_id)
    logger.info(
        "run_eval completed",
        extra={
            "action": "run_eval_completed",
            "task": "run_eval",
            "run_id": run_id,
            "suite": outcome.get("suite"),
            "status": outcome.get("status"),
        },
    )
    return outcome
