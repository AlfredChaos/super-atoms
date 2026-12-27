#!/usr/bin/env python3
"""Export ``app.main:app``'s OpenAPI schema as JSON.

Usage:
    uv run python scripts/export_openapi.py            # stdout
    uv run python scripts/export_openapi.py -o out.json

The FastAPI app is the single OpenAPI source; S1-01 extends
``tests/contract/test_openapi.py`` to diff against ``docs/api/``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402


def export_openapi() -> dict:
    return app.openapi()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the Super Atoms OpenAPI document")
    parser.add_argument(
        "-o", "--output", type=Path, default=None, help="Output path (default: stdout)"
    )
    args = parser.parse_args(argv)
    payload = json.dumps(export_openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output is None:
        sys.stdout.write(payload)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
