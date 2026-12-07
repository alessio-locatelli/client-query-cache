from __future__ import annotations

from dataclasses import dataclass

from client_query_cache._types import PositiveInt


@dataclass(frozen=True, slots=True)
class SharedIndexLimits:
    slots: PositiveInt
    arena_bytes: PositiveInt
    namespaces: PositiveInt
    ring_tokens: PositiveInt
