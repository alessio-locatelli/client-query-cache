from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol

from pymongo.asynchronous.database import AsyncDatabase

from client_query_cache._core.traversal import (
    declared_attribute_names,
    ensure_subcollection_name,
)
from client_query_cache.asynchronous._collection import CachedCollection

if TYPE_CHECKING:
    from client_query_cache.asynchronous._manager import CacheManager  # noqa: F401 - The base class names it in a forward reference.

_DATABASE_ATTRIBUTE_NAMES = declared_attribute_names(AsyncDatabase)


class _Subscriptable[Collection](Protocol):
    def __getitem__(self, name: str, /) -> Collection: ...


class DatabaseView[DocumentType: Mapping[str, Any], Manager]:
    __slots__ = ("_database", "_manager")

    def __init__(self, manager: Manager, database: AsyncDatabase[DocumentType]) -> None:
        self._manager = manager
        self._database = database

    @property
    def manager(self) -> Manager:
        return self._manager

    @property
    def name(self) -> str:
        return self._database.name

    @property
    def raw(self) -> AsyncDatabase[DocumentType]:
        return self._database

    def __getattr__[Collection](
        self: _Subscriptable[Collection], name: str
    ) -> Collection:
        ensure_subcollection_name(self, name, _DATABASE_ATTRIBUTE_NAMES)
        return self[name]


class CachedDatabase[DocumentType: Mapping[str, Any]](
    DatabaseView[DocumentType, "CacheManager[DocumentType]"]
):
    __slots__ = ()

    def __getitem__(self, name: str) -> CachedCollection[DocumentType]:
        return CachedCollection(self, self._database[name])
