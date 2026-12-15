"""Process-wide singletons: Qdrant client, embedder, CocoIndex context keys and lifespan.

Streamlit re-executes modules when source files change, but CocoIndex context keys, app names,
the lifespan and the Qdrant file lock can only be created once per process. They therefore live in
a module without a source file (so Streamlit does not watch it); a re-executed module reuses them.
"""

from __future__ import annotations

import sys
import threading
import types

import numpy as np
from fastembed import TextEmbedding
from qdrant_client import QdrantClient

import cocoindex as coco
from cocoindex._internal.environment import default_env_loop  # noqa: F401  (re-exported)

from .config import MODEL_NAME, state_dir

_G = sys.modules.setdefault("_srlc_singletons", types.ModuleType("_srlc_singletons"))
if not hasattr(_G, "QDRANT_DB"):
    _G.QDRANT_DB = coco.ContextKey[QdrantClient]("srlc_qdrant")
    _G.EMBEDDER = coco.ContextKey[TextEmbedding]("srlc_embedder")
    _G.client = None
    _G.client_lock = threading.Lock()
if not hasattr(_G, "pending"):
    _G.pending = {}  # pipeline name -> files of the run in progress
    _G.errors = {}  # pipeline name -> per-file errors of the run in progress
    _G.apps = {}  # pipeline name -> coco.App (created once)

if not hasattr(_G, "FALKOR_DB"):
    _G.FALKOR_DB = coco.ContextKey[object]("srlc_falkordb")  # falkordb.ConnectionFactory
    _G.falkor_factory = None  # tests can set a stand-in factory before the first run

QDRANT_DB = _G.QDRANT_DB
EMBEDDER = _G.EMBEDDER
FALKOR_DB = _G.FALKOR_DB


def falkor_factory():
    """Connection factory for the knowledge-graph target (no connection is opened until first use)."""
    if _G.falkor_factory is None:
        from cocoindex.connectors import falkordb

        from .config import falkordb_graph, falkordb_url
        _G.falkor_factory = falkordb.ConnectionFactory(falkordb_url(), graph=falkordb_graph())
    return _G.falkor_factory


def get_client() -> QdrantClient:
    """Qdrant Local locks its folder to one client per process, so everything shares this one."""
    with _G.client_lock:
        if _G.client is None:
            path = state_dir() / "qdrant"
            path.mkdir(parents=True, exist_ok=True)
            _G.client = QdrantClient(path=str(path))
        return _G.client


_embedder = None


def get_embedder() -> TextEmbedding:
    """Embedder for query-time use (the CocoIndex lifespan creates its own for ingestion)."""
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
    if kg_enabled():  # knowledge graph is opt-in (needs a FalkorDB server)
        builder.provide(FALKOR_DB, falkor_factory())
    yield


if not getattr(_G, "lifespan_registered", False):
    coco.lifespan(_lifespan)
    _G.lifespan_registered = True
