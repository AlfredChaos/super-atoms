"""Deterministic workload seed for the perf harness (no LLM calls).

Design: one owner, 20 projects, 15 issues per project, one rich default
project (20 versions, 50 messages, pending request, events, published app
artifact), plus 60 extra conversations used as POST-message targets so the
20-message queue limit never rejects the benchmark.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import session_scope
from app.db import ensure_procrastinate_schema, run_alembic_upgrade
from app.domain.models import (
    AgentDefinition,
    Artifact,
    Conversation,
    ConversationAgent,
    InboxEvent,
    Issue,
    Message,
    Project,
    ProjectEvent,
    Request,
    Version,
)
from app.domain.providers import seed_system_defaults
from app.domain.workspace import (
    create_project,
    ensure_owner,
    ensure_owner_workspace,
    hash_owner_token,
)

PROJECT_COUNT = 20
ISSUES_PER_PROJECT = 15
VERSION_COUNT = 20
MESSAGE_COUNT = 50
POST_CONVERSATION_COUNT = 60
PUBLISHED_SLUG = "perf-demo"


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def seed() -> dict[str, object]:
    settings = get_settings()
    run_alembic_upgrade("head")
    ensure_procrastinate_schema()
    seed_system_defaults(settings)

    token = secrets.token_urlsafe(32)
    token_hash = hash_owner_token(token)
    now = datetime.now(UTC)

    with session_scope() as session:
        ensure_owner(session, token_hash)
        workspace = ensure_owner_workspace(session, token_hash, settings=settings)
        projects = [workspace]
        for index in range(1, PROJECT_COUNT):
            projects.append(
                create_project(
                    session,
                    token_hash,
                    name=f"Perf Project {index:02d}",
                    description="synthetic perf workload",
                    priority="P1",
                    tags=["perf"],
                )
            )
        session.flush()

        issue_statuses = (
            ["done"] * 9 + ["in_progress"] * 3 + ["in_review"] * 1 + ["todo"] * 2
        )
        for project in projects:
            for number in range(1, ISSUES_PER_PROJECT + 1):
                status = issue_statuses[(number - 1) % len(issue_statuses)]
                session.add(
                    Issue(
                        project_id=project.id,
                        number=number,
                        key=f"{project.key}-{number}",
                        title=f"Synthetic issue {number} for {project.name}",
                        description="perf seed",
                        status=status,
                        priority="medium",
                        assignee_type="none",
                        labels=["perf"],
                        created_at=now - timedelta(minutes=number),
                        updated_at=now - timedelta(minutes=number),
                        completed_at=now - timedelta(minutes=number)
                        if status == "done"
                        else None,
                    )
                )
        session.flush()

        primary = workspace
        agents = list(
            session.scalars(
                select(AgentDefinition).where(
                    AgentDefinition.project_id == primary.id,
                    AgentDefinition.is_template.is_(False),
                )
            ).all()
        )
        milo = next((agent for agent in agents if agent.key == "milo"), None)

        versions: list[Version] = []
        parent_id: uuid.UUID | None = None
        for number in range(1, VERSION_COUNT + 1):
            version = Version(
                project_id=primary.id,
                number=number,
                status="verified" if number % 3 == 0 else "draft",
                branch="main",
                parent_version_id=parent_id,
                source_type="chat",
                summary=f"Synthetic version {number}",
                files={"src/App.tsx": "export default function App() { return null; }"},
                pages=[{"path": "/"}],
                eval_score="0.9" if number % 3 == 0 else None,
                preview_slug=f"perfprev{number:012d}",
                preview_enabled=False,
                verified_at=now if number % 3 == 0 else None,
                created_at=now - timedelta(minutes=VERSION_COUNT - number),
                updated_at=now - timedelta(minutes=VERSION_COUNT - number),
            )
            session.add(version)
            session.flush()
            versions.append(version)
            parent_id = version.id

        published_version = next(v for v in versions if v.status == "verified")
        primary.head_version_id = versions[-1].id
        primary.published_version_id = published_version.id
        primary.slug = PUBLISHED_SLUG
        primary.published_entry_route = "/"
        primary.published_at = now
        session.add(
            Artifact(
                project_id=primary.id,
                version_id=published_version.id,
                files=[
                    {
                        "path": "index.html",
                        "encoding": "utf8",
                        "content": "<!doctype html><title>perf app</title><div id='root'></div>",
                    },
                    {
                        "path": "assets/app.js",
                        "encoding": "utf8",
                        "content": "console.log('perf app');",
                    },
                ],
                total_bytes=120,
                file_count=2,
            )
        )
        session.flush()

        # Main conversation with 50 messages for GET messages.
        main_conversation_id = uuid.uuid4()
        conversation = Conversation(
            id=main_conversation_id,
            project_id=primary.id,
            title="主聊天",
            thread_key=str(main_conversation_id),
            status="active",
            current_branch="main",
            current_version_id=versions[-1].id,
            last_message_at=now,
            created_at=now - timedelta(hours=3),
            updated_at=now,
        )
        session.add(conversation)
        session.flush()
        for agent in agents:
            session.add(
                ConversationAgent(
                    conversation_id=conversation.id, agent_definition_id=agent.id
                )
            )
        for index in range(MESSAGE_COUNT):
            created = now - timedelta(minutes=MESSAGE_COUNT - index)
            session.add(
                Message(
                    project_id=primary.id,
                    conversation_id=conversation.id,
                    role="user" if index % 2 == 0 else "bot",
                    agent_key=None if index % 2 == 0 else "milo",
                    status="completed",
                    queue_order=index + 1,
                    content=f"Synthetic message {index}",
                    created_at=created,
                    updated_at=created,
                )
            )
        session.flush()

        session.add(
            Request(
                project_id=primary.id,
                conversation_id=conversation.id,
                issue_id=None,
                kind="approval",
                status="pending",
                payload={"title": "Synthetic approval"},
                created_at=now - timedelta(minutes=5),
            )
        )
        for index in range(30):
            session.add(
                ProjectEvent(
                    project_id=primary.id,
                    type="synthetic.event",
                    conversation_id=conversation.id,
                    payload={"summary": f"Synthetic event {index}"},
                    created_at=now - timedelta(minutes=30 - index),
                )
            )
        # A recent run.step event exercises the overview snapshot query.
        session.add(
            ProjectEvent(
                project_id=primary.id,
                type="run.step",
                conversation_id=conversation.id,
                payload={
                    "step_index": 0,
                    "title": "Synthetic step",
                    "status": "done",
                    "run_id": "run-synthetic",
                    "agent_key": "milo",
                },
                created_at=now - timedelta(minutes=1),
            )
        )

        # Recent conversations across projects for the home list.
        for index in range(5):
            project = projects[index % len(projects)]
            conv_id = uuid.uuid4()
            session.add(
                Conversation(
                    id=conv_id,
                    project_id=project.id,
                    title=f"Recent {index}",
                    thread_key=str(conv_id),
                    status="active",
                    current_branch="main",
                    last_message_at=now - timedelta(minutes=index + 1),
                    created_at=now - timedelta(hours=1, minutes=index),
                    updated_at=now - timedelta(minutes=index + 1),
                )
            )

        # Dedicated empty conversations for POST message load (queue limit 20).
        post_conversation_ids: list[str] = []
        for index in range(POST_CONVERSATION_COUNT):
            conv_id = uuid.uuid4()
            session.add(
                Conversation(
                    id=conv_id,
                    project_id=primary.id,
                    title=f"Post target {index}",
                    thread_key=str(conv_id),
                    status="active",
                    current_branch="main",
                    last_message_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            post_conversation_ids.append(str(conv_id))
        session.flush()

        if milo is not None:
            for _ in range(5):
                session.add(
                    InboxEvent(
                        project_id=primary.id,
                        source="chat",
                        source_id="seed",
                        dedupe_key=f"seed-{uuid.uuid4()}",
                        text="seed inbox",
                        payload={},
                        status="received",
                    )
                )
        session.flush()

        project_count = int(
            session.scalar(select(func.count()).select_from(Project)) or 0
        )
        return {
            "owner_token": token,
            "owner_token_hash": token_hash,
            "default_project_id": str(primary.id),
            "project_id": str(projects[1].id),
            "project_count": project_count,
            "conversation_id": str(conversation.id),
            "post_conversation_ids": post_conversation_ids,
            "version_id": str(versions[-1].id),
            "published_version_id": str(published_version.id),
            "published_slug": PUBLISHED_SLUG,
            "seeded_at": _iso(now),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = seed()
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    printable = {key: value for key, value in result.items() if key != "owner_token"}
    printable["owner_token_sha256"] = hashlib.sha256(
        str(result["owner_token"]).encode()
    ).hexdigest()[:12]
    print(json.dumps(printable, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
