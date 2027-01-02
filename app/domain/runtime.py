# ruff: noqa: RUF001 - Chinese quota message keeps its native punctuation.
"""L3/L4 runtime lifecycle state machine, adapter contract, service and watchdog (CAP-10c)."""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as dt_time
from typing import Any, Protocol

from sqlalchemy import Engine, and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domain.locks import lock_project, lock_quota_owner
from app.domain.models import Project, RuntimeInstance
from app.domain.serialize import normalize_utc

logger = logging.getLogger("super_atoms.runtime")

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "sleeping": frozenset({"waking"}), "waking": frozenset({"running", "wake_failed", "stopping"}),
    "running": frozenset({"stopping", "failed"}), "stopping": frozenset({"sleeping", "failed"}),
    "failed": frozenset({"waking"}), "wake_failed": frozenset({"waking"}),
}
WAKE_RETRY_SECONDS = 1
WAKE_TIMEOUT_GRACE_SECONDS = 5  # wake_started_at commits before adapter.wake starts


class RuntimeTransitionError(ValueError):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"invalid runtime transition: {current} -> {target}")
        self.current, self.target = current, target


class RuntimeAdapterError(RuntimeError):
    pass


class RuntimeAdapterTimeout(RuntimeAdapterError):
    pass


@dataclass(frozen=True)
class RuntimeLaunchSpec:
    runtime_id: str
    project_id: str
    owner_token_hash: str
    version_id: str | None
    tier: str


@dataclass(frozen=True)
class RuntimeCallResult:
    state: str  # running | waking | stopped | failed
    detail: str | None = None
    cpu_seconds: float = 0.0
    output: Any = None


class RuntimeAdapter(Protocol):
    """L3/L4 adapter contract: bound every call by timeout_seconds; never call back into DB."""

    tier: str

    def wake(self, spec: RuntimeLaunchSpec, *, timeout_seconds: float) -> RuntimeCallResult: ...

    def stop(self, runtime_id: str, *, timeout_seconds: float) -> RuntimeCallResult: ...

    def status(self, runtime_id: str) -> RuntimeCallResult: ...

    def invoke(
        self, spec: RuntimeLaunchSpec, payload: dict[str, Any], *, timeout_seconds: float
    ) -> RuntimeCallResult: ...


class StubRuntimeAdapter:
    """Deterministic in-memory L3/L4 fake for contract tests (no processes/containers)."""

    def __init__(
        self, *, tier: str = "L4", wake_state: str = "running", stop_state: str = "stopped",
        invoke_state: str = "running", cpu_seconds: float = 0.5, wake_delay: float = 0.0,
        stop_delay: float = 0.0, invoke_delay: float = 0.0, auto_ready: bool = True,
    ) -> None:
        self.tier, self.wake_state, self.stop_state = tier, wake_state, stop_state
        self.invoke_state, self.cpu_seconds = invoke_state, cpu_seconds
        self.wake_delay, self.stop_delay, self.invoke_delay = wake_delay, stop_delay, invoke_delay
        self.auto_ready = auto_ready
        self.wake_calls = self.stop_calls = self.invoke_calls = 0
        self._status: dict[str, str] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _wait(delay: float, timeout_seconds: float, action: str) -> None:
        if delay <= 0:
            return
        if delay > timeout_seconds:
            raise RuntimeAdapterTimeout(f"{action} timed out")
        time.sleep(delay)

    @staticmethod
    def _check(action: str, mode: str) -> None:
        if mode == "timeout":
            raise RuntimeAdapterTimeout(f"{action} timed out")
        if mode == "failed":
            raise RuntimeAdapterError(f"{action} failed")

    def wake(self, spec: RuntimeLaunchSpec, *, timeout_seconds: float) -> RuntimeCallResult:
        with self._lock:
            self.wake_calls, mode = self.wake_calls + 1, self.wake_state
        self._wait(self.wake_delay, timeout_seconds, "wake")
        self._check("wake", mode)
        with self._lock:
            self._status[spec.runtime_id] = "waking" if mode == "waking" else "running"
        return RuntimeCallResult(state=mode)

    def status(self, runtime_id: str) -> RuntimeCallResult:
        with self._lock:
            value = self._status.get(runtime_id, "stopped")
            if value == "waking" and self.auto_ready:
                value = self._status[runtime_id] = "running"
        return RuntimeCallResult(state=value)

    def stop(self, runtime_id: str, *, timeout_seconds: float) -> RuntimeCallResult:
        with self._lock:
            self.stop_calls, mode = self.stop_calls + 1, self.stop_state
        self._wait(self.stop_delay, timeout_seconds, "stop")
        self._check("stop", mode)
        if mode == "stopped":
            with self._lock:
                self._status[runtime_id] = "stopped"
        return RuntimeCallResult(state=mode)

    def invoke(
        self, spec: RuntimeLaunchSpec, payload: dict[str, Any], *, timeout_seconds: float
    ) -> RuntimeCallResult:
        with self._lock:
            self.invoke_calls += 1
            mode, cpu = self.invoke_state, self.cpu_seconds
        self._wait(self.invoke_delay, timeout_seconds, "invoke")
        self._check("invoke", mode)
        if mode != "running":
            return RuntimeCallResult(state=mode)
        output = {"echo": payload, "runtime_id": spec.runtime_id}
        return RuntimeCallResult(state="running", cpu_seconds=cpu, output=output)


