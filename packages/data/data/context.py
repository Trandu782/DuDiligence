"""Composition root wiring settings -> engine -> providers -> services.

Supports lazy multi-backend routing (``cloudflare_r2``, ``supabase``, ``local``)
via a per-request ``ContextVar`` while preserving 100% backwards compatibility
for tests that call :func:`set_context` directly.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import date
from typing import cast

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from data.db.base import create_engine_for, create_session_factory
from data.db.r2_client import R2Client
from data.db.r2_snapshot import ManagedSessionFactory, R2SnapshotManager
from data.fallback import FallbackProvider
from data.http import HttpClient, HttpxHttpClient
from data.registry import build_provider, data_providers
from data.service import DataService
from data.settings import DataSettings, get_settings

_active_backend_var: ContextVar[str | None] = ContextVar("vnopt_db_backend", default=None)

_BACKEND_LABELS: dict[str, tuple[str, str, bool]] = {
    "cloudflare_r2": ("Cloudflare R2 (SQLite)", "sqlite", True),
    "supabase": ("Supabase (PostgreSQL)", "postgresql", False),
    "local": ("Local SQLite", "sqlite", False),
}


class UnknownBackendError(ValueError):
    """Raised when a request or caller selects an unknown/unconfigured DB backend."""


@dataclass(frozen=True)
class BackendInfo:
    """Metadata describing one configured database backend."""

    id: str
    label: str
    engine: str
    read_only: bool
    configured: bool = True
    snapshot_version: str | None = None
    data_as_of: date | None = None


class DataContext:
    """Owns the engine (or R2 snapshot manager), the failover chain and the two services."""

    def __init__(
        self,
        settings: DataSettings,
        *,
        http: HttpClient | None = None,
        today_provider: Callable[[], date] | None = None,
        backend_id: str | None = None,
        read_only: bool = False,
        snapshot_manager: R2SnapshotManager | None = None,
    ) -> None:
        self.settings = settings
        self.backend_id: str = backend_id or settings.resolved_default_backend()
        self.read_only: bool = read_only
        self.snapshot_manager: R2SnapshotManager | None = snapshot_manager

        if snapshot_manager is not None:
            self.engine: Engine | None = None
            self.session_factory: sessionmaker[Session] = cast(
                sessionmaker[Session],
                ManagedSessionFactory(snapshot_manager),
            )
        else:
            self.engine = create_engine_for(settings.database_url)
            self.session_factory = create_session_factory(self.engine)

        client = http or HttpxHttpClient(
            user_agent=settings.user_agent,
            timeout_seconds=settings.provider_timeout_seconds,
            rate_limit_per_minute=settings.provider_rate_limit_per_minute,
            retry_attempts=settings.retry_attempts,
            backoff_seconds=settings.retry_backoff_seconds,
        )
        registered = set(data_providers.list())
        provider_ids = [pid for pid in settings.provider_ids if pid in registered]
        self.providers = [build_provider(pid, client, settings) for pid in provider_ids]
        self.fallback = FallbackProvider(
            self.providers, settings=settings, order=provider_ids, today_provider=today_provider
        )
        self.service = DataService(
            session_factory=self.session_factory,
            fallback=self.fallback,
            settings=settings,
            today_provider=today_provider,
            read_only=read_only,
        )
        if snapshot_manager is not None:
            snapshot_manager.add_on_swap(self.service.clear_caches)

    @property
    def snapshot_version(self) -> str | None:
        """Return the active R2 snapshot version, or ``None`` for non-R2 backends."""
        return self.snapshot_manager.current_version if self.snapshot_manager is not None else None

    @property
    def data_as_of(self) -> date | None:
        """Return the active R2 snapshot ``data_as_of`` date, if known."""
        return (
            self.snapshot_manager.current_data_as_of
            if self.snapshot_manager is not None
            else None
        )


class DataContextRegistry:
    """Lazy per-backend registry of :class:`DataContext` instances."""

    def __init__(self, settings: DataSettings | None = None) -> None:
        self._explicit_settings = settings
        self._settings_ref: DataSettings = settings or get_settings()
        self._contexts: dict[str, DataContext] = {}
        self._lock = threading.RLock()

    @property
    def settings(self) -> DataSettings:
        """Return the settings backing this registry."""
        if self._explicit_settings is not None:
            return self._explicit_settings
        return self._settings_ref

    def configured_backends(self) -> list[str]:
        """Return all configured backend IDs."""
        return self.settings.configured_backends()

    def resolved_default_backend(self) -> str:
        """Return the server's default backend ID."""
        return self.settings.resolved_default_backend()

    def initialized_backends(self) -> list[str]:
        """Return the backend IDs whose contexts have already been built."""
        with self._lock:
            return list(self._contexts.keys())

    def get_if_initialized(self, backend_id: str) -> DataContext | None:
        """Return an already-initialized :class:`DataContext` without creating one."""
        with self._lock:
            return self._contexts.get(backend_id)

    def register_for_test(self, backend_id: str, context: DataContext) -> None:
        """Inject a pre-built context for tests without touching external DBs."""
        with self._lock:
            self._contexts[backend_id] = context

    def get(self, backend_id: str | None = None) -> DataContext:
        """Return (and lazily construct) the :class:`DataContext` for ``backend_id``."""
        raw = (backend_id or "").strip().lower()
        target = self.resolved_default_backend() if not raw or raw == "default" else raw
        with self._lock:
            existing = self._contexts.get(target)
            if existing is not None:
                return existing
            if target not in self.configured_backends():
                raise UnknownBackendError(
                    f"Database backend {target!r} is not configured "
                    f"(available: {', '.join(self.configured_backends())})"
                )
            ctx = self._build_context(target)
            self._contexts[target] = ctx
            return ctx

    def _build_context(self, backend_id: str) -> DataContext:
        settings = self.settings
        if backend_id == "cloudflare_r2":
            r2_client = R2Client(
                endpoint_url=settings.resolved_r2_endpoint_url,
                bucket=settings.r2_bucket,
                access_key_id=settings.r2_access_key_id,
                secret_access_key=settings.r2_secret_access_key,
            )
            manager = R2SnapshotManager(
                client=r2_client,
                cache_dir=settings.r2_cache_dir,
                manifest_key=settings.r2_manifest_key,
                ttl_seconds=settings.r2_manifest_ttl_seconds,
            )
            return DataContext(
                settings,
                backend_id="cloudflare_r2",
                read_only=True,
                snapshot_manager=manager,
            )
        if backend_id == "supabase":
            return DataContext(settings, backend_id="supabase", read_only=False)
        if backend_id == "local":
            return DataContext(settings, backend_id="local", read_only=False)
        raise UnknownBackendError(f"Unknown database backend {backend_id!r}")

    def list_backends(self) -> list[BackendInfo]:
        """Report configured backends and cached R2 metadata without waking unused DBs."""
        configured = self.configured_backends()
        with self._lock:
            items: list[BackendInfo] = []
            for bid in configured:
                label, engine, read_only = _BACKEND_LABELS.get(
                    bid, (bid, "unknown", False)
                )
                ctx = self._contexts.get(bid)
                items.append(
                    BackendInfo(
                        id=bid,
                        label=label,
                        engine=engine,
                        read_only=read_only,
                        configured=True,
                        snapshot_version=ctx.snapshot_version if ctx is not None else None,
                        data_as_of=ctx.data_as_of if ctx is not None else None,
                    )
                )
            return items

    def reset(self) -> None:
        """Dispose all initialized engines/snapshot managers and clear the cache."""
        with self._lock:
            for ctx in self._contexts.values():
                if ctx.snapshot_manager is not None:
                    ctx.snapshot_manager.dispose()
                elif ctx.engine is not None:
                    ctx.engine.dispose()
            self._contexts.clear()


