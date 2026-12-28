"""Structured JSON logging with a global secret-redaction filter.

T0-05 freeze: provider errors from Agno can echo API keys into logs, so every
log line passes through ``SecretRedactionFilter`` (and the JSON formatter
scrubs the serialized output as a second line of defence).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from app.core.context import get_request_id

REDACTED = "***"

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
    }
)

# Env var names whose values are treated as secrets wherever they appear.
_SECRET_ENV_SUFFIX_RE = re.compile(
    r"(?i)(?:_API_KEY|_SECRET|_SECRET_KEY|_TOKEN|_PASSWORD|_PASSWD|_KEY)$"
)
_SECRET_ENV_EXACT_NAMES = frozenset({"AUTHORIZATION", "DATABASE_URL"})
_NON_SECRET_VALUES = frozenset({"true", "false", "none", "null"})

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)(\bauthorization\b[\"']?\s*[:=]\s*[\"']?)(?:bearer\s+)?[^\s\"',;}\]]+"
        ),
        r"\1" + REDACTED,
    ),
    (
        re.compile(r"(?i)(\bx-api-key\b[\"']?\s*[:=]\s*[\"']?)[^\s\"',;}\]]+"),
        r"\1" + REDACTED,
    ),
    (
        re.compile(r"(?i)(\bapi[_-]?key\b[\"']?\s*[:=]\s*[\"']?)[^\s\"',;}\]]+"),
        r"\1" + REDACTED,
    ),
    (
        re.compile(
            r"(?i)(\b(?:SYSTEM_LLM_API_KEY|DEEPSEEK_[A-Z0-9_]*|COMPOSIO_API_KEY|"
            r"OPENAI_API_KEY|ANTHROPIC_API_KEY|GEMINI_API_KEY|TIKHUB_API_KEY)\b"
            r"[\"']?\s*[:=]\s*[\"']?)[^\s\"',;}\]]+"
        ),
        r"\1" + REDACTED,
    ),
    (
        re.compile(
            r"(?i)(\b(?:secret[_-]?key|access[_-]?token|refresh[_-]?token|"
            r"auth[_-]?token|password)\b[\"']?\s*[:=]\s*[\"']?)[^\s\"',;}\]]+"
        ),
        r"\1" + REDACTED,
    ),
     (
         re.compile(
             r"(?i)\b((?:postgres|postgresql)(?:\+psycopg)?://[^:\s/@]+:)([^@\s/]+)(@)"
         ),
         r"\1" + REDACTED + r"\3",
     ),
     (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), f"Bearer {REDACTED}"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{4,}"), REDACTED),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{12,}\b"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), REDACTED),
)

_EXC_FORMATTER = logging.Formatter()


def _env_secret_values(environ: dict[str, str] | None = None) -> list[str]:
    source = os.environ if environ is None else environ
    values: set[str] = set()
    for name, value in source.items():
        if not value or value.lower() in _NON_SECRET_VALUES:
            continue
        if (
            name.upper() in _SECRET_ENV_EXACT_NAMES
            or _SECRET_ENV_SUFFIX_RE.search(name)
        ) and len(value) >= 6:
            values.add(value)
    return sorted(values, key=len, reverse=True)


def scrub_secrets(text: str, secrets: Iterable[str] | None = None) -> str:
    """Replace credentials in ``text`` with ``***``.

    ``secrets`` lets callers pass known plaintext secrets explicitly; when
    omitted, values are collected from secret-shaped environment variables.
    """
    if not isinstance(text, str) or not text:
        return text
    out = text
    if secrets is None:
        values = _env_secret_values()
        min_length = 6
    else:
        values = sorted({s for s in secrets if isinstance(s, str) and s}, key=len, reverse=True)
        min_length = 1
    for secret in values:
        if len(secret) >= min_length:
            out = out.replace(secret, REDACTED)
    for pattern, replacement in _PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, dict):
        return {key: _scrub_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item) for item in value)
    return value


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        try:
            return _json_safe(value.model_dump())
        except Exception:
            pass
    return str(value)


class SecretRedactionFilter(logging.Filter):
    """Scrub credentials from log records before any handler formats them."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_secrets(record.msg)
        elif record.msg is not None:
            record.msg = scrub_secrets(str(record.msg))
        if record.args is not None:
            if isinstance(record.args, dict):
                record.args = {
                    key: _scrub_value(value) for key, value in record.args.items()
                }
            elif isinstance(record.args, (tuple, list)):
                record.args = tuple(_scrub_value(value) for value in record.args)
            else:
                record.args = _scrub_value(record.args)

        if record.exc_info:
            if not record.exc_text:
                record.exc_text = scrub_secrets(_EXC_FORMATTER.formatException(record.exc_info))
            record.exc_info = None
        if record.exc_text:
            record.exc_text = scrub_secrets(record.exc_text)
        if record.stack_info:
            record.stack_info = scrub_secrets(record.stack_info)

        for key, value in list(record.__dict__.items()):
            if key in _STANDARD_RECORD_ATTRS:
                continue
            if isinstance(value, str):
                record.__dict__[key] = scrub_secrets(value)
            elif isinstance(value, (dict, list, tuple)):
                record.__dict__[key] = _scrub_value(value)
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line; final serialized line is scrubbed again."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None) or get_request_id()
        if request_id:
            payload["request_id"] = request_id
        if record.exc_text:
            payload["exc"] = record.exc_text
        elif record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or key.startswith("_") or key in {"message", "exc"}:
                continue
            payload[key] = _json_safe(value)
        line = json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":"))
        return scrub_secrets(line)


def _install_redaction_on_handlers(redaction_filter: SecretRedactionFilter) -> None:
    loggers: list[logging.Logger] = [logging.getLogger()]
    manager = logging.Logger.manager
    for candidate in list(manager.loggerDict.values()):
        if isinstance(candidate, logging.Logger):
            loggers.append(candidate)
    for logger in loggers:
        if not any(isinstance(existing, SecretRedactionFilter) for existing in logger.filters):
            logger.addFilter(redaction_filter)
        for handler in list(logger.handlers):
            if not any(isinstance(existing, SecretRedactionFilter) for existing in handler.filters):
                handler.addFilter(redaction_filter)


def configure_logging(level: str | int | None = None) -> None:
    """Install the structured JSON handler and redaction filter globally."""
    resolved = level if level is not None else os.environ.get("LOG_LEVEL", "INFO")
    if isinstance(resolved, str):
        numeric_level = getattr(logging, resolved.upper(), logging.INFO)
    else:
        numeric_level = resolved

    redaction_filter = SecretRedactionFilter()
    root = logging.getLogger()
    root.setLevel(numeric_level)

    for handler in list(root.handlers):
        if getattr(handler, "_super_atoms_handler", False):
            root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(redaction_filter)
    handler._super_atoms_handler = True  # type: ignore[attr-defined]
    root.addHandler(handler)

    _install_redaction_on_handlers(redaction_filter)
