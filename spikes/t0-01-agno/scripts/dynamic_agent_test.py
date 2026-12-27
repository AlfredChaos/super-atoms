#!/usr/bin/env python3
"""Dynamic Agent instantiation from agent_definitions shape + cache-key checks."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.runtime import AgentFactory, cache_key, get_agno_db  # noqa: E402


def main() -> int:
    os.environ["AGNO_TELEMETRY"] = "false"
    factory = AgentFactory(db=get_agno_db())

    defn = {
        "id": "proj-a/nova",
        "name": "Nova",
        "revision": 1,
        "instructions": "You are Nova rev1.",
        "model_config": {
            "adapter": "deepseek",
            "model": "deepseek-chat",
            "params": {"temperature": 0},
        },
        "tools_whitelist": ["deploy_release"],
    }

    a1, hit1 = factory.get(defn)
    assert hit1 is False
    assert a1.id == "proj-a/nova" and a1.name == "Nova" and a1.instructions == "You are Nova rev1."
    assert a1.model.id == "deepseek-chat"
    assert len(a1.tools or []) == 1
    k1 = cache_key(defn)
    print(f"PASS: rev1 miss -> agent id={a1.id} model={a1.model.id} tools={len(a1.tools or [])} key={k1[:16]}")

    a1b, hit2 = factory.get(defn)
    assert hit2 is True and a1b is a1
    print(f"PASS: same definition hit -> cache object reused ({hit2})")

    rev2 = {**defn, "revision": 2, "instructions": "You are Nova rev2."}
    a2, hit3 = factory.get(rev2)
    k2 = cache_key(rev2)
    assert hit3 is False and a2 is not a1 and a2.instructions == "You are Nova rev2."
    assert k1 != k2
    print(f"PASS: revision bump -> new agent (hit={hit3}) key={k2[:16]}")

    model2 = {
        **defn,
        "model_config": {
            "adapter": "deepseek",
            "model": "deepseek-reasoner",
            "params": {"temperature": 0},
        },
    }
    a3, hit4 = factory.get(model2)
    k3 = cache_key(model2)
    assert hit4 is False and a3 is not a1 and a3.model.id == "deepseek-reasoner"
    assert k1 != k2 != k3
    print(f"PASS: model_config change -> new agent (hit={hit4}) model={a3.model.id} key={k3[:16]}")

    bad = {**defn, "tools_whitelist": ["deploy_release", "shell.exec"]}
    try:
        factory.get(bad)
        raise AssertionError("expected tools whitelist rejection")
    except ValueError as exc:
        print(f"PASS: non-whitelisted tool rejected: {exc}")

    print(
        "RECOMMENDATION: cache key = sha256(agent_id | revision | canonical(model_config) | "
        "sorted(tools_whitelist) | skills_hash); include owner/project isolation where agents share a pool"
    )
    print("DYNAMIC_AGENT_ACCEPTANCE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
