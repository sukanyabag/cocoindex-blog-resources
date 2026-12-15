"""Ingest-section pieces shared by the CSV and PDF sources."""

from __future__ import annotations

from typing import Callable

import pandas as pd
import streamlit as st

from backend import engine, runlog


def result_cards(res, unit: str = "rows"):
    if res.errors:
        for e in res.errors:
            st.error(f"{e['file']}: {e['error']}")
    if res.failed:
        st.error(f"{res.failed} {unit} failed")
    elif not res.errors:
        st.success("Ingestion finished")
    cols = st.columns(6)
    for col, (k, v) in zip(cols, [("Added", res.added), ("Updated", res.updated), ("Unchanged", res.unchanged),
                                  ("Deleted", res.deleted), ("Failed", res.failed), ("Seconds", round(res.seconds, 1))]):
        col.metric(k, v, help=f"{unit}" if k != "Seconds" else None)
    for note in getattr(res, "notes", []):  # e.g. the knowledge-graph sync that follows every ingest
        (st.info if note.startswith("Knowledge graph updated") else st.warning)(note)


def progress_runner(total: int, unit: str):
    """(callback, bar) pair: a progress bar plus a live counts line for run_pipeline's progress_cb."""
    bar = st.progress(0.0, text="Starting...")
    live = st.empty()

    def on_progress(r, status):
        finished = r.added + r.updated + r.unchanged + r.failed
        bar.progress(min(finished / total, 1.0) if total else 1.0, text=f"{finished}/{total} {unit} ({status})")
        live.write(f"added {r.added} · updated {r.updated} · unchanged {r.unchanged} · failed {r.failed} · {r.seconds:.1f}s")

    return on_progress, bar


def reset_box(pipeline: str, what: str, key: str):
    with st.expander("Reset & re-ingest"):
        st.write(f"Deletes the {what} collection, its CocoIndex tracking and its run/change history, so you can "
                 "re-ingest step by step and watch the Dashboard fill in. Your source files are not touched; "
                 "the other sources are not affected.")
        sure = st.checkbox("I understand this deletes the ingested data of this source", key=f"{key}_ok")
        if st.button("Reset", disabled=not sure, key=f"{key}_btn"):
            try:
                with st.spinner("Resetting..."):
                    engine.reset([pipeline])
                st.session_state[f"{key}_ok"] = False
                st.rerun()
            except Exception as e:
                st.error(f"Reset failed ({e}). Stop the app, delete the state/ folder and start again.")


def history_table(pipeline: str, files_label: Callable[[list[str]], str], extra_cols: dict | None = None):
    st.subheader("Run history")
    runs = runlog.load_runs(pipeline)
    if not runs:
        st.info("No runs yet.")
        return
    rows = []
    for r in runs[::-1]:
        cc = r.get("change_counts") or {}
        row = {"Time": pd.to_datetime(r["time"]), "Files": files_label(r["files"]),
               "Added": r["added"], "Updated": r["updated"], "Unchanged": r["unchanged"],
               "Deleted": r["deleted"], "Failed": r["failed"], "Seconds": r["seconds"]}
        for label, key in (extra_cols or {}).items():
            row[label] = cc.get(key)
        row["Errors"] = len(r.get("errors") or [])
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Time": st.column_config.DatetimeColumn("Time", format="YYYY-MM-DD HH:mm:ss"),
        "Files": st.column_config.TextColumn("Files", width="large"),
        "Seconds": st.column_config.NumberColumn("Seconds", format="%.1f"),
    })
    if extra_cols:
        st.caption("Columns from the change log are blank for runs made before row-level change tracking.")
