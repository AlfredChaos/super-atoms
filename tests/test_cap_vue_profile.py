# ruff: noqa: RUF001 - Chinese test assertions keep their native punctuation.
"""CAP-5 (#163) L1 Vue 3 profile: profile, starter, Pip and prompt wiring."""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import pytest

from app.agent_runtime.prompts import (
    build_nova_instruction_prompt,
    build_pip_judge_prompt,
)
from app.agent_runtime.starter import (
    VUE_STARTER_FILES,
    starter_files,
    validate_starter_dependencies,
    write_starter,
)
from app.domain.capability import route_request_capability
from app.domain.pip import build_checklist, parse_manifest, run_hard_rules
from app.domain.profile import (
    ACTIVE_PROFILE,
    DEFAULT_PROFILE_ID,
    PROFILE_PATH,
    PROFILES,
    VUE_PROFILE_ID,
    ProfileValidationError,
    get_profile,
    load_profile,
    profile_for_files,
    profile_for_request_text,
    specifier_covers,
    strip_negated_unsupported,
    validate_profile,
)
from app.worker.attempt import _nova_constraints


def _vue_files() -> dict[str, str]:
    files = starter_files(VUE_PROFILE_ID)
    files["src/App.vue"] = """<script setup lang="ts">
import { ref } from 'vue'

type Todo = { id: string; text: string; done: boolean }
const todos = ref<Todo[]>([])
async function persist() {
  await window.atomsdb.set('todos:list', todos.value)
  const rows = await window.atomsdb.list('todos:')
  return rows
}
void persist
</script>

<template>
  <main>
    <h1>任务清单</h1>
    <p>剩余任务</p>
  </main>
</template>
"""
    return files


def _vue_artifact() -> dict:
    files = [
        {
            "path": "index.html",
            "encoding": "utf8",
            "content": "<!doctype html><title>任务清单</title><div id='app'></div>",
        },
        {"path": "assets/index-abc.js", "encoding": "utf8", "content": "console.log('vue')"},
    ]
    return {
        "files": files,
        "file_count": len(files),
        "total_bytes": sum(len(item["content"].encode("utf-8")) for item in files),
    }


def _clean_build() -> dict:
    return {"status": "passed", "error": None, "duration_ms": 12}


def _clean_verify() -> dict:
    return {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "任务清单", "text_excerpt": "任务清单 剩余任务"},
    }


def test_vue_profile_loads_and_drives_consumers() -> None:
    vue = get_profile(VUE_PROFILE_ID)
    react = get_profile(DEFAULT_PROFILE_ID)
    assert vue == load_profile(PROFILE_PATH.parent / f"{VUE_PROFILE_ID}.json")
    assert vue["id"] == "l1-vue-vite-ts"
    assert vue["tier"] == "L1"
    assert vue["status"] == "implemented"
    assert vue["display_name"] == "Vue 3 + Vite + TypeScript"
    assert vue["build"]["kind"] == "vite"
    assert vue["build"]["command"] == "vue-tsc -b && vite build"
    assert vue["build"]["scripts"]["build"] == vue["build"]["command"]
    assert vue["build"]["command"] != react["build"]["command"]
    assert vue["limits"] == react["limits"]
    assert vue["security"] == react["security"]
    allowed = {dep["name"] for dep in vue["deps"]["allow"]}
    assert allowed == set(vue["offline_cache"])
    assert allowed == {
        "vue",
        "@vitejs/plugin-vue",
        "vue-tsc",
        "vite",
        "typescript",
        "@types/node",
    }
    assert not allowed & {"react", "react-dom", "@vitejs/plugin-react"}
    for dep in vue["deps"]["allow"]:
        pinned = vue["offline_cache"][dep["name"]]
        assert specifier_covers(dep["range"], pinned)
        assert specifier_covers(dep["starter"]["range"], pinned)
    assert DEFAULT_PROFILE_ID == "l1-react-vite-ts"
    assert ACTIVE_PROFILE["id"] == "l1-react-vite-ts"
    assert {VUE_PROFILE_ID, DEFAULT_PROFILE_ID, "l0-static"} <= set(PROFILES)
    assert validate_profile(copy.deepcopy(vue)) == vue


def test_vue_profile_validation_rejects_inconsistent_configs() -> None:
    cases = [
        (lambda p: p["offline_cache"].pop("vue"), "missing pinned version for vue"),
        (lambda p: p["deps"]["allow"][0].__setitem__("range", "^3.6.0"), "does not cover"),
        (lambda p: p["build"]["scripts"].__setitem__("build", "echo hi"), "scripts.build"),
        (lambda p: p.__setitem__("tier", "L9"), "profile.tier"),
    ]
    for mutate, fragment in cases:
        candidate = copy.deepcopy(get_profile(VUE_PROFILE_ID))
        mutate(candidate)
        with pytest.raises(ProfileValidationError) as exc:
            validate_profile(candidate)
        assert fragment in str(exc.value), (fragment, str(exc.value))


