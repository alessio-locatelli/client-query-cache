from __future__ import annotations

import contextvars
import copy
import logging
import threading
from typing import TYPE_CHECKING, Any

import bson
import pymongo
from bson.errors import BSONError
from pymongo.errors import OperationFailure, PyMongoError

from client_query_cache._core.errors import (
    StreamLifecycleError,
    StreamStartupError,
    require_telemetry,
)
from client_query_cache._core.selective_invalidation import (
    EMPTY_POLICIES,
    CollectionPolicies,
    DatabasePolicies,
)
from client_query_cache._core.stream_activation import StreamActivation
from client_query_cache._core.stream_events import (
    build_change_stream_pipeline,
    clear_database,
    is_unresumable_change_stream_error,
    route_change_event,
)
from client_query_cache._core.stream_health import (
    STALLED_STREAM_MESSAGE,
    WORKER_FAILURE_MESSAGE,
    RetryBackoff,
    StreamHealth,
    StreamHealthRegistry,
    StreamHealthSnapshot,
    StreamHealthStatus,
    public_stream_health,
)
from client_query_cache._core.stream_options import (
    DEFAULT_MAX_AWAIT_TIME_MS,
    ensure_supported_server,
    poll_deadline_seconds,
)
from client_query_cache._core.stream_startup import stream_startup_failure_message
from client_query_cache._types import MaxAwaitTimeMs

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pymongo import MongoClient
    from pymongo.synchronous.change_stream import DatabaseChangeStream
    from pymongo.synchronous.database import Database

    from client_query_cache._core.contracts import LocalCacheCore as CacheCore
    from client_query_cache._core.namespace_metadata import NamespaceMetadataCache


logger = logging.getLogger("client_query_cache.synchronous.streams")


