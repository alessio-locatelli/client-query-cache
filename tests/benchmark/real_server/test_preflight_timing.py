from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

import pytest

from tests.benchmark.real_server import workers

if TYPE_CHECKING:
    from pymongo import MongoClient

    from client_query_cache._types import BsonDict

pytestmark = pytest.mark.unit

_PING_SLEEP_SECONDS = 0.05


def test_run_preflight_and_start_clock_excludes_the_ping_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = cast("MongoClient[BsonDict]", object())

    def _slow_ping(pinged: MongoClient[BsonDict]) -> None:
        assert pinged is client
        time.sleep(_PING_SLEEP_SECONDS)

    monkeypatch.setattr(workers, "preflight_ping", _slow_ping)
    before = time.perf_counter()

    start = workers.run_preflight_and_start_clock(client)

    after = time.perf_counter()
    assert start - before >= _PING_SLEEP_SECONDS
    assert after - start < _PING_SLEEP_SECONDS
