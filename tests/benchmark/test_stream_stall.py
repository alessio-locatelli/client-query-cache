from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from development.research.stream_stall.run import repetition

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import MongoDbUri

SHARED_PROGRESS_EXPIRY_SECONDS = 3.5
STREAM_FAULT_SECONDS = 5.0


@pytest.mark.integration
@pytest.mark.parametrize(
    ("variant", "end_reason"),
    [("shared-default", "resolved"), ("shared-stream-only", "recovered")],
)
def test_a_shared_worker_stops_hits_and_keeps_reading_directly_after_a_stall(
    mongodb_uri: MongoDbUri, tmp_path: Path, variant: str, end_reason: str
) -> None:
    observed = repetition(
        mongodb_uri,
        variant,
        0,
        tmp_path / "reader.log",
        deadline_seconds=20.0,
        grace_seconds=1.0,
        fault_seconds=STREAM_FAULT_SECONDS,
    )

    assert observed["end_reason"] == end_reason
    last_stale = observed["last_stale_hit_after_pause_seconds"]
    assert isinstance(last_stale, float)
    assert last_stale <= SHARED_PROGRESS_EXPIRY_SECONDS
    outcomes = observed["fallback_outcomes"]
    assert isinstance(outcomes, dict)
    assert outcomes.keys() == {"miss"}
    misses_after_last_stale = observed["successful_misses_after_last_stale_hit"]
    assert isinstance(misses_after_last_stale, int)
    assert misses_after_last_stale > 0
    assert observed["outdated_fallback_reads"] == 0
    assert observed["pre_lift_hits_after_lift"] == 0
