from __future__ import annotations

import sys
import threading
import types

import numpy as np
from fastembed import TextEmbedding
from qdrant_client import QdrantClient

import cocoindex as coco
from cocoindex._internal.environment import default_env_loop  # noqa: F401

from .config import MODEL_NAME, state_dir

_G = sys.modules.setdefault("_srlc_singletons", types.ModuleType("_srlc_singletons"))
if not hasattr(_G, "QDRANT_DB"):
    _G.QDRANT_DB = coco.ContextKey[QdrantClient]("srlc_qdrant")
    _G.EMBEDDER = coco.ContextKey[TextEmbedding]("srlc_embedder")
    _G.client = None
    _G.client_lock = threading.Lock()
if not hasattr(_G, "pending"):
    _G.pending = {}
    _G.errors = {}
    _G.apps = {}

if not hasattr(_G, "FALKOR_DB"):
    _G.FALKOR_DB = coco.ContextKey[object]("srlc_falkordb")
    _G.falkor_factory = None

QDRANT_DB = _G.QDRANT_DB
EMBEDDER = _G.EMBEDDER
FALKOR_DB = _G.FALKOR_DB


def falkor_factory():
    if _G.falkor_factory is None:
        from cocoindex.connectors import falkordb

        from .config import falkordb_graph, falkordb_url
        _G.falkor_factory = falkordb.ConnectionFactory(falkordb_url(), graph=falkordb_graph())
    return _G.falkor_factory


def get_client() -> QdrantClient:
    with _G.client_lock:
        if _G.client is None:
            path = state_dir() / "qdrant"
            path.mkdir(parents=True, exist_ok=True)
            _G.client = QdrantClient(path=str(path))
        return _G.client


_embedder = None


def get_embedder() -> TextEmbedding:
    global _embedder
    if _embedder is None:
        _embedder = TextEmbedding(MODEL_NAME)
    return _embedder


def embed_query(text: str) -> list[float]:
    return np.asarray(next(iter(get_embedder().embed([text]))), dtype=np.float32).tolist()


async def _lifespan(builder: coco.EnvironmentBuilder):
    state = state_dir()
    (state / "cocoindex").mkdir(parents=True, exist_ok=True)
    builder.settings.db_path = state / "cocoindex"
    builder.provide(QDRANT_DB, get_client())
    builder.provide(EMBEDDER, TextEmbedding(MODEL_NAME))
    from .config import kg_enabled
    if kg_enabled():
        builder.provide(FALKOR_DB, falkor_factory())
    yield


if not getattr(_G, "lifespan_registered", False):
    coco.lifespan(_lifespan)
    _G.lifespan_registered = True
