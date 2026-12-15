"""Drug label and approval-letter PDFs (data/drug_label/labels, .../letters): one Qdrant point per chunk.

Point key: "{file}|{block}|{section}|{chunk}", so editing one paragraph changes one chunk, not
everything after it. Labels with several label blocks in one PDF (e.g. injection + bulk package)
get one `label_block` index per block.
"""

from __future__ import annotations

from pathlib import Path

from ..config import LABELS_COLLECTION, LETTERS_COLLECTION, labels_dir, letters_dir
from ..pdf.chunking import chunk_unit
from ..pdf.extract import extract_pages, file_hash
from ..pdf.labels import parse_label
from ..pdf.letters import parse_letter
from ..pipeline import Pipeline, register
from ..store import count_by

LABELS = "srlc_labels"
LETTERS = "srlc_letters"


def _supp_no(s: str) -> int:
    return int(s.split("-")[-1])


def read_label_chunks(path: Path) -> list[dict]:
    lab = parse_label(path)
    out = []
    for blk in lab.blocks:
        for unit in blk.units:
            for ch in chunk_unit(unit):
                out.append({
                    "chunk_key": f"{path.name}|{blk.index}|{unit.key}|{ch.index}",
                    "doc_type": "label", "source_file": path.name,
                    "applications": lab.applications, "supplements": lab.supplements,
                    "product": blk.product, "revised": blk.revised, "label_block": blk.index,
                    "section_key": unit.key, "section_title": unit.title,
                    "chunk_idx": ch.index, "page": ch.page, "text": ch.text,
                })
    return out


def read_letter_chunks(path: Path) -> list[dict]:
    let = parse_letter(path)
    return [{
        "chunk_key": f"{path.name}|0|{let.unit.key}|{ch.index}",
        "doc_type": "letter", "source_file": path.name,
        "applications": let.applications, "supplements": let.supplements,
        "approval_type": let.approval_type, "safety_labeling_change": let.safety_labeling_change,
        "doc_date": let.doc_date, "section_key": let.unit.key, "section_title": let.unit.title,
        "chunk_idx": ch.index, "page": ch.page, "text": ch.text,
    } for ch in chunk_unit(let.unit)]


def embed_text(item: dict) -> str:
    return f"{item['section_title']}: {item['text']}"


def _sort_key(p: Path):
    d = _doc_meta_cache(p)
    return (d["applications"][:1], d["supps"][:1] and _supp_no(d["supps"][0]), p.name)


def _doc_meta_cache(p: Path) -> dict:
    """Cheap metadata for listing (no full parse): application + supplement from the file name."""
    import re
    pairs = re.findall(r"(\d{5,6})s(\d{2,3})", p.name, re.I)
    if pairs:
        return {"applications": [a.zfill(6) for a, _ in pairs], "supps": [f"S-{int(s):03d}" for _, s in pairs]}
    m = re.search(r"SUPPL-(\d+)", p.name, re.I)
    return {"applications": [], "supps": [f"S-{int(m[1]):03d}"] if m else []}


def list_labels() -> list[Path]:
    return sorted(labels_dir().glob("*.pdf"), key=_sort_key)


def list_letters() -> list[Path]:
    return sorted(letters_dir().glob("*.pdf"), key=_sort_key)


_META_CACHE: dict = {}


def quick_meta(path: Path, kind: str) -> dict:
    """Metadata for the Ingest table without embedding: pages, expected chunks, apps/supplements, date.

    Cached per (file, mtime). On a parse failure the dict has an `error` instead."""
    key = (str(path), path.stat().st_mtime_ns, kind)
    if key in _META_CACHE:
        return _META_CACHE[key]
    try:
        if kind == "label":
            lab = parse_label(path)
            n = sum(len(chunk_unit(u)) for b in lab.blocks for u in b.units)
            m = {"pages": lab.pages, "chunks": n, "applications": lab.applications,
                 "supplements": lab.supplements, "doc_date": "", "revised": lab.blocks[0].revised,
                 "blocks": len(lab.blocks), "product": lab.blocks[0].product}
        else:
            let = parse_letter(path)
            m = {"pages": let.pages, "chunks": len(chunk_unit(let.unit)), "applications": let.applications,
                 "supplements": let.supplements, "doc_date": let.doc_date, "approval_type": let.approval_type,
                 "safety_labeling_change": let.safety_labeling_change}
    except Exception as e:
        m = {"error": f"{type(e).__name__}: {e}", "pages": 0, "chunks": 0, "applications": [], "supplements": [],
             "doc_date": ""}
    _META_CACHE[key] = m
    return m


def ingested_chunks(collection: str) -> dict[str, int]:
    return count_by(collection, "source_file")


def last_run_hashes(pipeline: str) -> dict[str, str]:
    """source_file -> content hash recorded by the latest run of the pipeline."""
    from ..runlog import load_runs
    runs = [r for r in load_runs(pipeline) if r.get("hashes")]
    return runs[-1]["hashes"] if runs else {}


LABEL_PIPE = register(Pipeline(
    name=LABELS, app_name="srlc_labels", collection=LABELS_COLLECTION, key_field="chunk_key",
    item_fn_name="embed_chunk", id_namespace="srlc_labels", list_sources=list_labels,
    read_items=read_label_chunks, embed_text=embed_text, title="Drug labels (PDF)", extra={"file_hash": file_hash},
))
LETTER_PIPE = register(Pipeline(
    name=LETTERS, app_name="srlc_letters", collection=LETTERS_COLLECTION, key_field="chunk_key",
    item_fn_name="embed_chunk", id_namespace="srlc_letters", list_sources=list_letters,
    read_items=read_letter_chunks, embed_text=embed_text, title="Approval letters (PDF)", extra={"file_hash": file_hash},
))
