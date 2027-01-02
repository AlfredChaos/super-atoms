# ruff: noqa: RUF001 - Chinese fixtures keep their native punctuation.
"""CAP-6 (#164) L2 PWA profile: schema, starter, Pip hard rules and routing."""

from __future__ import annotations

import copy
import json

import pytest

from app.agent_runtime import starter
from app.domain import capability, pip, profile

PWA_ID = "l2-pwa"
TINY_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _files() -> dict[str, str]:
    return starter.starter_files(PWA_ID)


def _verify(ok: bool = True, errors: list[str] | None = None) -> dict:
    return {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
        "dom": {"title": "Super Atoms App", "text_excerpt": "Super Atoms App"},
        "pwa": {
            "ok": ok,
            "secure_context": ok,
            "manifest_linked": ok,
            "manifest_ok": ok,
            "icons_ok": ok,
            "service_worker_registered": ok,
            "offline_shell_ok": ok,
            "errors": list(errors or []),
        },
    }


def _artifact(files: dict[str, str], *, omit_icons: bool = False) -> dict:
    items = [{"path": p, "encoding": "utf8", "content": c} for p, c in files.items()]
    if not omit_icons:
        icons = profile.get_profile(PWA_ID)["pwa"]["icons"]
        items += [{"path": i["src"], "encoding": "base64", "content": TINY_PNG} for i in icons]
    return {"files": items, "file_count": len(items), "total_bytes": 1024}


def _hard(files: dict[str, str], *, omit_icons: bool = False) -> dict:
    return pip.run_hard_rules(
        files=files,
        build={"status": "passed", "error": None, "duration_ms": 4},
        artifact=_artifact(files, omit_icons=omit_icons),
        verify=_verify(),
        profile_id=PWA_ID,
    )


def test_l2_pwa_profile_and_schema() -> None:
    pwa = profile.get_profile(PWA_ID)
    assert (pwa["id"], pwa["tier"], pwa["status"], pwa["runtime"]) == (
        "l2-pwa", "L2", "implemented", "static"
    )
    assert pwa["build"]["required_output"] == [
        "dist/index.html", "dist/manifest.webmanifest", "dist/sw.js"
    ]
    assert pwa["acceptance"]["static"]["required_files"] == [
        "index.html", "manifest.webmanifest", "sw.js"
    ]
    assert {icon["sizes"] for icon in pwa["pwa"]["icons"]} == {"192x192", "512x512"}
    assert any(icon["purpose"] == "maskable" for icon in pwa["pwa"]["icons"])
    cases = [
        (lambda p: p["pwa"].__setitem__("theme_color", "black"), "#RRGGBB"),
        (lambda p: p["pwa"]["icons"].pop(), "maskable"),
        (lambda p: p.__setitem__("runtime", "container"), "runtime static"),
    ]
    for mutate, fragment in cases:
        candidate = copy.deepcopy(pwa)
        mutate(candidate)
        with pytest.raises(profile.ProfileValidationError) as exc:
            profile.validate_profile(candidate)
        assert fragment in str(exc.value), (fragment, str(exc.value))


def test_pwa_routing_starter_and_install_prompt() -> None:
    files = _files()
    assert set(files) == {
        "index.html", "styles.css", "app.js", "manifest.webmanifest", "sw.js"
    }
    assert profile.profile_for_files(files)["id"] == PWA_ID
    route = capability.route_request_capability("做一个可以安装到主屏的 PWA")
    assert (route.action, route.category, route.profile_id, route.reason_code) == (
        "route", "pwa", PWA_ID, "route_pwa"
    )
    native = capability.route_request_capability("帮我打包一个安卓 App 上架")
    assert native.action == "reject" and native.reason_code == "reject_native_app"
    assert "PWA" in native.reply == capability.COPY_NATIVE_APP
    manifest = json.loads(files["manifest.webmanifest"])
    pwa_cfg = profile.get_profile(PWA_ID)["pwa"]
    for key in ("display", "theme_color", "background_color"):
        assert manifest[key] == pwa_cfg[key]
    icons = {item["src"].removeprefix("./"): item for item in manifest["icons"]}
    for icon in pwa_cfg["icons"]:
        item = icons[icon["src"]]
        assert (item["sizes"], item["type"], item["purpose"]) == (
            icon["sizes"], "image/png", icon["purpose"]
        )
        assert f"./{icon['src']}" in files["sw.js"]
    assert 'rel="manifest"' in files["index.html"]
    assert "serviceWorker.register('./sw.js')" in files["app.js"]
    assert "beforeinstallprompt" in files["app.js"]
    sw = files["sw.js"]
    assert all(s in sw for s in ("caches.open", "addAll", "install", "fetch"))


