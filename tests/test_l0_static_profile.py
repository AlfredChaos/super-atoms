# ruff: noqa: RUF001 - Chinese test fixtures keep their native punctuation.
"""CAP-4 (#162) L0 pure-static profile: profile, Pip, Nova/starter rules."""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent_runtime.prompts import (
    build_nova_instruction_prompt,
    build_pip_judge_prompt,
)
from app.agent_runtime.starter import starter_files, write_starter
from app.domain.pip import build_checklist, run_hard_rules
from app.domain.profile import (
    ACTIVE_PROFILE,
    DEFAULT_PROFILE_ID,
    PROFILES,
    ProfileValidationError,
    get_profile,
    load_profile,
    profile_for_files,
    profile_for_request_text,
    validate_profile,
)

ROOT = Path(__file__).resolve().parents[1]
L0_PROFILE_PATH = ROOT / "builder_sandbox" / "profiles" / "l0-static.json"


def _l0_files() -> dict[str, str]:
    return {
        "index.html": (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>待办清单</title><link rel="stylesheet" href="./styles.css"></head>'
            '<body><main><h1>待办清单</h1><p>localStorage 待办</p>'
            '<form id="todo-form"><input id="todo-input">'
            '<button type="submit">添加</button></form>'
            '<ul id="todo-list"></ul></main>'
            '<script type="module" src="./app.js"></script></body></html>'
        ),
        "styles.css": "body { font-family: sans-serif; }\n",
        "app.js": (
            "const KEY = 'todos'\n"
            "const items = JSON.parse(localStorage.getItem(KEY) || '[]')\n"
            "localStorage.setItem(KEY, JSON.stringify(items))\n"
        ),
    }


def _l0_artifact() -> dict:
    source = _l0_files()
    files = [
        {"path": "index.html", "encoding": "utf8", "content": source["index.html"]},
        {"path": "styles.css", "encoding": "utf8", "content": source["styles.css"]},
        {"path": "app.js", "encoding": "utf8", "content": source["app.js"]},
    ]
    total = sum(len(item["content"].encode("utf-8")) for item in files)
    return {"files": files, "file_count": len(files), "total_bytes": total}


def _l0_build() -> dict:
    return {"id": "b_l0", "status": "passed", "error": None, "duration_ms": 5}


def _l0_verify() -> dict:
    return {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "待办清单", "text_excerpt": "待办清单 添加"},
    }


def test_l0_profile_loads_and_drives_consumers() -> None:
    l0 = get_profile("l0-static")
    assert l0 == load_profile(L0_PROFILE_PATH)
    assert l0["tier"] == "L0"
    assert l0["status"] == "implemented"
    assert l0["runtime"] == "static"
    assert l0["entry"] == "index.html"
    assert l0["build"] == {
        "kind": "static",
        "output_dir": "dist",
        "required_output": ["dist/index.html"],
    }
    assert l0["deps"] == {"version_policy": "semver-only", "allow": []}
    assert l0["offline_cache"] == {}
    assert l0["acceptance"]["static"]["required_files"] == ["index.html"]
    assert l0["acceptance"]["static"]["sdk_script_in_index"] is False
    assert l0["acceptance"]["static"]["atomsdb_calls_required"] is False
    assert {"l0-static", "l1-react-vite-ts"} <= set(PROFILES)
    assert DEFAULT_PROFILE_ID == "l1-react-vite-ts"
    assert ACTIVE_PROFILE["id"] == "l1-react-vite-ts"
    assert ACTIVE_PROFILE["build"]["kind"] == "vite"


def test_l0_profile_validation_rejects_inconsistent_configs() -> None:
    base = copy.deepcopy(get_profile("l0-static"))
    cases = [
        (lambda p: p["build"].__setitem__("kind", "wasm"), "profile.build.kind"),
        (lambda p: p["build"].__setitem__("command", "echo hi"), "unknown field"),
        (
            lambda p: p["deps"]["allow"].append({"name": "react", "range": "^19.3.1"}),
            "empty for static",
        ),
        (
            lambda p: p["offline_cache"].__setitem__("react", "19.3.1"),
            "empty for static",
        ),
        (
            lambda p: p["acceptance"]["static"].__setitem__(
                "required_files", ["index.html", "package.json"]
            ),
            "must not include package.json",
        ),
        (
            lambda p: p["build"].__setitem__("required_output", ["dist/app.html"]),
            "must include dist/index.html",
        ),
    ]
    for mutate, fragment in cases:
        candidate = copy.deepcopy(base)
        mutate(candidate)
        with pytest.raises(ProfileValidationError) as exc:
            validate_profile(candidate)
        assert fragment in str(exc.value), (fragment, str(exc.value))


