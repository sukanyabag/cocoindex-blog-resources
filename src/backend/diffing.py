from __future__ import annotations

from typing import Callable

from .store import scroll

Annotate = Callable[[str, dict, dict, dict], dict]


def snapshot(collection: str, key_field: str) -> dict[str, dict]:
    return {p[key_field]: p for p in scroll(collection)}


def field_diff(old: dict, new: dict) -> dict:
    keys = list(dict.fromkeys([*old, *new]))
    return {f: [old.get(f), new.get(f)] for f in keys if old.get(f) != new.get(f)}


def diff_snapshots(before: dict, after: dict, annotate: Annotate | None = None) -> list[dict]:
    extra = annotate or (lambda *_: {})
    changes = []
    for k, r in after.items():
        if k not in before:
            changes.append({**r, "change_type": "added", "diff": {}, **extra("added", r, before, after)})
        elif before[k] != r:
            changes.append({**r, "change_type": "edited", "diff": field_diff(before[k], r),
                            **extra("edited", r, before, after)})
    for k, r in before.items():
        if k not in after:
            changes.append({**r, "change_type": "removed", "diff": {}, **extra("removed", r, before, after)})
    return changes
