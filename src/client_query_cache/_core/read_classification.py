from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pymongo import ReadPreference

from client_query_cache._core.canonical import (
    Canonical,
    canonicalize,
)
from client_query_cache._core.errors import UnsupportedCacheRequestError
from client_query_cache._core.find_one_reads import (
    CollationInput,
    find_one_options_cacheable,
)
from client_query_cache._core.read_validation import (
    is_filter_cacheable,
    is_pipeline_cacheable,
    is_projection_cacheable,
)
from client_query_cache._core.snapshots import BypassReason

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def request_bypass_reason(
    session: object | None,
    read_preference: object,
    read_concern_level: str | None,
    *,
    has_unsupported_options: bool,
    bound_session: object,
) -> BypassReason | None:
    if session is not None or not callable(bound_session):
        return BypassReason.SESSION
    try:
        effective_session = bound_session()
    except Exception:  # noqa: BLE001 - Failed private inspection must defer to native reads.
        return BypassReason.SESSION
    if effective_session is not None:
        return BypassReason.SESSION
    if read_preference != ReadPreference.PRIMARY or read_concern_level not in {
        None,
        "majority",
    }:
        return BypassReason.READ_PROFILE
    if has_unsupported_options:
        return BypassReason.UNSUPPORTED_OPTIONS
    return None


def aggregate_has_unsupported_options(
    kwargs: Mapping[str, object], let: object, comment: object
) -> bool:
    return (
        let is not None
        or comment is not None
        or (bool(kwargs) and (len(kwargs) != 1 or "collation" not in kwargs))
    )


def _prepare_key(raw_key: object) -> tuple[Canonical, BypassReason | None]:
    try:
        return canonicalize(raw_key), None
    except UnsupportedCacheRequestError:
        return None, BypassReason.UNCANONICALIZABLE_KEY


def prepare_query_key(
    filter_query: Mapping[str, Any] | None,
    projection: Mapping[str, Any] | Sequence[str] | None,
    raw_key: object,
) -> tuple[Canonical, BypassReason | None]:
    if not is_filter_cacheable(filter_query):
        return None, BypassReason.UNSAFE_FILTER
    if not is_projection_cacheable(projection):
        return None, BypassReason.UNSAFE_PROJECTION
    return _prepare_key(raw_key)


def prepare_pipeline_key(
    pipeline: Sequence[Mapping[str, Any]], raw_key: object
) -> tuple[Canonical, BypassReason | None]:
    if not is_pipeline_cacheable(pipeline):
        return None, BypassReason.UNSAFE_PIPELINE
    return _prepare_key(raw_key)


def find_one_bypass_reason(
    filter_query: Mapping[str, Any],
    projection: Mapping[str, Any] | Sequence[str] | None,
    sort: Sequence[tuple[str, int]] | None,
    collation: CollationInput | None,
) -> BypassReason | None:
    if not find_one_options_cacheable(sort, collation):
        return BypassReason.UNSUPPORTED_OPTIONS
    if not is_filter_cacheable(filter_query):
        return BypassReason.UNSAFE_FILTER
    if not is_projection_cacheable(projection):
        return BypassReason.UNSAFE_PROJECTION
    return None
