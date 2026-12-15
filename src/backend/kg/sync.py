"""Stage 4 of the blueprint, Graph & serve: a CocoIndex app that keeps a FalkorDB graph in step.

Flow of one sync:
  Qdrant collections (stage 2 output: typed SrLC rows, label and letter chunks + their vectors)
  -> resolve.build_graph (stage 3: entity resolution)
  -> CocoIndex app `srlc_kg`: one memoized component per entity declares its node and its outgoing
     relationships into FalkorDB node / relationship targets (plus a vector index on Section)
  -> CocoIndex diffs the declared state against the last run: only new or changed entities are
     written, entities that disappeared are deleted (with their relationships)
  -> serve step: section vectors are stored as vecf32 for the vector index
  -> before/after snapshots of FalkorDB give the node/edge-level change log of the run

`register_auto_sync` makes it self-updating: every ingest run of a source pipeline is followed by a
graph sync (if enabled and FalkorDB is reachable).
"""

from __future__ import annotations

import asyncio
import json
import queue
import time
from dataclasses import dataclass, field
from typing import Callable

import cocoindex as coco
from cocoindex.connectors import falkordb

from .. import engine, runlog
from ..config import CSV_COLLECTION, EMBED_DIM, LABELS_COLLECTION, LETTERS_COLLECTION, falkordb_graph, \
    falkordb_url, state_dir
from ..runtime import _G, FALKOR_DB, default_env_loop, get_client
from ..store import scroll
from . import graphdb
from .resolve import Graph, build_graph
from .schema import NODE_LABELS, REL_TYPES, VECTOR_FIELD, VECTOR_LABEL, caption

PIPELINE = "kg"
APP_NAME = "srlc_kg"  # changing it orphans the tracking state of the existing graph
COMPONENT = "kg_entity"
SOURCE_PIPELINES = {"srlc_csv": "SrLC changes", "srlc_labels": "Drug labels", "srlc_letters": "Approval letters"}


@dataclass
class SyncResult:
    added: int
    updated: int
    unchanged: int
    deleted: int
    failed: int
    seconds: float
    counts: dict = field(default_factory=dict)
    run_id: str = ""
    vector_search: str = ""
    errors: list = field(default_factory=list)


# ---- inputs ---------------------------------------------------------------------------------

def _with_vectors(collection: str) -> list[tuple[dict, list[float]]]:
    client = get_client()
    if not client.collection_exists(collection):
        return []
    out, offset = [], None
    while True:
        recs, offset = client.scroll(collection, limit=500, offset=offset, with_payload=True, with_vectors=True)
        for r in recs:
            v = r.vector
            if isinstance(v, dict):  # named vectors: take the only one
                v = next(iter(v.values()))
            out.append((r.payload, list(v)))
        if offset is None:
            return out


def load_graph() -> tuple[Graph, dict]:
    """The graph the stores imply right now, plus input sizes."""
    rows = list(scroll(CSV_COLLECTION))
    labels = _with_vectors(LABELS_COLLECTION)
    letters = _with_vectors(LETTERS_COLLECTION)
    inputs = {"srlc_rows": len(rows), "label_chunks": len(labels), "letter_chunks": len(letters)}
    return build_graph(rows, labels, letters), inputs


# ---- the CocoIndex app ----------------------------------------------------------------------

@coco.fn(memo=True)
async def kg_entity(item: dict, targets: dict) -> None:
    """One entity: its node and its outgoing relationships. Memoized: an entity whose properties
    and relationships are unchanged since the last run is skipped (nothing is written)."""
    n = item["node"]
    targets["nodes"][n["label"]].declare_record(row={k: v for k, v in n.items() if k != "label"})
    for rel, dst in item["edges"]:
        targets["rels"][rel].declare_relationship(from_id=n["id"], to_id=dst)


