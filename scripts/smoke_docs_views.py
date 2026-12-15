"""Check the Use views for PDFs against scratch-ingested data: version compare, library, passage search."""
import os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="srlc_views_"))
os.environ["SRLC_STATE_DIR"] = str(tmp / "state")
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
sys.path.insert(0, str(ROOT / "src"))

from backend import engine, links
from backend.pipeline import get
from backend.sources import documents as d
from backend.sources import srlc_csv  # noqa: F401
from backend.runtime import embed_query, get_client
from streamlit.testing.v1 import AppTest

for name, files in (("srlc_labels", d.list_labels()), ("srlc_letters", d.list_letters())):
    engine.run_pipeline(get(name), files)

ok = True
def check(c, msg):
    global ok
    ok &= bool(c); print(("PASS " if c else "FAIL ") + msg)

vers = links.label_versions("020220")
print(vers[["file", "doc_date", "date_source"]].to_string())
check(list(vers["supplement"]) == ["S-036", "S-052", "S-056", "S-054"], "version order 036, 052, 056, 054")

at = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=300)
at.session_state["nav_section"] = "Use"; at.session_state["nav_source"] = "Drug labels"
at.run()
check(not at.exception, "version compare renders by default")
names = [o for o in at.selectbox(key="cmp_a").options]
print(names)
a = next(n for n in names if "s052" in n)
b = next(n for n in names if "s056" in n)
at.selectbox(key="cmp_a").set_value(a); at.selectbox(key="cmp_b").set_value(b); at.run()
check(not at.exception, "compare s052 -> s056 renders")
m = {x.label: x.value for x in at.metric}
print({k: m[k] for k in ("Sections changed", "Sections added", "Sections removed", "Unchanged") if k in m})
check(int(m["Sections changed"]) + int(m["Sections added"]) + int(m["Sections removed"]) > 0, "s052 -> s056 has differences")
sec = at.selectbox(key="cmp_section")
print("section options:", sec.options[:6])
for s in sec.options[:3]:
    sec.set_value(s.split("  [")[0] if False else sec.options[0])
at.run(); check(not at.exception, "section diff renders")

# every section selectable without exceptions
for o in at.selectbox(key="cmp_section").options:
    at.selectbox(key="cmp_section").set_value(o).run()
    if at.exception:
        check(False, f"section {o}: {at.exception[0].value}"); break
else:
    check(True, "all section diffs render")

# passage search
at2 = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=300)
at2.session_state["nav_section"] = "Use"; at2.session_state["nav_source"] = "Drug labels"
at2.run()
at2.text_input(key="ps_q_labels").set_value("thyroid dysfunction in pediatric patients").run()
check(not at2.exception, "passage search renders")
print([e.label for e in at2.expander][:3])
at2.toggle[0].set_value(True).run()
check(not at2.exception, "page preview with highlight renders")

# library row selection can't be simulated; render the preview helper directly
from ui.use import library
t, v = library._table("labels"); print(v.to_string(max_colwidth=30))
t, v = library._table("letters"); print(v.to_string(max_colwidth=30))
shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "FAILED"); sys.exit(0 if ok else 1)
