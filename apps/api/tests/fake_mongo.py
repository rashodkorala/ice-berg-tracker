"""An in-memory stand-in for the parts of Motor the app and scripts use.

It applies filters, sorts and writes the way MongoDB would for the operators the code sends,
and raises on anything else, so a query it does not understand fails instead of passing.
"""
from __future__ import annotations

import copy
from collections import Counter
from types import SimpleNamespace
from typing import Any

import bson
from bson import ObjectId
from pymongo import DeleteOne, IndexModel, UpdateOne

from app import db as app_db


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, key: str | list[tuple[str, int]], direction: int | None = None) -> FakeCursor:
        # Like Motor: either one key and its direction, or a list of (key, direction) pairs.
        keys = key if isinstance(key, list) else [(key, direction)]
        self._docs = _sorted(self._docs, keys)
        return self

    def limit(self, count: int) -> FakeCursor:
        self._docs = self._docs[:count]
        return self

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for doc in self._docs:
            yield copy.deepcopy(doc)


class FakeCollection:
    def __init__(self, docs: list[dict[str, Any]] = (), indexes: list[str] = ()) -> None:
        self.docs = [copy.deepcopy(doc) for doc in docs]
        self.indexes = ["_id_", *indexes]

    def find(
        self, filter: dict[str, Any] | None = None, projection: dict[str, Any] | None = None
    ) -> FakeCursor:
        return FakeCursor([doc for doc in self.docs if _matches(doc, filter or {})])

    async def find_one(
        self,
        filter: dict[str, Any] | None = None,
        projection: dict[str, Any] | None = None,
        sort: list[tuple[str, int]] | None = None,
    ) -> dict[str, Any] | None:
        found = [doc for doc in self.docs if _matches(doc, filter or {})]
        found = _sorted(found, sort or [])
        return copy.deepcopy(found[0]) if found else None

    async def count_documents(self, filter: dict[str, Any]) -> int:
        return sum(1 for doc in self.docs if _matches(doc, filter))

    async def bulk_write(self, ops: list[UpdateOne | DeleteOne], ordered: bool = True):
        deleted = modified = upserted = 0
        for op in ops:
            # pymongo keeps an operation's filter, update and upsert flag in these attributes.
            found = next((doc for doc in self.docs if _matches(doc, op._filter)), None)
            if isinstance(op, DeleteOne):
                if found is not None:
                    self.docs.remove(found)
                    deleted += 1
            elif found is not None:
                before = copy.deepcopy(found)
                _apply_update(found, op._doc, inserting=False)
                modified += found != before
            elif op._upsert:
                doc = {"_id": ObjectId(), **op._filter}
                _apply_update(doc, op._doc, inserting=True)
                self.docs.append(doc)
                upserted += 1
        return SimpleNamespace(
            deleted_count=deleted, modified_count=modified, upserted_count=upserted
        )

    async def update_one(self, filter: dict[str, Any], update: dict[str, Any], upsert=False):
        return await self.bulk_write([UpdateOne(filter, update, upsert=upsert)])

    async def update_many(self, filter: dict[str, Any], update: dict[str, Any]):
        modified = 0
        for doc in self.docs:
            if _matches(doc, filter):
                before = copy.deepcopy(doc)
                _apply_update(doc, update, inserting=False)
                modified += doc != before
        return SimpleNamespace(modified_count=modified)

    def aggregate(self, pipeline: list[dict[str, Any]]) -> FakeCursor:
        """Only a $match, then a $group counting documents by fields: {"_id": {name: "$field",
        ...}, "count": {"$sum": 1}}."""
        if [list(stage) for stage in pipeline] != [["$match"], ["$group"]]:
            raise NotImplementedError(f"pipeline {pipeline}")
        match, group = pipeline[0]["$match"], pipeline[1]["$group"]
        if set(group) != {"_id", "count"} or group["count"] != {"$sum": 1}:
            raise NotImplementedError(f"group {group}")
        counts: Counter[tuple[Any, ...]] = Counter(
            tuple(doc.get(ref.removeprefix("$")) for ref in group["_id"].values())
            for doc in self.docs
            if _matches(doc, match)
        )
        return FakeCursor(
            [
                {"_id": dict(zip(group["_id"], values, strict=True)), "count": count}
                for values, count in counts.items()
            ]
        )

    async def create_indexes(self, indexes: list[IndexModel]) -> list[str]:
        names = [index.document["name"] for index in indexes]
        self.indexes.extend(name for name in names if name not in self.indexes)
        return names

    async def index_information(self) -> dict[str, Any]:
        return {name: {} for name in self.indexes}

    async def drop_index(self, name: str) -> None:
        self.indexes.remove(name)