def test_pwa_routing_order_handles_framework_combinations() -> None:
    cases = [
        ("做一个可以安装到主屏的 PWA 应用", "route", "pwa", PWA_ID, "route_pwa"),
        (
            "用纯静态 HTML/CSS/JS 做一个可离线访问的 PWA",
            "route",
            "pwa",
            PWA_ID,
            "route_pwa",
        ),
        (
            "用 React 做一个可安装到主屏的 PWA 应用",
            "reject",
            "pwa",
            None,
            "reject_pwa_framework_planned",
        ),
        ("用 Vue 3 做一个 PWA", "reject", "pwa", None, "reject_pwa_framework_planned"),
        (
            "用 Svelte 做一个 PWA",
            "reject",
            "other_framework",
            None,
            "reject_other_framework",
        ),
        (
            "用 Angular 做一个可安装到主屏的 PWA",
            "reject",
            "other_framework",
            None,
            "reject_other_framework",
        ),
        (
            "用 Vue 3 做一个看板，不要用 Angular",
            "route",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "用 Vue 3 做一个页面，不要用 Svelte",
            "route",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "不用 React，Vue 3 就行",
            "route",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "不要用 React，Vue 3 做一个页面",
            "route",
            "vue",
            "l1-vue-vite-ts",
            "route_vue",
        ),
        (
            "不要用 Vue，Svelte 就行",
            "reject",
            "other_framework",
            None,
            "reject_other_framework",
        ),
        (
            "不要用 React，Svelte 做一个页面",
            "reject",
            "other_framework",
            None,
            "reject_other_framework",
        ),
        (
            "做一个 PWA，不要用 React",
            "route",
            "pwa",
            PWA_ID,
            "route_pwa",
        ),
        (
            "做一个 PWA，不用 React",
            "route",
            "pwa",
            PWA_ID,
            "route_pwa",
        ),
        (
            "用纯静态 HTML/CSS/JS 做一个 PWA，不要用 React 和 Vue",
            "route",
            "pwa",
            PWA_ID,
            "route_pwa",
        ),
        (
            "用纯静态 HTML/CSS/JS 做一个 PWA，不用 Svelte 和 Angular",
            "route",
            "pwa",
            PWA_ID,
            "route_pwa",
        ),
    ]
    for text, action, category, profile_id, reason_code in cases:
        route = capability.route_request_capability(text)
        assert (route.action, route.category, route.profile_id, route.reason_code) == (
            action,
            category,
            profile_id,
            reason_code,
        ), text
        if action == "route":
            assert profile.profile_for_request_text(text)["id"] == profile_id, text
        if action == "reject":
            assert route.reply
            assert any("\u4e00" <= char <= "\u9fff" for char in route.reply)
            assert "route_pwa" not in route.reply and "reject_" not in route.reply
            assert "可以改用" in route.reply


def test_profile_for_request_text_pwa_conflicts_do_not_pick_l2() -> None:
    assert (
        profile.profile_for_request_text("做一个可以安装到主屏的 PWA 应用")["id"]
        == PWA_ID
    )
    assert (
        profile.profile_for_request_text("用 React 做一个 PWA")["id"]
        == "l1-react-vite-ts"
    )
    assert (
        profile.profile_for_request_text("用 Vue 3 做一个 PWA")["id"]
        == "l1-vue-vite-ts"
    )
    assert (
        profile.profile_for_request_text("用 Svelte 做一个 PWA")["id"]
        == "l1-react-vite-ts"
    )
    assert (
        profile.profile_for_request_text("做一个 PWA，不要用 React")["id"] == PWA_ID
    )
    assert (
        profile.profile_for_request_text("做一个 PWA，不用 React")["id"] == PWA_ID
    )
    assert (
        profile.profile_for_request_text(
            "用纯静态 HTML/CSS/JS 做一个 PWA，不要用 React 和 Vue"
        )["id"]
        == PWA_ID
    )
    assert (
        profile.profile_for_request_text("用 Vue 3 做一个看板，不要用 Angular")["id"]
        == "l1-vue-vite-ts"
    )
    assert (
        profile.profile_for_request_text("用 Vue 3 做一个页面，不要用 Svelte")["id"]
        == "l1-vue-vite-ts"
    )


