"""Self-updating demo: trigger a real-world event, watch every stage react, replay what changed in the graph.

Each event runs the real pipeline: the source's CocoIndex ingest (stages 1-2, vectors in Qdrant),
then the knowledge-graph sync (stages 3-4) that the post-ingest hook starts. Events only change which
files are ingested; files in data/ are never modified.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from backend import engine, runlog
from backend.config import LABELS_COLLECTION, LETTERS_COLLECTION, csv_dir, labels_dir, letters_dir
from backend.kg import sync
from backend.sources import documents as docs
from backend.sources import srlc_csv as csv_src
from backend.store import count_by
from ui.components import graphview
from ui.kg import data


def _plan():
    """What each event would do now: (key, title, icon, pipeline, files to ingest, what, help)."""
    csv_done = set(csv_src.ingested_file_counts())
    lab_done = set(count_by(LABELS_COLLECTION, "source_file"))
    let_done = set(count_by(LETTERS_COLLECTION, "source_file"))
    csvs, labs, lets = csv_src.list_sources(), docs.list_labels(), docs.list_letters()
    nxt = lambda files, done: next((p for p in files if p.name not in done), None)  # noqa: E731
    last = lambda files, done: next((p for p in reversed(files) if p.name in done), None)  # noqa: E731
    keep = lambda folder, done: [folder / f for f in sorted(done) if (folder / f).exists()]  # noqa: E731
    ev = []
    p = nxt(csvs, csv_done)
    ev.append(("csv_next", "Next SrLC month is published", ":material/calendar_month:", csv_src.PIPE,
               p and keep(csv_dir(), csv_done | {p.name}), p and csv_src.parse_file_period(p)[0],
               "New safety-labeling change rows: new drugs, ingredients, applications and changes appear"))
    p = nxt(lets, let_done)
    ev.append(("letter_next", "An approval letter arrives", ":material/mail:", docs.LETTER_PIPE,
               p and keep(letters_dir(), let_done | {p.name}), p and p.name,
               "Links a supplement to its letter and to the SrLC change signed the same day"))
    p = nxt(labs, lab_done)
    ev.append(("label_next", "A new label version arrives", ":material/description:", docs.LABEL_PIPE,
               p and keep(labels_dir(), lab_done | {p.name}), p and p.name,
               "A new LabelVersion with its sections; sections are compared with the previous version"))
    p = last(labs, lab_done)
    ev.append(("label_withdraw", "A label version is withdrawn", ":material/undo:", docs.LABEL_PIPE,
               p and keep(labels_dir(), lab_done - {p.name}), p and p.name,
               "CocoIndex deletes its chunks; the graph drops the version, its sections and relationships"))
    p = last(csvs, csv_done)
    ev.append(("csv_withdraw", "An SrLC month is withdrawn", ":material/event_busy:", csv_src.PIPE,
               p and keep(csv_dir(), csv_done - {p.name}), p and csv_src.parse_file_period(p)[0],
               "Rows of that month go; entities only that month mentioned go with them"))
    return ev


def _fire(title: str, pipe, files) -> None:
    n_runs = len(data.kg_runs())
    with st.status(f"{title}…", expanded=True) as s:
        if pipe is not None:
            s.write(f"**Stages 1-2 · {pipe.title}:** CocoIndex ingest of {len(files)} file(s) into Qdrant")
            res = engine.run_pipeline(pipe, files)
            s.write(f"added {res.added} · updated {res.updated} · unchanged {res.unchanged} · deleted {res.deleted}")
            st.session_state["kg_story_ingest"] = {"title": pipe.title, "added": res.added, "updated": res.updated,
                                                   "unchanged": res.unchanged, "deleted": res.deleted,
                                                   "seconds": res.seconds}
            for n in res.notes:
                s.write(n)
        else:
            st.session_state["kg_story_ingest"] = None
        if len(data.kg_runs()) == n_runs:  # auto-sync is off (or failed): sync explicitly
            s.write("**Stages 3-4:** resolving entities and syncing FalkorDB")
            sync.run_sync(trigger=f"demo: {title.lower()}")
        s.update(label=f"{title}: done", state="complete")
    runs = data.kg_runs()
    st.session_state["kg_story_event"] = title
    st.session_state["kg_sel_run"] = runs[-1]["run_id"]
    data.refresh()


def _story(run: dict) -> None:
    """The four slide stages, with the numbers of the last event."""
    ing = st.session_state.get("kg_story_ingest")
    cc = run["change_counts"]
    inp = cc.get("inputs", {})
    cols = st.columns(4)
    with cols[0].container(border=True):
        st.markdown(":blue-badge[01] **Sources**")
        st.markdown(st.session_state.get("kg_story_event", run.get("trigger", "")))
    with cols[1].container(border=True):
        st.markdown(":blue-badge[02] **Extract**")
        if ing:
            st.markdown(f"{ing['title']}: **{ing['added']}** added, **{ing['updated']}** updated, "
                        f"**{ing['deleted']}** deleted, {ing['unchanged']} unchanged (not re-embedded)")
        else:
            st.markdown("No ingest: the stores were not touched")
    with cols[2].container(border=True):
        st.markdown(":green-badge[03] **Resolve**")
        st.markdown(f"{inp.get('srlc_rows', 0)} SrLC rows, {inp.get('label_chunks', 0)} label and "
                    f"{inp.get('letter_chunks', 0)} letter chunks → **{cc['nodes_total']}** entities, "
                    f"**{cc['edges_total']}** relationships")
    with cols[3].container(border=True):
        st.markdown(":orange-badge[04] **Graph & serve**")
        st.markdown(f":green[+{cc['nodes_added']}] :orange[~{cc['nodes_edited']}] :red[−{cc['nodes_removed']}] nodes, "
                    f":green[+{cc['edges_added']}] :red[−{cc['edges_removed']}] relationships. CocoIndex skipped "
                    f"**{run['unchanged']}** unchanged entities ({run['seconds']}s)")


def _timeline(runs: list[dict], sel: str | None) -> None:
    df = pd.DataFrame([{"run": f"Sync {i + 1}", "nodes": r["change_counts"]["nodes_total"],
                        "edges": r["change_counts"]["edges_total"],
                        "changed": r["change_counts"]["nodes_added"] + r["change_counts"]["nodes_edited"]
                        + r["change_counts"]["nodes_removed"], "trigger": r.get("trigger", ""), "id": r["run_id"]}
                       for i, r in enumerate(runs)])
    fig = go.Figure()
    fig.add_scatter(x=df["run"], y=df["nodes"], name="nodes", mode="lines+markers", line_color="#00558c",
                    customdata=df["trigger"], hovertemplate="%{x}: %{y} nodes<br>%{customdata}<extra></extra>")
    fig.add_scatter(x=df["run"], y=df["edges"], name="relationships", mode="lines+markers", line_color="#f37021")
    fig.add_bar(x=df["run"], y=df["changed"], name="nodes changed in the sync", marker_color="#3c9a48", opacity=0.5)
    if sel in set(df["id"]):
        fig.add_vline(x=df.index[df["id"] == sel][0], line_dash="dot", line_color="#90a4ae")
    fig.update_layout(height=230, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=1.2, x=0),
                      xaxis=dict(type="category"))
    st.plotly_chart(fig, width="stretch", key="kg_timeline")


def _changes_table(run: dict) -> None:
    rows = []
    for c in runlog.load_changes_raw(run["run_id"]) or []:
        if c["kind"] == "node":
            fields = ", ".join(k for k in c.get("diff", {}) if k != "label")
            rows.append({"Change": c["change_type"], "What": c["label"], "Entity": c["caption"], "id": c["id"],
                         "Fields changed": fields})
        else:
            rows.append({"Change": c["change_type"], "What": c["type"], "Entity": f"{c['src']} → {c['dst']}",
                         "id": "", "Fields changed": ""})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=260)
    else:
        st.success("Nothing changed: every entity was skipped by CocoIndex and nothing was written to FalkorDB.")


def render(nodes: dict, edges: set) -> None:
    st.markdown("Trigger an event and watch the graph update itself. Each button runs the real pipeline: the "
                "source's CocoIndex ingest (vectors), then the graph sync. Only the entities whose inputs changed "
                "are rewritten. The files in `data/` are never modified.")
    plan = _plan()
    cols = st.columns(3)
    for i, (key, title, icon, pipe, files, what, hlp) in enumerate(plan):
        with cols[i % 3]:
            label = f"{title}" + (f": {what}" if what else "")
            if st.button(label, icon=icon, key=f"kg_ev_{key}", disabled=files is None, help=hlp, width="stretch"):
                _fire(title, pipe, files)
                st.rerun()
    with cols[(len(plan)) % 3]:
        if st.button("Re-sync (nothing changed)", icon=":material/sync:", key="kg_ev_resync", width="stretch",
                     help="Shows incrementality: CocoIndex skips every entity and writes nothing"):
            _fire("Re-sync with nothing changed", None, None)
            st.rerun()
    if any(files is None for *_, files, _, _ in plan):
        st.caption("A disabled event has nothing left to do (e.g. every label is already ingested). "
                   "Withdraw one first, or reset a source in the Ingest section to replay from the start.")

    runs = data.kg_runs()
    if not runs:
        st.info("No graph sync yet. Trigger an event above (or *Sync now* in Sync & history).")
        return
    st.divider()
    ids = [r["run_id"] for r in runs]
    sel = st.session_state.get("kg_sel_run")
    sel = sel if sel in ids else ids[-1]
    pick = st.selectbox("Graph sync", ids[::-1], index=ids[::-1].index(sel), key="kg_sel_box",
                        format_func=lambda i: (lambda n, r: f"Sync {n} · {r['time'].replace('T', ' ')} · "
                                               f"{r.get('trigger', '')} · {sync.summary_counts(r['change_counts'])}")(
                            ids.index(i) + 1, runs[ids.index(i)]))
    st.session_state["kg_sel_run"] = pick
    run = runs[ids.index(pick)]
    if pick == ids[-1]:
        _story(run)
    vn, ve, note = data.run_diff_view(run, nodes, edges)
    if vn:
        st.markdown("**What this sync changed in the graph.** Press *Replay* to watch it: it starts from the graph "
                    "before the sync, removes what went, adds what came. Dimmed nodes are unchanged context.")
        graphview.render(vn, ve, height=600, replay=True)
        if note:
            st.caption(note)
    _changes_table(run)
    st.markdown("**Graph over time**")
    _timeline(runs, pick)