def test_profile_for_files_and_request_text() -> None:
    l1_files = starter_files()
    assert profile_for_files(l1_files)["id"] == "l1-react-vite-ts"
    assert profile_for_files(_l0_files())["id"] == "l0-static"
    # TS/React leftovers are still L1 so legacy missing-manifest errors stay.
    assert (
        profile_for_files({"index.html": "<html>", "src/App.tsx": "x"})["id"]
        == "l1-react-vite-ts"
    )
    assert profile_for_files({})["id"] == "l1-react-vite-ts"

    assert profile_for_request_text("用纯 HTML/CSS/JS 做一个待办清单")["id"] == "l0-static"
    assert profile_for_request_text("用 localStorage 做一个待办清单")["id"] == "l0-static"
    assert (
        profile_for_request_text("用 React 和 localStorage 做待办清单")["id"]
        == "l1-react-vite-ts"
    )
    assert profile_for_request_text("做一个待办清单网页")["id"] == "l1-react-vite-ts"
    assert profile_for_request_text(None)["id"] == "l1-react-vite-ts"


def test_profile_id_for_ticket_never_sniffs_draft_files() -> None:
    """Explicit mandate wins, then persisted pipeline profile; never draft files."""
    from app.worker.version_pipeline import profile_id_for_ticket

    explicit = SimpleNamespace(mandate={"profile_id": "l0-static"})
    assert profile_id_for_ticket(explicit, {"profile_id": "l1-react-vite-ts"}) == "l0-static"

    ticket = SimpleNamespace(mandate={})
    assert profile_id_for_ticket(ticket, {"profile_id": "l0-static"}) == "l0-static"
    assert profile_id_for_ticket(ticket, {"profile_id": "l1-react-vite-ts"}) == "l1-react-vite-ts"

    # Invalid persisted ids fall back to the L1 default; files are never consulted.
    assert profile_id_for_ticket(ticket, {"profile_id": "nope"}) == "l1-react-vite-ts"
    assert profile_id_for_ticket(ticket, {}) == "l1-react-vite-ts"


def test_l0_starter_files_have_no_npm_or_react(tmp_path: Path) -> None:
    files = starter_files("l0-static")
    assert set(files) == {"index.html", "styles.css", "app.js"}
    for path in ("package.json", "vite.config.ts", "tsconfig.json", "src/App.tsx"):
        assert path not in files
    assert "./styles.css" in files["index.html"]
    assert "./app.js" in files["index.html"]
    assert "/sdk.js" in files["index.html"]
    assert any(token in files["app.js"] for token in ("localStorage", "atomsdb"))
    for content in files.values():
        assert "http://" not in content and "https://" not in content

    l1_files = starter_files()
    assert "package.json" in l1_files
    assert "src/App.tsx" in l1_files
    assert l1_files["index.html"] != files["index.html"]

    root = tmp_path / "l0-draft"
    written = write_starter(root, profile_id="l0-static")
    assert set(written) == set(files)
    assert not (root / "package.json").exists()
    assert (root / "app.js").read_text(encoding="utf-8") == files["app.js"]


def test_l0_pip_hard_rules_accept_static_todo() -> None:
    files = _l0_files()
    hard = run_hard_rules(
        files=files,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
    )
    assert hard["passed"] is True, hard["failures"]
    hc = hard["hard_checks"]
    for key in (
        "manifest_ok",
        "paths_ok",
        "source_limits_ok",
        "limits_ok",
        "build_passed",
        "artifact_ok",
        "dist_ok",
        "page_ok",
        "sdk_script_ok",
        "atomsdb_ok",
        "all_passed",
    ):
        assert hc[key] is True, key
    assert len(hard["checks"]) == 6
    assert all(item["result"] == "pass" for item in hard["checks"])
    assert any("L0" in item for item in hard["evidence"])

    explicit = run_hard_rules(
        files=files,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
        profile_id="l0-static",
    )
    assert explicit["passed"] is True
    assert explicit["checks"][0]["item"].startswith("static：")


def test_l0_pip_rejects_missing_index_and_package_json_in_chinese() -> None:
    files = _l0_files()
    del files["index.html"]
    hard = run_hard_rules(
        files=files, build=_l0_build(), artifact=_l0_artifact(), verify=_l0_verify()
    )
    assert hard["passed"] is False
    assert hard["hard_checks"]["manifest_ok"] is False
    joined = " ".join(hard["failures"])
    assert "根目录 index.html" in joined
    assert "相对路径" in joined

    files = {**_l0_files(), "package.json": "{}"}
    hard = run_hard_rules(
        files=files,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
        profile_id="l0-static",
    )
    assert hard["passed"] is False
    assert hard["hard_checks"]["manifest_ok"] is False
    joined = " ".join(hard["failures"])
    assert "L0" in joined and "package.json" in joined and "不支持" in joined

    lock_only = {**_l0_files(), "package-lock.json": "{}"}
    hard = run_hard_rules(
        files=lock_only,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
    )
    assert hard["passed"] is False
    assert any("package-lock.json" in item for item in hard["failures"])


