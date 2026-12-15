"""SrLC dashboard: what each CocoIndex run processed vs skipped, and what changed in the data.

Everything is click-driven: click a run bar to inspect that run, click month / ingredient bars
to filter, click a product to expand its detail.
"""

from pathlib import Path

import pandas as pd
import streamlit as st

from backend import links, runlog
from backend.sources import srlc_csv as csv_src
from ui.components.run_story import MISSING, hbar, runs_chart, runs_df, seconds_per_row

FOCUS = ["All changes", "New products", "Renames", "Edited", "Removed"]
PAGE = 15
LINK = st.column_config.LinkColumn("FDA page", display_text="open")


def _files_label(files: list[str]) -> str:
    labels = [csv_src.parse_file_period(Path(f))[0] for f in files]
    if not labels:
        return "no files"
    return labels[0] if len(labels) == 1 else f"{labels[0]} to {labels[-1]} ({len(labels)} files)"


def _diff_md(diff: dict) -> str:
    return "  \n".join(f"**{k.replace('_', ' ')}**: :red[{a or '(empty)'}] → :green[{b or '(empty)'}]"
                       for k, (a, b) in diff.items())


def _groups(f: pd.DataFrame) -> list[pd.DataFrame]:
    """Rows sharing application number + supplement date form one group (e.g. strengths of a product)."""
    out = []
    for _, g in f.groupby(["application_number", "supplement_date"], sort=False):
        out.append(g)
    def rank(g):
        return (-int(g["is_rename"].any()), -int(g["is_new_application"].any()),
                -int((g["change_type"] == "edited").any()), -len(g), -g["supplement_dt"].max().value
                if pd.notna(g["supplement_dt"].max()) else 0)
    return sorted(out, key=rank)


def _title(g: pd.DataFrame) -> str:
    names = sorted(g["drug_name"])
    ingr = g["active_ingredient"].iloc[0] or MISSING
    head = names[0] if len(names) == 1 else f"{names[0]} (+{len(names) - 1} more)"
    return f"{head}  ·  {ingr}  ·  {g['application_type'].iloc[0]} {g['application_number'].iloc[0]}  ·  {g['supplement_date'].iloc[0]}"


def _card(g: pd.DataFrame, all_df: pd.DataFrame, docs: tuple):
    tags = []
    if g["is_rename"].any():
        tags.append(":orange-badge[Renamed from " + ", ".join(sorted({o for l in g["renamed_from"] for o in l})) + "]")
    if g["is_new_application"].any():
        tags.append(":blue-badge[New product in the data]")
    for t, color in [("added", "green"), ("edited", "yellow"), ("removed", "red")]:
        n = int((g["change_type"] == t).sum())
        if n:
            tags.append(f":{color}-badge[{n} {t}]")
    st.markdown(" ".join(tags))
    for r in g.itertuples():
        if r.change_type == "edited" and r.diff:
            st.markdown(f"**{r.drug_name}** was edited  \n" + _diff_md(r.diff))
    names = g[g["change_type"] != "edited"]
    if len(names):
        st.dataframe(names[["change_type", "drug_name", "source_file", "link"]].rename(columns={
            "change_type": "Change", "drug_name": "Drug", "source_file": "Source file", "link": "FDA page"}),
            hide_index=True, width="stretch",
            column_config={"FDA page": st.column_config.LinkColumn(display_text="open")})
    app = g["application_number"].iloc[0]
    found = links.documents_for_srlc(docs[0], docs[1], app, g["supplement_date"].iloc[0])
    if found["letters"] or found["labels"]:
        st.markdown("**Documents behind this change:** "
                    + "  ·  ".join([f"approval letter `{f}`" for f in found["letters"]]
                                   + [f"label `{f}`" for f in found["labels"]])
                    + "  (open them in *Drug labels* / *Approval letters* → Library)")
    hist = all_df[(all_df["application_number"] == app) & (all_df["supplement_date"] != g["supplement_date"].iloc[0])]
    if len(hist):
        st.caption(f"Earlier / later label changes for application {app}")
        st.dataframe(hist.sort_values("supplement_dt", ascending=False).head(8)[["supplement_date", "drug_name", "period"]]
                     .rename(columns={"supplement_date": "Date", "drug_name": "Drug", "period": "Month"}),
                     hide_index=True, width="stretch")
    else:
        st.caption(f"No other label changes recorded for application {app}.")


# ---------- main --------------------------------------------------------------------

@st.cache_data(show_spinner=False)
def _docs_tables(version: tuple):
    return links.letters_table(), links.labels_table()


