"""SrLC explorer: filterable table with CSV export (CSV rows)."""

import pandas as pd
import streamlit as st

from ui.components.run_story import MISSING

def _sidebar_free_filters(df: pd.DataFrame, key: str):
    c1, c2, c3 = st.columns(3)
    years = c1.multiselect("Year", sorted(df["year"].unique()), key=f"{key}_y")
    types = c2.multiselect("Application type", sorted(df["application_type"].unique()), key=f"{key}_t")
    return years, types, c3


def render(df: pd.DataFrame):
    years, types, c3 = _sidebar_free_filters(df, "ex")
    ings = c3.multiselect("Active ingredient", sorted(i for i in df["active_ingredient"].unique() if i), key="ex_i")
    v = df
    if years:
        v = v[v["year"].isin(years)]
    if types:
        v = v[v["application_type"].isin(types)]
    if ings:
        v = v[v["active_ingredient"].isin(ings)]
    show = v.assign(active_ingredient=v["active_ingredient"].replace("", MISSING))
    show = show[["supplement_dt", "drug_name", "active_ingredient", "application_number",
                 "application_type", "updated_dt", "period", "link"]]
    st.caption(f"{len(show)} rows. Rows with a missing ingredient show '{MISSING}'.")
    st.dataframe(show.sort_values("supplement_dt", ascending=False), hide_index=True, width="stretch",
                 column_config={
                     "supplement_dt": st.column_config.DateColumn("Supplement date", format="YYYY-MM-DD"),
                     "updated_dt": st.column_config.DateColumn("Database updated", format="YYYY-MM-DD"),
                     "link": st.column_config.LinkColumn("FDA page", display_text="open"),
                 })
    st.download_button("Download filtered view (CSV)", v.drop(columns=["supplement_dt", "updated_dt", "ingredient_flag"]).to_csv(index=False),
                       "srlc_filtered.csv", "text/csv")
