import argparse
import dataclasses
import json
from pathlib import Path

from backend import engine
from backend.pipeline import get
from backend.sources import documents as _documents  # noqa: F401
from backend.sources import srlc_csv as _srlc_csv  # noqa: F401

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipeline", default="srlc_csv")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    res = engine.run_pipeline(get(a.pipeline), [Path(f) for f in a.files])
    print("RESULT " + json.dumps(dataclasses.asdict(res)))
