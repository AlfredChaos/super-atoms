#!/usr/bin/env python
# ruff: noqa: E501, RUF001
"""Precondition seed for verify-super-atoms journeys that run without an LLM.

For the publish-atomsdb journey the tested feature is the real Publish /
atomsdb path; Nova/Pip generation is NOT under test. This script inserts the
precondition such a pipeline would leave behind: one verified Version plus its
built dist Artifact, and points projects.head_version_id at it.

It writes directly through the app's SQLAlchemy models (same shape the S1-05
pipeline persists) and never calls test-only HTTP endpoints. It is explicitly a
stand-in for the LLM-driven build and must be labelled as such in evidence.

Usage:
  .venv/bin/python scripts/seed_precondition.py --project-id <uuid>
      [--number 1] [--summary "..."]

Reads DATABASE_URL / PUBLIC_APP_DOMAIN from the run env (source env.sh first).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

# .agents/skills/verify-super-atoms/scripts -> repo root
REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select  # noqa: E402

from app.core.db import session_scope  # noqa: E402
from app.domain.events import append_event  # noqa: E402
from app.domain.models import Artifact, Build, Project, Version  # noqa: E402
from app.domain.versions import version_summary  # noqa: E402

INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>山野咖啡 · 本地验证应用</title>
  <script src="/sdk.js"></script>
  <script src="/assets/app.js" defer></script>
  <style>
    body { font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; margin: 0; background: #f6f1ea; color: #2a2320; }
    main { max-width: 560px; margin: 40px auto; padding: 28px; background: #fff; border-radius: 16px; box-shadow: 0 8px 30px rgba(42,35,32,0.08); }
    .eyebrow { letter-spacing: .16em; font-size: 11px; color: #8a7a6d; margin: 0 0 8px; }
    h1 { font-size: 24px; margin: 0 0 8px; }
    p { color: #5c4f45; line-height: 1.6; }
    form { display: grid; gap: 12px; margin: 20px 0; }
    label { display: grid; gap: 4px; font-size: 13px; }
    input { height: 38px; border-radius: 8px; border: 1px solid #d9cec2; padding: 0 10px; font-size: 14px; }
    button { height: 40px; border: 0; border-radius: 8px; background: #b04619; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; }
    #status { min-height: 20px; font-size: 13px; color: #2f6f4f; }
    ul { padding-left: 18px; }
    li { padding: 4px 0; }
  </style>
</head>
<body>
  <main>
    <p class="eyebrow">PRECONDITION SEED ARTIFACT · V1</p>
    <h1>山野咖啡 · 本地验证应用</h1>
    <p>这是一个用于验证发布与 atomsdb 持久化的静态应用；预约记录通过 window.atomsdb 写入当前应用命名空间。</p>
    <form id="booking-form">
      <label>你的名字 <input id="name" aria-label="你的名字" autocomplete="off" required /></label>
      <label>预约时段 <input id="time" aria-label="预约时段" placeholder="例如 19:30" autocomplete="off" required /></label>
      <button type="submit">提交预约</button>
    </form>
    <p id="status" role="status"></p>
    <section>
      <h2>预约记录</h2>
      <ul id="records" aria-label="预约记录列表"></ul>
    </section>
  </main>
</body>
</html>
"""

APP_JS = """(function () {
  "use strict";
  var form = document.getElementById("booking-form");
  var statusEl = document.getElementById("status");
  var recordsEl = document.getElementById("records");

  function render(items) {
    recordsEl.innerHTML = "";
    items
      .slice()
      .sort(function (a, b) { return String(a.key).localeCompare(String(b.key)); })
      .forEach(function (item) {
        var li = document.createElement("li");
        var value = item.value || {};
        li.textContent = (value.name || "(未命名)") + " · " + (value.time || "");
        recordsEl.appendChild(li);
      });
  }

  async function load() {
    if (!window.atomsdb) {
      statusEl.textContent = "atomsdb SDK 加载失败";
      return;
    }
    var items = await window.atomsdb.list("booking:");
    render(items);
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    var name = document.getElementById("name").value.trim();
    var time = document.getElementById("time").value.trim();
    if (!name || !time) return;
    statusEl.textContent = "正在保存…";
    try {
      var key = "booking:" + Date.now();
      await window.atomsdb.set(key, { name: name, time: time });
      await load();
      statusEl.textContent = "预约已保存";
      form.reset();
    } catch (err) {
      statusEl.textContent = "保存失败：" + (err && err.message ? err.message : String(err));
    }
  });

  function boot() {
    load().catch(function (err) {
      statusEl.textContent = "加载失败：" + (err && err.message ? err.message : String(err));
    });
  }
  if (document.readyState === "loading") {
    window.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
"""

