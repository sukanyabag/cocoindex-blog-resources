"""Word-level text diff rendered as HTML (green = added, red strikethrough = removed)."""

from __future__ import annotations

import difflib
import html
import re

_DEL = "background:#fde0dc;color:#b71c1c;text-decoration:line-through;border-radius:2px;padding:0 1px"
_INS = "background:#dcedc8;color:#1b5e20;border-radius:2px;padding:0 1px"


def _tokens(s: str) -> list[str]:
    return re.findall(r"\s+|[^\s]+", s or "")


def diff_html(old: str, new: str, context: int = 25) -> str:
    """Inline diff of two texts; long unchanged stretches are collapsed to '…' around the edits."""
    a, b = _tokens(old), _tokens(new)
    out: list[str] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            seg = a[i1:i2]
            if len(seg) > 2 * context:
                head, tail = "".join(seg[:context]), "".join(seg[-context:])
                out.append(f"{html.escape(head)}<span style='color:#888'> … </span>{html.escape(tail)}")
            else:
                out.append(html.escape("".join(seg)))
        else:
            if i2 > i1:
                out.append(f"<span style='{_DEL}'>{html.escape(''.join(a[i1:i2]))}</span>")
            if j2 > j1:
                out.append(f"<span style='{_INS}'>{html.escape(''.join(b[j1:j2]))}</span>")
    return "<div style='line-height:1.6;font-size:0.92rem'>" + "".join(out) + "</div>"


def added_html(text: str) -> str:
    return f"<div style='line-height:1.6;font-size:0.92rem'><span style='{_INS}'>{html.escape(text)}</span></div>"


def removed_html(text: str) -> str:
    return f"<div style='line-height:1.6;font-size:0.92rem'><span style='{_DEL}'>{html.escape(text)}</span></div>"


def similarity(old: str, new: str) -> float:
    return difflib.SequenceMatcher(None, old or "", new or "", autojunk=False).ratio()
