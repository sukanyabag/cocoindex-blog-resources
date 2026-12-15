"""Interactive graph view (vis-network in an iframe): drag, zoom, hover, click a node for its properties.

Nodes and edges may carry `change` = 'added' | 'edited' | 'removed'. Then the view can replay the update:
it starts from the graph as it was (removed items in red, added ones hidden), then removes, adds
and flashes the edited items one after another, ending on the graph as it is now.

vis-network is inlined from the copy bundled with pyvis (works offline), else loaded from a CDN.
"""

from __future__ import annotations

import html
import json
from functools import lru_cache
from pathlib import Path

import streamlit as st

from backend.kg.schema import NODE_LABELS

CHANGE_COLORS = {"added": "#2e7d32", "edited": "#f9a825", "removed": "#c62828"}
CDN = "https://unpkg.com/vis-network@9.1.2/standalone/umd/vis-network.min.js"


@lru_cache(maxsize=1)
def _vis_js() -> str:
    try:
        import pyvis
        p = Path(pyvis.__file__).parent / "lib" / "vis-9.1.2" / "vis-network.min.js"
        return p.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return ""


def _script_json(obj) -> str:
    return json.dumps(obj, default=str).replace("</", "<\\/")


def _tooltip(n: dict) -> str:
    keep = {k: v for k, v in n.items() if k not in ("label", "id", "text", "change", "_caption", "_dim")}
    lines = [f"{n['label']}: {n.get('_caption', n['id'])}"] + [f"{k}: {str(v)[:80]}" for k, v in keep.items()]
    if n.get("text"):
        lines.append("text: " + n["text"][:240] + "…")
    return "\n".join(lines[:14])


