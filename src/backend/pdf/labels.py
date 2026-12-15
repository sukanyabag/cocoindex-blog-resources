"""Parse a drug label PDF (FDA PLR format) into label blocks and numbered sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .chunking import Unit
from .extract import Line, extract_pages, file_hash

_TOP = re.compile(r"^(\d{1,2})\s+([A-Z][A-Z ,/&()-]{3,})$")
_SUB = re.compile(r"^(\d{1,2})\.(\d{1,2})\s+([A-Z].{2,110})$")
_APP_SUPP = re.compile(r"(\d{5,6})s(\d{2,3})", re.I)
_USE_NAME = re.compile(r"needed to use (.+?) safely and effectively", re.I)
_PRODUCT = re.compile(r"See full prescribing information for ([A-Z0-9][A-Za-z0-9 \-()®,]+?)\.", re.I)


@dataclass
class LabelBlock:
    index: int
    product: str
    revised: str
    units: list[Unit]


@dataclass
class ParsedLabel:
    path: Path
    file_hash: str
    pages: int
    applications: list[str]  # ['020220', '021425']
    supplements: list[str]  # ['S-052', 'S-034'] parallel to applications
    blocks: list[LabelBlock] = field(default_factory=list)


def norm_app(num: str) -> str:
    """'20-220' / '20220' / '021425' -> '020220' style (6 digits)."""
    return re.sub(r"\D", "", num).zfill(6)


def apps_from_filename(name: str) -> tuple[list[str], list[str]]:
    pairs = _APP_SUPP.findall(name)
    return [norm_app(a) for a, _ in pairs], [f"S-{int(s):03d}" for _, s in pairs]


def _product_from_lines(texts: list[str]) -> str:
    """Product name: the words before 'safely and effectively' in 'needed to use <NAME> safely ...'.

    Two-column pages can interleave a neighbouring column's words, so keep only the trailing run of
    name-like tokens (drop everything up to the last lower-case word such as 'contraindicated')."""
    for i, t in enumerate(texts):
        if "safely" in t and ("needed to use" in t or (i > 0 and "needed to use" in texts[i - 1])):
            before = t.split("safely")[0]
            before = before.split("needed to use")[-1].strip()
            if not before and i > 0:  # name sat alone on the previous line
                before = texts[i - 1].split("needed to use")[-1].strip()
            toks = before.split()
            keep = []
            for tok in reversed(toks):
                if tok.islower() and len(tok) > 3:
                    break
                keep.append(tok)
            return " ".join(reversed(keep)).strip(" -")
    return ""


def _starts(lines: list[Line]) -> list[int]:
    return [i for i, l in enumerate(lines)
            if l.text.startswith("HIGHLIGHTS OF PRESCRIBING INFORMATION")
            and any("These highlights do not include" in x.text for x in lines[i + 1:i + 5])]


def _body_units(lines: list[Line]) -> list[Unit]:
    """Boxed warning + numbered sections/subsections of the full prescribing information."""
    units: list[Unit] = []
    cur = Unit("BW", "Boxed warning / front matter", [])
    last = (0, 0)
    i = 0
    while i < len(lines):
        ln = lines[i]
        m_top, m_sub = _TOP.match(ln.text), _SUB.match(ln.text)
        key = title = None
        if m_top and last[0] < int(m_top[1]) <= last[0] + 3:
            last, key, title = (int(m_top[1]), 0), m_top[1], m_top[2].title()
        elif m_sub and not m_sub[3].endswith(".") and (int(m_sub[1]), int(m_sub[2])) > last \
                and int(m_sub[1]) == last[0] and int(m_sub[2]) <= last[1] + 3:
            last, key, title = (int(m_sub[1]), int(m_sub[2])), f"{m_sub[1]}.{m_sub[2]}", m_sub[3]
            if i + 1 < len(lines) and not lines[i + 1].para_start and lines[i + 1].text[:1].islower() \
                    and len(title) < 90:  # heading wrapped onto the next line
                title += " " + lines[i + 1].text
                i += 1
        if key:
            units.append(cur)
            cur = Unit(key, title, [])
        else:
            cur.lines.append(ln)
        i += 1
    units.append(cur)
    return [u for u in units if any(l.text for l in u.lines)]


def parse_label(path: Path) -> ParsedLabel:
    pages = extract_pages(path)
    lines = [l for p in pages for l in p.lines]
    apps, supps = apps_from_filename(path.name)
    out = ParsedLabel(path, file_hash(path), len(pages), apps, supps)
    starts = _starts(lines)
    if not starts:  # not a PLR label: keep the whole text as one section instead of failing
        out.blocks.append(LabelBlock(0, "", "", [Unit("ALL", "Full text", lines)]))
        return out
    for n, s in enumerate(starts):
        e = starts[n + 1] if n + 1 < len(starts) else len(lines)
        blk = lines[s:e]
        toc = next((i for i, l in enumerate(blk) if l.text.startswith("FULL PRESCRIBING INFORMATION: CONTENTS")), None)
        # the phrase can head both the table of contents and the body: the body is the last one
        body = next((i for i in range(len(blk) - 1, -1, -1) if blk[i].text.strip() == "FULL PRESCRIBING INFORMATION"), None)
        hl_end = toc if toc is not None else (body if body is not None else len(blk))
        highlights = blk[:hl_end]
        front_lines = blk[:body if body is not None else len(blk)]
        front = " ".join(l.text for l in front_lines)
        name = _product_from_lines([l.text for l in front_lines])
        # "See full prescribing information for complete boxed warning." is not the product name
        pm = next((m for m in _PRODUCT.finditer(front)
                   if not re.match(r"(complete|all|full)\b", m[1], re.I)), None)
        rm = re.search(r"Revised:?\s*(\S+)", front)
        units = [Unit("H", "Highlights of prescribing information", highlights)]
        if body is not None:
            units += _body_units(blk[body + 1:])
        out.blocks.append(LabelBlock(n, name or (pm[1].strip() if pm else "") or f"Label {n + 1}", rm[1] if rm else "", units))
    return out