def render(all_df: pd.DataFrame):
    runs = runlog.load_runs(csv_src.PIPELINE)
    docs = _docs_tables(tuple((r["pipeline"], r["time"]) for r in runlog.load_runs()))
    if not runs:
        st.info("No ingest runs yet. Ingest a file in the Ingest tab and each run's work shows up here.")
        return

    rd = runs_df(runs, _files_label)
    gen = st.session_state.setdefault("dash_gen", 0)
    sel_id = st.session_state.get("dash_run")
    if sel_id not in set(rd["run_id"].dropna()):
        sel_id = None
    cur = rd[rd["run_id"] == sel_id].iloc[0] if sel_id else rd.iloc[-1]
    is_latest = cur["n"] == rd["n"].iloc[-1]
    rate = seconds_per_row(rd)

    # ---- 1. the CocoIndex story across runs (click a bar to inspect that run) ----
    st.subheader("What CocoIndex did on each run")
    st.caption("Each bar is one ingest run. Green is work CocoIndex actually did; grey is rows it recognised as "
               "unchanged and left alone. Click a bar to inspect that run.")
    clicked = runs_chart(rd, cur["run_id"] if isinstance(cur["run_id"], str) else None, f"dash_runs_{gen}")
    if clicked and clicked != st.session_state.get("dash_run"):
        st.session_state["dash_run"] = clicked
        st.rerun()

    # ---- 2. headline for the selected run ----
    when = cur["when"].strftime("%b %d, %H:%M")
    total_cost_note = ""
    saved = None
    if rate and cur["skipped"]:
        est_full = cur["total"] * rate
        saved = max(est_full - cur["seconds"], 0)
        total_cost_note = (f" A full re-ingest would have processed all {int(cur['total'])} rows "
                           f"(about {est_full:.0f}s at the observed {rate * 1000:.0f} ms/row); this run took {cur['seconds']:.1f}s.")
    pct = (100 * cur["skipped"] / cur["total"]) if cur["total"] else 0
    head = (f"**{cur['label']}** ({when}, {cur['files_label']}): CocoIndex processed **{int(cur['processed'])}** rows "
            f"and skipped **{int(cur['skipped'])}** unchanged ones ({pct:.0f}% reused).{total_cost_note}")
    a, b = st.columns([6, 1])
    a.markdown(head)
    if not is_latest and b.button("Latest run", key=f"dash_latest_{gen}"):
        st.session_state.pop("dash_run", None)
        st.session_state["dash_gen"] = gen + 1
        st.rerun()

    ch = csv_src.load_changes(cur["run_id"]) if isinstance(cur["run_id"], str) else None
    cc = cur["change_counts"] if isinstance(cur["change_counts"], dict) else {}
    k = st.columns(6)
    k[0].metric("Processed", int(cur["processed"]), help="New or edited rows: embedded and written")
    k[1].metric("Skipped", int(cur["skipped"]), help="Unchanged rows: no embedding, no write")
    k[2].metric("Removed", int(cur["deleted"]), help="Rows deleted because their source disappeared")
    k[3].metric("New products", cc.get("new_applications", "n/a"), help="Application numbers not seen before this run")
    k[4].metric("Renames", cc.get("renames", "n/a"))
    k[5].metric("Est. time saved", f"{saved:.0f}s" if saved is not None else "n/a",
                help="Estimate: rows x observed seconds per processed row, minus this run's time")

    if ch is None:
        st.warning("This run was made before row-level change tracking, so only counts are available. "
                   "Use *Reset & re-ingest* in the Ingest tab to rebuild the history with details.")
        return
    if ch.empty:
        st.success("No data changed in this run, so CocoIndex did no work: every row was already up to date.")
        return

    # ---- 3. what changed ----
    st.subheader("What changed in the data")
    focus = st.pills("Show", FOCUS, default="All changes", key=f"dash_focus_{gen}") or "All changes"
    base = ch
    if focus == "New products":
        base = ch[ch["is_new_application"]]
    elif focus == "Renames":
        base = ch[ch["is_rename"]]
    elif focus in ("Edited", "Removed"):
        base = ch[ch["change_type"] == focus.lower()]
    if base.empty:
        st.info(f"Nothing under '{focus}' in this run.")
        return
    base = base.assign(ingredient=base["active_ingredient"].replace("", MISSING))

    st.caption("Click bars to filter the list below. Shift-click selects several.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**By source month**")
        order = base.sort_values(["year", "month"])["period"].drop_duplicates().tolist()
        m = base.groupby(["period", "change_type"]).size().reset_index(name="changes")
        sel_period = hbar(m, "period", f"dash_month_{gen}", order=order)
    with c2:
        st.markdown("**Top ingredients**")
        top = base["ingredient"].value_counts().head(10).index
        i = base[base["ingredient"].isin(top)].groupby(["ingredient", "change_type"]).size().reset_index(name="changes")
        sel_ing = hbar(i, "ingredient", f"dash_ing_{gen}", horizontal=True)

    f = base
    chips = [f"Show: {focus}"] if focus != "All changes" else []
    if sel_period:
        f = f[f["period"].isin(sel_period)]
        chips.append("Month: " + ", ".join(sel_period))
    if sel_ing:
        f = f[f["ingredient"].isin(sel_ing)]
        chips.append("Ingredient: " + ", ".join(sel_ing))
    groups = _groups(f)
    x, y = st.columns([6, 1])
    x.markdown((("**Filters:** " + "  ·  ".join(f"`{c}`" for c in chips) + "  →  ") if chips else "")
               + f"**{len(f)}** changes in **{len(groups)}** product groups")
    if chips and y.button("Clear", key=f"dash_clear_{gen}"):
        st.session_state["dash_gen"] = gen + 1
        st.rerun()
    if not groups:
        st.info("No changes match these filters.")
        return

    st.caption("Click a product to see exactly what changed. Renamed and new products are listed first.")
    n_show = st.session_state.get(f"dash_n_{gen}", PAGE)
    for g in groups[:n_show]:
        with st.expander(_title(g)):
            _card(g, all_df, docs)
    if len(groups) > n_show and st.button(f"Show {min(PAGE, len(groups) - n_show)} more", key=f"dash_more_{gen}"):
        st.session_state[f"dash_n_{gen}"] = n_show + PAGE
        st.rerun()
