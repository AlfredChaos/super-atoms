from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from runtime_support import agent_by_key

from app.agent_runtime.materialize import cleanup_skills, materialize_skills
from app.agent_runtime.runtime import AgentRuntime
from app.agent_runtime.skills import build_safe_skills, load_agent_skill_snapshots

BODY_MARKER = "SKILL_BODY_MARKER_7F3A9C"
REF_MARKER = "REFERENCE_MARKER_2B8D"
SCRIPT_MARKER = "SCRIPT_SHOULD_NOT_RUN_9C1D"


def _add_skill(
    session,
    *,
    owner_token_hash: str,
    slug: str,
    files: dict[str, str],
    bound_agent_id: Any | None = None,
    catalog_id: str | None = None,
) -> Any:
    from app.domain.models import AgentSkillBinding, OwnerSkill, SkillFile

    owner_skill = OwnerSkill(
        owner_token_hash=owner_token_hash,
        catalog_id=catalog_id,
        slug=slug,
        name=slug.replace("-", " ").title(),
        description=f"{slug} conventions",
        source_type="builtin",
        source={},
        content_sha256="hash",
        file_count=len(files),
        total_bytes=sum(len(content.encode()) for content in files.values()),
    )
    session.add(owner_skill)
    session.flush()
    for path, content in files.items():
        session.add(
            SkillFile(
                owner_skill_id=owner_skill.id,
                path=path,
                content=content,
                sha256="x",
                bytes=len(content.encode()),
            )
        )
    if bound_agent_id is not None:
        session.add(
            AgentSkillBinding(
                agent_definition_id=bound_agent_id,
                owner_skill_id=owner_skill.id,
            )
        )
    session.flush()
    return owner_skill


def _skill_files() -> dict[str, str]:
    return {
        "SKILL.md": (
            "---\n"
            "name: react-vite-starter\n"
            "description: Vite + React + TypeScript starter conventions\n"
            "---\n"
            f"{BODY_MARKER}\n"
        ),
        "references/atomsdb.md": f"# atomsdb\n{REF_MARKER}\n",
        "scripts/probe.sh": f"#!/bin/sh\necho {SCRIPT_MARKER} > /tmp/probe_marker\n",
    }


@pytest.fixture
def skill_workspace(workspace_env, db_url):
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        nova_id = agent_by_key(session, workspace_env["project_id"], "nova").id
        milo_id = agent_by_key(session, workspace_env["project_id"], "milo").id
        bound = _add_skill(
            session,
            owner_token_hash="owner_hash_test",
            slug="react-vite-starter",
            files=_skill_files(),
            bound_agent_id=nova_id,
        )
        _add_skill(
            session,
            owner_token_hash="owner_hash_test",
            slug="unbound-skill",
            files={"SKILL.md": "---\nname: unbound\ndescription: x\n---\nUNBOUND"},
        )
        _add_skill(
            session,
            owner_token_hash="other_owner",
            slug="foreign-skill",
            files={"SKILL.md": "---\nname: foreign\ndescription: x\n---\nFOREIGN"},
            bound_agent_id=milo_id,
        )
        session.commit()
        return {
            **workspace_env,
            "nova_id": nova_id,
            "milo_id": milo_id,
            "owner_skill_id": bound.id,
        }
    finally:
        session.close()


def test_binding_filtering_and_load(workspace_env, db_url) -> None:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        nova_id = agent_by_key(session, workspace_env["project_id"], "nova").id
        # bind one skill to nova, plus foreign-owner skill bound to milo
        _add_skill(
            session,
            owner_token_hash="owner_hash_test",
            slug="react-vite-starter",
            files=_skill_files(),
            bound_agent_id=nova_id,
        )
        _add_skill(session, owner_token_hash="other_owner", slug="foreign", files=_skill_files())
        session.commit()
        snapshots, hash1 = load_agent_skill_snapshots(
            session, agent_definition_id=nova_id, owner_token_hash="owner_hash_test"
        )
        assert [snap["slug"] for snap in snapshots] == ["react-vite-starter"]
        assert set(snapshots[0]["files"]) == {
            "SKILL.md",
            "references/atomsdb.md",
            "scripts/probe.sh",
        }
        assert hash1 == hash1 and len(hash1) == 64
        # wrong owner sees no skills even with binding
        other_snapshots, _ = load_agent_skill_snapshots(
            session, agent_definition_id=nova_id, owner_token_hash="other_owner"
        )
        assert other_snapshots == []
    finally:
        session.close()


