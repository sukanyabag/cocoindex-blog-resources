"""SrLC semantic search (CSV rows)."""

import pandas as pd
import streamlit as st
from qdrant_client.http import models as qm

from backend.config import CSV_COLLECTION
from backend.runtime import embed_query, get_client
from ui.components.run_story import MISSING


from ui.use.srlc_explorer import _sidebar_free_filters

def render(df: pd.DataFrame):
    q = st.text_input("Search (drug name or ingredient, free text)", key="sq")
    years, types, c3 = _sidebar_free_filters(df, "se")
    top_n = c3.slider("Top N", 5, 50, 10, key="sn")
    if not q.strip():
        st.info("Type a query, e.g. 'contrast agent iodine' or 'insulin'.")
        return
    vec = embed_query(q)
    must = []
    if years:
        must.append(qm.FieldCondition(key="year", match=qm.MatchAny(any=[int(y) for y in years])))
    if types:
        must.append(qm.FieldCondition(key="application_type", match=qm.MatchAny(any=types)))
    res = get_client().query_points(CSV_COLLECTION, query=vec, limit=top_n,
                                        query_filter=qm.Filter(must=must) if must else None,
                                        with_payload=True).points
    out = pd.DataFrame([{"score": round(p.score, 3), **{k: p.payload[k] for k in
                         ("drug_name", "active_ingredient", "application_number", "application_type",
                          "supplement_date", "link")}} for p in res])
    st.dataframe(out, hide_index=True, width="stretch",
                 column_config={"link": st.column_config.LinkColumn("FDA page", display_text="open")})