def test_profile_for_files_requires_combined_pwa_features_not_filenames() -> None:
    pwa_files = _files()
    assert profile.profile_for_files(pwa_files)["id"] == PWA_ID

    l0 = starter.starter_files("l0-static")
    assert (
        profile.profile_for_files(
            {**l0, "manifest.webmanifest": pwa_files["manifest.webmanifest"]}
        )["id"]
        == "l0-static"
    )
    assert (
        profile.profile_for_files(
            {
                **l0,
                "manifest.webmanifest": pwa_files["manifest.webmanifest"],
                "sw.js": pwa_files["sw.js"],
            }
        )["id"]
        == "l0-static"
    )
    partial = {**pwa_files, "app.js": "document.documentElement.dataset.ready = 'true'\n"}
    assert profile.profile_for_files(partial)["id"] == "l0-static"

    l1 = starter.starter_files("l1-react-vite-ts")
    assert (
        profile.profile_for_files(
            {
                **l1,
                "public/sw.js": "self.addEventListener('fetch', () => {})",
                "public/manifest.webmanifest": "{}",
            }
        )["id"]
        == "l1-react-vite-ts"
    )
    vue = starter.starter_files("l1-vue-vite-ts")
    assert (
        profile.profile_for_files(
            {
                **vue,
                "public/sw.js": "self.addEventListener('fetch', () => {})",
                "public/manifest.webmanifest": "{}",
            }
        )["id"]
        == "l1-vue-vite-ts"
    )


def test_baseline_for_parent_keeps_l0_l1_files_with_manifest_or_sw() -> None:
    from types import SimpleNamespace

    from app.worker.version_pipeline import _baseline_for_parent

    l0 = starter.starter_files("l0-static")
    l0["manifest.webmanifest"] = "{}"
    l0["sw.js"] = "// noop\n"
    assert _baseline_for_parent(SimpleNamespace(files=l0), profile_id="l0-static") == l0

    l1 = starter.starter_files("l1-react-vite-ts")
    l1["public/sw.js"] = "self.addEventListener('fetch', () => {})"
    assert _baseline_for_parent(SimpleNamespace(files=l1), profile_id="l1-react-vite-ts") == l1


def test_pwa_hard_rules_and_combine_fail_on_verify_pwa_failure() -> None:
    files = _files()
    artifact = _artifact(files)
    verify = _verify(
        ok=False,
        errors=[
            "service worker not registered/active: service worker not ready",
            "offline shell is empty after reload",
        ],
    )
    build = {
        "status": "failed",
        "error": {"code": "verify_failed", "message": "页面验证失败：PWA 检查未通过"},
    }
    hard = pip.run_hard_rules(
        files=files, build=build, artifact=artifact, verify=verify, profile_id=PWA_ID
    )
    assert hard["passed"] is False
    hc = hard["hard_checks"]
    assert hc["build_passed"] is False
    assert hc["pwa_ok"] is False
    assert hc["verify_pwa_ok"] is False
    joined = " ".join(hard["failures"])
    assert "offline shell" in joined and "service worker" in joined

    judge_pass = {
        "status": "ok",
        "verdict": "pass",
        "checks": [
            {"item": "功能完整", "result": "pass", "evidence": "页面可打开"},
            {"item": "界面可用", "result": "pass", "evidence": "console 无错误"},
            {"item": "离线可用", "result": "pass", "evidence": "judge 误判"},
        ],
        "evidence": ["judge pass"],
        "model": {"adapter": "deepseek", "model": "deepseek-chat"},
    }
    assessment = pip.combine_assessment(hard=hard, judge=judge_pass)
    assert assessment["verdict"] == "fail"
    assert (
        pip.derive_failure_code(
            assessment=assessment, hard=hard, build_error=build["error"]
        )
        == "verify_failed"
    )

    # A stale/legacy Build row recorded as passed with error=verify_failed still fails.
    stale = pip.run_hard_rules(
        files=files,
        build={"status": "passed", "error": {"code": "verify_failed", "message": "x"}},
        artifact=artifact,
        verify=_verify(ok=True),
        profile_id=PWA_ID,
    )
    assert stale["passed"] is False
    assert stale["hard_checks"]["build_passed"] is False

    # combine_assessment also refuses a hard dict that claims passed but carries a
    # verify_failed build error or failed PWA/verify flag.
    pass_hard = pip.run_hard_rules(
        files=files,
        build={"status": "passed", "error": None},
        artifact=artifact,
        verify=_verify(ok=True),
        profile_id=PWA_ID,
    )
    assert pass_hard["passed"] is True
    stale_hard = {**pass_hard, "build_error": {"code": "verify_failed", "message": "x"}}
    assert pip.combine_assessment(hard=stale_hard, judge=judge_pass)["verdict"] == "fail"
    flag_hard = {
        **pass_hard,
        "hard_checks": {**pass_hard["hard_checks"], "verify_pwa_ok": False},
    }
    assert pip.combine_assessment(hard=flag_hard, judge=judge_pass)["verdict"] == "fail"


