"""CLI: python src/main.py [--pipeline srlc_csv|srlc_labels|srlc_letters] <file> [<file> ...]

Ingests the given files with the chosen pipeline (default: the SrLC CSV pipeline) and prints a JSON result.
"""

import argparse
import dataclasses
import json
from pathlib import Path

from backend import engine
from backend.pipeline import get
from backend.sources import documents as _documents  # noqa: F401  (importing a source registers its pipeline)
from backend.sources import srlc_csv as _srlc_csv  # noqa: F401

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipeline", default="srlc_csv")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    res = engine.run_pipeline(get(a.pipeline), [Path(f) for f in a.files])
    print("RESULT " + json.dumps(dataclasses.asdict(res)))
