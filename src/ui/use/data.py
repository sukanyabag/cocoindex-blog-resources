"""Cached data loaders for the Use views (invalidated whenever a run is added)."""

import pandas as pd
import streamlit as st

from backend import runlog
from backend.sources import srlc_csv


def data_version() -> tuple:
    """Changes whenever any pipeline finished a run (cache key)."""
    return tuple((r["pipeline"], r["time"]) for r in runlog.load_runs())


@st.cache_data(show_spinner=False)
def _csv_df(version: tuple) -> pd.DataFrame:
    df = srlc_csv.load_points_df()
    df["ingredient_flag"] = df["active_ingredient"].eq("")
    return df


def csv_df() -> pd.DataFrame:
    return _csv_df(data_version())
