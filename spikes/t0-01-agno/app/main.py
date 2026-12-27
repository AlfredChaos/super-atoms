"""T0-01 spike FastAPI service: AgentOS base_app coexistence + HITL across restarts + SSE."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Literal

from agno.run.agent import RunOutput
from agno.run.base import RunStatus
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import db as domain_db
from .config import settings
from .runtime import AgentFactory, DEFAULT_MILO_INSTRUCTIONS, MiloDecision, get_agno_db

factory = AgentFactory(db=get_agno_db())

MILO_DEF: dict[str, Any] = {
    "id": "milo",
    "name": "Milo",
    "revision": 1,
    "instructions": DEFAULT_MILO_INSTRUCTIONS,
    "model_config": {
        "adapter": "deepseek",
        "model": settings.deepseek_model,
        "params": {"temperature": 0},
    },
    "tools_whitelist": ["deploy_release"],
    "tool_choice": "required",
}
MILO_OUTPUT_DEF: dict[str, Any] = {
    "id": "milo-structured",
    "name": "Milo",
    "revision": 1,
    "instructions": (
        "You are Milo, the intake and routing agent. Classify the event and return a decision."
    ),
    "model_config": {
        "adapter": "deepseek",
        "model": settings.deepseek_model,
        "params": {"temperature": 0},
    },
    "tools_whitelist": [],
    "output_schema": MiloDecision,
    "use_json_mode": True,
}


class StartRunBody(BaseModel):
    input: str = Field(min_length=1)
    session_id: str | None = None
    run_id: str | None = None
    agent_key: Literal["milo"] = "milo"


class RespondBody(BaseModel):
    action: Literal["approve", "deny"]
    note: str | None = None


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return str(value)[:200]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v, depth + 1) for v in value]
    if hasattr(value, "value"):
        return _json_safe(value.value, depth + 1)
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(), depth + 1)
    return str(value)[:300]


def _summarize_event(ev: Any, *, run_id: str, agent_key: str) -> tuple[str, dict[str, Any]]:
    etype = getattr(ev, "event", None) or type(ev).__name__
    if hasattr(etype, "value"):
        etype = etype.value
    etype = str(etype)
    payload: dict[str, Any] = {"run_id": run_id, "agent_key": agent_key}
    content = getattr(ev, "content", None)
    if content is not None:
        payload["content"] = str(content)[:300]
    tools = getattr(ev, "tools", None)
    if tools:
        payload["tools"] = [
            {
                "tool_name": getattr(t, "tool_name", None),
                "tool_call_id": getattr(t, "tool_call_id", None),
                "requires_confirmation": getattr(t, "requires_confirmation", None),
                "confirmed": getattr(t, "confirmed", None),
                "result": str(getattr(t, "result", None))[:120] if getattr(t, "result", None) else None,
                "tool_call_error": getattr(t, "tool_call_error", None),
            }
            for t in tools
        ]
    reqs = getattr(ev, "requirements", None)
    if reqs:
        payload["requirements"] = [
            {
                "id": r.id,
                "tool_name": r.tool_execution.tool_name if r.tool_execution else None,
                "pause_type": r.pause_type,
                "resolved": r.is_resolved(),
            }
            for r in reqs
        ]
    err = getattr(ev, "error", None)
    if err:
        payload["error"] = str(err)[:500]
    return etype, _json_safe(payload)


def _require_reqs(final: RunOutput) -> list[Any]:
    return list(final.active_requirements or final.requirements or [])


def _store_paused_requests(final: RunOutput, *, run: dict[str, Any]) -> list[dict[str, Any]]:
    created = []
    for req in _require_reqs(final):
        tool = req.tool_execution
        tool_name = getattr(tool, "tool_name", None) or "unknown"
        tool_args = _json_safe(getattr(tool, "tool_args", None) or {})
        domain_db.insert_request(
            id=req.id,
            run_id=run["run_id"],
            session_id=run["session_id"],
            user_id=run["user_id"],
            agent_key=run["agent_key"],
            tool_name=tool_name,
            kind=req.pause_type,
            status="pending",
        )
        created.append(
            {
                "requirement_id": req.id,
                "tool_name": tool_name,
                "kind": req.pause_type,
                "tool_args": tool_args,
                "needs_confirmation": req.needs_confirmation,
            }
        )
    return created


def _final_status(final: RunOutput) -> str:
    status = final.status.value if hasattr(final.status, "value") else str(final.status)
    return status.lower()


def _owner_from_request(request: Request) -> str:
    owner = request.cookies.get(settings.owner_cookie_name)
    return owner or "spike_owner"


def _make_events(final: RunOutput, events: list[Any], run_id: str, agent_key: str) -> list[tuple[str, dict]]:
    out = [_summarize_event(ev, run_id=run_id, agent_key=agent_key) for ev in events]
    if final is not None and not out:
        out.append(
            (
                "RunOutput",
                {"run_id": run_id, "status": _final_status(final), "content": str(final.content)[:300]},
            )
        )
    return out


app = FastAPI(title="T0-01 Agno runtime spike")


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        domain_db.ping()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"db_unavailable: {exc}") from exc
    return {
        "status": "ok",
        "service": "t0-01-agno-spike",
        "db": "ok",
        "agno_schema": settings.agno_schema,
        "custom_route": True,
    }


@app.post("/spike/session/bootstrap")
def bootstrap(request: Request, response: Response) -> dict[str, Any]:
    owner = f"owner_{uuid.uuid4().hex[:16]}"
    response.set_cookie(
        key=settings.owner_cookie_name,
        value=owner,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=60 * 60 * 24 * 30,
    )
    return {"owner": owner, "cookie_name": settings.owner_cookie_name, "httpOnly": True, "sameSite": "lax"}


@app.get("/spike/session")
def session_view(request: Request) -> dict[str, Any]:
    owner = request.cookies.get(settings.owner_cookie_name)
    if not owner:
        raise HTTPException(status_code=401, detail="owner_cookie_missing")
    return {"owner": owner, "cookie_name": settings.owner_cookie_name}


@app.post("/spike/runs")
def start_run(body: StartRunBody, request: Request) -> dict[str, Any]:
    owner = _owner_from_request(request)
    session_id = body.session_id or f"sess_{uuid.uuid4().hex[:12]}"
    run_id = body.run_id or str(uuid.uuid4())
    agent, _cache_hit = factory.get(MILO_DEF)
    domain_db.insert_run(
        run_id=run_id,
        session_id=session_id,
        user_id=owner,
        agent_key=body.agent_key,
        status="running",
    )
    events: list[Any] = []
    final: RunOutput | None = None
    try:
        for item in agent.run(
            body.input,
            session_id=session_id,
            user_id=owner,
            run_id=run_id,
            stream=True,
            stream_events=True,
            yield_run_output=True,
        ):
            if isinstance(item, RunOutput):
                final = item
            else:
                events.append(item)
        if final is None:
            raise RuntimeError("run_finished_without_output")
    except Exception as exc:  # noqa: BLE001
        domain_db.update_run(run_id, status="failed", error=str(exc))
        raise HTTPException(status_code=500, detail={"error": "run_failed", "message": str(exc)}) from exc

    stored = _make_events(final, events, run_id, body.agent_key)
    domain_db.insert_events(run_id, session_id, stored)
    status = _final_status(final)
    run = domain_db.get_run(run_id)
    assert run is not None
    content = None if final.content is None else str(final.content)
    requirements: list[dict[str, Any]] = []
    if final.status == RunStatus.paused:
        requirements = _store_paused_requests(final, run=run)
        domain_db.update_run(
            run_id,
            status=status,
            content=content,
            requirement_id=requirements[0]["requirement_id"] if requirements else None,
        )
    else:
        domain_db.update_run(run_id, status=status, content=content)

    return {
        "run_id": run_id,
        "session_id": session_id,
        "user_id": owner,
        "status": status,
        "content": content,
        "requirement_id": requirements[0]["requirement_id"] if requirements else None,
        "requirements": requirements,
        "events_count": len(stored),
    }


@app.get("/spike/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = domain_db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    events = domain_db.get_events(run_id)
    return {
        "run": run,
        "requests": domain_db.get_requests_for_run(run_id),
        "events": [
            {
                "seq": e["seq"],
                "event_type": e["event_type"],
                "payload": e["payload"],
                "created_at": e["created_at"].isoformat(),
            }
            for e in events
        ],
        "tool_calls": domain_db.list_tool_calls(run_id),
    }


@app.get("/spike/runs/{run_id}/events")
async def stream_events(run_id: str, request: Request, after_seq: int = 0):
    """Custom SSE route: prove coexistence with AgentOS + Last-Event-ID replay."""
    last_event_id = request.headers.get("last-event-id")
    if last_event_id and last_event_id.isdigit():
        after_seq = max(after_seq, int(last_event_id))

    async def gen():
        rows = domain_db.get_events(run_id, after_seq=after_seq)
        for row in rows:
            data = json.dumps(_json_safe(row["payload"]), ensure_ascii=False)
            yield f"id: {row['seq']}\nevent: {row['event_type']}\ndata: {data}\n\n"
        yield "event: end\ndata: {}\n\n"
        await asyncio.sleep(0)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/spike/requirements/{request_id}/respond")
def respond(request_id: str, body: RespondBody) -> dict[str, Any]:
    claimed = domain_db.claim_request(request_id, body.action, body.note)
    if claimed is None:
        existing = domain_db.get_request(request_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="request_not_found")
        if existing["status"] == "pending":
            raise HTTPException(status_code=409, detail="request_claim_conflict")
        if existing["decision"] != body.action:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "request_already_answered",
                    "existing_decision": existing["decision"],
                    "attempted_decision": body.action,
                },
            )
        return {
            "accepted": True,
            "idempotent": True,
            "request_id": request_id,
            "run_id": existing["run_id"],
            "status": existing["status"],
            "decision": existing["decision"],
            "tool_calls": domain_db.count_tool_calls(existing["run_id"]),
        }

    run_id = claimed["run_id"]
    session_id = claimed["session_id"]
    user_id = claimed["user_id"]
    domain_db.update_run(run_id, status="resuming")
    agent, _cache_hit = factory.get(MILO_DEF)
    previous_tool_choice = agent.tool_choice
    # The spike forces tool_choice="required" to make the initial pause deterministic.
    # On resume the tool has already been approved/executed, so let the model answer normally;
    # otherwise it is forced to call deploy_release again and pauses forever.
    agent.tool_choice = None
    try:
        loaded = agent.get_run_output(run_id=run_id, session_id=session_id, user_id=user_id)
        if loaded is None:
            raise RuntimeError(f"agno_run_not_found: run_id={run_id} session_id={session_id}")
        req = next((r for r in (loaded.requirements or []) if r.id == request_id), None)
        if req is None:
            raise RuntimeError(f"agno_requirement_not_found: request_id={request_id}")
        if req.is_resolved():
            raise RuntimeError(f"agno_requirement_already_resolved: request_id={request_id}")
        if body.action == "approve":
            req.confirm()
            if body.note is not None:
                req.confirmation_note = body.note
        else:
            req.reject(body.note)

        events: list[Any] = []
        final: RunOutput | None = None
        for item in agent.continue_run(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            requirements=[req],
            stream=True,
            stream_events=True,
            yield_run_output=True,
        ):
            if isinstance(item, RunOutput):
                final = item
            else:
                events.append(item)
        if final is None:
            raise RuntimeError("continue_finished_without_output")
        stored = _make_events(final, events, run_id, claimed["agent_key"])
        domain_db.insert_events(run_id, session_id, stored)
        status = _final_status(final)
        content = None if final.content is None else str(final.content)
        new_reqs: list[dict[str, Any]] = []
        run = domain_db.get_run(run_id)
        assert run is not None
        if final.status == RunStatus.paused:
            new_reqs = _store_paused_requests(final, run=run)
            domain_db.update_run(
                run_id,
                status=status,
                content=content,
                requirement_id=new_reqs[0]["requirement_id"] if new_reqs else None,
            )
        else:
            domain_db.update_run(run_id, status=status, content=content, requirement_id=None)
        domain_db.finish_request(request_id, status="completed")
        return {
            "accepted": True,
            "idempotent": False,
            "request_id": request_id,
            "run_id": run_id,
            "status": status,
            "content": content,
            "events_added": len(stored),
            "tool_calls": domain_db.count_tool_calls(run_id),
            "new_requirement_ids": [r["requirement_id"] for r in new_reqs],
        }
    except Exception as exc:  # noqa: BLE001
        domain_db.finish_request(request_id, status="failed", error=str(exc))
        domain_db.update_run(run_id, status="failed", error=str(exc))
        raise HTTPException(status_code=500, detail={"error": "continue_failed", "message": str(exc)}) from exc
    finally:
        agent.tool_choice = previous_tool_choice


def attach_agentos(app: FastAPI) -> FastAPI:
    from agno.os import AgentOS

    milo_agent, _ = factory.get(MILO_DEF)
    agent_os = AgentOS(
        id="t0-01-agno-spike",
        name="T0-01 Agno Spike",
        description="Disposable Agno 3.3.6 runtime spike",
        db=get_agno_db(),
        agents=[milo_agent],
        telemetry=False,
        a2a_interface=False,
        scheduler=False,
        docs_enabled=False,
        base_app=app,
        on_route_conflict="preserve_base_app",
        auto_provision_dbs=True,
    )
    agent_os.get_app()
    app.state.agent_os = agent_os
    return app


# Module-level ASGI app (uvicorn app.main:app). AgentOS routes are attached to
# this FastAPI app via base_app, preserving our /health and /spike/* routes.
attach_agentos(app)

def create_app() -> FastAPI:
    return app