_ADAPTERS: dict[str, StubRuntimeAdapter] = {}


def get_runtime_adapter(tier: str = "L4") -> RuntimeAdapter:
    if tier not in ("L3", "L4"):
        raise ValueError(f"unsupported runtime tier: {tier}")
    return _ADAPTERS.setdefault(tier, StubRuntimeAdapter(tier=tier))


@dataclass
class RuntimeRequestResult:
    state: str
    ready: bool
    retryable: bool
    instance: RuntimeInstance
    retry_after_seconds: int | None = None
    executed: bool = False
    output: Any = None
    error: str | None = None


def _session_factory(session: Session) -> sessionmaker[Session]:
    # Independent short transactions; caller session must hold no uncommitted writes/row locks.
    bind = session.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _launch_spec(instance: RuntimeInstance) -> RuntimeLaunchSpec:
    version = str(instance.version_id) if instance.version_id else None
    return RuntimeLaunchSpec(str(instance.id), str(instance.project_id),
                             instance.owner_token_hash, version, instance.tier)


def transition_runtime(
    instance: RuntimeInstance, target: str, *, now: datetime | None = None,
    reason: str | None = None,
) -> RuntimeInstance:
    current = instance.state
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise RuntimeTransitionError(current, target)
    current_time = normalize_utc(now)
    instance.state, instance.updated_at = target, current_time
    if target == "waking":
        instance.wake_started_at = current_time
        instance.wake_attempts = (instance.wake_attempts or 0) + 1
        instance.failure_reason = None
    elif target == "running":
        instance.started_at, instance.stopped_at, instance.failure_reason = current_time, None, None
    elif target == "sleeping":
        instance.idle_deadline, instance.stopped_at = None, current_time
        instance.failure_reason = None
    elif target in ("wake_failed", "failed"):
        instance.failure_reason = (reason or target)[:500]
    logger.info("runtime state transition", extra={
        "action": "runtime_state_transition", "project_id": str(instance.project_id),
        "runtime_id": str(instance.id) if instance.id else None,
        "from_state": current, "to_state": target, "reason": reason})
    return instance


def _mark_active(instance: RuntimeInstance, current: datetime, settings: Settings) -> None:
    idle = max(1, int(settings.runtime_idle_timeout_seconds))
    instance.last_active_at = instance.updated_at = current
    instance.idle_deadline = current + timedelta(seconds=idle)


def _record_cpu(instance: RuntimeInstance, cpu_seconds: float, current: datetime) -> None:
    if cpu_seconds <= 0:
        return
    day = current.date()
    if instance.usage_day != day:
        instance.usage_day, instance.cpu_seconds_used = day, 0.0
    instance.cpu_seconds_used = float(instance.cpu_seconds_used or 0.0) + float(cpu_seconds)


