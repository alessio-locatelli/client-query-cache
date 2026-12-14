from __future__ import annotations

from argparse import Namespace
from typing import TYPE_CHECKING, cast

import pytest

from development.research.staleness_window.run import (
    Classification,
    ReadRun,
    Write,
    classify,
    measure,
)

if TYPE_CHECKING:
    from tests.conftest import MongoDbUri

ACKNOWLEDGED = 10.0
READ_SECONDS = 0.0001
MEASURED = 2
INTEGRATION_WRITES = 5


def _run(revision: int, first_start: float, last_start: float) -> ReadRun:
    return ReadRun(
        revision,
        hit=True,
        first_start=first_start,
        first_end=first_start + READ_SECONDS,
        last_start=last_start,
        last_end=last_start + READ_SECONDS,
        count=1,
    )


def _write(*, resident: bool) -> Write:
    return Write(
        MEASURED, ACKNOWLEDGED - 0.002, ACKNOWLEDGED - 0.001, ACKNOWLEDGED, resident
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("resident", "runs", "expected"),
    [
        pytest.param(
            True,
            [_run(1, 9.0, 10.003), _run(2, 10.004, 10.004)],
            Classification(MEASURED, "stale", 0.003 + READ_SECONDS, superseded=False),
            id="stale",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 10.003), _run(3, 10.06, 10.06)],
            Classification(MEASURED, "stale", 0.003 + READ_SECONDS, superseded=True),
            id="stale-superseded",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 9.99), _run(2, 10.001, 10.001)],
            Classification(MEASURED, "fresh", None, superseded=False),
            id="fresh",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 9.99), _run(3, 10.06, 10.06)],
            Classification(MEASURED, "fresh", None, superseded=True),
            id="fresh-superseded",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 9.99)],
            Classification(MEASURED, "incomplete", None, superseded=False),
            id="no-read-after-acknowledgement",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 10.003)],
            Classification(MEASURED, "incomplete", None, superseded=False),
            id="stale-until-the-end",
        ),
        pytest.param(
            True,
            [_run(1, 9.0, 9.99), _run(3, 10.06, 10.06), _run(1, 10.07, 10.07)],
            Classification(MEASURED, "incomplete", None, superseded=True),
            id="incomplete-superseded",
        ),
        pytest.param(
            False,
            [_run(1, 9.0, 10.003), _run(2, 10.004, 10.004)],
            Classification(MEASURED, "excluded", None, superseded=False),
            id="not-resident",
        ),
        pytest.param(
            False,
            [_run(1, 9.0, 10.003), _run(3, 10.06, 10.06)],
            Classification(MEASURED, "excluded", None, superseded=True),
            id="not-resident-superseded",
        ),
    ],
)
def test_a_write_is_classified_from_the_revisions_read_after_its_acknowledgement(
    *, resident: bool, runs: list[ReadRun], expected: Classification
) -> None:
    (actual,) = classify([_write(resident=resident)], runs)

    assert actual.outcome == expected.outcome
    assert actual.superseded == expected.superseded
    assert actual.window_seconds == pytest.approx(expected.window_seconds)


@pytest.mark.integration
def test_every_write_against_a_replica_set_is_classified(
    mongodb_uri: MongoDbUri,
) -> None:
    report = measure(
        mongodb_uri,
        Namespace(
            manager="local",
            target="local",
            writes=INTEGRATION_WRITES,
            write_interval=0.05,
            poll_interval=0.001,
        ),
    )

    classifications = cast("list[dict[str, object]]", report["classifications"])
    classes = [item["outcome"] for item in classifications]
    assert len(classes) == INTEGRATION_WRITES
    assert set(classes) <= {"stale", "fresh"}
