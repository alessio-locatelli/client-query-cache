from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pymongo import ReadPreference

from client_query_cache._types import (
    BsonDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
)
from development.benchmarks.stream_cost.bootstrap import (
    MINIMUM_BOOTSTRAP_WINDOWS,
    minimum_sample_count,
)
from development.benchmarks.stream_cost.calibration import (
    CalibrationSeries,
    PairedReading,
    PeriodicCalibrationSampler,
    host_clock_stepped,
)
from development.benchmarks.stream_cost.consolidated_stream import (
    PairVariant,
    UnrelatedWriteWorkload,
    counterbalanced_pair_order,
    replay_write_schedule,
    reset_run_state,
    verify_relevant_write_counts_match,
    verify_single_consolidated_stream,
    verify_unrelated_write_minimum,
)
from development.benchmarks.stream_cost.errors import (
    BenchmarkConfigurationError,
    BenchmarkSetupError,
)
from development.benchmarks.stream_cost.lag_capture import (
    DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
    InvalidationLagCapture,
    LagCaptureWindowConfig,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pymongo import MongoClient
    from pymongo.synchronous.collection import Collection

    from client_query_cache import CacheConfig
    from client_query_cache.synchronous.manager import CacheManager
    from development.benchmarks.stream_cost.calibration import TopologyChangeListener
    from development.benchmarks.stream_cost.consolidated_stream import (
        ConsolidatedStreamPairConfig,
    )

_CALIBRATION_ROUNDS = 5
_MINIMUM_RELEVANT_COLLECTIONS = 2
_STREAM_REGISTRATION_TIMEOUT_SECONDS = 15.0
_STREAM_REGISTRATION_POLL_INTERVAL_SECONDS = 0.05
_INVALIDATION_SETTLE_TIMEOUT_SECONDS = 15.0
_INVALIDATION_SETTLE_POLL_INTERVAL_SECONDS = 0.05
_RELEVANT_WRITE_DOCUMENT_ID = "relevant"


def _send_hello(client: MongoClient[BsonDict]) -> Mapping[str, object]:
    return client.admin.command("hello", read_preference=ReadPreference.PRIMARY)


def _await_condition(
    predicate: Callable[[], bool],
    *,
    timeout_seconds: PositiveFloat,
    poll_interval_seconds: PositiveFloat,
    timeout_message: str,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(poll_interval_seconds)
    raise BenchmarkSetupError(timeout_message)


@dataclass(frozen=True, slots=True)
class RunResult:
    variant: PairVariant
    relevant_write_count: NonNegativeInt
    unrelated_write_count_during_window: NonNegativeInt
    raw_lag_windows: tuple[tuple[float, ...], ...]
    invalidation_apply_readings: tuple[PairedReading, ...]


def _activate_consolidated_stream(
    manager: CacheManager[BsonDict],
    *,
    database: str,
    relevant_collection_names: Sequence[str],
) -> None:
    manager[database].raw[relevant_collection_names[0]].insert_one(
        {"_id": _RELEVANT_WRITE_DOCUMENT_ID, "touched": 0}
    )
    for name in relevant_collection_names:
        list(manager[database][name].find({}))
    _await_condition(
        lambda: manager.active_stream_cost_databases() == [database],
        timeout_seconds=_STREAM_REGISTRATION_TIMEOUT_SECONDS,
        poll_interval_seconds=_STREAM_REGISTRATION_POLL_INTERVAL_SECONDS,
        timeout_message=(
            f"the consolidated stream for database {database!r} did not "
            f"register within {_STREAM_REGISTRATION_TIMEOUT_SECONDS:.0f} seconds"
        ),
    )
    verify_single_consolidated_stream(manager, database=database)


def _warm_up_server(
    collection: Collection[BsonDict], *, duration_seconds: NonNegativeFloat
) -> None:
    deadline = time.monotonic() + duration_seconds
    while time.monotonic() < deadline:
        collection.find_one({"_id": _RELEVANT_WRITE_DOCUMENT_ID})


def _execute_run(
    manager: CacheManager[BsonDict],
    capture: InvalidationLagCapture,
    *,
    database: str,
    relevant_collection_names: Sequence[str],
    unrelated_collection_name: str,
    config: ConsolidatedStreamPairConfig,
    schedule: Sequence[NonNegativeFloat],
    variant: PairVariant,
) -> RunResult:
    _activate_consolidated_stream(
        manager, database=database, relevant_collection_names=relevant_collection_names
    )
    _warm_up_server(
        manager[database].raw[relevant_collection_names[0]],
        duration_seconds=config.warmup_duration_seconds,
    )

    unrelated_writer: UnrelatedWriteWorkload | None = None
    if variant is PairVariant.LOADED:
        unrelated_writer = UnrelatedWriteWorkload(
            manager[database].raw[unrelated_collection_name],
            interval_seconds=config.unrelated_write_interval_seconds,
        )
        unrelated_writer.start()

    relevant_collection = manager[database].raw[relevant_collection_names[0]]

    def _issue_relevant_write() -> None:
        relevant_collection.update_one(
            {"_id": _RELEVANT_WRITE_DOCUMENT_ID}, {"$inc": {"touched": 1}}
        )

    try:
        start_monotonic = time.monotonic()
        replay_write_schedule(
            _issue_relevant_write,
            schedule,
            start_monotonic=start_monotonic,
            tolerance_seconds=config.relevant_write_schedule_tolerance_seconds,
        )
        _await_condition(
            lambda: (
                manager.stream_cost_snapshot(database).invalidations >= len(schedule)
            ),
            timeout_seconds=_INVALIDATION_SETTLE_TIMEOUT_SECONDS,
            poll_interval_seconds=_INVALIDATION_SETTLE_POLL_INTERVAL_SECONDS,
            timeout_message=(
                "not all scheduled relevant-write invalidations were applied "
                f"within {_INVALIDATION_SETTLE_TIMEOUT_SECONDS:.0f} seconds"
            ),
        )
    finally:
        if unrelated_writer is not None:
            unrelated_writer.stop()

    snapshot = capture.snapshot(database)
    unrelated_count_during_window = 0
    if unrelated_writer is not None and snapshot.apply_readings:
        unrelated_count_during_window = unrelated_writer.count_between(
            snapshot.apply_readings[0].monotonic_seconds,
            snapshot.apply_readings[-1].monotonic_seconds,
        )
        verify_unrelated_write_minimum(
            unrelated_count_during_window,
            minimum_count=config.unrelated_write_minimum_count,
        )
    total_lag_samples = sum(len(window) for window in snapshot.lag_windows)
    required_lag_samples = minimum_sample_count(config.acceptable_lag_percentile)
    if total_lag_samples < required_lag_samples:
        message = (
            f"only {total_lag_samples} invalidation-lag samples were captured for "
            f"this run, below the {required_lag_samples} required for the "
            f"{config.acceptable_lag_percentile:.2%} percentile to be defined"
        )
        raise BenchmarkSetupError(message)
    if len(snapshot.lag_windows) < MINIMUM_BOOTSTRAP_WINDOWS:
        message = (
            f"only {len(snapshot.lag_windows)} capture window(s) were "
            f"completed for this run, below the {MINIMUM_BOOTSTRAP_WINDOWS} required "
            "for a valid block bootstrap"
        )
        raise BenchmarkSetupError(message)
    return RunResult(
        variant=variant,
        relevant_write_count=snapshot.invalidations,
        unrelated_write_count_during_window=unrelated_count_during_window,
        raw_lag_windows=snapshot.lag_windows,
        invalidation_apply_readings=tuple(
            PairedReading(
                wall_seconds=reading.wall_seconds,
                monotonic_seconds=reading.monotonic_seconds,
            )
            for reading in snapshot.apply_readings
        ),
    )


def _run_single(
    client: MongoClient[BsonDict],
    previous_manager: CacheManager[BsonDict] | None,
    *,
    database: str,
    relevant_collection_names: Sequence[str],
    unrelated_collection_name: str,
    config: ConsolidatedStreamPairConfig,
    schedule: Sequence[NonNegativeFloat],
    variant: PairVariant,
    cache_config: CacheConfig | None,
    lag_capture_config: LagCaptureWindowConfig,
) -> tuple[CacheManager[BsonDict], RunResult]:
    manager = reset_run_state(
        client, previous_manager, database=database, cache_config=cache_config
    )
    try:
        with InvalidationLagCapture(manager._cache, lag_capture_config) as capture:
            run_result = _execute_run(
                manager,
                capture,
                database=database,
                relevant_collection_names=relevant_collection_names,
                unrelated_collection_name=unrelated_collection_name,
                config=config,
                schedule=schedule,
                variant=variant,
            )
    except BaseException:
        manager.close()
        raise
    return manager, run_result


@dataclass(frozen=True, slots=True)
class PairResult:
    control: RunResult
    loaded: RunResult
    calibration: CalibrationSeries


def run_consolidated_stream_pair(
    client: MongoClient[BsonDict],
    listener: TopologyChangeListener,
    *,
    database: str,
    relevant_collection_names: Sequence[str],
    unrelated_collection_name: str,
    config: ConsolidatedStreamPairConfig,
    schedule: Sequence[NonNegativeFloat],
    order: tuple[PairVariant, PairVariant],
    cache_config: CacheConfig | None = None,
    lag_capture_config: LagCaptureWindowConfig = DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
) -> PairResult:
    if len(order) != 2 or set(order) != {PairVariant.CONTROL, PairVariant.LOADED}:
        message = (
            "order must contain exactly one PairVariant.CONTROL and one "
            f"PairVariant.LOADED, got {order}"
        )
        raise BenchmarkConfigurationError(message)
    if len(relevant_collection_names) < _MINIMUM_RELEVANT_COLLECTIONS:
        message = (
            f"relevant_collection_names must name at least "
            f"{_MINIMUM_RELEVANT_COLLECTIONS} collections to characterize a "
            "consolidated stream"
        )
        raise BenchmarkConfigurationError(message)
    if len(set(relevant_collection_names)) != len(relevant_collection_names):
        message = "relevant_collection_names must not contain duplicate names"
        raise BenchmarkConfigurationError(message)
    if unrelated_collection_name in relevant_collection_names:
        message = (
            "unrelated_collection_name must not be one of relevant_collection_names; "
            "writes to a relevant collection cannot stand in for unrelated traffic"
        )
        raise BenchmarkConfigurationError(message)
    if len(schedule) != config.relevant_write_count:
        message = (
            f"schedule has {len(schedule)} writes but config.relevant_write_count "
            f"is {config.relevant_write_count}; the replayed schedule must match "
            "the pre-registered relevant write count"
        )
        raise BenchmarkConfigurationError(message)

    listener.reset()
    sampler = PeriodicCalibrationSampler(
        lambda: _send_hello(client),
        cadence_seconds=config.calibration_cadence_seconds,
        rounds=_CALIBRATION_ROUNDS,
    )
    sampler.start()
    manager: CacheManager[BsonDict] | None = None
    run_results_by_variant: dict[PairVariant, RunResult] = {}
    try:
        for variant in order:
            manager, run_result = _run_single(
                client,
                manager,
                database=database,
                relevant_collection_names=relevant_collection_names,
                unrelated_collection_name=unrelated_collection_name,
                config=config,
                schedule=schedule,
                variant=variant,
                cache_config=cache_config,
                lag_capture_config=lag_capture_config,
            )
            run_results_by_variant[variant] = run_result
            sampler.sample_now()
    finally:
        try:
            calibration_points = sampler.stop()
        finally:
            if manager is not None:  # pragma: no branch
                manager.close()

    series = CalibrationSeries(points=calibration_points)
    if listener.primary_changed or series.has_election_change:
        message = (
            "the replica set's primary changed during the calibration-to-pair "
            "interval; the shared clock offset no longer corresponds to the "
            "stream's event source for both runs"
        )
        raise BenchmarkSetupError(message)
    if series.exceeds_drift_tolerance(config.clock_drift_tolerance_seconds):
        message = (
            "clock drift between calibration samples exceeded the pre-registered "
            "tolerance"
        )
        raise BenchmarkSetupError(message)
    if series.has_host_clock_step(
        tolerance_seconds=config.clock_drift_tolerance_seconds
    ):
        message = (
            "the benchmark host's wall clock was stepped during the "
            "calibration-to-pair interval"
        )
        raise BenchmarkSetupError(message)
    initial_reading = PairedReading(
        wall_seconds=series.initial.wall_t0,
        monotonic_seconds=series.initial.monotonic_t0,
    )
    invalidation_apply_readings = (
        run_results_by_variant[PairVariant.CONTROL].invalidation_apply_readings
        + run_results_by_variant[PairVariant.LOADED].invalidation_apply_readings
    )
    if any(
        host_clock_stepped(
            initial_reading,
            reading,
            tolerance_seconds=config.clock_drift_tolerance_seconds,
        )
        for reading in invalidation_apply_readings
    ):
        message = (
            "the benchmark host's wall clock was stepped while an invalidation "
            "was being applied during the pair"
        )
        raise BenchmarkSetupError(message)

    verify_relevant_write_counts_match(
        run_results_by_variant[PairVariant.CONTROL].relevant_write_count,
        run_results_by_variant[PairVariant.LOADED].relevant_write_count,
        tolerance=config.relevant_write_count_tolerance,
    )

    return PairResult(
        control=run_results_by_variant[PairVariant.CONTROL],
        loaded=run_results_by_variant[PairVariant.LOADED],
        calibration=series,
    )


def run_consolidated_stream_pairs(
    client: MongoClient[BsonDict],
    listener: TopologyChangeListener,
    *,
    database: str,
    relevant_collection_names: Sequence[str],
    unrelated_collection_name: str,
    config: ConsolidatedStreamPairConfig,
    schedule: Sequence[NonNegativeFloat],
    cache_config: CacheConfig | None = None,
    lag_capture_config: LagCaptureWindowConfig = DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
) -> tuple[PairResult, ...]:
    orders = counterbalanced_pair_order(config.pair_count)
    return tuple(
        run_consolidated_stream_pair(
            client,
            listener,
            database=database,
            relevant_collection_names=relevant_collection_names,
            unrelated_collection_name=unrelated_collection_name,
            config=config,
            schedule=schedule,
            order=order,
            cache_config=cache_config,
            lag_capture_config=lag_capture_config,
        )
        for order in orders
    )
