"""Live graph: explore what is in FalkorDB now (a neighbourhood around any entity, or the schema)."""

from __future__ import annotations

from collections import Counter

import pandas as pd
import streamlit as st

from backend.kg.schema import NODE_LABELS, REL_TYPES, caption
from ui.components import graphview
from ui.kg import data


def _schema(nodes: dict, edges: set) -> None:
    n_by = Counter(n["label"] for n in nodes.values())
    e_by = Counter(t for t, _, _ in edges)
    vn = [{"label": lab, "id": lab, "_caption": f"{lab} ({n_by.get(lab, 0)})", "nodes": n_by.get(lab, 0),
           "meaning": NODE_LABELS[lab][1]} for lab in NODE_LABELS]
    ve = [(f"{t} ({e_by.get(t, 0)})", a, b, None) for t, (a, b) in REL_TYPES.items()]
    graphview.render(vn, ve, height=560)
    st.caption("Each node is a node label, each arrow a relationship type, with how many the graph holds now. "
               "Every relationship type joins one pair of labels (a FalkorDB relationship table in CocoIndex).")


def render(nodes: dict, edges: set) -> None:
    if not nodes:
        return
    mode = st.segmented_control("View", ["Neighbourhood", "Schema overview"], default="Neighbourhood",
                                key="kg_live_mode", label_visibility="collapsed") or "Neighbourhood"
    if mode == "Schema overview":
        _schema(nodes, edges)
        return

    adj = data.adjacency(edges)
    labels = [lab for lab in NODE_LABELS if any(n["label"] == lab for n in nodes.values())]
    c1, c2 = st.columns([1, 3])
    lab = c1.selectbox("Start from", labels, index=labels.index("Drug") if "Drug" in labels else 0, key="kg_live_label")
    cands = sorted((n for n in nodes.values() if n["label"] == lab),
                   key=lambda n: (-sum(1 for t, o in adj.get(n["id"], []) if t == "HAS_LABEL_VERSION"),
                                  -len(adj.get(n["id"], [])), caption(n)))
    ids = [n["id"] for n in cands]
    focus = c2.selectbox(f"{lab} (most connected first, type to search)", ids, key=f"kg_live_focus_{lab}",
                         format_func=lambda i: f"{caption(nodes[i])}  ·  {len(adj.get(i, []))} links")
    c3, c4, c5 = st.columns([1, 2, 1])
    depth = c3.slider("Hops", 1, 3, 2, key="kg_live_depth")
    hide = set(c4.multiselect("Hide", labels, default=[x for x in ["Section"] if x in labels and lab != "Section"],
                              key="kg_live_hide", help="Hidden labels are not walked through either"))
    max_nodes = c5.slider("Max nodes", 30, 400, 150, step=10, key="kg_live_max")
    keep = data.neighbourhood(nodes, edges, [focus], depth, hide - {lab}, max_nodes)
    vn, ve = data.view(nodes, edges, keep)
    graphview.render(vn, ve, height=640, focus=[focus])
    by = Counter(n["label"] for n in vn)
    st.caption(f"{len(vn)} nodes and {len(ve)} relationships within {depth} hop(s) of **{caption(nodes[focus])}**: "
               + ", ".join(f"{v} {k}" for k, v in by.most_common())
               + (" (capped: raise *Max nodes* or hide a label)" if len(keep) >= max_nodes else ""))
    with st.expander("Entities in this view"):
        st.dataframe(pd.DataFrame([{"Label": n["label"], "Name": n["_caption"], "id": n["id"],
                                    "Links": len(adj.get(n["id"], []))} for n in vn]).sort_values(["Label", "Name"]),
                     hide_index=True, width="stretch")
    if st.button("Re-read from FalkorDB", key="kg_live_refresh", help="The view is cached until the next sync"):
        data.refresh()
        st.rerun()
