"""DRVO Software Intelligence — shared, project-agnostic knowledge model.

Project adapters (Odoo, Casher, Jadwalak, ...) populate domains, modules,
typed edges with source evidence, components (models) and lazy detail.
This module computes graph metrics and writes the files every visual reads:

  graph.json            modules + aggregated typed edges + domains + metrics
  models.json           component index (owner, kind, extenders, relations)
  detail/<domain>.json  per-module deep facts, lazy-loaded by the explorer
"""
import datetime as _dt
import json
from collections import defaultdict
from pathlib import Path

import networkx as nx

EDGE_TYPES = {
    "depends": "Declared dependency (manifest)",
    "extends": "Extends a model owned by the target",
    "mixin": "Uses an abstract mixin owned by the target",
    "delegates": "Delegation inheritance (_inherits)",
    "relates": "Relational field pointing to a target model",
    "calls": "Code reads env['model'] owned by the target",
    "view_inherit": "UI view/template inherits target's view",
    "ui_ref": "Menu placed under target's menu",
    "frontend": "JavaScript imports from target",
    "security": "Access rule on a model owned by the target",
}
MAX_EVIDENCE = 6


class KnowledgeModel:
    def __init__(self, meta):
        self.meta = dict(meta)
        self.domains = {}
        self.modules = {}
        self._edges = {}
        self.models = {}
        self.unresolved_models = {}
        self.module_detail = {}
        self.flowdata = None

    def add_domain(self, did, title, color):
        self.domains[did] = {"id": did, "title": title, "color": color, "modules": []}

    def add_module(self, name, domain, attrs):
        self.modules[name] = {"name": name, "domain": domain, **attrs}
        self.domains[domain]["modules"].append(name)

    def add_edge(self, s, t, etype, file, line, detail, weight=1, key=None):
        k = (s, t, etype)
        e = self._edges.get(k)
        if e is None:
            e = self._edges[k] = {"s": s, "t": t, "type": etype, "w": 0, "keys": set(), "ev": []}
        kk = key if key is not None else (file, line, detail)
        if kk in e["keys"]:
            return
        e["keys"].add(kk)
        e["w"] += weight
        if len(e["ev"]) < MAX_EVIDENCE:
            e["ev"].append({"f": file, "l": line, "d": detail})

    # ------------------------------------------------------------------ metrics
    def finalize(self):
        mods = self.modules
        dep = nx.DiGraph()
        dep.add_nodes_from(mods)
        for (s, t, et), e in self._edges.items():
            if et == "depends" and t in mods:
                dep.add_edge(s, t)
        missing_deps = sorted({(s, t) for (s, t, et) in self._edges if et == "depends" and t not in mods})
        rev = dep.reverse(copy=False)
        try:
            order = list(nx.topological_sort(rev))
            level = {}
            for n in order:  # level 0 = no dependencies
                preds = list(dep.successors(n))
                level[n] = 0 if not preds else 1 + max(level.get(p, 0) for p in preds)
        except nx.NetworkXUnfeasible:
            level = {n: 0 for n in mods}
            self.meta["cycles"] = [list(c) for c in nx.simple_cycles(dep)][:20]
        interact = nx.DiGraph()
        interact.add_nodes_from(mods)
        for (s, t, et), e in self._edges.items():
            if t in mods and s != t:
                w = interact.get_edge_data(s, t, {}).get("weight", 0) + e["w"]
                interact.add_edge(s, t, weight=w)
        btw = nx.betweenness_centrality(dep, k=min(200, len(dep)), seed=7) if len(dep) > 2 else {}
        for n, m in mods.items():
            anc = nx.descendants(rev, n)  # everything that (transitively) depends on n
            m["metrics"] = {
                "level": level.get(n, 0),
                "deps_direct": dep.out_degree(n),
                "deps_all": len(nx.descendants(dep, n)),
                "dependents_direct": dep.in_degree(n),
                "dependents_all": len(anc),
                "interact_in": int(interact.in_degree(n, weight="weight")),
                "interact_out": int(interact.out_degree(n, weight="weight")),
                "betweenness": round(btw.get(n, 0.0), 5),
            }
            dset = {mods[d]["domain"] for d in m["depends"] if d in mods}
            m["bridge"] = bool(m.get("auto_install")) and len(dset | {m["domain"]}) >= 2 and len(m["depends"]) >= 2
        # domain-level aggregation
        dom_edges = defaultdict(lambda: defaultdict(int))
        for (s, t, et), e in self._edges.items():
            if t not in mods:
                continue
            ds, dt = mods[s]["domain"], mods[t]["domain"]
            if ds != dt:
                dom_edges[(ds, dt)][et] += e["w"]
        self.domain_edges = [{"s": s, "t": t, "types": dict(v), "w": sum(v.values())} for (s, t), v in dom_edges.items()]
        for d in self.domains.values():
            d["modules"].sort()
            d["count"] = len(d["modules"])
            d["loc"] = sum(mods[m]["stats"].get("py_loc", 0) for m in d["modules"])
        self.meta["missing_dependencies"] = [{"module": s, "missing": t} for s, t in missing_deps]
        self.meta["generated_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        self.meta["edge_types"] = EDGE_TYPES
        tot = defaultdict(int)
        for m in mods.values():
            for k, v in m["stats"].items():
                tot[k] += v
        type_counts = defaultdict(int)
        for e in self._edges.values():
            type_counts[e["type"]] += 1
        self.meta["totals"] = {
            "modules": len(mods), "domains": len([d for d in self.domains.values() if d["count"]]),
            "models_defined": len(self.models),
            "model_classes": sum(len(d["models"]) for d in self.module_detail.values()),
            "fields": sum(len(c["fields"]) for d in self.module_detail.values() for c in d["models"]),
            "methods": sum(len(c["methods"]) for d in self.module_detail.values() for c in d["models"]),
            "routes": sum(len(c["routes"]) for d in self.module_detail.values() for c in d["controllers"]),
            "views": sum(len(d["xml"].get("views", [])) for d in self.module_detail.values()),
            "qweb_templates": sum(len(d["xml"].get("qweb", [])) for d in self.module_detail.values()),
            "menus": sum(len(d["xml"].get("menus", [])) for d in self.module_detail.values()),
            "actions": sum(len(d["xml"].get("actions", [])) for d in self.module_detail.values()),
            "crons": sum(len(d["xml"].get("crons", [])) for d in self.module_detail.values()),
            "access_rules": sum(len(d["acl"]) for d in self.module_detail.values()),
            "groups": sum(len(d["xml"].get("groups", [])) for d in self.module_detail.values()),
            "edges_by_type": dict(type_counts),
            **{k: v for k, v in tot.items()},
        }
        self.meta["unresolved_models"] = len(self.unresolved_models)

    # ------------------------------------------------------------------- output
    def write(self, out):
        out.mkdir(parents=True, exist_ok=True)
        (out / "detail").mkdir(exist_ok=True)
        edges = []
        for e in self._edges.values():
            edges.append({"s": e["s"], "t": e["t"], "type": e["type"], "w": e["w"], "ev": e["ev"]})
        graph = {"meta": self.meta, "domains": list(self.domains.values()), "modules": list(self.modules.values()),
                 "edges": edges, "domain_edges": self.domain_edges}
        dump(out / "graph.json", graph)
        dump(out / "models.json", {"models": self.models, "unresolved": self.unresolved_models})
        if self.flowdata:
            import shutil
            shutil.rmtree(out / "flows", ignore_errors=True)
            (out / "flows").mkdir()
            dump(out / "flows" / "methods.json", self.flowdata["index"])
            dump(out / "flows" / "entries.json", {k: v for k, v in self.flowdata.items() if k != "index"})
        for did, d in self.domains.items():
            if d["modules"]:
                dump(out / "detail" / f"{did}.json", {m: self.module_detail[m] for m in d["modules"]})


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=list))
