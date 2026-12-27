# T0-01 — Agno 3.3.6 runtime spike

Disposable spike for ALF-353. It is not production code and should be archived/deleted after GATE-T0.

## What it proves

- `AgentOS(...).get_app()` attached to a custom FastAPI app via `base_app`, keeping our `/health`, cookie session, and custom SSE route.
- HITL: `requires_confirmation` tool pauses a run, persists requirements in PostgreSQL (`agno` schema), survives `kill -9`, resumes with `continue_run` in a new process, and duplicate answers stay idempotent.
- DeepSeek `output_schema` (`MiloDecision`) returns parsed JSON; parse failures raise an explicit `StructuredOutputError` instead of silently passing raw text.
- `Skills + LocalSkills`: metadata-only system prompt, instructions body loaded only by `get_skill_instructions`, materializer strips `scripts/`, and `SafeSkills` rejects `execute=True`.
- Dynamic Agent instantiation from `agent_definitions` shape with cache key `agent_id + revision + model_config (+ tools/skills)`.
- Alembic domain tables (`public`) coexist with Agno tables (`agno` schema) in one PostgreSQL database.

## Requirements

- Python 3.13 via `uv` (lockfile pinned to `agno==3.3.6`)
- Local PostgreSQL 16 binaries (`initdb`, `pg_ctl`, `psql`, `createdb`, `dropdb`)
- DeepSeek API key in env: `DEEPSEEK_API_KEY` (fallback `DEEPSEEK_OFFICE_KEY` for local runs)

## Run everything

```bash
cd spikes/t0-01-agno
uv sync --python 3.13

./scripts/pg_up.sh
export DEEPSEEK_API_KEY="$DEEPSEEK_OFFICE_KEY"   # or your own key
./scripts/run_all.sh
```

`run_all.sh` starts a disposable PostgreSQL cluster under `.tmp/pgdata` on port `55439` (override with `SPIKE_PG_PORT`), resets database `spike_t0_01`, runs migrations, starts/kills/restarts the service, and writes evidence under `evidence/`.

## Run individual checks

```bash
./scripts/acceptance_hitl.sh          # pause -> kill -9 -> continue_run -> idempotency -> SSE
.venv/bin/python scripts/schema_test.py
.venv/bin/python scripts/skills_test.py
.venv/bin/python scripts/hitl_paths_test.py
.venv/bin/python scripts/dynamic_agent_test.py
.venv/bin/python scripts/migration_check.py
```

`coexist_test.py` expects a running service:

```bash
./scripts/run_server.sh &
.venv/bin/python scripts/coexist_test.py
```

## Manual service run

```bash
./scripts/run_server.sh
curl -s http://127.0.0.1:8765/health
curl -s -c cookies.txt -X POST http://127.0.0.1:8765/spike/session/bootstrap
curl -s -b cookies.txt -X POST http://127.0.0.1:8765/spike/runs \
  -H 'content-type: application/json' \
  -d '{"input":"Use the deploy_release tool now with env=staging, note=hello."}'
# copy requirement_id from response
curl -s -b cookies.txt -X POST http://127.0.0.1:8765/spike/requirements/<requirement_id>/respond \
  -H 'content-type: application/json' -d '{"action":"approve"}'
curl -s -N http://127.0.0.1:8765/spike/runs/<run_id>/events
```

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SPIKE_DB_URL` | `postgresql+psycopg://postgres@127.0.0.1:${SPIKE_PG_PORT}/${SPIKE_PG_DB}` | SQLAlchemy URL for domain + Agno DB |
| `SPIKE_PG_PORT` | `55439` | disposable PostgreSQL port |
| `SPIKE_PG_DB` | `spike_t0_01` | database name |
| `SPIKE_AGNO_SCHEMA` | `agno` | schema for Agno tables (Agno default is `ai`) |
| `SPIKE_PORT` | `8765` | FastAPI bind port |
| `DEEPSEEK_API_KEY` | falls back to `DEEPSEEK_OFFICE_KEY` in scripts | DeepSeek API key |
| `DEEPSEEK_MODEL` | `deepseek-chat` | model id |
| `AGNO_TELEMETRY` | forced `false` in `app/config.py` | telemetry off |

## Stop local PostgreSQL

```bash
./scripts/pg_down.sh
```

## Report

Full findings and GATE-T0 recommendations: [`docs/implementation/spikes/T0-01.md`](../../docs/implementation/spikes/T0-01.md).
