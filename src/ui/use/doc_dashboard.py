"""'What changed' for the PDF sources: processed vs skipped chunks per run, and which documents/sections changed."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from backend import links, runlog
from backend.sources import documents as docs
from ui.components import textdiff
from ui.components.run_story import hbar, runs_chart, runs_df, seconds_per_row
from ui.ingest.documents import KINDS, files_label

PAGE = 12
FOCUS = ["All documents", "New", "Edited", "Removed"]


@st.cache_data(show_spinner=False)
def _tables(version: tuple):
    return links.letters_table(), links.labels_table()


def _doc_status(g: pd.DataFrame) -> str:
    kinds = set(g["change_type"])
    if kinds == {"added"}:
        return "New"
    if kinds == {"removed"}:
        return "Removed"
    return "Edited"


def _meaningful(ch: pd.DataFrame) -> pd.DataFrame:
    """Edits that only moved a chunk to another page are layout noise, not content changes."""
    edited_page_only = (ch["change_type"] == "edited") & ch["diff"].map(lambda d: set(d) <= {"page"})
    return ch[~edited_page_only]


def _section_label(r) -> str:
    return f"{r.section_key} {r.section_title}" if str(r.section_key)[:1].isdigit() else r.section_title


def _doc_card(file: str, g: pd.DataFrame, status: str, kind: str, tables: tuple):
    letters, labels = tables
    if kind == "upload":
        meta, refs, date = None, "", ""
    elif kind == "label":
        row = labels[labels["file"] == file]
        meta = row.iloc[0] if len(row) else None
        refs = meta["refs"] if meta is not None else ""
        date = (meta["doc_date"] or (f"rev. {meta['revised']}" if meta["revised"] else "")) if meta is not None else ""
    else:
        row = letters[letters["file"] == file]
        meta = row.iloc[0] if len(row) else None
        refs = meta["refs"] if meta is not None else ""
        date = meta["doc_date"] if meta is not None else ""
    badge = {"New": ":green-badge[New document]", "Edited": ":yellow-badge[Edited document]",
             "Removed": ":red-badge[Removed document]"}[status]
    st.markdown(f"{badge}  `{refs}`  {date}")
    if meta is not None and kind == "label" and meta["letter_file"]:
        st.caption(f"Approval letter for this version: {meta['letter_file']}")
    if meta is not None and kind == "letter":
        extra = [meta["approval_type"]] + (["safety labeling change"] if meta["safety_labeling_change"] else [])
        st.caption(" · ".join(x for x in extra if x))

    secs = g.groupby(["section_key", "section_title"], sort=False)
    for (skey, stitle), sg in secs:
        counts = sg["change_type"].value_counts().to_dict()
        summary = ", ".join(f"{n} {t}" for t, n in counts.items())
        title = stitle if skey in ("L", "ALL") else f"{skey} {stitle}"
        st.markdown(f"**{title}**  ·  {summary}")
        for r in sg.sort_values("chunk_idx").itertuples():
            if r.change_type == "edited":
                old, new = r.diff["text"]
                st.html(textdiff.diff_html(old, new))
            elif r.change_type == "added" and status != "New":
                st.html(textdiff.added_html(r.text))
            elif r.change_type == "removed" and status != "Removed":
                st.html(textdiff.removed_html(r.text))
        if status in ("New", "Removed"):
            first = sg.sort_values("chunk_idx").iloc[0]
            st.caption(f"{len(sg)} chunk(s), page {int(first['page'])}: {first['text'][:200].strip()}…")


def render(which: str):
    cfg = KINDS[which]
    pipe, kind = cfg["pipe"], cfg["kind"]
    runs = runlog.load_runs(pipe.name)
    if not runs:
        st.info(f"No {cfg['title'].lower()} ingested yet. {cfg.get('hint', 'Use the Ingest section first')}; every run's work shows up here.")
        return

    rd = runs_df(runs, files_label)
    gen = st.session_state.setdefault(f"{which}_gen", 0)
    sel_key = f"{which}_run"
    sel_id = st.session_state.get(sel_key)
    if sel_id not in set(rd["run_id"].dropna()):
        sel_id = None
    cur = rd[rd["run_id"] == sel_id].iloc[0] if sel_id else rd.iloc[-1]
    is_latest = cur["n"] == rd["n"].iloc[-1]
    rate = seconds_per_row(rd)

    st.subheader("What CocoIndex did on each run")
    st.caption("Each bar is one ingest run. Green is chunks CocoIndex actually embedded; grey is chunks it recognised "
               "as unchanged and left alone. Click a bar to inspect that run.")
    clicked = runs_chart(rd, cur["run_id"] if isinstance(cur["run_id"], str) else None, f"{which}_runs_{gen}", unit="chunks")
    if clicked and clicked != st.session_state.get(sel_key):
        st.session_state[sel_key] = clicked
        st.rerun()

    when = cur["when"].strftime("%b %d, %H:%M")
    pct = (100 * cur["skipped"] / cur["total"]) if cur["total"] else 0
    saved, note = None, ""
    if rate and cur["skipped"]:
        est_full = cur["total"] * rate
        saved = max(est_full - cur["seconds"], 0)
        note = (f" Re-embedding all {int(cur['total'])} chunks would have taken about {est_full:.0f}s "
                f"(observed {rate * 1000:.0f} ms/chunk); this run took {cur['seconds']:.1f}s.")
    a, b = st.columns([6, 1])
    a.markdown(f"**{cur['label']}** ({when}, {cur['files_label']}): CocoIndex embedded **{int(cur['processed'])}** chunks "
               f"and skipped **{int(cur['skipped'])}** unchanged ones ({pct:.0f}% reused).{note}")
    if not is_latest and b.button("Latest run", key=f"{which}_latest_{gen}"):
        st.session_state.pop(sel_key, None)
        st.session_state[f"{which}_gen"] = gen + 1
        st.rerun()
    for e in cur.get("errors") or []:
        st.error(f"{e['file']}: {e['error']}")

    ch = runlog_changes(cur["run_id"])
    if ch is None:
        st.warning("This run has no change log, so only counts are available.")
        return
    full = ch
    ch = _meaningful(ch)
    per_doc = {f: _doc_status(g) for f, g in ch.groupby("source_file")}
    k = st.columns(5)
    k[0].metric("Documents new", sum(v == "New" for v in per_doc.values()))
    k[1].metric("Documents edited", sum(v == "Edited" for v in per_doc.values()))
    k[2].metric("Documents removed", sum(v == "Removed" for v in per_doc.values()))
    k[3].metric("Chunks embedded", int(cur["processed"]), help="New or edited chunks")
    k[4].metric("Est. time saved", f"{saved:.0f}s" if saved is not None else "n/a")
    moved = len(full) - len(ch)
    if moved:
        st.caption(f"{moved} chunk(s) only moved to another page (text identical) and are not listed as changes.")
    if ch.empty:
        st.success("No document content changed in this run: every chunk was already up to date.")
        return

    st.subheader("What changed in the documents")
    focus = st.pills("Show", FOCUS, default="All documents", key=f"{which}_focus_{gen}") or "All documents"
    base = ch if focus == "All documents" else ch[ch["source_file"].map(per_doc) == focus]
    if base.empty:
        st.info(f"No '{focus.lower()}' documents in this run.")
        return

    st.caption("Click a bar to filter the list below; shift-click selects several.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Chunks changed per document**")
        d = base.groupby(["source_file", "change_type"]).size().reset_index(name="changes")
        sel_docs = hbar(d, "source_file", f"{which}_doc_{gen}", horizontal=True)
    with c2:
        st.markdown("**Chunks changed per section**")
        base2 = base.assign(section=base.apply(_section_label, axis=1))
        s = base2.groupby(["section", "change_type"]).size().reset_index(name="changes")
        top = s.groupby("section")["changes"].sum().nlargest(12).index
        sel_secs = hbar(s[s["section"].isin(top)], "section", f"{which}_sec_{gen}", horizontal=True)

    f = base
    chips = [f"Show: {focus}"] if focus != "All documents" else []
    if sel_docs:
        f = f[f["source_file"].isin(sel_docs)]
        chips.append("Document: " + ", ".join(sel_docs))
    if sel_secs:
        f = f[f.apply(_section_label, axis=1).isin(sel_secs)]
        chips.append("Section: " + ", ".join(sel_secs))
    x, y = st.columns([6, 1])
    x.markdown((("**Filters:** " + "  ·  ".join(f"`{c}`" for c in chips) + "  →  ") if chips else "")
               + f"**{len(f)}** changed chunks in **{f['source_file'].nunique()}** documents")
    if chips and y.button("Clear", key=f"{which}_clear_{gen}"):
        st.session_state[f"{which}_gen"] = gen + 1
        st.rerun()
    if f.empty:
        st.info("No changes match these filters.")
        return

    tables = _tables(tuple((r["pipeline"], r["time"]) for r in runlog.load_runs()))
    order = {"Edited": 0, "New": 1, "Removed": 2}
    files = sorted(f["source_file"].unique(), key=lambda x: (order[per_doc.get(x, "Edited")], x))
    st.caption("Click a document to see exactly what changed.")
    n_show = st.session_state.get(f"{which}_n_{gen}", PAGE)
    for file in files[:n_show]:
        g = f[f["source_file"] == file]
        status = per_doc.get(file, "Edited")
        with st.expander(f"{status}  ·  {file}  ·  {len(g)} chunk(s)", expanded=len(files) == 1):
            _doc_card(file, g, status, kind, tables)
    if len(files) > n_show and st.button(f"Show {min(PAGE, len(files) - n_show)} more", key=f"{which}_more_{gen}"):
        st.session_state[f"{which}_n_{gen}"] = n_show + PAGE
        st.rerun()


def runlog_changes(run_id) -> pd.DataFrame | None:
    """Chunk-level change records of a run as a DataFrame (None if the run has no change log)."""
    rows = runlog.load_changes_raw(run_id) if isinstance(run_id, str) else None
    if rows is None:
        return None
    cols = ["chunk_key", "source_file", "section_key", "section_title", "chunk_idx", "page", "text",
            "change_type", "diff", "label_block"]
    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df
