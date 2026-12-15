"""Compare two PDFs paragraph by paragraph (no ingestion needed): which paragraphs are new, removed or reworded."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from .pdf.chunking import paragraphs
from .pdf.extract import extract_pages

PAIR_LIMIT = 4000  # max (old x new) paragraph pairs scored inside one replaced block


@dataclass
class Change:
    kind: str  # added | removed | changed
    old: str
    new: str
    old_page: int
    new_page: int
    similarity: float  # 0..1, only meaningful for "changed"


@dataclass
class Comparison:
    changes: list[Change]
    unchanged: int
    pages_old: int
    pages_new: int
    paras_old: int
    paras_new: int

    @property
    def overall(self) -> float:
        """Share of paragraphs that are identical in both versions (0..1)."""
        total = max(self.paras_old, self.paras_new)
        return self.unchanged / total if total else 1.0


def doc_paragraphs(path: Path) -> tuple[list[tuple[str, int]], int]:
    pages = extract_pages(path)
    lines = [ln for p in pages for ln in p.lines]
    return paragraphs(lines), len(pages)


def _pair(old: list[tuple[str, int]], new: list[tuple[str, int]]) -> list[Change]:
    """Match the paragraphs of a replaced block: best similar pairs are 'changed', the rest added / removed."""
    if len(old) * len(new) > PAIR_LIMIT:  # too big to score: pair by position
        pairs = [(i, i) for i in range(min(len(old), len(new)))]
    else:
        scored = []
        for i, (a, _) in enumerate(old):
            for j, (b, _) in enumerate(new):
                sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
                if sm.real_quick_ratio() >= 0.5 and sm.quick_ratio() >= 0.5:
                    r = sm.ratio()
                    if r >= 0.5:
                        scored.append((r, i, j))
        pairs, used_o, used_n = [], set(), set()
        for r, i, j in sorted(scored, reverse=True):
            if i not in used_o and j not in used_n:
                used_o.add(i), used_n.add(j)
                pairs.append((i, j))
        pairs.sort()
    done_o = {i for i, _ in pairs}
    done_n = {j for _, j in pairs}
    # order the block by position in the new version; a removed paragraph sits before the next kept one
    rows: list[tuple[float, Change]] = []
    for i, j in pairs:
        sim = difflib.SequenceMatcher(None, old[i][0], new[j][0], autojunk=False).ratio()
        rows.append((j, Change("changed", old[i][0], new[j][0], old[i][1], new[j][1], sim)))
    rows += [(j, Change("added", "", t, 0, pg, 0.0)) for j, (t, pg) in enumerate(new) if j not in done_n]
    for i, (t, pg) in enumerate(old):
        if i not in done_o:
            nxt = next((jj for ii, jj in pairs if ii > i), len(new))
            rows.append((nxt - 0.5, Change("removed", t, "", pg, 0, 0.0)))
    return [c for _, c in sorted(rows, key=lambda r: r[0])]


def compare_pdfs(old_path: Path, new_path: Path) -> Comparison:
    old, n_old = doc_paragraphs(old_path)
    new, n_new = doc_paragraphs(new_path)
    sm = difflib.SequenceMatcher(None, [t for t, _ in old], [t for t, _ in new], autojunk=False)
    changes: list[Change] = []
    same = 0
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag == "equal":
            same += a1 - a0
        elif tag == "delete":
            changes += [Change("removed", t, "", pg, 0, 0.0) for t, pg in old[a0:a1]]
        elif tag == "insert":
            changes += [Change("added", "", t, 0, pg, 0.0) for t, pg in new[b0:b1]]
        else:
            changes += _pair(old[a0:a1], new[b0:b1])
    return Comparison(changes, same, n_old, n_new, len(old), len(new))
