"""Pydantic schemas for Issues endpoints (docs/api/02, W2-01)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AcceptanceChecklistItemIn(BaseModel):
    id: str | None = None
    text: str
    done: bool = False


class IssueCreateRequest(BaseModel):
    title: str
    description: str | None = None
    priority: str | None = None
    assignee_type: str | None = None
    assignee_agent_id: str | None = None
    labels: list[str] | None = None
    estimate: int | None = None
    branch: str | None = None
    acceptance_checklist: list[AcceptanceChecklistItemIn] | None = None
    depends_on: list[str] | None = None


class IssuePatchRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    priority: str | None = None
    status: str | None = None
    assignee_type: str | None = None
    assignee_agent_id: str | None = None
    labels: list[str] | None = None
    estimate: int | None = None
    branch: str | None = None
    acceptance_checklist: list[AcceptanceChecklistItemIn] | None = None
    # Read-only fields are declared so we can return 422 readonly_field explicitly.
    project_id: Any = None
    number: Any = None
    key: Any = None
    source_ticket_id: Any = None


class AcceptanceChecklistItemOut(BaseModel):
    id: str
    text: str
    done: bool


class IssueOut(BaseModel):
    id: str
    project_id: str
    number: int
    key: str
    title: str
    description: str
    status: str
    priority: str
    assignee_type: str
    assignee_agent_id: str | None = None
    assignee_agent_key: str | None = None
    labels: list[str]
    estimate: int | None = None
    branch: str | None = None
    acceptance_checklist: list[AcceptanceChecklistItemOut]
    source_ticket_id: str | None = None
    depends_on: list[str]
    dependents: list[str]
    blocked: bool
    blocked_by: list[str]
    active_ticket_id: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None


class IssueTicketSummary(BaseModel):
    id: str
    stage: str
    outcome: str | None = None
    source_type: str
    created_at: str | None = None


class IssueDependencySummary(BaseModel):
    id: str
    key: str
    title: str
    status: str


class IssueDetailOut(IssueOut):
    tickets: list[IssueTicketSummary] = []
    dependencies: list[IssueDependencySummary] = []


class IssueListResponse(BaseModel):
    items: list[IssueOut]
    next_cursor: str | None = None


class IssueDagEdge(BaseModel):
    issue_id: str
    depends_on_issue_id: str


class IssueDagResponse(BaseModel):
    items: list[IssueOut]
    layers: list[list[str]]
    edges: list[IssueDagEdge]
    next_cursor: str | None = None


class DependencyCreateRequest(BaseModel):
    depends_on_issue_id: str


class DispatchRequest(BaseModel):
    conversation_id: str | None = None
    instruction: str | None = None


class DispatchResponse(BaseModel):
    event_id: str
    issue_id: str
    queued: bool
