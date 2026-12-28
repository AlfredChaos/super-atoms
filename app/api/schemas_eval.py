"""Pydantic schemas for Eval 2.0 and feedback endpoints (docs/api/08, W2-06)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

FeedbackTargetType = Literal["version", "decision", "message", "card"]
FeedbackVerdict = Literal["up", "down", "override", "resolved"]
DecisionFeedbackVerdict = Literal["up", "down", "override"]
DisagreementLabel = Literal["pass", "fail", "uncertain"]


class EvalGateOut(BaseModel):
    enabled: bool = True
    thresholds: dict[str, float] = Field(default_factory=dict)


class EvalSuiteOut(BaseModel):
    id: str
    name: str
    kind: str
    description: str
    case_count: int
    status: str
    metrics: list[str] = Field(default_factory=list)
    gate: EvalGateOut


class EvalSuiteListOut(BaseModel):
    items: list[EvalSuiteOut]


class EvalCaseOut(BaseModel):
    id: str
    input_summary: str
    expected: Any = None
    actual: Any = None
    result: str
    evidence: list[Any] = Field(default_factory=list)
    latency_ms: int | None = None
    tokens: dict[str, int] | None = None
    category: str | None = None


class EvalRunOut(BaseModel):
    id: str
    suite: str
    suite_kind: str
    status: str
    project_id: str | None = None
    provider_config_id: str | None = None
    provider: str | None = None
    model: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    summary: str | None = None
    case_count: int = 0
    passed: int = 0
    failed: int = 0
    uncertain: int = 0
    limitations: list[str] = Field(default_factory=list)
    cancel_requested: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    created_at: str | None = None


class EvalRunDetailOut(EvalRunOut):
    cases: list[EvalCaseOut] = Field(default_factory=list)


class EvalRunListOut(BaseModel):
    items: list[EvalRunOut]
    next_cursor: str | None = None


class EvalRunCreateRequest(BaseModel):
    suite: str = Field(min_length=1, max_length=120)
    project_id: str | None = None
    provider_config_id: str | None = None
    model: str | None = Field(default=None, max_length=120)
    version_id: str | None = None
    sample_ids: list[str] | None = None
    # Extension for CI/demo without provider secrets; documented in docs/api/08.
    mock: bool = False


class EvalRunCreateResponse(BaseModel):
    run: EvalRunOut


class EvalRunCancelResponse(BaseModel):
    run: EvalRunOut


class EvalRunReportOut(BaseModel):
    run: EvalRunOut
    cases: list[EvalCaseOut] = Field(default_factory=list)
    markdown: str | None = None


class GateStatusOut(BaseModel):
    name: str
    status: str
    run_id: str | None = None
    value: float | None = None
    suite: str | None = None
    metric: str | None = None
    op: str | None = None
    threshold: float | None = None


class EvalSummarySuiteOut(BaseModel):
    suite: str
    latest_run: EvalRunOut | None = None
    gate_status: str
    metrics: dict[str, Any] = Field(default_factory=dict)


class EvalSummaryOut(BaseModel):
    suites: list[EvalSummarySuiteOut]
    gates: list[GateStatusOut]
    disagreements_open: int = 0


class EvalDisagreementOut(BaseModel):
    id: str
    eval_run_id: str
    suite: str
    case_id: str
    labels: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    status: str
    resolved_label: str | None = None
    note: str | None = None
    created_at: str | None = None
    resolved_at: str | None = None


class EvalDisagreementListOut(BaseModel):
    items: list[EvalDisagreementOut]
    next_cursor: str | None = None


class EvalDisagreementResolveRequest(BaseModel):
    resolved_label: DisagreementLabel
    note: str | None = Field(default=None, max_length=4000)


class FeedbackOut(BaseModel):
    id: str
    project_id: str
    target_type: str
    target_id: str
    verdict: str
    correction: dict[str, Any] | None = None
    note: str | None = None
    created_at: str | None = None


class FeedbackListOut(BaseModel):
    items: list[FeedbackOut]
    next_cursor: str | None = None


class FeedbackCreateRequest(BaseModel):
    target_type: FeedbackTargetType
    target_id: str = Field(min_length=1, max_length=120)
    verdict: FeedbackVerdict
    correction: dict[str, Any] | None = None
    note: str | None = Field(default=None, max_length=4000)


class DecisionFeedbackCreateRequest(BaseModel):
    verdict: DecisionFeedbackVerdict
    correction: dict[str, Any] | None = None
    note: str | None = Field(default=None, max_length=4000)
