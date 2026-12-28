"""W2-02: World Canvas API contract, optimistic locking and derived edges."""

from __future__ import annotations

import uuid

from api_helpers import bootstrap_cookie, owner_headers
from fastapi.testclient import TestClient
from s1_02_helpers import create_conversation
from s1_06_helpers import insert_artifact
from support import execute, query

from app.core.db import session_scope
from app.domain.tickets import create_system_problem_card
from app.main import create_app


def setup_project(client: TestClient, db_url: str) -> tuple[dict, dict[str, str], dict[str, str]]:
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    response = client.post("/api/projects", headers=headers, json={"name": "W2-02 canvas"})
    assert response.status_code == 201, response.text
    project = response.json()
    agents = dict(
        query(
            db_url,
            "SELECT key, id::text FROM agent_definitions "
            "WHERE project_id = %s AND is_template = false",
            (project["id"],),
        )
    )
    return project, headers, agents


def test_auto_projection_card_and_restored_version_nodes(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _agents = setup_project(client, provider_configured)
        pid = project["id"]
        base = f"/api/projects/{pid}/canvas"
        with session_scope() as session:
            card, created = create_system_problem_card(
                session,
                project_id=uuid.UUID(pid),
                conversation_id=None,
                ticket_id=None,
                title="系统问题",
                detail="detail",
            )
            assert created is True
            card_id = str(card.id)
        snapshot = client.get(base, headers=headers).json()
        card_nodes = [node for node in snapshot["nodes"] if node["item_type"] == "card"]
        assert len(card_nodes) == 1
        assert card_nodes[0]["ref_id"] == card_id
        assert card_nodes[0]["data"]["kind"] == "system_problem"
        rev = snapshot["revision"]
        deleted = client.delete(
            f"{base}/nodes/{card_nodes[0]['id']}?base_revision={rev}", headers=headers
        )
        assert deleted.status_code == 200
        assert (
            query(provider_configured, "SELECT count(*) FROM cards WHERE id = %s", (card_id,))[0][0]
            == 1
        )

        source_version = insert_version(provider_configured, pid, number=1)
        insert_artifact(provider_configured, pid, source_version)
        conversation = create_conversation(client, headers, pid)
        restored = client.post(
            f"/api/projects/{pid}/versions/{source_version}/restore",
            headers=headers,
            json={"conversation_id": conversation["id"]},
        )
        assert restored.status_code == 201, restored.text
        new_version_id = restored.json()["id"]
        snapshot_after = client.get(base, headers=headers).json()
        version_nodes = [
            node
            for node in snapshot_after["nodes"]
            if node["item_type"] == "version" and node["ref_id"] == new_version_id
        ]
        assert len(version_nodes) == 1
        preview_nodes = [node for node in snapshot_after["nodes"] if node["item_type"] == "preview"]
        assert len(preview_nodes) == 1
        assert preview_nodes[0]["ref_id"] == new_version_id
        edge_types = {edge["edge_type"] for edge in snapshot_after["edges"]}
        assert "preview_version" in edge_types


def insert_asset(
    db_url: str, project_id: str, *, kind: str = "image", status: str = "ready"
) -> str:
    return query(
        db_url,
        "INSERT INTO assets(id, project_id, kind, source, status, storage_key, "
        "original_filename, mime, bytes) "
        "VALUES (gen_random_uuid(), %s, %s, 'upload', %s, 'key', 'pic.png', 'image/png', 10) "
        "RETURNING id::text",
        (project_id, kind, status),
    )[0][0]


def insert_version(
    db_url: str,
    project_id: str,
    *,
    number: int,
    status: str = "verified",
    parent_version_id: str | None = None,
) -> str:
    return query(
        db_url,
        "INSERT INTO versions(project_id, number, status, branch, parent_version_id, summary, "
        "files, pages, verified_at) VALUES (%s, %s, %s, 'main', %s, %s, '{}'::jsonb, "
        "'[{\"path\":\"/\"}]'::jsonb, CASE WHEN %s = 'verified' THEN now() ELSE NULL END) "
        "RETURNING id::text",
        (project_id, number, status, parent_version_id, f"V{number}", status),
    )[0][0]


def insert_ticket(db_url: str, project_id: str, *, stage: str = "working") -> str:
    return query(
        db_url,
        "INSERT INTO tickets(project_id, source_type, stage, title) "
        "VALUES (%s, 'chat', %s, 't') RETURNING id::text",
        (project_id, stage),
    )[0][0]


def insert_card(db_url: str, project_id: str, *, ticket_id: str | None = None) -> str:
    return query(
        db_url,
        "INSERT INTO cards(project_id, ticket_id, kind, state, payload) "
        "VALUES (%s, %s, 'preview', 'pending', '{}'::jsonb) RETURNING id::text",
        (project_id, ticket_id),
    )[0][0]


def insert_assignment(db_url: str, project_id: str, ticket_id: str, agent_id: str) -> str:
    return query(
        db_url,
        "INSERT INTO assignments(project_id, ticket_id, agent_definition_id, worker, status) "
        "VALUES (%s, %s, %s, 'nova', 'running') RETURNING id::text",
        (project_id, ticket_id, agent_id),
    )[0][0]


def test_project_creates_four_bot_nodes_and_snapshot_defaults(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        project, headers, agents = setup_project(client, provider_configured)
        snapshot = client.get(f"/api/projects/{project['id']}/canvas", headers=headers)
        assert snapshot.status_code == 200, snapshot.text
        body = snapshot.json()
        assert body["project_id"] == project["id"]
        assert body["revision"] == 1
        assert body["viewport"] == {"x": 0, "y": 0, "zoom": 1}
        assert body["groups"] == []
        assert body["edges"] == []
        bot_nodes = [node for node in body["nodes"] if node["item_type"] == "bot"]
        assert len(bot_nodes) == 4
        assert {node["ref_id"] for node in bot_nodes} == set(agents.values())
        assert {node["data"]["agent_key"] for node in bot_nodes} == {
            "milo",
            "nova",
            "pip",
            "scout",
        }
        assert all(node["group_id"] is None for node in bot_nodes)

        _, other_cookie = bootstrap_cookie(client)
        other = owner_headers(other_cookie)
        cross = client.get(f"/api/projects/{project['id']}/canvas", headers=other)
        assert cross.status_code == 404
        assert client.get(f"/api/projects/{project['id']}/canvas").status_code == 401


def test_default_project_canvas_lazily_projects_four_bot_nodes_idempotently(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap_body, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        pid = bootstrap_body["default_project"]["id"]
        base = f"/api/projects/{pid}/canvas"

        assert query(
            provider_configured,
            "SELECT count(*) FROM agent_definitions "
            "WHERE project_id = %s AND is_template = false",
            (pid,),
        ) == [(0,)]

        first = client.get(base, headers=headers)
        assert first.status_code == 200, first.text
        first_body = first.json()
        agents = dict(
            query(
                provider_configured,
                "SELECT key, id::text FROM agent_definitions "
                "WHERE project_id = %s AND is_template = false",
                (pid,),
            )
        )
        assert set(agents) == {"milo", "nova", "pip", "scout"}
        bot_nodes = [node for node in first_body["nodes"] if node["item_type"] == "bot"]
        assert len(bot_nodes) == 4
        assert {node["ref_id"] for node in bot_nodes} == set(agents.values())
        assert {node["data"]["agent_key"] for node in bot_nodes} == set(agents)
        assert all(node["group_id"] is None for node in bot_nodes)
        assert len({node["id"] for node in bot_nodes}) == 4
        revision = first_body["revision"]

        second = client.get(base, headers=headers)
        assert second.status_code == 200, second.text
        second_body = second.json()
        assert second_body["revision"] == revision
        second_bots = [node for node in second_body["nodes"] if node["item_type"] == "bot"]
        assert [
            (node["id"], node["ref_id"], node["data"]["agent_key"]) for node in second_bots
        ] == [
            (node["id"], node["ref_id"], node["data"]["agent_key"]) for node in bot_nodes
        ]
        counts = query(
            provider_configured,
            "SELECT ref_id::text, count(*) FROM canvas_items "
            "WHERE project_id = %s AND item_type = 'bot' GROUP BY ref_id",
            (pid,),
        )
        assert len(counts) == 4
        assert all(count == 1 for _, count in counts)


def test_default_project_with_existing_agents_backfills_missing_bot_nodes(
    provider_configured: str,
) -> None:
    with TestClient(create_app()) as client:
        bootstrap_body, cookie = bootstrap_cookie(client)
        headers = owner_headers(cookie)
        pid = bootstrap_body["default_project"]["id"]

        agents = client.get(f"/api/projects/{pid}/agents", headers=headers)
        assert agents.status_code == 200, agents.text
        # Simulate a pre-fix default project: agents healed, bot projection never ran.
        execute(
            provider_configured,
            "DELETE FROM canvas_items WHERE project_id = %s AND item_type = 'bot'",
            (pid,),
        )
        assert query(
            provider_configured,
            "SELECT count(*) FROM canvas_items WHERE project_id = %s AND item_type = 'bot'",
            (pid,),
        ) == [(0,)]

        canvas = client.get(f"/api/projects/{pid}/canvas", headers=headers)
        assert canvas.status_code == 200, canvas.text
        bot_nodes = [node for node in canvas.json()["nodes"] if node["item_type"] == "bot"]
        assert len(bot_nodes) == 4
        assert {node["data"]["agent_key"] for node in bot_nodes} == {
            "milo",
            "nova",
            "pip",
            "scout",
        }
        assert {node["ref_id"] for node in bot_nodes} == {
            item["id"] for item in agents.json()["items"]
        }


def test_viewport_node_and_group_crud_with_revision_conflicts(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _agents = setup_project(client, provider_configured)
        pid = project["id"]
        base = f"/api/projects/{pid}/canvas"
        snapshot = client.get(base, headers=headers).json()
        rev = snapshot["revision"]

        # viewport validation + write + conflict
        assert (
            client.patch(
                f"{base}/viewport",
                headers=headers,
                json={"x": 0, "y": 0, "zoom": 9, "base_revision": rev},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"{base}/viewport",
                headers=headers,
                json={"x": 200000, "y": 0, "zoom": 1, "base_revision": rev},
            ).status_code
            == 422
        )
        viewport = client.patch(
            f"{base}/viewport",
            headers=headers,
            json={"x": 120, "y": -40, "zoom": 1.25, "base_revision": rev},
        )
        assert viewport.status_code == 200, viewport.text
        assert viewport.json() == {
            "revision": rev + 1,
            "viewport": {"x": 120.0, "y": -40.0, "zoom": 1.25},
        }
        stale = client.patch(
            f"{base}/viewport",
            headers=headers,
            json={"x": 0, "y": 0, "zoom": 1, "base_revision": rev},
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "canvas_revision_conflict"
        assert stale.json()["error"]["details"]["current_revision"] == rev + 1
        rev += 1

        # groups: create / validate / patch / conflict
        bad_label = client.post(
            f"{base}/groups",
            headers=headers,
            json={"label": "", "base_revision": rev},
        )
        assert bad_label.status_code == 422
        bad_size = client.post(
            f"{base}/groups",
            headers=headers,
            json={"label": "素材", "width": 20, "height": 100, "base_revision": rev},
        )
        assert bad_size.status_code == 422
        created_group = client.post(
            f"{base}/groups",
            headers=headers,
            json={
                "label": "素材",
                "x": 40,
                "y": 320,
                "width": 420,
                "height": 300,
                "z_index": 0,
                "base_revision": rev,
            },
        )
        assert created_group.status_code == 201, created_group.text
        group = created_group.json()["group"]
        assert created_group.json()["revision"] == rev + 1
        assert group["label"] == "素材"
        rev += 1
        assert (
            client.patch(
                f"{base}/groups/{group['id']}",
                headers=headers,
                json={"label": "主素材图", "base_revision": rev - 1},
            ).status_code
            == 409
        )
        patched_group = client.patch(
            f"{base}/groups/{group['id']}",
            headers=headers,
            json={"label": "主素材图", "x": 50, "base_revision": rev},
        )
        assert patched_group.status_code == 200
        assert patched_group.json()["group"]["label"] == "主素材图"
        assert patched_group.json()["revision"] == rev + 1
        rev += 1

        # nodes: create asset node, idempotent repost, patch, validations
        asset_id = insert_asset(provider_configured, pid)
        missing_group = client.post(
            f"{base}/nodes",
            headers=headers,
            json={
                "item_type": "asset",
                "ref_id": asset_id,
                "group_id": str(uuid.uuid4()),
                "base_revision": rev,
            },
        )
        assert missing_group.status_code == 404
        assert missing_group.json()["error"]["code"] == "canvas_group_not_found"
        signal = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "signal", "ref_id": asset_id, "base_revision": rev},
        )
        assert signal.status_code == 422
        assert signal.json()["error"]["code"] == "item_type_not_supported"
        bad_width = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "asset", "ref_id": asset_id, "width": 10, "base_revision": rev},
        )
        assert bad_width.status_code == 422
        foreign_asset = insert_asset(provider_configured, _other_project(client))
        foreign = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "asset", "ref_id": foreign_asset, "base_revision": rev},
        )
        assert foreign.status_code == 404
        assert foreign.json()["error"]["code"] == "asset_not_found"

        created_node = client.post(
            f"{base}/nodes",
            headers=headers,
            json={
                "item_type": "asset",
                "ref_id": asset_id,
                "x": 60,
                "y": 350,
                "width": 180,
                "height": 110,
                "z_index": 2,
                "group_id": group["id"],
                "data": {"label": "hero"},
                "base_revision": rev,
            },
        )
        assert created_node.status_code == 201, created_node.text
        node = created_node.json()["node"]
        assert created_node.json()["revision"] == rev + 1
        assert node["item_type"] == "asset"
        assert node["ref_id"] == asset_id
        assert node["group_id"] == group["id"]
        assert node["data"] == {"label": "hero"}
        rev += 1

        repost = client.post(
            f"{base}/nodes",
            headers=headers,
            json={
                "item_type": "asset",
                "ref_id": asset_id,
                "x": 999,
                "y": 999,
                "base_revision": rev,
            },
        )
        assert repost.status_code == 200
        assert repost.json()["revision"] == rev
        assert repost.json()["node"]["id"] == node["id"]
        assert repost.json()["node"]["x"] == 60.0

        stale_patch = client.patch(
            f"{base}/nodes/{node['id']}",
            headers=headers,
            json={"x": 100, "base_revision": rev - 1},
        )
        assert stale_patch.status_code == 409
        assert stale_patch.json()["error"]["code"] == "canvas_revision_conflict"
        empty_patch = client.patch(
            f"{base}/nodes/{node['id']}", headers=headers, json={"base_revision": rev}
        )
        assert empty_patch.status_code == 422
        patched = client.patch(
            f"{base}/nodes/{node['id']}",
            headers=headers,
            json={"x": 100, "group_id": None, "base_revision": rev},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["node"]["x"] == 100.0
        assert patched.json()["node"]["group_id"] is None
        assert patched.json()["revision"] == rev + 1
        rev += 1
        assert (
            client.patch(
                f"{base}/nodes/{node['id']}",
                headers=headers,
                json={"width": 10, "base_revision": rev},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"{base}/nodes/{uuid.uuid4()}",
                headers=headers,
                json={"x": 1, "base_revision": rev},
            ).json()["error"]["code"]
            == "canvas_node_not_found"
        )

        # delete group ungroups node without deleting node or asset
        group_delete_stale = client.delete(
            f"{base}/groups/{group['id']}?base_revision={rev - 1}", headers=headers
        )
        assert group_delete_stale.status_code == 409
        patched_to_group = client.patch(
            f"{base}/nodes/{node['id']}",
            headers=headers,
            json={"group_id": group["id"], "base_revision": rev},
        )
        assert patched_to_group.status_code == 200
        rev += 1
        deleted_group = client.delete(
            f"{base}/groups/{group['id']}?base_revision={rev}", headers=headers
        )
        assert deleted_group.status_code == 200, deleted_group.text
        assert deleted_group.json()["deleted_group_id"] == group["id"]
        assert deleted_group.json()["ungrouped_node_ids"] == [node["id"]]
        rev += 1
        snapshot = client.get(base, headers=headers).json()
        assert snapshot["groups"] == []
        remaining = next(item for item in snapshot["nodes"] if item["id"] == node["id"])
        assert remaining["group_id"] is None
        assert (
            query(provider_configured, "SELECT count(*) FROM assets WHERE id = %s", (asset_id,))[0][
                0
            ]
            == 1
        )

        # delete node only removes placement (not asset); can be re-placed
        stale_delete = client.delete(
            f"{base}/nodes/{node['id']}?base_revision={rev - 1}", headers=headers
        )
        assert stale_delete.status_code == 409
        deleted_node = client.delete(
            f"{base}/nodes/{node['id']}?base_revision={rev}", headers=headers
        )
        assert deleted_node.status_code == 200, deleted_node.text
        assert deleted_node.json()["deleted_node_id"] == node["id"]
        assert deleted_node.json()["revision"] == rev + 1
        rev += 1
        missing_node = client.delete(
            f"{base}/nodes/{node['id']}?base_revision={rev}", headers=headers
        )
        assert missing_node.status_code == 404
        assert missing_node.json()["error"]["code"] == "canvas_node_not_found"
        assert (
            query(provider_configured, "SELECT count(*) FROM assets WHERE id = %s", (asset_id,))[0][
                0
            ]
            == 1
        )
        replaced = client.post(
            f"{base}/nodes",
            headers=headers,
            json={
                "item_type": "asset",
                "ref_id": asset_id,
                "x": 60,
                "y": 350,
                "base_revision": rev,
            },
        )
        assert replaced.status_code == 201
        assert replaced.json()["node"]["id"] != node["id"]
        assert (
            query(provider_configured, "SELECT status FROM assets WHERE id = %s", (asset_id,))[0][0]
            == "ready"
        )

        canvas_events = query(
            provider_configured,
            "SELECT payload FROM project_events WHERE project_id = %s AND type = 'canvas.updated' "
            "ORDER BY seq ASC",
            (pid,),
        )
        assert canvas_events
        last = canvas_events[-1][0]
        assert isinstance(last["revision"], int)
        assert "changed" in last


def _other_project(client: TestClient) -> str:
    _, cookie = bootstrap_cookie(client)
    headers = owner_headers(cookie)
    resp = client.post("/api/projects", headers=headers, json={"name": "foreign"})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_preview_node_uniqueness_and_verified_requirement(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, _agents = setup_project(client, provider_configured)
        pid = project["id"]
        base = f"/api/projects/{pid}/canvas"
        v1 = insert_version(provider_configured, pid, number=1, status="verified")
        v2 = insert_version(provider_configured, pid, number=2, status="verified")
        draft = insert_version(provider_configured, pid, number=3, status="draft")
        rev = client.get(base, headers=headers).json()["revision"]
        not_verified = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "preview", "ref_id": draft, "base_revision": rev},
        )
        assert not_verified.status_code == 422
        assert not_verified.json()["error"]["code"] == "validation_error"

        first = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "preview", "ref_id": v1, "base_revision": rev},
        )
        assert first.status_code == 201, first.text
        node_id = first.json()["node"]["id"]
        assert first.json()["node"]["ref_id"] == v1
        rev += 1
        second = client.post(
            f"{base}/nodes",
            headers=headers,
            json={"item_type": "preview", "ref_id": v2, "base_revision": rev},
        )
        assert second.status_code == 200, second.text
        assert second.json()["node"]["id"] == node_id
        assert second.json()["node"]["ref_id"] == v2
        assert second.json()["revision"] == rev + 1
        preview_nodes = [
            node
            for node in client.get(base, headers=headers).json()["nodes"]
            if node["item_type"] == "preview"
        ]
        assert len(preview_nodes) == 1
        assert preview_nodes[0]["ref_id"] == v2
        assert (
            query(
                provider_configured,
                "SELECT count(*) FROM canvas_items WHERE project_id = %s AND item_type = 'preview'",
                (pid,),
            )[0][0]
            == 1
        )


