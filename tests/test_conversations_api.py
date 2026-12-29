from __future__ import annotations

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import (
    QueueRecorder,
    bootstrap_owner,
    create_conversation,
    create_project,
    event_count,
    insert_asset,
    insert_card,
    insert_message,
    insert_request,
    insert_ticket,
    insert_version,
    install_recorder,
)
from support import execute, query

from app.main import create_app


def test_create_conversation_defaults_team_and_events(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)

        # Head version is inherited as the new conversation baseline.
        version_id = insert_version(
            provider_configured, project["id"], number=1, status="verified", branch="main"
        )
        execute(
            provider_configured,
            "UPDATE projects SET head_version_id = %s WHERE id = %s",
            (version_id, project["id"]),
        )

        response = client.post(
            f"/api/projects/{project['id']}/conversations", headers=headers
        )
        assert response.status_code == 201, response.text
        conversation = response.json()
        assert conversation["title"] == "新会话"
        assert conversation["project_id"] == project["id"]
        assert conversation["thread_key"] == conversation["id"]
        assert conversation["status"] == "active"
        assert conversation["current_branch"] == "main"
        assert conversation["current_version_id"] == version_id
        assert conversation["queued_count"] == 0
        assert conversation["last_message_at"] is None
        assert [member["key"] for member in conversation["team"]] == [
            "milo",
            "nova",
            "pip",
            "scout",
        ]
        assert conversation["team"][0]["agent_id"] == agents["milo"]
        assert all(member["schedulable"] for member in conversation["team"])
        assert event_count(provider_configured, project["id"], "conversation.created") == 1
        event = query(
            provider_configured,
            "SELECT payload->'conversation'->>'id' FROM project_events "
            "WHERE project_id = %s AND type = 'conversation.created'",
            (project["id"],),
        )[0][0]
        assert event == conversation["id"]

        # Milo is auto-included even when omitted from agent_ids.
        custom = client.post(
            f"/api/projects/{project['id']}/conversations",
            headers=headers,
            json={
                "title": " 菜单改版 ",
                "agent_ids": [agents["nova"], agents["pip"], agents["nova"]],
            },
        )
        assert custom.status_code == 201, custom.text
        custom_body = custom.json()
        assert custom_body["title"] == "菜单改版"
        assert [member["key"] for member in custom_body["team"]] == [
            "milo",
            "nova",
            "pip",
        ]

        # Invalid / cross-project agents are rejected with invalid_agent.
        other_project, other_agents = create_project(
            client, headers, provider_configured, name="其他项目"
        )
        cross = client.post(
            f"/api/projects/{project['id']}/conversations",
            headers=headers,
            json={"agent_ids": [other_agents["nova"]]},
        )
        assert cross.status_code == 422
        assert cross.json()["error"]["code"] == "invalid_agent"
        unknown = client.post(
            f"/api/projects/{project['id']}/conversations",
            headers=headers,
            json={"agent_ids": ["00000000-0000-0000-0000-000000000000"]},
        )
        assert unknown.status_code == 422
        assert unknown.json()["error"]["code"] == "invalid_agent"
        malformed = client.post(
            f"/api/projects/{project['id']}/conversations",
            headers=headers,
            json={"agent_ids": ["not-a-uuid"]},
        )
        assert malformed.status_code == 422
        assert malformed.json()["error"]["code"] == "invalid_agent"

        # GET detail + cross-owner 404.
        detail = client.get(f"/api/conversations/{conversation['id']}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["id"] == conversation["id"]

        other_headers = bootstrap_owner(client)
        forbidden = client.get(
            f"/api/conversations/{conversation['id']}", headers=other_headers
        )
        assert forbidden.status_code == 404
        assert forbidden.json()["error"]["code"] == "conversation_not_found"
        assert (
            client.get(
                "/api/conversations/00000000-0000-0000-0000-000000000000",
                headers=headers,
            ).status_code
            == 404
        )
        assert other_project["id"] != project["id"]


def test_conversation_list_sorting_pagination_and_team_summary(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        first = create_conversation(client, headers, project["id"], title="第一个")
        second = create_conversation(client, headers, project["id"], title="第二个")
        third = create_conversation(client, headers, project["id"], title="第三个")

        execute(
            provider_configured,
            "UPDATE conversations SET last_message_at = now() + interval '1 hour' "
            "WHERE id = %s",
            (first["id"],),
        )
        execute(
            provider_configured,
            "UPDATE conversations SET last_message_at = now() WHERE id = %s",
            (third["id"],),
        )
        # Queue one message in `second` so queued_count is exercised.
        posted = client.post(
            f"/api/conversations/{second['id']}/messages",
            headers=headers,
            json={"content": "排队消息"},
        )
        assert posted.status_code == 202, posted.text

        listed = client.get(
            f"/api/projects/{project['id']}/conversations?limit=2", headers=headers
        )
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert [item["id"] for item in body["items"]] == [first["id"], second["id"]]
        assert body["next_cursor"] is not None
        assert body["items"][1]["queued_count"] == 1
        assert all(item["team"] for item in body["items"])

        page_two = client.get(
            f"/api/projects/{project['id']}/conversations"
            f"?limit=2&cursor={body['next_cursor']}",
            headers=headers,
        )
        assert page_two.status_code == 200
        page_two_body = page_two.json()
        assert [item["id"] for item in page_two_body["items"]] == [third["id"]]
        assert page_two_body["items"][0]["queued_count"] == 0
        assert page_two_body["next_cursor"] is None
        assert [m["key"] for m in page_two_body["items"][0]["team"]] == [
            "milo",
            "nova",
            "pip",
            "scout",
        ]

        archived = client.get(
            f"/api/projects/{project['id']}/conversations?status=archived",
            headers=headers,
        )
        assert archived.status_code == 200
        assert archived.json()["items"] == []
        invalid_status = client.get(
            f"/api/projects/{project['id']}/conversations?status=nope",
            headers=headers,
        )
        assert invalid_status.status_code == 422
        assert invalid_status.json()["error"]["code"] == "validation_error"
        bad_cursor = client.get(
            f"/api/projects/{project['id']}/conversations?cursor=!!!",
            headers=headers,
        )
        assert bad_cursor.status_code == 422
        assert agents["milo"]


def test_conversation_patch_rules(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])

        verified_branch = insert_version(
            provider_configured,
            project["id"],
            number=1,
            status="verified",
            branch="feat/booking-form",
        )
        verified_main = insert_version(
            provider_configured,
            project["id"],
            number=2,
            status="verified",
            branch="main",
        )
        draft = insert_version(
            provider_configured,
            project["id"],
            number=3,
            status="draft",
            branch="main",
        )
        other_project, _ = create_project(
            client, headers, provider_configured, name="另一项目"
        )
        foreign_version = insert_version(
            provider_configured,
            other_project["id"],
            number=1,
            status="verified",
            branch="main",
        )

        title_patch = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"title": "  新标题  "},
        )
        assert title_patch.status_code == 200, title_patch.text
        assert title_patch.json()["title"] == "新标题"
        assert event_count(provider_configured, project["id"], "conversation.updated") == 1

        empty_title = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"title": "   "},
        )
        assert empty_title.status_code == 422
        assert empty_title.json()["error"]["code"] == "validation_error"

        # Version switch sets branch automatically.
        switched = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": verified_branch},
        )
        assert switched.status_code == 200, switched.text
        assert switched.json()["current_version_id"] == verified_branch
        assert switched.json()["current_branch"] == "feat/booking-form"

        mismatch = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": verified_main, "current_branch": "feat/other"},
        )
        assert mismatch.status_code == 422
        assert mismatch.json()["error"]["code"] == "branch_version_mismatch"

        matching = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": verified_main, "current_branch": "main"},
        )
        assert matching.status_code == 200
        assert matching.json()["current_branch"] == "main"

        not_verified = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": draft},
        )
        assert not_verified.status_code == 409
        assert not_verified.json()["error"]["code"] == "version_not_verified"

        foreign = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": foreign_version},
        )
        assert foreign.status_code == 404
        assert foreign.json()["error"]["code"] == "version_not_found"

        branch_only = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_branch": "feat/new-branch_1.2/x"},
        )
        assert branch_only.status_code == 200, branch_only.text
        assert branch_only.json()["current_branch"] == "feat/new-branch_1.2/x"

        for bad_branch in ("Bad Branch", "-leading", "has space", "x" * 65):
            bad = client.patch(
                f"/api/conversations/{conversation['id']}",
                headers=headers,
                json={"current_branch": bad_branch},
            )
            assert bad.status_code == 422, bad_branch
            assert bad.json()["error"]["code"] == "validation_error"

        # Active ticket blocks branch/version changes, but title still works.
        ticket_id = insert_ticket(
            provider_configured,
            project["id"],
            conversation_id=conversation["id"],
            stage="working",
        )
        for field, value in (
            ("current_branch", "feat/blocked"),
            ("current_version_id", verified_branch),
        ):
            busy = client.patch(
                f"/api/conversations/{conversation['id']}",
                headers=headers,
                json={field: value},
            )
            assert busy.status_code == 409, field
            assert busy.json()["error"]["code"] == "conversation_busy"
            assert busy.json()["error"]["details"]["ticket_id"] == ticket_id

        title_while_busy = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"title": "忙碌时改名"},
        )
        assert title_while_busy.status_code == 200
        assert title_while_busy.json()["title"] == "忙碌时改名"

        execute(
            provider_configured,
            "UPDATE tickets SET stage = 'done' WHERE id = %s",
            (ticket_id,),
        )
        cleared = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=headers,
            json={"current_version_id": None},
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["current_version_id"] is None

        other_headers = bootstrap_owner(client)
        cross = client.patch(
            f"/api/conversations/{conversation['id']}",
            headers=other_headers,
            json={"title": "入侵"},
        )
        assert cross.status_code == 404
        assert cross.json()["error"]["code"] == "conversation_not_found"
        assert agents["milo"]


