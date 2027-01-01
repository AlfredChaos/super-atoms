"""Pydantic contracts for W2-03 always-on and console endpoints (docs/api/02/07)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, StrictBool

from app.api.schemas import CardOut


class ScheduleOut(BaseModel):
    id: str
    project_id: str
    name: str
    cron: str
    timezone: str
    instruction: str
    enabled: bool
    next_run_at: str | None = None
    last_run_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ScheduleListResponse(BaseModel):
    items: list[ScheduleOut]
    next_cursor: str | None = None


class ScheduleCreateRequest(BaseModel):
    name: str
    cron: str
    timezone: str = "UTC"
    instruction: str
    enabled: StrictBool = True


class SchedulePatchRequest(BaseModel):
    name: str | None = None
    cron: str | None = None
    timezone: str | None = None
    instruction: str | None = None
    enabled: StrictBool | None = None


class SchedulePreviewRequest(BaseModel):
    cron: str
    timezone: str = "UTC"
    count: int = Field(default=5, ge=1, le=50)


class SchedulePreviewResponse(BaseModel):
    next_runs: list[str]


class ScheduleRunNowResponse(BaseModel):
    event_id: str
    queued: bool


class ScheduleDeleteResponse(BaseModel):
    deleted: bool
    id: str


class WebhookOut(BaseModel):
    id: str
    project_id: str
    label: str
    enabled: bool
    url: str
    created_at: str | None = None
    last_received_at: str | None = None


class WebhookListResponse(BaseModel):
    items: list[WebhookOut]


class WebhookCreateRequest(BaseModel):
    label: str
    enabled: StrictBool = True


class WebhookPatchRequest(BaseModel):
    label: str | None = None
    enabled: StrictBool | None = None


class WebhookSecretResponse(BaseModel):
    webhook: WebhookOut
    secret: str


class WebhookDeleteResponse(BaseModel):
    deleted: bool
    id: str


class WebhookInboundResponse(BaseModel):
    event_id: str
    duplicate: bool


class MemoryFileOut(BaseModel):
    name: str
    content: str
    bytes: int
    updated_at: str | None = None


class MemoryFilesResponse(BaseModel):
    files: list[MemoryFileOut]


class MemoryFilePutRequest(BaseModel):
    content: str


class PolicyOut(BaseModel):
    accept_mode: str
    allowed_sources: list[str]
    paused: bool
    rules: list[Any]
    daily_token_budget: int | None = None
    quota_enforcement: str = "enforced"


class PolicyPatchRequest(BaseModel):
    accept_mode: str | None = None
    allowed_sources: list[str] | None = None
    paused: StrictBool | None = None
    rules: list[Any] | None = None
    daily_token_budget: int | None = None


class InboxEventOut(BaseModel):
    id: str
    project_id: str
    source: str
    external_id: str | None = None
    dedupe_key: str
    text: str | None = None
    payload: dict[str, Any]
    thread_key: str | None = None
    status: str
    decision_id: str | None = None
    received_at: str | None = None
    processed_at: str | None = None


class InboxEventListResponse(BaseModel):
    items: list[InboxEventOut]
    next_cursor: str | None = None


class AssignmentOut(BaseModel):
    id: str
    worker: str
    attempt: int
    status: str
    run_id: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class TicketOut(BaseModel):
    id: str
    project_id: str
    issue_id: str | None = None
    kind: str
    source_type: str
    source_id: str | None = None
    conversation_id: str | None = None
    title: str | None = None
    stage: str
    outcome: str | None = None
    cancel_requested_at: str | None = None
    mandate: dict[str, Any]
    decision_id: str | None = None
    created_at: str | None = None
    closed_at: str | None = None
    latest_assignment: AssignmentOut | None = None


class TicketListResponse(BaseModel):
    items: list[TicketOut]
    next_cursor: str | None = None


class TicketRequestSummary(BaseModel):
    id: str
    kind: str
    status: str
    card_id: str | None = None


class TicketCardSummary(BaseModel):
    id: str
    kind: str
    state: str


class TicketVersionSummary(BaseModel):
    id: str
    number: int
    status: str
    preview_url: str | None = None


class TicketDetailResponse(BaseModel):
    ticket: TicketOut
    assignments: list[AssignmentOut]
    requests: list[TicketRequestSummary]
    cards: list[TicketCardSummary]
    versions: list[TicketVersionSummary]


class TicketStopRequest(BaseModel):
    cancel_queued: StrictBool = True


class TicketStopResponse(BaseModel):
    stopping: bool
    ticket_id: str
    stage: str | None = None
    outcome: str | None = None


class DecisionOut(BaseModel):
    id: str
    project_id: str
    event_id: str | None = None
    mode: str
    model: str | None = None
    outcome: str
    reason: str
    matched_rule: str | None = None
    confidence: float | None = None
    needs_approval: bool = False
    capability_route: dict[str, Any] | None = None
    latency_ms: int | None = None
    tokens: dict[str, Any]
    created_at: str | None = None


class DecisionListResponse(BaseModel):
    items: list[DecisionOut]
    next_cursor: str | None = None


class NeedsYouOut(BaseModel):
    request_id: str | None = None
    card_id: str | None = None
    kind: str
    title: str
    conversation_id: str | None = None
    ticket_id: str | None = None
    issue_id: str | None = None
    auth_url: str | None = None
    created_at: str | None = None


class NeedsYouResponse(BaseModel):
    count: int
    items: list[NeedsYouOut]


class OutboxMessageOut(BaseModel):
    id: str
    project_id: str | None = None
    channel: str
    payload: dict[str, Any]
    status: str
    created_at: str | None = None
    sent_at: str | None = None
    placeholder: bool = False


class OutboxMessageCreateRequest(BaseModel):
    channel: str = "ui"
    payload: dict[str, Any] = Field(default_factory=dict)


class OutboxMessageListResponse(BaseModel):
    items: list[OutboxMessageOut]
    next_cursor: str | None = None


class LookAroundResponse(BaseModel):
    card: CardOut
    read_only: bool = True