async def _app_main() -> None:
    nodes = {lab: await falkordb.mount_node_target(FALKOR_DB, lab, primary_key="id") for lab in NODE_LABELS}
    nodes[VECTOR_LABEL].declare_vector_index(field=VECTOR_FIELD, metric="cosine", dimension=EMBED_DIM)
    rels = {t: await falkordb.mount_relationship_target(FALKOR_DB, t, nodes[a], nodes[b])
            for t, (a, b) in REL_TYPES.items()}
    g: Graph = _G.kg_pending
    out = g.out_edges()
    items = {nid: {"node": n, "edges": out.get(nid, [])} for nid, n in sorted(g.nodes.items())}
    await coco.mount_each(kg_entity, items.items(), {"nodes": nodes, "rels": rels})


def get_app() -> coco.App:
    if PIPELINE not in _G.apps:
        _app_main.__name__ = _app_main.__qualname__ = "app_main"
        _G.apps[PIPELINE] = coco.App(APP_NAME, coco.fn(_app_main))
    return _G.apps[PIPELINE]


# ---- diff -----------------------------------------------------------------------------------

def diff_graphs(before: tuple[dict, set], after: tuple[dict, set]) -> list[dict]:
    """Node- and relationship-level change records between two snapshots."""
    (bn, be), (an, ae) = before, after
    out = []
    for nid, n in an.items():
        if nid not in bn:
            out.append({"kind": "node", "change_type": "added", "id": nid, "label": n["label"],
                        "caption": caption(n), "props": n, "diff": {}})
        elif bn[nid] != n:
            d = {k: [bn[nid].get(k), n.get(k)] for k in dict.fromkeys([*bn[nid], *n]) if bn[nid].get(k) != n.get(k)}
            out.append({"kind": "node", "change_type": "edited", "id": nid, "label": n["label"],
                        "caption": caption(n), "props": n, "diff": d})
    for nid, n in bn.items():
        if nid not in an:
            out.append({"kind": "node", "change_type": "removed", "id": nid, "label": n["label"],
                        "caption": caption(n), "props": n, "diff": {}})
    for t, s, d in sorted(ae - be):
        out.append({"kind": "edge", "change_type": "added", "type": t, "src": s, "dst": d})
    for t, s, d in sorted(be - ae):
        out.append({"kind": "edge", "change_type": "removed", "type": t, "src": s, "dst": d})
    return out


def count_changes(changes: list[dict], after: tuple[dict, set]) -> dict:
    c = {f"{k}s_{t}": 0 for k in ("node", "edge") for t in ("added", "edited", "removed")}
    by_label: dict[str, dict] = {}
    for ch in changes:
        c[f"{ch['kind']}s_{ch['change_type']}"] += 1
        if ch["kind"] == "node":
            by_label.setdefault(ch["label"], {"added": 0, "edited": 0, "removed": 0})[ch["change_type"]] += 1
    c.pop("edges_edited")
    c.update(nodes_total=len(after[0]), edges_total=len(after[1]), by_label=by_label)
    return c


# ---- run ------------------------------------------------------------------------------------

async def _run(q: "queue.Queue") -> object:
    last = None
    async for snap in get_app().update().watch():
        last = snap.stats
        q.put((snap.stats, snap.status))
    return last


def _component(stats):
    c = stats.by_component.get(COMPONENT) if stats is not None else None
    return c if c is not None else (stats.total if stats is not None else None)