def test_l0_pip_rejects_backend_and_ssr_code_in_chinese() -> None:
    cases = [
        ({"server.py": "from fastapi import FastAPI\napp = FastAPI()\n"}, "server.py"),
        ({"requirements.txt": "fastapi==0.1\n"}, "requirements.txt"),
        ({"app.js": "const express = require('express')\nconst app = express()\n"}, "Express"),
        (
            {"app.js": "fetch('/api/todos').then((r) => r.json())\n"},
            "后端 API",
        ),
        (
            {"app.js": "export const getServerSideProps = async () => ({ props: {} })\n"},
            "SSR",
        ),
    ]
    for extra, label in cases:
        files = {**_l0_files(), **extra}
        hard = run_hard_rules(
            files=files,
            build=_l0_build(),
            artifact=_l0_artifact(),
            verify=_l0_verify(),
        )
        assert hard["passed"] is False, label
        assert hard["hard_checks"]["manifest_ok"] is False, label
        joined = " ".join(hard["failures"])
        assert "L0" in joined, (label, joined)
        assert label in joined or "后端" in joined or "服务端" in joined, (label, joined)
        assert "更高档位" in joined or "不支持" in joined, (label, joined)


def test_l0_pip_limits_and_paths_are_actionable_chinese() -> None:
    many = _l0_files()
    for index in range(200):
        many[f"styles/f{index}.css"] = "body{}"
    hard = run_hard_rules(
        files=many,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
        profile_id="l0-static",
    )
    assert hard["hard_checks"]["source_limits_ok"] is False
    assert any(
        "文件数" in item and "超过上限" in item and "请删除" in item
        for item in hard["failures"]
    )

    bad_path = {**_l0_files(), "../evil.js": "x"}
    hard = run_hard_rules(
        files=bad_path,
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=_l0_verify(),
    )
    assert hard["hard_checks"]["paths_ok"] is False
    joined = " ".join(hard["failures"])
    assert "非法路径" in joined and "规范化相对路径" in joined

    empty_dom = _l0_verify()
    empty_dom["dom"] = {"title": "", "text_excerpt": ""}
    hard = run_hard_rules(
        files=_l0_files(),
        build=_l0_build(),
        artifact=_l0_artifact(),
        verify=empty_dom,
    )
    assert hard["hard_checks"]["page_ok"] is False
    joined = " ".join(hard["failures"])
    assert "DOM 标题或正文为空" in joined and "index.html" in joined


def test_l0_prompts_and_constraints_cover_static_rules() -> None:
    from app.worker.attempt import _nova_constraints

    l0_constraints = "\n".join(_nova_constraints(profile_id="l0-static"))
    for fragment in (
        "no npm",
        "package.json",
        "FastAPI",
        "server.py",
        "localStorage",
        "window.atomsdb",
        "/sdk.js",
        "backend",
        "SSR",
    ):
        assert fragment.lower() in l0_constraints.lower(), fragment
    feedback_constraints = "\n".join(
        _nova_constraints("build_failed: x", profile_id="l0-static")
    )
    assert "Previous attempt failed verification" in feedback_constraints

    l1_constraints = "\n".join(_nova_constraints())
    assert "React + Vite + TypeScript" in l1_constraints
    assert "allowed dependencies only" in l1_constraints

    l0_prompt = build_nova_instruction_prompt(
        task="做一个待办清单",
        acceptance=["添加待办"],
        starter_files=["index.html", "styles.css", "app.js"],
        constraints=["no npm"],
        profile_id="l0-static",
    )
    assert "L0 纯静态档位规则" in l0_prompt
    assert "纯静态 HTML/CSS/JS" in l0_prompt
    assert "package.json" in l0_prompt
    assert "localStorage" in l0_prompt
    assert "FastAPI" in l0_prompt

    l1_prompt = build_nova_instruction_prompt(task="做一个待办清单", constraints=["x"])
    assert "React + Vite + TypeScript" in l1_prompt
    assert "L0 纯静态档位规则" not in l1_prompt

    l0_profile = get_profile("l0-static")
    checklist = build_checklist(None, profile=l0_profile)
    assert 3 <= len(checklist) <= 5
    assert any("localStorage" in item for item in checklist)
    pip_prompt = build_pip_judge_prompt(
        checklist=checklist,
        hard_rule_results={},
        profile=l0_profile,
    )
    assert "l0-static" in pip_prompt
    assert "L0 纯静态档位" in pip_prompt
    assert "localStorage" in pip_prompt
