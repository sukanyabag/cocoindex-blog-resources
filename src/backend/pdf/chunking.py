from __future__ import annotations

import re
from dataclasses import dataclass

from .extract import Line

MAX_CHARS = 1200


@dataclass
class Unit:
    key: str
    title: str
    lines: list[Line]


@dataclass
class Chunk:
    index: int
    text: str
    page: int


def paragraphs(lines: list[Line]) -> list[tuple[str, int]]:
    out: list[list] = []
    for ln in lines:
        if ln.para_start or not out:
            out.append([ln.text, ln.page])
        else:
            out[-1][0] += " " + ln.text
    return [(t, p) for t, p in out]


def unit_text(unit: Unit) -> str:
    return "\n\n".join(t for t, _ in paragraphs(unit.lines))


def _split_long(text: str) -> list[str]:
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;:])\s+", text):
        if cur and len(cur) + len(sent) + 1 > MAX_CHARS:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


def chunk_unit(unit: Unit) -> list[Chunk]:
    chunks: list[Chunk] = []
    cur, cur_page = "", 0

    def flush():
        nonlocal cur, cur_page
        if cur.strip():
            chunks.append(Chunk(len(chunks), cur.strip(), cur_page))
        cur, cur_page = "", 0

    for text, page in paragraphs(unit.lines):
        pieces = _split_long(text) if len(text) > MAX_CHARS else [text]
        for piece in pieces:
            if cur and len(cur) + len(piece) + 2 > MAX_CHARS:
                flush()
            if not cur:
                cur_page = page
            cur = f"{cur}\n\n{piece}" if cur else piece
    flush()
    return chunks
