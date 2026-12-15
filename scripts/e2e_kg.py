"""End to end for the knowledge graph (blueprint stage 4) on scratch copies; data/ and state/ are untouched.

    python scripts/e2e_kg.py            # in-memory FalkorDB stand-in (no server needed)
    python scripts/e2e_kg.py --server   # a real FalkorDB at FALKORDB_URL, graph 'e2e_kg' (it is reset)

Scenario: ingest one SrLC month (auto-sync builds the graph) -> letters -> two label versions ->
re-sync with nothing changed -> next SrLC month -> withdraw a label version -> reset. After every step
the graph in the store must equal what entity resolution says it should be (no stale nodes or edges).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")
SERVER = "--server" in sys.argv
tmp = Path(tempfile.mkdtemp(prefix="srlc_kg_"))
(tmp / "csv").mkdir()
for m in ("Apr-2023", "May-2023"):
    shutil.copy(ROOT / "data" / "drug_safety" / f"Drug Safety-related Labeling Changes (SrLC)-{m}.csv", tmp / "csv")
shutil.copytree(ROOT / "data" / "drug_label", tmp / "docs")
os.environ.update(SRLC_ENABLE_KG="1", SRLC_STATE_DIR=str(tmp / "state"), SRLC_CSV_DIR=str(tmp / "csv"), SRLC_DOCS_DIR=str(tmp / "docs"),
                  HF_HUB_DISABLE_SYMLINKS_WARNING="1")
if SERVER:
    os.environ["FALKORDB_GRAPH"] = "e2e_kg"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from backend import engine, runlog  # noqa: E402
from backend.kg import graphdb, resolve, sync  # noqa: E402
from backend.sources import documents as d  # noqa: E402
from backend.sources import srlc_csv as c  # noqa: E402

if not SERVER:
    import kg_fake  # noqa: E402
    store = kg_fake.install()

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print("PASS" if cond else "FAIL", name, detail)


def last_kg():
    return runlog.load_runs("kg")[-1]


def consistent(step):
    """The graph in FalkorDB == the graph resolution derives from the stores (ignoring vectors)."""
    want, _ = sync.load_graph()
    nodes, edges = graphdb.backend().snapshot()
    want_nodes = {k: {a: b for a, b in v.items() if a != "embedding"} for k, v in want.nodes.items()}
    missing = set(want_nodes) - set(nodes)
    extra = set(nodes) - set(want_nodes)
    differ = [k for k in set(nodes) & set(want_nodes) if nodes[k] != want_nodes[k]]
    check(f"{step}: nodes match resolution", not missing and not extra and not differ,
          f"(missing {len(missing)}, stale {len(extra)}, differing {len(differ)} {differ[:2]})")
    check(f"{step}: relationships match resolution", edges == want.edges,
          f"(missing {len(want.edges - edges)}, stale {len(edges - want.edges)})")
    return nodes, edges


csvs = c.list_sources()
labels = d.list_labels()
letters = d.list_letters()

# 1. first SrLC month: the post-ingest hook builds the graph
res = engine.run_pipeline(c.PIPE, csvs[:1])
check("auto-sync note on the ingest result", any("Knowledge graph updated" in n for n in res.notes), res.notes)
r = last_kg()
check("kg run recorded with trigger", r["trigger"].startswith("auto: after SrLC"), r["trigger"])
nodes, edges = consistent("SrLC Apr-2023")
check("Ultravist product present", "drug:ULTRAVIST 150" in nodes)
check("ingredient resolved (brand -> generic)", ("HAS_INGREDIENT", "drug:ULTRAVIST 150", "ing:IOPROMIDE") in edges)
check("SrLC change -> drug", ("CHANGED", "chg:020220|04/25/2023", "drug:ULTRAVIST 150") in edges)
first_nodes = r["change_counts"]["nodes_total"]

# 2. approval letters
engine.run_pipeline(d.LETTER_PIPE, letters)
r = last_kg()
nodes, edges = consistent("letters")
check("CocoIndex skipped the unchanged SrLC entities", r["unchanged"] >= first_nodes - 5,
      f"(unchanged {r['unchanged']}, srlc entities {first_nodes})")
check("letter nodes added", r["change_counts"]["by_label"].get("Letter", {}).get("added") == len(letters),
      r["change_counts"]["by_label"].get("Letter"))
check("letter -> supplement", any(e[0] == "APPROVES" for e in edges))
check("letter text has a vector", len(getattr(graphdb.backend(), "vectors", {"x": 1})) > 0)

# 3. two label versions
engine.run_pipeline(d.LABEL_PIPE, labels[:2])
r = last_kg()
nodes, edges = consistent("two label versions")
lv = sorted((n for n in nodes.values() if n["label"] == "LabelVersion"), key=lambda n: n["version_no"])
check("two label versions", len(lv) == 2, [n["id"] for n in lv])
check("NEXT_VERSION links them", ("NEXT_VERSION", lv[0]["id"], lv[1]["id"]) in edges)
check("drug -> label version", ("HAS_LABEL_VERSION", "drug:ULTRAVIST 150", lv[0]["id"]) in edges)
secs = [n for n in nodes.values() if n["label"] == "Section" and n.get("doc") == lv[1]["file"]]
check("sections compared to the previous version",
      {s["status"] for s in secs} & {"changed", "new"} and "unchanged" in {s["status"] for s in secs},
      sorted({s["status"] for s in secs}))
check("label dated by its letter", lv[1]["date_source"] == "letter", lv[1].get("date_source"))
evid = [e for e in edges if e[0] == "EVIDENCED_BY"]
check("SrLC change evidenced by a letter (date match)", len(evid) > 0, evid[:2])

# 4. nothing changed: the sync writes nothing
res = sync.run_sync(trigger="manual")
cc = res.counts
check("re-sync: no node/edge changes", cc["nodes_added"] == cc["nodes_edited"] == cc["nodes_removed"]
      == cc["edges_added"] == cc["edges_removed"] == 0, cc)
check("re-sync: every entity skipped by CocoIndex", res.added == res.updated == res.deleted == 0
      and res.unchanged == cc["nodes_total"], (res.added, res.updated, res.unchanged))
if not SERVER:
    w = store.writes
    sync.run_sync()
    check("re-sync: zero writes to FalkorDB", store.writes == w, store.writes - w)

# 5. next SrLC month
engine.run_pipeline(c.PIPE, csvs[:2])
r = last_kg()
consistent("SrLC May-2023")
check("only new entities written", r["added"] > 0 and r["unchanged"] > r["added"], (r["added"], r["unchanged"]))
check("May-2023 Ultravist change", "chg:020220|05/25/2023" in graphdb.backend().snapshot()[0])

# 6. withdraw the newest label version
gone = labels[1].name
engine.run_pipeline(d.LABEL_PIPE, labels[:1])
r = last_kg()
nodes, edges = consistent("label withdrawn")
check("label version removed", f"label:{gone}" not in nodes)
check("its sections removed", not any(n.get("doc") == gone for n in nodes.values()))
check("no relationship left pointing at it", not any(gone in s or gone in t for _, s, t in edges))
check("change log lists the removal", any(ch.get("id") == f"label:{gone}" and ch["change_type"] == "removed"
                                          for ch in runlog.load_changes_raw(r["run_id"])))

# 7. auto-sync off: ingest does not touch the graph
sync.set_auto_sync(False)
n_runs = len(runlog.load_runs("kg"))
engine.run_pipeline(d.LABEL_PIPE, labels[:2])
check("auto-sync off: no graph run", len(runlog.load_runs("kg")) == n_runs)
sync.set_auto_sync(True)

# 8. reset
sync.reset()
check("reset empties the graph", graphdb.backend().snapshot() == ({}, set()))
check("reset clears the graph history", runlog.load_runs("kg") == [])

# resolution unit checks
check("norm_app", resolve.norm_app("20-220") == resolve.norm_app("20220") == "020220")
check("brand", resolve.brand("ULTRAVIST 300 IN PLASTIC CONTAINER") == resolve.brand("ULTRAVIST (PHARMACY BULK)")
      == "ULTRAVIST")
row = dict(application_type="NDA", database_updated="01/02/2024", link="x", period="Jan-2024")
g = resolve.build_graph([
    {**row, "drug_name": "OLDNAME", "active_ingredient": "FOO; BAR", "application_number": "1", "supplement_date": "01/01/2023"},
    {**row, "drug_name": "NEWNAME", "active_ingredient": "", "application_number": "1", "supplement_date": "01/01/2024"},
], [], [])
check("rename detected", ("RENAMED_TO", "drug:OLDNAME", "drug:NEWNAME") in g.edges)
check("combination ingredients split", {("HAS_INGREDIENT", "drug:OLDNAME", "ing:FOO"),
                                        ("HAS_INGREDIENT", "drug:OLDNAME", "ing:BAR")} <= g.edges)
check("missing ingredient inherited", g.nodes["drug:NEWNAME"].get("ingredient_inferred")
      and ("HAS_INGREDIENT", "drug:NEWNAME", "ing:FOO") in g.edges)

print("ALL PASS" if ok else "SOME CHECKS FAILED", "| scratch:", tmp)
sys.exit(0 if ok else 1)