def test_conversation_team_get_put_and_milo_enforcement(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        other_project, other_agents = create_project(
            client, headers, provider_configured, name="另一项目"
        )

        team = client.get(
            f"/api/conversations/{conversation['id']}/team", headers=headers
        )
        assert team.status_code == 200
        items = team.json()["items"]
        assert [item["key"] for item in items] == ["milo", "nova", "pip", "scout"]
        assert items[0]["id"] == agents["milo"]
        assert items[0]["schedulable"] is True
        assert items[0]["status"] == "idle"

        replaced = client.put(
            f"/api/conversations/{conversation['id']}/team",
            headers=headers,
            json={"agent_ids": [agents["nova"]]},
        )
        assert replaced.status_code == 200, replaced.text
        assert [item["key"] for item in replaced.json()["items"]] == ["milo", "nova"]
        rows = query(
            provider_configured,
            "SELECT count(*) FROM conversation_agents WHERE conversation_id = %s",
            (conversation["id"],),
        )
        assert rows == [(2,)]
        event = query(
            provider_configured,
            "SELECT payload->'agent_ids' FROM project_events "
            "WHERE project_id = %s AND type = 'conversation.team.updated'",
            (project["id"],),
        )
        assert event[-1][0] == [agents["milo"], agents["nova"]]

        cross = client.put(
            f"/api/conversations/{conversation['id']}/team",
            headers=headers,
            json={"agent_ids": [other_agents["nova"]]},
        )
        assert cross.status_code == 422
        assert cross.json()["error"]["code"] == "invalid_agent"
        # Failed replacement must not change the existing team.
        unchanged = client.get(
            f"/api/conversations/{conversation['id']}/team", headers=headers
        ).json()
        assert [item["key"] for item in unchanged["items"]] == ["milo", "nova"]

        only_milo = client.put(
            f"/api/conversations/{conversation['id']}/team",
            headers=headers,
            json={"agent_ids": []},
        )
        assert only_milo.status_code == 200
        assert [item["key"] for item in only_milo.json()["items"]] == ["milo"]

        other_headers = bootstrap_owner(client)
        assert (
            client.get(
                f"/api/conversations/{conversation['id']}/team", headers=other_headers
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/api/conversations/{conversation['id']}/team",
                headers=other_headers,
                json={"agent_ids": [agents["milo"]]},
            ).status_code
            == 404
        )
        assert other_project["id"] != project["id"]


def test_home_messages_reuse_queue_and_create_main_conversation(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        bootstrap_body, cookie_pair = bootstrap_cookie(client)
        headers = owner_headers(cookie_pair)
        default_project_id = bootstrap_body["default_project"]["id"]

        first = client.post(
            "/api/home/messages",
            headers=headers,
            json={"content": "  帮我做一个待办清单  "},
        )
        assert first.status_code == 202, first.text
        first_body = first.json()
        conversation_id = first_body["conversation_id"]
        message = first_body["message"]
        assert first_body["project_id"] == default_project_id
        assert message["queue_order"] == 1
        assert message["status"] == "queued"
        assert message["content"] == "帮我做一个待办清单"

        conversation = client.get(
            f"/api/conversations/{conversation_id}", headers=headers
        )
        assert conversation.status_code == 200
        body = conversation.json()
        assert body["title"] == "主聊天"
        assert [member["key"] for member in body["team"]] == [
            "milo",
            "nova",
            "pip",
            "scout",
        ]
        assert body["team"][0]["key"] == "milo"
        assert body["queued_count"] == 1
        assert event_count(provider_configured, default_project_id, "conversation.created") == 1
        assert event_count(provider_configured, default_project_id, "message.created") == 1

        second = client.post(
            "/api/home/messages",
            headers=headers,
            json={
                "content": "第二个",
                "conversation_id": conversation_id,
            },
        )
        assert second.status_code == 202, second.text
        assert second.json()["conversation_id"] == conversation_id
        assert second.json()["message"]["queue_order"] == 2
        assert query(
            provider_configured,
            "SELECT source, status, dedupe_key FROM inbox_events ORDER BY received_at",
        ) == [
            ("home", "received", f"chat:{message['id']}"),
            ("home", "received", f"chat:{second.json()['message']['id']}"),
        ]
        assert len(recorder.for_task("process_inbox")) == 2
        inbox_id = query(
            provider_configured,
            "SELECT id::text FROM inbox_events WHERE source_id = %s",
            (message["id"],),
        )[0][0]
        assert recorder.for_task("process_inbox")[0] == {"inbox_event_id": inbox_id}

        listed = client.get(
            f"/api/conversations/{conversation_id}/messages", headers=headers
        )
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [
            message["id"],
            second.json()["message"]["id"],
        ]
        assert event_count(provider_configured, default_project_id, "conversation.created") == 1


def test_message_content_limit_is_32000(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])

        at_limit = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "x" * 32000},
        )
        assert at_limit.status_code == 202, at_limit.text
        assert len(at_limit.json()["content"]) == 32000

        over = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "x" * 32001},
        )
        assert over.status_code == 422
        assert over.json()["error"]["code"] == "message_too_long"


