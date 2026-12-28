#!/usr/bin/env bash
# W3-01 one-click security regression suite.
#
# Runs the W3 security acceptance tests (cross-owner, Host/Cookie, sandbox/
# upload, webhook/connector/injection) plus the focused historical suites that
# cover the same controls (SSE, host routing, atomsdb, assets, webhooks,
# schedules, connector runtime, eval/feedback, session bootstrap).
#
# Requirements: uv + local PostgreSQL binaries (initdb/pg_ctl) or TEST_DATABASE_URL.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== ruff =="
uv run ruff check .

echo "== W3 security + focused regression pytest =="
uv run pytest -q \
  tests/test_w3_security_cross_owner.py \
  tests/test_w3_security_host_cookie.py \
  tests/test_w3_security_sandbox_upload.py \
  tests/test_w3_security_webhooks_injection.py \
  tests/test_session_api.py \
  tests/test_s1_06_host.py \
  tests/test_s1_06_atomsdb.py \
  tests/test_events_sse.py \
  tests/test_w2_02_assets.py \
  tests/test_w2_03_webhooks.py \
  tests/test_w2_03_schedules.py \
  tests/agent_runtime/test_w2_04_connectors_runtime.py \
  tests/test_w2_06_api.py