def _check_cpu_quota(
    session: Session, owner_token_hash: str, project_id: Any, current: datetime,
    settings: Settings,
) -> None:
    limit = max(0, int(settings.quota_runtime_cpu_seconds_per_owner))
    if limit <= 0:
        return
    day = current.date()
    rows = select(func.coalesce(func.sum(RuntimeInstance.cpu_seconds_used), 0.0)).where(
        RuntimeInstance.owner_token_hash == owner_token_hash, RuntimeInstance.usage_day == day
    )
    used = float(session.scalar(rows) or 0.0)
    if used < limit:
        return
    logger.warning("quota rejected", extra={
        "action": "quota_rejected", "error_code": "runtime_quota_exceeded",
        "quota_scope": "owner_daily_cpu_seconds", "limit": limit, "used": used,
        "project_id": str(project_id) if project_id is not None else None})
    next_day = datetime.combine(day + timedelta(days=1), dt_time.min, tzinfo=UTC)
    retry_after = max(1, math.ceil((next_day - current).total_seconds()))
    details = {"scope": "owner_daily_cpu_seconds", "limit": limit, "used": used,
               "reset_at": next_day.isoformat(), "retryable": True,
               "retry_after_seconds": retry_after}
    message = (f"运行时 CPU 配额已用尽（{used:.2f}/{limit} CPU-秒），请次日重试或"
               "联系管理员调高 QUOTA_RUNTIME_CPU_SECONDS_PER_OWNER。")
    raise AppError("runtime_quota_exceeded", message, status_code=429, details=details,
                   headers={"Retry-After": str(retry_after)})


def _lock_instance(tx: Session, instance_id: Any, *, skip_locked: bool = False):
    stmt = (select(RuntimeInstance).where(RuntimeInstance.id == instance_id)
            .with_for_update(skip_locked=skip_locked))
    return tx.execute(stmt.execution_options(populate_existing=True)).scalar_one_or_none()