def test_pwa_checklist_and_error_copy_are_profile_specific() -> None:
    pwa_checklist = pip.build_checklist(None, profile=profile.get_profile(PWA_ID))
    assert any(
        "PWA" in item or "service worker" in item or "离线" in item
        for item in pwa_checklist
    )
    assert not any("应用为纯静态 HTML/CSS/JS" in item for item in pwa_checklist)
    l0_checklist = pip.build_checklist(None, profile=profile.get_profile("l0-static"))
    assert any("应用为纯静态 HTML/CSS/JS" in item for item in l0_checklist)

    files = _files()
    files.pop("manifest.webmanifest")
    hard = pip.run_hard_rules(
        files=files,
        build={"status": "passed", "error": None},
        artifact=_artifact(_files()),
        verify=_verify(),
        profile_id=PWA_ID,
    )
    joined = " ".join(hard["failures"])
    assert "L2 PWA" in joined and "manifest.webmanifest" in joined
    assert "L0" not in joined

    hard_pkg = pip.run_hard_rules(
        files={**_files(), "package.json": "{}"},
        build={"status": "passed", "error": None},
        artifact=_artifact(_files()),
        verify=_verify(),
        profile_id=PWA_ID,
    )
    joined_pkg = " ".join(hard_pkg["failures"])
    assert "L2 PWA 档位不支持 package.json" in joined_pkg
    assert "L0" not in joined_pkg


def test_pwa_pip_hard_rules_require_manifest_icons_and_sw() -> None:
    files = _files()
    hard = _hard(files)
    assert hard["passed"] is True, hard["failures"]
    assert hard["hard_checks"]["pwa_ok"] is True and len(hard["checks"]) == 7
    assert hard["checks"][-1]["result"] == "pass"
    bad_manifest = json.loads(files["manifest.webmanifest"])
    bad_manifest.pop("short_name")
    bad_manifest["icons"] = bad_manifest["icons"][:1]
    cases = [
        ({**files, "manifest.webmanifest": json.dumps(bad_manifest)},
         False, ("manifest 缺少 short_name", "manifest.icons")),
        ({**files, "app.js": files["app.js"].replace("register('./sw.js')", "register('./x')")},
         False, ("serviceWorker.register",)),
        (files, True, ("产物缺少 PWA 图标",)),
    ]
    for mutated, omit_icons, fragments in cases:
        result = _hard(mutated, omit_icons=omit_icons)
        assert result["passed"] is False and result["hard_checks"]["pwa_ok"] is False
        joined = " ".join(result["failures"])
        for fragment in fragments:
            assert fragment in joined, (fragment, joined)


def test_pwa_prompts_and_constraints_cover_pwa_rules() -> None:
    from app.agent_runtime.prompts import (
        build_nova_instruction_prompt,
        build_pip_judge_prompt,
    )
    from app.worker.attempt import _nova_constraints

    constraints = "\n".join(_nova_constraints(profile_id=PWA_ID))
    for fragment in (
        "L2 PWA",
        "manifest.webmanifest",
        "sw.js",
        "service worker",
        "icons/icon-192.png",
        "icons/icon-512.png",
        "package.json",
        "localStorage",
        "window.atomsdb",
        "/sdk.js",
        "backend",
        "SSR",
    ):
        assert fragment.lower() in constraints.lower(), fragment
    feedback = "\n".join(
        _nova_constraints("verify_failed: PWA 检查未通过", profile_id=PWA_ID)
    )
    assert "Previous attempt failed verification" in feedback
    assert "verify_failed: PWA 检查未通过" in feedback

    prompt = build_nova_instruction_prompt(
        task="做一个离线可安装的待办 PWA",
        starter_files=[
            "index.html",
            "styles.css",
            "app.js",
            "manifest.webmanifest",
            "sw.js",
        ],
        profile_id=PWA_ID,
    )
    for fragment in (
        "L2 PWA 档位规则",
        "manifest.webmanifest",
        "sw.js",
        "serviceWorker.register('./sw.js')",
        "离线壳",
        "图标",
        "localStorage",
        "window.atomsdb",
        "/sdk.js",
    ):
        assert fragment in prompt, fragment
    assert "L0 纯静态档位规则" not in prompt
    assert "PWA 可安装应用" in prompt

    pwa_profile = profile.get_profile(PWA_ID)
    pip_prompt = build_pip_judge_prompt(
        checklist=pip.build_checklist(None, profile=pwa_profile),
        hard_rule_results={},
        profile=pwa_profile,
    )
    assert "l2-pwa" in pip_prompt
    assert "L2 PWA 档位" in pip_prompt
    assert "manifest.webmanifest" in pip_prompt
    assert "service_worker" in pip_prompt
    assert "L0 纯静态档位" not in pip_prompt
