"""SrLC monthly CSVs (FDA Drug Safety-related Labeling Changes): one Qdrant point per CSV row."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from ..config import CSV_COLLECTION, csv_dir
from ..pipeline import Pipeline, register
from ..store import count_by, scroll

PIPELINE = "srlc_csv"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_FILE_RE = re.compile(r"-([A-Za-z]{3})-(\d{4})\.csv$")

# CSV column -> payload key. Snake_case because Qdrant filters can't address keys with spaces.
COLUMNS = {
    "Drug Name": "drug_name",
    "Active Ingredient": "active_ingredient",
    "Application Number": "application_number",
    "Application Type": "application_type",
    "Supplement Date": "supplement_date",
    "Database Updated": "database_updated",
    "Link": "link",
}
PAYLOAD_COLUMNS = ["row_key", *COLUMNS.values(), "source_file", "period", "year", "month"]


def parse_file_period(path: Path) -> tuple[str, int, int]:
    """'...-Apr-2023.csv' -> ('Apr-2023', 2023, 4)."""
    m = _FILE_RE.search(path.name)
    if not m:
        raise ValueError(f"Cannot parse month/year from file name: {path.name}")
    mon, year = m.group(1).title(), int(m.group(2))
    return f"{mon}-{year}", year, MONTHS.index(mon) + 1


def row_key(r: dict) -> str:
    """Application Number + Supplement Date + Drug Name."""
    return f"{r['application_number']}|{r['supplement_date']}|{r['drug_name']}"


def read_rows(path: Path) -> list[tuple[str, dict]]:
    """[(row_key, row)] for one CSV, with source_file / period / year / month added."""
    label, year, month = parse_file_period(path)
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {COLUMNS[k]: (v or "").strip() for k, v in r.items()}
            r["source_file"] = path.name
            r["period"] = label
            r["year"] = year
            r["month"] = month
            r["row_key"] = row_key(r)
            out.append((r["row_key"], r))
    return out


def read_items(path: Path) -> list[dict]:
    return [r for _, r in read_rows(path)]


def embed_text(r: dict) -> str:
    return f"{r['drug_name']} {r['active_ingredient']}".strip()


def csv_row_count(path: Path) -> int:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return sum(1 for _ in csv.DictReader(f))


def list_sources() -> list[Path]:
    """CSV files, ordered chronologically."""
    return sorted(csv_dir().glob("*.csv"), key=lambda p: parse_file_period(p)[1:])


def ingested_file_counts() -> dict[str, int]:
    """source_file -> number of rows currently in Qdrant."""
    return count_by(CSV_COLLECTION, "source_file")


# ---- change flags: first-time application numbers and renames ---------------------------

def _base(name: str) -> str:
    return (name.split() or [""])[0].upper()


def annotate(change_type: str, r: dict, before: dict, after: dict) -> dict:
    if change_type != "added":
        return {"is_new_application": False, "renamed_from": []}
    names_before: dict[str, set] = {}
    for b in before.values():
        names_before.setdefault(b["application_number"], set()).add(b["drug_name"])
    app, name = r["application_number"], r["drug_name"]
    old = names_before.get(app, set())
    renamed_from = (sorted(o for o in old if _base(o) != _base(name))
                    if old and all(_base(o) != _base(name) for o in old) else [])
    return {"is_new_application": app not in names_before, "renamed_from": renamed_from}


def count_changes(changes: list[dict]) -> dict:
    return {"new_applications": sum(c["is_new_application"] for c in changes),
            "renames": sum(bool(c["renamed_from"]) for c in changes)}


def load_changes(run_id: str):
    """Row-level changes of one run as a DataFrame, or None if that run has no change log."""
    import pandas as pd

    from ..runlog import load_changes_raw

    rows = load_changes_raw(run_id)
    if rows is None:
        return None
    df = pd.DataFrame(rows, columns=PAYLOAD_COLUMNS + ["change_type", "diff", "is_new_application", "renamed_from"])
    df["is_rename"] = df["renamed_from"].map(bool)
    df["supplement_dt"] = pd.to_datetime(df["supplement_date"], format="%m/%d/%Y", errors="coerce")
    return df


def load_points_df():
    """All rows in the collection as a DataFrame (no vectors)."""
    import pandas as pd

    df = pd.DataFrame(list(scroll(CSV_COLLECTION)), columns=PAYLOAD_COLUMNS)
    df["supplement_dt"] = pd.to_datetime(df["supplement_date"], format="%m/%d/%Y", errors="coerce")
    df["updated_dt"] = pd.to_datetime(df["database_updated"], format="%m/%d/%Y", errors="coerce")
    return df


PIPE = register(Pipeline(
    name=PIPELINE, app_name="srlc_ingest", collection=CSV_COLLECTION, key_field="row_key",
    item_fn_name="process_row", id_namespace="srlc", list_sources=list_sources,
    read_items=read_items, embed_text=embed_text, annotate=annotate,
    title="SrLC changes (CSV)", extra={"count_changes": count_changes},
))
