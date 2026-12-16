from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


def _load_dotenv(path: Path) -> None:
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

CSV_COLLECTION = "srlc"
LABELS_COLLECTION = "srlc_labels"
LETTERS_COLLECTION = "srlc_letters"
UPLOADS_COLLECTION = "srlc_uploads"


def state_dir() -> Path:
    return Path(os.environ.get("SRLC_STATE_DIR", ROOT / "state"))


def csv_dir() -> Path:
    env = os.environ.get("SRLC_CSV_DIR")
    if env:
        return Path(env)
    d = DATA_DIR / "drug_safety"
    return d if d.exists() and any(d.glob("*.csv")) else DATA_DIR


def docs_dir() -> Path:
    return Path(os.environ.get("SRLC_DOCS_DIR", DATA_DIR / "drug_label"))


def labels_dir() -> Path:
    return docs_dir() / "labels"


def letters_dir() -> Path:
    return docs_dir() / "letters"


def kg_enabled() -> bool:
    return os.environ.get("SRLC_ENABLE_KG") == "1"


def falkordb_url() -> str:
    return os.environ.get("FALKORDB_URL", "falkor://localhost:6379")


def falkordb_graph() -> str:
    return os.environ.get("FALKORDB_GRAPH", "pharma_label_kg")


def uploads_dir() -> Path:
    return Path(os.environ.get("SRLC_UPLOADS_DIR", state_dir() / "uploads"))
