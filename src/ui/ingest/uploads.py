"""Upload section: add any readable PDF, ingest it with CocoIndex and see what changed when a new version arrives."""

from datetime import datetime

import pandas as pd
import streamlit as st

from backend import engine
from backend.pdf.extract import file_hash
from backend.sources import documents as docs
from backend.sources import uploads
from ui.ingest import common
from ui.ingest.documents import files_label

BADGE = {"new": ":green-badge[new]", "replaced": ":yellow-badge[new version]", "same": ":gray-badge[unchanged]",
         "rejected": ":red-badge[rejected]"}


def _ingest():
    """Run the pipeline over every uploaded file (CocoIndex removes chunks of files no longer listed)."""
    paths = uploads.list_uploads()
    total = sum(uploads.quick_meta(p)["chunks"] for p in paths)
    cb, bar = common.progress_runner(total, "chunks")
    with st.spinner("Ingesting (first run loads the embedding model)..."):
        res = engine.run_pipeline(uploads.PIPE, paths, cb)
    bar.progress(1.0, text="Done")
    common.result_cards(res, "chunks")
    return res


def _table(done: dict, hashes: dict) -> pd.DataFrame:
    rows, on_disk = [], set()
    for p in uploads.list_uploads():
        on_disk.add(p.name)
        m = uploads.quick_meta(p)
        got = done.get(p.name, 0)
        if "error" in m:
            status = "unreadable"
        elif got == 0:
            status = "not ingested"
        elif hashes.get(p.name) and hashes[p.name] != file_hash(p):
            status = "changed since last run"
        elif got != m["chunks"]:
            status = f"partial ({got}/{m['chunks']})"
        else:
            status = "ingested"
        rows.append({"Select": False, "File": p.name, "Pages": m["pages"], "Sections": m["sections"],
                     "Chunks": m["chunks"], "Uploaded": datetime.fromtimestamp(p.stat().st_mtime),
                     "Earlier versions": len(uploads.list_history(p.name)), "Status": status})
    for name, n in done.items():
        if name not in on_disk:
            rows.append({"Select": False, "File": name, "Pages": 0, "Sections": 0, "Chunks": n, "Uploaded": None,
                         "Earlier versions": len(uploads.list_history(name)), "Status": "deleted (run to remove)"})
    return pd.DataFrame(rows, columns=["Select", "File", "Pages", "Sections", "Chunks", "Uploaded",
                                       "Earlier versions", "Status"])


def render():
    st.subheader("Upload PDFs")
    st.caption("Any PDF with selectable text works (scans are rejected). Upload a PDF again under the same name to add a new "
               "version: CocoIndex then re-embeds only the chunks whose text changed, and the older version is kept for comparing. "
               "Uploads are stored in the app's state folder; nothing in `data/` is touched.")
    gen = st.session_state.setdefault("upl_gen", 0)
    files = st.file_uploader("PDF files", type="pdf", accept_multiple_files=True, key=f"upl_files_{gen}")
    if st.button("Upload and ingest", type="primary", disabled=not files, key="upl_go"):
        results = [uploads.save_upload(f.name, f.getvalue()) for f in files]
        for r in results:
            line = f"{BADGE[r.status]} **{r.name}**" + (f" — {r.message}" if r.message else "")
            (st.error if r.status == "rejected" else st.markdown)(line)
        if any(r.status in ("new", "replaced") for r in results) or uploads.ingested_chunks():
            _ingest()
        else:
            st.info("Nothing new to ingest.")
        st.session_state["upl_gen"] = gen + 1  # clears the uploader on the next interaction

    done = uploads.ingested_chunks()
    hashes = docs.last_run_hashes(uploads.PIPE.name)
    st.subheader("Uploaded files")
    df = _table(done, hashes)
    c1, c2 = st.columns(2)
    c1.metric("Files uploaded", len(uploads.list_uploads()))
    c2.metric("Chunks ingested", sum(done.values()))
    if df.empty:
        st.info("No uploads yet.")
    else:
        edited = st.data_editor(df, hide_index=True, width="stretch", key="upl_table",
                                disabled=[c for c in df.columns if c != "Select"],
                                column_config={"Select": st.column_config.CheckboxColumn(required=True),
                                               "Uploaded": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm")})
        chosen = edited.loc[edited["Select"], "File"].tolist()
        b1, b2, _ = st.columns([1, 1, 3])
        if b1.button("Sync (ingest)", key="upl_sync", help="Ingest new / changed files and remove the chunks of deleted ones"):
            _ingest()
        if b2.button("Delete selected", key="upl_del", disabled=not chosen,
                     help="Removes the uploaded file; run Sync to remove its chunks from the index"):
            for n in chosen:
                uploads.delete_upload(n)
            st.rerun()

    common.reset_box(uploads.PIPE.name, "uploaded PDFs", "upl_reset")
    common.history_table(uploads.PIPE.name, files_label)
