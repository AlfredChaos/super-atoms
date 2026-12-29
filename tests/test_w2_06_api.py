# ruff: noqa: RUF001 - Chinese assertions keep native punctuation.
"""API contract tests for Eval 2.0, disagreements and feedback (docs/api/08)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import (
    create_conversation,
    create_project,
    insert_card,
    insert_message,
    insert_version,
)
from support import execute, query
from test_events_sse import _iter_sse, running_server

from app.eval import runner as runner_module
from app.eval.service import execute_eval_run
from app.main import create_app


def test_eval_cancel_running_marks_request_and_worker_cancels(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        run = _create_mock_run(
            client, headers, "triage-20", project_id=project["id"]
        )
        execute(
            provider_configured,
            "UPDATE eval_runs SET status = 'running', started_at = now() WHERE id = %s",
            (run["id"],),
        )
        cancelled = client.post(f"/api/eval/runs/{run['id']}/cancel", headers=headers)
        assert cancelled.status_code == 202, cancelled.text
        body = cancelled.json()["run"]
        assert body["status"] == "running"
        assert body["cancel_requested"] is True
        outcome = execute_eval_run(run["id"])
        assert outcome["status"] == "cancelled"
        detail = client.get(f"/api/eval/runs/{run['id']}", headers=headers).json()
        assert detail["status"] == "cancelled"
        assert detail["finished_at"] is not None


def test_mock_judge_mismatch_persists_open_disagreement(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    original = runner_module.predict_judge_mock

    def force_bad_case_pass(snapshot: dict) -> tuple[str, list[str], list[dict]]:
        verdict, evidence, checks = original(snapshot)
        if snapshot.get("build", {}).get("status") == "failed":
            return "pass", ["forced judge pass"], []
        return verdict, evidence, checks

    monkeypatch.setattr(runner_module, "predict_judge_mock", force_bad_case_pass)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        run = _create_mock_run(
            client, headers, "judge-12", project_id=project["id"]
        )
        outcome = execute_eval_run(run["id"])
        assert outcome["status"] == "succeeded"
        assert outcome["metrics"]["misreleased"] == 1
        assert outcome["metrics"]["misrelease_rate"] == pytest.approx(1 / 12, abs=1e-6)

        listing = client.get(
            "/api/eval/disagreements?status=open&suite=judge-12", headers=headers
        )
        assert listing.status_code == 200
        items = listing.json()["items"]
        assert len(items) == 1
        disagreement = items[0]
        assert disagreement["eval_run_id"] == run["id"]
        assert disagreement["case_id"] == "j08"
        assert disagreement["labels"] == {"judge": "pass", "human": "fail"}
        assert disagreement["status"] == "open"
        assert "人工标注为 fail" in (disagreement["reason"] or "")

        summary = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        ).json()
        assert summary["disagreements_open"] == 1
        suites = {item["suite"]: item for item in summary["suites"]}
        assert suites["judge-12"]["gate_status"] == "pass"

        resolved = client.post(
            f"/api/eval/disagreements/{disagreement['id']}/resolve",
            headers=headers,
            json={"resolved_label": "fail", "note": "人工确认 fail"},
        )
        assert resolved.status_code == 200
        after = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        ).json()
        assert after["disagreements_open"] == 0


def test_worker_run_eval_task_executes_queued_run(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        run = _create_mock_run(
            client, headers, "judge-12", project_id=project["id"]
        )
        from app.worker.tasks import run_eval as run_eval_task

        result = run_eval_task(None, run["id"])
        assert result == f"run_eval:{run['id']}:succeeded"
        detail = client.get(f"/api/eval/runs/{run['id']}", headers=headers).json()
        assert detail["status"] == "succeeded"
        assert detail["case_count"] == 12
        assert detail["metrics"]["agreement_rate"] == 1.0


def _setup_owner(
    client: TestClient, db_url: str, *, name: str = "Eval 测试项目"
) -> tuple[dict[str, str], dict[str, Any], dict[str, str], str]:
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    project, agents = create_project(client, headers, db_url, name=name)
    return headers, project, agents, cookie


def _insert_decision(db_url: str, project_id: str) -> str:
    return query(
        db_url,
        "INSERT INTO decisions(id, project_id, mode, outcome, reason) "
        "VALUES (gen_random_uuid(), %s, 'observe', 'ignore', 'test decision') "
        "RETURNING id::text",
        (project_id,),
    )[0][0]


def _insert_disagreement(
    db_url: str,
    run_id: str,
    case_id: str,
    *,
    status: str = "open",
    labels: dict[str, str] | None = None,
    created_offset_s: int = 0,
) -> str:
    labels_json = json.dumps(labels or {"judge": "uncertain", "human": "fail"})
    resolved_label = "pass" if status == "resolved" else None
    resolved_at_sql = "now()" if status == "resolved" else "NULL"
    return query(
        db_url,
        "INSERT INTO eval_disagreements(owner_token_hash, eval_run_id, project_id, "
        "suite, case_id, labels, reason, status, resolved_label, resolved_at, created_at) "
        "SELECT owner_token_hash, id, project_id, 'judge-12', %s, %s::jsonb, %s, %s, %s, "
        f"{resolved_at_sql}, now() + (%s * interval '1 second') "
        "FROM eval_runs WHERE id = %s RETURNING id::text",
        (
            case_id,
            labels_json,
            f"Pip 判断与人工标注不一致：{case_id}",
            status,
            resolved_label,
            created_offset_s,
            run_id,
        ),
    )[0][0]


def _event_payloads(db_url: str, project_id: str, event_type: str) -> list[dict[str, Any]]:
    rows = query(
        db_url,
        "SELECT payload FROM project_events WHERE project_id = %s AND type = %s "
        "ORDER BY seq ASC",
        (project_id, event_type),
    )
    return [row[0] for row in rows]


def _create_mock_run(
    client: TestClient,
    headers: dict[str, str],
    suite: str,
    *,
    project_id: str | None = None,
    sample_ids: list[str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"suite": suite, "mock": True}
    if project_id is not None:
        body["project_id"] = project_id
    if sample_ids is not None:
        body["sample_ids"] = sample_ids
    response = client.post("/api/eval/runs", headers=headers, json=body)
    assert response.status_code == 202, response.text
    return response.json()["run"]


def test_eval_suites_contract(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        unauthenticated = client.get("/api/eval/suites")
        assert unauthenticated.status_code == 401
        assert unauthenticated.json()["error"]["code"] == "unauthenticated"

        headers, _project, _agents, _cookie = _setup_owner(
            client, provider_configured
        )
        response = client.get("/api/eval/suites", headers=headers)
        assert response.status_code == 200, response.text
        items = {item["id"]: item for item in response.json()["items"]}
        assert set(items) >= {
            "triage-20",
            "judge-12",
            "build-5",
            "concierge-8",
            "connector-6",
        }
        triage = items["triage-20"]
        assert triage["status"] == "ready"
        assert triage["kind"] == "triage"
        assert triage["case_count"] == 20
        assert triage["gate"]["enabled"] is True
        assert triage["gate"]["thresholds"] == {
            "f1": 0.9,
            "explicit_request_compliance": 1.0,
        }
        assert "f1" in triage["metrics"]
        judge = items["judge-12"]
        assert judge["status"] == "ready"
        assert judge["kind"] == "judge"
        assert judge["case_count"] == 12
        assert judge["gate"]["thresholds"]["misrelease_rate"] == pytest.approx(1 / 12)
        expected_planned = {"build-5": 5, "concierge-8": 8, "connector-6": 6}
        for suite_id, count in expected_planned.items():
            assert items[suite_id]["status"] == "planned"
            assert items[suite_id]["case_count"] == count


def test_eval_run_lifecycle_report_and_cancel(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    enqueued: list[str] = []
    monkeypatch.setattr(
        "app.api.eval._enqueue_run_eval", lambda *, run_id: enqueued.append(run_id)
    )
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        run = _create_mock_run(client, headers, "triage-20", project_id=project["id"])
        assert run["status"] == "queued"
        assert run["provider"] == "mock"
        assert run["model"] == "deterministic-rules-v1"
        assert run["project_id"] == project["id"]
        assert enqueued == [run["id"]]
        events = _event_payloads(provider_configured, project["id"], "eval.updated")
        assert events and events[0]["eval_run"]["id"] == run["id"]
        assert events[0]["eval_run"]["status"] == "queued"

        listing = client.get(
            f"/api/eval/runs?project_id={project['id']}", headers=headers
        )
        assert listing.status_code == 200
        listed = listing.json()["items"]
        assert listed[0]["id"] == run["id"]
        assert "cases" not in listed[0]

        detail = client.get(f"/api/eval/runs/{run['id']}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["cases"] == []

        cancelled = client.post(f"/api/eval/runs/{run['id']}/cancel", headers=headers)
        assert cancelled.status_code == 202, cancelled.text
        assert cancelled.json()["run"]["status"] == "cancelled"
        assert cancelled.json()["run"]["cancel_requested"] is True
        assert cancelled.json()["run"]["finished_at"] is not None
        again = client.post(f"/api/eval/runs/{run['id']}/cancel", headers=headers)
        assert again.status_code == 200
        assert again.json()["run"]["status"] == "cancelled"

        # Execute a run through the shared service and inspect detail/report.
        second = _create_mock_run(
            client, headers, "triage-20", project_id=project["id"]
        )
        outcome = execute_eval_run(second["id"])
        assert outcome["status"] == "succeeded"
        detail2 = client.get(f"/api/eval/runs/{second['id']}", headers=headers)
        assert detail2.status_code == 200, detail2.text
        body = detail2.json()
        assert body["status"] == "succeeded"
        assert body["case_count"] == 20
        assert len(body["cases"]) == 20
        assert body["metrics"]["f1"] >= 0.9
        assert body["metrics"]["explicit_request_compliance"] == 1.0
        assert body["provider"] == "mock"
        assert body["model"] == "deterministic-rules-v1"
        assert body["limitations"]
        assert body["started_at"] and body["finished_at"]
        first_case = body["cases"][0]
        assert {
            "id",
            "input_summary",
            "expected",
            "actual",
            "result",
            "evidence",
            "latency_ms",
        } <= set(first_case)

        markdown = client.get(
            f"/api/eval/runs/{second['id']}/report?format=markdown",
            headers=headers,
        )
        assert markdown.status_code == 200
        assert markdown.headers["content-type"].startswith("text/markdown")
        text = markdown.text
        assert "# Eval Report — triage-20" in text
        assert "Sample size (n): 20" in text
        assert "mock / deterministic-rules-v1" in text
        assert "## Limitations" in text
        assert "## Failed cases" in text

        report_json = client.get(
            f"/api/eval/runs/{second['id']}/report?format=json",
            headers=headers,
        )
        assert report_json.status_code == 200
        payload = report_json.json()
        assert payload["run"]["id"] == second["id"]
        assert len(payload["cases"]) == 20
        assert "## Metrics" in payload["markdown"]
        bad_format = client.get(
            f"/api/eval/runs/{second['id']}/report?format=xml", headers=headers
        )
        assert bad_format.status_code == 422
        assert bad_format.json()["error"]["code"] == "validation_error"

        terminal_cancel = client.post(
            f"/api/eval/runs/{second['id']}/cancel", headers=headers
        )
        assert terminal_cancel.status_code == 409
        assert (
            terminal_cancel.json()["error"]["code"] == "eval_run_not_cancellable"
        )
        events_after = _event_payloads(provider_configured, project["id"], "eval.updated")
        assert any(
            item["eval_run"]["id"] == second["id"]
            and item["eval_run"]["status"] == "succeeded"
            for item in events_after
        )


def test_eval_run_validation_and_provider_resolution(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        cases: list[tuple[dict[str, Any], int, str]] = [
            (
                {"suite": "does-not-exist", "mock": True},
                422,
                "validation_error",
            ),
            (
                {"suite": "connector-6", "mock": True},
                409,
                "suite_not_ready",
            ),
            (
                {
                    "suite": "triage-20",
                    "project_id": project["id"],
                    "sample_ids": ["missing-case"],
                    "mock": True,
                },
                422,
                "validation_error",
            ),
            (
                {
                    "suite": "triage-20",
                    "project_id": project["id"],
                    "sample_ids": [],
                    "mock": True,
                },
                422,
                "validation_error",
            ),
            (
                {
                    "suite": "triage-20",
                    "project_id": project["id"],
                    "provider_config_id": "not-a-uuid",
                },
                422,
                "validation_error",
            ),
            (
                {
                    "suite": "triage-20",
                    "project_id": project["id"],
                    "provider_config_id": "00000000-0000-0000-0000-000000000000",
                },
                404,
                "provider_not_found",
            ),
            (
                {
                    "suite": "triage-20",
                    "project_id": project["id"],
                    "version_id": "00000000-0000-0000-0000-000000000000",
                    "mock": True,
                },
                422,
                "validation_error",
            ),
        ]
        for body, expected_status, expected_code in cases:
            response = client.post("/api/eval/runs", headers=headers, json=body)
            assert response.status_code == expected_status, (body, response.text)
            assert response.json()["error"]["code"] == expected_code

        real = client.post(
            "/api/eval/runs",
            headers=headers,
            json={"suite": "triage-20", "project_id": project["id"]},
        )
        assert real.status_code == 202, real.text
        real_run = real.json()["run"]
        assert real_run["status"] == "queued"
        assert real_run["provider"] == "deepseek"
        assert real_run["model"] == "deepseek-chat"
        assert real_run["provider_config_id"]

        execute(provider_configured, "DELETE FROM provider_configs")
        missing = client.post(
            "/api/eval/runs",
            headers=headers,
            json={"suite": "triage-20", "project_id": project["id"]},
        )
        assert missing.status_code == 503
        assert missing.json()["error"]["code"] == "provider_not_configured"


def test_eval_summary_gates_pass_fail_unknown(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        initial = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        )
        assert initial.status_code == 200
        summary = initial.json()
        suites = {item["suite"]: item for item in summary["suites"]}
        assert suites["triage-20"]["gate_status"] == "unknown"
        assert suites["triage-20"]["latest_run"] is None
        assert suites["triage-20"]["metrics"] == {}
        assert suites["judge-12"]["gate_status"] == "unknown"
        assert summary["gates"]
        assert all(gate["status"] == "unknown" for gate in summary["gates"])
        assert all(gate["run_id"] is None for gate in summary["gates"])
        assert summary["disagreements_open"] == 0

        run = _create_mock_run(
            client, headers, "triage-20", project_id=project["id"]
        )
        execute_eval_run(run["id"])
        after_pass = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        ).json()
        suites = {item["suite"]: item for item in after_pass["suites"]}
        assert suites["triage-20"]["gate_status"] == "pass"
        assert suites["triage-20"]["latest_run"]["id"] == run["id"]
        assert suites["triage-20"]["metrics"]["f1"] >= 0.9
        assert suites["judge-12"]["gate_status"] == "unknown"
        triage_gates = [
            gate for gate in after_pass["gates"] if gate["suite"] == "triage-20"
        ]
        assert [gate["status"] for gate in triage_gates] == ["pass", "pass"]
        assert all(gate["run_id"] == run["id"] for gate in triage_gates)
        judge_gates = [
            gate for gate in after_pass["gates"] if gate["suite"] == "judge-12"
        ]
        assert judge_gates and judge_gates[0]["status"] == "unknown"

        failing_id = query(
            provider_configured,
            "INSERT INTO eval_runs(owner_token_hash, project_id, suite, suite_kind, "
            "status, provider, model, metrics, summary, case_count, passed, failed, "
            "uncertain, limitations, cases, started_at, finished_at, created_at) "
            "SELECT owner_token_hash, project_id, 'triage-20', 'triage', 'succeeded', "
            "'mock', 'deterministic-rules-v1', %s::jsonb, 'forced low metrics', 20, "
            "10, 10, 0, '[]'::jsonb, '[]'::jsonb, now(), now(), "
            "now() + interval '2 seconds' FROM eval_runs WHERE id = %s "
            "RETURNING id::text",
            (
                json.dumps({"f1": 0.5, "explicit_request_compliance": 0.5}),
                run["id"],
            ),
        )[0][0]
        after_fail = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        ).json()
        suites = {item["suite"]: item for item in after_fail["suites"]}
        assert suites["triage-20"]["gate_status"] == "fail"
        assert suites["triage-20"]["latest_run"]["id"] == failing_id
        failed_gates = [
            gate
            for gate in after_fail["gates"]
            if gate["suite"] == "triage-20" and gate["status"] == "fail"
        ]
        assert len(failed_gates) == 2
        assert failed_gates[0]["value"] == 0.5
        assert failed_gates[0]["run_id"] == failing_id


def test_eval_cross_owner_404_and_global_visibility(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers_a, project_a, _agents_a, _cookie_a = _setup_owner(
            client, provider_configured, name="Owner A 项目"
        )
        run_a = _create_mock_run(
            client, headers_a, "triage-20", project_id=project_a["id"]
        )
        execute_eval_run(run_a["id"])
        _insert_disagreement(
            provider_configured, run_a["id"], "j09", created_offset_s=1
        )
        version_a = insert_version(provider_configured, project_a["id"])
        decision_a = _insert_decision(provider_configured, project_a["id"])
        feedback = client.post(
            f"/api/projects/{project_a['id']}/feedback",
            headers=headers_a,
            json={
                "target_type": "version",
                "target_id": version_a,
                "verdict": "down",
            },
        )
        assert feedback.status_code == 201, feedback.text
        global_run = _create_mock_run(client, headers_a, "judge-12")

        _data_b, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)

        for path in (
            f"/api/eval/runs/{run_a['id']}",
            f"/api/eval/runs/{run_a['id']}/report?format=json",
        ):
            response = client.get(path, headers=headers_b)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "eval_run_not_found"
        cancel_b = client.post(f"/api/eval/runs/{run_a['id']}/cancel", headers=headers_b)
        assert cancel_b.status_code == 404
        assert cancel_b.json()["error"]["code"] == "eval_run_not_found"
        list_b = client.get(
            f"/api/eval/runs?project_id={project_a['id']}", headers=headers_b
        )
        assert list_b.status_code == 404
        assert list_b.json()["error"]["code"] == "project_not_found"
        all_runs_b = client.get("/api/eval/runs", headers=headers_b)
        assert all_runs_b.status_code == 200
        ids_b = {item["id"] for item in all_runs_b.json()["items"]}
        assert run_a["id"] not in ids_b
        assert global_run["id"] in ids_b
        global_detail_b = client.get(
            f"/api/eval/runs/{global_run['id']}", headers=headers_b
        )
        assert global_detail_b.status_code == 200

        fb_list_b = client.get(
            f"/api/projects/{project_a['id']}/feedback", headers=headers_b
        )
        assert fb_list_b.status_code == 404
        assert fb_list_b.json()["error"]["code"] == "project_not_found"
        fb_post_b = client.post(
            f"/api/projects/{project_a['id']}/feedback",
            headers=headers_b,
            json={
                "target_type": "version",
                "target_id": version_a,
                "verdict": "up",
            },
        )
        assert fb_post_b.status_code == 404
        assert fb_post_b.json()["error"]["code"] == "project_not_found"
        decision_b = client.post(
            f"/api/projects/{project_a['id']}/decisions/{decision_a}/feedback",
            headers=headers_b,
            json={"verdict": "up"},
        )
        assert decision_b.status_code == 404
        assert decision_b.json()["error"]["code"] == "project_not_found"

        open_b = client.get(
            "/api/eval/disagreements?status=open", headers=headers_b
        )
        assert open_b.status_code == 200
        assert all(
            item["eval_run_id"] != run_a["id"] for item in open_b.json()["items"]
        )
        disagreement_id = query(
            provider_configured,
            "SELECT id::text FROM eval_disagreements WHERE eval_run_id = %s LIMIT 1",
            (run_a["id"],),
        )[0][0]
        resolve_b = client.post(
            f"/api/eval/disagreements/{disagreement_id}/resolve",
            headers=headers_b,
            json={"resolved_label": "pass"},
        )
        assert resolve_b.status_code == 404
        assert resolve_b.json()["error"]["code"] == "disagreement_not_found"


def test_eval_global_run_cross_owner_write_returns_404(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers_a, _project_a, _agents_a, _cookie_a = _setup_owner(
            client, provider_configured, name="Owner A 全局"
        )
        run = _create_mock_run(client, headers_a, "judge-12")
        assert run["project_id"] is None
        outcome = execute_eval_run(run["id"])
        assert outcome["status"] == "succeeded"
        disagreement_id = _insert_disagreement(
            provider_configured, run["id"], "j09", created_offset_s=1
        )
        queued = _create_mock_run(client, headers_a, "triage-20")

        _data_b, cookie_b = bootstrap_cookie(client)
        headers_b = owner_headers(cookie_b)

        # Global runs stay readable and listable for other owners.
        detail_b = client.get(f"/api/eval/runs/{run['id']}", headers=headers_b)
        assert detail_b.status_code == 200
        list_b = client.get("/api/eval/runs", headers=headers_b)
        assert list_b.status_code == 200
        assert run["id"] in {item["id"] for item in list_b.json()["items"]}

        # Cancel and disagreement resolve are creator-only; other owners get 404.
        cancel_b = client.post(
            f"/api/eval/runs/{queued['id']}/cancel", headers=headers_b
        )
        assert cancel_b.status_code == 404
        assert cancel_b.json()["error"]["code"] == "eval_run_not_found"
        resolve_b = client.post(
            f"/api/eval/disagreements/{disagreement_id}/resolve",
            headers=headers_b,
            json={"resolved_label": "pass"},
        )
        assert resolve_b.status_code == 404
        assert resolve_b.json()["error"]["code"] == "disagreement_not_found"

        # The creator can still resolve and cancel.
        resolve_a = client.post(
            f"/api/eval/disagreements/{disagreement_id}/resolve",
            headers=headers_a,
            json={"resolved_label": "pass", "note": "owner A 确认"},
        )
        assert resolve_a.status_code == 200, resolve_a.text
        cancel_a = client.post(
            f"/api/eval/runs/{queued['id']}/cancel", headers=headers_a
        )
        assert cancel_a.status_code == 202, cancel_a.text


def test_eval_disagreements_list_resolve_and_duplicate_409(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        run = _create_mock_run(
            client, headers, "judge-12", project_id=project["id"]
        )
        first = _insert_disagreement(
            provider_configured, run["id"], "j09", created_offset_s=1
        )
        second = _insert_disagreement(
            provider_configured, run["id"], "j10", created_offset_s=2
        )
        _insert_disagreement(
            provider_configured,
            run["id"],
            "j11",
            status="resolved",
            created_offset_s=3,
        )
        listing = client.get(
            "/api/eval/disagreements?status=open&suite=judge-12", headers=headers
        )
        assert listing.status_code == 200
        items = listing.json()["items"]
        assert [item["id"] for item in items] == [second, first]
        sample = items[0]
        assert {
            "id",
            "eval_run_id",
            "suite",
            "case_id",
            "labels",
            "reason",
            "status",
            "resolved_label",
            "note",
            "created_at",
            "resolved_at",
        } <= set(sample)
        assert sample["labels"] == {"judge": "uncertain", "human": "fail"}

        resolved = client.post(
            f"/api/eval/disagreements/{first}/resolve",
            headers=headers,
            json={"resolved_label": "pass", "note": "人工确认通过"},
        )
        assert resolved.status_code == 200, resolved.text
        body = resolved.json()
        assert body["status"] == "resolved"
        assert body["resolved_label"] == "pass"
        assert body["note"] == "人工确认通过"
        assert body["resolved_at"] is not None

        idempotent = client.post(
            f"/api/eval/disagreements/{first}/resolve",
            headers=headers,
            json={"resolved_label": "pass", "note": "重复提交"},
        )
        assert idempotent.status_code == 200
        assert idempotent.json()["resolved_at"] == body["resolved_at"]
        assert idempotent.json()["note"] == "人工确认通过"

        conflict = client.post(
            f"/api/eval/disagreements/{first}/resolve",
            headers=headers,
            json={"resolved_label": "fail"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "disagreement_already_resolved"

        open_after = client.get(
            "/api/eval/disagreements?status=open", headers=headers
        ).json()
        assert [item["id"] for item in open_after["items"]] == [second]
        resolved_after = client.get(
            "/api/eval/disagreements?status=resolved", headers=headers
        ).json()
        assert {item["id"] for item in resolved_after["items"]} >= {first}

        bad_label = client.post(
            f"/api/eval/disagreements/{second}/resolve",
            headers=headers,
            json={"resolved_label": "maybe"},
        )
        assert bad_label.status_code == 422
        assert bad_label.json()["error"]["code"] == "validation_error"
        long_note = client.post(
            f"/api/eval/disagreements/{second}/resolve",
            headers=headers,
            json={"resolved_label": "pass", "note": "x" * 4001},
        )
        assert long_note.status_code == 422
        missing = client.post(
            "/api/eval/disagreements/00000000-0000-0000-0000-000000000000/resolve",
            headers=headers,
            json={"resolved_label": "pass"},
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "disagreement_not_found"
        bad_status = client.get(
            "/api/eval/disagreements?status=bogus", headers=headers
        )
        assert bad_status.status_code == 422

        summary = client.get(
            f"/api/eval/summary?project_id={project['id']}", headers=headers
        ).json()
        assert summary["disagreements_open"] == 1


def test_feedback_project_and_decision_shortcut(
    provider_configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.eval._enqueue_run_eval", lambda *, run_id: None)
    with TestClient(create_app()) as client:
        headers, project, _agents, _cookie = _setup_owner(client, provider_configured)
        other_project, _other_agents = create_project(
            client, headers, provider_configured, name="另一个项目"
        )
        version_id = insert_version(provider_configured, project["id"])
        card_id = insert_card(provider_configured, project["id"])
        conversation = create_conversation(client, headers, project["id"])
        message_id = insert_message(
            provider_configured, project["id"], conversation["id"]
        )
        decision_id = _insert_decision(provider_configured, project["id"])
        other_version_id = insert_version(
            provider_configured, other_project["id"], number=1
        )
        other_card_id = insert_card(provider_configured, other_project["id"])
        other_decision_id = _insert_decision(
            provider_configured, other_project["id"]
        )

        payloads = [
            {
                "target_type": "version",
                "target_id": version_id,
                "verdict": "down",
                "note": "预约表单在移动端溢出",
            },
            {
                "target_type": "decision",
                "target_id": decision_id,
                "verdict": "down",
            },
            {
                "target_type": "message",
                "target_id": message_id,
                "verdict": "up",
                "correction": {"tag": "useful"},
            },
            {
                "target_type": "card",
                "target_id": card_id,
                "verdict": "resolved",
            },
        ]
        created: list[dict[str, Any]] = []
        for payload in payloads:
            response = client.post(
                f"/api/projects/{project['id']}/feedback",
                headers=headers,
                json=payload,
            )
            assert response.status_code == 201, response.text
            body = response.json()
            assert body["project_id"] == project["id"]
            assert body["target_type"] == payload["target_type"]
            assert body["target_id"] == payload["target_id"]
            assert body["verdict"] == payload["verdict"]
            assert body["created_at"] is not None
            created.append(body)
        events = _event_payloads(provider_configured, project["id"], "feedback.created")
        assert len(events) == 4
        assert events[0]["feedback"]["id"] == created[0]["id"]
        assert events[0]["feedback"]["verdict"] == "down"

        # Error paths
        bad_target_type = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "ticket",
                "target_id": version_id,
                "verdict": "up",
            },
        )
        assert bad_target_type.status_code == 422
        bad_verdict = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "version",
                "target_id": version_id,
                "verdict": "meh",
            },
        )
        assert bad_verdict.status_code == 422
        wrong_project_version = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "version",
                "target_id": other_version_id,
                "verdict": "up",
            },
        )
        assert wrong_project_version.status_code == 404
        assert (
            wrong_project_version.json()["error"]["code"] == "version_not_found"
        )
        wrong_project_card = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "card",
                "target_id": other_card_id,
                "verdict": "up",
            },
        )
        assert wrong_project_card.status_code == 404
        assert wrong_project_card.json()["error"]["code"] == "card_not_found"
        missing_message = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "message",
                "target_id": "00000000-0000-0000-0000-000000000000",
                "verdict": "up",
            },
        )
        assert missing_message.status_code == 404
        assert missing_message.json()["error"]["code"] == "message_not_found"
        long_note = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "version",
                "target_id": version_id,
                "verdict": "down",
                "note": "x" * 4001,
            },
        )
        assert long_note.status_code == 422
        big_correction = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "version",
                "target_id": version_id,
                "verdict": "override",
                "correction": {"blob": "x" * 5000},
            },
        )
        assert big_correction.status_code == 422
        assert big_correction.json()["error"]["code"] == "validation_error"

        listing = client.get(
            f"/api/projects/{project['id']}/feedback", headers=headers
        )
        assert listing.status_code == 200
        items = listing.json()["items"]
        assert len(items) == 4
        filtered = client.get(
            f"/api/projects/{project['id']}/feedback?target_type=version",
            headers=headers,
        )
        assert [item["id"] for item in filtered.json()["items"]] == [created[0]["id"]]
        by_target = client.get(
            f"/api/projects/{project['id']}/feedback?target_type=card&target_id={card_id}",
            headers=headers,
        )
        assert [item["id"] for item in by_target.json()["items"]] == [created[3]["id"]]
        page_one = client.get(
            f"/api/projects/{project['id']}/feedback?limit=2", headers=headers
        )
        assert len(page_one.json()["items"]) == 2
        assert page_one.json()["next_cursor"]
        page_two = client.get(
            f"/api/projects/{project['id']}/feedback?limit=2&cursor={page_one.json()['next_cursor']}",
            headers=headers,
        )
        assert len(page_two.json()["items"]) == 2
        assert page_two.json()["next_cursor"] is None
        bad_filter = client.get(
            f"/api/projects/{project['id']}/feedback?target_type=bogus",
            headers=headers,
        )
        assert bad_filter.status_code == 422

        shortcut = client.post(
            f"/api/projects/{project['id']}/decisions/{decision_id}/feedback",
            headers=headers,
            json={
                "verdict": "override",
                "correction": {"outcome": "accept"},
                "note": "显式需求不应被 ignore",
            },
        )
        assert shortcut.status_code == 201, shortcut.text
        shortcut_body = shortcut.json()
        assert shortcut_body["target_type"] == "decision"
        assert shortcut_body["target_id"] == decision_id
        assert shortcut_body["verdict"] == "override"
        assert shortcut_body["correction"] == {"outcome": "accept"}

        shortcut_bad_verdict = client.post(
            f"/api/projects/{project['id']}/decisions/{decision_id}/feedback",
            headers=headers,
            json={"verdict": "resolved"},
        )
        assert shortcut_bad_verdict.status_code == 422
        shortcut_bad_outcome = client.post(
            f"/api/projects/{project['id']}/decisions/{decision_id}/feedback",
            headers=headers,
            json={"verdict": "override", "correction": {"outcome": "deploy"}},
        )
        assert shortcut_bad_outcome.status_code == 422
        assert shortcut_bad_outcome.json()["error"]["code"] == "validation_error"
        shortcut_missing = client.post(
            f"/api/projects/{project['id']}/decisions/00000000-0000-0000-0000-000000000000/feedback",
            headers=headers,
            json={"verdict": "up"},
        )
        assert shortcut_missing.status_code == 404
        assert shortcut_missing.json()["error"]["code"] == "decision_not_found"
        shortcut_other_project = client.post(
            f"/api/projects/{project['id']}/decisions/{other_decision_id}/feedback",
            headers=headers,
            json={"verdict": "up"},
        )
        assert shortcut_other_project.status_code == 404
        assert shortcut_other_project.json()["error"]["code"] == "decision_not_found"


def test_eval_and_feedback_sse_events(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers, project, _agents, cookie = _setup_owner(client, provider_configured)
        version_id = insert_version(provider_configured, project["id"])
        run = _create_mock_run(
            client, headers, "triage-20", project_id=project["id"]
        )
        execute_eval_run(run["id"])
        feedback = client.post(
            f"/api/projects/{project['id']}/feedback",
            headers=headers,
            json={
                "target_type": "version",
                "target_id": version_id,
                "verdict": "down",
                "note": "SSE 事件测试",
            },
        )
        assert feedback.status_code == 201
        feedback_id = feedback.json()["id"]

    with running_server() as base_url:
        url = f"{base_url}/api/projects/{project['id']}/events?after_seq=0"
        timeout = httpx.Timeout(connect=2.0, read=5.0, write=2.0, pool=2.0)
        seen: dict[str, list[dict[str, Any]]] = {}
        with (
            httpx.Client(timeout=timeout) as client,
            client.stream("GET", url, headers={"Cookie": cookie}) as response,
        ):
            assert response.status_code == 200
            for frame in _iter_sse(response):
                if frame.event in {"eval.updated", "feedback.created"}:
                    assert frame.id is not None
                    seen.setdefault(frame.event, []).append(frame.json())
                if "eval.updated" in seen and "feedback.created" in seen:
                    break
    assert "eval.updated" in seen and "feedback.created" in seen
    eval_envelopes = seen["eval.updated"]
    assert any(
        envelope["data"]["eval_run"]["id"] == run["id"]
        and envelope["data"]["eval_run"]["status"] == "succeeded"
        and envelope["data"]["eval_run"]["suite"] == "triage-20"
        for envelope in eval_envelopes
    )
    feedback_envelope = seen["feedback.created"][0]
    assert feedback_envelope["data"]["feedback"]["id"] == feedback_id
    assert feedback_envelope["data"]["feedback"]["verdict"] == "down"
    assert feedback_envelope["data"]["feedback"]["target_type"] == "version"