def test_messages_queue_order_limits_and_attachments(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])

        first = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "  第一条  "},
        )
        assert first.status_code == 202, first.text
        first_message = first.json()
        assert first_message["role"] == "user"
        assert first_message["status"] == "queued"
        assert first_message["queue_order"] == 1
        assert first_message["content"] == "第一条"
        assert first_message["attachments"] == []
        assert event_count(provider_configured, project["id"], "message.created") == 1
        inbox = query(
            provider_configured,
            "SELECT source, source_id, dedupe_key, status FROM inbox_events "
            "WHERE project_id = %s",
            (project["id"],),
        )
        assert inbox == [("chat", first_message["id"], f"chat:{first_message['id']}", "received")]
        assert len(recorder.for_task("process_inbox")) == 1

        second = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "第二条"},
        )
        assert second.status_code == 202
        assert second.json()["queue_order"] == 2

        for payload in (
            {"content": "   "},
            {"content": "x" * 32001},
        ):
            bad = client.post(
                f"/api/conversations/{conversation['id']}/messages",
                headers=headers,
                json=payload,
            )
            assert bad.status_code == 422, payload
        assert (
            client.post(
                f"/api/conversations/{conversation['id']}/messages",
                headers=headers,
                json={"content": "   "},
            ).json()["error"]["code"]
            == "empty_message"
        )
        assert (
            client.post(
                f"/api/conversations/{conversation['id']}/messages",
                headers=headers,
                json={"content": "x" * 32001},
            ).json()["error"]["code"]
            == "message_too_long"
        )

        ready_asset = insert_asset(provider_configured, project["id"])
        pending_asset = insert_asset(provider_configured, project["id"], status="pending")
        archived_asset = insert_asset(provider_configured, project["id"], archived=True)
        other_project, _ = create_project(
            client, headers, provider_configured, name="附件其他项目"
        )
        foreign_asset = insert_asset(provider_configured, other_project["id"])
        extra_assets = [
            insert_asset(provider_configured, project["id"], filename=f"p{i}.png")
            for i in range(4)
        ]
        before_counts = query(
            provider_configured,
            "SELECT (SELECT count(*) FROM messages), (SELECT count(*) FROM inbox_events), "
            "(SELECT count(*) FROM project_events)",
        )[0]

        for attachment_ids, expected_status, expected_code in (
            ([ready_asset, ready_asset], 422, "invalid_attachment"),
            ([*extra_assets, ready_asset], 422, "invalid_attachment"),
            ([pending_asset], 422, "invalid_attachment"),
            ([archived_asset], 422, "invalid_attachment"),
            ([foreign_asset], 404, "asset_not_found"),
            (["not-a-uuid"], 422, "invalid_attachment"),
        ):
            bad = client.post(
                f"/api/conversations/{conversation['id']}/messages",
                headers=headers,
                json={"content": "附件失败", "attachment_ids": attachment_ids},
            )
            assert bad.status_code == expected_status, attachment_ids
            assert bad.json()["error"]["code"] == expected_code
        after_counts = query(
            provider_configured,
            "SELECT (SELECT count(*) FROM messages), (SELECT count(*) FROM inbox_events), "
            "(SELECT count(*) FROM project_events)",
        )[0]
        assert after_counts == before_counts

        with_attachment = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "带附件", "attachment_ids": [ready_asset]},
        )
        assert with_attachment.status_code == 202, with_attachment.text
        attachment = with_attachment.json()["attachments"][0]
        assert attachment["asset_id"] == ready_asset
        assert attachment["position"] == 0
        assert attachment["kind"] == "image"
        assert attachment["width"] is None
        assert attachment["thumbnail_url"] == f"/api/assets/{ready_asset}/thumbnail"

        # Fill the queue to 20 (queued + processing) and verify 409.
        full_conversation = create_conversation(
            client, headers, project["id"], title="满队列"
        )
        for index in range(1, 21):
            status = "processing" if index == 20 else "queued"
            insert_message(
                provider_configured,
                project["id"],
                full_conversation["id"],
                status=status,
                queue_order=index,
            )
        full = client.post(
            f"/api/conversations/{full_conversation['id']}/messages",
            headers=headers,
            json={"content": "第21条"},
        )
        assert full.status_code == 409
        assert full.json()["error"]["code"] == "message_queue_full"
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (full_conversation["id"],),
        ) == [(20,)]
        # Completing one processing message frees a slot; next queue_order is max+1.
        execute(
            provider_configured,
            "UPDATE messages SET status = 'completed' WHERE conversation_id = %s "
            "AND queue_order = 20",
            (full_conversation["id"],),
        )
        allowed = client.post(
            f"/api/conversations/{full_conversation['id']}/messages",
            headers=headers,
            json={"content": "第21条"},
        )
        assert allowed.status_code == 202, allowed.text
        assert allowed.json()["queue_order"] == 21
        assert agents["milo"]


