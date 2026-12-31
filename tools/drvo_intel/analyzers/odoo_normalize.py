#!/usr/bin/env python3
"""Odoo adapter, stage 2: turn raw Odoo facts into the shared DRVO knowledge model.

Project-specific knowledge (domains, Odoo edge semantics) lives here; graph
metrics and output layout live in core/knowledge_model.py so other DRVO projects
(Casher, Jadwalak, Instinct...) can plug in their own adapters.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.knowledge_model import KnowledgeModel  # noqa: E402

# Ordered: first match wins.
DOMAINS = [
    ("tests", "Tests & QA", "#8b8fa3", lambda n, c: n.startswith("test_") or n.endswith("_tests") or n.startswith("test")),
    ("l10n", "Localizations", "#5b8def", lambda n, c: n.startswith("l10n_")),
    ("pos", "Point of Sale", "#f0883e", lambda n, c: n.startswith("pos_") or n == "point_of_sale" or "_pos" in n),
    ("payment", "Payments", "#3fb68b", lambda n, c: n.startswith("payment")),
    ("website", "Website & eCommerce", "#d36ad8", lambda n, c: n.startswith(("website", "theme_")) or c.startswith("Website")),
    ("crm", "CRM", "#e5534b", lambda n, c: n.startswith("crm")),
    ("project", "Project & Services", "#c69026", lambda n, c: n.startswith("project") or "timesheet" in n or c.startswith("Services")),
    ("sale", "Sales", "#f778ba", lambda n, c: n.startswith(("sale", "sales_"))),
    ("purchase", "Purchase", "#a371f7", lambda n, c: n.startswith("purchase")),
    ("mrp", "Manufacturing", "#d29922", lambda n, c: n.startswith(("mrp", "quality", "repair"))),
    ("stock", "Inventory & Logistics", "#2ea8a0", lambda n, c: n.startswith(("stock", "delivery", "product", "uom", "barcodes")) or c.startswith(("Supply Chain/Inventory", "Shipping"))),
    ("hr", "Human Resources", "#56d364", lambda n, c: n.startswith(("hr", "resource")) or c.startswith("Human Resources")),
    ("account", "Accounting & Finance", "#4c9be8", lambda n, c: n.startswith(("account", "analytic", "snailmail_account")) or c.startswith("Accounting")),
    ("marketing", "Marketing & Events", "#ff7b72", lambda n, c: n.startswith(("mass_mailing", "marketing", "event", "survey", "utm", "link_tracker", "social", "gamification", "sms_")) or c.startswith("Marketing")),
    ("mail", "Discuss & Communication", "#79c0ff", lambda n, c: n.startswith(("mail", "sms", "snailmail", "calendar", "im_livechat", "phone_validation", "rating", "digest", "portal")) or c.startswith("Productivity/Discuss")),
    ("integrations", "Integrations & Cloud", "#b392f0", lambda n, c: n.startswith(("google", "microsoft", "cloud_storage", "iot", "auth_oauth", "iap", "partner_autocomplete", "certificate", "base_geolocalize"))),
    ("productivity", "Productivity", "#e3b341", lambda n, c: n.startswith(("spreadsheet", "board", "todo", "note", "html_editor", "data_recycle", "fleet", "lunch", "maintenance")) or c.startswith(("Productivity", "Extra Tools"))),
    ("core", "Core Framework", "#9ea7b3", lambda n, c: True),
]


def classify(name, category):
    for did, _, _, fn in DOMAINS:
        try:
            if fn(name, category or ""):
                return did
        except Exception:
            continue
    return "core"


def ref_module(xml_ref):
    if xml_ref and "." in xml_ref:
        return xml_ref.split(".", 1)[0]
    return None


def build(raw, meta):
    km = KnowledgeModel(meta)
    for did, title, color, _ in DOMAINS:
        km.add_domain(did, title, color)

    # ---- pass 1: modules + model ownership
    model_def = {}          # model -> {module, kind, file, line, description}
    for name, m in raw.items():
        domain = classify(name, m["category"])
        km.add_module(name, domain, {
            "title": m["title"], "category": m["category"], "summary": m["summary"],
            "description": m["description"], "version": m["version"], "path": m["path"],
            "depends": m["depends"], "auto_install": m["auto_install"], "application": m["application"],
            "installable": m["installable"], "license": m["license"], "countries": m["countries"],
            "external": m["external"], "stats": m["stats"],
        })
        for cls in m["models"]:
            if cls["role"] == "define" and cls["model"] not in model_def:
                model_def[cls["model"]] = {"module": name, "kind": cls["kind"], "file": cls["file"], "line": cls["line"], "description": cls["description"], "explanation": cls.get("explanation"), "table": cls["table"], "auto": cls["auto"]}

    # ---- pass 2: models (merged across modules), edges with evidence
    models = {}
    for mname, d in model_def.items():
        models[mname] = {"module": d["module"], "kind": d["kind"], "description": d["description"], "explanation": d["explanation"], "file": d["file"], "line": d["line"],
                         "table": d["table"] or (mname.replace(".", "_") if d["auto"] and d["kind"] in ("model", "cached", "transient") else None),
                         "extenders": [], "rel_in": [], "mixins": set(), "delegates": {}, "fields": 0, "rel_out": set(), "methods": 0}

    def owner(model):
        d = model_def.get(model)
        return d["module"] if d else None

    unresolved = defaultdict(set)
    for name, m in raw.items():
        # manifest dependencies
        for dep in m["depends"]:
            km.add_edge(name, dep, "depends", f"{m['path']}/__manifest__.py", None, f"depends on '{dep}'")
        for cls in m["models"]:
            target = cls["model"]
            info = models.get(target)
            if info is None:
                unresolved[target].add(name)
            else:
                info["fields"] += len(cls["fields"])
                info["methods"] += len(cls["methods"])
                info["mixins"].update(cls["mixins"])
                info["delegates"].update(cls["delegates"])
                if cls["role"] == "extend" and name != info["module"]:
                    info["extenders"].append(name)
            if cls["role"] == "extend":
                o = owner(target)
                if o and o != name:
                    overrides = [x["n"] for x in cls["methods"] if x.get("sup")]
                    detail = f"extends model {target}" + (f" · overrides {', '.join(overrides[:6])}" if overrides else "") + (f" · +{len(cls['fields'])} fields" if cls["fields"] else "")
                    km.add_edge(name, o, "extends", cls["file"], cls["line"], detail, key=target)
            for mx in cls["mixins"]:
                o = owner(mx)
                if o and o != name:
                    km.add_edge(name, o, "mixin", cls["file"], cls["line"], f"{target} inherits mixin {mx}", key=mx)
            for parent, fk in cls["delegates"].items():
                o = owner(parent)
                if o and o != name:
                    km.add_edge(name, o, "delegates", cls["file"], cls["line"], f"{target} delegates to {parent} via {fk}", key=parent)
            for f in cls["fields"]:
                c = f.get("c")
                if c:
                    if info is not None:
                        info["rel_out"].add(c)
                    if c in models:
                        models[c]["rel_in"].append([target, f["n"], f["t"], name])
                    o = owner(c)
                    if o and o != name:
                        km.add_edge(name, o, "relates", cls["file"], f["l"], f"{target}.{f['n']} → {f['t']}({c})", key=f"{target}.{f['n']}")
            for meth in cls["methods"]:
                for ref in meth.get("env", []):
                    o = owner(ref)
                    if o and o != name:
                        km.add_edge(name, o, "calls", cls["file"], meth["l"], f"{target}.{meth['n']}() uses env['{ref}']", key=f"{target}.{meth['n']}>{ref}")
        # XML: view inheritance and cross refs
        for v in m["xml"].get("views", []):
            o = ref_module(v.get("inh"))
            if o and o != name and o in raw:
                km.add_edge(name, o, "view_inherit", v["f"], v["l"], f"view {v['id']} inherits {v['inh']}", key=v["id"])
        for t in m["xml"].get("qweb", []):
            o = ref_module(t.get("inh"))
            if o and o != name and o in raw:
                km.add_edge(name, o, "view_inherit", t["f"], t["l"], f"template {t['id']} inherits {t['inh']}", key=t["id"])
        for mn in m["xml"].get("menus", []):
            o = ref_module(mn.get("parent"))
            if o and o != name and o in raw:
                km.add_edge(name, o, "ui_ref", mn["f"], mn["l"], f"menu {mn['id']} placed under {mn['parent']}", key=mn["id"])
        for tgt, n in m["js_imports"].items():
            if tgt in raw and tgt != name:
                km.add_edge(name, tgt, "frontend", f"{m['path']}/static", None, f"{n} JS import(s) from @{tgt}", weight=n, key="js")
        # security: access rows on foreign models
        for a in m["acl"]:
            o = owner(a["m"])
            if o and o != name:
                km.add_edge(name, o, "security", a["f"], a["l"], f"grants '{a['perm']}' on {a['m']} to {a['g'] or 'everyone'}", key=a["id"])

    for mname, info in models.items():
        info["mixins"] = sorted(info["mixins"])
        info["rel_out"] = sorted(info["rel_out"])
        info["extenders"] = sorted(set(info["extenders"]))
    km.models = models
    km.unresolved_models = {k: sorted(v) for k, v in unresolved.items()}

    # ---- per-module detail (lazy-loaded per domain)
    for name, m in raw.items():
        km.module_detail[name] = {
            "models": [{
                "class": c["class"], "kind": c["kind"], "role": c["role"], "model": c["model"],
                "owner": owner(c["model"]), "mixins": c["mixins"], "delegates": c["delegates"],
                "description": c["description"], "explanation": c.get("explanation"), "file": c["file"], "line": c["line"],
                "fields": c["fields"], "methods": [{k: v for k, v in x.items() if k not in ("calls", "sl")} for x in c["methods"]],
            } for c in m["models"]],
            "controllers": m["controllers"],
            "xml": {k: v for k, v in m["xml"].items() if not k.startswith("_")},
            "acl": m["acl"],
            "js_imports": m["js_imports"],
        }
    return km


def main():
    raw_path, out_dir, sha, repo_url = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    raw = json.loads(Path(raw_path).read_text())
    meta = {"project": "Odoo 20.0 (DRVO ERP)", "project_id": "odoo-20", "repo": repo_url, "sha": sha,
            "source_url": f"{repo_url}/blob/{sha}/", "analyzer": "drvo-intel odoo adapter v0.1",
            "deployment": {"host": "erp.drvotech.com", "service": "odoo20.service (systemd)", "runtime": "Python 3.12 venv /opt/odoo20/venv",
                           "db": "PostgreSQL local, role odoo20", "proxy": "Nginx → 127.0.0.1:8069 (HTTP) / :8072 (websocket)", "workers": 2,
                           "evidence": "drvo-infrastructure/ops/odoo-20-deploy.sh"}}
    km = build(raw, meta)
    km.finalize()
    km.meta["acl_with_domain"] = sum(1 for m in raw.values() for a in m["acl"] if a.get("dom"))
    km.meta["explained_models"] = sum(1 for v in km.models.values() if v.get("explanation"))
    from core.layout import compute_layout
    compute_layout(km)
    from analyzers.odoo_flows import build_flows
    km.flowdata = build_flows(raw, km)
    km.meta["flows"] = len(km.flowdata["entries"])
    km.write(Path(out_dir))


if __name__ == "__main__":
    main()
