from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from runtime_support import TEST_SECRET, agent_by_key, make_owner_and_project

from app.agent_runtime.events import DomainEvent
from app.agent_runtime.prompts import MiloDecision
from app.agent_runtime.recording import read_records_from_session
from app.agent_runtime.runtime import AgentRuntime


@pytest.fixture
def project_env(runtime_env, db_url):
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        owner, project = make_owner_and_project(session, owner_token_hash="owner_hash_test")
        session.commit()
        agents = {
            key: str(agent_by_key(session, project.id, key).id)
            for key in ("milo", "nova", "pip", "scout")
        }
        return {"owner": owner, "project_id": project.id, "agents": agents}
    finally:
        session.close()


def test_agno_schema_initialized_and_postgresdb_uses_agno_schema(runtime_env) -> None:
    from sqlalchemy import text

    from app.agent_runtime.agno_db import AGNO_SCHEMA, get_agno_db
    from app.core.db import get_session_factory

    db = get_agno_db()
    assert getattr(db, "db_schema", None) == AGNO_SCHEMA == "agno"
    engine = get_session_factory().kw["bind"]
    with engine.connect() as conn:
        schema = conn.execute(
            text("SELECT schema_name FROM information_schema.schemata WHERE schema_name = 'agno'")
        ).scalar_one_or_none()
    assert schema == "agno"


def test_cloned_four_agents_and_cache_key_changes(project_env, db_url, tmp_path: Path) -> None:
    from app.agent_runtime.factory import AgentFactory, cache_key
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        ids = []
        for key in ("milo", "nova", "pip", "scout"):
            agent = agent_by_key(session, project_env["project_id"], key)
            ids.append(str(agent.id))
        assert len(set(ids)) == 4

        factory = AgentFactory()
        milo = agent_by_key(session, project_env["project_id"], "milo")
        built1 = factory.build(milo, session=session, owner_token_hash="owner_hash_test")
        built2 = factory.build(milo, session=session, owner_token_hash="owner_hash_test")
        assert built1.cache_key == built2.cache_key
        assert built2.cache_hit is True
        assert factory.cache_size == 1

        base_key = cache_key(milo, owner_token_hash="owner_hash_test")
        milo.revision = milo.revision + 1
        bumped_key = cache_key(milo, owner_token_hash="owner_hash_test")
        assert bumped_key != base_key
        milo.revision -= 1
        # Provider/model config change alters the key
        milo.model_config = {"provider_config_id": None, "model": "another-model", "params": {}}
        assert cache_key(milo, owner_token_hash="owner_hash_test") != base_key
        # Skills hash change alters the key
        assert (
            cache_key(milo, owner_token_hash="owner_hash_test", skills_hash="abc")
            != cache_key(milo, owner_token_hash="owner_hash_test", skills_hash="def")
        )
        # Owner/project isolation changes the key
        assert (
            cache_key(milo, owner_token_hash="other_owner")
            != cache_key(milo, owner_token_hash="owner_hash_test")
        )

        invalidated = factory.invalidate_agent(milo.id)
        assert invalidated == 1
        factory.clear_cache()
        assert factory.cache_size == 0
    finally:
        session.close()


def test_all_four_cloned_agents_build_with_template_whitelists(
    project_env, runtime_env, db_url
) -> None:
    from app.agent_runtime.factory import AgentFactory
    from app.core.db import get_session_factory

    runtime_env.state.reply_text = "ok"
    session = get_session_factory()()
    try:
        factory = AgentFactory()
        built_by_key = {}
        for key in ("milo", "nova", "pip", "scout"):
            agent = agent_by_key(session, project_env["project_id"], key)
            built = factory.build(agent, session=session, owner_token_hash="owner_hash_test")
            built_by_key[key] = built
            assert built.agent.name in {"Milo", "Nova", "Pip", "Scout"}
        # Template whitelists were not modified by the factory.
        assert list(agent_by_key(session, project_env["project_id"], "milo").tools_whitelist) == []
        assert set(agent_by_key(session, project_env["project_id"], "nova").tools_whitelist) == {
            "file.list",
            "file.read",
            "file.write",
            "file.delete",
            "asset.use",
        }
        pip_tools = agent_by_key(session, project_env["project_id"], "pip").tools_whitelist
        assert "file.write" not in pip_tools
        assert set(pip_tools) >= {"file.list", "file.read"}
        scout_tools = agent_by_key(session, project_env["project_id"], "scout").tools_whitelist
        assert "file.write" not in scout_tools and "file.delete" not in scout_tools
    finally:
        session.close()