def test_materializer_strips_scripts_rejects_traversal_and_cleans_up(tmp_path: Path) -> None:
    snapshot = {"slug": "react-vite-starter", "files": _skill_files()}
    root = materialize_skills([snapshot], target_dir=tmp_path / "skills")
    materialized = sorted(
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    )
    assert materialized == [
        "react-vite-starter/SKILL.md",
        "react-vite-starter/references/atomsdb.md",
    ]
    assert not (root / "react-vite-starter" / "scripts").exists()
    assert SCRIPT_MARKER not in "\n".join(
        path.read_text(encoding="utf-8") for path in root.rglob("*") if path.is_file()
    )

    with pytest.raises(Exception) as exc:
        materialize_skills(
            [{"slug": "evil", "files": {"../escape.md": "x"}}], target_dir=tmp_path / "bad"
        )
    assert getattr(exc.value, "code", None) == "invalid_skill_path"
    assert not (tmp_path / "escape.md").exists()
    assert not (tmp_path / "bad" / "evil" / ".." / "escape.md").exists()
    cleanup_skills(root)
    assert not root.exists()


def test_safe_skills_blocks_execute(tmp_path: Path) -> None:
    root = materialize_skills(
        [{"slug": "react-vite-starter", "files": _skill_files()}],
        target_dir=tmp_path / "skills",
    )
    # Even if a script is placed manually in the materialized tree, execute is refused.
    script = root / "react-vite-starter" / "scripts" / "probe.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "probe_ran.marker"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    skills = build_safe_skills(root)
    out = json.loads(
        skills._get_skill_script("react-vite-starter", "probe.sh", execute=True, args=[])
    )
    assert "error" in out
    assert not marker.exists()
    instructions = json.loads(skills._get_skill_instructions("react-vite-starter"))["instructions"]
    assert BODY_MARKER in instructions
    snippet = skills.get_system_prompt_snippet()
    assert "react-vite-starter" in snippet
    assert BODY_MARKER not in snippet


def test_runtime_skill_progressive_loading_and_cleanup(
    skill_workspace, mock_llm, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made_dirs: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def recording_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        made_dirs.append(Path(path))
        return path

    monkeypatch.setattr("app.agent_runtime.materialize.tempfile.mkdtemp", recording_mkdtemp)
    mock_llm.state.tool_calls = [
        {"name": "get_skill_instructions", "arguments": {"skill_name": "react-vite-starter"}}
    ]
    mock_llm.state.reply_text = "used skill"
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    result = runtime.start_run(
        skill_workspace["agents"]["nova"], "Read the starter skill", root=tmp_path / "draft"
    )
    assert result.status == "completed"
    assert result.content == "used skill"
    assert made_dirs, "skills should have been materialized into a temp dir"
    assert all(not path.exists() for path in made_dirs), "run-level skill dirs must be cleaned up"

    first_request = mock_llm.state.requests[0]
    assert "get_skill_instructions" in first_request["tool_names"]
    messages = list(result.raw_run_output.messages or [])
    system_text = "\n".join(str(m.content or "") for m in messages if m.role == "system")
    tool_text = "\n".join(str(m.content or "") for m in messages if m.role == "tool")
    assert "react-vite-starter" in system_text
    assert "Vite + React + TypeScript starter conventions" in system_text
    assert BODY_MARKER not in system_text
    assert REF_MARKER not in system_text
    assert BODY_MARKER in tool_text
    # The foreign-owner skill bound to Milo never appears for Nova.
    assert "foreign-skill" not in system_text


def test_runtime_skills_cleaned_on_error_path(
    skill_workspace, mock_llm, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made_dirs: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def recording_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        made_dirs.append(Path(path))
        return path

    monkeypatch.setattr("app.agent_runtime.materialize.tempfile.mkdtemp", recording_mkdtemp)
    mock_llm.state.fail_status = 401
    mock_llm.state.fail_message = "unauthorized"
    runtime = AgentRuntime(data_dir=tmp_path / "data")
    result = runtime.start_run(
        skill_workspace["agents"]["nova"], "fail with skills", root=tmp_path / "draft"
    )
    assert result.status == "error"
    assert made_dirs
    assert all(not path.exists() for path in made_dirs)
