"""Ingest section for the SrLC monthly CSVs."""

from pathlib import Path

import pandas as pd
import streamlit as st

from backend import engine
from backend.config import csv_dir
from backend.sources import srlc_csv as src
from ui.ingest import common


@st.cache_data(show_spinner=False)
def _row_count(path: str, mtime: float) -> int:
    return src.csv_row_count(Path(path))


def files_label(files: list[str]) -> str:
    """['...-Jan-2023.csv', ...] -> 'Jan-2023 to May-2023 (5 files)'."""
    labels = [src.parse_file_period(Path(f))[0] for f in files]
    if not labels:
        return "-"
    return labels[0] if len(labels) == 1 else f"{labels[0]} to {labels[-1]} ({len(labels)} files)"


def _file_table(done: dict) -> pd.DataFrame:
    rows = []
    for p in src.list_sources():
        n = _row_count(str(p), p.stat().st_mtime)
        got = done.get(p.name, 0)
        status = "empty file" if n == 0 else "not ingested" if got == 0 else ("ingested" if got == n else f"partial ({got}/{n})")
        rows.append({"Select": False, "File": p.name, "Period": src.parse_file_period(p)[0], "Rows": n, "Status": status})
    return pd.DataFrame(rows, columns=["Select", "File", "Period", "Rows", "Status"])


def render():
    st.subheader("Collection")
    done = src.ingested_file_counts()
    c1, c2, c3 = st.columns(3)
    c1.metric("Total points", sum(done.values()))
    c2.metric("Files covered", len(done))
    c3.metric("Files available", len(src.list_sources()))

    st.subheader(f"CSV files in {csv_dir().name}/")
    df = _file_table(done)
    if df.empty:
        st.warning(f"No CSV files found in {csv_dir()}.")
    only_new = st.checkbox("Show only not-ingested files", value=False, key="csv_only_new")
    view = df[df["Status"] != "ingested"] if only_new else df
    edited = st.data_editor(view, hide_index=True, width="stretch", key="csv_files",
                            disabled=["File", "Period", "Rows", "Status"],
                            column_config={"Select": st.column_config.CheckboxColumn(required=True)})
    chosen = edited.loc[edited["Select"], "File"].tolist()
    st.caption(f"{len(chosen)} file(s) selected")

    if st.button("Ingest selected", type="primary", disabled=not chosen, key="csv_ingest"):
        # CocoIndex deletes rows whose source is no longer declared, so always pass
        # the already-ingested files together with the newly selected ones.
        keep = sorted(set(done) | set(chosen))
        paths = [csv_dir() / f for f in keep if (csv_dir() / f).exists()]
        total = sum(_row_count(str(p), p.stat().st_mtime) for p in paths)
        cb, bar = common.progress_runner(total, "rows")
        with st.spinner("Ingesting (first run loads the embedding model)..."):
            res = engine.run_pipeline(src.PIPE, paths, cb)
        bar.progress(1.0, text="Done")
        common.result_cards(res, "rows")

    common.reset_box(src.PIPELINE, "SrLC CSV", "csv_reset")
    common.history_table(src.PIPELINE, files_label, {"New applications": "new_applications", "Renames": "renames"})
