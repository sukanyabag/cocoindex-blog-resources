"""Label version compare: pick two versions of a product's label and see what changed, section by section."""

from __future__ import annotations

import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from qdrant_client.http import models as qm

from backend import links
from backend.config import LABELS_COLLECTION, LETTERS_COLLECTION
from backend.runtime import get_client
from ui.components import textdiff
from ui.components.run_story import AMBER, GREEN, GREY, RED

STATUS_COLOR = {"Changed": AMBER, "Added": GREEN, "Removed": RED, "Same": GREY}


def _order(key: str) -> tuple:
    if key == "H":
        return (-2, 0)
    if key == "BW":
        return (-1, 0)
    m = re.match(r"^(\d+)(?:\.(\d+))?$", key)
    return (int(m[1]), int(m[2] or 0)) if m else (999, 0)


@st.cache_data(show_spinner=False)
def _sections(file: str, block: int, version: tuple) -> dict[str, dict]:
    """section key -> {title, text, page} for one label block of one PDF."""
    flt = qm.Filter(must=[qm.FieldCondition(key="source_file", match=qm.MatchValue(value=file)),
                          qm.FieldCondition(key="label_block", match=qm.MatchValue(value=block))])
    pts, off = [], None
    while True:
        recs, off = get_client().scroll(LABELS_COLLECTION, scroll_filter=flt, limit=500, offset=off,
                                        with_payload=True, with_vectors=False)
        pts += [r.payload for r in recs]
        if off is None:
            break
    out: dict[str, dict] = {}
    for p in sorted(pts, key=lambda p: (_order(p["section_key"]), p["chunk_idx"])):
        s = out.setdefault(p["section_key"], {"title": p["section_title"], "text": "", "page": p["page"]})
        s["text"] = f"{s['text']}\n\n{p['text']}" if s["text"] else p["text"]
    return out


@st.cache_data(show_spinner=False)
def _letter_statement(letter_file: str, version: tuple) -> str:
    """The sentence of the approval letter that says what the supplement provides for."""
    flt = qm.Filter(must=[qm.FieldCondition(key="source_file", match=qm.MatchValue(value=letter_file))])
    recs, _ = get_client().scroll(LETTERS_COLLECTION, scroll_filter=flt, limit=100, with_payload=True, with_vectors=False)
    text = " ".join(p.payload["text"] for p in sorted(recs, key=lambda r: r.payload["chunk_idx"]))
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"(This supplemental new drug application provides for[^.]*\.)", text, re.I) \
        or re.search(r"([^.]*provides? for[^.]*\.)", text, re.I)
    return m[1].strip() if m else ""


def _compare(a: dict, b: dict) -> pd.DataFrame:
    rows = []
    for key in sorted(set(a) | set(b), key=_order):
        ta, tb = a.get(key), b.get(key)
        if ta and tb:
            same = ta["text"] == tb["text"]
            sim = 1.0 if same else textdiff.similarity(ta["text"], tb["text"])
            status = "Same" if same else "Changed"
        else:
            sim, status = 0.0, "Added" if tb else "Removed"
        t = (tb or ta)["title"]
        size = len((tb or ta)["text"])
        rows.append({"key": key, "title": t, "status": status, "similarity": sim,
                     "size": size, "change": size if status in ("Added", "Removed") else int(size * (1 - sim))})
    return pd.DataFrame(rows)


def _version_label(r) -> str:
    when = r["doc_date"] or (f"rev. {r['revised']}" if r["revised"] else "date unknown")
    return f"{r['supplement']} · {when} · {r['file']}"


