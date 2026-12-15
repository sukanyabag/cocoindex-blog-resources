"""Knowledge-graph data for the views: a cached FalkorDB snapshot, neighbourhoods, run diffs."""

from __future__ import annotations

from collections import defaultdict

import streamlit as st

from backend import runlog
from backend.config import falkordb_graph, falkordb_url
from backend.kg import graphdb
from backend.kg.schema import caption

# when a diff is too big to draw, show the most telling entity types first
_DIFF_PRIORITY = ["LabelVersion", "Letter", "SafetyChange", "Supplement", "Drug", "Application", "Ingredient", "Section"]


def kg_runs() -> list[dict]:
    return runlog.load_runs("kg")


def _version() -> tuple:
    runs = kg_runs()
    return (falkordb_url(), falkordb_graph(), runs[-1]["time"] if runs else "", len(runs),
            st.session_state.get("kg_nonce", 0))


@st.cache_data(show_spinner="Reading the graph from FalkorDB...", max_entries=4)
def _snapshot(version: tuple):
    return graphdb.backend().snapshot()


def snapshot() -> tuple[dict[str, dict], set[tuple[str, str, str]]]:
    """Whole graph (no vectors), re-read after every sync or when the user refreshes."""
    return _snapshot(_version())


def refresh() -> None:
    st.session_state["kg_nonce"] = st.session_state.get("kg_nonce", 0) + 1


def adjacency(edges) -> dict[str, list[tuple[str, str]]]:
    adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for t, s, d in edges:
        adj[s].append((t, d))
        adj[d].append((t, s))
    return adj


def neighbourhood(nodes: dict, edges, seeds: list[str], depth: int, hide: set[str], max_nodes: int) -> set[str]:
    """Breadth-first from the seeds; hidden labels are neither shown nor walked through."""
    adj = adjacency(edges)
    keep, frontier = set(seeds), list(seeds)
    for _ in range(depth):
        nxt = []
        for nid in frontier:
            for _, other in sorted(adj.get(nid, [])):
                if other in keep or other not in nodes or nodes[other]["label"] in hide:
                    continue
                if len(keep) >= max_nodes:
                    return keep
                keep.add(other)
                nxt.append(other)
        frontier = nxt
    return keep


def view(nodes: dict, edges, ids: set[str]) -> tuple[list[dict], list[tuple]]:
    vn = [{**nodes[i], "_caption": caption(nodes[i])} for i in sorted(ids) if i in nodes]
    ve = [(t, s, d, None) for t, s, d in sorted(edges) if s in ids and d in ids]
    return vn, ve


def run_diff_view(run: dict, nodes: dict, edges, max_changed: int = 160, context: int = 60):
    """(vis nodes, vis edges, note) for one sync: its changes plus a little unchanged context."""
    changes = runlog.load_changes_raw(run["run_id"]) or []
    node_ch = [c for c in changes if c["kind"] == "node"]
    edge_ch = [c for c in changes if c["kind"] == "edge"]
    node_ch.sort(key=lambda c: (_DIFF_PRIORITY.index(c["label"]) if c["label"] in _DIFF_PRIORITY else 99, c["id"]))
    note = ""
    if len(node_ch) > max_changed:
        note = f"Showing {max_changed} of {len(node_ch)} changed nodes (labels, letters and SrLC changes first)."
        node_ch = node_ch[:max_changed]
    shown: dict[str, dict] = {}
    for c in node_ch:
        props = nodes.get(c["id"], c.get("props") or {"label": c["label"], "id": c["id"]})
        if c["change_type"] == "removed":
            props = c.get("props") or {"label": c["label"], "id": c["id"]}
        shown[c["id"]] = {**props, "label": c["label"], "change": c["change_type"]}
    removed_ids = {c["id"] for c in node_ch if c["change_type"] == "removed"}
    # endpoints of changed relationships, and some unchanged neighbours for context (dimmed)
    for c in edge_ch:
        for nid in (c["src"], c["dst"]):
            if nid not in shown and nid in nodes and (c["src"] in shown or c["dst"] in shown):
                shown[nid] = {**nodes[nid], "_dim": True}
    adj = adjacency(edges)
    added_ctx = 0
    for nid in list(shown):
        for _, other in sorted(adj.get(nid, [])):
            if added_ctx >= context:
                break
            if other not in shown and other in nodes and nodes[other]["label"] != "Section":
                shown[other] = {**nodes[other], "_dim": True}
                added_ctx += 1
    for n in shown.values():
        n["_caption"] = caption(n)
    changed_edges = {(c["type"], c["src"], c["dst"]): c["change_type"] for c in edge_ch}
    ve = [(t, s, d, changed_edges.get((t, s, d))) for t, s, d in sorted(edges) if s in shown and d in shown]
    present = {(t, s, d) for t, s, d, _ in ve}
    ve += [(t, s, d, ch) for (t, s, d), ch in changed_edges.items()
           if (t, s, d) not in present and s in shown and d in shown]
    # a removed node's own relationships are removed with it
    ve = [(t, s, d, "removed" if (s in removed_ids or d in removed_ids) else ch) for t, s, d, ch in ve]
    return list(shown.values()), ve, note
