"""Backwards-compatible facade over `backend` (the CSV pipeline). New code should import `backend`.

Kept so existing scripts, `python src/main.py` and old import paths keep working.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from backend import engine
from backend.config import (
    csv_dir,
)
from backend.engine import RunResult
from backend.runlog import load_runs as _load_runs

DATA_DIR = (
    csv_dir()
)  # where the CSVs live (data/drug_safety, or data/ in the older layout)
from backend.sources import srlc_csv as csv_src


def list_data_files() -> list[Path]:
    return csv_src.list_sources()


def load_runs() -> list[dict]:
    return _load_runs(csv_src.PIPELINE)


def run_ingestion(files, progress_cb: Callable | None = None) -> RunResult:
    return engine.run_pipeline(csv_src.PIPE, files, progress_cb)


def reset_state() -> None:
    engine.reset([csv_src.PIPELINE])