def test_profile_for_files_and_request_text_detects_vue() -> None:
    vue_files = starter_files(VUE_PROFILE_ID)
    assert profile_for_files(vue_files)["id"] == VUE_PROFILE_ID
    without_sfc = {k: v for k, v in vue_files.items() if k != "src/App.vue"}
    assert profile_for_files(without_sfc)["id"] == VUE_PROFILE_ID
    assert profile_for_files({"package.json": vue_files["package.json"]})["id"] == VUE_PROFILE_ID
    assert profile_for_files(starter_files())["id"] == DEFAULT_PROFILE_ID
    assert (
        profile_for_files({"index.html": "<html>", "src/App.tsx": "x"})["id"]
        == DEFAULT_PROFILE_ID
    )
    assert profile_for_files(starter_files("l0-static"))["id"] == "l0-static"
    assert profile_for_files({})["id"] == DEFAULT_PROFILE_ID

    assert profile_for_request_text("用 Vue 3 做一个待办清单")["id"] == VUE_PROFILE_ID
    assert profile_for_request_text("用 Vue 和 localStorage 做待办清单")["id"] == VUE_PROFILE_ID
    assert (
        profile_for_request_text("用 React 和 localStorage 做待办清单")["id"]
        == DEFAULT_PROFILE_ID
    )
    assert profile_for_request_text("做一个待办清单网页")["id"] == DEFAULT_PROFILE_ID


@pytest.mark.parametrize(
    "text",
    [
        "做一个项目管理看板，不要用 Vue",
        "做一个项目管理看板，别用 vue",
        "做一个项目管理看板，无需 Vue",
        "build a dashboard without vue",
        "build a dashboard, do not use Vue",
        "build a dashboard, don't use Vue",
        "build a dashboard, don’t use Vue",
        "build a dashboard, never use Vue",
        "build a dashboard, avoid Vue",
        "build a dashboard, not using Vue",
        "build a dashboard, cannot use Vue",
        "build a dashboard, can't use Vue",
        "build a dashboard, can’t use Vue",
        "build a dashboard, won't use Vue",
        "build a dashboard, won’t use Vue",
    ],
)
def test_negated_vue_mentions_do_not_select_vue_starter(text: str) -> None:
    assert profile_for_request_text(text)["id"] == DEFAULT_PROFILE_ID


_NEGATION_WHITESPACE_PERF_LENGTH = 32000
# The old adjacent nullable quantifiers took ~45-50s at 32k chars; 2s is
# generous for slow CI while still catching quadratic backtracking.
_NEGATION_WHITESPACE_PERF_BOUND_S = 2.0


@pytest.mark.parametrize("prefix", ["不要", "not"])
def test_strip_negated_unsupported_is_linear_on_long_whitespace(prefix: str) -> None:
    text = prefix + " " * _NEGATION_WHITESPACE_PERF_LENGTH + "x"
    started = time.perf_counter()
    result = strip_negated_unsupported(text)
    elapsed = time.perf_counter() - started
    assert elapsed < _NEGATION_WHITESPACE_PERF_BOUND_S, elapsed
    assert result == text


@pytest.mark.parametrize("prefix", ["不要", "not"])
def test_profile_for_request_text_is_linear_on_long_whitespace(prefix: str) -> None:
    text = prefix + " " * _NEGATION_WHITESPACE_PERF_LENGTH + "x"
    started = time.perf_counter()
    profile = profile_for_request_text(text)
    elapsed = time.perf_counter() - started
    assert elapsed < _NEGATION_WHITESPACE_PERF_BOUND_S, elapsed
    assert profile["id"] == DEFAULT_PROFILE_ID


@pytest.mark.parametrize(
    "text",
    [
        "用 Vue 3 做任务清单，do not use SSR",
        "用 Vue 3 做任务清单，don't use SSR",
        "用 Vue 3 做任务清单，never use SSR",
        "用 Vue 3 做任务清单，avoid SSR",
        "用 Vue 3 做任务清单，not using SSR",
    ],
)
def test_negated_ssr_mentions_keep_vue_route_and_starter(text: str) -> None:
    route = route_request_capability(text)
    assert route.action == "route"
    assert route.category == "vue"
    assert route.profile_id == VUE_PROFILE_ID
    assert route.reason_code == "route_vue"
    assert profile_for_request_text(text)["id"] == VUE_PROFILE_ID


