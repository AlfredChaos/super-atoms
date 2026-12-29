from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from app.main import app

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_OPERATIONS = {
    "/health/live": {"get"},
    "/health/ready": {"get"},
    "/api/session/bootstrap": {"post"},
    "/api/session": {"get"},
    "/api/home": {"get"},
    "/api/home/messages": {"post"},
    "/api/projects": {"get", "post"},
    "/api/projects/{project_id}": {"get", "patch"},
    "/api/projects/{project_id}/set-default": {"post"},
    "/api/projects/{project_id}/overview": {"get"},
    "/api/projects/{project_id}/issues": {"get", "post"},
    "/api/issues/{issue_id}": {"get", "patch"},
    "/api/issues/{issue_id}/dependencies": {"post"},
    "/api/issues/{issue_id}/dependencies/{depends_on_issue_id}": {"delete"},
    "/api/issues/{issue_id}/dispatch": {"post"},
    "/api/projects/{project_id}/conversations": {"get", "post"},
    "/api/conversations/{conversation_id}": {"get", "patch"},
    "/api/conversations/{conversation_id}/team": {"get", "put"},
    "/api/conversations/{conversation_id}/messages": {"get", "post"},
    "/api/conversations/{conversation_id}/stop": {"post"},
    "/api/messages/{message_id}": {"patch", "delete"},
    "/api/projects/{project_id}/cards": {"get"},
    "/api/cards/{card_id}": {"get"},
    "/api/cards/{card_id}/actions": {"post"},
    "/api/requests/{request_id}": {"get"},
    "/api/requests/{request_id}/respond": {"post"},
    "/api/projects/{project_id}/events": {"get"},
    "/api/projects/{project_id}/versions": {"get"},
    "/api/projects/{project_id}/versions/tree": {"get"},
    "/api/projects/{project_id}/versions/{version_id}/preview-link": {"post", "delete"},
    "/api/projects/{project_id}/versions/{version_id}/restore": {"post"},
    "/api/versions/{version_id}": {"get"},
    "/api/versions/{version_id}/files": {"get"},
    "/api/versions/{version_id}/files/{path}": {"get", "put"},
    "/api/versions/{version_id}/diff": {"get"},
    "/api/projects/{project_id}/publish": {"get", "post"},
    "/api/projects/{project_id}/unpublish": {"post"},
    "/api/apps/{namespace}/state": {"get"},
    "/api/apps/{namespace}/state/batch": {"post"},
    "/api/apps/{namespace}/state/{key}": {"get", "put", "delete"},
    "/api/projects/{project_id}/agents": {"get"},
    "/api/agents/{agent_id}": {"get", "patch"},
    "/api/agents/{agent_id}/skills": {"put"},
    "/api/skills/catalog": {"get"},
    "/api/skills/catalog/{skill_id}": {"get"},
    "/api/skills/catalog/{skill_id}/install": {"post"},
    "/api/skills/installed": {"get"},
    "/api/skills/installed/{owner_skill_id}": {"get", "delete"},
    "/api/skills/installed/{owner_skill_id}/files/{path}": {"get"},
    "/api/providers": {"get", "post"},
    "/api/providers/secret-refs": {"get"},
    "/api/providers/{provider_id}": {"get", "patch", "delete"},
    "/api/providers/{provider_id}/test": {"post"},
    "/api/providers/{provider_id}/set-default": {"post"},
    "/api/settings/llm": {"get", "put"},
    "/api/eval/suites": {"get"},
    "/api/eval/runs": {"get", "post"},
    "/api/eval/runs/{run_id}": {"get"},
    "/api/eval/runs/{run_id}/report": {"get"},
    "/api/eval/runs/{run_id}/cancel": {"post"},
    "/api/eval/summary": {"get"},
    "/api/eval/disagreements": {"get"},
    "/api/eval/disagreements/{disagreement_id}/resolve": {"post"},
    "/api/projects/{project_id}/feedback": {"get", "post"},
    "/api/projects/{project_id}/decisions/{decision_id}/feedback": {"post"},
    "/api/projects/{project_id}/schedules": {"get", "post"},
    "/api/schedules/{schedule_id}": {"get", "patch", "delete"},
    "/api/schedules/{schedule_id}/run-now": {"post"},
    "/api/schedules/preview": {"post"},
    "/api/projects/{project_id}/webhooks": {"get", "post"},
    "/api/webhooks/{webhook_id}": {"patch", "delete", "post"},
    "/api/webhooks/{webhook_id}/rotate-secret": {"post"},
    "/api/projects/{project_id}/memory": {"get"},
    "/api/projects/{project_id}/memory/{file}": {"get", "put"},
    "/api/projects/{project_id}/policy": {"get", "patch"},
    "/api/projects/{project_id}/inbox-events": {"get"},
    "/api/projects/{project_id}/tickets": {"get"},
    "/api/tickets/{ticket_id}": {"get"},
    "/api/tickets/{ticket_id}/stop": {"post"},
    "/api/tickets/{ticket_id}/retry": {"post"},
    "/api/projects/{project_id}/decisions": {"get"},
    "/api/projects/{project_id}/needs-you": {"get"},
    "/api/projects/{project_id}/outbox-messages": {"get", "post"},
    "/api/projects/{project_id}/look-around": {"post"},
    "/api/projects/{project_id}/assets": {"get", "post"},
    "/api/projects/{project_id}/assets/generate": {"post"},
    "/api/assets/{asset_id}": {"get", "delete"},
    "/api/assets/{asset_id}/content": {"get"},
    "/api/assets/{asset_id}/thumbnail": {"get"},
    "/api/assets/{asset_id}/retry": {"post"},
    "/api/assets/{asset_id}/cancel": {"post"},
    "/api/projects/{project_id}/asset-jobs": {"get"},
    "/api/asset-jobs/{job_id}": {"get"},
    "/api/asset-jobs/{job_id}/retry": {"post"},
    "/api/asset-jobs/{job_id}/cancel": {"post"},
    "/api/projects/{project_id}/canvas": {"get"},
    "/api/projects/{project_id}/canvas/viewport": {"patch"},
    "/api/projects/{project_id}/canvas/nodes": {"post"},
    "/api/projects/{project_id}/canvas/nodes/{node_id}": {"patch", "delete"},
    "/api/projects/{project_id}/canvas/groups": {"post"},
    "/api/projects/{project_id}/canvas/groups/{group_id}": {"patch", "delete"},
    "/api/connectors/toolkits": {"get"},
    "/api/connectors/accounts": {"get"},
    "/api/connectors/accounts/connect": {"post"},
    "/api/connectors/accounts/{account_id}": {"get", "delete"},
    "/api/connectors/accounts/{account_id}/verify": {"post"},
    "/api/connectors/oauth/callback": {"get"},
    "/api/connectors/oauth/mock-authorize": {"get"},
    "/api/agents/{agent_id}/tool-grants": {"get", "put"},
}
EXPECTED_PATHS = set(EXPECTED_OPERATIONS)
AGENTOS_ROUTE_FRAGMENTS = (
    "/agents",
    "/databases",
    "/approvals",
    "/sessions",
    "/teams",
    "/workflows",
    "/knowledge",
    "/memory",
    "/memories",
    "/metrics",
    "/a2a",
    "/config",
    "/models",
    "/traces",
    "/evals",
    "/mcp",
)


