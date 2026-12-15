"""Paths and constants. Every path can be overridden by an env var (used by tests on scratch copies)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


def _load_dotenv(path: Path) -> None:
    """KEY=VALUE lines of the project's .env (e.g. FALKORDB_URL); real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBED_DIM = 384

# Collections (the CSV one keeps its original name so existing state stays valid)
CSV_COLLECTION = "srlc"
LABELS_COLLECTION = "srlc_labels"
LETTERS_COLLECTION = "srlc_letters"
UPLOADS_COLLECTION = "srlc_uploads"


def state_dir() -> Path:
    """CocoIndex tracking DB, Qdrant Local folder, run log and change logs live here."""
    return Path(os.environ.get("SRLC_STATE_DIR", ROOT / "state"))


def csv_dir() -> Path:
    """Folder with the SrLC monthly CSVs: data/drug_safety, falling back to data/ (older layout)."""
    env = os.environ.get("SRLC_CSV_DIR")
    if env:
        return Path(env)
    d = DATA_DIR / "drug_safety"
    return d if d.exists() and any(d.glob("*.csv")) else DATA_DIR


def docs_dir() -> Path:
    """Folder with labels/ and letters/ PDFs."""
    return Path(os.environ.get("SRLC_DOCS_DIR", DATA_DIR / "drug_label"))


def labels_dir() -> Path:
    return docs_dir() / "labels"


def letters_dir() -> Path:
    return docs_dir() / "letters"


def kg_enabled() -> bool:
    """The knowledge graph (FalkorDB) is off unless SRLC_ENABLE_KG=1: FalkorDB needs Linux, macOS or WSL."""
    return os.environ.get("SRLC_ENABLE_KG") == "1"


def falkordb_url() -> str:
    """FalkorDB server for the knowledge graph (docker run -p 6379:6379 -p 3000:3000 falkordb/falkordb)."""
    return os.environ.get("FALKORDB_URL", "falkor://localhost:6379")


def falkordb_graph() -> str:
    """Graph name inside FalkorDB (one server can hold many isolated graphs)."""
    return os.environ.get("FALKORDB_GRAPH", "pharma_label_kg")


def uploads_dir() -> Path:
    """PDFs uploaded in the app. Lives in the state folder so `data/` is never touched."""
    return Path(os.environ.get("SRLC_UPLOADS_DIR", state_dir() / "uploads"))
