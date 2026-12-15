from __future__ import annotations

import itertools
import json
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import dns.exception
import dns.resolver

from client_query_cache._types import NonNegativeFloat, NonNegativeInt, PositiveFloat

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

logger = logging.getLogger(__name__)

ATLAS_PROJECT_ID_ENV_VAR = "REAL_MONGODB_ATLAS_PROJECT_ID"

_METRIC_TYPES = (
    "NETWORK_BYTES_IN",
    "NETWORK_BYTES_OUT",
    "NETWORK_NUM_REQUESTS",
    "OPCOUNTER_QUERY",
)
_GRANULARITY = "PT1M"
_PERIOD = "PT5M"
_PRIMARY_PROCESS_TYPE_NAME = "REPLICA_PRIMARY"
_ATLAS_TIMEOUT_SECONDS = 30.0
_ATLAS_COLLECTION_BUDGET_SECONDS = 8.0


@dataclass(frozen=True, slots=True)
class BandwidthEvidence:
    host_id: str
    measurements: Mapping[str, tuple[NonNegativeFloat, ...]]


def requested_metric_types() -> tuple[str, ...]:
    return _METRIC_TYPES


def resolve_atlas_project_id() -> str | None:
    return os.environ.get(ATLAS_PROJECT_ID_ENV_VAR) or None


def _run_atlas(arguments: Sequence[str], *, timeout: PositiveFloat) -> str:
    atlas_path = shutil.which("atlas")
    if atlas_path is None:
        message = "the atlas CLI is not installed or not on PATH"
        raise RuntimeError(message)
    completed = subprocess.run(  # noqa: S603 - fixed argument lists built from trusted values
        [atlas_path, *arguments, "--output", "json"],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return completed.stdout


def _resolve_srv_members(mongodb_uri: str) -> frozenset[tuple[str, NonNegativeInt]]:
    parsed = urlparse(mongodb_uri)
    if parsed.scheme != "mongodb+srv":
        message = (
            "Atlas bandwidth evidence requires a mongodb+srv:// connection "
            "string to resolve the deployment's cluster members"
        )
        raise RuntimeError(message)
    hostname = parsed.hostname
    if not hostname:
        message = (
            "could not determine a hostname from the real deployment's "
            "connection string to resolve its cluster members"
        )
        raise RuntimeError(message)
    answer = dns.resolver.resolve(f"_mongodb._tcp.{hostname}", "SRV")
    return frozenset(
        (str(record.target).rstrip(".").lower(), record.port) for record in answer
    )


def _process_matches_srv_members(
    process: Mapping[str, Any], members: frozenset[tuple[str, NonNegativeInt]]
) -> bool:
    try:
        port = process["port"]
    except KeyError:
        return False
    try:
        user_alias = process["userAlias"]
    except KeyError:
        user_alias = None
    try:
        hostname = process["hostname"]
    except KeyError:
        hostname = None
    candidate_hostnames = (user_alias, hostname)
    return any(
        (str(hostname).lower(), int(port)) in members
        for hostname in candidate_hostnames
        if hostname and port
    )


def _primary_process_host_id(
    project_id: str,
    members: frozenset[tuple[str, NonNegativeInt]],
    *,
    timeout: PositiveFloat,
) -> str:
    payload = json.loads(
        _run_atlas(["processes", "list", "--projectId", project_id], timeout=timeout)
    )
    for process in payload["results"]:
        if process["typeName"] == _PRIMARY_PROCESS_TYPE_NAME and (
            _process_matches_srv_members(process, members)
        ):
            return str(process["id"])
    message = (
        f"no {_PRIMARY_PROCESS_TYPE_NAME} process matching the configured "
        "deployment's SRV-resolved members was found in the configured Atlas project"
    )
    raise RuntimeError(message)


def _measurements_by_type(
    payload: Mapping[str, Any],
) -> dict[str, tuple[NonNegativeFloat, ...]]:
    measurements: dict[str, tuple[NonNegativeFloat, ...]] = {}
    for measurement in payload["measurements"]:
        values: list[NonNegativeFloat] = []
        for point in measurement["dataPoints"]:
            try:
                values.append(point["value"])
            except KeyError:
                continue
        if values:
            measurements[measurement["name"]] = tuple(values)
    return measurements


def _fetch_process_and_metrics(
    project_id: str, mongodb_uri: str, deadline: NonNegativeFloat
) -> tuple[str, Mapping[str, Any]] | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        logger.warning(
            "Atlas bandwidth evidence unavailable: collection budget "
            "exhausted before listing processes"
        )
        return None
    members = _resolve_srv_members(mongodb_uri)
    host_id = _primary_process_host_id(
        project_id, members, timeout=min(_ATLAS_TIMEOUT_SECONDS, remaining)
    )
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        logger.warning(
            "Atlas bandwidth evidence unavailable: collection budget "
            "exhausted before fetching metrics"
        )
        return None
    type_arguments = itertools.chain.from_iterable(
        ("--type", metric_type) for metric_type in _METRIC_TYPES
    )
    payload = json.loads(
        _run_atlas(
            [
                "metrics",
                "processes",
                host_id,
                "--projectId",
                project_id,
                "--granularity",
                _GRANULARITY,
                "--period",
                _PERIOD,
                *type_arguments,
            ],
            timeout=min(_ATLAS_TIMEOUT_SECONDS, remaining),
        )
    )
    return host_id, payload


def _warn_unavailable(error: Exception) -> None:
    logger.warning("Atlas bandwidth evidence unavailable: %s", error)


def collect_bandwidth_evidence(
    project_id: str, mongodb_uri: str
) -> BandwidthEvidence | None:
    deadline = time.monotonic() + _ATLAS_COLLECTION_BUDGET_SECONDS
    try:
        process_and_metrics = _fetch_process_and_metrics(
            project_id, mongodb_uri, deadline
        )
    except subprocess.CalledProcessError as error:
        logger.warning(
            "Atlas bandwidth evidence unavailable: atlas CLI exited with status %s",
            error.returncode,
        )
        return None
    except subprocess.TimeoutExpired:
        logger.warning("Atlas bandwidth evidence unavailable: atlas CLI timed out")
        return None
    except OSError as error:
        _warn_unavailable(error)
        return None
    except RuntimeError as error:
        _warn_unavailable(error)
        return None
    except ValueError as error:
        _warn_unavailable(error)
        return None
    except dns.exception.DNSException as error:
        _warn_unavailable(error)
        return None
    if process_and_metrics is None:
        return None
    host_id, payload = process_and_metrics
    measurements = _measurements_by_type(payload)
    if not measurements:
        logger.warning("Atlas returned no bandwidth data points for host %r", host_id)
        return None
    return BandwidthEvidence(host_id=host_id, measurements=measurements)