def run_sync(trigger: str = "manual",
             progress_cb: Callable[[str, float, str], None] | None = None) -> SyncResult:
    """Resolve the stores into a graph and sync it to FalkorDB. progress_cb(stage, fraction, text)."""
    db = graphdb.backend()
    err = db.ping()
    if err:
        raise ConnectionError(f"FalkorDB is not reachable at {falkordb_url()} ({err})")
    cb = progress_cb or (lambda *_: None)
    t0 = time.time()
    cb("resolve", 0.05, "Reading the vector stores and resolving entities...")
    g, inputs = load_graph()
    cb("snapshot", 0.15, f"Resolved {len(g.nodes)} entities, {len(g.edges)} relationships. Snapshotting FalkorDB...")
    before = db.snapshot()

    _G.kg_pending = g
    q: queue.Queue = queue.Queue()
    fut = asyncio.run_coroutine_threadsafe(_run(q), default_env_loop())
    total = max(len(g.nodes), 1)
    while True:
        try:
            stats, status = q.get(timeout=0.2)
            c = _component(stats)
            if c is not None:
                done = c.num_adds + c.num_reprocesses + c.num_unchanged + c.num_errors
                cb("sync", 0.15 + 0.7 * min(done / total, 1.0),
                   f"CocoIndex: {done}/{total} entities · added {c.num_adds} · updated {c.num_reprocesses} · "
                   f"unchanged {c.num_unchanged} · deleted {c.num_deletes} ({status})")
        except queue.Empty:
            if fut.done():
                break
    stats = fut.result()
    c = _component(stats)

    cb("serve", 0.88, "Serve: storing section vectors for the vector index...")
    vecs = [(nid, n[VECTOR_FIELD]) for nid, n in g.nodes.items() if n["label"] == VECTOR_LABEL and VECTOR_FIELD in n]
    db.write_vectors(vecs)
    cb("diff", 0.95, "Diffing the graph before and after...")
    after = db.snapshot()
    changes = diff_graphs(before, after)
    counts = count_changes(changes, after)
    counts["inputs"] = inputs

    res = SyncResult(added=c.num_adds if c else 0, updated=c.num_reprocesses if c else 0,
                     unchanged=c.num_unchanged if c else 0, deleted=c.num_deletes if c else 0,
                     failed=c.num_errors if c else 0, seconds=time.time() - t0, counts=counts)
    res.run_id = runlog.new_run_id()
    runlog.write_changes(res.run_id, changes)
    runlog.append_run(PIPELINE, res, [], res.run_id, counts, extra={"trigger": trigger,
                                                                     "graph": falkordb_graph(), "vectors": len(vecs)})
    cb("done", 1.0, "Done")
    return res


def reset() -> None:
    """Delete the graph's nodes and relationships (CocoIndex drops the tables it owns) and its history."""
    asyncio.run_coroutine_threadsafe(get_app().drop(), default_env_loop()).result()
    runlog.clear_runs([PIPELINE])


# ---- self-updating: sync after every ingest -------------------------------------------------

def _settings_path():
    return state_dir() / "kg.json"


def auto_sync_enabled() -> bool:
    p = _settings_path()
    return json.loads(p.read_text())["auto_sync"] if p.exists() else True


def set_auto_sync(on: bool) -> None:
    _settings_path().parent.mkdir(parents=True, exist_ok=True)
    _settings_path().write_text(json.dumps({"auto_sync": bool(on)}))


def summary_counts(c: dict) -> str:
    return (f"+{c['nodes_added']} / ~{c['nodes_edited']} / −{c['nodes_removed']} nodes, "
            f"+{c['edges_added']} / −{c['edges_removed']} relationships")


def summary(res: SyncResult) -> str:
    return summary_counts(res.counts) + f" (CocoIndex skipped {res.unchanged} unchanged entities, {res.seconds:.1f}s)"


def _after_ingest(p, res) -> str | None:
    if p.name not in SOURCE_PIPELINES or not auto_sync_enabled():
        return None
    if graphdb.backend().ping():
        return (f"Knowledge graph not updated: FalkorDB is not reachable at {falkordb_url()}. "
                "Start it, then use Knowledge graph → Sync.")
    try:
        r = run_sync(trigger=f"auto: after {SOURCE_PIPELINES[p.name]} ingest")
        return "Knowledge graph updated: " + summary(r)
    except Exception as e:  # noqa: BLE001  (the ingest itself succeeded)
        return f"Knowledge graph sync failed: {type(e).__name__}: {e}"


engine.register_post_run_hook("kg_auto_sync", _after_ingest)
