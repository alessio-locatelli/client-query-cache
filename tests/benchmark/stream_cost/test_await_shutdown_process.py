from __future__ import annotations

import multiprocessing
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
from pymongo.errors import ConnectionFailure

from development.benchmarks.stream_cost import await_run
from development.benchmarks.stream_cost.await_configuration import (
    load_await_configuration,
)
from development.benchmarks.stream_cost.errors import BenchmarkSetupError

if TYPE_CHECKING:
    from development.benchmarks.stream_cost.await_model import AwaitConfiguration

pytestmark = pytest.mark.unit


@pytest.fixture
def configuration() -> AwaitConfiguration:
    return load_await_configuration(
        Path(
            "docs/development/reports/stream-cost/await-v1/config.v1.json"
        ).read_bytes()
    )


@pytest.mark.parametrize(
    ("failure", "message", "exitcode"),
    [
        ("timeout", "registered deadline", None),
        ("exit", "without evidence", 1),
        ("error", "failed measurement", 0),
        ("stalled-after-reply", "did not exit before its registered deadline", None),
        ("failed-exit-after-reply", "exited with code 1", 1),
    ],
    ids=["timeout", "exit", "error", "stalled-after-reply", "failed-exit-after-reply"],
)
def test_bounded_shutdown_reaps_worker_on_failure(
    configuration: AwaitConfiguration,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    message: str,
    exitcode: Literal[0, 1] | None,
) -> None:
    context = MagicMock()
    reader, writer = MagicMock(), MagicMock()
    context.Pipe.return_value = reader, writer
    reader.poll.return_value = failure != "timeout"
    reader.recv.return_value = "failed measurement"
    if failure == "exit":
        reader.recv.side_effect = EOFError
    process = context.Process.return_value
    needs_kill = exitcode is None
    process.is_alive.return_value = needs_kill
    process.exitcode = exitcode
    monkeypatch.setattr(multiprocessing, "get_context", lambda _: context)
    monkeypatch.setattr(
        await_run, "time", Mock(monotonic=Mock(side_effect=(10.0, 11.0)))
    )
    with pytest.raises(BenchmarkSetupError, match=message):
        await_run.run_bounded_shutdown(
            "mongodb://localhost:27017",
            configuration,
            block=0,
            candidate=1000,
            model="sync",
        )
    timeout = configuration["shutdown_window_timeout_seconds"]
    reader.poll.assert_called_once_with(timeout)
    assert process.kill.call_count == needs_kill
    expected_joins = [] if failure in {"timeout", "exit"} else [call(timeout - 1)]
    if needs_kill:
        expected_joins.append(call())
    assert process.join.call_args_list == expected_joins
    process.close.assert_called_once_with()
    writer.close.assert_called_once_with()


@pytest.mark.parametrize(
    "error",
    [
        BenchmarkSetupError("measurement failed"),
        ConnectionFailure("private command"),
        TimeoutError(),
    ],
    ids=["measurement", "driver", "timeout"],
)
def test_shutdown_worker_returns_safe_failure_evidence(
    configuration: AwaitConfiguration, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(await_run, "run_shutdown", AsyncMock(side_effect=error))
    connection = MagicMock()
    await_run._shutdown_worker(
        connection,
        "mongodb://localhost:27017",
        configuration,
        block=0,
        candidate=1000,
        model="sync",
    )
    expected = (
        str(error) if isinstance(error, BenchmarkSetupError) else type(error).__name__
    )
    connection.send.assert_called_once_with(expected)
