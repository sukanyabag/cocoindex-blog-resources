"""UI smoke test: render every page of the app (Streamlit AppTest) against a COPY of state/.

Usage: python scripts/smoke_ui.py [--empty] [--ingest-docs] [state_dir]
  --empty        start from an empty state (no data at all)
  --ingest-docs  first ingest all label/letter PDFs into the scratch state, then render every page
The live state/ is never opened (a scratch copy is used).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
args = [a for a in sys.argv[1:] if not a.startswith("--")]
empty, ingest_docs = "--empty" in sys.argv, "--ingest-docs" in sys.argv
src = Path(args[0]) if args else ROOT / "state"
tmp = Path(tempfile.mkdtemp(prefix="srlc_smoke_"))
state = tmp / "state"
if src.exists() and not empty:
    shutil.copytree(src, state, ignore=shutil.ignore_patterns("*.lock"))  # the running app holds the Qdrant lock
os.environ["SRLC_STATE_DIR"] = str(state)
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
sys.path.insert(0, str(ROOT / "src"))

from streamlit.testing.v1 import AppTest  # noqa: E402

if ingest_docs:
    from backend import engine
    from backend.pipeline import get
    from backend.sources import documents as d
    from backend.sources import srlc_csv  # noqa: F401
    for name, files in (("srlc_labels", d.list_labels()), ("srlc_letters", d.list_letters())):
        r = engine.run_pipeline(get(name), files)
        print(f"ingested {name}: added {r.added} failed {r.failed} errors {r.errors}")

failed = False
for section, source in [(s, src) for s in ("Ingest", "Use") for src in ("SrLC changes", "Drug labels", "Approval letters")] + [("Upload", "")]:
    if True:
        at = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=300)
        at.session_state["nav_section"] = section
        at.session_state["nav_source"] = source
        at.run()
        exc = [e.value for e in at.exception]
        failed |= bool(exc)
        print(f"[{section} / {source}] exceptions={exc} tabs={[t.label for t in at.tabs]} "
              f"metrics={[(m.label, m.value) for m in at.metric][:6]} dataframes={len(at.dataframe)} "
              f"editors={len(at.get('arrow_data_frame'))}")
shutil.rmtree(tmp, ignore_errors=True)
print("SMOKE FAILED" if failed else "SMOKE OK")
sys.exit(1 if failed else 0)
