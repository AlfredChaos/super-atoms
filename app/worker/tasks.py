"""Worker task registry.

S0-01 registers one placeholder task (``ping``) to prove startup, queue
consumption, and graceful shutdown. Business tasks (``process_inbox``,
``run_ticket_attempt``, ``build_version``, ...) land in S1/W2.
"""

from __future__ import annotations

import asyncio
import logging

from procrastinate import JobContext

from app.worker.app import get_worker_app

logger = logging.getLogger("super_atoms.worker.tasks")

app = get_worker_app()


@app.task(name="ping", pass_context=True)
async def ping(context: JobContext, message: str = "pong", delay: float = 0.0) -> str:
    if delay > 0:
        await asyncio.sleep(delay)
    job_id = context.job.id
    logger.info(
        "ping task completed",
        extra={"action": "ping_completed", "task": "ping", "job_id": job_id},
    )
    return f"pong:{message}"
