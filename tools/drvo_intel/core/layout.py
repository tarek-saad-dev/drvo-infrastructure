"""Deterministic clustered layout for the module universe (precomputed, so the
browser never runs a force simulation on hundreds of nodes)."""
import math

import networkx as nx


def compute_layout(km, seed=11):
    mods = km.modules
    doms = [d for d in km.domains.values() if d["modules"]]
    radius = {d["id"]: 70 * math.sqrt(len(d["modules"])) + 60 for d in doms}
    dg = nx.Graph()
    for d in doms:
        dg.add_node(d["id"])
    for e in km.domain_edges:
        if dg.has_edge(e["s"], e["t"]):
            dg[e["s"]][e["t"]]["weight"] += e["w"]
        else:
            dg.add_edge(e["s"], e["t"], weight=e["w"])
    for u, v, data in dg.edges(data=True):
        data["weight"] = math.log1p(data["weight"])
    pos = nx.spring_layout(dg, weight="weight", seed=seed, k=1.6, iterations=300)
    total = sum(radius.values())
    centers = {k: [v[0] * total * 0.3, v[1] * total * 0.3] for k, v in pos.items()}
    # push overlapping domain circles apart
    ids = list(centers)
    for _ in range(400):
        moved = False
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                ax, ay = centers[a]
                bx, by = centers[b]
                dx, dy = bx - ax, by - ay
                dist = math.hypot(dx, dy) or 0.01
                need = radius[a] + radius[b] + 120
                if dist < need:
                    push = (need - dist) / 2
                    ux, uy = dx / dist, dy / dist
                    centers[a] = [ax - ux * push, ay - uy * push]
                    centers[b] = [bx + ux * push, by + uy * push]
                    moved = True
        if not moved:
            break
    for d in doms:
        did = d["id"]
        g = nx.Graph()
        g.add_nodes_from(d["modules"])
        for (s, t, et), e in km._edges.items():
            if s in g and t in g and s != t:
                g.add_edge(s, t)
        # hubs (most dependents) toward the centre
        p = nx.spring_layout(g, seed=seed, k=1.2 / math.sqrt(max(len(g), 1)), iterations=200)
        cx, cy = centers[did]
        r = radius[did] - 40
        maxn = max((math.hypot(*v) for v in p.values()), default=1) or 1
        for n, (x, y) in p.items():
            mods[n]["x"] = round(cx + x / maxn * r, 1)
            mods[n]["y"] = round(cy + y / maxn * r, 1)
        d["x"], d["y"], d["r"] = round(cx, 1), round(cy, 1), round(radius[did], 1)