class DatabaseStreamSupervisor:
    __slots__ = (
        "_backoff",
        "_cache",
        "_database",
        "_failure_backoff",
        "_health",
        "_health_lock",
        "_lifecycle_lock",
        "_max_await_time_ms",
        "_metadata_cache",
        "_pipeline",
        "_poll_deadline",
        "_poll_seconds",
        "_resume_token",
        "_stop_event",
        "_stream",
        "_thread",
    )

    def __init__(
        self,
        database: Database[Any],
        cache: CacheCore,
        *,
        metadata_cache: NamespaceMetadataCache[Any] | None = None,
        invalidation: CollectionPolicies | None = None,
        pipeline: list[Mapping[str, Any]] | None = None,
        backoff: RetryBackoff | None = None,
        max_await_time_ms: MaxAwaitTimeMs = DEFAULT_MAX_AWAIT_TIME_MS,
    ) -> None:
        self._database = database
        self._cache = cache
        self._metadata_cache = metadata_cache
        self._backoff = backoff if backoff is not None else RetryBackoff()
        self._failure_backoff = copy.copy(self._backoff)
        self._max_await_time_ms = max_await_time_ms
        self._poll_seconds = poll_deadline_seconds(max_await_time_ms)
        self._poll_deadline = pymongo.timeout(self._poll_seconds)
        self._health = StreamHealth.STARTING
        self._health_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._stream: DatabaseChangeStream[Any] | None = None
        self._pipeline = (
            pipeline
            if pipeline is not None
            else build_change_stream_pipeline(
                enable_telemetry=cache.enable_telemetry, invalidation=invalidation
            )
        )
        self._resume_token: Mapping[str, Any] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._cache.set_database_available(self._database.name, available=False)

    @property
    def healthy(self) -> bool:
        with self._health_lock:
            return self._health is StreamHealth.HEALTHY

    def health_status(self) -> StreamHealthStatus:
        with self._health_lock:
            return public_stream_health(self._health)

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._health is not StreamHealth.STARTING:
                message = "start() may only be called once per supervisor instance"
                raise StreamLifecycleError(message)
            self._set_health(StreamHealth.CONNECTING)
        self._clear_namespaces_for_database()
        try:
            ensure_supported_server(self._database.client.server_info())
            self._open_stream(resume_token=None, use_start_after=False)
        except StreamStartupError:
            self._set_health(StreamHealth.CLOSED)
            raise
        except PyMongoError as exc:
            self._set_health(StreamHealth.CLOSED)
            message = stream_startup_failure_message(self._database.name, exc)
            raise StreamStartupError(message) from exc
        with self._lifecycle_lock:
            stopped = self._stop_event.is_set()
            if not stopped:
                self._set_health(StreamHealth.HEALTHY)
                self._thread = threading.Thread(
                    target=self._run,
                    name=f"client-query-cache-stream-{self._database.name}",
                    daemon=True,
                    context=contextvars.Context(),
                )
                self._thread.start()
        if stopped:
            self.stop()
            message = "stop() was called while start() was still connecting"
            raise StreamLifecycleError(message)

    def request_stop(self) -> None:
        with self._lifecycle_lock:
            self._stop_event.set()
            self._set_health(StreamHealth.CLOSED)

    def stop(self) -> None:
        self.request_stop()
        with self._lifecycle_lock:
            stream = self._stream
            thread = self._thread
        if stream is not None:
            try:
                stream.close()
            except PyMongoError:
                logger.warning(
                    "change stream close failed during shutdown",
                    extra={"database": self._database.name},
                    exc_info=True,
                )
        if thread is not None:
            thread.join()
        with self._lifecycle_lock:
            if self._stream is stream:
                self._stream = None
            self._set_health(StreamHealth.CLOSED)

    def _open_stream(
        self, *, resume_token: Mapping[str, Any] | None, use_start_after: bool
    ) -> None:
        kwargs: dict[str, Any] = {
            "show_expanded_events": True,
            "max_await_time_ms": self._max_await_time_ms,
        }
        if resume_token is not None:
            if use_start_after:
                kwargs["start_after"] = resume_token
            else:
                kwargs["resume_after"] = resume_token
        previous_stream = self._stream
        self._stream = self._database.watch(self._pipeline, **kwargs)
        if previous_stream is not None:
            try:
                previous_stream.close()
            except PyMongoError:
                pass

        if self._stop_event.is_set():
            try:
                self._stream.close()
            except PyMongoError:
                pass
            self._stream = None

    def _set_health(self, health: StreamHealth) -> None:
        with self._lifecycle_lock:
            if self._stop_event.is_set():
                health = StreamHealth.CLOSED
            if health is self._health:
                return
            with self._health_lock:
                self._cache.set_database_available(
                    self._database.name, available=health is StreamHealth.HEALTHY
                )
                self._health = health

    def _run(self) -> None:
        recovering = False
        try:
            while not self._stop_event.is_set():
                try:
                    if recovering:
                        recovering = False
                        self._recover_after_worker_failure()
                    self._process_events()
                except Exception as error:  # noqa: BLE001 - Any worker failure must fail closed.
                    self._record_worker_failure(error)
                    recovering = True
        finally:
            self._set_health(StreamHealth.CLOSED)

    def _process_events(self) -> None:
        processed = False
        while not self._stop_event.is_set():
            if self._cache.enable_telemetry:
                self._cache.record_stream_poll(self._database.name)
            event = self._next_event()
            if event is None:
                continue
            assert self._stream is not None
            self._resume_token = self._stream.resume_token
            must_reopen = route_change_event(
                self._cache,
                self._database.name,
                event,
                metadata_cache=self._metadata_cache,
            )
            if self._cache.enable_telemetry:
                self._record_logical_event_bytes(event)
            if not processed:
                processed = True
                self._failure_backoff.reset()
            if must_reopen:
                self._reopen_after_invalidate()

    def _next_event(self) -> Mapping[str, Any] | None:
        stream = self._stream
        assert stream is not None
        while stream.alive and not self._stop_event.is_set():
            try:
                with self._poll_deadline:
                    event: Mapping[str, Any] | None = stream.try_next()
            except PyMongoError as error:
                if error.timeout:
                    self._handle_stalled_stream()
                else:
                    self._handle_stream_failure()
                return None
            if event is not None:
                return event
        self._handle_stream_failure()
        return None

    def _record_worker_failure(self, error: Exception) -> None:
        self._set_health(StreamHealth.RECONNECTING)
        logger.error(
            WORKER_FAILURE_MESSAGE,
            self._database.name,
            extra={"database": self._database.name},
            exc_info=error,
        )

    def _recover_after_worker_failure(self) -> None:
        self._stop_event.wait(self._failure_backoff.next_delay())
        self._resume_token = None
        self._clear_namespaces_for_database()
        self._reopen_with_backoff(use_start_after=False)

    def _record_logical_event_bytes(self, event: Mapping[str, Any]) -> None:
        try:
            encoded_length = len(
                bson.encode(event, codec_options=self._database.codec_options)
            )
        except BSONError:
            return
        except ValueError:
            return
        self._cache.record_logical_event_bytes(self._database.name, encoded_length)

    def _handle_stalled_stream(self) -> None:
        if self._stop_event.is_set():
            return
        self._set_health(StreamHealth.RECONNECTING)
        logger.warning(
            STALLED_STREAM_MESSAGE,
            self._database.name,
            self._poll_seconds,
            extra={"database": self._database.name},
        )
        self._resume_token = None
        self._handle_stream_failure()

    def _handle_stream_failure(self) -> None:
        if self._stop_event.is_set():
            return
        self._set_health(StreamHealth.RECONNECTING)
        if self._resume_token is None:
            self._clear_namespaces_for_database()
        self._reopen_with_backoff(use_start_after=False)

    def _reopen_after_invalidate(self) -> None:
        self._set_health(StreamHealth.RECONNECTING)
        self._reopen_with_backoff(use_start_after=True)

    def _reopen_with_backoff(self, *, use_start_after: bool) -> None:
        while not self._stop_event.is_set():
            try:
                self._open_stream(
                    resume_token=self._resume_token, use_start_after=use_start_after
                )
            except PyMongoError as exc:
                if isinstance(
                    exc, OperationFailure
                ) and is_unresumable_change_stream_error(exc):
                    self._clear_namespaces_for_database()
                    self._resume_token = None
                    use_start_after = False
                    continue
                delay = self._backoff.next_delay()
                logger.warning(
                    "change stream reconnect failed, retrying with backoff",
                    extra={"database": self._database.name, "delay_seconds": delay},
                    exc_info=exc,
                )
                if self._stop_event.wait(delay):
                    return
                continue
            else:
                self._backoff.reset()
                if not self._stop_event.is_set():
                    self._set_health(StreamHealth.HEALTHY)
                return

    def _clear_namespaces_for_database(self) -> None:
        clear_database(
            self._cache, self._database.name, metadata_cache=self._metadata_cache
        )


