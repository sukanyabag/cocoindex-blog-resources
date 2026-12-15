"""Render a PDF page to PNG bytes (PyMuPDF), optionally highlighting a passage."""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf


def page_count(path: Path) -> int:
    with pymupdf.open(str(path)) as d:
        return d.page_count


def render_page(path: Path, page_no: int, highlight: str | None = None, zoom: float = 1.6) -> bytes:
    """PNG of 1-based `page_no`. `highlight`: the passage start is searched on the page and marked."""
    with pymupdf.open(str(path)) as doc:
        page = doc[max(0, min(page_no, doc.page_count) - 1)]
        if highlight:
            words = re.sub(r"\s+", " ", highlight).strip().split(" ")
            # search progressively shorter openings of the passage until the PDF text matches
            for n in (10, 6, 4, 3):
                hits = page.search_for(" ".join(words[:n]))
                if hits:
                    page.add_highlight_annot(hits)
                    break
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), annots=True).tobytes("png")