def test_openapi_exports_s1_01_paths_and_methods() -> None:
    schema = app.openapi()
    paths = set(schema["paths"])
    assert paths == EXPECTED_PATHS
    for path, methods in EXPECTED_OPERATIONS.items():
        assert set(schema["paths"][path]) >= methods, path


def test_openapi_declares_dynamic_statuses_media_types_and_common_errors() -> None:
    schema = app.openapi()
    paths = schema["paths"]

    connect = paths["/api/connectors/accounts/connect"]["post"]["responses"]
    assert {"201", "202", "401", "403", "404", "409", "422", "503"} <= set(connect)
    assert connect["201"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ConnectorConnectMockResponse"
    )
    assert connect["202"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ConnectorConnectOAuthResponse"
    )

    callback = paths["/api/connectors/oauth/callback"]["get"]["responses"]
    assert {"200", "302", "400", "503"} <= set(callback)
    assert "Location" in callback["302"]["headers"]
    assert callback["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ConnectorOAuthCallbackResponse"
    )

    for path, method in (
        ("/api/webhooks/{webhook_id}", "post"),
        ("/api/tickets/{ticket_id}/stop", "post"),
        ("/api/eval/runs/{run_id}/cancel", "post"),
    ):
        assert "202" in paths[path][method]["responses"], (path, method)

    content = paths["/api/assets/{asset_id}/content"]["get"]["responses"]
    assert {"200", "206", "304", "416"} <= set(content)
    assert set(content["200"]["content"]) == {"*/*"}
    assert content["206"]["content"]["*/*"]["schema"]["format"] == "binary"

    thumbnail = paths["/api/assets/{asset_id}/thumbnail"]["get"]["responses"]
    assert {"200", "304"} <= set(thumbnail)
    assert set(thumbnail["200"]["content"]) == {"image/*"}

    events = paths["/api/projects/{project_id}/events"]["get"]["responses"]
    assert set(events["200"]["content"]) == {"text/event-stream"}
    assert "429" in events

    common = {"401", "403", "404", "409"}
    for path, item in paths.items():
        if not path.startswith("/api/"):
            continue
        for method in ("get", "post", "put", "patch", "delete"):
            if method not in item:
                continue
            operation = item[method]
            assert common <= set(operation["responses"]), (path, method)
            for code in common:
                ref = operation["responses"][code]["content"]["application/json"][
                    "schema"
                ].get("$ref", "")
                assert ref.endswith("/ErrorEnvelope"), (path, method, code, ref)


