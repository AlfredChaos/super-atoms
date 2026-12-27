# T0-02 — Procrastinate + Alembic spike

验证 Procrastinate（PostgreSQL 队列）与 Alembic 迁移共存，以及任务领取、重试、锁、周期扫描、幂等和优雅退出。结论与证据见 [`docs/implementation/spikes/T0-02.md`](../../docs/implementation/spikes/T0-02.md)。

## 环境

- Python 3.12+（实测 uv 管理的 3.13.7）
- PostgreSQL（实测 16.16，本机或 Docker 均可）
- `uv`

## 快速开始

```sh
cd spikes/t0-02-procrastinate
export DATABASE_URL='postgresql://USER@HOST:PORT/DBNAME'
uv sync
uv run python -m app.db setup      # Alembic 基线迁移 + Procrastinate schema 安装（可重复执行）
```

`python -m app.db setup` 做两件事：`alembic upgrade head`，以及在 `public` schema 中安装一次 Procrastinate schema。第二次执行会打印 `procrastinate: already-present` 并正常退出。

> 注意：`pytest` 会 `DROP SCHEMA public CASCADE` 并重建，以确保每个用例从空库开始。只对一次性测试数据库运行测试，不要指向开发/生产库。

## 运行 worker

```sh
export DATABASE_URL='postgresql://USER@HOST:PORT/DBNAME'
uv run python -m app.worker
```

- 停止：发送 `SIGTERM` 或 `SIGINT`，worker 停止领取并等待正在执行的任务结束后退出（退出码 0）。
- 配置：`WORKER_CONCURRENCY`（默认 2）、`WORKER_QUEUES`（逗号分隔，默认全部队列）、`WORKER_SHUTDOWN_GRACE_SECONDS`（可选）、`WORKER_POLL_INTERVAL`（默认 1.0 秒）、`LOG_LEVEL`（默认 INFO）。

## 任务

| 任务名 | 作用 | 重试 / 锁 |
|---|---|---|
| `process_inbox` | 占位收件箱处理：按 `dedupe_key` 唯一约束只产生一次副作用 | 重试最多 3 次，间隔 1 秒；可配 `queueing_lock` 去重排队 |
| `build_version` | 占位版本构建（sleep 模拟耗时），记录开始/结束时间 | 投递时 `.configure(lock="build:<version_id>")`，同一版本串行 |
| `run_eval` | 占位评测；`always_fail=True` 用于验证重试耗尽 | 最多重试 1 次，间隔 0 秒 |
| `schedule_scan` | 周期扫描占位任务，写入 `spike_periodic_ticks` | `* * * * * */2`（每 2 秒，仅 spike；生产用每分钟） |

投递示例：

```python
from app.tasks import app, process_inbox, build_version

with app.open():
    process_inbox.defer(dedupe_key="inbox-1", simulate_failures=1)
    process_inbox.defer(dedupe_key="inbox-1")  # 重复投递，只产生一次副作用
    build_version.configure(lock="build:v1").defer(version_id="v1", duration=0.6)
```

## 验收测试

```sh
export DATABASE_URL='postgresql://USER@HOST:PORT/DISPOSABLE_TEST_DB'
uv run pytest -sv
```

覆盖：空库初始化可重复 + `alembic check` 无漂移、Procrastinate schema 先装后 Alembic、任务执行/重试记录/锁/重复投递幂等、双 worker 周期扫描、运行中任务收到 `SIGTERM` 的优雅退出。

## 目录

- `app/db.py` — 幂等的 `setup`（Alembic + Procrastinate schema）、异步查询辅助
- `app/tasks.py` — Procrastinate `App` 与最小任务集
- `app/worker.py` — `python -m app.worker` 入口
- `app/models.py` — SQLAlchemy `MetaData`（给 Alembic autogenerate 比对）
- `alembic/` — 基线迁移与 `env.py`（过滤 `procrastinate_*` 表）
- `tests/` — 端到端验收测试
