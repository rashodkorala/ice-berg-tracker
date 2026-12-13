"""Apply one update to many stored documents without one huge write."""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any


async def update_in_batches(
    collection: Any, query: dict[str, Any], update: dict[str, Any], *, batch_size: int
) -> AsyncIterator[int]:
    """Apply `update` to every document matching `query`, `batch_size` documents at a time.

    Yields how many documents each batch changed.

    Atlas closed the connection on one 221,024-operation bulk write, so this walks the
    matching documents in _id order and updates one bounded batch at a time.
    """
    after_id = None
    while True:
        batch_query = dict(query)
        if after_id is not None:
            batch_query["_id"] = {"$gt": after_id}
        cursor = collection.find(batch_query, {"_id": 1}).sort("_id", 1).limit(batch_size)
        ids = [doc["_id"] async for doc in cursor]
        if not ids:
            return
        result = await collection.update_many({"_id": {"$in": ids}}, update)
        yield result.modified_count
        after_id = ids[-1]
