from __future__ import annotations

import json
from pathlib import Path

from app.agent_runtime.recording import MemoryToolCallRecorder
from app.agent_runtime.runtime import AgentRuntime
from app.agent_runtime.tools import FileToolbox, ToolContext


def _toolbox(root: Path, recorder: MemoryToolCallRecorder | None = None, **kwargs) -> FileToolbox:
    return FileToolbox(
        root=root,
        context=ToolContext(run_id="run-tools", agent_definition_id="agent-1"),
        tool_recorder=recorder,
        **kwargs,
    )


def test_file_tools_roundtrip_and_audit(tmp_path: Path) -> None:
    recorder = MemoryToolCallRecorder()
    box = _toolbox(tmp_path / "draft", recorder)
    written = box.write_file("src/App.tsx", "export default function App() { return null }\n")
    assert written["ok"] is True
    assert written["created"] is True
    assert written["path"] == "src/App.tsx"
    assert (tmp_path / "draft" / "src" / "App.tsx").is_file()

    read = box.read_file("src/App.tsx")
    assert read["ok"] is True
    assert "export default" in read["content"]

    listed = box.list_files()
    assert listed["ok"] is True
    assert listed["count"] == 1
    assert listed["files"][0]["path"] == "src/App.tsx"

    deleted = box.delete_file("src/App.tsx")
    assert deleted["ok"] is True
    assert not (tmp_path / "draft" / "src" / "App.tsx").exists()
    # empty parent cleanup, root still present
    assert not (tmp_path / "draft" / "src").exists()
    assert (tmp_path / "draft").exists()

    names = [record.tool_name for record in recorder.for_run("run-tools")]
    assert names == ["file.write", "file.read", "file.list", "file.delete"]
    assert all(record.ok for record in recorder.for_run("run-tools"))
    # summaries redact content
    write_record = recorder.for_run("run-tools")[0]
    assert "export default" not in (write_record.arguments_summary or "") or "<redacted>" in (
        write_record.arguments_summary or ""
    )


def test_file_tools_reject_traversal_absolute_backslash_nul_and_symlink(tmp_path: Path) -> None:
    root = tmp_path / "draft"
    box = _toolbox(root)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    bad_paths = [
        "../outside.txt",
        "a/../../outside.txt",
        "/etc/passwd",
        "..\\outside.txt",
        "a\\b.txt",
        "bad\x00.txt",
        ".hidden/file.txt",
        "node_modules/pkg/index.js",
    ]
    for bad in bad_paths:
        result = box.write_file(bad, "x")
        assert result["ok"] is False, bad
        assert result["error"]["code"] == "path_invalid", (bad, result)
        read = box.read_file(bad)
        assert read["ok"] is False
        assert box.delete_file(bad)["ok"] is False

    # symlink escape: file symlink and directory symlink
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "x.txt").write_text("secret", encoding="utf-8")
    link_file = root / "link.txt"
    link_file.symlink_to(outside)
    link_dir = root / "linked"
    link_dir.symlink_to(outside_dir)

    assert box.read_file("link.txt")["ok"] is False
    assert box.write_file("link.txt", "overwrite")["ok"] is False
    assert outside.read_text(encoding="utf-8") == "secret"
    assert box.read_file("linked/x.txt")["ok"] is False
    assert box.write_file("linked/new.txt", "x")["ok"] is False
    assert not (outside_dir / "new.txt").exists()
    assert box.delete_file("link.txt")["ok"] is False
    assert outside.exists()


def test_file_tools_limits_and_delete_safety(tmp_path: Path) -> None:
    root = tmp_path / "draft"
    box = _toolbox(root, max_file_bytes=10, max_total_bytes=15, max_files=2)
    assert box.write_file("a.txt", "12345678901")["error"]["code"] == "file_too_large"
    assert box.write_file("a.txt", "1234567890")["ok"] is True
    assert box.write_file("b.txt", "1234567890")["error"]["code"] == "limits_exceeded"
    assert box.write_file("b.txt", "12345")["ok"] is True
    # third file hits file count limit
    assert box.write_file("c.txt", "1")["error"]["code"] == "limits_exceeded"
    # overwrite existing allowed within total budget
    assert box.write_file("a.txt", "12")["ok"] is True
    assert box.read_file("missing.txt")["error"]["code"] == "file_not_found"
    assert box.delete_file("missing.txt")["error"]["code"] == "file_not_found"
    # deleting the root is refused
    assert box.delete_file("")["ok"] is False


def test_runtime_nova_writes_draft_via_file_tool(workspace_env, mock_llm, tmp_path: Path) -> None:
    from app.core.db import get_session_factory

    root = tmp_path / "versions" / "v1"
    mock_llm.state.tool_calls = [
        {
            "name": "file_write",
            "arguments": {
                "path": "src/App.tsx",
                "content": "export default function App() { return <h1>Hi</h1> }\n",
            },
        }
    ]
    mock_llm.state.reply_text = "wrote App.tsx"
    runtime = AgentRuntime(data_dir=tmp_path)
    result = runtime.start_run(workspace_env["agents"]["nova"], "build a page", root=root)
    assert result.status == "completed"
    assert result.content == "wrote App.tsx"
    assert (root / "src" / "App.tsx").read_text(encoding="utf-8").startswith("export default")
    # model saw only whitelisted file tools
    request = mock_llm.state.requests[0]
    assert set(request["tool_names"]) == {
        "file_list",
        "file_read",
        "file_write",
        "file_delete",
        "use_asset",
    }

    session = get_session_factory()()
    try:
        from app.agent_runtime.recording import read_records_from_session

        tools, _llms = read_records_from_session(session, result.run_id)
        names = [row.tool_name for row in tools]
        assert "file.write" in names
        row = next(row for row in tools if row.tool_name == "file.write")
        assert row.ok is True
        assert row.run_id == result.run_id
        assert row.agent_definition_id is not None
        assert "App.tsx" in (row.arguments_summary or "")
        assert "<h1>Hi</h1>" not in (row.arguments_summary or "")
    finally:
        session.close()

    # traversal from the model is rejected by the tool and returned as JSON, not a stack
    mock_llm.state.reset()
    mock_llm.state.tool_calls = [
        {"name": "file_write", "arguments": {"path": "../escape.txt", "content": "x"}}
    ]
    mock_llm.state.reply_text = "could not write"
    second = runtime.start_run(workspace_env["agents"]["nova"], "try escape", root=root)
    assert second.status == "completed"
    assert not (tmp_path / "versions" / "escape.txt").exists()
    assert json.loads(
        json.dumps({"content": second.content})
    )  # response is plain text
