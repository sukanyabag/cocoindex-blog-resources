from __future__ import annotations

from typing import Iterator

from .runtime import get_client


def scroll(collection: str, fields: list[str] | bool = True) -> Iterator[dict]:
    client = get_client()
    if not client.collection_exists(collection):
        return
    offset = None
    while True:
        recs, offset = client.scroll(collection, limit=1000, offset=offset,
                                     with_payload=fields, with_vectors=False)
        for r in recs:
            yield r.payload
        if offset is None:
            return


def count_by(collection: str, field: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for p in scroll(collection, [field]):
        out[p[field]] = out.get(p[field], 0) + 1
    return out
