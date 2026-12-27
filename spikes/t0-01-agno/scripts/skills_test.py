#!/usr/bin/env python3
"""Skills test: metadata-only system prompt, body on demand, no remote script execution, cleanup."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agno.agent import Agent  # noqa: E402
from agno.skills import LocalSkills, Skills  # noqa: E402

from app.config import settings  # noqa: E402
from app.runtime import build_model, get_agno_db  # noqa: E402
from app.skills import (  # noqa: E402
    SafeSkills,
    build_safe_skills,
    cleanup_skills,
    load_snapshot_from_dir,
    materialize_skills,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "skills" / "react-vite-starter"
BODY_MARKER = "SKILL_BODY_MARKER_7F3A9C"
REF_MARKER = "REFERENCE_MARKER_2B8D"


def main() -> int:
    os.environ["AGNO_TELEMETRY"] = "false"
    snapshot = load_snapshot_from_dir(FIXTURE)
    print(f"fixture files={sorted(snapshot['files'])}")

    # 1. Default Agno Skills exposes execute=True and runs scripts locally (risk proof, harmless probe).
    risk_dir = Path(tempfile.mkdtemp(prefix="sa_skills_risk_"))
    risk_marker = risk_dir / "probe_ran.marker"
    try:
        shutil.copytree(FIXTURE, risk_dir / "react-vite-starter")
        risky = Skills([LocalSkills(str(risk_dir), validate=True)])
        out = json.loads(
            risky._get_skill_script(
                "react-vite-starter", "probe.sh", execute=True, args=[str(risk_marker)], timeout=10
            )
        )
        assert risk_marker.exists(), out
        print(
            "FINDING: default agno Skills._get_skill_script(execute=True) DID execute scripts/probe.sh "
            f"(returncode={out.get('returncode')}, marker_exists={risk_marker.exists()})"
        )
    finally:
        shutil.rmtree(risk_dir, ignore_errors=True)

    # 2. SafeSkills rejects execute=True even when a script is present.
    safe_dir = Path(tempfile.mkdtemp(prefix="sa_skills_safe_risk_"))
    safe_marker = safe_dir / "probe_ran.marker"
    try:
        shutil.copytree(FIXTURE, safe_dir / "react-vite-starter")
        safe = SafeSkills([LocalSkills(str(safe_dir), validate=True)])
        out = json.loads(
            safe._get_skill_script(
                "react-vite-starter", "probe.sh", execute=True, args=[str(safe_marker)], timeout=10
            )
        )
        assert "error" in out and not safe_marker.exists(), (out, safe_marker.exists())
        print(f"PASS: SafeSkills blocked execute=True; marker_exists={safe_marker.exists()}; error={out['error']}")
    finally:
        shutil.rmtree(safe_dir, ignore_errors=True)

    # 3. Run-level materialization strips scripts/ and system prompt holds metadata only.
    root = materialize_skills([snapshot])
    try:
        files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
        assert files == ["react-vite-starter/SKILL.md", "react-vite-starter/references/atomsdb.md"], files
        assert not (root / "react-vite-starter" / "scripts").exists()
        print(f"PASS: materialized files={files} (scripts/ stripped)")

        skills = build_safe_skills(root)
        assert skills.get_skill_names() == ["react-vite-starter"]
        snippet = skills.get_system_prompt_snippet()
        assert "<name>react-vite-starter</name>" in snippet
        assert "Vite + React + TypeScript starter conventions" in snippet
        assert BODY_MARKER not in snippet and REF_MARKER not in snippet
        print("PASS: system prompt snippet contains skill name+description only (no body/reference markers)")

        # 4. Direct tool call loads body on demand; script absent even if execute requested.
        instructions = json.loads(
            skills._get_skill_instructions("react-vite-starter")
        )["instructions"]
        assert BODY_MARKER in instructions
        print(f"PASS: get_skill_instructions returned body ({len(instructions)} chars, marker present)")

        script_call = json.loads(
            skills._get_skill_script("react-vite-starter", "probe.sh", execute=True, args=["/tmp/should_not_exist"])
        )
        assert "error" in script_call, script_call
        print(f"PASS: get_skill_script(execute=True) blocked on materialized skill: {script_call['error'][:80]}")

        # 5. Real agent run with DeepSeek: metadata in system prompt; body only in tool message.
        agent = Agent(
            id="nova-skills-test",
            name="Nova",
            instructions="You are Nova. Use skills when relevant.",
            model=build_model({"adapter": "deepseek", "model": settings.deepseek_model, "params": {"temperature": 0}}),
            skills=skills,
            db=get_agno_db(),
        )
        session_id = f"skills_{uuid.uuid4().hex[:8]}"
        result = agent.run(
            "Call get_skill_instructions for react-vite-starter, then reply with the exact SKILL_BODY_MARKER value.",
            session_id=session_id,
            user_id="spike_owner",
        )
        loaded = agent.get_run_output(run_id=result.run_id, session_id=session_id, user_id="spike_owner")
        messages = loaded.messages or result.messages or []
        system_msgs = [m for m in messages if m.role == "system"]
        tool_msgs = [m for m in messages if m.role == "tool"]
        assert system_msgs, [m.role for m in messages]
        system_text = "\n".join(str(m.content) for m in system_msgs)
        assert "react-vite-starter" in system_text and "Vite + React" in system_text
        assert BODY_MARKER not in system_text and REF_MARKER not in system_text
        assert tool_msgs, [m.role for m in messages]
        tool_text = "\n".join(str(m.content) for m in tool_msgs)
        assert BODY_MARKER in tool_text, tool_text[:500]
        print(
            f"PASS: agent run session={session_id} tool_called=True; system_prompt_has_metadata=True "
            f"system_prompt_has_body=False; tool_message_has_body=True; reply={str(result.content)[:80]!r}"
        )
    finally:
        cleanup_skills(root)
        assert not root.exists(), root
        print(f"PASS: run-level temp dir cleaned up ({root} exists={root.exists()})")

    print("SKILLS_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
