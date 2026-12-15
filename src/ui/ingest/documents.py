"""Ingest section for the PDF sources: one renderer used for Drug labels and for Approval letters."""

import pandas as pd
import streamlit as st

from backend import engine
from backend.config import labels_dir, letters_dir, uploads_dir
from backend.sources import documents as docs
from backend.sources import uploads
from backend.store import count_by
from ui.ingest import common

KINDS = {
    "labels": dict(pipe=docs.LABEL_PIPE, lister=docs.list_labels, kind="label", title="Drug labels",
                   folder="labels", noun="label", dir=labels_dir),
    "letters": dict(pipe=docs.LETTER_PIPE, lister=docs.list_letters, kind="letter", title="Approval letters",
                    folder="letters", noun="letter", dir=letters_dir),
    # shown by ui/ingest/uploads.py (own Upload section), listed here so the "What changed" view can use it
    "uploads": dict(pipe=uploads.PIPE, lister=uploads.list_uploads, kind="upload", title="Uploaded PDFs",
                    folder="uploads", noun="upload", dir=uploads_dir, hint="Upload and ingest a PDF in the Upload section first"),
}


def files_label(files: list[str]) -> str:
    return "-" if not files else (files[0] if len(files) == 1 else f"{len(files)} files ({files[0]} … {files[-1]})")


def _table(cfg: dict, done: dict, hashes: dict) -> pd.DataFrame:
    rows, on_disk = [], set()
    for p in cfg["lister"]():
        on_disk.add(p.name)
        m = docs.quick_meta(p, cfg["kind"])
        got = done.get(p.name, 0)
        if "error" in m:
            status = "unreadable / no text"
        elif got == 0:
            status = "not ingested"
        elif hashes.get(p.name) and hashes[p.name] != docs.file_hash(p):
            status = "changed on disk"
        elif got != m["chunks"]:
            status = f"partial ({got}/{m['chunks']})"
        else:
            status = "ingested"
        refs = " · ".join(f"{a}/{s}" for a, s in zip(m["applications"], m["supplements"])) or "?"
        rows.append({"Select": False, "File": p.name, "Application / supplement": refs,
                     "Date": m.get("doc_date") or (m.get("revised") and f"rev. {m['revised']}") or "",
                     "Pages": m["pages"], "Chunks": m["chunks"], "Status": status})
    for name, n in done.items():  # ingested earlier but no longer on disk: the next run removes its chunks
        if name not in on_disk:
            rows.append({"Select": False, "File": name, "Application / supplement": "", "Date": "",
                         "Pages": 0, "Chunks": n, "Status": "deleted from disk"})
    return pd.DataFrame(rows, columns=["Select", "File", "Application / supplement", "Date", "Pages", "Chunks", "Status"])


def render(which: str):
    cfg = KINDS[which]
    pipe = cfg["pipe"]
    done = count_by(pipe.collection, "source_file")
    hashes = docs.last_run_hashes(pipe.name)

    st.subheader("Collection")
    c1, c2, c3 = st.columns(3)
    c1.metric("Chunks", sum(done.values()))
    c2.metric(f"{cfg['title']} ingested", len(done))
    c3.metric("Files available", len(cfg["lister"]()))

    st.subheader(f"PDF files in {cfg['folder']}/")
    df = _table(cfg, done, hashes)
    if df.empty:
        st.warning(f"No PDFs found in the {cfg['folder']} folder.")
    only_new = st.checkbox("Show only files that need ingesting", value=False, key=f"{which}_only_new")
    view = df[df["Status"] != "ingested"] if only_new else df
    edited = st.data_editor(view, hide_index=True, width="stretch", key=f"{which}_files",
                            disabled=[c for c in df.columns if c != "Select"],
                            column_config={"Select": st.column_config.CheckboxColumn(required=True)})
    chosen = edited.loc[edited["Select"], "File"].tolist()
    changed = df[df["Status"].isin(["changed on disk", "deleted from disk"])]
    if len(changed):
        st.info(f"{len(changed)} file(s) changed or were deleted since the last run. Any run (or *Sync*) applies "
                "that: only the edited chunks are re-embedded and deleted files' chunks are removed.")
    st.caption(f"{len(chosen)} file(s) selected")

    b1, b2, _ = st.columns([1, 1, 3])
    run_ingest = b1.button("Ingest selected", type="primary", disabled=not chosen, key=f"{which}_ingest")
    run_sync = b2.button("Sync with folder", disabled=not done, key=f"{which}_sync",
                         help="Re-run on the files already ingested to pick up edits and deletions")
    if run_ingest or run_sync:
        # CocoIndex deletes items whose source is no longer declared: pass ingested files (that still
        # exist on disk) together with the newly selected ones.
        base = cfg["dir"]()
        keep = sorted(set(done) | set(chosen if run_ingest else []))
        paths = [base / f for f in keep if (base / f).exists()]
        total = sum(docs.quick_meta(p, cfg["kind"])["chunks"] for p in paths)
        cb, bar = common.progress_runner(total, "chunks")
        with st.spinner("Ingesting (first run loads the embedding model)..."):
            res = engine.run_pipeline(pipe, paths, cb)
        bar.progress(1.0, text="Done")
        common.result_cards(res, "chunks")

    common.reset_box(pipe.name, cfg["title"].lower(), f"{which}_reset")
    common.history_table(pipe.name, files_label)
