from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

SUPPORT_DIR = Path(__file__).resolve().parent
for path in (str(SUPPORT_DIR.parent.parent), str(SUPPORT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from runtime_support import MockLLMServer  # noqa: E402

TEST_SECRET = "sk-test-agent-runtime-secret-1234567890"


@pytest.fixture
def mock_llm() -> Iterator[MockLLMServer]:
    with MockLLMServer() as server:
        yield server


@pytest.fixture
def runtime_env(
    migrated_db: str,
    mock_llm: MockLLMServer,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[MockLLMServer]:
    """DB at head + dummy secret in env + system provider pointing at mock LLM."""
    monkeypatch.setenv("SYSTEM_LLM_API_KEY", TEST_SECRET)
    monkeypatch.setenv("SYSTEM_LLM_API_KEY_REF", "SYSTEM_LLM_API_KEY")
    from app.core.config import reset_settings_cache
    from app.core.db import get_session_factory

    reset_settings_cache()
    from app.agent_runtime.agno_db import reset_agno_db

    reset_agno_db()
    session = get_session_factory()()
    try:
        from runtime_support import configure_system_provider

        from app.domain.workspace import ensure_owner

        ensure_owner(session, "owner_hash_test")
        ensure_owner(session, "other_owner")
        configure_system_provider(session, base_url=mock_llm.base_url)
        session.commit()
    finally:
        session.close()
    yield mock_llm
    reset_agno_db()
    reset_settings_cache()


@pytest.fixture
def workspace_env(runtime_env: MockLLMServer, db_url: str) -> dict[str, object]:
    """Runtime env + owner + project with four cloned agents."""
    from runtime_support import agent_by_key, make_owner_and_project

    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        _owner, project = make_owner_and_project(session, owner_token_hash="owner_hash_test")
        session.commit()
        agents = {
            key: str(agent_by_key(session, project.id, key).id)
            for key in ("milo", "nova", "pip", "scout")
        }
        return {
            "owner_token_hash": "owner_hash_test",
            "project_id": project.id,
            "agents": agents,
            "mock_llm": runtime_env,
        }
    finally:
        session.close()