SOURCE_FILES = {
    "index.html": INDEX_HTML,
    "src/App.tsx": (
        "export default function App() {\n"
        "  // Precondition seed source snapshot (build artifact is in artifacts.files).\n"
        "  return null;\n"
        "}\n"
    ),
}

DIST_FILES = [
    {"path": "index.html", "encoding": "utf8", "content": INDEX_HTML},
    {"path": "assets/app.js", "encoding": "utf8", "content": APP_JS},
]

EVAL_DETAIL = {
    "verdict": "pass",
    "hard_checks": {"console_errors": 0, "page_errors": 0, "failed_requests": 0},
    "checks": [
        {
            "item": "页面可加载",
            "result": "pass",
            "evidence": "precondition seed artifact; not produced by a real sandbox build in this run",
        }
    ],
}


def seed(project_id: str, number: int, summary: str) -> dict:
    now = datetime.now(UTC)
    total_bytes = sum(len(item["content"].encode("utf-8")) for item in DIST_FILES)
    with session_scope() as session:
        project = session.get(Project, project_id)
        if project is None:
            raise SystemExit(f"project not found: {project_id}")
        version = session.scalar(
            select(Version).where(
                Version.project_id == project.id, Version.number == number
            )
        )
        if version is None:
            version = Version(
                project_id=project.id,
                number=number,
                status="verified",
                branch=project.default_branch or "main",
                source_type="system",
                summary=summary,
                files=dict(SOURCE_FILES),
                entry_file="index.html",
                pages=[{"path": "/", "title": "山野咖啡 · 本地验证应用"}],
                eval_score="4/4",
                eval_detail=dict(EVAL_DETAIL),
                preview_slug=None,
                preview_enabled=True,
                verified_at=now,
            )
            session.add(version)
        else:
            version.status = "verified"
            version.summary = summary
            version.files = dict(SOURCE_FILES)
            version.entry_file = "index.html"
            version.pages = [{"path": "/", "title": "山野咖啡 · 本地验证应用"}]
            version.eval_score = "4/4"
            version.eval_detail = dict(EVAL_DETAIL)
            version.verified_at = version.verified_at or now
            version.updated_at = now
        session.flush()

        # Build row (passed) so version detail has a build summary; duration is synthetic.
        build = session.scalar(
            select(Build).where(Build.version_id == version.id).limit(1)
        )
        if build is None:
            build = Build(
                project_id=project.id,
                version_id=version.id,
                status="passed",
                duration_ms=0,
                started_at=now,
                finished_at=now,
            )
            session.add(build)
        else:
            build.status = "passed"
            build.finished_at = now
        session.flush()

        # Replace the dist artifact with the seeded app (one latest artifact is read).
        existing_artifacts = list(
            session.scalars(select(Artifact).where(Artifact.version_id == version.id)).all()
        )
        for artifact in existing_artifacts:
            session.delete(artifact)
        session.flush()
        artifact = Artifact(
            project_id=project.id,
            version_id=version.id,
            files=DIST_FILES,
            total_bytes=total_bytes,
            file_count=len(DIST_FILES),
        )
        session.add(artifact)
        session.flush()

        project.head_version_id = version.id
        project.updated_at = now
        project.last_activity_at = now
        session.flush()
        append_event(
            session,
            project.id,
            "version.created",
            data={"version": version_summary(version)},
        )
        append_event(
            session,
            project.id,
            "version.updated",
            data={"version": version_summary(version)},
        )
        return {
            "project_id": str(project.id),
            "version_id": str(version.id),
            "version_number": int(version.number),
            "artifact_id": str(artifact.id),
            "artifact_files": [item["path"] for item in DIST_FILES],
            "summary": summary,
            "status": version.status,
            "stand_in": "verified version + dist artifact inserted directly (Nova/Pip LLM pipeline not exercised)",
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--number", type=int, default=1)
    parser.add_argument(
        "--summary",
        default="预约表单与 atomsdb 持久化（前置 seed，非被测功能）",
    )
    args = parser.parse_args(argv)
    result = seed(args.project_id, args.number, args.summary)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
