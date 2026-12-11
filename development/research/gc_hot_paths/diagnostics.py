"""Observe benchmark query traffic and attribute collections to BSON decoding."""

from __future__ import annotations

import gc
import time
from collections import Counter
from contextlib import contextmanager
from threading import Lock, local
from typing import TYPE_CHECKING

from pymongo.monitoring import CommandListener

from client_query_cache._core import native  # noqa: PLC2701 - Trace the cache decoder.
from client_query_cache._core.codec import decode_value  # noqa: PLC2701 - Preserve the original decoder.

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from typing import Any

    from bson.codec_options import CodecOptions
    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )


class QueryCommands(CommandListener):
    def __init__(self, database: str) -> None:
        self._database = database
        self._counts: Counter[str] = Counter()
        self._lock = Lock()

    def started(self, event: CommandStartedEvent) -> None:
        if event.database_name != self._database:
            return
        name = event.command_name
        # Database-level change streams use aggregate: 1 and $cmd.aggregate.
        if (
            name in {"find", "listCollections", "listIndexes"}
            or (name == "aggregate" and isinstance(event.command["aggregate"], str))
            or (name == "getMore" and event.command["collection"] != "$cmd.aggregate")
        ):
            with self._lock:
                self._counts[name] += 1

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass

    def snapshot(self) -> Counter[str]:
        with self._lock:
            return self._counts.copy()


@contextmanager
def trace_decode(cache: object) -> Generator[dict[str, object]]:
    referents = gc.get_referents(cache)
    edges = Counter(type(obj).__name__ for obj in referents)
    tracked = Counter(type(obj).__name__ for obj in referents if gc.is_tracked(obj))
    del referents
    stats: Counter[str] = Counter()
    thread = local()

    def decode(
        encoded: bytes, codec_options: CodecOptions[Mapping[str, Any]] | None = None
    ) -> object:
        thread.decoding = True
        started = time.perf_counter_ns()
        try:
            return decode_value(encoded, codec_options)
        finally:
            stats["decode_wall_ns"] += time.perf_counter_ns() - started
            stats["decode_calls"] += 1
            thread.decoding = False

    def collection(phase: str, _info: dict[str, int]) -> None:
        if phase == "start":
            key = (
                "collections_during_decode"
                if getattr(thread, "decoding", False)
                else "collections_elsewhere"
            )
            stats[key] += 1

    vars(native)["decode_value"] = decode
    gc.callbacks.append(collection)
    try:
        yield {
            "stats": stats,
            "core_referents": edges,
            "tracked_core_referents": tracked,
        }
    finally:
        gc.callbacks.remove(collection)
        vars(native)["decode_value"] = decode_value
