"""Run a Pipeline: execute the CocoIndex app, report progress, diff the collection, write the logs."""

from __future__ import annotations

import asyncio
import queue
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import runlog
from .diffing import diff_snapshots, snapshot
from .pipeline import Pipeline, all_pipelines, get_app
from .runtime import _G, default_env_loop


@dataclass
class RunResult:
    added: int
    updated: int
    unchanged: int
    deleted: int
    failed: int
    seconds: float
    by_component: dict
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)  # messages from post-run hooks (e.g. knowledge-graph sync)


# name -> hook(pipeline, result) -> note or None; runs after every successful ingest run
_POST_RUN_HOOKS: dict[str, Callable] = {}


def register_post_run_hook(name: str, hook: Callable) -> None:
    _POST_RUN_HOOKS[name] = hook


def _summarise(p: Pipeline, stats, seconds: float) -> RunResult:
    comp = stats.by_component.get(p.item_fn_name)
    c = comp if comp is not None else stats.total
    return RunResult(
        added=c.num_adds, updated=c.num_reprocesses, unchanged=c.num_unchanged,
        deleted=c.num_deletes, failed=c.num_errors, seconds=seconds,
        by_component={k: v._asdict() for k, v in stats.by_component.items()},
    )


async def _run(p: Pipeline, files: list[str], q: "queue.Queue") -> RunResult:
    _G.pending[p.name] = files
    _G.errors[p.name] = []
    t0 = time.time()
    last = None
    async for snap in get_app(p).update().watch():
        last = snap.stats
        q.put(("progress", _summarise(p, snap.stats, time.time() - t0), snap.status))
    res = _summarise(p, last, time.time() - t0)
    res.errors = list(_G.errors.get(p.name, []))
    return res


def run_pipeline(p: Pipeline, files: list[str | Path],
                 progress_cb: Callable[[RunResult, object], None] | None = None) -> RunResult:
    """Ingest `files` (always the full set to keep: CocoIndex deletes items whose source is gone)."""
    resolved = [str(Path(f).resolve()) for f in files]
    q: queue.Queue = queue.Queue()
    run_id = runlog.new_run_id()
    try:
        before = snapshot(p.collection, p.key_field)
    except Exception:
        before = None

    fut = asyncio.run_coroutine_threadsafe(_run(p, resolved, q), default_env_loop())
    while True:
        try:
            _, r, status = q.get(timeout=0.2)
            if progress_cb:
                progress_cb(r, status)
        except queue.Empty:
            if fut.done():
                break
    while not q.empty():
        _, r, status = q.get()
        if progress_cb:
            progress_cb(r, status)
    res = fut.result()

    counts = None
    if before is not None:  # a failed diff must not fail the run; the run then has counts only
        try:
            changes = diff_snapshots(before, snapshot(p.collection, p.key_field), p.annotate)
            runlog.write_changes(run_id, changes)
            counts = {t: sum(c["change_type"] == t for c in changes) for t in ("added", "edited", "removed")}
            if p.extra.get("count_changes"):
                counts.update(p.extra["count_changes"](changes))
        except Exception:
            counts = None
    hash_fn = p.extra.get("file_hash")
    hashes = {}
    if hash_fn:  # lets the UI tell 'ingested' from 'changed on disk since the last run'
        for f in resolved:
            try:
                hashes[Path(f).name] = hash_fn(Path(f))
            except OSError:
                pass
    runlog.append_run(p.name, res, resolved, run_id if counts is not None else None, counts, res.errors, hashes)
    for name, hook in list(_POST_RUN_HOOKS.items()):
        try:
            note = hook(p, res)
        except Exception as e:  # noqa: BLE001  (a hook must not fail the ingest)
            note = f"{name} failed: {type(e).__name__}: {e}"
        if note:
            res.notes.append(note)
    return res


def reset(pipeline_names: list[str] | None = None) -> None:
    """Drop collections + CocoIndex tracking (App.drop) and clear run/change history of the pipelines."""
    pipes = [p for p in all_pipelines() if pipeline_names is None or p.name in pipeline_names]
    for p in pipes:
        asyncio.run_coroutine_threadsafe(get_app(p).drop(), default_env_loop()).result()
    runlog.clear_runs(None if pipeline_names is None else [p.name for p in pipes])
