UV ?= uv
PYTHON := $(UV) run python

.PHONY: install migrate setup web worker test lint check openapi db-start db-stop

## install: create/sync the uv environment (Python 3.13)
install:
	$(UV) sync

## migrate: alembic upgrade head + idempotent Procrastinate schema install
migrate:
	$(PYTHON) -m app.db setup

## setup: alias for migrate
setup: migrate

## web: run FastAPI with uvicorn (PORT env overrides 8000)
web:
	$(UV) run uvicorn app.main:app --host 0.0.0.0 --port $${PORT:-8000}

## worker: run Procrastinate worker (python -m app.worker)
worker:
	$(PYTHON) -m app.worker

## test: pytest (spins up a temporary local PostgreSQL when available)
test:
	$(UV) run pytest

## lint: ruff check
lint:
	$(UV) run ruff check .

## check: lint + tests
check: lint test

## openapi: export OpenAPI schema to stdout
openapi:
	$(PYTHON) scripts/export_openapi.py

## db-start/db-stop: disposable local PostgreSQL 16 cluster (no Docker)
db-start:
	./scripts/local_pg.sh start

db-stop:
	./scripts/local_pg.sh stop
