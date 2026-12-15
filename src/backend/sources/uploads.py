"""PDFs uploaded in the app (any kind of readable PDF): saved in state/uploads, one Qdrant point per chunk.

Uploading a file whose name already exists with different content replaces it and keeps the old one in
`_history/`, so two versions of the same document can be compared and CocoIndex shows what it re-embedded.
Point key: "{file}|{section}|{chunk}".
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..config import UPLOADS_COLLECTION, uploads_dir
from ..pdf.chunking import chunk_unit
from ..pdf.extract import extract_pages, file_hash
from ..pdf.generic import parse_generic
from ..pipeline import Pipeline, register
from ..store import count_by

UPLOADS = "uploads"


def read_chunks(path: Path) -> list[dict]:
    doc = parse_generic(path)
    return [{
        "chunk_key": f"{path.name}|{u.key}|{ch.index}", "doc_type": "upload", "source_file": path.name,
        "applications": [], "supplements": [], "section_key": u.key, "section_title": u.title,
        "chunk_idx": ch.index, "page": ch.page, "text": ch.text,
    } for u in doc.units for ch in chunk_unit(u)]


def embed_text(item: dict) -> str:
    return f"{item['section_title']}: {item['text']}"


def list_uploads() -> list[Path]:
    d = uploads_dir()
    return sorted(d.glob("*.pdf"), key=lambda p: p.name.lower()) if d.exists() else []


def history_dir() -> Path:
    return uploads_dir() / "_history"


def list_history(name: str) -> list[Path]:
    """Earlier versions of an uploaded file, oldest first."""
    stem = Path(name).stem
    d = history_dir()
    return sorted(d.glob(f"{stem}__*.pdf"), key=lambda p: p.stat().st_mtime) if d.exists() else []


def safe_name(name: str) -> str:
    base = re.sub(r"[^\w .,()+-]", "_", Path(name).name).strip(" .") or "upload"
    return base if base.lower().endswith(".pdf") else base + ".pdf"


@dataclass
class SaveResult:
    name: str
    status: str  # new | replaced | same | rejected
    message: str = ""


def save_upload(name: str, data: bytes) -> SaveResult:
    """Validate (is a readable PDF with text) and store. Never touches anything outside uploads_dir()."""
    name = safe_name(name)
    if not data.startswith(b"%PDF"):
        return SaveResult(name, "rejected", "not a PDF file")
    d = uploads_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "_tmp").mkdir(exist_ok=True)
    tmp = d / "_tmp" / f"{os.getpid()}-{name}"
    tmp.write_bytes(data)
    try:
        doc = parse_generic(tmp)
    except Exception as e:  # NoTextError (scan), encrypted or broken files
        tmp.unlink(missing_ok=True)
        return SaveResult(name, "rejected", f"cannot read text: {type(e).__name__}: {e}")
    target = d / name
    try:
        if target.exists():
            old = file_hash(target)
            if parse_generic(target).text_hash == doc.text_hash:
                return SaveResult(name, "same", "same text as the file already uploaded, nothing to update")
            history_dir().mkdir(exist_ok=True)
            shutil.move(str(target), str(history_dir() / f"{target.stem}__{old}.pdf"))
            os.replace(tmp, target)
            return SaveResult(name, "replaced", "new version of an existing upload; the old one is kept for comparing")
        os.replace(tmp, target)
        return SaveResult(name, "new")
    finally:
        tmp.unlink(missing_ok=True)


def delete_upload(name: str) -> None:
    """Remove the file (its history stays). The next ingest run deletes its chunks."""
    (uploads_dir() / safe_name(name)).unlink(missing_ok=True)


_META: dict = {}


def quick_meta(path: Path) -> dict:
    """pages / expected chunks / sections without embedding (cached per file + mtime)."""
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _META:
        try:
            doc = parse_generic(path)
            _META[key] = {"pages": doc.pages, "chunks": sum(len(chunk_unit(u)) for u in doc.units),
                          "sections": len(doc.units), "title": doc.title}
        except Exception as e:
            _META[key] = {"error": f"{type(e).__name__}: {e}", "pages": 0, "chunks": 0, "sections": 0, "title": ""}
    return _META[key]


def ingested_chunks() -> dict[str, int]:
    return count_by(UPLOADS_COLLECTION, "source_file")


PIPE = register(Pipeline(
    name=UPLOADS, app_name="srlc_uploads", collection=UPLOADS_COLLECTION, key_field="chunk_key",
    item_fn_name="embed_chunk", id_namespace="srlc_uploads", list_sources=list_uploads,
    read_items=read_chunks, embed_text=embed_text, title="Uploaded PDFs", extra={"file_hash": file_hash},
))
