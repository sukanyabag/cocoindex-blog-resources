"""Streamlit entry point: Ingest | Use, for three sources (SrLC changes, Drug labels, Approval letters)."""

import streamlit as st

# Importing the sources registers every pipeline with the backend (needed by "reset all").
from backend.sources import documents as _documents  # noqa: F401
from backend.sources import srlc_csv as _srlc_csv  # noqa: F401
from backend.sources import uploads as _uploads  # noqa: F401
from backend.config import kg_enabled
from ui.ingest import documents as ingest_documents
from ui.ingest import srlc_csv as ingest_csv
from ui.ingest import uploads as ingest_uploads
from ui.use import doc_dashboard, label_compare, library, passage_search, upload_compare
from ui.use import srlc_dashboard, srlc_explorer, srlc_search
from ui.use.data import csv_df, data_version

SOURCES = ["SrLC changes", "Drug labels", "Approval letters"]
SECTIONS = ["Ingest", "Use", "Upload"]
if kg_enabled():  # opt-in: SRLC_ENABLE_KG=1 and a FalkorDB server (Linux / macOS / WSL)
    from backend.kg import sync as _kg_sync  # noqa: F401  (registers the post-ingest graph sync)
    from ui.kg import page as kg_page
    SECTIONS.append("Knowledge graph")


def _use_csv():
    df = csv_df()
    if df.empty:
        st.info("Nothing ingested yet. Use the Ingest section first.")
        return
    t = st.tabs(["Dashboard", "Explorer", "Semantic search"])
    with t[0]:
        srlc_dashboard.render(df)
    with t[1]:
        srlc_explorer.render(df)
    with t[2]:
        srlc_search.render(df)


def _use_docs(which: str):
    version = data_version()
    names = ["What changed", "Version compare", "Library", "Passage search"] if which == "labels" \
        else ["What changed", "Library", "Passage search"]
    t = dict(zip(names, st.tabs(names)))
    with t["What changed"]:
        doc_dashboard.render(which)
    if "Version compare" in t:
        with t["Version compare"]:
            label_compare.render(version)
    with t["Library"]:
        library.render(which)
    with t["Passage search"]:
        passage_search.render(which)


def _upload_section():
    names = ["Upload", "What changed", "Compare PDFs", "Library", "Passage search"]
    t = dict(zip(names, st.tabs(names)))
    with t["Upload"]:
        ingest_uploads.render()
    with t["What changed"]:
        doc_dashboard.render("uploads")
    with t["Compare PDFs"]:
        upload_compare.render()
    with t["Library"]:
        library.render("uploads")
    with t["Passage search"]:
        passage_search.render("uploads")


def main():
    wide = kg_enabled() and st.session_state.get("nav_section") == "Knowledge graph"  # graph views need the width
    st.set_page_config(page_title="SrLC Label Change Tracker", layout="wide" if wide else "centered")
    st.title("Drug Safety Label Change Tracker")

    section = st.segmented_control("Section", SECTIONS, default=SECTIONS[0], key="nav_section",
                                   label_visibility="collapsed") or SECTIONS[0]
    if section == "Knowledge graph" and kg_enabled():  # blueprint stage 4: FalkorDB graph kept in step by CocoIndex
        st.divider()
        kg_page.render()
        return
    if section == "Upload":  # independent of the data/ folders: own storage, pipeline and views
        st.divider()
        _upload_section()
        return
    source = st.segmented_control("Source", SOURCES, default=SOURCES[0], key="nav_source",
                                  label_visibility="collapsed") or SOURCES[0]
    st.divider()

    if section == "Ingest":
        if source == SOURCES[0]:
            ingest_csv.render()
        else:
            ingest_documents.render("labels" if source == SOURCES[1] else "letters")
    else:
        if source == SOURCES[0]:
            _use_csv()
        else:
            _use_docs("labels" if source == SOURCES[1] else "letters")
