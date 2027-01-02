"""Project workspace overview aggregate shared by the API and Milo tools."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.ids import parse_uuid
from app.domain.models import (
    AgentDefinition,
    Assignment,
    Conversation,
    ConversationAgent,
    Project,
    ProjectEvent,
    Request,
    Ticket,
    Version,
)
from app.domain.serialize import iso, issue_progress_counts, project_published_url
from app.domain.templates import AGENT_KEYS
from app.domain.tickets import ACTIVE_TICKET_STAGES, TERMINAL_TICKET_STAGES

_TERMINAL_STEP_STATUSES = frozenset({"done", "completed", "failed", "error"})
_TERMINAL_ASSIGNMENT_STATUSES = frozenset({"done", "failed", "cancelled"})


def _terminal_step_resolution(
    ticket: Ticket | None, assignment: Assignment | None
) -> str | None:
    """Resolve an unfinished step for a terminal ticket/assignment."""
    if ticket is not None and ticket.stage in TERMINAL_TICKET_STAGES:
        return (
            "done"
            if ticket.stage == "done" and ticket.outcome == "delivered"
            else "failed"
        )
    if assignment is not None and assignment.status in _TERMINAL_ASSIGNMENT_STATUSES:
        return "done" if assignment.status == "done" else "failed"
    return None


def run_steps_snapshot(
    session: Session,
    *,
    project_id: Any,
    conversation_id: Any | None = None,
) -> list[dict[str, Any]]:
    """Latest snapshot of run.step events for a project (optionally one conversation)."""
    query = select(ProjectEvent).where(
        ProjectEvent.project_id == project_id,
        ProjectEvent.type == "run.step",
    )
    if conversation_id is not None:
        query = query.where(ProjectEvent.conversation_id == conversation_id)
    events = list(
        session.scalars(query.order_by(ProjectEvent.seq.desc()).limit(300)).all()
    )
    latest: dict[
        tuple[str | None, str | None, str | None, str | None, int | None, int],
        tuple[int, dict[str, Any]],
    ] = {}
    first_seq: dict[
        tuple[str | None, str | None, str | None, str | None, int | None, int], int
    ] = {}
    for event in events:
        payload = event.payload if isinstance(event.payload, dict) else {}
        try:
            step_index = int(payload.get("step_index") or 0)
        except (TypeError, ValueError):
            step_index = 0
        raw_ticket = payload.get("ticket_id")
        if raw_ticket is None and event.ticket_id is not None:
            raw_ticket = str(event.ticket_id)
        raw_assignment = payload.get("assignment_id")
        ticket_id = str(raw_ticket) if raw_ticket is not None else None
        assignment_id = str(raw_assignment) if raw_assignment is not None else None
        raw_agent = payload.get("agent_key")
        agent_key = str(raw_agent) if raw_agent is not None else None
        raw_run_id = payload.get("run_id")
        run_id = str(raw_run_id) if raw_run_id not in (None, "") else None
        raw_round_index = payload.get("round_index")
        try:
            round_index = (
                int(raw_round_index) if raw_round_index is not None else None
            )
        except (TypeError, ValueError):
            round_index = None
        key = (ticket_id, assignment_id, agent_key, run_id, round_index, step_index)
        if key in latest:
            first_seq[key] = int(event.seq)
            continue
        detail = payload.get("detail")
        latest[key] = (
            int(event.seq),
            {
                "ticket_id": ticket_id,
                "assignment_id": assignment_id,
                "agent_key": agent_key,
                "run_id": run_id,
                "round_index": round_index,
                "step_index": step_index,
                "title": str(payload.get("title") or ""),
                "status": str(payload.get("status") or ""),
                "detail": str(detail)[:300] if detail is not None else None,
                "created_at": iso(event.created_at),
            },
        )
        first_seq[key] = int(event.seq)

    ordered = sorted(latest.items(), key=lambda item: first_seq.get(item[0], item[1][0]))
    rows = [row for _key, (_seq, row) in ordered]

    ticket_uuids = {
        parsed
        for row in rows
        if (parsed := parse_uuid(row["ticket_id"])) is not None
    }
    assignment_uuids = {
        parsed
        for row in rows
        if (parsed := parse_uuid(row["assignment_id"])) is not None
    }
    tickets = (
        {
            str(ticket.id): ticket
            for ticket in session.scalars(
                select(Ticket).where(Ticket.id.in_(ticket_uuids))
            ).all()
        }
        if ticket_uuids
        else {}
    )
    assignments = (
        {
            str(assignment.id): assignment
            for assignment in session.scalars(
                select(Assignment).where(Assignment.id.in_(assignment_uuids))
            ).all()
        }
        if assignment_uuids
        else {}
    )
    for row in rows:
        if row["status"] in _TERMINAL_STEP_STATUSES:
            continue
        ticket = tickets.get(row["ticket_id"]) if row["ticket_id"] else None
        assignment = (
            assignments.get(row["assignment_id"]) if row["assignment_id"] else None
        )
        resolution = _terminal_step_resolution(ticket, assignment)
        if resolution is not None:
            row["status"] = resolution
    return rows


def ordered_agents(agents: list[AgentDefinition]) -> list[AgentDefinition]:
    def sort_key(agent: AgentDefinition) -> tuple[int, str]:
        try:
            index = AGENT_KEYS.index(agent.key)
        except ValueError:
            index = len(AGENT_KEYS)
        return index, agent.name

    return sorted(agents, key=sort_key)


def build_project_overview(
    session: Session,
    project: Project,
    *,
    settings: Settings,
    conversation: Conversation | None = None,
    issue_progress: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Build the full project overview payload (same shape as the API endpoint)."""
    if conversation is not None:
        agents = list(
            session.scalars(
                select(AgentDefinition)
                .join(
                    ConversationAgent,
                    ConversationAgent.agent_definition_id == AgentDefinition.id,
                )
                .where(ConversationAgent.conversation_id == conversation.id)
            ).all()
        )
        current = {
            "branch": conversation.current_branch,
            "version_id": (
                str(conversation.current_version_id) if conversation.current_version_id else None
            ),
            "conversation_id": str(conversation.id),
        }
    else:
        agents = list(
            session.scalars(
                select(AgentDefinition).where(
                    AgentDefinition.project_id == project.id,
                    AgentDefinition.is_template.is_(False),
                )
            ).all()
        )
        current = {
            "branch": project.default_branch,
            "version_id": str(project.head_version_id) if project.head_version_id else None,
            "conversation_id": None,
        }

    versions = list(
        session.scalars(
            select(Version)
            .where(Version.project_id == project.id, Version.deleted_at.is_(None))
            .order_by(Version.number.asc())
            .limit(100)
        ).all()
    )
    head_version: dict[str, Any] | None = None
    if project.head_version_id:
        version = next(
            (item for item in versions if item.id == project.head_version_id), None
        )
        if version is None:
            version = session.scalar(
                select(Version).where(
                    Version.id == project.head_version_id,
                    Version.deleted_at.is_(None),
                )
            )
        if version is not None:
            head_version = {
                "id": str(version.id),
                "number": version.number,
                "status": version.status,
                "branch": version.branch,
                "summary": version.summary,
                "eval_score": version.eval_score,
            }
    nodes = [
        {
            "id": str(version.id),
            "number": version.number,
            "status": version.status,
            "branch": version.branch,
            "summary": version.summary,
            "parent_version_id": (
                str(version.parent_version_id) if version.parent_version_id else None
            ),
        }
        for version in versions
    ]
    node_ids = {version.id for version in versions}
    edges = [
        {
            "from": str(version.parent_version_id),
            "to": str(version.id),
            "edge_type": "parent",
        }
        for version in versions
        if version.parent_version_id is not None
        and version.parent_version_id in node_ids
    ]

    pending_requests = list(
        session.scalars(
            select(Request)
            .where(Request.project_id == project.id, Request.status == "pending")
            .order_by(Request.created_at.desc())
        ).all()
    )
    needs_you = [
        {
            "request_id": str(request.id),
            "card_id": str(request.card_id) if request.card_id else None,
            "conversation_id": (
                str(request.conversation_id) if request.conversation_id else None
            ),
            "kind": request.kind,
            "title": str((request.payload or {}).get("title") or ""),
            "created_at": iso(request.created_at),
        }
        for request in pending_requests
    ]

    events = list(
        session.scalars(
            select(ProjectEvent)
            .where(ProjectEvent.project_id == project.id)
            .order_by(ProjectEvent.seq.desc())
            .limit(20)
        ).all()
    )
    recent_activity = []
    for event in events:
        payload = event.payload if isinstance(event.payload, dict) else {}
        summary = payload.get("summary")
        recent_activity.append(
            {
                "seq": int(event.seq),
                "type": event.type,
                "created_at": iso(event.created_at),
                "summary": summary if isinstance(summary, str) and summary else event.type,
            }
        )

    run_steps = (
        run_steps_snapshot(
            session,
            project_id=project.id,
            conversation_id=conversation.id,
        )
        if conversation is not None
        else []
    )

    return {
        "project": {
            "id": str(project.id),
            "name": project.name,
            "status": project.status,
            "priority": project.priority,
            "slug": project.slug,
        },
        "head_version": head_version,
        "published": {
            "version_id": (
                str(project.published_version_id) if project.published_version_id else None
            ),
            "url": project_published_url(project, settings),
            "published_at": iso(project.published_at),
        },
        "current": current,
        "team": [
            {
                "id": str(agent.id),
                "key": agent.key,
                "name": agent.name,
                "role": agent.role,
                "avatar": agent.avatar,
                "status": "idle",
                "schedulable": True,
            }
            for agent in ordered_agents(agents)
        ],
        "version_tree": {"nodes": nodes, "edges": edges},
        "issue_progress": (
            issue_progress
            if issue_progress is not None
            else issue_progress_counts(session, project.id)
        ),
        "needs_you": needs_you,
        "recent_activity": recent_activity,
        "run_steps": run_steps,
    }


