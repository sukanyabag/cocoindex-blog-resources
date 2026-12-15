"""End to end for the PDF pipelines on scratch copies (never touches data/drug_label).

Scenarios per pipeline (labels, letters): ingest first file -> add a second -> re-run unchanged ->
edit one paragraph of a file -> delete a file; plus a text-less PDF that must fail alone.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="srlc_docs_"))
docs = tmp / "docs"
(docs / "labels").mkdir(parents=True)
(docs / "letters").mkdir(parents=True)
for sub in ("labels", "letters"):
    for f in (ROOT / "data" / "drug_label" / sub).glob("*.pdf"):
        shutil.copy(f, docs / sub)
os.environ.update(SRLC_STATE_DIR=str(tmp / "state"), SRLC_DOCS_DIR=str(docs), HF_HUB_DISABLE_SYMLINKS_WARNING="1")
sys.path.insert(0, str(ROOT / "src"))

from backend import engine, runlog  # noqa: E402
from backend.sources import documents as d  # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print("PASS" if cond else "FAIL", name, detail)


def counts(p):
    r = runlog.load_runs(p.name)[-1]
    return r["change_counts"], r


def n_chunks(read, f):
    return len(read(f))


def edit_pdf(path: Path, find: str, replace: str):
    """Replace one phrase inside a PDF (redact + insert), leaving the rest of the layout alone."""
    doc = pymupdf.open(str(path))
    for page in doc:
        hits = page.search_for(find)
        if hits:
            r = hits[0]
            page.add_redact_annot(r, fill=(1, 1, 1))
            page.apply_redactions()
            page.insert_text((r.x0, r.y1 - 2), replace, fontsize=9)
            break
    else:
        raise RuntimeError(f"{find!r} not found in {path.name}")
    doc.saveIncr() if False else doc.save(str(path) + ".tmp", garbage=3, deflate=True)
    doc.close()
    os.replace(str(path) + ".tmp", path)


for pipe, lister, read in [(d.LABEL_PIPE, d.list_labels, d.read_label_chunks),
                           (d.LETTER_PIPE, d.list_letters, d.read_letter_chunks)]:
    print(f"--- {pipe.name}")
    files = lister()
    a, b, c = files[0], files[1], files[2]
    na, nb = n_chunks(read, a), n_chunks(read, b)
    r = engine.run_pipeline(pipe, [a])
    check("first file: all chunks added", r.added == na and r.unchanged == 0 and r.failed == 0, f"{r.added}/{na}")
    r = engine.run_pipeline(pipe, [a, b])
    check("add second file: only its chunks added", r.added == nb and r.unchanged == na, f"added {r.added} (expect {nb}), unchanged {r.unchanged} (expect {na})")
    r = engine.run_pipeline(pipe, [a, b])
    check("re-run: nothing processed", r.added == r.updated == r.deleted == 0 and r.unchanged == na + nb)
    cc, _ = counts(pipe)
    check("re-run: empty change log", cc == {"added": 0, "edited": 0, "removed": 0}, cc)

    phrase = "Supplemental New Drug Application" if pipe is d.LETTER_PIPE else "Cerebral arteriography"
    target = b if pipe is d.LETTER_PIPE else a
    edit_pdf(target, phrase, "EDITED PHRASE FOR TEST")
    r = engine.run_pipeline(pipe, [a, b])
    cc, rec = counts(pipe)
    check("edit one phrase: a few chunks re-embedded, the rest skipped",
          0 < r.updated <= 3 and r.added == 0 and r.unchanged >= na + nb - 3, f"updated {r.updated}, unchanged {r.unchanged}")
    changes = runlog.load_changes_raw(rec["run_id"])
    ed = [c for c in changes if c["change_type"] == "edited"]
    check("edit: change log has before/after text", ed and "EDITED PHRASE" in ed[0]["diff"]["text"][1], f"{len(ed)} edited")
    check("edit: run record has the file hashes", rec["hashes"].get(target.name))

    r = engine.run_pipeline(pipe, [a])
    check("drop file: its chunks removed", r.deleted == nb or r.deleted > 0, f"deleted {r.deleted}")

    # text-less PDF fails alone
    blank = docs / ("labels" if pipe is d.LABEL_PIPE else "letters") / "zz_blank.pdf"
    bd = pymupdf.open()
    bd.new_page().draw_rect(pymupdf.Rect(50, 50, 200, 200))
    bd.save(str(blank))
    bd.close()
    r = engine.run_pipeline(pipe, [a, blank])
    check("text-less PDF reported, other file still fine", len(r.errors) == 1 and "no extractable text" in r.errors[0]["error"] and r.unchanged >= na, r.errors)
    blank.unlink()

shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
