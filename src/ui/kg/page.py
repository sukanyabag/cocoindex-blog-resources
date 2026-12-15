"""Knowledge graph section: blueprint stage 4 (Graph & serve) on FalkorDB, kept in step by CocoIndex."""

from __future__ import annotations

import html

import streamlit as st

from backend.config import CSV_COLLECTION, LABELS_COLLECTION, LETTERS_COLLECTION, falkordb_graph, falkordb_url
from backend.kg import graphdb, sync
from backend.store import count_by
from ui.kg import admin, data, live, retrieval, selfupdate

STAGES = [("01", "Sources", "#00558c"), ("02", "Extract", "#1ab0e8"), ("03", "Resolve", "#3c9a48"),
          ("04", "Graph &amp; serve", "#f37021")]


def _setup_help(err: str) -> None:
    st.error(f"FalkorDB is not reachable at `{falkordb_url()}`.  \n{err}")
    st.markdown(
        "The knowledge graph lives in a FalkorDB server (it runs on Linux only, so on Windows it needs one of these):\n\n"
        "**Option A: FalkorDB Cloud, free tier (no install, no admin rights).** Sign up at "
        "[app.falkordb.cloud](https://app.falkordb.cloud), create a free instance, copy its host, port, user and "
        "password, and put this line in the project's `.env` file:\n"
        "```\nFALKORDB_URL=falkor://<user>:<password>@<host>:<port>\n```\n"
        "(use `falkors://` if the instance asks for TLS). Then restart `streamlit run`. "
        "The graph holds the public FDA data you ingested.\n\n"
        "**Option B: Docker Desktop or WSL** (needs admin rights to install), then:\n"
        "```\ndocker run -p 6379:6379 -p 3000:3000 -it --rm falkordb/falkordb:latest\n```\n"
        f"`FALKORDB_GRAPH` in `.env` picks the graph name (now `{falkordb_graph()}`). Ingesting keeps working "
        "meanwhile: the graph catches up on the first sync.")
    if st.button("Retry connection", icon=":material/refresh:", key="kg_retry"):
        st.rerun()


def _blueprint(nodes: dict, edges: set) -> None:
    """The slide's four stages, with what each one holds right now."""
    csv = count_by(CSV_COLLECTION, "source_file")
    lab = count_by(LABELS_COLLECTION, "source_file")
    let = count_by(LETTERS_COLLECTION, "source_file")
    by = {}
    for n in nodes.values():
        by[n["label"]] = by.get(n["label"], 0) + 1
    runs = data.kg_runs()
    last = runs[-1] if runs else None
    resolved = (f"{by.get('Drug', 0)} drugs ↔ {by.get('Ingredient', 0)} ingredients<br>"
                f"{by.get('Application', 0)} applications, {by.get('Supplement', 0)} supplements<br>"
                f"{sum(1 for e in edges if e[0] == 'EVIDENCED_BY')} SrLC ↔ letter links")
    body = [
        f"{len(csv)} SrLC month files<br>{len(lab)} label PDF versions<br>{len(let)} approval letters",
        f"{sum(csv.values())} change rows<br>{sum(lab.values())} label chunks<br>{sum(let.values())} letter chunks"
        "<br><span style='color:#90a4ae'>Qdrant, typed payloads</span>",
        resolved,
        f"<b>{len(nodes)}</b> nodes · <b>{len(edges)}</b> relationships<br>"
        f"{by.get('LabelVersion', 0)} label versions, {by.get('Section', 0)} section vectors<br>"
        + (f"<span style='color:#90a4ae'>last sync {html.escape(last['time'][5:16].replace('T', ' '))} "
           f"({html.escape(last.get('trigger', ''))})</span>" if last else "<span style='color:#c62828'>never synced</span>"),
    ]
    cards = "".join(
        f"<div style='flex:1;border:1px solid #e0e0e0;border-top:6px solid {c};border-radius:4px;padding:8px 12px;"
        f"{'box-shadow:0 0 0 2px ' + c + '55;' if n == '04' else ''}'>"
        f"<span style='background:{c};color:#fff;border-radius:10px;padding:1px 9px;font-weight:600'>{n}</span> "
        f"<b style='color:#0d3c61'>{t}</b><div style='font-size:13px;color:#37474f;margin-top:6px'>{b}</div></div>"
        for (n, t, c), b in zip(STAGES, body))
    st.markdown(f"<div style='display:flex;gap:10px;margin-bottom:6px'>{cards}</div>", unsafe_allow_html=True)


def render() -> None:
    db = graphdb.backend()
    err = db.ping()
    c1, c2 = st.columns([4, 1])
    c1.caption(f"FalkorDB `{falkordb_url()}` · graph `{falkordb_graph()}` · "
               f"auto-sync after ingest: **{'on' if sync.auto_sync_enabled() else 'off'}**")
    if not err:
        c2.link_button("FalkorDB Browser", graphdb.browser_url(), help="Bundled with the falkordb/falkordb image")
    if err:
        _setup_help(err)
        return
    nodes, edges = data.snapshot()
    _blueprint(nodes, edges)
    if not nodes:
        st.info("The graph is empty. Ingest some data (Ingest section), or press *Sync now* below: the graph is built "
                "from whatever the vector stores hold.")
    names = ["Live graph", "Self-updating demo", "Graph retrieval", "Cypher", "Sync & history"]
    t = dict(zip(names, st.tabs(names)))
    with t["Live graph"]:
        live.render(nodes, edges)
    with t["Self-updating demo"]:
        selfupdate.render(nodes, edges)
    with t["Graph retrieval"]:
        retrieval.render(nodes, edges)
    with t["Cypher"]:
        admin.render_cypher()
    with t["Sync & history"]:
        admin.render_sync()
