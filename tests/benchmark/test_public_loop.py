from __future__ import annotations

import asyncio
import pickle  # noqa: S403 - exercise the trusted spawn payload
import sys
from typing import TYPE_CHECKING, Literal

import pytest
import uvloop

from development.benchmarks import public_shared_cache as harness

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "loop_name", ["asyncio", "uvloop"], ids=["standard", "optional"]
)
def test_worker_uses_the_serialized_loop_selection(
    monkeypatch: pytest.MonkeyPatch, loop_name: Literal["asyncio", "uvloop"]
) -> None:
    observed = harness.Observation([], 0, 0, 0, 0, 0)

    async def measure(window: harness.Window) -> harness.Observation:
        assert window.async_loop == loop_name
        loop = asyncio.get_running_loop()
        assert isinstance(loop, uvloop.Loop) == (loop_name == "uvloop")
        await asyncio.sleep(0)
        return observed

    monkeypatch.setattr(harness, "_measure_async", measure)
    window = harness.Window(
        "unused", "direct", "async", "hot", 0, 1, None, async_loop=loop_name
    )
    restored = pickle.loads(pickle.dumps(window))  # noqa: S301 - local payload
    assert harness._worker(restored) is observed


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--async-loop", "uvloop"], "cannot load requested loop uvloop"),
        (["--selective", "insert"], "--selective applies only"),
        (["--policy-collection", "unrelated"], "--policy-collection requires"),
        (["--shared-budget-bytes", "0"], "shared budget and arena"),
        (["--shared-arena-bytes", "-1"], "shared budget and arena"),
        (["--event-bytes"], "--event-bytes is an instrumentation run"),
        (
            ["--event-bytes", "--write-interval", "0.02", "--validate"],
            "--event-bytes is an instrumentation run",
        ),
    ],
    ids=(
        "unavailable-loop",
        "selective-direct",
        "policy-without-selective",
        "budget",
        "arena",
        "event-bytes-without-writer",
        "event-bytes-validated",
    ),
)
def test_invalid_arguments_fail_before_database_setup(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    arguments: list[str],
    message: str,
) -> None:
    def unavailable(name: str) -> None:
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(harness, "import_module", unavailable)
    output = tmp_path / "unused.json"
    monkeypatch.setattr(
        sys, "argv", ["public_shared_cache", f"--output={output}", *arguments]
    )
    with pytest.raises(SystemExit, match="2"):
        harness.main()
    assert message in capsys.readouterr().err
    assert not output.exists()
