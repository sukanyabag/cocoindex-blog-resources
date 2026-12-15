"""Download FDA Drug Safety-related Labeling Changes (SrLC), one CSV per month.

Usage:
    python scripts/download_srlc.py                  # 2024 and 2025
    python scripts/download_srlc.py 2024 2025        # explicit years
    python scripts/download_srlc.py 2024 --outdir data_2024

Output files match the existing format, e.g.
    data/Drug Safety-related Labeling Changes (SrLC)-Jan-2024.csv
(the year is added to the name so they don't collide with the 2026 files).
"""
import argparse
import calendar
import csv
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import requests

URL = "https://www.accessdata.fda.gov/scripts/cder/safetylabelingchanges/index.cfm?event=searchResult.page"
HEADER = ["Drug Name", "Active Ingredient", "Application Number", "Application Type",
          "Supplement Date", "Database Updated", "Link"]
SECTIONS = ["BW", "C", "WP", "AR", "DI", "USP", "MG"]  # all labeling sections


class TableParser(HTMLParser):
    """Collects rows of <td> text from the results table."""

    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if len(self._row) == len(HEADER):
                self.rows.append(self._row)
            self._row = None


def fetch_month(session, year, month):
    last = calendar.monthrange(year, month)[1]
    data = [("date_range_from", f"{month:02d}/01/{year}"),
            ("date_range_to", f"{month:02d}/{last:02d}/{year}"),
            ("Datesearch", "")] + [("section", s) for s in SECTIONS]
    resp = session.post(URL, data=data, timeout=60)
    resp.raise_for_status()
    parser = TableParser()
    parser.feed(resp.text)
    return parser.rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("years", nargs="*", type=int, default=[2024, 2025])
    ap.add_argument("--outdir", default="data")
    args = ap.parse_args()

    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"

    for year in args.years:
        for month in range(1, 13):
            rows = fetch_month(session, year, month)
            name = f"Drug Safety-related Labeling Changes (SrLC)-{calendar.month_abbr[month]}-{year}.csv"
            with open(out / name, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f, quoting=csv.QUOTE_ALL)
                w.writerow(HEADER)
                w.writerows(rows)
            print(f"{year}-{month:02d}: {len(rows):4d} rows -> {name}")
            time.sleep(1)  # be polite to the server


if __name__ == "__main__":
    main()
