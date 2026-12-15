"""In-memory stand-in for a FalkorDB server, for tests on machines without one (e.g. no Docker).

It executes exactly the Cypher statements the CocoIndex FalkorDB connector issues (node MERGE / DETACH
DELETE, relationship MERGE / DELETE, index DDL) plus the read-side methods of backend.kg.graphdb.
Anything else raises, so a connector change shows up as a test failure instead of being ignored.
It is not a Cypher engine: the read-side Cypher of graphdb.FalkorBackend is not exercised by it.
"""

from __future__ import annotations

import re

from cocoindex.connectors import falkordb

_L = r"`(\w+)`"
NODE_UPSERT = re.compile(rf"^MERGE \(n:{_L} \{{`(\w+)`: \$key_0\}}\)( SET n \+= \$props)?$")
NODE_DELETE = re.compile(rf"^MATCH \(n:{_L} \{{`(\w+)`: \$key_0\}}\) DETACH DELETE n$")
NODE_DELETE_ALL = re.compile(rf"^MATCH \(n:{_L}\) DETACH DELETE n$")
REL_UPSERT = re.compile(rf"^MERGE \(s:{_L} \{{`\w+`: \$from_key_0\}}\) MERGE \(t:{_L} \{{`\w+`: \$to_key_0\}}\) "
                        rf"WITH s, t OPTIONAL MATCH \(a\)-\[o:{_L} .*MERGE \(s\)-\[r:`\w+` \{{`\w+`: \$rel_key_0\}}\]->\(t\)"
                        r"( SET r \+= \$props)?$")
REL_DELETE = re.compile(rf"^MATCH \(\)-\[r:{_L} \{{`\w+`: \$key_0\}}\]->\(\) DELETE r$")
REL_DELETE_ALL = re.compile(rf"^MATCH \(\)-\[r:{_L}\]->\(\) DELETE r$")
DDL = re.compile(r"^(CREATE|DROP) (VECTOR )?INDEX ")


class _Result:
    def __init__(self, rows=None):
        self.result_set = rows or []
        self.header = []


class Store:
    def __init__(self):
        self.nodes: dict[tuple[str, str], dict] = {}  # (label, id) -> props (incl. id)
        self.rels: dict[tuple[str, str], tuple[tuple, tuple, dict]] = {}  # (type, rel id) -> (from, to, props)
        self.queries = 0
        self.writes = 0

    def _detach(self, key):
        for rk in [k for k, (s, t, _) in self.rels.items() if s == key or t == key]:
            del self.rels[rk]

    def execute(self, q: str, p: dict) -> _Result:
        self.queries += 1
        q = " ".join(q.split())
        if DDL.match(q):
            return _Result()
        if q.startswith("CALL db.indexes()"):
            return _Result()
        if m := NODE_UPSERT.match(q):
            self.writes += 1
            key = (m[1], p["key_0"])
            self.nodes.setdefault(key, {m[2]: p["key_0"]}).update(
                {k: v for k, v in (p.get("props") or {}).items() if v is not None})
            for k, v in (p.get("props") or {}).items():
                if v is None:
                    self.nodes[key].pop(k, None)
            return _Result()
        if m := NODE_DELETE.match(q):
            self.writes += 1
            key = (m[1], p["key_0"])
            self._detach(key)
            self.nodes.pop(key, None)
            return _Result()
        if m := NODE_DELETE_ALL.match(q):
            for key in [k for k in self.nodes if k[0] == m[1]]:
                self._detach(key)
                del self.nodes[key]
            return _Result()
        if m := REL_UPSERT.match(q):
            self.writes += 1
            src, dst, typ = (m[1], p["from_key_0"]), (m[2], p["to_key_0"]), m[3]
            self.nodes.setdefault(src, {"id": src[1]})
            self.nodes.setdefault(dst, {"id": dst[1]})
            self.rels[(typ, p["rel_key_0"])] = (src, dst, dict(p.get("props") or {}))
            return _Result()
        if m := REL_DELETE.match(q):
            self.writes += 1
            self.rels.pop((m[1], p["key_0"]), None)
            return _Result()
        if m := REL_DELETE_ALL.match(q):
            for k in [k for k in self.rels if k[0] == m[1]]:
                del self.rels[k]
            return _Result()
        raise NotImplementedError(f"fake FalkorDB: unsupported query {q!r}")


class FakeAsyncGraph:
    def __init__(self, store: Store, name: str):
        self.store, self.name = store, name

    async def query(self, q, params=None, **_):
        return self.store.execute(q, params or {})

    async def execute_command(self, *args):  # GRAPH.CONSTRAINT: accepted, not enforced
        return "PENDING"


class FakeFactory(falkordb.ConnectionFactory):
    def __init__(self, store: Store, graph: str = "test_kg"):
        super().__init__("falkor://fake:6379", graph=graph)
        self.store = store

    async def acquire(self):
        return FakeAsyncGraph(self.store, self.graph)


class FakeBackend:
    """Same methods as graphdb.FalkorBackend, over the in-memory store."""

    def __init__(self, store: Store):
        self.store = store
        self.vectors: dict[str, list[float]] = {}

    def ping(self):
        return None

    def exists(self):
        return True

    def snapshot(self):
        from backend.kg.schema import HIDDEN_PROPS
        nodes = {k[1]: {"label": k[0], **{a: b for a, b in v.items() if a not in HIDDEN_PROPS}}
                 for k, v in self.store.nodes.items()}
        edges = {(k[0], s[1], t[1]) for k, (s, t, _) in self.store.rels.items()}
        return nodes, edges

    def write_vectors(self, rows):
        self.vectors = {nid: v for nid, v in rows if ("Section", nid) in self.store.nodes}

    def vector_search(self, vec, k):
        from backend.kg.graphdb import _exact
        return _exact(vec, list(self.vectors.items()), k), "exact scan (test stand-in)"

    def cypher(self, query, params=None):
        raise NotImplementedError("the test stand-in has no Cypher engine")


def install(graph: str = "test_kg") -> Store:
    """Route the knowledge graph (CocoIndex target + read side) to a fresh in-memory store.
    Call before the first CocoIndex run of the process."""
    from backend.kg import graphdb
    from backend.runtime import _G
    store = Store()
    _G.falkor_factory = FakeFactory(store, graph)
    graphdb.use_backend(FakeBackend(store))
    return store