def test_editing_processing_message_is_rejected_without_touching_inbox_event(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, _agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        posted = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "原始文本"},
        )
        assert posted.status_code == 202, posted.text
        message_id = posted.json()["id"]
        assert query(
            provider_configured,
            "SELECT text FROM inbox_events WHERE source_id = %s",
            (message_id,),
        ) == [("原始文本",)]

        execute(
            provider_configured,
            "UPDATE messages SET status = 'processing' WHERE id = %s",
            (message_id,),
        )
        rejected = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"content": "不该生效"},
        )
        assert rejected.status_code == 409
        assert rejected.json()["error"]["code"] == "message_not_editable"
        assert query(
            provider_configured,
            "SELECT content FROM messages WHERE id = %s",
            (message_id,),
        ) == [("原始文本",)]
        assert query(
            provider_configured,
            "SELECT text FROM inbox_events WHERE source_id = %s",
            (message_id,),
        ) == [("原始文本",)]


def test_message_patch_delete_and_list_pagination(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        asset = insert_asset(provider_configured, project["id"])

        posted = client.post(
            f"/api/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": "原始内容"},
        )
        assert posted.status_code == 202
        message_id = posted.json()["id"]

        patched = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"content": " 修改后 ", "attachment_ids": [asset]},
        )
        assert patched.status_code == 200, patched.text
        patched_body = patched.json()
        assert patched_body["content"] == "修改后"
        assert [item["asset_id"] for item in patched_body["attachments"]] == [asset]
        assert event_count(provider_configured, project["id"], "message.updated") == 1
        inbox_rows = query(
            provider_configured,
            "SELECT text, payload FROM inbox_events WHERE source_id = %s",
            (message_id,),
        )
        assert len(inbox_rows) == 1
        assert inbox_rows[0][0] == "修改后"
        assert inbox_rows[0][1]["attachment_ids"] == [asset]

        cleared = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"attachment_ids": []},
        )
        assert cleared.status_code == 200
        assert cleared.json()["attachments"] == []
        assert cleared.json()["content"] == "修改后"
        inbox_after_clear = query(
            provider_configured,
            "SELECT text, payload FROM inbox_events WHERE source_id = %s",
            (message_id,),
        )[0]
        assert inbox_after_clear[0] == "修改后"
        assert inbox_after_clear[1]["attachment_ids"] == []

        bad_edit = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"content": "   "},
        )
        assert bad_edit.status_code == 422
        assert bad_edit.json()["error"]["code"] == "empty_message"
        bad_attachment = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"attachment_ids": ["00000000-0000-0000-0000-000000000000"]},
        )
        assert bad_attachment.status_code == 404
        assert bad_attachment.json()["error"]["code"] == "asset_not_found"

        # Processing / cancelled messages are not editable; bot messages are 403.
        execute(
            provider_configured,
            "UPDATE messages SET status = 'processing' WHERE id = %s",
            (message_id,),
        )
        not_editable = client.patch(
            f"/api/messages/{message_id}",
            headers=headers,
            json={"content": "晚了"},
        )
        assert not_editable.status_code == 409
        assert not_editable.json()["error"]["code"] == "message_not_editable"
        not_cancellable = client.delete(
            f"/api/messages/{message_id}", headers=headers
        )
        assert not_cancellable.status_code == 409
        assert not_cancellable.json()["error"]["code"] == "message_not_cancellable"

        bot_id = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="bot",
            status="completed",
            queue_order=0,
            content="bot reply",
        )
        bot_edit = client.patch(
            f"/api/messages/{bot_id}", headers=headers, json={"content": "改 bot"}
        )
        assert bot_edit.status_code == 403
        assert bot_edit.json()["error"]["code"] == "forbidden"
        bot_delete = client.delete(f"/api/messages/{bot_id}", headers=headers)
        assert bot_delete.status_code == 403
        assert bot_delete.json()["error"]["code"] == "forbidden"
        system_id = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="system",
            status="completed",
            queue_order=0,
            content="system notice",
        )
        assert (
            client.patch(
                f"/api/messages/{system_id}", headers=headers, json={"content": "x"}
            ).status_code
            == 403
        )

        # Cancel a queued message; repeat is idempotent.
        queued_id = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            status="queued",
            queue_order=5,
            content="可取消",
        )
        cancelled = client.delete(f"/api/messages/{queued_id}", headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json() == {"id": queued_id, "status": "cancelled"}
        repeated = client.delete(f"/api/messages/{queued_id}", headers=headers)
        assert repeated.status_code == 200
        assert repeated.json() == {"id": queued_id, "status": "cancelled"}
        assert query(
            provider_configured,
            "SELECT status FROM messages WHERE id = %s",
            (queued_id,),
        ) == [("cancelled",)]
        assert (
            client.patch(
                f"/api/messages/{queued_id}", headers=headers, json={"content": "x"}
            ).status_code
            == 409
        )

        # Message list: chronological order, bot included, status filter, cursor.
        list_conversation = create_conversation(
            client, headers, project["id"], title="列表会话"
        )
        message_ids = []
        for index in range(3):
            response = client.post(
                f"/api/conversations/{list_conversation['id']}/messages",
                headers=headers,
                json={"content": f"m{index + 1}"},
            )
            assert response.status_code == 202
            message_ids.append(response.json()["id"])
        bot_later = insert_message(
            provider_configured,
            project["id"],
            list_conversation["id"],
            role="bot",
            status="completed",
            queue_order=0,
            content="reply",
        )
        execute(
            provider_configured,
            "UPDATE messages SET created_at = now() + interval '5 seconds' WHERE id = %s",
            (bot_later,),
        )

        listed = client.get(
            f"/api/conversations/{list_conversation['id']}/messages?limit=50",
            headers=headers,
        )
        assert listed.status_code == 200
        listed_body = listed.json()
        assert [item["id"] for item in listed_body["items"]] == [*message_ids, bot_later]
        assert listed_body["next_cursor"] is None
        assert listed_body["items"][-1]["role"] == "bot"
        assert listed_body["items"][-1]["status"] == "completed"

        only_queued = client.get(
            f"/api/conversations/{list_conversation['id']}/messages?status=queued",
            headers=headers,
        )
        assert [item["id"] for item in only_queued.json()["items"]] == message_ids

        page_one = client.get(
            f"/api/conversations/{list_conversation['id']}/messages?limit=2",
            headers=headers,
        )
        assert page_one.status_code == 200
        page_one_body = page_one.json()
        assert [item["id"] for item in page_one_body["items"]] == [
            message_ids[2],
            bot_later,
        ]
        assert page_one_body["next_cursor"] is not None
        page_two = client.get(
            f"/api/conversations/{list_conversation['id']}/messages"
            f"?limit=2&cursor={page_one_body['next_cursor']}",
            headers=headers,
        )
        assert page_two.status_code == 200
        assert [item["id"] for item in page_two.json()["items"]] == message_ids[:2]
        assert page_two.json()["next_cursor"] is None

        bad_status = client.get(
            f"/api/conversations/{list_conversation['id']}/messages?status=bogus",
            headers=headers,
        )
        assert bad_status.status_code == 422
        other_headers = bootstrap_owner(client)
        assert (
            client.get(
                f"/api/conversations/{list_conversation['id']}/messages",
                headers=other_headers,
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/messages/{message_ids[0]}",
                headers=other_headers,
                json={"content": "x"},
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"/api/messages/{message_ids[0]}", headers=other_headers
            ).status_code
            == 404
        )
        assert agents["milo"]


def test_message_idempotency_key(provider_configured: str, monkeypatch) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])
        url = f"/api/conversations/{conversation['id']}/messages"
        idem_headers = {**headers, "Idempotency-Key": "idem-key-1"}

        first = client.post(url, headers=idem_headers, json={"content": "幂等消息"})
        assert first.status_code == 202, first.text
        first_id = first.json()["id"]
        assert event_count(provider_configured, project["id"], "message.created") == 1

        replay = client.post(url, headers=idem_headers, json={"content": "幂等消息"})
        assert replay.status_code == 202
        assert replay.json()["id"] == first_id
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (conversation["id"],),
        ) == [(1,)]
        assert query(
            provider_configured,
            "SELECT count(*) FROM inbox_events WHERE project_id = %s",
            (project["id"],),
        ) == [(1,)]
        assert event_count(provider_configured, project["id"], "message.created") == 1
        assert len(recorder.for_task("process_inbox")) == 1

        # Same key + different payload is a conflict (docs/api/12).
        different_payload = client.post(
            url, headers=idem_headers, json={"content": "不同内容"}
        )
        assert different_payload.status_code == 409
        assert different_payload.json()["error"]["code"] == (
            "idempotency_key_conflict"
        )
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (conversation["id"],),
        ) == [(1,)]

        different_key = client.post(
            url,
            headers={**headers, "Idempotency-Key": "idem-key-2"},
            json={"content": "幂等消息"},
        )
        assert different_key.status_code == 202
        assert different_key.json()["id"] != first_id
        assert len(recorder.for_task("process_inbox")) == 2
        assert query(
            provider_configured,
            "SELECT count(*) FROM messages WHERE conversation_id = %s",
            (conversation["id"],),
        ) == [(2,)]

        too_long = client.post(
            url,
            headers={**headers, "Idempotency-Key": "k" * 129},
            json={"content": "超长 key"},
        )
        assert too_long.status_code == 422
        assert too_long.json()["error"]["code"] == "validation_error"

        # Expired idempotency records create a new message.
        execute(
            provider_configured,
            "UPDATE idempotency_keys SET created_at = now() - interval '25 hours' "
            "WHERE key = 'idem-key-1'",
        )
        after_expiry = client.post(url, headers=idem_headers, json={"content": "幂等消息"})
        assert after_expiry.status_code == 202
        assert after_expiry.json()["id"] != first_id
        assert len(recorder.for_task("process_inbox")) == 3
        assert agents["milo"]


