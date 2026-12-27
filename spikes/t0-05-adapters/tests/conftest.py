from __future__ import annotations

import sys
from pathlib import Path

import pytest

SPIKE_DIR = Path(__file__).resolve().parent.parent
if str(SPIKE_DIR) not in sys.path:
    sys.path.insert(0, str(SPIKE_DIR))

from t0_05.connectors import AuditRecorder  # noqa: E402
from t0_05.harness import start_mock_mcp_server  # noqa: E402
from t0_05.mock_llm import MockLLMServer  # noqa: E402


@pytest.fixture(scope="session")
def mock_mcp_server():
    server = start_mock_mcp_server("mock-session-token")
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def mock_llm():
    server = MockLLMServer().start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def audit_recorder():
    return AuditRecorder()
