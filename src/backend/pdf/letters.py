from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .chunking import Unit
from .extract import extract_pages, file_hash
from .labels import norm_app

_APP_SUPP = re.compile(r"(?<![\d/-])(\d{2,3}-\d{3}|\d{5,6})\s*/\s*S-?\s*(\d{1,4})\b", re.I)
_DATES = [
    re.compile(r"(\d{1,2}/\d{1,2}/\d{4})\s+\d{1,2}:\d{2}"),
    re.compile(r"Date:\s*(\d{1,2}/\d{1,2}/\d{4})"),
    re.compile(r"(?m)^\s*(\d{1,2}/\d{1,2}/\d{4})\s*$"),
]
_TYPES = ["SUPPLEMENT APPROVAL", "APPROVAL", "COMPLETE RESPONSE", "TENTATIVE APPROVAL", "ACKNOWLEDGE"]


@dataclass
class ParsedLetter:
    path: Path
    file_hash: str
    pages: int
    applications: list[str]
    supplements: list[str]
    approval_type: str
    safety_labeling_change: bool
    doc_date: str
    unit: Unit


def norm_date(d: str) -> str:
    m, dd, y = d.split("/")
    return f"{int(m):02d}/{int(dd):02d}/{y}"


def parse_letter(path: Path) -> ParsedLetter:
    pages = extract_pages(path)
    lines = [l for p in pages for l in p.lines]
    text = "\n".join(l.text for l in lines)
    head = "\n".join(l.text for l in lines[:25])
    pairs: list[tuple[str, str]] = []
    for a, s in _APP_SUPP.findall(head):
        pair = (norm_app(a), f"S-{int(s):03d}")
        if pair not in pairs:
            pairs.append(pair)
    dates = [m for rx in _DATES for m in rx.findall(text)]
    last = max(((text.rfind(d), d) for d in dates), default=(-1, ""))[1]
    typ = next((t for t in _TYPES if t in head.upper()), "")
    return ParsedLetter(
        path=path, file_hash=file_hash(path), pages=len(pages),
        applications=[a for a, _ in pairs], supplements=[s for _, s in pairs],
        approval_type=typ.title(), safety_labeling_change="SAFETY LABELING CHANGE" in re.sub(r"\s+", " ", text).upper(),
        doc_date=norm_date(last) if last else "", unit=Unit("L", "Approval letter", lines),
    )