def test_stop_conversation_idempotency_and_state(
    provider_configured: str,
    monkeypatch,
) -> None:
    recorder = QueueRecorder()
    install_recorder(monkeypatch, recorder)
    with TestClient(create_app()) as client:
        headers = bootstrap_owner(client)
        project, agents = create_project(client, headers, provider_configured)
        conversation = create_conversation(client, headers, project["id"])

        published_version = insert_version(
            provider_configured, project["id"], number=1, status="verified", branch="main"
        )
        head_version = insert_version(
            provider_configured, project["id"], number=2, status="verified", branch="main"
        )
        execute(
            provider_configured,
            "UPDATE projects SET published_version_id = %s, head_version_id = %s WHERE id = %s",
            (published_version, head_version, project["id"]),
        )
        execute(
            provider_configured,
            "UPDATE conversations SET current_version_id = %s, current_branch = 'main' "
            "WHERE id = %s",
            (head_version, conversation["id"]),
        )

        # No active ticket -> 200 stopped:false.
        idle = client.post(
            f"/api/conversations/{conversation['id']}/stop", headers=headers
        )
        assert idle.status_code == 200
        assert idle.json() == {
            "stopped": False,
            "ticket_id": None,
            "cancelled_message_ids": [],
            "preserved_draft_version_id": None,
        }
        assert recorder.for_task("cancel_ticket") == []

        ticket_id = insert_ticket(
            provider_configured,
            project["id"],
            conversation_id=conversation["id"],
            stage="working",
        )
        draft_version = insert_version(
            provider_configured,
            project["id"],
            number=3,
            status="draft",
            branch="main",
            ticket_id=ticket_id,
            conversation_id=conversation["id"],
        )
        request_id = insert_request(
            provider_configured,
            project["id"],
            kind="approval",
            card_id=None,
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )
        request_card = insert_card(
            provider_configured,
            project["id"],
            kind="approval",
            state="pending",
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
            request_id=request_id,
        )
        execute(
            provider_configured,
            "UPDATE requests SET card_id = %s WHERE id = %s",
            (request_card, request_id),
        )
        extra_card = insert_card(
            provider_configured,
            project["id"],
            kind="preview",
            state="pending",
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )
        completed_card = insert_card(
            provider_configured,
            project["id"],
            kind="preview",
            state="completed",
            conversation_id=conversation["id"],
            ticket_id=ticket_id,
        )

        queued_one = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="user",
            status="queued",
            queue_order=1,
            content="queued 1",
        )
        queued_two = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="user",
            status="queued",
            queue_order=2,
            content="queued 2",
        )
        processing = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="user",
            status="processing",
            queue_order=3,
            content="processing",
        )
        completed_message = insert_message(
            provider_configured,
            project["id"],
            conversation["id"],
            role="user",
            status="completed",
            queue_order=4,
            content="done",
        )

        stopped = client.post(
            f"/api/conversations/{conversation['id']}/stop", headers=headers
        )
        assert stopped.status_code == 202, stopped.text
        body = stopped.json()
        assert body["stopped"] is True
        assert body["ticket_id"] == ticket_id
        assert body["cancelled_message_ids"] == [queued_one, queued_two]
        assert body["preserved_draft_version_id"] == draft_version

        ticket_row = query(
            provider_configured,
            "SELECT cancel_requested_at FROM tickets WHERE id = %s",
            (ticket_id,),
        )[0][0]
        assert ticket_row is not None
        assert query(
            provider_configured, "SELECT status FROM requests WHERE id = %s", (request_id,)
        ) == [("cancelled",)]
        assert query(
            provider_configured,
            "SELECT state FROM cards WHERE id = %s",
            (request_card,),
        ) == [("cancelled",)]
        assert query(
            provider_configured, "SELECT state FROM cards WHERE id = %s", (extra_card,)
        ) == [("cancelled",)]
        assert query(
            provider_configured,
            "SELECT state FROM cards WHERE id = %s",
            (completed_card,),
        ) == [("completed",)]
        assert query(
            provider_configured,
            "SELECT id::text, status FROM messages WHERE conversation_id = %s "
            "ORDER BY queue_order",
            (conversation["id"],),
        ) == [
            (queued_one, "cancelled"),
            (queued_two, "cancelled"),
            (processing, "processing"),
            (completed_message, "completed"),
        ]
        assert event_count(provider_configured, project["id"], "ticket.updated") == 1
        assert event_count(provider_configured, project["id"], "request.updated") == 1
        assert event_count(provider_configured, project["id"], "card.updated") == 2
        assert event_count(provider_configured, project["id"], "message.updated") == 2
        assert recorder.for_task("cancel_ticket") == [
            {
                "ticket_id": ticket_id,
                "project_id": project["id"],
                "conversation_id": conversation["id"],
            }
        ]

        # Pointers unchanged.
        project_row = query(
            provider_configured,
            "SELECT published_version_id::text, head_version_id::text FROM projects "
            "WHERE id = %s",
            (project["id"],),
        )[0]
        assert project_row == (published_version, head_version)
        assert query(
            provider_configured,
            "SELECT current_version_id::text FROM conversations WHERE id = %s",
            (conversation["id"],),
        ) == [(head_version,)]

        # Idempotent repeat returns 202, does not re-defer or duplicate events.
        repeated = client.post(
            f"/api/conversations/{conversation['id']}/stop", headers=headers
        )
        assert repeated.status_code == 202
        repeated_body = repeated.json()
        assert repeated_body["stopped"] is True
        assert repeated_body["ticket_id"] == ticket_id
        assert repeated_body["cancelled_message_ids"] == []
        assert repeated_body["preserved_draft_version_id"] == draft_version
        assert query(
            provider_configured,
            "SELECT cancel_requested_at FROM tickets WHERE id = %s",
            (ticket_id,),
        )[0][0] == ticket_row
        assert event_count(provider_configured, project["id"], "ticket.updated") == 1
        assert len(recorder.for_task("cancel_ticket")) == 1

        # cancel_queued=false preserves queued messages.
        preserve_conversation = create_conversation(
            client, headers, project["id"], title="保留队列"
        )
        preserve_ticket = insert_ticket(
            provider_configured,
            project["id"],
            conversation_id=preserve_conversation["id"],
            stage="awaiting_answer",
        )
        preserved_message = insert_message(
            provider_configured,
            project["id"],
            preserve_conversation["id"],
            status="queued",
            queue_order=1,
            content="保留",
        )
        preserved = client.post(
            f"/api/conversations/{preserve_conversation['id']}/stop",
            headers=headers,
            json={"cancel_queued": False},
        )
        assert preserved.status_code == 202, preserved.text
        assert preserved.json()["stopped"] is True
        assert preserved.json()["ticket_id"] == preserve_ticket
        assert preserved.json()["cancelled_message_ids"] == []
        assert query(
            provider_configured,
            "SELECT status FROM messages WHERE id = %s",
            (preserved_message,),
        ) == [("queued",)]
        assert query(
            provider_configured,
            "SELECT cancel_requested_at IS NOT NULL FROM tickets WHERE id = %s",
            (preserve_ticket,),
        ) == [(True,)]

        other_headers = bootstrap_owner(client)
        assert (
            client.post(
                f"/api/conversations/{conversation['id']}/stop", headers=other_headers
            ).status_code
            == 404
        )
        assert agents["milo"]
