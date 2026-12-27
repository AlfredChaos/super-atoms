#!/usr/bin/env python3
"""SDK HITL path checks: deny executes no tool; replaying continue on a completed run does not re-run the tool."""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agno.agent import Agent  # noqa: E402
from agno.run.agent import RunOutput  # noqa: E402
from agno.run.base import RunStatus  # noqa: E402

from app import db as domain_db  # noqa: E402
from app.runtime import (  # noqa: E402
    DEFAULT_MILO_INSTRUCTIONS,
    TOOL_REGISTRY,
    build_model,
    get_agno_db,
)


def make_agent() -> Agent:
    return Agent(
        id="milo-hitl-paths",
        name="Milo",
        instructions=DEFAULT_MILO_INSTRUCTIONS,
        model=build_model({"adapter": "deepseek", "model": "deepseek-chat", "params": {"temperature": 0}}),
        tools=[TOOL_REGISTRY["deploy_release"]],
        db=get_agno_db(),
        tool_choice="required",
    )


def consume(iterator) -> RunOutput:
    final = None
    for item in iterator:
        if isinstance(item, RunOutput):
            final = item
    assert final is not None
    return final


def main() -> int:
    os.environ["AGNO_TELEMETRY"] = "false"

    # Deny path
    agent = make_agent()
    sid = f"deny_{uuid.uuid4().hex[:8]}"
    rid = str(uuid.uuid4())
    final = consume(
        agent.run(
            "Use the deploy_release tool now with env=staging, note=hello.",
            session_id=sid,
            user_id="owner_deny",
            run_id=rid,
            stream=True,
            stream_events=True,
            yield_run_output=True,
        )
    )
    assert final.status == RunStatus.paused and rid == final.run_id
    loaded = agent.get_run_output(run_id=rid, session_id=sid, user_id="owner_deny")
    req = loaded.requirements[0]
    req.reject("not allowed in spike")
    agent.tool_choice = None
    res = agent.continue_run(run_id=rid, session_id=sid, user_id="owner_deny", requirements=[req])
    assert res.status == RunStatus.completed, res.status
    assert domain_db.count_tool_calls(rid) == 0
    print(f"PASS: deny path -> status={res.status} tool_calls=0 content={str(res.content)[:100]!r}")

    # Replay/duplicate continue on same completed run
    agent2 = make_agent()
    sid2 = f"replay_{uuid.uuid4().hex[:8]}"
    rid2 = str(uuid.uuid4())
    final2 = consume(
        agent2.run(
            "Use the deploy_release tool now with env=staging, note=hello.",
            session_id=sid2,
            user_id="owner_replay",
            run_id=rid2,
            stream=True,
            stream_events=True,
            yield_run_output=True,
        )
    )
    assert final2.status == RunStatus.paused
    loaded2 = agent2.get_run_output(run_id=rid2, session_id=sid2, user_id="owner_replay")
    req2 = loaded2.requirements[0]
    req2.confirm()
    agent2.tool_choice = None
    first = agent2.continue_run(run_id=rid2, session_id=sid2, user_id="owner_replay", requirements=[req2])
    assert first.status == RunStatus.completed and domain_db.count_tool_calls(rid2) == 1
    # Replay the same stored requirement without the domain idempotency guard.
    stored_again = agent2.get_run_output(run_id=rid2, session_id=sid2, user_id="owner_replay")
    req_again = stored_again.requirements[0]
    replay = agent2.continue_run(run_id=rid2, session_id=sid2, user_id="owner_replay", requirements=[req_again])
    assert replay.status == RunStatus.completed
    print(
        f"FINDING: replay continue_run on completed run -> new run_id={replay.run_id} (forked={replay.run_id != rid2}), "
        f"tool_calls(original)={domain_db.count_tool_calls(rid2)}, tool_calls(fork)={domain_db.count_tool_calls(replay.run_id)}"
    )
    assert domain_db.count_tool_calls(rid2) == 1 and domain_db.count_tool_calls(replay.run_id) == 0

    # Pitfall: a DB-loaded run_response and its requirement are separate objects.
    # Passing run_response=<loaded> + requirements=[req] does not sync the run's tool copy,
    # so the resumed tool is treated as rejected. The run_id path does sync it.
    agent3 = make_agent()
    sid3 = f"loaded_{uuid.uuid4().hex[:8]}"
    rid3 = str(uuid.uuid4())
    final3 = consume(
        agent3.run(
            "Use the deploy_release tool now with env=staging, note=hello.",
            session_id=sid3,
            user_id="owner_loaded",
            run_id=rid3,
            stream=True,
            stream_events=True,
            yield_run_output=True,
        )
    )
    assert final3.status == RunStatus.paused
    loaded3 = agent3.get_run_output(run_id=rid3, session_id=sid3, user_id="owner_loaded")
    req3 = loaded3.requirements[0]
    req3.confirm()
    agent3.tool_choice = None
    res3 = agent3.continue_run(run_response=loaded3, requirements=[req3])
    assert res3.status == RunStatus.completed
    assert domain_db.count_tool_calls(rid3) == 0
    printed_tools = [
        {"tool": t.tool_name, "confirmed": t.confirmed, "error": t.tool_call_error} for t in (res3.tools or [])
    ]
    print(
        f"FINDING: continue_run(run_response=<loaded DB run>, requirements=[confirmed req]) -> tool rejected; "
        f"tool_calls=0; tools={printed_tools}; content={str(res3.content)[:80]!r}"
    )
    print("HITL_PATHS_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
