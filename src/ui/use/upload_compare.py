"""Compare two PDFs (uploaded files and their earlier versions) paragraph by paragraph. No ingestion needed."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from backend import compare
from backend.sources import uploads
from ui.components import textdiff
from ui.components.run_story import hbar

PAGE = 25
KIND_TYPE = {"added": "added", "changed": "edited", "removed": "removed"}
KIND_LABEL = {"added": "Added", "changed": "Changed", "removed": "Removed"}


def _options() -> dict[str, Path]:
    """Label -> path for every uploaded file and its earlier versions (oldest first within one name)."""
    out: dict[str, Path] = {}
    for p in uploads.list_uploads():
        for i, h in enumerate(uploads.list_history(p.name), 1):
            out[f"{p.name} · version {i} (until {datetime.fromtimestamp(h.stat().st_mtime):%b %d %H:%M})"] = h
        out[f"{p.name} · current" if uploads.list_history(p.name) else p.name] = p
    return out


@st.cache_data(show_spinner="Comparing...")
def _compare(a: str, a_mtime: int, b: str, b_mtime: int) -> compare.Comparison:
    return compare.compare_pdfs(Path(a), Path(b))


def render():
    opts = _options()
    if len(opts) < 2:
        st.info("Upload at least two PDFs, or upload a new version of one (same file name), to compare them here.")
        return
    names = list(opts)
    # default: newest version of the most recently changed document vs the version before it
    with_hist = [p for p in uploads.list_uploads() if uploads.list_history(p.name)]
    if with_hist:
        latest = max(with_hist, key=lambda p: p.stat().st_mtime)
        da, db = uploads.list_history(latest.name)[-1], latest
        ia = names.index(next(k for k, v in opts.items() if v == da))
        ib = names.index(next(k for k, v in opts.items() if v == db))
    else:
        ia, ib = 0, 1
    c1, c2 = st.columns(2)
    a = c1.selectbox("Older / base", names, index=ia, key="uc_a")
    b = c2.selectbox("Newer", names, index=ib, key="uc_b")
    pa, pb = opts[a], opts[b]
    if pa == pb:
        st.warning("Pick two different files.")
        return
    try:
        res = _compare(str(pa), pa.stat().st_mtime_ns, str(pb), pb.stat().st_mtime_ns)
    except Exception as e:
        st.error(f"Could not compare: {type(e).__name__}: {e}")
        return

    n = pd.Series([c.kind for c in res.changes]).value_counts().to_dict()
    m = st.columns(5)
    m[0].metric("Paragraphs changed", n.get("changed", 0))
    m[1].metric("Added", n.get("added", 0))
    m[2].metric("Removed", n.get("removed", 0))
    m[3].metric("Identical", res.unchanged)
    m[4].metric("Pages", f"{res.pages_old} → {res.pages_new}")
    if not res.changes:
        st.success("The text of the two PDFs is identical.")
        return
    st.caption(f"{res.overall * 100:.0f}% of paragraphs are identical. Pages refer to the older PDF for removed text "
               "and to the newer PDF for everything else.")

    df = pd.DataFrame([{"kind": c.kind, "page": c.new_page or c.old_page, "change_type": KIND_TYPE[c.kind], "changes": 1}
                       for c in res.changes])
    st.markdown("**Where the changes are** (click a bar to filter; shift-click for several)")
    per_page = df.groupby(["page", "change_type"]).size().reset_index(name="changes")
    per_page["Page"] = per_page["page"].map(lambda p: f"p.{int(p)}")
    order = [f"p.{p}" for p in sorted(df["page"].unique())]
    sel = hbar(per_page, "Page", "uc_pages", order=order, height=220)
    pills = st.pills("Show", list(KIND_LABEL.values()), selection_mode="multi", default=list(KIND_LABEL.values()),
                     key="uc_kinds") or list(KIND_LABEL.values())
    shown = [c for c in res.changes if KIND_LABEL[c.kind] in pills
             and (not sel or f"p.{c.new_page or c.old_page}" in sel)]
    st.markdown(f"**{len(shown)}** change(s) shown")
    n_show = st.session_state.get("uc_n", PAGE)
    for i, c in enumerate(shown[:n_show]):
        page = c.new_page or c.old_page
        badge = {"added": ":green-badge[Added]", "removed": ":red-badge[Removed]",
                 "changed": ":yellow-badge[Changed]"}[c.kind]
        st.markdown(f"{badge} page {page}" + (f" · {(1 - c.similarity) * 100:.0f}% reworded" if c.kind == "changed" else ""))
        st.html(textdiff.diff_html(c.old, c.new) if c.kind == "changed"
                else textdiff.added_html(c.new) if c.kind == "added" else textdiff.removed_html(c.old))
    if len(shown) > n_show and st.button(f"Show {min(PAGE, len(shown) - n_show)} more", key="uc_more"):
        st.session_state["uc_n"] = n_show + PAGE
        st.rerun()
