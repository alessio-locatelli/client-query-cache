from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from development.research.stream_stall.run import repetition

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import MongoDbUri

SHARED_PROGRESS_EXPIRY_SECONDS = 3.5


@pytest.mark.integration
def test_a_shared_worker_stops_hits_and_keeps_reading_directly_after_a_stall(
    mongodb_uri: MongoDbUri, tmp_path: Path
) -> None:
    observed = repetition(
        mongodb_uri,
        "shared-default",
        0,
        tmp_path / "reader.log",
        deadline_seconds=20.0,
        grace_seconds=1.0,
    )

    assert observed["end_reason"] == "resolved"
    last_stale = observed["last_stale_hit_after_pause_seconds"]
    assert isinstance(last_stale, float)
    assert last_stale <= SHARED_PROGRESS_EXPIRY_SECONDS
    assert observed["fallback_outcomes"] == {
        "miss": observed["successful_misses_after_last_stale_hit"]
    }