def active_work_summary(session: Session, project_id: Any) -> dict[str, Any]:
    """Compact active Ticket/Assignment summary for Milo's overview tool."""
    tickets = list(
        session.scalars(
            select(Ticket)
            .where(
                Ticket.project_id == project_id,
                Ticket.stage.in_(ACTIVE_TICKET_STAGES),
            )
            .order_by(Ticket.created_at.desc())
            .limit(20)
        ).all()
    )
    by_stage: dict[str, int] = {stage: 0 for stage in ACTIVE_TICKET_STAGES}
    for ticket in tickets:
        if ticket.stage in by_stage:
            by_stage[ticket.stage] += 1
    assignments = list(
        session.scalars(
            select(Assignment)
            .where(
                Assignment.project_id == project_id,
                Assignment.status.in_(("queued", "running")),
            )
            .order_by(Assignment.created_at.desc())
            .limit(20)
        ).all()
    )
    return {
        "tickets": {
            "active_count": len(tickets),
            "by_stage": by_stage,
            "items": [
                {
                    "id": str(ticket.id),
                    "stage": ticket.stage,
                    "title": ticket.title,
                    "issue_id": str(ticket.issue_id) if ticket.issue_id else None,
                    "conversation_id": (
                        str(ticket.conversation_id) if ticket.conversation_id else None
                    ),
                }
                for ticket in tickets[:10]
            ],
        },
        "assignments": {
            "active_count": len(assignments),
            "running": sum(1 for item in assignments if item.status == "running"),
            "queued": sum(1 for item in assignments if item.status == "queued"),
            "items": [
                {
                    "id": str(assignment.id),
                    "ticket_id": str(assignment.ticket_id),
                    "worker": assignment.worker,
                    "status": assignment.status,
                    "attempt": int(assignment.attempt),
                    "run_id": assignment.run_id,
                }
                for assignment in assignments[:10]
            ],
        },
    }


def summarize_run_steps(rows: list[dict[str, Any]]) -> dict[str, Any]:
    done = sum(1 for row in rows if row.get("status") in ("done", "completed"))
    failed = sum(1 for row in rows if row.get("status") in ("failed", "error"))
    total = len(rows)
    return {
        "total": total,
        "completed": done,
        "failed": failed,
        "in_progress": max(total - done - failed, 0),
    }


def count_project_versions(session: Session, project_id: Any) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Version)
            .where(Version.project_id == project_id, Version.deleted_at.is_(None))
        )
        or 0
    )
