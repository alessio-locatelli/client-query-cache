from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    rule,
    run_state_machine_as_test,
)

from client_query_cache._shared.shared_index import SharedIndexLimits
from client_query_cache._shared_index import OwnerIndex, ReaderIndex, SessionRing
from client_query_cache._types import NonNegativeInt, PositiveInt

if TYPE_CHECKING:
    from collections.abc import Iterator

    from faker import Faker

pytestmark = pytest.mark.unit

_QUEUE_BYTES = 4_096
_THREADS = 8
_FRAMES = 100
_MACHINE_QUEUE_BYTES = 128


@dataclass(slots=True)
class Queue:
    owner: OwnerIndex
    ring: SessionRing
    reader: ReaderIndex


def _queue(bytes_capacity: PositiveInt, *, enable_telemetry: bool = False) -> Queue:
    owner = OwnerIndex(4, 4_096, 1, 1, 1, 10**9)
    ring = owner.session_ring(4, bytes_capacity, enable_telemetry=enable_telemetry)
    descriptor = owner.reader_descriptor()
    try:
        reader = ReaderIndex(
            descriptor, ring.descriptor(), enable_telemetry=enable_telemetry
        )
    finally:
        os.close(descriptor)
    return Queue(owner, ring, reader)


@pytest.fixture(params=[False, True], ids=["disabled", "enabled"])
def queue(request: pytest.FixtureRequest) -> Iterator[Queue]:
    queued = _queue(_QUEUE_BYTES, enable_telemetry=request.param)
    yield queued
    queued.ring.close_descriptor()


@pytest.fixture
def producers() -> Iterator[ThreadPoolExecutor]:
    with ThreadPoolExecutor(max_workers=_THREADS) as executor:
        yield executor


def test_native_queues_require_local_capture() -> None:
    with pytest.raises(ValueError, match="require local miss capture"):
        SharedIndexLimits(4, 4_096, 1, 4, native_admission_queue=True)


def test_detached_readers_cannot_post_admissions(queue: Queue) -> None:
    assert queue.reader.admissions_enabled
    assert queue.reader.enqueue_admission(b"before detachment")
    queue.reader.detach()
    assert not queue.reader.enqueue_admission(b"after detachment")
    assert queue.ring.drain_admissions() == [b"before detachment"]


@pytest.mark.parametrize("limit", [0, 1, 3], ids=("none", "one", "all"))
def test_bounded_drains_preserve_remaining_records(
    queue: Queue, limit: NonNegativeInt
) -> None:
    frames = [b"first", b"second", b"third"]
    assert all(queue.reader.enqueue_admission(frame) for frame in frames)
    assert queue.ring.drain_admissions(limit) == frames[:limit]
    assert queue.ring.drain_admissions() == frames[limit:]


def test_concurrent_producers_post_complete_records(
    queue: Queue, producers: ThreadPoolExecutor
) -> None:
    frames = [str(sequence).encode() for sequence in range(_FRAMES)]
    assert all(producers.map(queue.reader.enqueue_admission, frames))
    assert sorted(queue.ring.drain_admissions()) == sorted(frames)


class _AdmissionQueueMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.queue = _queue(_MACHINE_QUEUE_BYTES)
        self.accepted: list[bytes] = []

    def teardown(self) -> None:
        self.queue.ring.close_descriptor()

    @rule(frame=st.binary(min_size=1, max_size=2 * _MACHINE_QUEUE_BYTES))
    def post(self, frame: bytes) -> None:
        if self.queue.reader.enqueue_admission(frame):
            self.accepted.append(frame)

    @rule()
    def drain(self) -> None:
        assert self.queue.ring.drain_admissions() == self.accepted
        self.accepted.clear()


def test_admission_queue_operation_order() -> None:
    # Hypothesis does not annotate its state-machine runner.
    run_state_machine_as_test(
        _AdmissionQueueMachine, settings=settings(max_examples=60)
    )


@pytest.fixture
def admission_machine() -> Iterator[_AdmissionQueueMachine]:
    machine = _AdmissionQueueMachine()
    yield machine
    machine.teardown()


@pytest.mark.parametrize(
    ("frame_bytes", "accepted"),
    [(1, True), (_MACHINE_QUEUE_BYTES + 1, False)],
    ids=("fits", "exceeds-capacity"),
)
def test_admission_queue_post_tracks_only_accepted_frames(
    admission_machine: _AdmissionQueueMachine,
    faker: Faker,
    frame_bytes: PositiveInt,
    *,
    accepted: bool,
) -> None:
    frame = faker.binary(length=frame_bytes)
    admission_machine.post(frame)
    assert admission_machine.accepted == ([frame] if accepted else [])
    admission_machine.drain()
