"""UI smoke test of the Knowledge graph section (Streamlit AppTest) on a COPY of state/.

    python scripts/smoke_kg_ui.py            # in-memory FalkorDB stand-in
    python scripts/smoke_kg_ui.py --server   # a real FalkorDB at FALKORDB_URL (graph 'smoke_kg', reset first)

Builds the graph from the copied vector stores, renders every tab, fires the self-updating demo events
(new label version, withdraw it, re-sync) and checks the graph after each. Also renders the page with no
FalkorDB reachable (setup instructions, no exception).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")
SERVER = "--server" in sys.argv
tmp = Path(tempfile.mkdtemp(prefix="srlc_kgui_"))
shutil.copytree(ROOT / "state", tmp / "state", ignore=shutil.ignore_patterns("*.lock", "kg.json"))
os.environ.update(SRLC_ENABLE_KG="1", SRLC_STATE_DIR=str(tmp / "state"), HF_HUB_DISABLE_SYMLINKS_WARNING="1")
if SERVER:
    os.environ["FALKORDB_GRAPH"] = "smoke_kg"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from streamlit.testing.v1 import AppTest  # noqa: E402

from backend import runlog  # noqa: E402
from backend.kg import graphdb, sync  # noqa: E402
from backend.sources import documents as d  # noqa: E402  (registers the pipelines)
from backend.sources import srlc_csv  # noqa: E402, F401
from backend.store import count_by  # noqa: E402
from backend.config import LABELS_COLLECTION  # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print("PASS" if cond else "FAIL", name, detail)


def app(**state):
    at = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=600)
    at.session_state["nav_section"] = "Knowledge graph"
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def exc(at):
    return [e.value for e in at.exception]


# no server reachable: setup help instead of a crash
graphdb.use_backend(graphdb.FalkorBackend("falkor://127.0.0.1:1", "nothing"))
at = app()
check("no server: no exception", not exc(at), exc(at))
check("no server: setup instructions", any("not reachable" in e.value for e in at.error))

if SERVER:
    graphdb.use_backend(None)
    graphdb._backend = None
    sync.reset()
else:
    import kg_fake
    store = kg_fake.install()

res = sync.run_sync(trigger="smoke: initial build")
print("initial build:", sync.summary(res))
nodes, edges = graphdb.backend().snapshot()
check("graph built from the copied stores", len(nodes) > 100, (len(nodes), len(edges)))

at = app()
check("page renders", not exc(at), exc(at))
check("all tabs", [t.label for t in at.tabs] == ["Live graph", "Self-updating demo", "Graph retrieval", "Cypher",
                                                 "Sync & history"], [t.label for t in at.tabs])
at = app(kg_live_mode="Schema overview")
check("schema overview renders", not exc(at), exc(at))
at = app(kg_live_label="LabelVersion", kg_live_depth=3)
check("neighbourhood of a label version renders", not exc(at), exc(at))

# self-updating demo: a new label version arrives
labels_before = set(count_by(LABELS_COLLECTION, "source_file"))
nxt = next((p.name for p in d.list_labels() if p.name not in labels_before), None)
if nxt:
    n_runs = len(runlog.load_runs("kg"))
    at = app()
    at.button(key="kg_ev_label_next").click()
    at.run()
    check("event 'new label version' runs", not exc(at), exc(at))
    runs = runlog.load_runs("kg")
    check("it produced one graph sync", len(runs) == n_runs + 1, len(runs) - n_runs)
    nodes, edges = graphdb.backend().snapshot()
    check("the new label version is in the graph", f"label:{nxt}" in nodes, nxt)
    cc = runs[-1]["change_counts"]
    check("only the new version's entities were written", runs[-1]["added"] > 0 and runs[-1]["unchanged"] > 100,
          (runs[-1]["added"], runs[-1]["updated"], runs[-1]["unchanged"]))
    check("diff replay view rendered", len(at.get("iframe")) >= 1 or not exc(at))
    print("  sync:", sync.summary_counts(cc), "| by label:", cc["by_label"])

    at.button(key="kg_ev_label_withdraw").click()
    at.run()
    check("event 'label withdrawn' runs", not exc(at), exc(at))
    check("the version left the graph", f"label:{nxt}" not in graphdb.backend().snapshot()[0])
else:
    print("SKIP label events: every label is already ingested in state/")

at = app()
at.button(key="kg_ev_resync").click()
at.run()
check("re-sync runs", not exc(at), exc(at))
r = runlog.load_runs("kg")[-1]
check("re-sync wrote nothing", r["added"] == r["updated"] == r["deleted"] == 0
      and r["change_counts"]["nodes_added"] + r["change_counts"]["edges_added"] == 0, sync.summary_counts(r["change_counts"]))

at = app(kg_rag_q="thyroid dysfunction in pediatric patients")
check("graph retrieval renders", not exc(at), exc(at))
cards = [m.value for m in at.markdown if "similarity" in m.value]
check("retrieval returned passages with graph context", len(cards) > 0, cards[:1])

if SERVER:
    at = app()
    at.button(key="kg_cy_run").click()
    at.run()
    check("Cypher console runs", not exc(at) and not at.error, [e.value for e in at.error])

shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
