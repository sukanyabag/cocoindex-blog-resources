"""Read side of the knowledge graph in FalkorDB: health check, snapshot, vectors, retrieval, Cypher.

Writes of nodes and relationships go through CocoIndex (sync.py). The only direct write is
`write_vectors`: the CocoIndex connector stores a vector as a plain list, while FalkorDB's vector
index only covers vecf32 values, so the serve step converts the section vectors after each sync.

`use_backend` swaps the backend (tests use an in-memory stand-in with the same methods).
"""

from __future__ import annotations

import numpy as np

from ..config import falkordb_graph, falkordb_url
from .schema import HIDDEN_PROPS, VECTOR_FIELD, VECTOR_LABEL


class FalkorBackend:
    def __init__(self, url: str, graph: str):
        self.url, self.graph_name = url, graph
        self._db = None

    def _client(self):
        if self._db is None:
            from falkordb import FalkorDB
            self._db = FalkorDB.from_url(self.url, socket_connect_timeout=2, socket_timeout=60)
        return self._db

    def _graph(self):
        return self._client().select_graph(self.graph_name)

    def ping(self) -> str | None:
        """None when the server answers, else the error message."""
        try:
            self._client().connection.ping()
            return None
        except Exception as e:  # noqa: BLE001
            self._db = None
            return f"{type(e).__name__}: {e}"

    def exists(self) -> bool:
        return self.graph_name in self._client().list_graphs()

    def snapshot(self) -> tuple[dict[str, dict], set[tuple[str, str, str]]]:
        """(id -> node properties incl. 'label', {(rel type, from id, to id)}) for the whole graph."""
        if not self.exists():
            return {}, set()
        g = self._graph()
        nodes = {}
        for label, props in g.query("MATCH (n) RETURN labels(n)[0], properties(n)").result_set:
            props = {k: v for k, v in props.items() if k not in HIDDEN_PROPS}
            if "id" in props:
                nodes[props["id"]] = {"label": label, **props}
        edges = {tuple(r) for r in g.query("MATCH (a)-[r]->(b) RETURN type(r), a.id, b.id").result_set}
        return nodes, edges

    def write_vectors(self, rows: list[tuple[str, list[float]]]) -> None:
        g = self._graph()
        for i in range(0, len(rows), 100):
            batch = [{"id": nid, "v": v} for nid, v in rows[i:i + 100]]
            g.query(f"UNWIND $rows AS r MATCH (s:{VECTOR_LABEL} {{id: r.id}}) "
                    f"SET s.{VECTOR_FIELD} = vecf32(r.v)", {"rows": batch})

    def vector_search(self, vec: list[float], k: int) -> tuple[list[tuple[str, float]], str]:
        """[(section id, cosine similarity)] best first, plus how it was searched."""
        g = self._graph()
        try:
            res = g.query(f"CALL db.idx.vector.queryNodes('{VECTOR_LABEL}', '{VECTOR_FIELD}', $k, vecf32($q)) "
                          "YIELD node, score RETURN node.id, score", {"k": k, "q": vec}).result_set
            if res:  # FalkorDB returns the cosine distance
                return [(nid, 1.0 - float(score)) for nid, score in res], "FalkorDB vector index"
        except Exception:  # noqa: BLE001  (index not ready: fall back to an exact scan)
            pass
        rows = g.query(f"MATCH (s:{VECTOR_LABEL}) WHERE s.{VECTOR_FIELD} IS NOT NULL "
                       f"RETURN s.id, s.{VECTOR_FIELD}").result_set
        return _exact(vec, rows, k), "exact scan (vector index not available)"

    def cypher(self, query: str, params: dict | None = None) -> tuple[list[str], list[list]]:
        """Read-only query (GRAPH.RO_QUERY: writes are refused by the server)."""
        res = self._graph().ro_query(query, params or {}, timeout=15000)
        cols = [h[1] if isinstance(h, (list, tuple)) else str(h) for h in (res.header or [])]
        return cols, [list(r) for r in res.result_set]


def _exact(vec, rows, k):
    if not rows:
        return []
    q = np.asarray(vec, dtype=np.float32)
    ids = [r[0] for r in rows]
    m = np.asarray([r[1] for r in rows], dtype=np.float32)
    sims = m @ q / (np.linalg.norm(m, axis=1) * (np.linalg.norm(q) or 1.0) + 1e-9)
    order = np.argsort(-sims)[:k]
    return [(ids[i], float(sims[i])) for i in order]


_backend = None


def backend():
    global _backend
    if _backend is None:
        _backend = FalkorBackend(falkordb_url(), falkordb_graph())
    return _backend


def use_backend(b) -> None:
    global _backend
    _backend = b


def browser_url() -> str:
    """The FalkorDB browser shipped in the falkordb/falkordb image (port 3000 on the same host)."""
    from urllib.parse import urlsplit
    host = urlsplit(falkordb_url()).hostname or "localhost"
    return f"http://{host}:3000"