def render(nodes: list[dict], edges: list[tuple[str, str, str, str | None]], height: int = 620,
           replay: bool = False, focus: list[str] | None = None) -> None:
    """nodes: snapshot dicts (+ '_caption', optional 'change', '_dim'); edges: (type, src, dst, change)."""
    vn, ve = [], []
    for n in nodes:
        base = NODE_LABELS.get(n["label"], ("#90a4ae", ""))[0]
        ch = n.get("change")
        border = CHANGE_COLORS.get(ch, "#ffffff" if not n.get("_dim") else "#eceff1")
        vn.append({
            "id": n["id"], "label": n.get("_caption", n["id"])[:34], "title": _tooltip(n), "group": n["label"],
            "change": ch, "props": {k: v for k, v in n.items() if not k.startswith("_")},
            "color": {"background": "#eceff1" if n.get("_dim") else base, "border": border,
                      "highlight": {"background": base, "border": "#212121"}},
            "borderWidth": 5 if ch else (3 if focus and n["id"] in focus else 1),
            "shapeProperties": {"borderDashes": [6, 4] if ch == "removed" else False},
            "font": {"color": "#9e9e9e" if n.get("_dim") else "#263238", "size": 13},
            "shape": "dot", "size": 22 if focus and n["id"] in focus else (16 if n["label"] != "Section" else 10),
        })
    for t, s, d, ch in edges:
        name = t.replace("_", " ").lower()
        ve.append({"id": f"{t}|{s}|{d}", "from": s, "to": d, "title": name, "change": ch,
                   **({"label": name} if len(edges) <= 30 else {}),
                   "arrows": "to", "dashes": ch == "removed", "width": 3 if ch else 1,
                   "color": {"color": CHANGE_COLORS.get(ch, "#b0bec5")},
                   "font": {"size": 9, "color": "#78909c", "strokeWidth": 0, "align": "middle"}})
    legend = "".join(f'<span class="lg"><i style="background:{c}"></i>{html.escape(lab)}</span>'
                     for lab, (c, _) in NODE_LABELS.items() if any(n["label"] == lab for n in nodes))
    if any(n.get("change") for n in nodes) or any(e[3] for e in edges):
        legend += "".join(f'<span class="lg"><i style="background:#fff;border:3px solid {c}"></i>{lab}</span>'
                          for lab, c in CHANGE_COLORS.items())
    js = _vis_js()
    lib = f"<script>{js}</script>" if js else f'<script src="{CDN}"></script>'
    controls = ('<button id="play">▶ Replay the update</button> <button id="before">Before</button> '
                '<button id="after">After</button> <span id="msg"></span>') if replay else ""
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8">{lib}
<style>
 body{{margin:0;font-family:Segoe UI,Arial,sans-serif;font-size:13px;color:#263238}}
 #wrap{{display:flex;gap:8px}} #net{{flex:1;height:{height - 60}px;border:1px solid #e0e0e0;border-radius:8px}}
 #side{{width:260px;height:{height - 60}px;overflow:auto;border:1px solid #e0e0e0;border-radius:8px;padding:8px;
        box-sizing:border-box;background:#fafafa}}
 #side h4{{margin:0 0 6px 0}} #side td{{vertical-align:top;padding:1px 4px;word-break:break-word}}
 #side td:first-child{{color:#78909c;white-space:nowrap}}
 .lg{{margin-right:10px;white-space:nowrap}} .lg i{{display:inline-block;width:11px;height:11px;border-radius:50%;
       margin-right:4px;vertical-align:-1px;box-sizing:border-box}}
 #bar{{padding:4px 0 6px 0}} button{{border:1px solid #b0bec5;background:#fff;border-radius:6px;padding:3px 10px;
       cursor:pointer}} button:hover{{background:#eceff1}} #msg{{color:#546e7a;margin-left:8px}}
 div.vis-tooltip{{white-space:pre-wrap;max-width:380px;font-size:12px}}
</style></head><body>
<div id="bar">{legend}</div>
<div id="bar">{controls}</div>
<div id="wrap"><div id="net"></div><div id="side"><h4>Click a node</h4>
<div style="color:#78909c">Its properties show here. Drag to move, scroll to zoom, hover for a summary.</div></div></div>
<script>
const NODES = {_script_json(vn)}, EDGES = {_script_json(ve)};
const nodes = new vis.DataSet(), edges = new vis.DataSet();
function before() {{
  nodes.clear(); edges.clear();
  nodes.add(NODES.filter(n => n.change !== "added").map(n => n.change === "edited"
      ? Object.assign({{}}, n, {{borderWidth: 1, color: Object.assign({{}}, n.color, {{border: "#ffffff"}})}}) : n));
  edges.add(EDGES.filter(e => e.change !== "added"));
}}
function after() {{
  nodes.clear(); edges.clear();
  nodes.add(NODES.filter(n => n.change !== "removed")); edges.add(EDGES.filter(e => e.change !== "removed"));
}}
const REPLAY = {str(replay).lower()};
REPLAY ? after() : (nodes.add(NODES), edges.add(EDGES));
const net = new vis.Network(document.getElementById("net"), {{nodes, edges}}, {{
  physics: {{solver: "forceAtlas2Based", forceAtlas2Based: {{gravitationalConstant: -60, springLength: 110}},
            stabilization: {{iterations: 250}}}},
  interaction: {{hover: true, tooltipDelay: 120, navigationButtons: true}},
  edges: {{smooth: {{type: "continuous"}}}}
}});
net.once("stabilizationIterationsDone", () => net.setOptions({{physics: {{stabilization: false}}}}));
const esc = s => String(s).replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
net.on("click", p => {{
  if (!p.nodes.length) return;
  const n = NODES.find(x => x.id === p.nodes[0]); if (!n) return;
  const rows = Object.entries(n.props).filter(([k]) => k !== "label")
    .map(([k, v]) => `<tr><td>${{esc(k)}}</td><td>${{esc(typeof v === "object" ? JSON.stringify(v) : v)}}</td></tr>`).join("");
  const nb = net.getConnectedNodes(n.id).length;
  document.getElementById("side").innerHTML = `<h4>${{esc(n.label)}} <small style="color:#78909c">${{esc(n.group)}}</small></h4>` +
    (n.change ? `<div style="color:${{ {{added:"#2e7d32",edited:"#f9a825",removed:"#c62828"}}[n.change] }}"><b>${{n.change}}</b> in this sync</div>` : "") +
    `<div style="color:#78909c">${{nb}} connected node(s)</div><table>${{rows}}</table>`;
}});
if (REPLAY) {{
  const msg = document.getElementById("msg"), sleep = ms => new Promise(r => setTimeout(r, ms));
  document.getElementById("before").onclick = () => {{ before(); msg.textContent = "Before this sync"; }};
  document.getElementById("after").onclick = () => {{ after(); msg.textContent = "After this sync"; }};
  document.getElementById("play").onclick = async () => {{
    before(); msg.textContent = "Before this sync"; await sleep(1200);
    const gone = NODES.filter(n => n.change === "removed"), goneE = EDGES.filter(e => e.change === "removed");
    if (gone.length || goneE.length) {{ msg.textContent = `Removing ${{gone.length}} node(s), ${{goneE.length}} relationship(s)…`;
      edges.remove(goneE.map(e => e.id)); for (const n of gone) {{ nodes.remove(n.id); await sleep(60); }} await sleep(500); }}
    const add = NODES.filter(n => n.change === "added"), addE = EDGES.filter(e => e.change === "added");
    msg.textContent = `Adding ${{add.length}} node(s), ${{addE.length}} relationship(s)…`;
    const step = Math.max(15, Math.min(140, 2500 / Math.max(add.length, 1)));
    for (const n of add) {{ nodes.add(n); edges.add(addE.filter(e => (e.from === n.id || e.to === n.id) && !edges.get(e.id)
        && nodes.get(e.from) && nodes.get(e.to))); await sleep(step); }}
    edges.add(addE.filter(e => !edges.get(e.id)));
    const ed = NODES.filter(n => n.change === "edited");
    if (ed.length) {{ msg.textContent = `Updating ${{ed.length}} node(s)…`; nodes.update(ed); }}
    await sleep(400); msg.textContent = "After this sync: the graph updated itself";
  }};
}}
</script></body></html>"""
    st.iframe(page, height=height)  # all data in the page is escaped (JSON, side panel, legend)
