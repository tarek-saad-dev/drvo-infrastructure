#!/usr/bin/env python3
"""Architecture diff between two knowledge-model snapshots (project-agnostic).

Usage: python3 -I core/diff.py OLD_KM_DIR NEW_KM_DIR OUT_DIR [--label committed|proposed]

Writes OUT_DIR/diff.json (consumed by the explorer) and OUT_DIR/diff.md
(a readable summary for CI job summaries and pull requests).
"""
import json
import sys
from pathlib import Path


def load(d):
    d = Path(d)
    g = json.loads((d / "graph.json").read_text())
    m = json.loads((d / "models.json").read_text())
    fields = {}
    for f in sorted((d / "detail").glob("*.json")):
        for mod, det in json.loads(f.read_text()).items():
            for c in det["models"]:
                for fl in c["fields"]:
                    fields[(c["model"], fl["n"], mod)] = {"t": fl["t"], "c": fl.get("c"), "f": c["file"], "l": fl["l"]}
    methods = {}
    mpath = d / "flows" / "methods.json"
    if mpath.exists():
        ix = json.loads(mpath.read_text())
        for M, meths in ix["methods"].items():
            for name, impls in meths.items():
                for mod, fi, l, e, doc, sl, calls, raises in impls:
                    methods[(M, name, mod)] = {"f": ix["files"][fi], "l": l, "sig": (len(calls), sl > 0, tuple(sorted(raises)), e - l)}
    return g, m, fields, methods


def diff(old_dir, new_dir, label="committed"):
    g0, m0, f0, x0 = load(old_dir)
    g1, m1, f1, x1 = load(new_dir)
    mods0 = {m["name"]: m for m in g0["modules"]}
    mods1 = {m["name"]: m for m in g1["modules"]}
    e0 = {(e["s"], e["t"], e["type"]): e for e in g0["edges"]}
    e1 = {(e["s"], e["t"], e["type"]): e for e in g1["edges"]}
    out = {"label": label, "from": g0["meta"]["sha"], "to": g1["meta"]["sha"],
           "modules_added": sorted(set(mods1) - set(mods0)), "modules_removed": sorted(set(mods0) - set(mods1)),
           "modules_changed": [], "models_added": sorted(set(m1["models"]) - set(m0["models"])),
           "models_removed": sorted(set(m0["models"]) - set(m1["models"])),
           "fields_added": [], "fields_removed": [], "fields_changed": [],
           "methods_added": [], "methods_removed": [], "methods_changed": [],
           "relations_added": [], "relations_removed": [], "relations_reweighted": []}
    for name in sorted(set(mods0) & set(mods1)):
        a, b = mods0[name], mods1[name]
        ch = {}
        if a["depends"] != b["depends"]:
            ch["depends"] = {"added": sorted(set(b["depends"]) - set(a["depends"])), "removed": sorted(set(a["depends"]) - set(b["depends"]))}
        for k in ("version", "auto_install", "application", "installable", "category"):
            if a.get(k) != b.get(k):
                ch[k] = [a.get(k), b.get(k)]
        if ch:
            out["modules_changed"].append({"module": name, **ch})
    for k in sorted(set(f1) - set(f0)):
        out["fields_added"].append({"model": k[0], "field": k[1], "module": k[2], **f1[k]})
    for k in sorted(set(f0) - set(f1)):
        out["fields_removed"].append({"model": k[0], "field": k[1], "module": k[2], **f0[k]})
    for k in sorted(set(f0) & set(f1)):
        if (f0[k]["t"], f0[k]["c"]) != (f1[k]["t"], f1[k]["c"]):
            out["fields_changed"].append({"model": k[0], "field": k[1], "module": k[2], "was": [f0[k]["t"], f0[k]["c"]], "now": [f1[k]["t"], f1[k]["c"]], "f": f1[k]["f"], "l": f1[k]["l"]})
    for k in sorted(set(x1) - set(x0)):
        out["methods_added"].append({"model": k[0], "method": k[1], "module": k[2], "f": x1[k]["f"], "l": x1[k]["l"]})
    for k in sorted(set(x0) - set(x1)):
        out["methods_removed"].append({"model": k[0], "method": k[1], "module": k[2], "f": x0[k]["f"], "l": x0[k]["l"]})
    for k in sorted(set(x0) & set(x1)):
        if x0[k]["sig"] != x1[k]["sig"]:
            out["methods_changed"].append({"model": k[0], "method": k[1], "module": k[2], "f": x1[k]["f"], "l": x1[k]["l"]})
    for k in sorted(set(e1) - set(e0)):
        out["relations_added"].append({"s": k[0], "t": k[1], "type": k[2], "w": e1[k]["w"], "ev": e1[k]["ev"][:3]})
    for k in sorted(set(e0) - set(e1)):
        out["relations_removed"].append({"s": k[0], "t": k[1], "type": k[2], "w": e0[k]["w"], "ev": e0[k]["ev"][:3]})
    for k in sorted(set(e0) & set(e1)):
        if e0[k]["w"] != e1[k]["w"]:
            out["relations_reweighted"].append({"s": k[0], "t": k[1], "type": k[2], "was": e0[k]["w"], "now": e1[k]["w"]})
    touched = set(out["modules_added"]) | set(out["modules_removed"]) | {c["module"] for c in out["modules_changed"]}
    for key in ("fields_added", "fields_removed", "fields_changed", "methods_added", "methods_removed", "methods_changed"):
        touched |= {x["module"] for x in out[key]}
    for key in ("relations_added", "relations_removed", "relations_reweighted"):
        touched |= {x["s"] for x in out[key]}
    out["modules_touched"] = sorted(touched)
    # downstream impact: everything that depends (transitively) on a touched module, in the NEW snapshot
    rev = {}
    for e in g1["edges"]:
        if e["type"] == "depends":
            rev.setdefault(e["t"], set()).add(e["s"])
    impacted, stack = set(), [t for t in touched if t in mods1]
    while stack:
        n = stack.pop()
        for d in rev.get(n, ()):
            if d not in impacted and d not in touched:
                impacted.add(d)
                stack.append(d)
    out["downstream_impact"] = sorted(impacted)
    out["downstream_by_domain"] = {}
    for n in impacted:
        dom = mods1[n]["domain"]
        out["downstream_by_domain"][dom] = out["downstream_by_domain"].get(dom, 0) + 1
    out["summary"] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    return out


