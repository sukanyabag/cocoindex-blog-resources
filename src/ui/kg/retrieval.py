"""Graph retrieval: vector search over section embeddings in FalkorDB, then walk the graph for context
(which label version, which products, which supplement, letter and SrLC change are behind a passage)."""

from __future__ import annotations

from collections import defaultdict

import pandas as pd
import streamlit as st

from backend.kg import graphdb
from backend.kg.schema import caption
from backend.runtime import embed_query
from ui.components import graphview

EXAMPLES = ["hypersensitivity and anaphylactoid reactions", "thyroid dysfunction in pediatric patients",
            "contrast induced acute kidney injury", "severe cutaneous adverse reactions",
            "safety labeling change required by FDA"]
STATUS = {"changed": ":orange-badge[changed vs previous version]", "new": ":green-badge[new in this version]",
          "unchanged": ":gray-badge[unchanged vs previous version]", "first version": ":gray-badge[first version]",
          "letter": ":blue-badge[approval letter]"}

CYPHER = """CALL db.idx.vector.queryNodes('Section', 'embedding', $k, vecf32($q)) YIELD node AS s, score
OPTIONAL MATCH (lv:LabelVersion)-[:HAS_SECTION]->(s)
OPTIONAL MATCH (d:Drug)-[:HAS_LABEL_VERSION]->(lv)
OPTIONAL MATCH (lv)-[:FOR_SUPPLEMENT]->(:Supplement)<-[:APPROVES]-(lt:Letter)
OPTIONAL MATCH (c:SafetyChange)-[:EVIDENCED_BY]->(lt)
RETURN s.title AS section, s.status AS status, 1 - score AS similarity, lv.file AS label_version,
       collect(DISTINCT d.name) AS products, collect(DISTINCT lt.file) AS letters,
       collect(DISTINCT c.supplement_date) AS srlc_changes
ORDER BY similarity DESC"""


def _index(edges):
    out, inn = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(list))
    for t, s, d in edges:
        out[s][t].append(d)
        inn[d][t].append(s)
    return out, inn


def context(sid: str, nodes: dict, out, inn) -> dict[str, list[str]]:
    """Graph context of one section: owner document, products, supplements, letters, SrLC changes."""
    lvs, lets = list(inn[sid]["HAS_SECTION"]), list(inn[sid]["HAS_TEXT"])
    supps = sorted({sp for lv in lvs for sp in out[lv]["FOR_SUPPLEMENT"]} | {sp for lt in lets for sp in out[lt]["APPROVES"]})
    lets = sorted(set(lets) | {lt for sp in supps for lt in inn[sp]["APPROVES"]})
    lvs = sorted(set(lvs) | {lv for sp in supps for lv in inn[sp]["FOR_SUPPLEMENT"]})
    drugs = sorted({d for lv in lvs for d in inn[lv]["HAS_LABEL_VERSION"]})
    chg = sorted({c for lt in lets for c in inn[lt]["EVIDENCED_BY"]})
    prev = list(out[sid]["PREVIOUS_VERSION"])
    return {"LabelVersion": lvs, "Drug": drugs, "Supplement": supps, "Letter": lets, "SafetyChange": chg,
            "Previous section": prev}


def render(nodes: dict, edges: set) -> None:
    if not any(n["label"] == "Section" for n in nodes.values()):
        st.info("No section vectors in the graph yet: ingest drug labels or approval letters first.")
        return
    c1, c2 = st.columns([3, 1])
    q = c1.text_input("Ask about the labels", value=EXAMPLES[0], key="kg_rag_q",
                      help="Examples: " + " · ".join(EXAMPLES))
    k = c2.slider("Passages", 3, 20, 6, key="kg_rag_k")
    only_changed = st.checkbox("Only sections that changed or are new in their label version", key="kg_rag_changed")
    if not q.strip():
        return
    with st.spinner("Embedding the question and searching FalkorDB..."):
        hits, how = graphdb.backend().vector_search(embed_query(q), k * (4 if only_changed else 1))
    hits = [(s, sc) for s, sc in hits if s in nodes]
    if only_changed:
        hits = [(s, sc) for s, sc in hits if nodes[s].get("status") in ("changed", "new")]
    hits = hits[:k]
    st.caption(f"Searched with: {how}. Then each hit is expanded through the graph (2-3 hops).")
    out, inn = _index(edges)
    show: set[str] = set()
    rows = []
    for sid, score in hits:
        n = nodes[sid]
        ctx = context(sid, nodes, out, inn)
        show |= {sid, *[x for k2, v in ctx.items() if k2 != "Previous section" for x in v]}
        with st.container(border=True):
            st.markdown(f"**{caption(n)}** · similarity {score:.3f} · {n.get('product') or n.get('doc', '')}  "
                        f"{STATUS.get(n.get('status', ''), '')}")
            st.write((n.get("text") or "")[:420] + "…")
            parts = []
            for lab in ("LabelVersion", "Drug", "Supplement", "Letter", "SafetyChange"):
                if ctx[lab]:
                    names = [caption(nodes[x]) for x in ctx[lab][:4] if x in nodes]
                    parts.append(f"**{lab}**: " + ", ".join(names) + (f" (+{len(ctx[lab]) - 4})" if len(ctx[lab]) > 4 else ""))
            st.markdown("  \n".join(parts) or "_no graph context_")
        rows.append({"section": sid, "similarity": round(score, 3)})
    if not hits:
        st.info("No matching sections.")
        return
    st.markdown("**The passages in their graph context**")
    vn = [{**nodes[i], "_caption": caption(nodes[i])} for i in sorted(show) if i in nodes]
    ve = [(t, s, d, None) for t, s, d in sorted(edges) if s in show and d in show]
    graphview.render(vn, ve, height=560, focus=[s for s, _ in hits])
    with st.expander("The same retrieval as one Cypher query in FalkorDB"):
        st.code(CYPHER, language="cypher")
        if st.button("Run it in FalkorDB", key="kg_rag_cypher"):
            try:
                cols, res = graphdb.backend().cypher(CYPHER, {"k": k, "q": embed_query(q)})
                st.dataframe(pd.DataFrame(res, columns=cols), hide_index=True, width="stretch")
            except Exception as e:  # noqa: BLE001
                st.error(f"{type(e).__name__}: {e}")
