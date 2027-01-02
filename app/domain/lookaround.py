# ruff: noqa: RUF001 - Chinese UI/event copy keeps its native punctuation.
"""Look around: read-only project inspection producing a suggestion_chips card.

No business table (issues, tickets, versions, schedules, memory, policies,
assets) is modified; the only writes are the UI card and its project event.
Suggestions are deterministic/local, no LLM call.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.events import append_event
from app.domain.models import Card, Issue, Project, Schedule, Ticket, Version
from app.domain.serialize import card_dict
from app.domain.tickets import ACTIVE_TICKET_STAGES

MAX_LOOK_AROUND_SUGGESTIONS = 4


def build_look_around_payload(session: Session, project: Project) -> dict[str, Any]:
    latest_version = session.scalar(
        select(Version)
        .where(Version.project_id == project.id, Version.deleted_at.is_(None))
        .order_by(Version.number.desc())
        .limit(1)
    )
    open_issues = int(
        session.scalar(
            select(func.count()).select_from(Issue).where(
                Issue.project_id == project.id, Issue.status != "done"
            )
        )
        or 0
    )
    active_tickets = int(
        session.scalar(
            select(func.count()).select_from(Ticket).where(
                Ticket.project_id == project.id,
                Ticket.stage.in_(ACTIVE_TICKET_STAGES),
            )
        )
        or 0
    )
    pending_cards = int(
        session.scalar(
            select(func.count()).select_from(Card).where(
                Card.project_id == project.id, Card.state == "pending"
            )
        )
        or 0
    )
    has_schedule = (
        session.scalar(
            select(Schedule.id)
            .where(Schedule.project_id == project.id, Schedule.enabled.is_(True))
            .limit(1)
        )
        is not None
    )

    suggestions: list[dict[str, str]] = []

    def _add(label: str, prompt: str) -> None:
        if len(suggestions) >= MAX_LOOK_AROUND_SUGGESTIONS:
            return
        if any(item["label"] == label for item in suggestions):
            return
        suggestions.append({"label": label, "prompt": prompt})

    if latest_version is None:
        _add("搭建第一个页面", "帮我搭建项目首页，并接入真实数据")
    elif latest_version.status == "verified":
        _add("优化当前页面", f"基于当前版本（v{latest_version.number}）优化视觉与交互")
    else:
        _add("检查草稿版本", "检查最近的草稿版本并修复验收问题")
    if open_issues > 0:
        _add(
            "汇总未完成 Issue",
            f"汇总当前 {open_issues} 个未完成的 Issue，并给出下一步建议",
        )
    if active_tickets > 0:
        _add("检查活跃工单", f"检查当前 {active_tickets} 个活跃工单的状态并给出建议")
    if not has_schedule:
        _add("设置每日巡检", "创建一个每天 08:30 的项目巡检定时任务")
    if pending_cards > 0:
        _add("处理待办卡片", f"查看当前 {pending_cards} 张待处理卡片并汇总需要我决定的事项")
    _add("继续完善项目", "根据项目现状提出下一步改进建议")

    summary = (
        f"只读巡检：{1 if latest_version else 0} 个版本、{open_issues} 个未完成 Issue、"
        f"{active_tickets} 个活跃工单、{pending_cards} 张待处理卡片"
    )
    return {
        "title": "Look around",
        "summary": summary,
        "suggestions": suggestions,
        "read_only": True,
        "source": "look_around",
    }


def run_look_around(session: Session, project: Project) -> Card:
    payload = build_look_around_payload(session, project)
    now = datetime.now(UTC)
    card = Card(
        project_id=project.id,
        conversation_id=None,
        ticket_id=None,
        kind="suggestion_chips",
        state="pending",
        payload=payload,
        created_at=now,
        updated_at=now,
    )
    session.add(card)
    session.flush()
    append_event(
        session,
        project.id,
        "card.created",
        data={"card": card_dict(card), "summary": "Look around 只读巡检建议"},
    )
    return card
