# ruff: noqa: RUF001 - Chinese report copy keeps its native punctuation.
"""Markdown report rendering for Eval 2.0 runs."""

from __future__ import annotations

from typing import Any

from app.eval.metrics import evaluate_gates
from app.eval.suites import get_suite


def _cell(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value if value is not None else "").split())
    text = text.replace("|", "\\|")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text or "—"


def _format_metric(value: Any) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if value != int(value) else str(int(value))
    return str(value)


def render_markdown(run: dict[str, Any], cases: list[dict[str, Any]] | None = None) -> str:
    """Render a self-contained report with n/model/date/limitations/failures."""
    case_items = list(cases if cases is not None else (run.get("cases") or []))
    suite_id = str(run.get("suite") or "")
    suite_def = get_suite(suite_id)
    metrics = run.get("metrics") if isinstance(run.get("metrics"), dict) else {}
    gates = evaluate_gates(
        suite_def,
        metrics,
        run_id=str(run.get("id")) if run.get("id") else None,
    )
    date = run.get("finished_at") or run.get("started_at") or run.get("created_at") or "—"
    lines: list[str] = [
        f"# Eval Report — {suite_id}",
        "",
        f"- Run ID: `{run.get('id') or '—'}`",
        f"- Date: {date}",
        f"- Suite: `{suite_id}` ({run.get('suite_kind') or (suite_def or {}).get('kind') or '—'})",
        f"- Provider / Model: {run.get('provider') or '—'} / {run.get('model') or '—'}",
        f"- Sample size (n): {run.get('case_count', len(case_items))}",
        f"- Status: {run.get('status') or '—'}",
        (
            f"- Passed / Failed / Uncertain: {run.get('passed', 0)} / "
            f"{run.get('failed', 0)} / {run.get('uncertain', 0)}"
        ),
        "",
        "## Summary",
        "",
        str(run.get("summary") or "—"),
        "",
        "## Metrics",
        "",
        "| metric | value |",
        "|---|---|",
    ]
    for key in sorted(metrics):
        lines.append(f"| {_cell(key, 64)} | {_format_metric(metrics[key])} |")
    if not metrics:
        lines.append("| — | — |")

    lines.extend(["", "## Gate thresholds", ""])
    if gates:
        lines.extend(["| gate | status | value | threshold |", "|---|---|---|---|"])
        for gate in gates:
            lines.append(
                f"| {_cell(gate['name'])} | {gate['status']} | "
                f"{_format_metric(gate.get('value')) if gate.get('value') is not None else '—'} | "
                f"{_format_metric(gate.get('threshold'))} |"
            )
    else:
        lines.append("该套件未配置门禁阈值。")

    lines.extend(["", "## Limitations", ""])
    limitations = run.get("limitations") if isinstance(run.get("limitations"), list) else []
    if limitations:
        for item in limitations:
            lines.append(f"- {_cell(item, 500)}")
    else:
        lines.append("- 未记录限制说明。")

    lines.extend(["", "## Failed cases", ""])
    failed_cases = [case for case in case_items if case.get("result") != "pass"]
    if failed_cases:
        for case in failed_cases:
            evidence = case.get("evidence")
            if isinstance(evidence, list):
                evidence_text = "；".join(str(item) for item in evidence[:3])
            else:
                evidence_text = str(evidence or "")
            lines.append(
                f"- `{case.get('id')}`（{case.get('result')}）：expected="
                f"`{case.get('expected')}` actual=`{case.get('actual')}` — "
                f"{_cell(evidence_text, 300)}"
            )
    else:
        lines.append("- 无（全部用例通过）。")

    lines.extend(
        [
            "",
            "## Cases",
            "",
            "| id | result | expected | actual | latency_ms | input_summary |",
            "|---|---|---|---|---|---|",
        ]
    )
    for case in case_items:
        lines.append(
            f"| {_cell(case.get('id'), 40)} | {_cell(case.get('result'), 20)} | "
            f"{_cell(case.get('expected'), 40)} | {_cell(case.get('actual'), 40)} | "
            f"{_cell(case.get('latency_ms'), 20)} | {_cell(case.get('input_summary'))} |"
        )
    if not case_items:
        lines.append("| — | — | — | — | — | — |")

    lines.extend(
        [
            "",
            "> 小样本评测只能发现明显退化，不能证明统计显著；跨模型/跨版本比较需注明配置差异。",
            "",
        ]
    )
    return "\n".join(lines)
