"""Cypher console (read-only) and sync controls / history of the knowledge graph."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from backend.kg import graphdb, sync
from ui.kg import data

EXAMPLES = {
    "Nodes per label": "MATCH (n) RETURN labels(n)[0] AS label, count(n) AS nodes ORDER BY nodes DESC",
    "Label history of a product": (
        "MATCH (d:Drug)-[:HAS_LABEL_VERSION]->(l:LabelVersion)\nWHERE d.brand = 'ULTRAVIST'\n"
        "RETURN DISTINCT l.version_no AS version, l.date AS date, l.file AS file, l.sections_changed AS sections_changed\n"
        "ORDER BY version"),
    "Sections that changed between versions": (
        "MATCH (new:Section)-[:PREVIOUS_VERSION]->(old:Section)\nWHERE new.status = 'changed'\n"
        "RETURN new.doc AS label_version, new.section_key AS section, new.title AS title, old.doc AS previous\n"
        "ORDER BY label_version, section"),
    "SrLC change → letter → supplement → label": (
        "MATCH (c:SafetyChange)-[:EVIDENCED_BY]->(lt:Letter)-[:APPROVES]->(s:Supplement)\n"
        "OPTIONAL MATCH (l:LabelVersion)-[:FOR_SUPPLEMENT]->(s)\n"
        "RETURN c.supplement_date AS srlc_date, lt.file AS letter, s.application AS application, s.number AS supplement,\n"
        "       l.file AS label_version"),
    "Renamed products": "MATCH (a:Drug)-[:RENAMED_TO]->(b:Drug)\nRETURN a.name AS from_name, b.name AS to_name, b.applications AS applications\nLIMIT 50",
    "Ingredients with the most products (brand ↔ generic)": (
        "MATCH (d:Drug)-[:HAS_INGREDIENT]->(i:Ingredient)\nRETURN i.name AS ingredient, count(d) AS products, "
        "collect(d.name) AS brands\nORDER BY products DESC LIMIT 15"),
    "Ingredients resolved from a sibling product": (
        "MATCH (d:Drug {ingredient_inferred: true})-[:HAS_INGREDIENT]->(i:Ingredient)\n"
        "RETURN d.name AS product, i.name AS ingredient, d.applications AS applications LIMIT 50"),
    "Most recent safety changes": (
        "MATCH (c:SafetyChange)-[:CHANGED]->(d:Drug)-[:HAS_INGREDIENT]->(i:Ingredient)\n"
        "RETURN c.date AS date, collect(DISTINCT d.name) AS products, collect(DISTINCT i.name) AS ingredients\n"
        "ORDER BY date DESC LIMIT 20"),
}


def _cell(v):
    props = getattr(v, "properties", None)
    if isinstance(props, dict):
        return str({k: x for k, x in props.items() if k != "embedding"})
    return v if isinstance(v, (int, float, str, bool)) or v is None else str(v)


def render_cypher() -> None:
    st.markdown("Query the graph in FalkorDB with Cypher. Queries run read-only (`GRAPH.RO_QUERY`).")
    ex = st.selectbox("Example", list(EXAMPLES), key="kg_cy_ex")
    q = st.text_area("Cypher", value=EXAMPLES[ex], height=140, key=f"kg_cy_q_{ex}")
    if st.button("Run", type="primary", key="kg_cy_run"):
        try:
            cols, rows = graphdb.backend().cypher(q)
            df = pd.DataFrame([[_cell(v) for v in r] for r in rows], columns=cols or None)
            st.caption(f"{len(df)} row(s)")
            st.dataframe(df, hide_index=True, width="stretch")
        except Exception as e:  # noqa: BLE001
            st.error(f"{type(e).__name__}: {e}")


def render_sync() -> None:
    c1, c2 = st.columns([1, 2])
    if c1.button("Sync now", type="primary", icon=":material/sync:", key="kg_sync_now",
                 help="Resolve what the vector stores hold and bring FalkorDB in line (only changes are written)"):
        bar = st.progress(0.0, text="Starting...")
        try:
            res = sync.run_sync(trigger="manual", progress_cb=lambda _s, f, t: bar.progress(f, text=t))
            st.success("Graph synced: " + sync.summary(res))
            data.refresh()
        except Exception as e:  # noqa: BLE001
            st.error(f"{type(e).__name__}: {e}")
    on = c2.toggle("Self-updating: sync the graph after every ingest", value=sync.auto_sync_enabled(),
                   key="kg_auto", help="Runs after SrLC, label and letter ingests (not uploads)")
    if on != sync.auto_sync_enabled():
        sync.set_auto_sync(on)

    st.subheader("Sync history")
    runs = data.kg_runs()
    if runs:
        st.dataframe(pd.DataFrame([{
            "Time": pd.to_datetime(r["time"]), "Trigger": r.get("trigger", ""),
            "Nodes": r["change_counts"]["nodes_total"], "Relationships": r["change_counts"]["edges_total"],
            "+ nodes": r["change_counts"]["nodes_added"], "~ nodes": r["change_counts"]["nodes_edited"],
            "− nodes": r["change_counts"]["nodes_removed"], "+ rels": r["change_counts"]["edges_added"],
            "− rels": r["change_counts"]["edges_removed"], "CocoIndex skipped": r["unchanged"],
            "Seconds": r["seconds"]} for r in runs[::-1]]), hide_index=True, width="stretch",
            column_config={"Time": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm:ss")})
        st.caption("*CocoIndex skipped*: entities whose node and relationships were unchanged, so nothing was written.")
    else:
        st.info("No syncs yet.")

    with st.expander("Reset the graph"):
        st.write("Deletes every node and relationship CocoIndex wrote to this graph, and the sync history. The vector "
                 "stores are not touched: *Sync now* rebuilds the graph from them.")
        sure = st.checkbox("I understand this empties the graph", key="kg_reset_ok")
        if st.button("Reset graph", disabled=not sure, key="kg_reset_btn"):
            with st.spinner("Resetting..."):
                sync.reset()
            data.refresh()
            st.rerun()