def test_openapi_contract_fields_for_session_and_projects() -> None:
    schema = app.openapi()
    schemas = schema["components"]["schemas"]

    bootstrap = schemas["SessionBootstrapResponse"]
    assert {
        "owner_created",
        "authenticated",
        "default_project",
        "projects",
        "system_provider_ok",
        "features",
        "limits",
    } <= set(bootstrap["properties"])
    assert {
        "message_chars",
        "conversation_queue",
        "message_attachments",
        "quota_enforcement",
    } <= set(schemas["Limits"]["properties"])

    session = schemas["SessionResponse"]
    assert {
        "authenticated",
        "default_project_id",
        "project_count",
        "system_provider_ok",
        "features",
        "limits",
    } <= set(session["properties"])

    home = schemas["HomeResponse"]
    assert {
        "default_project",
        "projects",
        "needs_you_count",
        "recent_conversations",
        "suggestions",
    } <= set(home["properties"])

    project = schemas["ProjectOut"]
    assert {
        "id",
        "key",
        "name",
        "description",
        "status",
        "priority",
        "tags",
        "is_default",
        "default_branch",
        "slug",
        "head_version_id",
        "published_version_id",
        "published_entry_route",
        "published_at",
        "published_url",
        "issue_progress",
        "created_at",
        "updated_at",
        "last_activity_at",
    } <= set(project["properties"])

    overview = schemas["ProjectOverviewResponse"]
    assert {
        "project",
        "head_version",
        "published",
        "current",
        "team",
        "version_tree",
        "needs_you",
        "recent_activity",
        "run_steps",
    } <= set(overview["properties"])

    ready_503 = schema["paths"]["/health/ready"]["get"]["responses"]["503"]
    assert ready_503["content"]["application/json"]["schema"]["$ref"].endswith(
        "/NotReadyResponse"
    )
    assert {"code", "message"} <= set(schemas["ReadyError"]["properties"])
    assert {"error", "request_id"} <= set(schemas["ErrorEnvelope"]["properties"])


def test_openapi_has_no_agentos_default_route_leakage() -> None:
    schema = app.openapi()
    paths = list(schema["paths"])
    for path in paths:
        if path.startswith("/api/"):
            continue
        for fragment in AGENTOS_ROUTE_FRAGMENTS:
            assert not path.startswith(fragment), path
            # AgentOS routes are mounted at the root (e.g. "/mcp"); documented
            # product routes like "/api/mcp..." / "/api/agents/..." are ours.
            assert not path.startswith(f"{fragment}/"), path
    # AgentOS 3.3.6 get_app() registers 119 paths; our app stays below that.
    assert len(paths) < 119
    assert schema["info"]["title"] == "Super Atoms API"


def test_export_openapi_script_works_without_database_and_matches_app() -> None:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/export_openapi.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    exported = json.loads(result.stdout)
    assert exported == json.loads(json.dumps(app.openapi()))
    assert set(exported["paths"]) == EXPECTED_PATHS
