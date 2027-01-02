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


def _hard(files: dict[str, str], *, omit_icons: bool = False) -> dict:
    items = [{"path": p, "encoding": "utf8", "content": c} for p, c in files.items()]
    if not omit_icons:
        icons = profile.get_profile(PWA_ID)["pwa"]["icons"]
        items += [{"path": i["src"], "encoding": "base64", "content": TINY_PNG} for i in icons]
    return pip.run_hard_rules(
        files=files,
        build={"status": "passed", "error": None, "duration_ms": 4},
        artifact={"files": items, "file_count": len(items), "total_bytes": 1024},
        verify={"dom": {"title": "Super Atoms App", "text_excerpt": "Super Atoms App"}},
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