def test_vue_starter_files_are_vue_only(tmp_path: Path) -> None:
    files = starter_files(VUE_PROFILE_ID)
    assert files == VUE_STARTER_FILES
    required = {
        "package.json",
        "index.html",
        "src/main.ts",
        "src/App.vue",
        "src/styles.css",
        "src/vite-env.d.ts",
        "vite.config.ts",
        "tsconfig.json",
        "tsconfig.app.json",
        "tsconfig.node.json",
    }
    assert set(files) == required
    assert "src/App.tsx" not in files
    assert '<div id="app"></div>' in files["index.html"]
    assert '<script src="/sdk.js"></script>' in files["index.html"]
    assert "/src/main.ts" in files["index.html"]
    assert "createApp(App).mount('#app')" in files["src/main.ts"]
    assert "from 'vue'" in files["src/App.vue"]
    assert "@vitejs/plugin-vue" in files["vite.config.ts"]
    for content in files.values():
        assert "react" not in content.lower(), content[:120]
        assert "http://" not in content and "https://" not in content

    profile = get_profile(VUE_PROFILE_ID)
    manifest = json.loads(files["package.json"])
    assert manifest["scripts"] == profile["build"]["scripts"]
    assert manifest["dependencies"] == {"vue": "^3.5.49"}
    assert manifest["devDependencies"] == {
        "@types/node": "^26.6.12",
        "@vitejs/plugin-vue": "^6.1.2",
        "typescript": "~6.0.3",
        "vite": "^8.4.5",
        "vue-tsc": "^3.4.5",
    }
    assert validate_starter_dependencies(manifest, profile_id=VUE_PROFILE_ID) == []
    react_manifest = {"dependencies": {"react": "^19.3.1", "vue": "^3.5.49"}}
    assert validate_starter_dependencies(react_manifest, profile_id=VUE_PROFILE_ID) == ["react"]
    assert validate_starter_dependencies(react_manifest) == ["vue"]

    written = write_starter(tmp_path / "vue-draft", profile_id=VUE_PROFILE_ID)
    assert set(written) == set(files)
    assert (tmp_path / "vue-draft" / "src" / "App.vue").read_text(encoding="utf-8") == files[
        "src/App.vue"
    ]


def test_vue_pip_rules_accept_vue_todo_and_reject_cross_stack() -> None:
    files = _vue_files()
    hard = run_hard_rules(
        files=files,
        build=_clean_build(),
        artifact=_vue_artifact(),
        verify=_clean_verify(),
        profile_id=VUE_PROFILE_ID,
    )
    assert hard["passed"] is True, hard["failures"]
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
        assert hard["hard_checks"][key] is True, key
    assert hard["hard_checks"]["console_errors"] == 0

    sniffed = run_hard_rules(
        files=files,
        build=_clean_build(),
        artifact=_vue_artifact(),
        verify=_clean_verify(),
    )
    assert sniffed["passed"] is True, sniffed["failures"]

    _, error = parse_manifest(files, profile=get_profile(VUE_PROFILE_ID))
    assert error is None
    manifest = json.loads(files["package.json"])
    manifest["dependencies"]["react"] = "^19.3.1"
    mixed = {**files, "package.json": json.dumps(manifest)}
    _, error = parse_manifest(mixed, profile=get_profile(VUE_PROFILE_ID))
    assert error is not None and "依赖不在白名单：react" in error
    hard_mixed = run_hard_rules(
        files=mixed,
        build=_clean_build(),
        artifact=_vue_artifact(),
        verify=_clean_verify(),
        profile_id=VUE_PROFILE_ID,
    )
    assert hard_mixed["hard_checks"]["manifest_ok"] is False
    assert any("react" in item for item in hard_mixed["failures"])

    react_files = starter_files()
    react_manifest = json.loads(react_files["package.json"])
    react_manifest["dependencies"]["vue"] = "^3.5.49"
    react_files["package.json"] = json.dumps(react_manifest)
    _, error = parse_manifest(react_files, profile=get_profile(DEFAULT_PROFILE_ID))
    assert error is not None and "依赖不在白名单：vue" in error


def test_vue_prompts_and_constraints_read_vue_profile() -> None:
    vue = get_profile(VUE_PROFILE_ID)
    joined = "\n".join(_nova_constraints(profile_id=VUE_PROFILE_ID))
    for fragment in (
        "Build a static Vue 3 + Vite + TypeScript app",
        "vue@3.5.49",
        "@vitejs/plugin-vue@6.1.2",
        "vue-tsc -b && vite build",
        "Vue 3 single-file components",
        "Do not import React",
    ):
        assert fragment in joined, fragment
    assert "Build a static React + Vite + TypeScript app" not in joined

    prompt = build_nova_instruction_prompt(
        task="做一个 Vue 任务清单",
        starter_files=["package.json", "src/App.vue"],
        profile_id=VUE_PROFILE_ID,
    )
    assert "Vue 3 + Vite + TypeScript" in prompt
    assert "L1 Vue 3 档位规则" in prompt
    assert "vue-tsc -b && vite build" in prompt
    assert "不要引入 React" in prompt
    assert "L0 纯静态档位规则" not in prompt

    checklist = build_checklist(None, profile=vue)
    pip_prompt = build_pip_judge_prompt(
        checklist=checklist,
        hard_rule_results={},
        profile=vue,
    )
    for fragment in (
        "l1-vue-vite-ts",
        "Vue 3 + Vite + TypeScript",
        "vue-tsc -b && vite build",
        "vue",
        "3.5.49",
        "@vitejs/plugin-vue",
        "不要引入 React",
    ):
        assert fragment in pip_prompt, fragment
    assert "l1-react-vite-ts" not in pip_prompt
