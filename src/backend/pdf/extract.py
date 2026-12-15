"""PDF -> ordered text lines per page (PyMuPDF). Handles two-column pages (label Highlights) and strips noise."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

_NOISE = [
    re.compile(r"^This label may not be the latest approved by FDA\.?$", re.I),
    re.compile(r"^For current labeling information, please visit https://www\.fda\.gov/drugsatfda$", re.I),
    re.compile(r"^\s*Reference ID:\s*\d+\s*$", re.I),
    re.compile(r"^\s*Page \d+( of \d+)?\s*$", re.I),
    re.compile(r"^\s*\d{1,3}\s*$"),  # bare page numbers
]


class NoTextError(Exception):
    """The PDF has no extractable text (probably a scan)."""


@dataclass
class Line:
    text: str
    page: int  # 1-based
    para_start: bool  # first line of a PDF text block (a paragraph, heading or list item)


@dataclass
class Page:
    number: int  # 1-based
    lines: list[Line]


def clean(text: str) -> str:
    """Normalise bullets / private-use glyphs / whitespace."""
    text = re.sub(r"[\uf0b7\uf0a7\uf02d\u2022\ufffd\uf0d8]+", "• ", text)
    return re.sub(r"\s+", " ", text).strip()


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _order_blocks(blocks: list[tuple], width: float) -> list[tuple]:
    """Reading order: single-column by (y, x); two-column pages: spanning header, left column, right column."""
    mid = width / 2
    left = [b for b in blocks if b[2] <= mid + 12]
    right = [b for b in blocks if b[0] >= mid - 12]
    span = [b for b in blocks if b not in left and b not in right]
    if len(left) >= 3 and len(right) >= 3:
        col_top = min(b[1] for b in left + right)
        head = sorted([b for b in span if b[1] < col_top], key=lambda b: (b[1], b[0]))
        tail = sorted([b for b in span if b[1] >= col_top], key=lambda b: (b[1], b[0]))
        return head + sorted(left, key=lambda b: (b[1], b[0])) + sorted(right, key=lambda b: (b[1], b[0])) + tail
    return sorted(blocks, key=lambda b: (round(b[1]), b[0]))


def extract_pages(path: Path) -> list[Page]:
    """Text of every page as clean lines, in reading order. Raises NoTextError if nothing is extractable."""
    doc = pymupdf.open(str(path))
    pages: list[Page] = []
    for i, page in enumerate(doc):
        blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
        lines: list[Line] = []
        for b in _order_blocks(blocks, page.rect.width):
            first = True
            for ln in b[4].splitlines():
                ln = clean(ln)
                if ln and not any(p.match(ln) for p in _NOISE):
                    lines.append(Line(ln, i + 1, first))
                    first = False
        pages.append(Page(i + 1, lines))
    doc.close()
    if sum(len(" ".join(l.text for l in p.lines).split()) for p in pages) < 30:
        raise NoTextError("no extractable text (scanned PDF?)")
    return pages
