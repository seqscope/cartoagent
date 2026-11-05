"""Sankey spec normalisation for `cartoagent report`.

Accepted JSON shapes (from `cartoagent sankey` or written by hand):

1. nodes/links (preferred)::

     {"title": "...", "unit": "molecules", "stages": ["Cell clusters", "Factors"],
      "nodes": [{"id": "a:12", "label": "Podocyte", "stage": 0, "color": "#1f77b4"}, ...],
      "links": [{"source": "a:12", "target": "b:27", "value": 3120.5, "color": "..."}, ...]}

   `source`/`target` are node ids or 0-based node indices. `stage` (alias `column`, `layer`) is
   optional; without it, stages come from the longest path from a source node. Extra keys are kept.

2. plotly-style: ``{"node": {"label": [...], "color": [...]}, "link": {"source": [...],
   "target": [...], "value": [...]}}``, optionally wrapped as ``{"data": [{"type": "sankey", ...}]}``.

`normalize_sankey` returns the nodes/links form with integer source/target indices and stages.
"""

import json
from pathlib import Path


def load_sankey(path):
    try:
        obj = json.loads(Path(path).read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON: {e}") from e
    return normalize_sankey(obj)


def _plotly_to_nodes_links(obj):
    if "data" in obj and isinstance(obj["data"], list):
        tr = next((t for t in obj["data"] if isinstance(t, dict) and t.get("type", "sankey") == "sankey"), None)
        if tr is None:
            raise ValueError("no sankey trace in 'data'")
        title = obj.get("layout", {}).get("title")
        if isinstance(title, dict):
            title = title.get("text")
        obj = dict(tr, title=obj.get("title") or title)
    node, link = obj.get("node") or {}, obj.get("link") or {}
    labels = list(node.get("label") or [])
    colors = node.get("color")
    n = len(labels) or (max(list(link.get("source", [])) + list(link.get("target", [])) + [-1]) + 1)
    nodes = [{"id": i, "label": labels[i] if i < len(labels) else str(i)} for i in range(n)]
    if isinstance(colors, list):
        for i, c in enumerate(colors[:n]):
            nodes[i]["color"] = c
    lc = link.get("color")
    src, tgt, val = link.get("source") or [], link.get("target") or [], link.get("value") or []
    if not (len(src) == len(tgt) == len(val)):
        raise ValueError("link source/target/value lengths differ")
    links = [{"source": s, "target": t, "value": v} for s, t, v in zip(src, tgt, val)]
    if isinstance(lc, list):
        for i, c in enumerate(lc[:len(links)]):
            links[i]["color"] = c
    out = {k: v for k, v in obj.items() if k not in ("node", "link", "type", "data", "layout")}
    out.update(nodes=nodes, links=links)
    return out


def _is_ca_sankey(obj):
    nodes, links = obj.get("nodes"), obj.get("links")
    return (isinstance(nodes, list) and isinstance(links, list) and nodes and isinstance(nodes[0], dict)
            and "layer" in nodes[0] and "K" in nodes[0]
            and all(isinstance(ln, dict) and "layer_from" in ln and "K_to" in ln for ln in links))


def _ca_sankey_to_nodes_links(obj):
    """`cartoagent sankey` JSON (nodes keyed by layer + K with column/pct; links by layer_from/K_from ->
    layer_to/K_to with mass) -> the nodes/links form. Labels get the column share like the PNG."""
    def key(layer, k):
        return f"{layer}:{int(k)}"
    nodes = []
    for n in obj["nodes"]:
        nn = dict(n, id=key(n["layer"], n["K"]), name=str(n.get("label")))
        pct = n.get("pct")
        if isinstance(pct, (int, float)) and not isinstance(pct, bool):
            nn["label"] = f"{n.get('label')} {100 * pct:.0f}%"
        if "column" in n:
            nn["stage"] = n["column"]
        nodes.append(nn)
    links = [dict(ln, source=key(ln["layer_from"], ln["K_from"]), target=key(ln["layer_to"], ln["K_to"]),
                  value=ln.get("value", ln.get("mass"))) for ln in obj["links"]]
    out = {k: v for k, v in obj.items() if k not in ("nodes", "links", "plotly")}
    if not isinstance(out.get("stages"), list) and isinstance(obj.get("titles"), list):
        out["stages"] = obj["titles"]
    out.setdefault("unit", "molecules (posterior-weighted)" if obj.get("mode") == "soft" else "molecules")
    out.update(nodes=nodes, links=links)
    return out


def normalize_sankey(obj):
    if not isinstance(obj, dict):
        raise ValueError("the Sankey spec must be a JSON object")
    if _is_ca_sankey(obj):
        obj = _ca_sankey_to_nodes_links(obj)
    if "nodes" not in obj and ("node" in obj or "data" in obj):
        obj = _plotly_to_nodes_links(obj)
    nodes_in, links_in = obj.get("nodes"), obj.get("links")
    if not isinstance(nodes_in, list) or not isinstance(links_in, list) or not nodes_in:
        raise ValueError("needs non-empty 'nodes' and a 'links' list (or plotly node/link)")
    nodes, index = [], {}
    for i, n in enumerate(nodes_in):
        if not isinstance(n, dict):
            n = {"id": n, "label": str(n)}
        nid = n.get("id", i)
        if str(nid) in index:
            raise ValueError(f"duplicate node id {nid!r}")
        index[str(nid)] = i
        nn = dict(n)
        nn["id"] = str(nid)
        nn["label"] = str(n.get("label", n.get("name", nid)))
        st = n.get("stage", n.get("column", n.get("layer_index")))
        nn["stage"] = int(st) if isinstance(st, (int, float)) and not isinstance(st, bool) else None
        nodes.append(nn)

    def ref(x):
        if isinstance(x, bool):
            raise ValueError(f"bad node reference {x!r}")
        if str(x) in index:
            return index[str(x)]
        if isinstance(x, int) and 0 <= x < len(nodes):
            return x
        raise ValueError(f"link refers to unknown node {x!r}")

    links = []
    for ln in links_in:
        if not isinstance(ln, dict):
            raise ValueError("each link must be an object with source, target, value")
        if ln.get("value") is None:
            raise ValueError(f"link without a 'value': {ln!r}"[:200])
        try:
            v = float(ln["value"])
        except (TypeError, ValueError) as e:
            raise ValueError(f"link value is not a number: {ln.get('value')!r}") from e
        if v < 0:
            raise ValueError("link values must be >= 0")
        if v == 0:
            continue
        s, t = ref(ln.get("source")), ref(ln.get("target"))
        if s == t:
            raise ValueError(f"self link on node {nodes[s]['id']}")
        links.append(dict(ln, source=s, target=t, value=v))
    _assign_stages(nodes, links)
    out = {k: v for k, v in obj.items() if k not in ("nodes", "links")}
    out.update(nodes=nodes, links=links)
    stages = obj.get("stages")
    n_st = max(n["stage"] for n in nodes) + 1
    out["stages"] = [str(s) for s in stages][:n_st] + [""] * max(0, n_st - len(stages)) \
        if isinstance(stages, list) else [""] * n_st
    return out


def _assign_stages(nodes, links):
    """Fill missing stages with the longest-path depth from source nodes (cycles -> error)."""
    if all(n["stage"] is not None for n in nodes):
        return
    n = len(nodes)
    out_edges = [[] for _ in range(n)]
    indeg = [0] * n
    for ln in links:
        out_edges[ln["source"]].append(ln["target"])
        indeg[ln["target"]] += 1
    depth = [0] * n
    queue = [i for i in range(n) if indeg[i] == 0]
    seen = 0
    while queue:
        i = queue.pop()
        seen += 1
        for j in out_edges[i]:
            depth[j] = max(depth[j], depth[i] + 1)
            indeg[j] -= 1
            if indeg[j] == 0:
                queue.append(j)
    if seen < n:
        raise ValueError("links form a cycle; give each node a 'stage'")
    for i, nd in enumerate(nodes):
        if nd["stage"] is None:
            nd["stage"] = depth[i]
