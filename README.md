# Drug Safety Label Change Tracker

An experiment testing [CocoIndex](https://cocoindex.io/) incremental ingestion on two kinds of data:

- **Structured:** the FDA Drug Safety-related Labeling Changes (SrLC) monthly CSVs (`data/drug_safety/`).
- **Unstructured:** drug label PDFs (`data/drug_label/labels/`) and FDA approval letters (`data/drug_label/letters/`).

Embeddings: `BAAI/bge-small-en-v1.5` (fastembed, CPU). Vector store: Qdrant Local (file mode, no server needed).

## Setup
Python 3.14 and [uv](https://docs.astral.sh/uv/):

    uv sync

The embedding model downloads on first use (needs internet once).
PDF text is read with PyMuPDF (AGPL-licensed: fine for this experiment, check the licence before shipping the code).

## Run
    docker run -p 6379:6379 -p 3000:3000 -it --rm falkordb/falkordb:latest   # knowledge graph (optional)
    streamlit run src/app.py

FalkorDB is only needed for the **Knowledge graph** section; everything else works without it. Another server
(e.g. FalkorDB Cloud): set `FALKORDB_URL=falkor://user:password@host:port`; `FALKORDB_GRAPH` names the graph
(default `pharma_label_kg`). Port 3000 is the FalkorDB Browser.

The app has four sections: **Ingest**, **Use**, **Upload** and **Knowledge graph**. Ingest and Use each have three sources: **SrLC changes**, **Drug labels**, **Approval letters**.

- **Ingest:** pick files and click *Ingest selected*, or *Sync with folder* (PDFs). You see live progress, added / updated /
  unchanged / failed counts and a run history. PDF tables show each file's status (not ingested, ingested, changed on disk,
  deleted from disk, partial, unreadable). Already-ingested files are always included in each run, because
  CocoIndex removes items whose source is no longer declared. A PDF that cannot be read fails alone; the others still ingest.
- **Use / SrLC changes:** *Dashboard* (what each run processed vs skipped, click a run, click bars to filter, click a product
  for details, plus the label/letter PDFs behind a change), *Explorer*, *Semantic search*.
- **Use / Drug labels:** *What changed* (per run: new / edited / removed documents, sections and word-level diffs),
  *Version compare* (two versions of a label side by side, section map you can click), *Library* (table + page preview, linked letter and SrLC rows),
  *Passage search*.
- **Use / Approval letters:** *What changed*, *Library*, *Passage search*.

- **Upload (any readable PDF):** upload your own PDFs (not tied to `data/`): *Upload* (validates the PDF, ingests it with
  CocoIndex, shows added / updated / unchanged chunks), *What changed* (the same per-run view as for labels), *Compare PDFs*
  (paragraph-level diff of any two uploads; no ingestion needed), *Library* with page preview, *Passage search*. Uploading a file
  under the same name again adds a new version: CocoIndex re-embeds only the chunks whose text changed and the older version is
  kept in `state/uploads/_history/` for comparing. Scanned PDFs without text are rejected. Sections are found from headings
  ("1.2 Title", "CHAPTER 3", ALL CAPS); a PDF without headings is one section, where an insertion can shift several chunks.

- **Knowledge graph (blueprint stage 4, Graph & serve, on FalkorDB):** the ingested data resolved into one graph that
  updates itself. Nodes: Drug, Ingredient, Application, Supplement, SafetyChange (SrLC), LabelVersion, Letter, Section
  (with its embedding, under a FalkorDB vector index). Resolution (`backend/kg/resolve.py`): normalised application numbers
  across sources, brand ↔ generic (combination ingredients split, a missing ingredient inherited from a sibling
  product), renamed products, letter ↔ label by application + supplement, SrLC change ↔ letter by signing date, label
  product ↔ SrLC products by brand, and each label section compared with the previous version (changed / new / unchanged).
  The sync (`backend/kg/sync.py`) is a CocoIndex app with one memoized component per entity writing to FalkorDB node and
  relationship targets: unchanged entities are skipped, removed ones deleted with their relationships. It runs after every
  SrLC / label / letter ingest (toggle in *Sync & history*). Tabs: *Live graph* (neighbourhood of any entity, or the schema),
  *Self-updating demo* (buttons for real events: next SrLC month, a letter arrives, a new label version, a withdrawal, a
  no-op re-sync; each shows the four stages' numbers and replays the graph diff), *Graph retrieval* (vector search over
  sections, then graph context: label version, products, supplement, letter, SrLC change), *Cypher* (read-only console
  with examples), *Sync & history*. The first sync of the full data writes ~7k nodes and takes a minute or two.

Label versions are ordered by the signing date of their approval letter (supplement numbers are not chronological),
falling back to the label's "Revised" date. Letters and labels are linked by application + supplement number; SrLC rows are linked
when the application number matches and the SrLC supplement date equals the letter date.

State lives in `state/` (CocoIndex tracking DB, Qdrant collections `srlc`, `srlc_labels`, `srlc_letters`, `runs.jsonl`,
and a row/chunk-level change log in `state/changes/`). Delete that folder, or use *Reset & re-ingest* in an Ingest section, to
start over. Set `SRLC_STATE_DIR` to use another location (also `SRLC_CSV_DIR`, `SRLC_DOCS_DIR`). Only one process can open the
Qdrant folder at a time, so stop the app before running scripts against the same state.

Note: after changing the code of an ingestion function, CocoIndex reports the next run's items as "updated" once
(its logic tracking), even though the data is identical.

## Checks (scratch copies only; `data/` and the live `state/` are never touched)
    python scripts/e2e.py              # CSV: ingest 2023, add 2024, edit one row, re-ingest
    python scripts/e2e_docs.py         # PDFs: add, re-run, edit one phrase, drop a file, unreadable PDF
    python scripts/smoke_ui.py         # render every page (--empty for no data, --ingest-docs to ingest the PDFs first)
    python scripts/e2e_uploads.py     # uploads: validate, ingest, new version, compare, delete
    python scripts/smoke_docs_views.py # version compare, passage search, library on scratch-ingested PDFs
    python scripts/e2e_kg.py           # knowledge graph: auto-sync, letters, label versions, no-op, withdraw, reset
    python scripts/smoke_kg_ui.py      # Knowledge graph section: every tab + the self-updating demo buttons

The two graph checks use an in-memory stand-in for FalkorDB (`scripts/kg_fake.py`, it runs the connector's Cypher);
add `--server` to run them against the FalkorDB at `FALKORDB_URL` instead (graphs `e2e_kg` / `smoke_kg`).

## Layout
- `src/app.py` launcher; `src/main.py` CLI (`python src/main.py [--pipeline srlc_csv|srlc_labels|srlc_letters] files...`)
- `src/backend/` reusable ingestion code, no Streamlit: `pipeline.py` (generic pipeline spec + CocoIndex app), `engine.py`
  (run / reset), `runtime.py` (process singletons), `runlog.py`, `diffing.py`, `links.py`, `sources/` (CSV and PDF pipelines),
  `pdf/` (extraction, chunking, label and letter parsers, page rendering)
- `src/ui/` the Streamlit UI: `app.py`, `ingest/`, `use/`, `components/` (uploads: `backend/sources/uploads.py`, `backend/compare.py`, `ui/ingest/uploads.py`, `ui/use/upload_compare.py`)
- `src/backend/kg/` knowledge graph: `resolve.py` (entity resolution), `sync.py` (CocoIndex → FalkorDB, auto-sync hook),
  `graphdb.py` (snapshot, vector search, Cypher), `schema.py`; UI in `src/ui/kg/` and `src/ui/components/graphview.py`
- `src/ingestion.py` compatibility facade over `backend` for the CSV pipeline
