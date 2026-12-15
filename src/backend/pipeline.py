"""A Pipeline describes one source -> embeddings -> Qdrant collection flow; the engine runs any of them.

Each pipeline gets its own CocoIndex App (own name, own tracking, own collection), so resetting or
failing one never touches another.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from qdrant_client.http import models as qm

import cocoindex as coco
from cocoindex.connectors import qdrant
from cocoindex.resources.schema import VectorSchema

from .config import EMBED_DIM
from .diffing import Annotate
from .runtime import _G, EMBEDDER, QDRANT_DB


@dataclass(frozen=True)
class Pipeline:
    name: str  # key in the registry and in runs.jsonl
    app_name: str  # CocoIndex app name (changing it orphans existing tracking state)
    collection: str
    key_field: str  # payload field that uniquely identifies an item
    item_fn_name: str  # CocoIndex component name (also changing it orphans tracking state)
    id_namespace: str  # point id = uuid5(f"{id_namespace}/{key}")
    list_sources: Callable[[], list[Path]]
    read_items: Callable[[Path], list[dict]]  # one source file -> payload dicts (each has key_field)
    embed_text: Callable[[dict], str]
    annotate: Annotate | None = None  # adds pipeline-specific flags to change records
    title: str = ""
    extra: dict = field(default_factory=dict)


_REGISTRY: dict[str, Pipeline] = {}


def register(p: Pipeline) -> Pipeline:
    _REGISTRY[p.name] = p
    return p


def get(name: str) -> Pipeline:
    return _REGISTRY[name]


def all_pipelines() -> list[Pipeline]:
    return list(_REGISTRY.values())


def point_id(p: Pipeline, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{p.id_namespace}/{key}"))


def _make_item_fn(p: Pipeline):
    async def _impl(item: dict, target: qdrant.CollectionTarget) -> None:
        embedder = coco.use_context(EMBEDDER)
        vec = next(iter(embedder.embed([p.embed_text(item)])))
        target.declare_point(
            qm.PointStruct(
                id=point_id(p, item[p.key_field]),
                vector=np.asarray(vec, dtype=np.float32).tolist(),
                payload=item,
            )
        )

    # mount_each derives the component path from the function name; keep it stable per pipeline
    _impl.__name__ = _impl.__qualname__ = p.item_fn_name
    return coco.fn(memo=True)(_impl)


def get_app(p: Pipeline) -> coco.App:
    """The CocoIndex App of a pipeline, created once per process."""
    if p.name in _G.apps:
        return _G.apps[p.name]
    item_fn = _make_item_fn(p)

    async def app_main() -> None:
        target = await qdrant.mount_collection_target(
            QDRANT_DB,
            p.collection,
            await qdrant.CollectionSchema.create(
                qdrant.QdrantVectorDef(
                    schema=VectorSchema(dtype=np.dtype(np.float32), size=EMBED_DIM),
                    distance="cosine",
                )
            ),
        )
        items: dict[str, dict] = {}
        errors = _G.errors.setdefault(p.name, [])
        for f in _G.pending.get(p.name, []):
            try:
                read = p.read_items(Path(f))
            except Exception as e:  # one unreadable file must not stop the others
                errors.append({"file": Path(f).name, "error": f"{type(e).__name__}: {e}"})
                continue
            for it in read:
                key = it[p.key_field]
                if key in items:
                    raise ValueError(f"Duplicate key {key!r} (file {f})")
                items[key] = it
        await coco.mount_each(item_fn, items.items(), target)

    app_main.__name__ = app_main.__qualname__ = "app_main"
    _G.apps[p.name] = coco.App(p.app_name, coco.fn(app_main))
    return _G.apps[p.name]
