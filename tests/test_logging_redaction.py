from __future__ import annotations

import io
import json
import logging

import pytest

from app.core.logging import JsonFormatter, SecretRedactionFilter, configure_logging, scrub_secrets


@pytest.mark.parametrize(
    ("text", "leaks"),
    [
        ("Authorization: Bearer abc.def.ghi", ["abc.def.ghi"]),
        ("authorization=Bearer tok-123456", ["tok-123456"]),
        ("Bearer sk-abcdef1234567890", ["sk-abcdef1234567890"]),
        ('{"api_key": "sk-live-123456789"}', ["sk-live-123456789"]),
        ("SYSTEM_LLM_API_KEY=supersecretvalue", ["supersecretvalue"]),
        ("DEEPSEEK_OFFICE_KEY: deepsecret123", ["deepsecret123"]),
        ("x-api-key: mykey123456", ["mykey123456"]),
        ("password=hunter2secret", ["hunter2secret"]),
        ("postgresql://USER:supersecret@db.internal:5432/app", ["supersecret"]),
        ("postgresql+psycopg://USER:anothersecret@db.internal:5432/app", ["anothersecret"]),
    ],
)
def test_scrub_secrets_redacts_patterns(text: str, leaks: list[str]) -> None:
    scrubbed = scrub_secrets(text)
    for leak in leaks:
        assert leak not in scrubbed, (text, scrubbed)
    assert "***" in scrubbed, (text, scrubbed)


def test_scrub_secrets_redacts_secret_env_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", "plain-env-secret-1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "plain-deepseek-secret-2")
    monkeypatch.setenv("COMPOSIO_API_KEY", "plain-composio-secret-3")
    monkeypatch.setenv("TIKHUB_API_KEY", "plain-tikhub-secret-4")

    scrubbed = scrub_secrets(
        "failed plain-env-secret-1 plain-deepseek-secret-2 plain-composio-secret-3 "
        "plain-tikhub-secret-4"
    )
    for leak in (
        "plain-env-secret-1",
        "plain-deepseek-secret-2",
        "plain-composio-secret-3",
        "plain-tikhub-secret-4",
    ):
        assert leak not in scrubbed


def test_secret_redaction_filter_redacts_message_args_and_exception() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())

    logger = logging.getLogger("super_atoms.test.redaction")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)

    logger.info("auth header %s", "Authorization: Bearer secret-token-987654")
    try:
        raise RuntimeError("upstream said Bearer another-secret-123456")
    except RuntimeError:
        logger.exception("provider failed with DEEPSEEK_API_KEY=topsecretvalue123")

    output = stream.getvalue()
    assert "secret-token-987654" not in output
    assert "another-secret-123456" not in output
    assert "topsecretvalue123" not in output

    lines = [json.loads(line) for line in output.strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["message"].endswith("***")
    assert "exc" in lines[1]


def test_secret_redaction_filter_preserves_message_formatting_args() -> None:
    record = logging.LogRecord(
        "super_atoms.test",
        logging.INFO,
        __file__,
        1,
        "user %s token=%s",
        ("alice", "Authorization: Bearer secret-token-987654"),
        None,
    )
    assert SecretRedactionFilter().filter(record) is True
    assert isinstance(record.args, tuple)
    assert len(record.args) == 2
    message = record.getMessage()
    assert message.startswith("user alice token=")
    assert "secret-token-987654" not in message
    assert "***" in message

    dict_record = logging.LogRecord(
        "super_atoms.test",
        logging.INFO,
        __file__,
        1,
        "%(user)s %(auth)s",
        ({"user": "bob", "auth": "Authorization: Bearer secret-dict-123456"},),
        None,
    )
    assert SecretRedactionFilter().filter(dict_record) is True
    assert isinstance(dict_record.args, dict)
    dict_message = dict_record.getMessage()
    assert "bob" in dict_message
    assert "secret-dict-123456" not in dict_message
    assert "***" in dict_message


def test_secret_redaction_filter_is_compatible_with_uvicorn_access_formatter() -> None:
    from uvicorn.logging import AccessFormatter

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1:4567",
            "GET",
            "/api/projects/p1?api_key=sk-live-access-secret",
            "1.1",
            200,
        ),
        None,
    )
    assert SecretRedactionFilter().filter(record) is True
    assert isinstance(record.args, tuple)
    assert len(record.args) == 5
    assert "sk-live-access-secret" not in record.args[2]
    formatter = AccessFormatter(
        '%(client_addr)s - "%(request_line)s" %(status_code)s',
        use_colors=False,
    )
    line = formatter.format(record)
    assert "127.0.0.1:4567" in line
    assert "GET" in line
    assert "200" in line
    assert "sk-live-access-secret" not in line
    assert "***" in line


def test_json_formatter_includes_request_id_and_structured_fields() -> None:
    from app.core.context import reset_request_id, set_request_id

    token = set_request_id("req_test_123")
    try:
        record = logging.LogRecord(
            "super_atoms.test",
            logging.INFO,
            __file__,
            1,
            "hello",
            (),
            None,
        )
        record.action = "unit_test"
        record.job_id = 7
        payload = json.loads(JsonFormatter().format(record))
    finally:
        reset_request_id(token)
    assert payload["message"] == "hello"
    assert payload["request_id"] == "req_test_123"
    assert payload["action"] == "unit_test"
    assert payload["job_id"] == 7
    assert payload["level"] == "INFO"
    assert payload["logger"] == "super_atoms.test"


def test_configure_logging_installs_json_handler_with_redaction() -> None:
    root = logging.getLogger()
    old_handlers = list(root.handlers)
    old_level = root.level
    try:
        configure_logging("INFO")
        ours = [h for h in root.handlers if getattr(h, "_super_atoms_handler", False)]
        assert len(ours) == 1
        assert isinstance(ours[0].formatter, JsonFormatter)
        assert any(isinstance(f, SecretRedactionFilter) for f in ours[0].filters)
    finally:
        for handler in list(root.handlers):
            if getattr(handler, "_super_atoms_handler", False):
                root.removeHandler(handler)
        for handler in old_handlers:
            if handler not in root.handlers:
                root.addHandler(handler)
        root.setLevel(old_level)