class FakeDatabase:
    def __init__(self, collections: dict[str, FakeCollection]) -> None:
        self.collections = collections

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())

    async def list_collection_names(self) -> list[str]:
        return list(self.collections)

    async def drop_collection(self, name: str) -> None:
        self.collections.pop(name, None)

    async def command(self, name: str) -> dict[str, Any]:
        if name != "dbstats":
            raise NotImplementedError(name)
        # Real BSON sizes for the data; a nominal 16 bytes per document per index.
        collections = self.collections.values()
        return {
            "dataSize": sum(len(bson.encode(doc)) for c in collections for doc in c.docs),
            "indexSize": sum(16 * len(c.docs) * len(c.indexes) for c in collections),
        }


def _matches(doc: dict[str, Any], filter: dict[str, Any]) -> bool:
    return all(_field_matches(doc, key, wanted) for key, wanted in filter.items())


def _field_matches(doc: dict[str, Any], key: str, wanted: Any) -> bool:
    present = key in doc
    value = doc.get(key)
    if not isinstance(wanted, dict):
        return value == wanted
    for op, arg in wanted.items():
        if op == "$in":
            ok = value in arg
        elif op == "$nin":
            ok = value not in arg
        elif op == "$ne":
            ok = value != arg
        elif op == "$exists":
            ok = present == arg
        elif op == "$gt":
            ok = present and value is not None and value > arg
        elif op == "$gte":
            ok = present and value is not None and value >= arg
        elif op == "$lte":
            ok = present and value is not None and value <= arg
        else:
            raise NotImplementedError(f"filter operator {op}")
        if not ok:
            return False
    return True


def _apply_update(doc: dict[str, Any], update: dict[str, Any], *, inserting: bool) -> None:
    for op, fields in update.items():
        if op == "$set" or (op == "$setOnInsert" and inserting):
            doc.update(copy.deepcopy(fields))
        elif op == "$setOnInsert":
            continue
        elif op == "$unset":
            for field in fields:
                doc.pop(field, None)
        elif op in ("$min", "$max"):
            for field, value in fields.items():
                if field not in doc or _beyond(op, value, doc[field]):
                    doc[field] = value
        else:
            raise NotImplementedError(f"update operator {op}")


def _beyond(op: str, value: Any, current: Any) -> bool:
    """Whether $min or $max replaces `current` with `value`."""
    # MongoDB orders null before every other value.
    if current is None:
        return op == "$max"
    return value < current if op == "$min" else value > current


def _sorted(docs: list[dict[str, Any]], keys: list[tuple[str, int]]) -> list[dict[str, Any]]:
    # MongoDB orders a missing or null value before every other value.
    for key, direction in reversed(keys):
        docs = sorted(
            docs,
            key=lambda doc, key=key: (doc.get(key) is not None, doc.get(key)),
            reverse=direction < 0,
        )
    return docs


def use_fake_database(monkeypatch: Any, db: FakeDatabase) -> FakeDatabase:
    """Make app.db hand out `db`, so every collection the app opens is this in-memory one."""
    monkeypatch.setattr(app_db, "_db", db)
    return db
