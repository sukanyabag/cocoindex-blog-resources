"""Document library: every ingested label / letter, with a page preview and links to related documents."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from backend import links
from backend.config import UPLOADS_COLLECTION, labels_dir, letters_dir, uploads_dir
from backend.store import scroll
from backend.pdf.render import page_count, render_page


def _table(which: str) -> pd.DataFrame:
    if which == "labels":
        df = links.labels_table()
        out = pd.DataFrame({
            "File": df["file"], "Supplement": df["refs"], "Date": df["doc_date"].where(df["doc_date"] != "", df["revised"].map(lambda r: f"rev. {r}" if r else "")),
            "Product": df["products"].map(lambda p: " + ".join(x for x in p if x)),
            "Pages": df["pages"], "Chunks": df["chunks"],
            "Approval letter": df["letter_file"].replace("", "(not ingested)")})
    else:
        df = links.letters_table().sort_values(["date", "file"], na_position="last").reset_index(drop=True)
        out = pd.DataFrame({
            "File": df["file"], "Supplement": df["refs"], "Date": df["doc_date"].replace("", "unknown"),
            "Type": df["approval_type"], "Safety labeling change": df["safety_labeling_change"].map({True: "yes", False: ""}),
            "Pages": df["pages"], "Chunks": df["chunks"]})
    return df, out


def render_preview(path, page: int | None = None, highlight: str | None = None, key: str = "prev"):
    """Page picker + rendered page image (shared with passage search)."""
    if not path.exists():
        st.warning(f"{path.name} is no longer on disk.")
        return
    n = page_count(path)
    page = max(1, min(page or 1, n))
    page = st.number_input(f"Page (1–{n})", 1, n, page, key=f"{key}_page_{path.name}")
    st.image(render_page(path, int(page), highlight), width="stretch")


def _uploads_table():
    """One row per ingested uploaded PDF (from its chunks)."""
    rows: dict[str, dict] = {}
    for p in scroll(UPLOADS_COLLECTION):
        r = rows.setdefault(p["source_file"], {"file": p["source_file"], "chunks": 0, "pages": 0, "sections": set()})
        r["chunks"] += 1
        r["pages"] = max(r["pages"], p["page"])
        r["sections"].add(p["section_key"])
    df = pd.DataFrame(sorted(rows.values(), key=lambda r: r["file"].lower()),
                      columns=["file", "chunks", "pages", "sections"])
    df["sections"] = df["sections"].map(len)
    df["applications"], df["supplements"], df["doc_date"] = [[] for _ in df.index], [[] for _ in df.index], ""
    view = pd.DataFrame({"File": df["file"], "Last page with text": df["pages"], "Sections": df["sections"],
                         "Chunks": df["chunks"]})
    return df, view


def render(which: str):
    df, view = _uploads_table() if which == "uploads" else _table(which)
    folder = {"labels": labels_dir, "letters": letters_dir, "uploads": uploads_dir}[which]()
    if df.empty:
        st.info(f"No {'uploaded PDFs' if which == 'uploads' else 'labels' if which == 'labels' else 'approval letters'} "
                f"ingested yet. {'Use the Upload section first.' if which == 'uploads' else 'Use the Ingest section first.'}")
        return
    st.caption("Click a row to preview the PDF.")
    ev = st.dataframe(view, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      key=f"lib_{which}")
    rows = ev.selection.rows
    if not rows:
        return
    r = df.iloc[rows[0]]
    st.markdown(f"#### {r['file']}")
    if which == "uploads":
        render_preview(folder / r["file"], key=f"lib_{which}")
        return
    if which == "labels":
        apps = r["applications"]
        st.caption(f"Contains {len(r['products'])} label(s): {', '.join(p or '(unnamed)' for p in r['products'])}")
        if r["letter_file"]:
            st.markdown(f"Approval letter: **{r['letter_file']}** ({r['doc_date'] or 'date unknown'})")
        else:
            st.markdown("Approval letter: _not ingested_")
        date = r["doc_date"]
    else:
        apps = r["applications"]
        date = r["doc_date"]
        lb = links.labels_table()
        pairs = set(zip(r["applications"], r["supplements"]))
        match = lb[[bool(pairs & set(zip(a, s))) for a, s in zip(lb["applications"], lb["supplements"])]] if len(lb) else lb
        st.markdown("Label: " + (", ".join(f"**{f}**" for f in match["file"]) if len(match) else "_none ingested for this supplement_"))
    srlc = [x for a in apps for x in links.srlc_rows(a, date)] if date else []
    if srlc:
        st.markdown("SrLC database rows for this date: " + ", ".join(sorted({f"{x['drug_name']} ({x['application_number']})" for x in srlc})))
    render_preview(folder / r["file"], key=f"lib_{which}")
