from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from pymongo.collation import Collation

from client_query_cache._core.collation import collation_document

if TYPE_CHECKING:
    from collections.abc import Mapping

_OMITTED = object()
_DEFAULT_CACHE_OPTIONS = (0, _OMITTED, None, _OMITTED)
_SUPPORTED_COUNT_OPTIONS = frozenset(("skip", "limit", "collation", "hint"))


class CountReadOptions(TypedDict):
    cache_options: tuple[object, object, object, object]
    has_unsupported_options: bool


def count_read_options(kwargs: Mapping[str, object]) -> CountReadOptions:
    if not kwargs:
        return {
            "cache_options": _DEFAULT_CACHE_OPTIONS,
            "has_unsupported_options": False,
        }
    skip: object = 0
    limit = _OMITTED
    collation: object = None
    hint = _OMITTED
    if "skip" in kwargs:
        skip = kwargs["skip"]
    if "limit" in kwargs:
        limit = kwargs["limit"]
    if "collation" in kwargs:
        collation = kwargs["collation"]
    if "hint" in kwargs:
        hint = kwargs["hint"]
    if isinstance(collation, Collation):
        collation = collation_document(collation)
    cache_options = (skip, limit, collation, hint)
    return {
        "cache_options": cache_options,
        "has_unsupported_options": not _SUPPORTED_COUNT_OPTIONS.issuperset(kwargs),
    }