def _get_or_create_instance(
    tx: Session, project: Project, tier: str, settings: Settings
) -> RuntimeInstance:
    instance = tx.execute(
        select(RuntimeInstance).where(RuntimeInstance.project_id == project.id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if instance is not None:
        return instance
    instance = RuntimeInstance(
        project_id=project.id, owner_token_hash=project.owner_token_hash, tier=tier,
        version_id=project.published_version_id or project.head_version_id, state="sleeping",
        wake_attempts=0, cpu_seconds_used=0.0,
        max_run_seconds=max(1, int(settings.quota_runtime_max_run_seconds)),
    )
    tx.add(instance)
    tx.flush()
    return instance


def _ready(instance: RuntimeInstance, *, executed: bool = False, output: Any = None):
    return RuntimeRequestResult("running", True, False, instance, executed=executed, output=output)


def _pending(instance: RuntimeInstance, state: str, error: str | None = None):
    return RuntimeRequestResult(state, False, True, instance, WAKE_RETRY_SECONDS, error=error)


def _result_from_state(instance: RuntimeInstance) -> RuntimeRequestResult:
    if instance.state == "running":
        return _ready(instance)
    return _pending(instance, instance.state, instance.failure_reason)


def _call_stop(adapter: RuntimeAdapter, rid: str, settings: Settings) -> tuple[bool, str | None]:
    try:
        timeout = float(settings.runtime_stop_timeout_seconds)
        outcome = adapter.stop(rid, timeout_seconds=timeout)
    except (TimeoutError, RuntimeAdapterError) as exc:
        return False, str(exc) or exc.__class__.__name__
    if outcome.state != "stopped":
        return False, outcome.detail or outcome.state
    return True, None


def _finalize_stop(factory: sessionmaker[Session], snapshot: RuntimeInstance, stopped: bool,
                   error: str | None, current: datetime, reason: str) -> RuntimeInstance | None:
    with factory() as tx:
        lock_project(tx, snapshot.project_id)
        instance = _lock_instance(tx, snapshot.id)
        if instance is None:
            tx.commit()
            return None
        if instance.state != "stopping":
            tx.commit()
            return instance
        if stopped:
            transition_runtime(instance, "sleeping", now=current, reason=reason)
        else:
            text = error or "unknown"
            instance.failure_reason, instance.updated_at = f"stop_failed: {text}"[:500], current
            logger.warning("runtime stop failed", extra={
                "action": "runtime_stop_failed", "runtime_id": str(instance.id),
                "project_id": str(instance.project_id), "error": text})
        tx.flush()
        tx.commit()
        return instance


def _stop_instance(
    factory: sessionmaker[Session], snapshot: RuntimeInstance, settings: Settings,
    current: datetime, adapter: RuntimeAdapter, reason: str,
) -> RuntimeInstance | None:
    stopped, error = _call_stop(adapter, str(snapshot.id), settings)
    return _finalize_stop(factory, snapshot, stopped, error, current, reason)


def _is_expired(instance: RuntimeInstance, current: datetime, settings: Settings) -> str | None:
    max_run = max(1, int(instance.max_run_seconds or settings.quota_runtime_max_run_seconds))
    if instance.started_at and instance.started_at + timedelta(seconds=max_run) <= current:
        return "max_run"
    if instance.idle_deadline is not None and instance.idle_deadline <= current:
        return "idle_timeout"
    return None


def _wake_expired(instance: RuntimeInstance, current: datetime, settings: Settings) -> bool:
    started = instance.wake_started_at or instance.updated_at
    timeout = int(settings.runtime_wake_timeout_seconds) + WAKE_TIMEOUT_GRACE_SECONDS
    return started + timedelta(seconds=timeout) <= current


def _finalize_wake(factory: sessionmaker[Session], snapshot: RuntimeInstance, settings: Settings,
                   current: datetime, outcome_state: str, cpu_seconds: float = 0.0,
                   error: str | None = None) -> RuntimeRequestResult:
    # wake_attempts fences stale outcomes; real adapters must be idempotent per runtime_id.
    with factory() as tx:
        lock_project(tx, snapshot.project_id)
        if outcome_state == "running":
            lock_quota_owner(tx, snapshot.owner_token_hash)
        instance = _lock_instance(tx, snapshot.id)
        if instance is None:
            tx.commit()
            result = _pending(snapshot, "wake_failed" if error else "waking", error)
            return result
        attempt = int(snapshot.wake_attempts or 0)
        if instance.state != "waking" or (instance.wake_attempts or 0) != attempt:
            logger.info("stale wake ignored", extra={
                "action": "runtime_wake_stale_ignored", "runtime_id": str(instance.id),
                "project_id": str(instance.project_id), "attempt": attempt,
                "wake_attempts": instance.wake_attempts})
            result = _result_from_state(instance)
        elif outcome_state == "running":
            transition_runtime(instance, "running", now=current, reason="wake_ready")
            _record_cpu(instance, cpu_seconds, current)
            _mark_active(instance, current, settings)
            tx.flush()
            result = _ready(instance)
        elif error is not None:
            transition_runtime(instance, "wake_failed", now=current, reason=error)
            tx.flush()
            result = _pending(instance, "wake_failed", error)
        else:
            result = _pending(instance, "waking")
        tx.commit()
        return result


def _wake_instance(factory: sessionmaker[Session], snapshot: RuntimeInstance, settings: Settings,
                   current: datetime, adapter: RuntimeAdapter) -> RuntimeRequestResult:
    try:
        timeout = float(settings.runtime_wake_timeout_seconds)
        outcome = adapter.wake(_launch_spec(snapshot), timeout_seconds=timeout)
    except (TimeoutError, RuntimeAdapterError) as exc:
        text = str(exc) or exc.__class__.__name__
        return _finalize_wake(factory, snapshot, settings, current, "failed", error=text)
    if outcome.state == "running":
        return _finalize_wake(factory, snapshot, settings, current, "running",
                              float(outcome.cpu_seconds or 0.0))
    if outcome.state in ("failed", "stopped"):
        return _finalize_wake(factory, snapshot, settings, current, "failed",
                              error=outcome.detail or outcome.state)
    return _finalize_wake(factory, snapshot, settings, current, "waking")


def _poll_waking(factory: sessionmaker[Session], snapshot: RuntimeInstance, settings: Settings,
                 current: datetime, adapter: RuntimeAdapter) -> RuntimeRequestResult:
    deadline = time.monotonic() + 0.5
    while True:
        try:
            status = adapter.status(str(snapshot.id))
        except (TimeoutError, RuntimeAdapterError) as exc:
            text = str(exc) or exc.__class__.__name__
            return _finalize_wake(factory, snapshot, settings, current, "failed", error=text)
        if status.state == "running":
            return _finalize_wake(factory, snapshot, settings, current, "running")
        # Another worker may still be inside adapter.wake; poll briefly before loading again.
        if status.state in ("failed", "stopped") and time.monotonic() < deadline:
            time.sleep(0.02)
            continue
        return _finalize_wake(factory, snapshot, settings, current, "waking")


def ensure_runtime_ready(
    session: Session, project: Project, *, adapter: RuntimeAdapter | None = None,
    tier: str = "L4", now: datetime | None = None, settings: Settings | None = None,
) -> RuntimeRequestResult:
    """First request wakes sleeping; concurrent calls are idempotent; adapters run lock-free."""
    active = settings or get_settings()
    current = normalize_utc(now)
    if adapter is not None:
        tier = getattr(adapter, "tier", tier)
    active_adapter = adapter or get_runtime_adapter(tier)
    factory = _session_factory(session)
    project_id, owner = project.id, project.owner_token_hash
    for _ in range(3):
        stop_target = stop_reason = None
        with factory() as tx:
            lock_project(tx, project_id)
            lock_quota_owner(tx, owner)
            proj = tx.get(Project, project_id)
            if proj is None:
                raise AppError("project_not_found", "Project not found", status_code=404)
            instance = _get_or_create_instance(tx, proj, tier, active)
            _check_cpu_quota(tx, owner, project_id, current, active)
            if instance.state == "running":
                reason = _is_expired(instance, current, active)
                if reason is None:
                    _mark_active(instance, current, active)
                    tx.flush()
                    result = _ready(instance)
                    tx.commit()
                    return result
                transition_runtime(instance, "stopping", now=current, reason=reason)
                tx.flush()
                stop_target, stop_reason = instance, reason
            elif instance.state == "stopping":
                stop_target, stop_reason = instance, "retry_stop"
            elif instance.state == "waking":
                if _wake_expired(instance, current, active):
                    transition_runtime(instance, "wake_failed", now=current, reason="wake_timeout")
                    tx.flush()
                    result = _pending(instance, "wake_failed", "wake_timeout")
                    tx.commit()
                    return result
                tx.commit()
                return _poll_waking(factory, instance, active, current, active_adapter)
            else:
                transition_runtime(instance, "waking", now=current, reason="request")
                instance.version_id = proj.published_version_id or proj.head_version_id
                instance.max_run_seconds = max(1, int(active.quota_runtime_max_run_seconds))
                tx.flush()
                tx.commit()
                return _wake_instance(factory, instance, active, current, active_adapter)
            tx.commit()
        stopped = _stop_instance(factory, stop_target, active, current, active_adapter, stop_reason)
        if stopped is None or stopped.state != "sleeping":
            snapshot = stopped or stop_target
            return _pending(snapshot, snapshot.state, snapshot.failure_reason)
    raise RuntimeError("runtime lifecycle did not converge")


def _finalize_invoke(factory: sessionmaker[Session], snapshot: RuntimeInstance,
                     settings: Settings, current: datetime, outcome_state: str, *,
                     cpu_seconds: float = 0.0, output: Any = None,
                     error: str | None = None) -> RuntimeRequestResult:
    with factory() as tx:
        lock_project(tx, snapshot.project_id)
        if outcome_state == "running":
            lock_quota_owner(tx, snapshot.owner_token_hash)
        instance = _lock_instance(tx, snapshot.id)
        if instance is None:
            tx.commit()
            return _pending(snapshot, "waking", error or "runtime_not_found")
        if instance.state != "running":
            tx.commit()
            return _pending(instance, instance.state, "runtime_not_running")
        if outcome_state == "running":
            _record_cpu(instance, cpu_seconds, current)
            _mark_active(instance, current, settings)
            tx.flush()
            result = _ready(instance, executed=True, output=output)
        elif outcome_state == "failed":
            transition_runtime(instance, "failed", now=current, reason=error or "invoke_failed")
            tx.flush()
            result = _pending(instance, "failed", error)
        else:
            result = _pending(instance, "waking", error or "invoke_not_ready")
        tx.commit()
        return result


def execute_runtime_request(
    session: Session, project: Project, payload: dict[str, Any] | None = None, *,
    adapter: RuntimeAdapter | None = None, tier: str = "L4", now: datetime | None = None,
    settings: Settings | None = None,
) -> RuntimeRequestResult:
    """Wake if needed then invoke; adapter.invoke runs outside all DB locks."""
    active = settings or get_settings()
    current = normalize_utc(now)
    ready = ensure_runtime_ready(session, project, adapter=adapter, tier=tier, now=current,
                                 settings=active)
    if not ready.ready:
        return ready
    instance = ready.instance
    active_adapter = adapter or get_runtime_adapter(instance.tier)
    factory = _session_factory(session)
    started = instance.started_at or current
    max_run = max(1, int(instance.max_run_seconds or active.quota_runtime_max_run_seconds))
    remaining = max(1.0, max_run - max(0.0, (current - started).total_seconds()))
    timeout = min(float(active.runtime_request_timeout_seconds), remaining)
    try:
        outcome = active_adapter.invoke(_launch_spec(instance), payload or {},
                                        timeout_seconds=timeout)
    except (TimeoutError, RuntimeAdapterTimeout) as exc:
        text = str(exc) or exc.__class__.__name__
        return RuntimeRequestResult("timeout", True, True, instance, WAKE_RETRY_SECONDS,
                                    error=text)
    except RuntimeAdapterError as exc:
        return _finalize_invoke(factory, instance, active, current, "failed",
                                error=str(exc) or exc.__class__.__name__)
    if outcome.state == "running":
        return _finalize_invoke(factory, instance, active, current, "running",
                                cpu_seconds=float(outcome.cpu_seconds or 0.0),
                                output=outcome.output)
    if outcome.state in ("failed", "stopped"):
        return _finalize_invoke(factory, instance, active, current, "failed",
                                error=outcome.detail or outcome.state)
    return _finalize_invoke(factory, instance, active, current, "waking",
                            error="invoke_not_ready")


def stop_runtime_for_project(
    session: Session, project: Project, *, adapter: RuntimeAdapter | None = None,
    now: datetime | None = None, settings: Settings | None = None,
    reason: str = "project_cleanup",
) -> RuntimeInstance | None:
    """Stop an app runtime outside locks for cleanup/GC hooks; idempotent.

    The caller session must hold no uncommitted writes or row locks. Returns
    None when no runtime row exists, it is already sleeping, or its state has
    no edge to stopping; otherwise returns the final row (sleeping on success,
    stopping with failure_reason when adapter.stop failed or is retryable).
    """
    active = settings or get_settings()
    current = normalize_utc(now)
    factory = _session_factory(session)
    project_id, owner = project.id, project.owner_token_hash
    stopped: RuntimeInstance | None = None
    for _ in range(2):
        with factory() as tx:
            lock_project(tx, project_id)
            lock_quota_owner(tx, owner)
            snapshot = tx.execute(
                select(RuntimeInstance).where(
                    RuntimeInstance.project_id == project_id,
                    RuntimeInstance.owner_token_hash == owner,
                ).with_for_update().execution_options(populate_existing=True)
            ).scalar_one_or_none()
            if snapshot is None or snapshot.state not in ("running", "waking", "stopping"):
                tx.commit()
                return None
            if snapshot.state in ("running", "waking"):
                transition_runtime(snapshot, "stopping", now=current, reason=reason)
                tx.flush()
            tx.commit()
        chosen = adapter or get_runtime_adapter(snapshot.tier)
        stopped = _stop_instance(factory, snapshot, active, current, chosen, reason)
        if stopped is None or stopped.state not in ("running", "waking"):
            return stopped
        # A concurrent request moved the row off stopping; retry once (bounded).
    return stopped


def run_runtime_watchdog(session: Session, *, owner_token_hash: str | None = None,
                         now: datetime | None = None, settings: Settings | None = None,
                         adapter: RuntimeAdapter | None = None) -> dict[str, Any]:
    """Idempotent convergence pass over idle/max-run, stale waking and stale stopping rows."""
    active = settings or get_settings()
    fixed_now = normalize_utc(now) if now is not None else None
    factory = _session_factory(session)
    counts = {"scanned": 0, "idle_stopped": 0, "max_run_stopped": 0, "wake_timed_out": 0,
              "stopping_recovered": 0, "stop_failed": 0, "skipped": 0}
    wake_grace = timedelta(seconds=int(active.runtime_wake_timeout_seconds)
                           + WAKE_TIMEOUT_GRACE_SECONDS)
    stop_grace = timedelta(seconds=int(active.runtime_watchdog_interval_seconds))
    idle = func.make_interval(0, 0, 0, 0, 0, 0, active.runtime_idle_timeout_seconds)
    run_limit = func.make_interval(0, 0, 0, 0, 0, 0, RuntimeInstance.max_run_seconds)
    scan_now = fixed_now or datetime.now(UTC)
    stmt = (
        select(RuntimeInstance.id, RuntimeInstance.project_id)
        .where(
            RuntimeInstance.state.in_(("running", "waking", "stopping")),
            or_(
                and_(RuntimeInstance.state == "waking",
                     func.coalesce(RuntimeInstance.wake_started_at, RuntimeInstance.updated_at)
                     <= scan_now - wake_grace),
                and_(RuntimeInstance.state == "stopping",
                     RuntimeInstance.updated_at <= scan_now - stop_grace),
                and_(
                    RuntimeInstance.state == "running",
                    or_(
                        func.coalesce(RuntimeInstance.idle_deadline,
                                      RuntimeInstance.updated_at + idle) <= scan_now,
                        func.coalesce(RuntimeInstance.started_at, RuntimeInstance.updated_at)
                        + run_limit <= scan_now,
                    ),
                ),
            ),
        )
        .order_by(RuntimeInstance.id.asc())
        .limit(int(active.runtime_watchdog_batch_limit))
    )
    if owner_token_hash is not None:
        stmt = stmt.where(RuntimeInstance.owner_token_hash == owner_token_hash)
    with factory() as scan:
        candidates = list(scan.execute(stmt).all())
    counts["scanned"] = len(candidates)
    for runtime_id, project_id in candidates:
        snapshot = reason = category = None
        current = fixed_now or datetime.now(UTC)  # per row: adapter.stop can take stop_timeout
        with factory() as tx:
            lock_project(tx, project_id)
            instance = _lock_instance(tx, runtime_id, skip_locked=True)
            if instance is None:
                counts["skipped"] += 1
            elif instance.state == "waking":
                if _wake_expired(instance, current, active):
                    transition_runtime(instance, "wake_failed", now=current, reason="wake_timeout")
                    counts["wake_timed_out"] += 1
                else:
                    counts["skipped"] += 1
            elif instance.state == "stopping":
                if instance.updated_at <= current - stop_grace:
                    snapshot = instance
                    reason, category = "watchdog_retry_stop", "stopping_recovered"
                else:
                    counts["skipped"] += 1
            elif instance.state == "running":
                expired = _is_expired(instance, current, active)
                if expired is None:
                    counts["skipped"] += 1
                else:
                    transition_runtime(instance, "stopping", now=current, reason=expired)
                    tx.flush()
                    snapshot = instance
                    reason = expired
                    category = "max_run_stopped" if expired == "max_run" else "idle_stopped"
            else:
                counts["skipped"] += 1
            tx.commit()
        if snapshot is None:
            continue
        chosen = adapter or get_runtime_adapter(snapshot.tier)
        stopped = _stop_instance(
            factory, snapshot, active, fixed_now or datetime.now(UTC), chosen, reason or ""
        )
        if stopped is not None and stopped.state == "sleeping":
            counts[category or "stopping_recovered"] += 1
        else:
            counts["stop_failed"] += 1
    logger.info("runtime watchdog completed", extra={
        "action": "runtime_watchdog_completed", "owner_scoped": owner_token_hash is not None,
        **counts})
    return counts
