from __future__ import annotations

import logging
import os

from app.tasks import app


class _KeyValueFormatter(logging.Formatter):
    """Append Procrastinate's structured extras so worker logs are inspectable."""

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extras: list[str] = []
        for key in ("action", "task", "job"):
            value = getattr(record, key, None)
            if value is None:
                continue
            if key == "job" and isinstance(value, dict):
                value = f"id={value.get('id')} task={value.get('task_name')}"
            extras.append(f"{key}={value}")
        return base + (" " + " ".join(extras) if extras else "")


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        _KeyValueFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    # Procrastinate logs every poll at DEBUG; keep its INFO actions, silence noisy libs.
    logging.getLogger("procrastinate").setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())


def worker_options() -> dict:
    options: dict = {
        "concurrency": int(os.environ.get("WORKER_CONCURRENCY", "2")),
        "wait": True,
        "install_signal_handlers": True,
        "fetch_job_polling_interval": float(
            os.environ.get("WORKER_POLL_INTERVAL", "1.0")
        ),
    }
    queues_raw = os.environ.get("WORKER_QUEUES", "").strip()
    if queues_raw:
        options["queues"] = [q.strip() for q in queues_raw.split(",") if q.strip()]
    grace_raw = os.environ.get("WORKER_SHUTDOWN_GRACE_SECONDS", "").strip()
    if grace_raw:
        options["shutdown_graceful_timeout"] = float(grace_raw)
    return options


def main() -> None:
    configure_logging()
    app.run_worker(**worker_options())


if __name__ == "__main__":
    main()
