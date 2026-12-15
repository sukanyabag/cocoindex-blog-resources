"""Joins between labels, approval letters and SrLC rows: by (application, supplement) and by date.

A label gets its date from the approval letter of the same supplement. SrLC rows match a letter when
the application number is the same and the SrLC supplement date equals the letter's signing date.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from .config import CSV_COLLECTION, LABELS_COLLECTION, LETTERS_COLLECTION
from .store import scroll


def _pairs(apps: list, supps: list) -> set[tuple[str, str]]:
    return set(zip(apps or [], supps or []))


def refs(apps: list, supps: list) -> str:
    """'020220/S-047 · 021425/S-030' (every application/supplement pair of a document)."""
    return " · ".join(f"{a}/{s}" for a, s in zip(apps or [], supps or []))


def supp_for(apps: list, supps: list, app: str) -> str:
    """Supplement of one application (a document can cover several, e.g. injection + bulk package)."""
    return next((s for a, s in zip(apps, supps) if a == app), supps[0] if supps else "")


def _date(s: str):
    try:
        return datetime.strptime(s, "%m/%d/%Y")
    except (TypeError, ValueError):
        return pd.NaT


def _revised(s: str):
    """'5/2023' -> 2023-05-01; placeholders like 'x/2023' -> NaT."""
    try:
        m, y = s.split("/")
        return datetime(int(y), int(m), 1)
    except (AttributeError, ValueError):
        return pd.NaT


def letters_table() -> pd.DataFrame:
    """One row per ingested approval letter."""
    rows: dict[str, dict] = {}
    for p in scroll(LETTERS_COLLECTION):
        r = rows.setdefault(p["source_file"], {
            "file": p["source_file"], "applications": p["applications"], "supplements": p["supplements"],
            "approval_type": p.get("approval_type", ""), "safety_labeling_change": p.get("safety_labeling_change", False),
            "doc_date": p.get("doc_date", ""), "chunks": 0, "pages": 0})
        r["chunks"] += 1
        r["pages"] = max(r["pages"], p["page"])
    df = pd.DataFrame(list(rows.values()), columns=["file", "applications", "supplements", "approval_type",
                                                   "safety_labeling_change", "doc_date", "chunks", "pages"])
    df["date"] = df["doc_date"].map(_date)
    df["refs"] = [refs(a, s) for a, s in zip(df["applications"], df["supplements"])]
    df["supplement"] = df["supplements"].map(lambda s: s[0] if s else "")
    df["application"] = df["applications"].map(lambda a: a[0] if a else "")
    return df


def labels_table() -> pd.DataFrame:
    """One row per ingested label PDF, with the matched approval letter and date."""
    rows: dict[str, dict] = {}
    for p in scroll(LABELS_COLLECTION):
        r = rows.setdefault(p["source_file"], {
            "file": p["source_file"], "applications": p["applications"], "supplements": p["supplements"],
            "revised": "", "products": {}, "chunks": 0, "pages": 0})
        r["chunks"] += 1
        r["pages"] = max(r["pages"], p["page"])
        if p["label_block"] == 0:
            r["revised"] = p.get("revised", "")
        r["products"][p["label_block"]] = p.get("product", "")
    df = pd.DataFrame(list(rows.values()), columns=["file", "applications", "supplements", "revised",
                                                    "products", "chunks", "pages"])
    df["products"] = df["products"].map(lambda d: [d[k] for k in sorted(d)])
    df["refs"] = [refs(a, s) for a, s in zip(df["applications"], df["supplements"])]
    df["supplement"] = df["supplements"].map(lambda s: s[0] if s else "")
    df["application"] = df["applications"].map(lambda a: a[0] if a else "")
    letters = letters_table()
    by_pair = {}
    for r in letters.itertuples():
        for pr in _pairs(r.applications, r.supplements):
            by_pair[pr] = r
    letter_file, doc_date = [], []
    for r in df.itertuples():
        m = next((by_pair[pr] for pr in _pairs(r.applications, r.supplements) if pr in by_pair), None)
        letter_file.append(m.file if m is not None else "")
        doc_date.append(m.doc_date if m is not None else "")
    df["letter_file"], df["doc_date"] = letter_file, doc_date
    # version date: letter signing date, else the label's own "Revised: m/yyyy", else unknown
    df["date"] = [(_date(d) if d else _revised(rv)) for d, rv in zip(df["doc_date"], df["revised"])]
    df["date_source"] = ["letter" if d else ("label" if pd.notna(_revised(rv)) else "unknown")
                         for d, rv in zip(df["doc_date"], df["revised"])]
    df["supp_no"] = df["supplement"].map(lambda s: int(s.split("-")[-1]) if s else 0)
    return df.sort_values(["date", "supp_no"], na_position="last").reset_index(drop=True)


def label_versions(app: str) -> pd.DataFrame:
    """Labels of one application, oldest first (letter date, then 'Revised', then supplement number)."""
    df = labels_table()
    return df[df["applications"].map(lambda a: app in a)].reset_index(drop=True)


def srlc_rows(app: str, date: str) -> list[dict]:
    """SrLC CSV rows for this application whose supplement date equals `date` (MM/DD/YYYY)."""
    if not date:
        return []
    return [p for p in scroll(CSV_COLLECTION)
            if p["application_number"] == app and p["supplement_date"] == date]


def documents_for_srlc(letters: pd.DataFrame, labels: pd.DataFrame, app: str, date: str) -> dict:
    """Letters and labels behind an SrLC row (same application, letter signed on the SrLC date)."""
    lt = letters[(letters["doc_date"] == date) & letters["applications"].map(lambda a: app in a)]
    pairs = {pr for r in lt.itertuples() for pr in _pairs(r.applications, r.supplements)}
    lb = labels[labels.apply(lambda r: bool(_pairs(r["applications"], r["supplements"]) & pairs), axis=1)] \
        if len(labels) and pairs else labels.iloc[0:0]
    return {"letters": lt["file"].tolist(), "labels": lb["file"].tolist()}
