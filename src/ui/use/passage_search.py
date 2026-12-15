"""Passage search over ingested labels and/or approval letters."""

from __future__ import annotations

import streamlit as st
from qdrant_client.http import models as qm

from backend.config import LABELS_COLLECTION, LETTERS_COLLECTION, UPLOADS_COLLECTION, labels_dir, letters_dir, uploads_dir
from backend.runtime import embed_query, get_client
from ui.use.library import render_preview

SOURCES = {"labels": (LABELS_COLLECTION, labels_dir), "letters": (LETTERS_COLLECTION, letters_dir),
           "uploads": (UPLOADS_COLLECTION, uploads_dir)}
NAMES = {"labels": "Label", "letters": "Approval letter", "uploads": "Uploaded PDF"}


def render(which: str):
    """`which`: "labels", "letters" or "both"."""
    kinds = ["labels", "letters"] if which == "both" else [which]
    client = get_client()
    kinds = [k for k in kinds if client.collection_exists(SOURCES[k][0]) and client.count(SOURCES[k][0]).count]
    if not kinds:
        st.info("Nothing ingested yet. Use the Ingest section first.")
        return
    c1, c2 = st.columns([4, 1])
    q = c1.text_input("Search the text of the documents", key=f"ps_q_{which}",
                      placeholder="e.g. thyroid dysfunction in pediatric patients")
    top_n = c2.slider("Top N", 3, 30, 8, key=f"ps_n_{which}")
    if not q.strip():
        st.info("Type a question or phrase; results are ranked by meaning, not exact words.")
        return
    vec = embed_query(q)
    hits = []
    for k in kinds:
        coll, _ = SOURCES[k]
        for p in client.query_points(coll, query=vec, limit=top_n, with_payload=True).points:
            hits.append((p.score, k, p.payload))
    hits.sort(key=lambda h: -h[0])
    hits = hits[:top_n]
    for i, (score, k, pl) in enumerate(hits):
        title = f"{score:.2f} · {pl['source_file']} · p.{pl['page']} · {pl.get('section_title') or ''}"
        with st.expander(title, expanded=i == 0):
            refs = " · ".join(f"{a}/{s}" for a, s in zip(pl.get("applications", []), pl.get("supplements", [])))
            st.caption(f"{NAMES[k]}" + (f" · {refs}" if refs else ""))
            st.write(pl["text"])
            if st.toggle("Show page", key=f"ps_show_{which}_{i}_{pl['chunk_key']}"):
                render_preview(SOURCES[k][1]() / pl["source_file"], pl["page"], pl["text"], key=f"ps_{which}_{i}")
