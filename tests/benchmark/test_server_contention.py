from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from development.benchmarks.stream_cost.topology import IsolatedReplicaSet
from development.research.server_contention.run import LIMITS, STREAMS, block, seed

if TYPE_CHECKING:
    from collections.abc import Iterator

SHORT_WRITE_RATE = 20.0


@pytest.fixture(scope="module")
def replica_set() -> Iterator[IsolatedReplicaSet]:
    with IsolatedReplicaSet(LIMITS) as started:
        seed(started.uri)
        yield started


@pytest.mark.integration
@pytest.mark.parametrize("streams", [0, STREAMS])
def test_a_short_block_records_foreground_reads_and_server_cpu(
    replica_set: IsolatedReplicaSet, streams: int
) -> None:
    measured = block(
        replica_set,
        streams=streams,
        concurrency=1,
        write_rate=SHORT_WRITE_RATE,
        warm_seconds=0.5,
        duration_seconds=2.0,
    )

    assert measured.throughput > 0
    assert measured.latency_ms is not None
    assert measured.server_cpu_seconds > 0
    assert measured.writes > 0
    assert measured.writes_total >= measured.writes
    assert measured.every_stream_invalidated_every_write
    assert len(measured.invalidations or ()) == streams