def test_start_run_completes_events_and_llm_calls_tracked_by_run_id(
    project_env, runtime_env, tmp_path: Path
) -> None:
    from app.core.db import get_session_factory

    runtime_env.state.reply_text = "hello from mock"
    runtime = AgentRuntime(data_dir=tmp_path)
    events: list[DomainEvent] = []
    result = runtime.start_run(
        project_env["agents"]["nova"],
        "Say hello",
        event_callback=events.append,
        root=tmp_path / "draft",
    )
    assert result.status == "completed"
    assert result.content == "hello from mock"
    assert result.agent_key == "nova"
    assert result.run_id
    assert result.session_id
    assert (tmp_path / "draft").is_dir()
    types = [event.type for event in events]
    assert "bot.status" in types and "run.step" in types
    assert any(event.type == "bot.status" and event.data["status"] == "done" for event in events)
    assert all("agent_key" in event.data for event in events)

    session = get_session_factory()()
    try:
        tools, llms = read_records_from_session(session, result.run_id)
        assert len(tools) == 0
        assert len(llms) >= 1
        assert all(row.run_id == result.run_id for row in llms)
        assert llms[0].tokens_in > 0
        assert all(TEST_SECRET not in json.dumps({"provider": row.provider}) for row in llms)
    finally:
        session.close()

    # second run hits the Agent cache (no skills/MCP bound)
    second = runtime.start_run(project_env["agents"]["nova"], "again", root=tmp_path / "draft")
    assert second.status == "completed"
    assert second.cache_hit is True


def test_structured_output_valid_and_invalid(project_env, runtime_env, tmp_path: Path) -> None:
    runtime = AgentRuntime(data_dir=tmp_path)
    runtime_env.state.reply_text = json.dumps(
        {
            "outcome": "accept",
            "reason": "clear feature request",
            "matched_rule": None,
            "confidence": 0.9,
            "needs_approval": False,
        }
    )
    valid = runtime.start_run(
        project_env["agents"]["milo"],
        "build a todo app",
        output_schema=MiloDecision,
        root=tmp_path / "draft",
    )
    assert valid.status == "completed"
    assert isinstance(valid.structured_output, MiloDecision)
    assert valid.structured_output.outcome == "accept"
    assert valid.content is None

    # invalid JSON: Agno would silently return a string; runtime must fail explicitly
    runtime_env.state.reply_text = "this is not json at all"
    runtime.clear_cache()
    invalid = runtime.start_run(
        project_env["agents"]["milo"],
        "build a todo app",
        output_schema=MiloDecision,
        root=tmp_path / "draft",
    )
    assert invalid.status == "error"
    assert invalid.structured_output is None
    assert invalid.content == "this is not json at all"
    assert invalid.error is not None
    assert invalid.error["code"] == "structured_output_invalid"

    # wrong schema values
    runtime_env.state.reply_text = json.dumps({"outcome": "maybe", "reason": ""})
    runtime.clear_cache()
    wrong = runtime.start_run(
        project_env["agents"]["milo"],
        "build a todo app",
        output_schema=MiloDecision,
        root=tmp_path / "draft",
    )
    assert wrong.status == "error"
    assert wrong.error["code"] == "structured_output_invalid"


def test_runtime_rejects_missing_capability_without_fallback(
    project_env, runtime_env, tmp_path: Path
) -> None:
    from app.agent_runtime.errors import ProviderResolutionError
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        from runtime_support import agent_by_key

        from app.domain.models import ProviderConfig

        provider = ProviderConfig(
            id=uuid.uuid4(),
            kind="llm",
            scope="owner",
            owner_token_hash="owner_hash_test",
            adapter="openai_like",
            label="No structured output",
            base_url=runtime_env.base_url,
            api_key_ref="SYSTEM_LLM_API_KEY",
            default_model="mock-model",
            params={},
            capabilities={
                "tool_calling": True,
                "structured_output": False,
                "streaming": True,
                "vision": False,
            },
            enabled=True,
            is_default=False,
            read_only=False,
        )
        session.add(provider)
        milo = agent_by_key(session, project_env["project_id"], "milo")
        milo.model_config = {"provider_config_id": str(provider.id), "model": None, "params": {}}
        session.commit()
    finally:
        session.close()

    runtime = AgentRuntime(data_dir=tmp_path)
    with pytest.raises(ProviderResolutionError) as exc:
        runtime.start_run(
            project_env["agents"]["milo"],
            "decide",
            output_schema=MiloDecision,
            root=tmp_path / "draft",
        )
    assert exc.value.code == "provider_capability_missing"
    assert exc.value.details["missing"] == ["structured_output"]


def test_provider_error_is_structured_and_redacted(
    project_env, runtime_env, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime_env.state.fail_status = 401
    runtime_env.state.fail_message = f"invalid api key {TEST_SECRET} (Bearer {TEST_SECRET})"
    runtime = AgentRuntime(data_dir=tmp_path)
    result = runtime.start_run(
        project_env["agents"]["nova"],
        "hello",
        root=tmp_path / "draft",
    )
    captured = capsys.readouterr()
    assert result.status == "error"
    assert result.error is not None
    assert result.content is None
    assert TEST_SECRET not in json.dumps(result.to_dict())
    assert TEST_SECRET not in captured.out + captured.err
    assert "***" in result.error["message"] or result.error["code"] == "provider_auth_failed"
