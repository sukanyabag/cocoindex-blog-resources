"""Pieces shared by the SrLC and document dashboards: run history chart, clickable bar charts."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

MISSING = "(missing)"
GREEN, AMBER, RED, GREY, BLUE = "#2e7d32", "#f9a825", "#c62828", "#b0bec5", "#1565c0"


# ---------- run-level numbers -------------------------------------------------------

def runs_df(runs: list[dict], files_label) -> pd.DataFrame:
    """Run history -> frame with processed/skipped/total; `files_label(files)` names a run's files."""
    df = pd.DataFrame(runs)
    df["n"] = range(1, len(df) + 1)
    df["processed"] = df["added"] + df["updated"]
    df["skipped"] = df["unchanged"]
    df["total"] = df["processed"] + df["skipped"]
    df["when"] = pd.to_datetime(df["time"])
    df["label"] = "Run " + df["n"].astype(str)
    df["files_label"] = df["files"].map(files_label)
    return df


def seconds_per_row(rd: pd.DataFrame) -> float | None:
    """Observed cost of processing one row (embed + write), from runs that processed enough rows."""
    big = rd[rd["processed"] >= 20]
    if big.empty:
        return None
    return big["seconds"].sum() / big["processed"].sum()


def runs_chart(rd: pd.DataFrame, selected_id: str | None, key: str, unit: str = "rows"):
    """Stacked bars per run: processed (new work) vs skipped (reused by CocoIndex). Click = select run."""
    hover = "<b>%{x}</b><br>%{customdata[1]}<br>%{fullData.name}: %{y} " + unit + "<extra></extra>"
    fig = go.Figure()
    for col, name, color in [("processed", f"Processed (new or edited {unit})", GREEN),
                             ("skipped", "Skipped (unchanged, not re-embedded)", GREY)]:
        fig.add_bar(x=rd["label"], y=rd[col], name=name, marker_color=color,
                    customdata=list(zip(rd["run_id"].fillna(""), rd["files_label"])),
                    hovertemplate=hover, text=rd[col].where(rd[col] > 0), textposition="inside")
    fig.update_layout(barmode="stack", height=300, margin=dict(l=10, r=10, t=10, b=10),
                      legend=dict(orientation="h", y=1.18, x=0), yaxis_title=unit,
                      xaxis=dict(title=None, type="category"), clickmode="event+select")
    if selected_id:
        idx = rd.index[rd["run_id"] == selected_id].tolist()
        for tr in fig.data:
            tr.selectedpoints = idx
            tr.unselected = dict(marker=dict(opacity=0.4))
    ev = st.plotly_chart(fig, key=key, on_select="rerun", selection_mode="points", width="stretch")
    pts = ev.selection.points
    return pts[0]["customdata"][0] if pts and pts[0].get("customdata") else None


def hbar(data: pd.DataFrame, cat: str, key: str, order=None, horizontal=False, height=280):
    """Stacked bar by change type; returns the clicked categories."""
    fig = go.Figure()
    for t, color in [("added", GREEN), ("edited", AMBER), ("removed", RED)]:
        d = data[data["change_type"] == t]
        if d.empty:
            continue
        kw = dict(y=d[cat], x=d["changes"], orientation="h") if horizontal else dict(x=d[cat], y=d["changes"])
        fig.add_bar(name=t.capitalize(), marker_color=color, **kw)
    fig.update_layout(barmode="stack", height=height, margin=dict(l=10, r=10, t=10, b=10),
                      legend=dict(orientation="h", y=1.15, x=0), clickmode="event+select",
                      xaxis_title="changes" if horizontal else None,
                      yaxis_title=None if horizontal else "changes")
    if horizontal:
        fig.update_yaxes(categoryorder="total ascending", automargin=True)
    elif order:
        fig.update_xaxes(categoryorder="array", categoryarray=order)
    ev = st.plotly_chart(fig, key=key, on_select="rerun", selection_mode="points", width="stretch")
    axis = "y" if horizontal else "x"
    return sorted({p[axis] for p in ev.selection.points})


# ---------- change feed -------------------------------------------------------------
