"""Worker entry point: ``python -m app.worker``.

Env: WORKER_CONCURRENCY, WORKER_QUEUES (comma separated; empty = all queues),
WORKER_SHUTDOWN_GRACE_SECONDS, WORKER_POLL_INTERVAL, LOG_LEVEL, DATABASE_URL.
SIGTERM/SIGINT trigger graceful shutdown: in-flight jobs finish before exit 0.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging

logger = logging.getLogger("super_atoms.worker")


def build_worker_options(settings: Settings) -> dict[str, Any]:
    options: dict[str, Any] = {
        "concurrency": settings.worker_concurrency,
        "wait": True,
        "install_signal_handlers": True,
        "fetch_job_polling_interval": settings.worker_poll_interval,
    }
    queues = settings.worker_queue_list
    if queues:
        options["queues"] = queues
    if settings.worker_shutdown_grace_seconds is not None:
        options["shutdown_graceful_timeout"] = settings.worker_shutdown_grace_seconds
    return options


def main() -> int:
    configure_logging()
    settings = get_settings()
    options = build_worker_options(settings)
    # Import after logging/config are ready; tasks build the Procrastinate app singleton.
    from app.worker import tasks

    logger.info(
        "starting procrastinate worker",
        extra={
            "action": "worker_start",
            "queues": options.get("queues", "all"),
            "concurrency": options["concurrency"],
        },
    )
    tasks.app.run_worker(**options)
    logger.info("procrastinate worker stopped", extra={"action": "worker_stop"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
