"""Odoo adapter, stage 3: modeled business workflows from static analysis.

Entry points are what a user or the scheduler can trigger: object buttons in
views, server actions and scheduled jobs. Each is expanded into an ordered step
list by following the method's override chain across the INSTALLED modules
(ordered by dependency, the way Odoo builds a model class) and the calls each
implementation makes on itself, related records and env['model'].

This is a MODEL of execution, not a runtime trace: conditions, loops and
dynamic dispatch are not evaluated. Every step links to its source lines.

The browser runs the same algorithm (site/index.html, FlowEngine) so a viewer
can change the set of installed modules; this Python copy is the reference
used to test it and to rank featured flows.
"""
import re
from collections import defaultdict

MAX_STEPS = 90
MAX_DEPTH = 3
CODE_CALL = re.compile(r"\b(?:records?|model|self|env\[['\"][\w.]+['\"]\])\s*\.\s*([A-Za-z_]\w*)\s*\(")
TYPICAL_APPS = ["sale_management", "stock", "account", "purchase", "crm"]


def install_set(apps, modules):
    """Modules Odoo would install for these apps: dependency closure plus auto_install fix-point."""
    inst = set()

    def add(m):
        if m in inst or m not in modules:
            return
        inst.add(m)
        for d in modules[m]["depends"]:
            add(d)
    for a in apps:
        add(a)
    changed = True
    while changed:
        changed = False
        for name, m in modules.items():
            ai = m.get("auto_install")
            if name in inst or not ai or not m.get("installable", True) or m["domain"] == "tests":
                continue
            need = ai if isinstance(ai, list) else m["depends"]
            if need and all(d in inst for d in need):
                add(name)
                changed = True
    return inst


def build_index(raw):
    files, fidx = [], {}

    def fi(f):
        if f not in fidx:
            fidx[f] = len(files)
            files.append(f)
        return fidx[f]
    methods, fields, mixins = {}, {}, {}
    for mod, m in raw.items():
        for c in m["models"]:
            M = c["model"]
            for x in c["mixins"]:
                if x != M:
                    mixins.setdefault(M, []).append([x, mod])
            for f in c["fields"]:
                if f.get("c"):
                    fields.setdefault(M, []).append([f["n"], f["c"], mod])
            for x in c["methods"]:
                calls = [[k["m"], k["l"], k["r"]] + ([1] if k.get("db") else []) for k in x.get("calls", [])]
                methods.setdefault(M, {}).setdefault(x["n"], []).append(
                    [mod, fi(c["file"]), x["l"], x.get("e", x["l"]), x.get("doc", ""), x.get("sl", 0), calls, x.get("r", [])])
    return {"files": files, "methods": methods, "fields": fields, "mixins": mixins}


class FlowEngine:
    """Reference implementation; mirrored in JavaScript in the explorer."""

    def __init__(self, index, modules, installed):
        self.ix, self.inst = index, installed
        self.level = {m: modules[m]["metrics"]["level"] for m in modules}

    def chain(self, M, n, seen=None):
        seen = seen if seen is not None else set()
        if M in seen:
            return []
        seen.add(M)
        out = []
        for mx in sorted({x for x, mod in self.ix["mixins"].get(M, []) if mod in self.inst}):
            for impl in self.chain(mx, n, seen):
                if impl not in out:
                    out.append(impl)
        own = sorted((i for i in self.ix["methods"].get(M, {}).get(n, []) if i[0] in self.inst),
                     key=lambda i: (self.level.get(i[0], 0), i[0], i[2]))
        out.extend(i for i in own if i not in out)
        return out

    def comodel(self, M, field, seen=None):
        seen = seen if seen is not None else set()
        if M in seen:
            return None
        seen.add(M)
        for fname, co, mod in self.ix["fields"].get(M, []):
            if fname == field and mod in self.inst:
                return co
        for mx in sorted({x for x, mod in self.ix["mixins"].get(M, []) if mod in self.inst}):
            c = self.comodel(mx, field, seen)
            if c:
                return c
        return None

    def resolve(self, M, recv):
        if recv[0] == "self":
            model, path = M, recv[1:]
        elif recv[0] == "env" and len(recv) > 1:
            model, path = recv[1], recv[2:]
        else:
            return None
        for f in path:
            model = self.comodel(model, f)
            if not model:
                return None
        return model

    def flow(self, M, n):
        self.steps, self.expanded = [], set()
        chain = self.chain(M, n)
        if not chain:
            return []
        self._run(chain, len(chain) - 1, M, n, 0, None, None, "entry", ((M, n),))
        return self.steps

    def _add(self, **kw):
        kw["i"] = len(self.steps)
        self.steps.append({k: v for k, v in kw.items() if v not in (None, [], "")})
        return kw["i"]

    def _run(self, chain, idx, M, n, depth, parent, from_line, kind, path):
        if len(self.steps) >= MAX_STEPS:
            return
        mod, f, l, e, doc, sl, calls, raises = chain[idx]
        sid = self._add(k=kind, mo=M, me=n, mod=mod, f=f, l=l, e=e, doc=doc, d=depth, p=parent, fl=from_line, r=raises,
                        ch=[c[0] for c in chain] if kind != "super" and len(chain) > 1 else None)
        self.expanded.add((M, n, mod, l))
        for c in calls:
            if not sl or c[1] < sl:
                self._call(c, M, depth, sid, path)
        if sl:
            if idx > 0:
                self._run(chain, idx - 1, M, n, depth, sid, sl, "super", path)
            else:
                self.steps[sid]["base"] = 1
        elif idx > 0:
            self.steps[sid]["replaces"] = 1
        for c in calls:
            if sl and c[1] >= sl:
                self._call(c, M, depth, sid, path)

    def _call(self, c, M, depth, parent, path):
        if len(self.steps) >= MAX_STEPS:
            return
        name, line, recv = c[0], c[1], c[2]
        tm = self.resolve(M, recv)
        if not tm:
            return
        if len(c) > 3:
            self._add(k="db", op=name, mo=tm, d=depth + 1, p=parent, fl=line)
            return
        chain = self.chain(tm, name)
        if not chain:
            return
        top = chain[-1]
        key = (tm, name)
        if depth + 1 > MAX_DEPTH or key in path or (tm, name, top[0], top[2]) in self.expanded:
            self._add(k="call", mo=tm, me=name, mod=top[0], f=top[1], l=top[2], e=top[3], doc=top[4], d=depth + 1, p=parent, fl=line,
                      cut="recursion" if key in path else ("seen" if depth + 1 <= MAX_DEPTH else "depth"))
            return
        self._run(chain, len(chain) - 1, tm, name, depth + 1, parent, line, "call", path + (key,))