def render(version: tuple):
    labels = links.labels_table()
    if labels.empty:
        st.info("No labels ingested yet. Use the Ingest section first.")
        return
    apps = sorted({a for lst in labels["applications"] for a in lst},
                  key=lambda a: -sum(a in l for l in labels["applications"]))
    app = st.selectbox("Application", apps, key="cmp_app",
                       help="Each label PDF is one version of the label. Versions are ordered by the date of their approval letter.")
    vers = links.label_versions(app)
    if len(vers) < 2:
        st.info(f"Only {len(vers)} label version for application {app}. Ingest at least two to compare.")
        return
    opts = {_version_label(r): i for i, r in vers.iterrows()}
    names = list(opts)
    c1, c2 = st.columns(2)
    a_name = c1.selectbox("Compare (older)", names, index=len(names) - 2, key="cmp_a")
    b_name = c2.selectbox("with (newer)", names, index=len(names) - 1, key="cmp_b")
    va, vb = vers.iloc[opts[a_name]], vers.iloc[opts[b_name]]
    if va["file"] == vb["file"]:
        st.warning("Pick two different versions.")
        return
    if pd.notna(va["date"]) and pd.notna(vb["date"]) and va["date"] > vb["date"]:
        st.caption("Note: the first version is dated after the second, so the diff reads newer → older.")

    products = vb["products"]
    block_b = 0
    if len(products) > 1:
        pick = st.selectbox("Label inside the PDF", products, key="cmp_block",
                            help="Some PDFs contain several labels (e.g. injection and bulk package).")
        block_b = products.index(pick)
    block_a = next((i for i, p in enumerate(va["products"]) if p.lower() == products[block_b].lower()), 0)

    sec_a = _sections(va["file"], block_a, version)
    sec_b = _sections(vb["file"], block_b, version)
    cmp = _compare(sec_a, sec_b)
    n = cmp["status"].value_counts().to_dict()
    m = st.columns(4)
    m[0].metric("Sections changed", n.get("Changed", 0))
    m[1].metric("Sections added", n.get("Added", 0))
    m[2].metric("Sections removed", n.get("Removed", 0))
    m[3].metric("Unchanged", n.get("Same", 0))

    statement = _letter_statement(vb["letter_file"], version) if vb["letter_file"] else ""
    if statement:
        st.info(f"FDA approval letter for the newer version ({vb['letter_file']}): “{statement}”")
    srlc = links.srlc_rows(app, vb["doc_date"]) if vb["doc_date"] else []
    if srlc:
        names_srlc = ", ".join(sorted({r["drug_name"] for r in srlc}))
        st.caption(f"SrLC database lists safety-related labeling changes for this application on {vb['doc_date']}: {names_srlc}")

    # --- section map: one bar per section, click to open its diff ---
    st.markdown("**Sections** (bar height = how much of the section changed; click a bar to open it)")
    fig = go.Figure()
    for status, color in STATUS_COLOR.items():
        d = cmp[cmp["status"] == status]
        if d.empty:
            continue
        fig.add_bar(x=d["key"], y=d["change"] if status != "Same" else d["size"] * 0.0 + 1, name=status, marker_color=color,
                    customdata=list(zip(d["title"], d["status"])),
                    hovertemplate="<b>%{x}</b> %{customdata[0]}<br>%{customdata[1]}<extra></extra>")
    fig.update_layout(barmode="stack", height=260, margin=dict(l=10, r=10, t=10, b=10), clickmode="event+select",
                      legend=dict(orientation="h", y=1.18, x=0), yaxis_title="chars changed",
                      xaxis=dict(type="category", categoryorder="array", categoryarray=list(cmp["key"]), title=None))
    ev = st.plotly_chart(fig, key=f"cmp_chart_{va['file']}_{vb['file']}_{block_b}", on_select="rerun",
                         selection_mode="points", width="stretch")

    changed = cmp[cmp["status"] != "Same"]
    keys = list(changed["key"]) + list(cmp[cmp["status"] == "Same"]["key"])
    pts = ev.selection.points
    clicked = pts[0]["x"] if pts else None
    if clicked in keys and clicked != st.session_state.get("cmp_last_click"):
        st.session_state["cmp_last_click"] = clicked
        st.session_state["cmp_section"] = clicked
    if st.session_state.get("cmp_section") not in keys:
        st.session_state["cmp_section"] = keys[0] if keys else None
    if not keys:
        return
    labels_by_key = {r.key: f"{r.key} {r.title}  [{r.status}]" for r in cmp.itertuples()}
    key = st.selectbox("Section", keys, key="cmp_section", format_func=lambda k: labels_by_key[k])

    ta, tb = sec_a.get(key), sec_b.get(key)
    row = cmp[cmp["key"] == key].iloc[0]
    st.markdown(f"#### {key} {row['title']}  ·  {row['status']}")
    if row["status"] == "Same":
        st.caption("Identical in both versions.")
        st.text(tb["text"][:3000])
    elif row["status"] == "Changed":
        st.caption(f"{(1 - row['similarity']) * 100:.0f}% of this section's text differs "
                   f"(older: page {ta['page']} of {va['file']}; newer: page {tb['page']} of {vb['file']}).")
        st.html(textdiff.diff_html(ta["text"], tb["text"], context=40))
    elif row["status"] == "Added":
        st.caption(f"New in {vb['file']} (page {tb['page']}).")
        st.html(textdiff.added_html(tb["text"]))
    else:
        st.caption(f"Present in {va['file']} but not in {vb['file']}.")
        st.html(textdiff.removed_html(ta["text"]))