class ChangeStreamCoordinator:
    __slots__ = (
        "_activations",
        "_cache",
        "_client",
        "_closed",
        "_health_registry",
        "_lock",
        "_max_await_time_ms",
        "_metadata_cache",
        "_pipelines",
        "_shutdown_complete",
        "_supervisors",
    )

    def __init__(
        self,
        client: MongoClient[Any],
        cache: CacheCore,
        *,
        metadata_cache: NamespaceMetadataCache[Any] | None = None,
        invalidation: DatabasePolicies = EMPTY_POLICIES,
        max_await_time_ms: MaxAwaitTimeMs = DEFAULT_MAX_AWAIT_TIME_MS,
    ) -> None:
        self._pipelines = (
            {
                database: build_change_stream_pipeline(
                    enable_telemetry=cache.enable_telemetry, invalidation=policies
                )
                for database, policies in invalidation.items()
            }
            if invalidation
            else None
        )
        self._client = client
        self._max_await_time_ms = max_await_time_ms
        self._cache = cache
        self._metadata_cache = metadata_cache
        self._activations: dict[
            str, StreamActivation[DatabaseStreamSupervisor, threading.Event]
        ] = {}
        self._supervisors: dict[str, DatabaseStreamSupervisor] = {}
        self._closed = False
        self._health_registry = (
            StreamHealthRegistry() if cache.enable_telemetry else None
        )
        self._lock = threading.Lock()
        self._shutdown_complete = threading.Event()

    def activate_database(self, name: str) -> DatabaseStreamSupervisor | None:
        with self._lock:
            if self._closed:
                raise StreamLifecycleError("coordinator is closed")
            try:
                return self._supervisors[name]
            except KeyError:
                pass
            try:
                activation = self._activations[name]
            except KeyError:
                activation = None
            if activation is not None and (
                activation.pending or not activation.retry.ready()
            ):
                return None
            pipeline = None
            if self._pipelines is not None:
                try:
                    pipeline = self._pipelines[name]
                except KeyError:
                    pass
            supervisor = DatabaseStreamSupervisor(
                self._client[name],
                self._cache,
                metadata_cache=self._metadata_cache,
                pipeline=pipeline,
                max_await_time_ms=self._max_await_time_ms,
            )
            if activation is None:
                activation = StreamActivation(supervisor, threading.Event())
                self._activations[name] = activation
            else:
                activation.supervisor = supervisor
                activation.pending = True
                activation.completion.clear()
            if self._health_registry is not None:
                self._health_registry.record_connecting(name)
        published = False
        try:
            try:
                supervisor.start()
            except StreamStartupError:
                with self._lock:
                    if not self._closed:
                        activation.retry.failed()
                        if self._health_registry is not None:
                            self._health_registry.record_startup_failure(name)
                logger.warning(
                    "change stream startup failed for database %r; reads for "
                    "this database will bypass the cache",
                    name,
                    exc_info=True,
                )
                return None
            with self._lock:
                if self._closed:
                    raise StreamLifecycleError("coordinator is closed")
                self._supervisors[name] = supervisor
                del self._activations[name]
                if self._health_registry is not None:
                    self._health_registry.record_starting(
                        name, supervisor.health_status
                    )
                published = True
            return supervisor
        finally:
            if not published:
                try:
                    supervisor.stop()
                finally:
                    with self._lock:
                        if not self._closed and self._health_registry is not None:
                            self._health_registry.record_startup_failure(name)
                        activation.pending = False
                        activation.completion.set()
            else:
                activation.completion.set()

    def stream_health_snapshot(self, database_name: str) -> StreamHealthSnapshot:
        require_telemetry(enabled=self._cache.enable_telemetry)
        assert self._health_registry is not None
        return self._health_registry.snapshot(database_name)

    def close(self) -> None:
        with self._lock:
            owns_cleanup = not self._closed
            if owns_cleanup:
                self._closed = True
                if self._health_registry is not None:
                    self._health_registry.close()
                supervisors = tuple(self._supervisors.values())
                activations = tuple(self._activations.values())
                for supervisor in supervisors:
                    supervisor.request_stop()
                for activation in activations:
                    activation.supervisor.request_stop()
                self._supervisors.clear()
                self._activations.clear()
        if not owns_cleanup:
            self._shutdown_complete.wait()
            return
        try:
            for activation in activations:
                activation.completion.wait()
            for supervisor in supervisors:
                supervisor.stop()
        finally:
            self._shutdown_complete.set()