def markdown(d, repo_url=None):
    s = d["summary"]
    link = (lambda f, l: f"[{f}:{l}]({repo_url}/blob/{d['to']}/{f}#L{l})") if repo_url else (lambda f, l: f"{f}:{l}")
    lines = [f"## Architecture diff ({d['label']})", f"`{d['from'][:10]}` → `{d['to'][:10]}`", ""]
    if not any(v for k, v in s.items() if k not in ("downstream_impact",)):
        lines.append("No architectural change detected.")
        return "\n".join(lines)
    lines.append("| Change | Count |\n|---|---|")
    for k in ("modules_added", "modules_removed", "modules_changed", "models_added", "models_removed", "fields_added", "fields_removed",
              "fields_changed", "methods_added", "methods_removed", "methods_changed", "relations_added", "relations_removed", "downstream_impact"):
        if s.get(k):
            lines.append(f"| {k.replace('_', ' ')} | {s[k]} |")
    def section(title, items, fmt, cap=40):
        if items:
            lines.extend(["", f"### {title}"] + [f"- {fmt(x)}" for x in items[:cap]] + ([f"- … {len(items) - cap} more"] if len(items) > cap else []))
    section("Modules added", d["modules_added"], lambda x: f"`{x}`")
    section("Modules removed", d["modules_removed"], lambda x: f"`{x}`")
    section("Modules changed", d["modules_changed"], lambda x: f"`{x['module']}`: " + ", ".join(f"{k} {v}" for k, v in x.items() if k != "module"))
    section("Fields added", d["fields_added"], lambda x: f"`{x['model']}.{x['field']}` ({x['t']}{' → ' + x['c'] if x.get('c') else ''}) in `{x['module']}` — {link(x['f'], x['l'])}")
    section("Fields removed", d["fields_removed"], lambda x: f"`{x['model']}.{x['field']}` in `{x['module']}`")
    section("Fields changed", d["fields_changed"], lambda x: f"`{x['model']}.{x['field']}` {x['was']} → {x['now']}")
    section("Methods added", d["methods_added"], lambda x: f"`{x['model']}.{x['method']}()` in `{x['module']}` — {link(x['f'], x['l'])}")
    section("Methods removed", d["methods_removed"], lambda x: f"`{x['model']}.{x['method']}()` in `{x['module']}`")
    section("Methods changed (calls, super or raises)", d["methods_changed"], lambda x: f"`{x['model']}.{x['method']}()` in `{x['module']}` — {link(x['f'], x['l'])}")
    section("Relations added", d["relations_added"], lambda x: f"`{x['s']}` → `{x['t']}` ({x['type']}, {x['w']})")
    section("Relations removed", d["relations_removed"], lambda x: f"`{x['s']}` → `{x['t']}` ({x['type']})")
    if d["downstream_impact"]:
        lines.extend(["", f"### Potential downstream impact: {len(d['downstream_impact'])} modules",
                      ", ".join(f"{k}: {v}" for k, v in sorted(d["downstream_by_domain"].items(), key=lambda kv: -kv[1]))])
    return "\n".join(lines)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    label = "proposed" if "--label=proposed" in sys.argv or "proposed" in sys.argv[4:] else "committed"
    repo = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--repo=")), None)
    old, new, out = args[0], args[1], Path(args[2])
    out.mkdir(parents=True, exist_ok=True)
    d = diff(old, new, label)
    (out / "diff.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    (out / "diff.md").write_text(markdown(d, repo))
    print(json.dumps(d["summary"]))


if __name__ == "__main__":
    main()
