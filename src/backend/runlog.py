"""Run history (state/runs.jsonl) and row/chunk-level change logs (state/changes/<run_id>.jsonl)."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from .config import state_dir

LEGACY_PIPELINE = "srlc_csv"  # runs written before the `pipeline` field existed were all CSV runs


def runs_path() -> Path:
    return state_dir() / "runs.jsonl"


def changes_path(run_id: str) -> Path:
    return state_dir() / "changes" / f"{run_id}.jsonl"


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def append_run(pipeline: str, res, files: list[str], run_id: str | None = None,
               change_counts: dict | None = None, errors: list | None = None,
               hashes: dict | None = None, extra: dict | None = None) -> dict:
    rec = {
        **(extra or {}),
        "pipeline": pipeline,
        "run_id": run_id,
        "change_counts": change_counts,
        "time": datetime.now().isoformat(timespec="seconds"),
        "files": [Path(f).name for f in files],
        "added": res.added, "updated": res.updated, "unchanged": res.unchanged,
        "deleted": res.deleted, "failed": res.failed,
        "seconds": round(res.seconds, 1),
        "errors": errors or [],
        "hashes": hashes or {},
    }
    runs_path().parent.mkdir(parents=True, exist_ok=True)
    with open(runs_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def load_runs(pipeline: str | None = None) -> list[dict]:
    """All runs (oldest first), optionally only one pipeline's. Old records default to the CSV pipeline."""
    p = runs_path()
    if not p.exists():
        return []
    runs = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in runs:
        r.setdefault("pipeline", LEGACY_PIPELINE)
        r.setdefault("errors", [])
        r.setdefault("hashes", {})
    return runs if pipeline is None else [r for r in runs if r["pipeline"] == pipeline]


def write_changes(run_id: str, changes: list[dict]) -> None:
    p = changes_path(run_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for c in changes:
            f.write(json.dumps(c) + "\n")


def load_changes_raw(run_id: str) -> list[dict] | None:
    """Change records of one run, or None if that run has no change log."""
    p = changes_path(run_id)
    if not p.exists():
        return None
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def clear_runs(pipelines: list[str] | None = None) -> None:
    """Forget run history (and change logs) of the given pipelines; None = everything."""
    if pipelines is None:
        if runs_path().exists():
            runs_path().unlink()
        shutil.rmtree(state_dir() / "changes", ignore_errors=True)
        return
    runs = load_runs()
    keep = [r for r in runs if r["pipeline"] not in pipelines]
    for r in runs:
        if r["pipeline"] in pipelines and r.get("run_id"):
            changes_path(r["run_id"]).unlink(missing_ok=True)
    if keep:
        with open(runs_path(), "w", encoding="utf-8") as f:
            for r in keep:
                f.write(json.dumps(r) + "\n")
    elif runs_path().exists():
        runs_path().unlink()
