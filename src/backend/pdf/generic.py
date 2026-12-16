from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .chunking import Unit, paragraphs
from .extract import Line, Page, extract_pages, file_hash

_NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})[.)]?\s+([A-Z][^.!?;:]{2,80})$")
_WORD_HEAD = re.compile(r"^(chapter|section|article|part|appendix|annex|schedule)\s+[\dIVXA-Z]+\b.{0,70}$", re.I)


@dataclass
class ParsedDoc:
    path: Path
    file_hash: str
    pages: int
    units: list[Unit]
    title: str
    text_hash: str


def _allcaps(t: str) -> bool:
    letters = [c for c in t if c.isalpha()]
    return len(letters) >= 4 and len(t) <= 80 and sum(c.isupper() for c in letters) / len(letters) >= 0.85


def _heading(ln: Line) -> tuple[str, str] | None:
    t = ln.text
    if not ln.para_start or len(t) > 90 or t.endswith((",", ";")):
        return None
    m = _NUMBERED.match(t)
    if m:
        return m[1], t
    if _WORD_HEAD.match(t) or (_allcaps(t) and not t.endswith(".")):
        return "", t
    return None


def _drop_running_lines(pages: list[Page]) -> list[Page]:
    if len(pages) < 4:
        return pages
    seen = Counter()
    for p in pages:
        for t in {re.sub(r"\d+", "#", ln.text) for ln in p.lines}:
            seen[t] += 1
    common = {t for t, n in seen.items() if n >= len(pages) / 2}
    return [Page(p.number, [ln for ln in p.lines if re.sub(r"\d+", "#", ln.text) not in common]) for p in pages]


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "section"


def parse_generic(path: Path) -> ParsedDoc:
    pages = _drop_running_lines(extract_pages(path))
    lines = [ln for p in pages for ln in p.lines]
    units: list[Unit] = []
    used: Counter = Counter()
    cur: Unit | None = None
    for ln in lines:
        h = _heading(ln)
        if h:
            key = h[0] or _slug(h[1])
            used[key] += 1
            if used[key] > 1:
                key = f"{key}-{used[key]}"
            cur = Unit(key, h[1], [])
            units.append(cur)
            continue
        if cur is None:
            cur = Unit("start", "Start of document", [])
            units.append(cur)
        cur.lines.append(ln)
    units = [u for u in units if u.lines]
    if not units:
        units = [Unit("start", "Document", lines)]
    first = paragraphs(lines[:6])
    title = first[0][0][:100] if first else path.stem
    digest = hashlib.sha256("\n".join(ln.text for ln in lines).encode("utf-8")).hexdigest()[:16]
    return ParsedDoc(path, file_hash(path), len(pages), units, title, digest)
