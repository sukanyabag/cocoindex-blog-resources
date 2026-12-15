"""Upload section checks on scratch state + uploads folder: validate, ingest, new version, compare, delete, UI render."""
import os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="srlc_upl_"))
os.environ["SRLC_STATE_DIR"] = str(tmp / "state")
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
sys.path.insert(0, str(ROOT / "src"))

import pymupdf
from backend import compare, engine, runlog
from backend.config import uploads_dir
from backend.sources import uploads

LOREM = ("The committee reviewed the {t} procedure and recorded observations about {t} handling, storage temperature, "
         "documentation and follow up for every site that participated in the programme during the reporting period. ")


def para(topic, n=2):
    return (LOREM.format(t=topic) * n).strip()


def make_pdf(sections, headings=True) -> bytes:
    doc = pymupdf.open()
    page, y = doc.new_page(), 60
    for head, paras in sections:
        items = ([(head, 16)] if headings else []) + [(p, 11) for p in paras]
        for text, size in items:
            h = (len(text) / 85 + 1) * (size + 4) + 8
            if y + h > 780:
                page, y = doc.new_page(), 60
            page.insert_textbox(pymupdf.Rect(50, y, 545, y + h), text, fontsize=size, fontname="helv")
            y += h + 6
    data = doc.tobytes(); doc.close()
    return data


V1 = [("1. Introduction", [para("intake"), para("labelling")]),
      ("2. Storage", [para("cold chain"), para("ambient")]),
      ("3. Reporting", [para("incident"), para("audit")])]
V2 = [("1. Introduction", [para("intake"), para("labelling")]),
      ("2. Storage", [para("cold chain").replace("temperature", "humidity"), para("ambient")]),  # edited
      ("3. Reporting", [para("incident"), para("audit"), para("new regulatory")])]  # added
V2[0] = ("1. Introduction", [para("intake")])  # removed one paragraph

ok = True
def check(c, msg, extra=""):
    global ok
    ok &= bool(c); print(("PASS " if c else "FAIL ") + msg, extra)

blank = pymupdf.open(); blank.new_page(); blank_bytes = blank.tobytes()
check(uploads.save_upload("notes.txt", b"hello").status == "rejected", "non-PDF rejected")
check(uploads.save_upload("blank.pdf", blank_bytes).status == "rejected", "text-less PDF rejected")
check(uploads.safe_name("../../evil name?.pdf") == "evil name_.pdf", "file name sanitised", uploads.safe_name("../../evil name?.pdf"))
check(uploads.save_upload("policy.pdf", make_pdf(V1)).status == "new", "v1 saved as new")
check(list(uploads_dir().glob("*.pdf")) == [uploads_dir() / "policy.pdf"], "only valid file stored")

r = engine.run_pipeline(uploads.PIPE, uploads.list_uploads())
meta = uploads.quick_meta(uploads.list_uploads()[0])
print(meta)
check(r.added == meta["chunks"] > 0 and r.failed == 0, "first ingest adds all chunks", f"{r.added}/{meta['chunks']}")
check(meta["sections"] == 4 or meta["sections"] == 3, "headings detected", meta["sections"])

check(uploads.save_upload("policy.pdf", make_pdf(V1)).status == "same", "identical re-upload detected")
r = engine.run_pipeline(uploads.PIPE, uploads.list_uploads())
check(r.added == r.updated == r.deleted == 0 and r.unchanged == meta["chunks"], "re-run: nothing processed", str(r.unchanged))

check(uploads.save_upload("policy.pdf", make_pdf(V2)).status == "replaced", "new version replaces, old kept")
check(len(uploads.list_history("policy.pdf")) == 1, "old version in history")
r = engine.run_pipeline(uploads.PIPE, uploads.list_uploads())
print(r)
check(r.unchanged > 0 and (r.updated + r.added + r.deleted) >= 1, "v2: some chunks processed, rest skipped",
      f"added {r.added} updated {r.updated} deleted {r.deleted} unchanged {r.unchanged}")
runs = runlog.load_runs("uploads")
ch = runlog.load_changes_raw(runs[-1]["run_id"])
check(ch and any(c["change_type"] == "edited" and "text" in c["diff"] for c in ch), "change log has before/after text",
      [c["change_type"] for c in ch])

cmp = compare.compare_pdfs(uploads.list_history("policy.pdf")[0], uploads.list_uploads()[0])
kinds = sorted(c.kind for c in cmp.changes)
print(kinds)
check(kinds == ["added", "changed", "removed"], "compare: 1 added, 1 changed, 1 removed")

flat = make_pdf([("", [para("alpha"), para("beta", 3), para("gamma")])], headings=False)
check(uploads.save_upload("flat.pdf", flat).status == "new", "headingless PDF accepted")
r = engine.run_pipeline(uploads.PIPE, uploads.list_uploads())
check(r.failed == 0 and not r.errors, "headingless ingest ok", str(uploads.quick_meta(uploads_dir() / "flat.pdf")))

# UI
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=300)
at.session_state["nav_section"] = "Upload"; at.run()
check(not at.exception, "Upload section renders", at.exception and at.exception[0].value)
print([t.label for t in at.tabs], [(m.label, m.value) for m in at.metric][:8])
opts = at.selectbox(key="uc_a").options; print(opts)
check(any("version 1" in o for o in opts), "compare lists the earlier version")
at.selectbox(key="uc_a").set_value(opts[0]).run()
check(not at.exception, "compare renders")

at.session_state["uploads_run"] = runs[-1]["run_id"]; at.run()
check(not at.exception, "What changed renders for the v2 run")
labels = [e.label for e in at.expander]
check(any("Edited" in l and "policy.pdf" in l for l in labels), "policy.pdf listed as Edited document", labels[:3])
at.text_input(key="ps_q_uploads").set_value("storage humidity").run()
check(not at.exception, "passage search over uploads renders")

uploads.delete_upload("flat.pdf")
r = engine.run_pipeline(uploads.PIPE, uploads.list_uploads())
check(r.deleted > 0, "delete + sync removes chunks", r.deleted)
check("flat.pdf" not in uploads.ingested_chunks(), "no chunks left for deleted file")
for s in ("Ingest", "Use"):
    for src in ("SrLC changes", "Drug labels", "Approval letters"):
        a = AppTest.from_file(str(ROOT / "src" / "app.py"), default_timeout=300)
        a.session_state["nav_section"] = s; a.session_state["nav_source"] = src; a.run()
        check(not a.exception, f"{s}/{src} still renders")
shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "FAILED"); sys.exit(0 if ok else 1)
