"""Eval 2.0, disagreements and feedback endpoints (docs/api/08, W2-06)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_owner_token_hash, get_project_or_404
from app.api.schemas import ErrorEnvelope
from app.api.schemas_eval import (
    DecisionFeedbackCreateRequest,
    EvalDisagreementListOut,
    EvalDisagreementOut,
    EvalDisagreementResolveRequest,
    EvalRunCancelResponse,
    EvalRunCreateRequest,
    EvalRunCreateResponse,
    EvalRunDetailOut,
    EvalRunListOut,
    EvalSuiteListOut,
    EvalSummaryOut,
    FeedbackCreateRequest,
    FeedbackListOut,
    FeedbackOut,
)
from app.core.db import get_db
from app.core.errors import AppError
from app.domain.eval import (
    cancel_eval_run,
    create_eval_run,
    eval_disagreement_dict,
    eval_run_dict,
    eval_summary,
    get_disagreement_for_owner,
    get_eval_run_for_owner,
    list_eval_disagreements,
    list_eval_runs,
    require_eval_disagreement_writable,
    require_eval_run_writable,
    resolve_eval_disagreement,
)
from app.domain.feedback import (
    create_decision_feedback,
    create_project_feedback,
    feedback_dict,
    list_project_feedback,
)
from app.eval.report import render_markdown
from app.eval.suites import list_public_suites

router = APIRouter(tags=["eval"])

_UNAUTH_RESPONSES = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
}


def _enqueue_run_eval(*, run_id: str) -> None:
    from app.worker.tasks import enqueue_run_eval

    enqueue_run_eval(run_id=run_id)


# --------------------------------------------------------------------------- #
# Suites / runs / summary
# --------------------------------------------------------------------------- #
@router.get(
    "/api/eval/suites",
    response_model=EvalSuiteListOut,
    responses=_UNAUTH_RESPONSES,
    summary="List Eval 2.0 suites (ready and planned)",
)
def get_eval_suites(
    owner_token_hash: str = Depends(get_owner_token_hash),
) -> dict:
    return {"items": list_public_suites()}


@router.post(
    "/api/eval/runs",
    response_model=EvalRunCreateResponse,
    status_code=202,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
        503: {"model": ErrorEnvelope},
    },
    summary="Create a queued Eval run (executed asynchronously by the worker)",
)
def create_eval_run_endpoint(
    payload: EvalRunCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    try:
        run = create_eval_run(
            session,
            owner_token_hash,
            suite_id=payload.suite,
            project_id=payload.project_id,
            provider_config_id=payload.provider_config_id,
            model=payload.model,
            version_id=payload.version_id,
            sample_ids=payload.sample_ids,
            mock=payload.mock,
        )
        body = {"run": eval_run_dict(run, include_cases=False)}
        run_id = str(run.id)
        session.commit()
    except AppError:
        session.rollback()
        raise
    _enqueue_run_eval(run_id=run_id)
    return body


@router.get(
    "/api/eval/runs",
    response_model=EvalRunListOut,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List Eval runs visible to the current owner (created_at DESC)",
)
def list_eval_runs_endpoint(
    suite: str | None = Query(default=None),
    status: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    runs, next_cursor = list_eval_runs(
        session,
        owner_token_hash,
        suite=suite,
        status=status,
        project_id=project_id,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [eval_run_dict(run, include_cases=False) for run in runs],
        "next_cursor": next_cursor,
    }


@router.get(
    "/api/eval/summary",
    response_model=EvalSummaryOut,
    responses={**_UNAUTH_RESPONSES, 404: {"model": ErrorEnvelope}},
    summary="Eval summary: latest run per suite, gate statuses (pass/fail/unknown)",
)
def get_eval_summary(
    project_id: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    return eval_summary(session, owner_token_hash, project_id=project_id)


@router.get(
    "/api/eval/runs/{run_id}",
    response_model=EvalRunDetailOut,
    responses={**_UNAUTH_RESPONSES, 404: {"model": ErrorEnvelope}},
    summary="Get Eval run detail (cases, evidence, limitations, provider/model)",
)
def get_eval_run(
    run_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    run = get_eval_run_for_owner(session, owner_token_hash, run_id)
    return eval_run_dict(run, include_cases=True)


@router.get(
    "/api/eval/runs/{run_id}/report",
    response_model=None,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
        200: {
            "content": {
                "text/markdown": {},
                "application/json": {},
            }
        },
    },
    summary="Export Eval run report (format=markdown|json)",
)
def get_eval_run_report(
    run_id: str,
    format: str = Query(default="json"),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> Any:
    if format not in {"json", "markdown"}:
        raise AppError(
            "validation_error",
            "format must be markdown or json",
            status_code=422,
            details={"field": "format"},
        )
    run = get_eval_run_for_owner(session, owner_token_hash, run_id)
    run_payload = eval_run_dict(run, include_cases=False)
    cases = list(run.cases or [])
    markdown = render_markdown(run_payload, cases)
    if format == "markdown":
        return Response(
            content=markdown, media_type="text/markdown; charset=utf-8"
        )
    return {"run": run_payload, "cases": cases, "markdown": markdown}


@router.post(
    "/api/eval/runs/{run_id}/cancel",
    response_model=EvalRunCancelResponse,
    responses={
        **_UNAUTH_RESPONSES,
        202: {
            "model": EvalRunCancelResponse,
            "description": "Cancel requested (running) or queued run cancelled",
        },
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
    summary="Cancel a queued/running Eval run",
)
def cancel_eval_run_endpoint(
    run_id: str,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> JSONResponse:
    run = get_eval_run_for_owner(session, owner_token_hash, run_id)
    require_eval_run_writable(run, owner_token_hash)
    try:
        status_code, run = cancel_eval_run(session, run)
        body = {"run": eval_run_dict(run, include_cases=False)}
        session.commit()
    except AppError:
        session.rollback()
        raise
    return JSONResponse(status_code=status_code, content=body)


# --------------------------------------------------------------------------- #
# Disagreements
# --------------------------------------------------------------------------- #
@router.get(
    "/api/eval/disagreements",
    response_model=EvalDisagreementListOut,
    responses={**_UNAUTH_RESPONSES, 422: {"model": ErrorEnvelope}},
    summary="List judge/human disagreements (default status=open)",
)
def list_eval_disagreements_endpoint(
    status: str = Query(default="open"),
    suite: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    items, next_cursor = list_eval_disagreements(
        session,
        owner_token_hash,
        status=status,
        suite=suite,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [eval_disagreement_dict(item) for item in items],
        "next_cursor": next_cursor,
    }


@router.post(
    "/api/eval/disagreements/{disagreement_id}/resolve",
    response_model=EvalDisagreementOut,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Resolve a judge/human disagreement (same-label idempotent, different 409)",
)
def resolve_eval_disagreement_endpoint(
    disagreement_id: str,
    payload: EvalDisagreementResolveRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    disagreement = get_disagreement_for_owner(
        session, owner_token_hash, disagreement_id
    )
    require_eval_disagreement_writable(disagreement, owner_token_hash)
    try:
        resolved = resolve_eval_disagreement(
            session,
            disagreement,
            resolved_label=payload.resolved_label,
            note=payload.note,
        )
        body = eval_disagreement_dict(resolved)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return body


# --------------------------------------------------------------------------- #
# Project feedback + decision feedback shortcut
# --------------------------------------------------------------------------- #
@router.get(
    "/api/projects/{project_id}/feedback",
    response_model=FeedbackListOut,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="List project feedback (created_at DESC)",
)
def list_project_feedback_endpoint(
    project_id: str,
    target_type: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    cursor: str | None = Query(default=None),
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    items, next_cursor = list_project_feedback(
        session,
        project,
        target_type=target_type,
        target_id=target_id,
        limit=limit,
        cursor=cursor,
    )
    return {
        "items": [feedback_dict(item) for item in items],
        "next_cursor": next_cursor,
    }


@router.post(
    "/api/projects/{project_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Create human feedback for a project target",
)
def create_project_feedback_endpoint(
    project_id: str,
    payload: FeedbackCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        feedback = create_project_feedback(
            session,
            project,
            target_type=payload.target_type,
            target_id=payload.target_id,
            verdict=payload.verdict,
            correction=payload.correction,
            note=payload.note,
        )
        body = feedback_dict(feedback)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return body


@router.post(
    "/api/projects/{project_id}/decisions/{decision_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
    responses={
        **_UNAUTH_RESPONSES,
        404: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
    summary="Decision feedback shortcut (target_type=decision, validates project)",
)
def create_decision_feedback_endpoint(
    project_id: str,
    decision_id: str,
    payload: DecisionFeedbackCreateRequest,
    owner_token_hash: str = Depends(get_owner_token_hash),
    session: Session = Depends(get_db),
) -> dict:
    project = get_project_or_404(session, owner_token_hash, project_id)
    try:
        feedback = create_decision_feedback(
            session,
            project,
            decision_id,
            verdict=payload.verdict,
            correction=payload.correction,
            note=payload.note,
        )
        body = feedback_dict(feedback)
        session.commit()
    except AppError:
        session.rollback()
        raise
    return body