def test_derived_edges_cover_all_p0_relations(provider_configured: str) -> None:
    with TestClient(create_app()) as client:
        project, headers, agents = setup_project(client, provider_configured)
        pid = project["id"]
        base = f"/api/projects/{pid}/canvas"
        v1 = insert_version(provider_configured, pid, number=1)
        v2 = insert_version(provider_configured, pid, number=2, parent_version_id=v1)
        ticket = insert_ticket(provider_configured, pid, stage="working")
        card = insert_card(provider_configured, pid, ticket_id=ticket)
        insert_assignment(provider_configured, pid, ticket, agents["nova"])
        asset_id = insert_asset(provider_configured, pid)
        execute(
            provider_configured,
            "INSERT INTO version_assets(version_id, asset_id, path, sha256) "
            "VALUES (%s, %s, 'public/assets/hero.png', 'abc')",
            (v2, asset_id),
        )
        rev = client.get(base, headers=headers).json()["revision"]
        for item_type, ref_id in (
            ("version", v1),
            ("version", v2),
            ("preview", v2),
            ("card", card),
            ("asset", asset_id),
        ):
            response = client.post(
                f"{base}/nodes",
                headers=headers,
                json={"item_type": item_type, "ref_id": ref_id, "base_revision": rev},
            )
            assert response.status_code in (200, 201), response.text
            rev = response.json()["revision"]

        snapshot = client.get(base, headers=headers).json()
        edges = {edge["edge_type"]: edge for edge in snapshot["edges"]}
        assert set(edges) == {
            "version_parent",
            "preview_version",
            "asset_version",
            "card_ticket",
            "bot_ticket",
        }
        assert all(edge["derived"] is True for edge in snapshot["edges"])
        assert edges["version_parent"]["id"] == f"e:version_parent:{v2}:{v1}"
        assert edges["version_parent"]["source"] == {"type": "version", "id": v2}
        assert edges["version_parent"]["target"] == {"type": "version", "id": v1}
        assert edges["preview_version"]["source"] == {"type": "preview", "id": v2}
        assert edges["preview_version"]["target"] == {"type": "version", "id": v2}
        assert edges["asset_version"]["source"] == {"type": "asset", "id": asset_id}
        assert edges["asset_version"]["target"] == {"type": "version", "id": v2}
        assert edges["asset_version"]["label"] == "用于 V2"
        assert edges["card_ticket"]["source"] == {"type": "card", "id": card}
        assert edges["card_ticket"]["target"] == {"type": "ticket", "id": ticket}
        assert edges["bot_ticket"]["source"] == {"type": "bot", "id": agents["nova"]}
        assert edges["bot_ticket"]["target"] == {"type": "ticket", "id": ticket}

        # Completed tickets drop bot_ticket; deleting nodes keeps derived edges.
        execute(provider_configured, "UPDATE tickets SET stage = 'done' WHERE id = %s", (ticket,))
        snapshot_after = client.get(base, headers=headers).json()
        assert "bot_ticket" not in {edge["edge_type"] for edge in snapshot_after["edges"]}
        # Nodes are derived-edge-free storage: canvas_items holds only placement.
        assert (
            query(
                provider_configured,
                "SELECT count(*) FROM canvas_items WHERE project_id = %s",
                (pid,),
            )[0][0]
            == 9
        )
        assert (
            query(
                provider_configured,
                "SELECT count(*) FROM information_schema.tables WHERE table_name = 'canvas_edges'",
            )[0][0]
            == 0
        )