_override_context: DataContext | None = None
_registry: DataContextRegistry | None = None
_registry_lock = threading.Lock()


def get_registry() -> DataContextRegistry:
    """Return the process-wide :class:`DataContextRegistry`, refreshing on settings reset."""
    global _registry
    current_settings = get_settings()
    with _registry_lock:
        if _registry is None or _registry.settings is not current_settings:
            if _registry is not None:
                _registry.reset()
            _registry = DataContextRegistry()
        return _registry


def reset_registry() -> None:
    """Dispose and clear the process-wide registry (tests)."""
    global _registry
    with _registry_lock:
        if _registry is not None:
            _registry.reset()
            _registry = None


def set_request_db_backend(backend_id: str | None) -> Token[str | None]:
    """Bind ``backend_id`` to the current async/thread execution context."""
    return _active_backend_var.set(backend_id)


def reset_request_db_backend(token: Token[str | None]) -> None:
    """Restore the previous execution-context backend."""
    _active_backend_var.reset(token)


@contextmanager
def use_db_backend(backend_id: str | None) -> Iterator[None]:
    """Temporarily route :func:`get_context` to ``backend_id`` inside a ``with`` block."""
    token = set_request_db_backend(backend_id)
    try:
        yield
    finally:
        reset_request_db_backend(token)


def get_active_backend_id() -> str:
    """Return the backend ID active for the current context (without forcing engine init)."""
    if _override_context is not None:
        return _override_context.backend_id
    selected = _active_backend_var.get()
    if selected and selected != "default":
        return selected
    return get_registry().resolved_default_backend()


def get_context() -> DataContext:
    """Return the active context (test override -> ContextVar -> server default)."""
    if _override_context is not None:
        return _override_context
    return get_registry().get(_active_backend_var.get())


def set_context(context: DataContext | None) -> None:
    """Replace the test-override context (tests / scripts). Pass ``None`` to clear."""
    global _override_context
    _override_context = context
    if context is None:
        reset_registry()


__all__ = [
    "BackendInfo",
    "DataContext",
    "DataContextRegistry",
    "UnknownBackendError",
    "get_active_backend_id",
    "get_context",
    "get_registry",
    "reset_registry",
    "reset_request_db_backend",
    "set_context",
    "set_request_db_backend",
    "use_db_backend",
]
