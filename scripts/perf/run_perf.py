"""Repeatable performance experiment for the Super Atoms backend.

Runs an isolated stack (temporary PostgreSQL cluster + migrated schema +
deterministic seed + real uvicorn process serving the real app with SQL
instrumentation), then measures:

- cold: one sequential request per endpoint on a freshly started server
- warm: fixed sample counts at two concurrency levels (default 10 and 50)

Per endpoint it records p50/p95/p99, throughput, error rate, response bytes
and SQL query count (SQLAlchemy per-request listener). Slow SQL is captured
separately. Frontend bundle sizes come from a real ``pnpm build``.

Usage:
    uv run python scripts/perf/run_perf.py --label baseline
    uv run python scripts/perf/run_perf.py --label optimized --skip-frontend-build
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import math
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[2]
PERF_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"
PYTHON = sys.executable


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _git_head() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _start_postgres(tmpdir: Path) -> tuple[str, int]:
    initdb = shutil.which("initdb")
    pg_ctl = shutil.which("pg_ctl")
    if not initdb or not pg_ctl:
        raise RuntimeError("PostgreSQL binaries initdb/pg_ctl are required")
    port = _free_port()
    data_dir = tmpdir / "pgdata"
    log_file = tmpdir / "postgres.log"
    subprocess.run(
        [
            initdb,
            "-D",
            str(data_dir),
            "-U",
            "postgres",
            "--auth=trust",
            "--encoding=UTF8",
            "--locale=C",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            pg_ctl,
            "-D",
            str(data_dir),
            "-l",
            str(log_file),
            "-o",
            f"-p {port} -k {tmpdir} -c listen_addresses=127.0.0.1 -c max_connections=200",
            "-w",
            "start",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    admin_url = f"postgresql://postgres@127.0.0.1:{port}/postgres"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute("CREATE DATABASE super_atoms_perf")
    return f"postgresql://postgres@127.0.0.1:{port}/super_atoms_perf", port


def _stop_postgres(tmpdir: Path) -> None:
    data_dir = tmpdir / "pgdata"
    pg_ctl = shutil.which("pg_ctl")
    if pg_ctl and (data_dir / "PG_VERSION").exists():
        subprocess.run(
            [pg_ctl, "-D", str(data_dir), "-m", "immediate", "stop"],
            capture_output=True,
            text=True,
        )


def _run_frontend_build() -> dict[str, Any]:
    started = time.perf_counter()
    result = subprocess.run(
        ["pnpm", "build"],
        cwd=FRONTEND_DIR,
        capture_output=True,
        text=True,
        timeout=300,
    )
    elapsed = time.perf_counter() - started
    return {
        "returncode": result.returncode,
        "seconds": round(elapsed, 2),
        "stdout_tail": result.stdout[-4000:],
        "stderr_tail": result.stderr[-2000:],
    }


def _analyze_frontend_dist() -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    totals = {"raw_bytes": 0, "gzip_bytes": 0}
    by_kind: dict[str, dict[str, int]] = {}
    for path in sorted(FRONTEND_DIST.rglob("*")):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        gz = gzip.compress(raw, compresslevel=6)
        rel = path.relative_to(FRONTEND_DIST).as_posix()
        suffix = path.suffix.lower()
        kind = (
            "js"
            if suffix in {".js", ".mjs"}
            else "css"
            if suffix == ".css"
            else "html"
            if suffix in {".html", ".htm"}
            else "other"
        )
        entry = {
            "path": rel,
            "kind": kind,
            "raw_bytes": len(raw),
            "gzip_bytes": len(gz),
        }
        files.append(entry)
        totals["raw_bytes"] += len(raw)
        totals["gzip_bytes"] += len(gz)
        bucket = by_kind.setdefault(kind, {"raw_bytes": 0, "gzip_bytes": 0, "files": 0})
        bucket["raw_bytes"] += len(raw)
        bucket["gzip_bytes"] += len(gz)
        bucket["files"] += 1
    files.sort(key=lambda item: item["raw_bytes"], reverse=True)
    largest_js = next((item for item in files if item["kind"] == "js"), None)
    return {
        "total": totals,
        "by_kind": by_kind,
        "file_count": len(files),
        "largest_files": files[:12],
        "largest_js_path": largest_js["path"] if largest_js else None,
    }


@dataclass
class Endpoint:
    name: str
    method: str
    path: str
    headers: dict[str, str] = field(default_factory=dict)
    body: Any | None = None
    expected_statuses: tuple[int, ...] = (200,)
    rotate_paths: list[str] | None = None


def _percentile(sorted_values: list[float], quantile: float) -> float:
    if not sorted_values:
        return 0.0
    rank = max(1, math.ceil(quantile * len(sorted_values)))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def _summarize(samples: list[dict[str, Any]], wall_seconds: float) -> dict[str, Any]:
    latencies = sorted(float(sample["ms"]) for sample in samples)
    errors = [sample for sample in samples if not sample["ok"]]
    sql_counts = [
        int(sample["sql_count"])
        for sample in samples
        if sample.get("sql_count") is not None
    ]
    sql_ms = [
        float(sample["sql_ms"])
        for sample in samples
        if sample.get("sql_ms") is not None
    ]
    sizes = [
        int(sample["bytes"]) for sample in samples if sample.get("bytes") is not None
    ]
    status_counts = Counter(str(sample["status"]) for sample in samples)
    return {
        "samples": len(samples),
        "errors": len(errors),
        "error_rate": round(len(errors) / len(samples), 6) if samples else 0.0,
        "status_counts": dict(status_counts),
        "wall_seconds": round(wall_seconds, 4),
        "rps": round(len(samples) / wall_seconds, 2) if wall_seconds > 0 else 0.0,
        "ms": {
            "min": round(latencies[0], 3) if latencies else 0.0,
            "mean": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
            "p50": round(_percentile(latencies, 0.50), 3),
            "p95": round(_percentile(latencies, 0.95), 3),
            "p99": round(_percentile(latencies, 0.99), 3),
            "max": round(latencies[-1], 3) if latencies else 0.0,
        },
        "sql": {
            "avg_per_request": round(sum(sql_counts) / len(sql_counts), 2)
            if sql_counts
            else None,
            "max_per_request": max(sql_counts) if sql_counts else None,
            "avg_ms_per_request": round(sum(sql_ms) / len(sql_ms), 3)
            if sql_ms
            else None,
        },
        "response_bytes": {
            "mean": round(sum(sizes) / len(sizes), 1) if sizes else None,
            "max": max(sizes) if sizes else None,
        },
        "error_samples": [
            {"status": sample["status"], "error": sample.get("error")}
            for sample in errors[:5]
        ],
    }


async def _request_once(
    client: httpx.AsyncClient,
    endpoint: Endpoint,
    index: int,
    base_url: str,
) -> dict[str, Any]:
    path = endpoint.path
    if endpoint.rotate_paths:
        path = endpoint.rotate_paths[index % len(endpoint.rotate_paths)]
    headers = dict(endpoint.headers)
    if endpoint.method == "POST":
        headers.setdefault("Origin", base_url)
    started = time.perf_counter()
    try:
        response = await client.request(
            endpoint.method,
            f"{base_url}{path}",
            headers=headers,
            json=endpoint.body,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        sql_count = response.headers.get("x-perf-sql-count")
        sql_ms = response.headers.get("x-perf-sql-ms")
        body_len = response.headers.get("content-length")
        ok = response.status_code in endpoint.expected_statuses
        return {
            "ok": ok,
            "status": response.status_code,
            "ms": round(elapsed_ms, 3),
            "sql_count": int(sql_count) if sql_count is not None else None,
            "sql_ms": float(sql_ms) if sql_ms is not None else None,
            "bytes": int(body_len) if body_len is not None else len(response.content),
            "error": None
            if ok
            else f"unexpected status {response.status_code}: {response.text[:200]}",
        }
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return {
            "ok": False,
            "status": 0,
            "ms": round(elapsed_ms, 3),
            "sql_count": None,
            "sql_ms": None,
            "bytes": None,
            "error": repr(exc),
        }


async def _load_run(
    endpoint: Endpoint,
    *,
    concurrency: int,
    samples: int,
    base_url: str,
) -> tuple[list[dict[str, Any]], float]:
    started = time.perf_counter()
    results: list[dict[str, Any]] = []
    next_index = 0
    lock = asyncio.Lock()

    async def worker(worker_id: int) -> None:
        nonlocal next_index
        async with httpx.AsyncClient(
            timeout=60.0,
            trust_env=False,
            limits=httpx.Limits(
                max_connections=concurrency, max_keepalive_connections=concurrency
            ),
        ) as client:
            while True:
                async with lock:
                    if next_index >= samples:
                        return
                    index = next_index
                    next_index += 1
                results.append(await _request_once(client, endpoint, index, base_url))

    await asyncio.gather(*(worker(i) for i in range(concurrency)))
    wall = time.perf_counter() - started
    return results, wall


async def _warmup(endpoint: Endpoint, base_url: str, rounds: int = 5) -> None:
    async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
        for index in range(rounds):
            sample = await _request_once(client, endpoint, index, base_url)
            if not sample["ok"]:
                raise RuntimeError(f"warmup failed for {endpoint.name}: {sample}")


async def _cold_run(endpoints: list[Endpoint], base_url: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
        for endpoint in endpoints:
            sample = await _request_once(client, endpoint, 0, base_url)
            results[endpoint.name] = sample
    return results


class ServerProcess:
    def __init__(self, env: dict[str, str], port: int, log_path: Path) -> None:
        self.env = env
        self.port = port
        self.log_path = log_path
        self.proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        with open(self.log_path, "a", encoding="utf-8") as log_handle:
            self.proc = subprocess.Popen(
                [PYTHON, str(PERF_DIR / "perf_server.py")],
                cwd=ROOT,
                env=self.env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
        deadline = time.monotonic() + 30.0
        url = f"http://127.0.0.1:{self.port}/health/live"
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"server exited early ({self.proc.returncode}): {self._tail()}"
                )
            try:
                response = httpx.get(url, timeout=1.0, trust_env=False)
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError(f"server did not become ready: {self._tail()}")

    def _tail(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8")[-3000:]
        except OSError:
            return ""

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


def _endpoints(seed: dict[str, Any], base_url: str, dist: dict[str, Any]) -> list[Endpoint]:
    cookie = {"Cookie": f"sa_owner={seed['owner_token']}"}
    project_id = seed["default_project_id"]
    conversation_id = seed["conversation_id"]
    version_id = seed["version_id"]
    app_host = f"{seed['published_slug']}.perf.local"
    largest_js = dist.get("largest_js_path")
    endpoints = [
        Endpoint("GET /health/live", "GET", "/health/live"),
        Endpoint("GET /api/session", "GET", "/api/session", headers=cookie),
        Endpoint("GET /api/home", "GET", "/api/home", headers=cookie),
        Endpoint("GET /api/projects", "GET", "/api/projects", headers=cookie),
        Endpoint(
            "GET /api/projects/{id}",
            "GET",
            f"/api/projects/{project_id}",
            headers=cookie,
        ),
        Endpoint(
            "GET /api/projects/{id}/overview",
            "GET",
            f"/api/projects/{project_id}/overview",
            headers=cookie,
        ),
        Endpoint(
            "GET /api/conversations/{id}/messages",
            "GET",
            f"/api/conversations/{conversation_id}/messages",
            headers=cookie,
        ),
        Endpoint(
            "POST /api/conversations/{id}/messages",
            "POST",
            f"/api/conversations/{conversation_id}/messages",
            headers=cookie,
            body={"content": "perf enqueue probe"},
            expected_statuses=(202,),
            rotate_paths=[
                f"/api/conversations/{cid}/messages"
                for cid in seed["post_conversation_ids"]
            ],
        ),
        Endpoint(
            "GET /api/projects/{id}/versions/tree",
            "GET",
            f"/api/projects/{project_id}/versions/tree",
            headers=cookie,
        ),
        Endpoint(
            "GET /api/versions/{id}",
            "GET",
            f"/api/versions/{version_id}",
            headers=cookie,
        ),
        Endpoint(
            "GET / (SPA index)",
            "GET",
            "/",
        ),
        Endpoint(
            "GET /app-host / (published index)",
            "GET",
            "/",
            headers={"Host": app_host},
        ),
        Endpoint(
            "GET /app-host /assets/app.js",
            "GET",
            "/assets/app.js",
            headers={"Host": app_host},
        ),
    ]
    if largest_js:
        endpoints.append(
            Endpoint(
                f"GET /{largest_js} (SPA asset)",
                "GET",
                f"/{largest_js}",
            )
        )
    return endpoints


def _load_slow_sql(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"count": 0, "top": []}
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        sql = str(row.get("sql", ""))
        key = sql[:160]
        bucket = grouped.setdefault(key, {"sql": key, "count": 0, "max_ms": 0.0, "sum_ms": 0.0})
        bucket["count"] += 1
        bucket["max_ms"] = max(bucket["max_ms"], float(row.get("ms", 0.0)))
        bucket["sum_ms"] += float(row.get("ms", 0.0))
    top = sorted(grouped.values(), key=lambda item: item["max_ms"], reverse=True)[:15]
    for item in top:
        item["max_ms"] = round(item["max_ms"], 3)
        item["avg_ms"] = round(item["sum_ms"] / item["count"], 3)
        item.pop("sum_ms", None)
    return {"count": len(rows), "top": top}


async def _async_main(args: argparse.Namespace) -> int:
    tmpdir = Path(tempfile.mkdtemp(prefix="super-atoms-perf-"))
    server: ServerProcess | None = None
    results: dict[str, Any] = {}
    try:
        db_url, _pg_port = _start_postgres(tmpdir)
        api_port = _free_port()
        base_url = f"http://127.0.0.1:{api_port}"
        slow_sql_log = tmpdir / "slow_sql.jsonl"
        seed_path = tmpdir / "seed.json"
        env = os.environ.copy()
        env.update(
            {
                "DATABASE_URL": db_url,
                "DATA_DIR": str(tmpdir / "data"),
                "ASSET_STORE": "local",
                "FRONTEND_DIST_DIR": str(FRONTEND_DIST),
                "SYSTEM_LLM_API_KEY": "sk-perf-placeholder-not-a-real-key",
                "SYSTEM_LLM_API_KEY_REF": "SYSTEM_LLM_API_KEY",
                "SYSTEM_LLM_MODEL": "deepseek-chat",
                "PUBLIC_BASE_URL": base_url,
                "PUBLIC_APP_DOMAIN": "perf.local",
                "LOG_LEVEL": "WARNING",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": str(ROOT),
                "PORT": str(api_port),
                "PERF_SLOW_SQL_LOG": str(slow_sql_log),
                "PERF_SLOW_SQL_MS": str(args.slow_sql_ms),
            }
        )

        frontend_build: dict[str, Any] | None = None
        if not args.skip_frontend_build:
            frontend_build = _run_frontend_build()
            if frontend_build["returncode"] != 0:
                raise RuntimeError(f"frontend build failed: {frontend_build}")
        dist = _analyze_frontend_dist()

        seed_run = await asyncio.to_thread(
            subprocess.run,
            [PYTHON, "-m", "scripts.perf.seed", "--out", str(seed_path)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if seed_run.returncode != 0:
            raise RuntimeError(f"seed failed: {seed_run.stdout}\n{seed_run.stderr}")
        seed = json.loads(seed_path.read_text(encoding="utf-8"))

        endpoints = _endpoints(seed, base_url, dist)
        if args.only:
            endpoints = [
                endpoint
                for endpoint in endpoints
                if any(token in endpoint.name for token in args.only)
            ]
            if not endpoints:
                raise RuntimeError(f"no endpoints matched --only {args.only}")
        metadata = {
            "label": args.label,
            "timestamp": datetime.now(UTC).isoformat(),
            "git_head": _git_head(),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "db_url": "postgresql://postgres@127.0.0.1:<ephemeral>/super_atoms_perf",
            "dataset": {
                "projects": seed["project_count"],
                "issues_per_project": 15,
                "versions_primary": 20,
                "messages_primary": 50,
                "post_conversations": len(seed["post_conversation_ids"]),
            },
            "concurrency": args.concurrency,
            "samples": args.samples,
            "warmup_rounds": args.warmup_rounds,
            "only": args.only,
            "percentile_method": "nearest-rank",
            "cold_definition": (
                "one sequential request per endpoint on a fresh server process"
            ),
            "warm_definition": (
                "fixed sample count per endpoint after warmup on a fresh server process"
            ),
            "sql_count_scope": (
                "SQLAlchemy engine queries per request "
                "(excludes Procrastinate psycopg enqueue)"
            ),
            "frontend_build": frontend_build,
            "frontend_dist": dist,
        }

        # Cold pass on a fresh server.
        server = ServerProcess(env, api_port, tmpdir / "server-cold.log")
        server.start()
        cold = await _cold_run(endpoints, base_url)
        server.stop()
        server = None

        # Warm pass on a fresh server.
        server = ServerProcess(env, api_port, tmpdir / "server-warm.log")
        server.start()
        for endpoint in endpoints:
            await _warmup(endpoint, base_url, rounds=args.warmup_rounds)
        warm: dict[str, Any] = {}
        for endpoint in endpoints:
            runs: dict[str, Any] = {}
            for concurrency, samples in zip(args.concurrency, args.samples, strict=True):
                await _warmup(endpoint, base_url, rounds=args.warmup_rounds)
                sample_rows, wall = await _load_run(
                    endpoint,
                    concurrency=concurrency,
                    samples=samples,
                    base_url=base_url,
                )
                runs[str(concurrency)] = _summarize(sample_rows, wall)
            warm[endpoint.name] = runs
        server.stop()
        server = None

        results = {
            "metadata": metadata,
            "cold": cold,
            "warm": warm,
            "slow_sql": _load_slow_sql(slow_sql_log),
        }
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
        await asyncio.to_thread(out_path.write_text, payload, encoding="utf-8")
        _print_summary(results)
        print(f"\nwrote {out_path}")
        return 0
    finally:
        if server is not None:
            server.stop()
        _stop_postgres(tmpdir)
        shutil.rmtree(tmpdir, ignore_errors=True)


def _print_summary(results: dict[str, Any]) -> None:
    metadata = results["metadata"]
    first_concurrency = str(metadata["concurrency"][0])
    print(
        f"label={metadata['label']} git_head={metadata['git_head']} "
        f"cpus={metadata['cpu_count']} python={metadata['python']}"
    )
    print(
        f"dataset={metadata['dataset']} concurrency={metadata['concurrency']} "
        f"samples={metadata['samples']}"
    )
    frontend = metadata["frontend_dist"]
    print(
        f"frontend: {frontend['total']['raw_bytes']} bytes raw / "
        f"{frontend['total']['gzip_bytes']} bytes gzip across {frontend['file_count']} files"
    )
    header = (
        f"{'endpoint':<46} {'cold ms':>8} {'sql':>4} "
        + " ".join(
            f"c{c} p50/p95/p99 rps err sql" for c in metadata["concurrency"]
        )
    )
    print(header)
    for name, suite in results["warm"].items():
        cold = results["cold"][name]
        cells = []
        for concurrency in metadata["concurrency"]:
            row = suite[str(concurrency)]
            cells.append(
                f"{row['ms']['p50']:.2f}/{row['ms']['p95']:.2f}/{row['ms']['p99']:.2f} "
                f"{row['rps']:.0f} {row['error_rate'] * 100:.1f}% "
                f"{row['sql']['avg_per_request']}"
            )
        print(
            f"{name:<46} {cold['ms']:>8.2f} {cold.get('sql_count')!s:>4} "
            + " | ".join(cells)
        )
    print(f"first concurrency column: c{first_concurrency}")
    slow = results["slow_sql"]
    print(f"slow SQL records: {slow['count']}")
    for item in slow["top"][:5]:
        print(f"  {item['max_ms']}ms x{item['count']} {item['sql'][:110]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--concurrency", default="10,50")
    parser.add_argument(
        "--samples",
        default="100,300",
        help="comma-separated sample counts matching --concurrency",
    )
    parser.add_argument("--warmup-rounds", type=int, default=5)
    parser.add_argument("--slow-sql-ms", type=float, default=5.0)
    parser.add_argument("--skip-frontend-build", action="store_true")
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="only run endpoints whose display name contains one of these substrings",
    )
    args = parser.parse_args()
    args.concurrency = [int(value) for value in args.concurrency.split(",")]
    args.samples = [int(value) for value in args.samples.split(",")]
    if len(args.concurrency) != len(args.samples):
        parser.error("--concurrency and --samples must have the same length")
    if args.out is None:
        args.out = PERF_DIR / "results" / f"{args.label}.json"
    return asyncio.run(_async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
