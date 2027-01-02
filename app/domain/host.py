"""Host classification, public app URLs and app visibility (S1-06).

Dashboard Host: the hostname of ``PUBLIC_BASE_URL`` or local dev hosts.
App Host: ``<label>.<PUBLIC_APP_DOMAIN>`` (single-level wildcard):
``pv-<preview_slug>`` for preview versions and ``<slug>`` for published apps.
Anything else falls back to the dashboard for local/dev compatibility; the
app-data API still rejects it with ``namespace_host_mismatch``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.domain.models import Artifact, Project, Version

DASHBOARD_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "testserver"})


@dataclass(frozen=True)
class HostRoute:
    kind: str  # "dashboard" | "app"
    label: str | None = None
    app_kind: str | None = None  # "preview" | "published" | None

    @property
    def namespace(self) -> str | None:
        return self.label


def normalize_host(raw: str | None) -> str:
    """Lowercase a Host header value and drop any port/trailing dot."""
    value = (raw or "").strip().lower()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        host = value[1:end] if end != -1 else value
    elif value.count(":") == 1:
        host = value.split(":", 1)[0]
    else:
        host = value
    return host.rstrip(".")


def app_domain(settings: Settings | None) -> str:
    """Normalized ``PUBLIC_APP_DOMAIN`` (bare host suffix, no dots/scheme)."""
    if settings is None:
        return ""
    return (settings.public_app_domain or "").strip().lower().rstrip(".")


def _dashboard_hostnames(settings: Settings) -> set[str]:
    hosts = set(DASHBOARD_LOCAL_HOSTS)
    try:
        parsed = urlsplit(settings.public_base_url or "")
        if parsed.hostname:
            hosts.add(parsed.hostname.lower().rstrip("."))
    except ValueError:
        pass
    domain = app_domain(settings)
    if domain:
        hosts.add(f"super-atoms.{domain}")
    return hosts


def classify_host(host_header: str | None, settings: Settings | None) -> HostRoute:
    """Classify an HTTP ``Host`` header value (docs/api/09 §1)."""
    host = normalize_host(host_header)
    if settings is None:
        return HostRoute(kind="dashboard")
    if not host or host in _dashboard_hostnames(settings):
        return HostRoute(kind="dashboard")
    domain = app_domain(settings)
    suffix = f".{domain}" if domain else ""
    if suffix and host.endswith(suffix) and len(host) > len(suffix):
        label = host[: -len(suffix)]
        app_kind = "preview" if label.startswith("pv-") else "published"
        return HostRoute(kind="app", label=label, app_kind=app_kind)
    return HostRoute(kind="dashboard")


def dashboard_origin(settings: Settings) -> str | None:
    """Origin of ``PUBLIC_BASE_URL`` used for CSP ``frame-ancestors``."""
    try:
        parsed = urlsplit(settings.public_base_url or "")
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname.lower()
    default_port = 443 if parsed.scheme == "https" else 80
    if port and port != default_port:
        return f"{parsed.scheme.lower()}://{host}:{port}"
    return f"{parsed.scheme.lower()}://{host}"


def app_url(settings: Settings, subdomain: str) -> str:
    """Return the public HTTPS URL for an app subdomain label."""
    domain = app_domain(settings)
    return f"https://{subdomain}.{domain}"


def preview_is_expired(version: Version, now: datetime | None = None) -> bool:
    """Whether a preview link's TTL elapsed (no expiry means never expired)."""
    expires_at = version.preview_expires_at
    if expires_at is None:
        return False
    current = now or datetime.now(UTC)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return expires_at <= current


def preview_url_for_version(
    version: Version, settings: Settings | None = None
) -> str | None:
    """Preview URL only for live verified versions with enabled, unexpired preview."""
    if (
        version.status != "verified"
        or version.deleted_at is not None
        or not version.preview_enabled
        or not version.preview_slug
        or preview_is_expired(version)
    ):
        return None
    active = settings if settings is not None else get_settings()
    return app_url(active, f"pv-{version.preview_slug}")


def resolve_app_version(session: Session, route: HostRoute) -> Version | None:
    """Return the visible Version for an app Host, or ``None`` (404 app_not_found)."""
    if route.kind != "app" or not route.label:
        return None
    if route.app_kind == "preview":
        slug = route.label[3:] if route.label.startswith("pv-") else ""
        if not slug:
            return None
        return session.scalar(
            select(Version).where(
                Version.preview_slug == slug,
                Version.status == "verified",
                Version.preview_enabled.is_(True),
                Version.deleted_at.is_(None),
            )
        )
    return session.scalar(
        select(Version)
        .join(Project, Project.id == Version.project_id)
        .where(
            Project.slug == route.label,
            Project.published_version_id == Version.id,
            Version.deleted_at.is_(None),
        )
    )


def resolve_app_version_with_artifact(
    session: Session, route: HostRoute
) -> tuple[Version | None, tuple[Any, Any, Any, Any] | None]:
    """Resolve the visible Version and its latest artifact metadata in one query.

    Returns ``(version, (artifact_id, created_at, file_count, total_bytes))``.
    The artifact tuple is ``None`` when the version has no artifact yet. Only
    metadata columns are selected so the large ``artifacts.files`` JSONB is
    never loaded on cache hits.
    """
    if route.kind != "app" or not route.label:
        return None, None
    latest_artifact_id = (
        select(Artifact.id)
        .where(Artifact.version_id == Version.id)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
        .limit(1)
        .correlate(Version)
        .scalar_subquery()
    )
    stmt = select(
        Version,
        Artifact.id,
        Artifact.created_at,
        Artifact.file_count,
        Artifact.total_bytes,
    ).outerjoin(Artifact, Artifact.id == latest_artifact_id)
    if route.app_kind == "preview":
        slug = route.label[3:] if route.label.startswith("pv-") else ""
        if not slug:
            return None, None
        stmt = stmt.where(
            Version.preview_slug == slug,
            Version.status == "verified",
            Version.preview_enabled.is_(True),
            Version.deleted_at.is_(None),
        )
    else:
        stmt = stmt.join(Project, Project.id == Version.project_id).where(
            Project.slug == route.label,
            Project.published_version_id == Version.id,
            Version.deleted_at.is_(None),
        )
    row = session.execute(stmt).first()
    if row is None:
        return None, None
    version = row[0]
    artifact_meta = (
        (row[1], row[2], row[3], row[4]) if row[1] is not None else None
    )
    return version, artifact_meta
