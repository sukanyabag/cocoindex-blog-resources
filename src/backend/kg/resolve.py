"""Stage 3 of the blueprint, Resolve: typed payloads (SrLC rows, label and letter chunks) -> one graph.

Pure functions, no I/O: `build_graph` takes what the vector pipelines stored and returns the nodes
and edges the graph should contain right now. The CocoIndex app in `sync.py` declares that state;
CocoIndex works out what to add, update and delete in FalkorDB.

Entity resolution done here:
- application numbers: '20220' (SrLC), '20-220' / '020220' (letters, label file names) -> '020220'
- brand <-> generic: each drug product points at its active ingredients ('A; B' -> two ingredients);
  a row with no ingredient inherits it from a sibling product of the same application
- renamed products: an application whose product names all change brand at a later SrLC date
- letter <-> label <-> SrLC: same (application, supplement) for letter and label; an SrLC change
  is evidenced by the letter of that application signed on the SrLC supplement date
- label product -> drug products: the label's brand ('ULTRAVIST Injection' -> ULTRAVIST) matched
  to the SrLC products of the label's applications
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from ..links import _date, _revised
from .schema import REL_TYPES

_WS = re.compile(r"\s+")
_GENERIC_WORDS = {"INJECTION", "TABLETS", "TABLET", "CAPSULES", "IMAGING", "BULK", "PACKAGE", "LABEL", "FOR",
                  "ORAL", "SOLUTION", "PHARMACY", "KIT"}


@dataclass
class Graph:
    nodes: dict[str, dict] = field(default_factory=dict)  # id -> {"label": ..., "id": ..., props}
    edges: set[tuple[str, str, str]] = field(default_factory=set)  # (rel type, from id, to id)

    def node(self, label: str, nid: str, **props) -> str:
        cur = self.nodes.setdefault(nid, {"label": label, "id": nid})
        for k, v in props.items():
            if v is not None:
                cur[k] = v
        return nid

    def edge(self, rel: str, src: str, dst: str) -> None:
        src_label, dst_label = REL_TYPES[rel]
        assert self.nodes[src]["label"] == src_label and self.nodes[dst]["label"] == dst_label, (rel, src, dst)
        self.edges.add((rel, src, dst))

    def out_edges(self) -> dict[str, list[tuple[str, str]]]:
        out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for rel, s, d in sorted(self.edges):
            out[s].append((rel, d))
        return out


def norm_name(s: str) -> str:
    return _WS.sub(" ", (s or "").strip().upper())


def norm_app(num: str) -> str:
    """'20220' / '20-220' / '020220' -> '020220'."""
    return re.sub(r"\D", "", str(num or "")).zfill(6)


def brand(name: str) -> str:
    """'ULTRAVIST 300 IN PLASTIC CONTAINER' -> 'ULTRAVIST'; 'ULTRAVIST (PHARMACY BULK)' -> 'ULTRAVIST'."""
    toks = re.findall(r"[A-Z0-9][A-Z0-9\-]*", norm_name(name))
    toks = [t for t in toks if not t.isdigit()]
    return toks[0] if toks else ""


def ingredients(s: str) -> list[str]:
    return [norm_name(p) for p in (s or "").split(";") if p.strip()]


def _iso(d) -> str:
    return "" if d is None or d != d else d.strftime("%Y-%m-%d")  # d != d: NaT


def _unit(v) -> list[float]:
    a = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(a))
    return (a / n if n else a).round(6).tolist()  # rounded: stable fingerprints across runs


# ---------------------------------------------------------------------------------------------

def _srlc(g: Graph, rows: list[dict]) -> dict[str, list[str]]:
    """Drug / Ingredient / Application / SafetyChange nodes. Returns application id -> drug ids."""
    by_app: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_app[norm_app(r["application_number"])].append(r)
    app_drugs: dict[str, list[str]] = {}
    for app, rs in sorted(by_app.items()):
        app_id = g.node("Application", f"app:{app}", number=app,
                        app_type=next((r["application_type"] for r in rs if r.get("application_type")), ""))
        inherited = next((ingredients(r["active_ingredient"]) for r in rs if ingredients(r["active_ingredient"])), [])
        drugs = []
        for r in rs:
            name = norm_name(r["drug_name"])
            did = g.node("Drug", f"drug:{name}", name=name, brand=brand(name))
            drugs.append(did)
            g.edge("UNDER_APPLICATION", did, app_id)
            ings = ingredients(r["active_ingredient"])
            if not ings and inherited:  # resolved from a sibling product of the same application
                g.nodes[did]["ingredient_inferred"] = True
            for ing in ings or inherited:
                g.edge("HAS_INGREDIENT", did, g.node("Ingredient", f"ing:{ing}", name=ing))
        app_drugs[app_id] = sorted(set(drugs))

        events: dict[str, list[dict]] = defaultdict(list)  # one safety change per (application, date)
        for r in rs:
            events[r["supplement_date"]].append(r)
        for date, ev in events.items():
            cid = g.node("SafetyChange", f"chg:{app}|{date}", application=app, supplement_date=date,
                         date=_iso(_date(date)), database_updated=max(e["database_updated"] for e in ev),
                         period=ev[0].get("period", ""), products=len(ev),
                         link=sorted({e.get("link", "") for e in ev})[0])
            g.edge("ON_APPLICATION", cid, app_id)
            for e in ev:
                g.edge("CHANGED", cid, f"drug:{norm_name(e['drug_name'])}")

        # renamed products: at a later date every product name has a brand never seen before
        seen: set[str] = set()
        prev: list[str] = []
        for date in sorted(events, key=lambda d: (_date(d) is None or _date(d) != _date(d), _date(d))):
            names = sorted({norm_name(e["drug_name"]) for e in events[date]})
            brands = {brand(n) for n in names}
            if seen and not (brands & seen):
                for old in prev:
                    for new in names:
                        g.edge("RENAMED_TO", f"drug:{old}", f"drug:{new}")
            seen |= brands
            prev = names
    for did in {d for ds in app_drugs.values() for d in ds}:
        g.nodes[did]["applications"] = sorted(a[4:] for a, ds in app_drugs.items() if did in ds)
    return app_drugs


def _supplement(g: Graph, app: str, supp: str) -> str:
    app_id = g.node("Application", f"app:{app}", number=app)
    sid = g.node("Supplement", f"supp:{app}/{supp}", application=app, number=supp)
    g.edge("HAS_SUPPLEMENT", app_id, sid)
    return sid


def _section_vector(chunks: list[tuple[dict, list[float]]]) -> list[float]:
    return _unit(np.mean([np.asarray(v, dtype=np.float32) for _, v in chunks], axis=0))


def _letters(g: Graph, chunks: list[tuple[dict, list[float]]]) -> dict[tuple[str, str], dict]:
    """Letter nodes (+ one text node each, with its vector). Returns (app, supp) -> letter node."""
    by_file: dict[str, list] = defaultdict(list)
    for p, v in chunks:
        by_file[p["source_file"]].append((p, v))
    by_pair: dict[tuple[str, str], dict] = {}
    for f, cs in sorted(by_file.items()):
        cs.sort(key=lambda c: c[0]["chunk_idx"])
        p0 = cs[0][0]
        lid = g.node("Letter", f"letter:{f}", file=f, letter_date=p0.get("doc_date", ""),
                     date=_iso(_date(p0.get("doc_date", ""))), approval_type=p0.get("approval_type", ""),
                     safety_labeling_change=bool(p0.get("safety_labeling_change")),
                     chunks=len(cs), pages=max(c[0]["page"] for c in cs))
        for app, supp in zip(p0["applications"], p0["supplements"]):
            g.edge("APPROVES", lid, _supplement(g, norm_app(app), supp))
            by_pair[(norm_app(app), supp)] = g.nodes[lid]
        tid = g.node("Section", f"sec:{f}|L", kind="letter", doc=f, section_key="L", title="Approval letter",
                     page=1, chunks=len(cs), text=" ".join(c[0]["text"] for c in cs)[:600],
                     status="letter", embedding=_section_vector(cs))
        g.edge("HAS_TEXT", lid, tid)
    return by_pair


def _labels(g: Graph, chunks: list[tuple[dict, list[float]]], letters: dict, app_drugs: dict) -> None:
    by_file: dict[str, list] = defaultdict(list)
    for p, v in chunks:
        by_file[p["source_file"]].append((p, v))
    versions = []
    for f, cs in by_file.items():
        p0 = cs[0][0]
        apps = [norm_app(a) for a in p0["applications"]]
        pairs = list(zip(apps, p0["supplements"]))
        blocks = {c[0]["label_block"]: c[0] for c in cs}
        revised = blocks[min(blocks)].get("revised", "")
        letter = next((letters[pr] for pr in pairs if pr in letters), None)
        date = _date(letter["letter_date"]) if letter else _revised(revised)
        versions.append((f, cs, apps, pairs, blocks, revised, letter, date))
    # oldest first: letter signing date, else the label's own 'Revised' date, then supplement number
    versions.sort(key=lambda v: (v[7] is None or v[7] != v[7], v[7] if v[7] == v[7] else 0,
                                 int(v[3][0][1].split("-")[-1]) if v[3] else 0, v[0]))

    prev_by_app: dict[str, tuple[str, dict]] = {}  # primary application -> (label id, {(block, key): text})
    n_by_app: dict[str, int] = defaultdict(int)
    for f, cs, apps, pairs, blocks, revised, letter, date in versions:
        primary = apps[0] if apps else ""
        n_by_app[primary] += 1
        products = [blocks[b].get("product", "") for b in sorted(blocks)]
        lid = g.node("LabelVersion", f"label:{f}", file=f, revised=revised, date=_iso(date),
                     date_source="letter" if letter else ("label" if date is not None and date == date else "unknown"),
                     version_no=n_by_app[primary], products=products,
                     supplements=[f"{a}/{s}" for a, s in pairs], chunks=len(cs), pages=max(c[0]["page"] for c in cs))
        for app, supp in pairs:
            g.edge("FOR_SUPPLEMENT", lid, _supplement(g, app, supp))

        # label product -> drug products of the label's applications with the same brand
        brands = {brand(re.sub(r"\(.*?\)", "", p)) for p in products} - {"", "LABEL"} - _GENERIC_WORDS
        linked = False
        for app in apps:
            for did in app_drugs.get(f"app:{app}", []):
                if g.nodes[did]["brand"] in brands:
                    g.edge("HAS_LABEL_VERSION", did, lid)
                    linked = True
        if not linked:  # not in the SrLC data (yet): the label itself names the product
            for b in sorted(brands):
                did = g.node("Drug", f"drug:{b}", name=b, brand=b, source="label")
                g.nodes[did].setdefault("applications", apps)
                g.edge("HAS_LABEL_VERSION", did, lid)
                for app in apps:
                    g.edge("UNDER_APPLICATION", did, g.node("Application", f"app:{app}", number=app))

        sections: dict[tuple[int, str], list] = defaultdict(list)
        for p, v in cs:
            sections[(p["label_block"], p["section_key"])].append((p, v))
        prev = prev_by_app.get(primary)
        texts = {}
        for (blk, key), sc in sorted(sections.items()):
            sc.sort(key=lambda c: c[0]["chunk_idx"])
            text = "\n".join(c[0]["text"] for c in sc)
            texts[(blk, key)] = text
            if prev is None:
                status = "first version"
            elif (blk, key) not in prev[1]:
                status = "new"
            else:
                status = "unchanged" if prev[1][(blk, key)] == text else "changed"
            sid = g.node("Section", f"sec:{f}|{blk}|{key}", kind="label", doc=f, label_block=blk,
                         product=blocks[blk].get("product", ""), section_key=key,
                         title=sc[0][0]["section_title"], page=sc[0][0]["page"], chunks=len(sc),
                         text=text[:600], status=status, embedding=_section_vector(sc))
            g.edge("HAS_SECTION", lid, sid)
            if prev is not None and (blk, key) in prev[1]:
                g.edge("PREVIOUS_VERSION", sid, f"sec:{g.nodes[prev[0]]['file']}|{blk}|{key}")
        if prev is not None:
            g.edge("NEXT_VERSION", prev[0], lid)
            g.nodes[lid]["sections_changed"] = sum(
                1 for k, t in texts.items() if k in prev[1] and prev[1][k] != t) + sum(1 for k in texts if k not in prev[1])
        prev_by_app[primary] = (lid, texts)


def _evidence(g: Graph, letters: dict) -> None:
    """SrLC change -> the approval letter of the same application signed on the SrLC supplement date."""
    by_app_date: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (app, _), lt in letters.items():
        by_app_date[(app, lt["letter_date"])].add(lt["id"])
    for nid, n in list(g.nodes.items()):
        if n["label"] == "SafetyChange":
            for lid in sorted(by_app_date.get((n["application"], n["supplement_date"]), ())):
                g.edge("EVIDENCED_BY", nid, lid)


def build_graph(srlc_rows: list[dict], label_chunks: list[tuple[dict, list[float]]],
                letter_chunks: list[tuple[dict, list[float]]]) -> Graph:
    """The whole knowledge graph from the three vector collections' payloads (+ chunk vectors)."""
    g = Graph()
    app_drugs = _srlc(g, srlc_rows)
    letters = _letters(g, letter_chunks)
    _labels(g, label_chunks, letters, app_drugs)
    _evidence(g, letters)
    return g