def entries(raw, km):
    model_ref = {"model_" + M.replace(".", "_"): M for M in km.models}
    view_model = {}
    for mod, m in raw.items():
        for v in m["xml"].get("views", []):
            if v.get("id") and v.get("m"):
                view_model[v["id"] if "." in v["id"] else f"{mod}.{v['id']}"] = v["m"]
    out = defaultdict(list)
    for mod, m in raw.items():
        for b in m["xml"].get("buttons", []):
            M = b.get("m")
            if not M and b.get("inh"):
                inh = b["inh"] if "." in b["inh"] else f"{mod}.{b['inh']}"
                M = view_model.get(inh)
            if M:
                out[(M, b["meth"])].append({"kind": "button", "label": b["label"], "mod": mod, "f": b["f"], "l": b["l"]})
        for a in m["xml"].get("server_actions", []):
            M = model_ref.get((a.get("m") or "").split(".")[-1])
            for meth in dict.fromkeys(CODE_CALL.findall(a.get("code") or "")):
                if M:
                    out[(M, meth)].append({"kind": "server action", "label": a.get("name") or a["id"], "mod": mod, "f": a["f"], "l": a["l"]})
        for cr in m["xml"].get("crons", []):
            M = model_ref.get((cr.get("m") or "").split(".")[-1])
            for meth in dict.fromkeys(CODE_CALL.findall(cr.get("code") or "")):
                if M:
                    out[(M, meth)].append({"kind": "scheduled job", "label": cr.get("name") or cr["id"], "mod": mod, "f": cr["f"], "l": cr["l"], "every": cr.get("interval")})
    return out


def build_flows(raw, km):
    index = build_index(raw)
    typical = install_set(TYPICAL_APPS, km.modules)
    eng = FlowEngine(index, km.modules, typical)
    ent = []
    for (M, meth), trig in entries(raw, km).items():
        if not index["methods"].get(M, {}).get(meth) and not any(index["methods"].get(mx, {}).get(meth) for mx, _ in index["mixins"].get(M, [])):
            continue
        label = next((t["label"] for t in trig if t["kind"] == "button" and t["label"] != meth), None) or trig[0]["label"]
        e = {"id": f"{M}:{meth}", "model": M, "method": meth, "label": label, "triggers": trig[:12],
             "tmods": sorted({t["mod"] for t in trig})}
        if set(e["tmods"]) & typical:
            steps = eng.flow(M, meth)
            mods = {s["mod"] for s in steps if s.get("mod")}
            e["typ"] = [len(steps), len(mods), len({km.modules[x]["domain"] for x in mods}), sum(1 for s in steps if s["k"] == "db")]
        ent.append(e)
    ent.sort(key=lambda e: (-(e.get("typ") or [0, 0, 0])[2], -(e.get("typ") or [0, 0])[1], e["id"]))
    return {"index": index, "entries": ent, "typical_apps": TYPICAL_APPS, "typical_installed": sorted(typical)}
