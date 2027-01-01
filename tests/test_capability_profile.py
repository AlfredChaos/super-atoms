"""CAP-3 (#161) capability profile tests: single source, consistency, #155."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.agent_runtime.starter import (
    PACKAGE_JSON,
    SANDBOX_ALLOWED_DEPENDENCIES,
    starter_files,
)
from app.domain.pip import (
    ALLOWED_DEPENDENCIES,
    DIST_LIMITS,
    SOURCE_LIMITS,
    parse_manifest,
    run_hard_rules,
)
from app.domain.profile import (
    ACTIVE_PROFILE,
    DEPENDENCY_POLICIES,
    ENTRY_FILE,
    PROFILE_PATH,
    ProfileValidationError,
    SpecifierError,
    analyze_specifier,
    load_profile,
    specifier_covers,
    validate_profile,
)

ROOT = Path(__file__).resolve().parents[1]
WARM_DIR = ROOT / "builder_sandbox" / "fixtures" / "warm"
STARTER_DIR = ROOT / "builder_sandbox" / "fixtures" / "starter"


def _profile_copy() -> dict:
    return copy.deepcopy(ACTIVE_PROFILE)


def _manifest() -> dict:
    return json.loads(starter_files()["package.json"])


def _dockerignore_regex(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                index += 2
                if index < len(pattern) and pattern[index] == "/":
                    out.append("(?:.*/)?")
                    index += 1
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = pattern.find("]", index + 1)
            if end == -1:
                out.append(re.escape(char))
            else:
                cls = pattern[index + 1 : end]
                if cls.startswith("!"):
                    cls = "^" + cls[1:]
                out.append(f"[{cls}]")
                index = end
        else:
            out.append(re.escape(char))
        index += 1
    return re.compile(rf"^(?:{''.join(out)})(?:/.*)?$")


def _dockerignore_ignores(rel_path: str) -> bool:
    ignored = False
    for raw in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line[1:] if negated else line
        if _dockerignore_regex(pattern.strip("/")).match(rel_path):
            ignored = not negated
    return ignored


def test_web_image_layout_copies_profile_and_context_allows_it(tmp_path: Path) -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copy_lines = [
        line.strip() for line in dockerfile.splitlines() if line.strip().startswith("COPY ")
    ]
    assert "COPY builder_sandbox/profiles/ ./builder_sandbox/profiles/" in copy_lines
    assert "COPY --from=python-builder /app /app" in copy_lines

    profile_rel = "builder_sandbox/profiles/l1-react-vite-ts.json"
    assert _dockerignore_ignores(profile_rel) is False
    assert _dockerignore_ignores("builder_sandbox/profiles/l0-static.json") is False
    assert _dockerignore_ignores("builder_sandbox/profiles/l1-vue-vite-ts.json") is False
    assert _dockerignore_ignores("builder_sandbox/package.json") is True
    assert _dockerignore_ignores("builder_sandbox/lib/validate.js") is True
    warm_fixture = "builder_sandbox/fixtures/warm/l1-react-vite-ts/package.json"
    assert _dockerignore_ignores(warm_fixture) is True

    # Simulate the runtime image layout (/app/app/domain/profile.py plus
    # /app/builder_sandbox/profiles/<id>.json) and import from an isolated root.
    layout = tmp_path / "app-root"
    (layout / "app" / "domain").mkdir(parents=True)
    (layout / "app" / "__init__.py").write_text("", encoding="utf-8")
    (layout / "app" / "domain" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copy2(
        ROOT / "app" / "domain" / "profile.py",
        layout / "app" / "domain" / "profile.py",
    )
    profiles_dir = layout / "builder_sandbox" / "profiles"
    profiles_dir.mkdir(parents=True)
    shutil.copy2(PROFILE_PATH, profiles_dir / PROFILE_PATH.name)
    l0_profile = ROOT / "builder_sandbox" / "profiles" / "l0-static.json"
    shutil.copy2(l0_profile, profiles_dir / l0_profile.name)
    vue_profile = ROOT / "builder_sandbox" / "profiles" / "l1-vue-vite-ts.json"
    shutil.copy2(vue_profile, profiles_dir / vue_profile.name)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.domain.profile import ACTIVE_PROFILE, PROFILE_PATH, get_profile; "
            "print(ACTIVE_PROFILE['id']); print(PROFILE_PATH); "
            "print(get_profile('l0-static')['id']); "
            "print(get_profile('l1-vue-vite-ts')['id'])",
        ],
        cwd=layout,
        env={**os.environ, "PYTHONPATH": str(layout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert lines[0] == "l1-react-vite-ts"
    assert Path(lines[1]) == (profiles_dir / PROFILE_PATH.name).resolve()
    assert lines[2] == "l0-static"
    assert lines[3] == "l1-vue-vite-ts"


def test_profile_loads_and_drives_all_consumers() -> None:
    profile = load_profile()
    assert PROFILE_PATH.exists()
    assert profile == ACTIVE_PROFILE
    assert profile["id"] == "l1-react-vite-ts"
    assert ENTRY_FILE == profile["entry"] == "index.html"
    profile_deps = {dep["name"] for dep in profile["deps"]["allow"]}
    assert profile_deps == set(profile["offline_cache"])
    assert profile_deps == set(ALLOWED_DEPENDENCIES) == set(SANDBOX_ALLOWED_DEPENDENCIES)
    assert profile_deps == set(DEPENDENCY_POLICIES)
    for dep in profile["deps"]["allow"]:
        pinned = profile["offline_cache"][dep["name"]]
        assert specifier_covers(dep["range"], pinned)
        if dep.get("starter"):
            assert specifier_covers(dep["starter"]["range"], pinned)

    manifest = _manifest()
    assert manifest == PACKAGE_JSON
    assert manifest["scripts"] == profile["build"]["scripts"]
    for dep in profile["deps"]["allow"]:
        starter = dep.get("starter")
        if starter:
            assert manifest[starter["section"]][dep["name"]] == starter["range"]
        else:
            assert dep["name"] not in manifest["dependencies"]
            assert dep["name"] not in manifest["devDependencies"]
    limits = profile["limits"]
    assert {
        "max_files": limits["max_files"],
        "max_source_bytes": limits["max_source_bytes"],
    } == SOURCE_LIMITS
    assert {
        "max_dist_files": limits["max_dist_files"],
        "max_dist_bytes": limits["max_dist_bytes"],
    } == DIST_LIMITS


def test_profile_matches_warm_and_starter_fixtures() -> None:
    from app.domain.profile import PROFILES

    profile = load_profile()
    warm_locks: dict[str, dict] = {}
    for candidate in PROFILES.values():
        if candidate["build"]["kind"] != "vite":
            continue
        fixture_dir = WARM_DIR / candidate["id"]
        warm_pkg = json.loads((fixture_dir / "package.json").read_text(encoding="utf-8"))
        warm_pins: dict[str, str] = {}
        for section in ("dependencies", "devDependencies"):
            warm_pins.update(warm_pkg.get(section, {}))
        assert warm_pins == candidate["offline_cache"], candidate["id"]

        warm_lock = json.loads((fixture_dir / "package-lock.json").read_text(encoding="utf-8"))
        warm_locks[candidate["id"]] = warm_lock
        lock_root = warm_lock["packages"][""]
        assert {
            **lock_root.get("dependencies", {}),
            **lock_root.get("devDependencies", {}),
        } == warm_pins
        for name, version in warm_pins.items():
            assert warm_lock["packages"][f"node_modules/{name}"]["version"] == version

    warm_lock = warm_locks[profile["id"]]
    starter_pkg = json.loads((STARTER_DIR / "package.json").read_text(encoding="utf-8"))
    starter_ranges: dict[str, str] = {}
    for section in ("dependencies", "devDependencies"):
        starter_ranges.update(starter_pkg.get(section, {}))
    expected_starter = {
        dep["name"]: dep["starter"]["range"]
        for dep in profile["deps"]["allow"]
        if dep.get("starter")
    }
    assert starter_ranges == expected_starter
    assert starter_pkg["scripts"] == profile["build"]["scripts"]

    starter_lock = json.loads((STARTER_DIR / "package-lock.json").read_text(encoding="utf-8"))
    warm_versions = {
        key.removeprefix("node_modules/"): entry["version"]
        for key, entry in warm_lock["packages"].items()
        if key and entry.get("version")
    }
    for key, entry in starter_lock["packages"].items():
        if not key or not entry.get("version"):
            continue
        name = key.removeprefix("node_modules/")
        assert warm_versions.get(name) == entry["version"], name


def test_profile_validation_rejects_malformed_and_inconsistent_configs() -> None:
    def missing_cache_pin(p: dict) -> None:
        del p["offline_cache"]["react"]

    def extra_cache_pin(p: dict) -> None:
        p["offline_cache"]["extra-pkg"] = "1.0.0"

    def range_misses_pin(p: dict) -> None:
        p["deps"]["allow"][0]["range"] = "^18.0.0"

    def starter_range_misses_pin(p: dict) -> None:
        p["deps"]["allow"][0]["starter"]["range"] = "^18.0.0"

    def bad_pin(p: dict) -> None:
        p["offline_cache"]["react"] = "19.x"

    def prerelease_pin(p: dict) -> None:
        p["offline_cache"]["react"] = "19.3.1-beta.1"

    def alias_range(p: dict) -> None:
        p["deps"]["allow"][0]["range"] = "npm:react@19.3.1"

    def prerelease_range(p: dict) -> None:
        p["deps"]["allow"][0]["range"] = "^19.3.1-beta.1"

    def duplicate_dep(p: dict) -> None:
        p["deps"]["allow"].append({"name": "react", "range": "^19.3.1"})

    def bad_tier(p: dict) -> None:
        p["tier"] = "L9"

    def bad_status(p: dict) -> None:
        p["status"] = "beta"

    def bad_runtime(p: dict) -> None:
        p["runtime"] = "wasm"

    def bad_limit(p: dict) -> None:
        p["limits"]["max_files"] = 0

    def bool_limit(p: dict) -> None:
        p["limits"]["max_body_bytes"] = True

    def relaxed_security(p: dict) -> None:
        p["security"]["network"] = "egress"

    def missing_required_entry(p: dict) -> None:
        p["acceptance"]["static"]["required_files"] = ["package.json"]

    def unknown_acceptance_field(p: dict) -> None:
        p["acceptance"]["static"]["path_rules"] = True

    def bad_acceptance_bool(p: dict) -> None:
        p["acceptance"]["playwright"]["fail_on_console_errors"] = "yes"

    def mismatched_build_command(p: dict) -> None:
        p["build"]["scripts"]["build"] = "echo hi"

    cases = [
        (lambda p: p.__setitem__("unexpected", True), "unknown field"),
        (lambda p: p["limits"].pop("max_files"), "missing required field"),
        (missing_cache_pin, "missing pinned version for react"),
        (extra_cache_pin, "not in deps.allow"),
        (range_misses_pin, "does not cover cached version"),
        (starter_range_misses_pin, "starter.range"),
        (bad_pin, "exact X.Y.Z"),
        (prerelease_pin, "exact X.Y.Z"),
        (alias_range, "supported semver range"),
        (prerelease_range, "prerelease_not_supported"),
        (duplicate_dep, "more than once"),
        (bad_tier, "profile.tier"),
        (bad_status, "profile.status"),
        (bad_runtime, "profile.runtime"),
        (bad_limit, "positive integer"),
        (bool_limit, "positive integer"),
        (relaxed_security, "profile.security.network"),
        (missing_required_entry, "must include index.html"),
        (unknown_acceptance_field, "unknown field"),
        (bad_acceptance_bool, "must be a boolean"),
        (mismatched_build_command, "scripts.build"),
    ]
    for mutate, fragment in cases:
        profile = _profile_copy()
        mutate(profile)
        with pytest.raises(ProfileValidationError) as exc:
            validate_profile(profile)
        assert fragment in str(exc.value), (fragment, str(exc.value))
    # load_profile also rejects malformed files.
    with pytest.raises(ProfileValidationError):
        load_profile(PROFILE_PATH.parent / "does-not-exist.json")


def test_load_profile_rejects_invalid_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ProfileValidationError) as exc:
        load_profile(bad)
    assert "not valid JSON" in str(exc.value)


def test_semver_specifier_subset_matches_cached_pins() -> None:
    covering = (
        "19.3.1",
        "^19.3.1",
        "^19.0.0",
        "~19.3.1",
        ">=19.0.0",
        "<=19.3.1",
        ">19.0.0",
        "<20.0.0",
        "19.x",
        "19.3.x",
        "*",
    )
    for spec in covering:
        assert specifier_covers(spec, "19.3.1"), spec
    uncovered = (
        "18.2.0",
        "^18.2.0",
        "^18.3.1",
        "~19.2.0",
        ">=19.4.0",
        "<=19.0.0",
        ">19.3.1",
        "<19.3.1",
        "19.2.x",
    )
    for spec in uncovered:
        assert not specifier_covers(spec, "19.3.1"), spec
    assert specifier_covers("^0.2.3", "0.2.9")
    assert not specifier_covers("^0.2.3", "0.3.0")
    assert specifier_covers("^0.0.3", "0.0.3")
    assert not specifier_covers("^0.0.3", "0.0.4")
    assert specifier_covers("~1.2.3", "1.2.9")
    assert not specifier_covers("~1.2.3", "1.3.0")
    assert specifier_covers("~1", "1.9.0")
    assert not specifier_covers("~1", "2.0.0")

    for unsupported in (
        "npm:lodash@^4.17.21",
        "github:facebook/react",
        "latest",
        "file:../x",
        "https://example.com/a.tgz",
        "1.0.0 - 2.0.0",
        "^19.0.0 || ^18.0.0",
        "",
    ):
        assert analyze_specifier(unsupported)["ok"] is False, unsupported
    prerelease = analyze_specifier("^19.3.1-beta.1")
    assert prerelease["ok"] is False
    assert prerelease["reason"] == "prerelease_not_supported"
    with pytest.raises(SpecifierError) as exc:
        specifier_covers("^19.3.1-beta.1", "19.3.1")
    assert exc.value.reason == "prerelease_not_supported"


def test_pip_rejects_uncached_react_18_with_actionable_error() -> None:
    manifest = _manifest()
    for spec in ("^19.0.0", ">=19.0.0", "19.x", "*", "~19.3.0"):
        manifest["dependencies"]["react"] = spec
        _, error = parse_manifest({"package.json": json.dumps(manifest)})
        assert error is None, (spec, error)

    for spec in ("^18.2.0", "18.2.0", "^19.3.1-beta.1", "npm:react@19.3.1", "latest"):
        manifest["dependencies"]["react"] = spec
        _, error = parse_manifest({"package.json": json.dumps(manifest)})
        assert error is not None, spec
        assert "react" in error, (spec, error)

    manifest["dependencies"]["react"] = "^18.2.0"
    files = starter_files()
    files["package.json"] = json.dumps(manifest)
    _, error = parse_manifest(files)
    assert error is not None
    assert "未被离线缓存覆盖" in error
    assert "react@^18.2.0" in error
    assert "react@19.3.1" in error
    hard = run_hard_rules(files=files, build=None, artifact=None, verify=None)
    assert hard["hard_checks"]["manifest_ok"] is False
    assert any("react" in item and "19.3.1" in item for item in hard["failures"])


def test_eval_dataset_snapshot_manifests_respect_profile_cache() -> None:
    from app.eval.suites import dataset_cases, list_public_suites

    checked = 0
    for suite in list_public_suites():
        if suite.get("status") != "ready":
            continue
        for case in dataset_cases(str(suite["id"])):
            snapshot = case.get("snapshot")
            files = snapshot.get("files") if isinstance(snapshot, dict) else None
            manifest = files.get("package.json") if isinstance(files, dict) else None
            if manifest is None:
                continue
            parsed, error = parse_manifest({"package.json": str(manifest)})
            assert error is None, (suite["id"], case.get("id"), error)
            assert parsed is not None
            checked += 1
    assert checked >= 1


def test_nova_constraints_and_pip_prompt_include_profile_policy() -> None:
    from app.agent_runtime.prompts import build_pip_judge_prompt
    from app.worker.attempt import _nova_constraints

    joined = "\n".join(_nova_constraints())
    for dep in ACTIVE_PROFILE["deps"]["allow"]:
        pinned = ACTIVE_PROFILE["offline_cache"][dep["name"]]
        assert f"{dep['name']}@{pinned}" in joined
    assert "rejected before build" in joined

    pip_prompt = build_pip_judge_prompt(checklist=["page loads"], hard_rule_results={})
    assert "l1-react-vite-ts" in pip_prompt
    assert "19.3.1" in pip_prompt
    assert "allowed_dependencies" in pip_prompt
