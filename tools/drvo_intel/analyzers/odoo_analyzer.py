#!/usr/bin/env python3
"""DRVO Software Intelligence — Odoo static analyzer (project-specific adapter).

Read-only. Walks an Odoo source tree and emits facts into the shared knowledge
model (see core/knowledge_model.py). Every fact carries a source file + line.

Usage: python3 -I odoo_analyzer.py <odoo_repo_root> <out_dir> [--sha SHA] [--repo-url URL]
"""
import ast
import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from lxml import etree

RELATIONAL = {"Many2one", "One2many", "Many2many", "Many2oneReference", "Reference"}
MODEL_BASES = {"Model": "model", "AbstractModel": "abstract", "TransientModel": "transient", "CachedModel": "cached", "BaseModel": "model"}
JS_IMPORT_RE = re.compile(r"""from\s+["']@([a-z0-9_]+)/""")
REF_RE = re.compile(r"""ref\(\s*['"]([a-z0-9_]+)\.([\w.]+)['"]""")


def lit(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, (list, tuple)):
        return [x for x in v if isinstance(x, str)]
    return []


def decorator_name(d):
    if isinstance(d, ast.Call):
        d = d.func
    if isinstance(d, ast.Attribute):
        base = d.value.id if isinstance(d.value, ast.Name) else ""
        return f"{base}.{d.attr}" if base else d.attr
    if isinstance(d, ast.Name):
        return d.id
    return "?"


def decorator_args(d):
    if isinstance(d, ast.Call):
        return [a for a in (lit(x) for x in d.args) if isinstance(a, str)]
    return []


# recordset-preserving calls: receiver of x.f(...) stays the model of x
PRESERVE = {"with_context", "with_company", "with_user", "with_env", "sudo", "filtered", "filtered_domain", "sorted",
            "browse", "search", "search_fetch", "exists", "ensure_one", "new", "copy", "create", "with_prefetch", "grouped"}
SKIP_CALLS = PRESERVE | {"mapped", "read", "read_group", "_read_group", "search_count", "ids", "get", "update", "items",
                         "append", "extend", "add", "pop", "format", "join", "split", "strip", "lower", "upper", "replace",
                         "_", "with_delay", "invalidate_recordset", "flush_recordset", "invalidate_model", "flush_model",
                         "check_access", "has_access", "has_group", "_context", "get_param", "concat", "union", "keys", "values"}
DB_OPS = {"create", "write", "unlink", "copy"}


def resolve_recv(node, aliases):
    """Symbolic receiver: ['self', field...] or ['env', 'model', field...]; None when unknown."""
    if isinstance(node, ast.Name):
        if node.id == "self":
            return ["self"]
        return aliases.get(node.id)
    if isinstance(node, ast.Subscript):
        v = node.value
        if isinstance(v, ast.Attribute) and v.attr == "env":
            key = lit(node.slice)
            if isinstance(key, str) and "." in key:
                return ["env", key]
            return None
        return resolve_recv(v, aliases)  # record indexing
    if isinstance(node, ast.Attribute):
        if node.attr in ("env", "_context", "ids", "id"):
            return None
        base = resolve_recv(node.value, aliases)
        if base is None or len(base) > 6:
            return None
        return base + [node.attr]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        f = node.func
        if f.attr in PRESERVE:
            return resolve_recv(f.value, aliases)
        if f.attr == "mapped" and node.args and isinstance(lit(node.args[0]), str):
            base = resolve_recv(f.value, aliases)
            return base + lit(node.args[0]).split(".") if base else None
    return None


def method_flow(fn):
    """Ordered calls with symbolic receivers, the super() line and DB operations, for the workflow engine."""
    aliases = {}
    stmts = sorted((n for n in ast.walk(fn) if isinstance(n, (ast.For, ast.Assign, ast.NamedExpr, ast.comprehension))),
                   key=lambda n: getattr(n, "lineno", getattr(getattr(n, "target", None), "lineno", 0)))
    for n in stmts:
        if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name):
            r = resolve_recv(n.iter, aliases)
            if r:
                aliases[n.target.id] = r
        elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            r = resolve_recv(n.value, aliases)
            if r:
                aliases[n.targets[0].id] = r
        elif isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name):
            r = resolve_recv(n.value, aliases)
            if r:
                aliases[n.target.id] = r
    calls, sup_line, seen = [], None, set()
    for n in ast.walk(fn):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
            continue
        f = n.func
        if isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name) and f.value.func.id == "super":
            if sup_line is None or n.lineno < sup_line:
                sup_line = n.lineno
            continue
        name = f.attr
        if name in SKIP_CALLS and name not in DB_OPS:
            continue
        r = resolve_recv(f.value, aliases)
        if r is None:
            continue
        key = (name, tuple(r), n.lineno)
        if key in seen:
            continue
        seen.add(key)
        c = {"m": name, "l": n.lineno, "r": r}
        if name in DB_OPS:
            c["db"] = 1
        calls.append(c)
    calls.sort(key=lambda c: (c["l"], c["m"]))
    return calls[:60], sup_line


class PyFileVisitor:
    """Extract Odoo model classes and HTTP controllers from one Python file."""

    def __init__(self, rel_path, src):
        self.rel = rel_path
        self.tree = ast.parse(src)
        self.models = []
        self.controllers = []

    def run(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef):
                kind = self._model_kind(node)
                if kind:
                    m = self._model(node, kind)
                    if m:
                        self.models.append(m)
                elif self._is_controller(node):
                    c = self._controller(node)
                    if c["routes"]:
                        self.controllers.append(c)
        return self

    @staticmethod
    def _model_kind(cls):
        for b in cls.bases:
            if isinstance(b, ast.Attribute) and b.attr in MODEL_BASES:
                return MODEL_BASES[b.attr]
            if isinstance(b, ast.Name) and b.id in MODEL_BASES:
                return MODEL_BASES[b.id]
        return None

    @staticmethod
    def _is_controller(cls):
        for b in cls.bases:
            name = b.attr if isinstance(b, ast.Attribute) else getattr(b, "id", "")
            if name and ("Controller" in name or name in {"Home", "Session", "Binary", "Website", "CustomerPortal", "WebsiteSale", "PaymentPortal", "Database"}):
                return True
        for n in cls.body:
            if isinstance(n, ast.FunctionDef) and any(decorator_name(d).endswith("route") for d in n.decorator_list):
                return True
        return False

    def _model(self, cls, kind):
        attrs = {}
        fields = []
        methods = []
        for n in cls.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                tname = n.targets[0].id
                if tname in ("_name", "_inherit", "_description", "_explanation", "_inherits", "_order", "_rec_name", "_table", "_auto", "_log_access", "_check_company_auto", "_parent_store"):
                    attrs[tname] = lit(n.value)
                    attrs[tname + "__line"] = n.lineno
                    continue
                f = self._field(tname, n.value, n.lineno)
                if f:
                    fields.append(f)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(self._method(n))
        name = attrs.get("_name")
        inherit = as_list(attrs.get("_inherit"))
        inherits = attrs.get("_inherits") if isinstance(attrs.get("_inherits"), dict) else {}
        if not isinstance(name, str):
            name = None
        if not name and not inherit:
            return None  # python-level helper class
        if name and name not in inherit:
            role = "define"
            target = name
            mixins = inherit
        else:
            role = "extend"
            target = name or inherit[0]
            mixins = [i for i in inherit if i != target]
        return {
            "class": cls.name,
            "kind": kind,
            "role": role,
            "model": target,
            "mixins": mixins,
            "delegates": {k: v for k, v in inherits.items() if isinstance(k, str)},
            "description": attrs.get("_description") if isinstance(attrs.get("_description"), str) else None,
            "explanation": attrs.get("_explanation") if isinstance(attrs.get("_explanation"), str) else None,
            "order": attrs.get("_order") if isinstance(attrs.get("_order"), str) else None,
            "table": attrs.get("_table") if isinstance(attrs.get("_table"), str) else None,
            "auto": attrs.get("_auto", True) is not False,
            "file": self.rel,
            "line": cls.lineno,
            "fields": fields,
            "methods": methods,
        }

    @staticmethod
    def _field(name, value, line):
        if not isinstance(value, ast.Call):
            return None
        func = value.func
        if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "fields"):
            return None
        ftype = func.attr
        f = {"n": name, "t": ftype, "l": line}
        kw = {k.arg: k.value for k in value.keywords if k.arg}
        if ftype in RELATIONAL:
            comodel = lit(kw["comodel_name"]) if "comodel_name" in kw else (lit(value.args[0]) if value.args else None)
            if isinstance(comodel, str) and ftype not in ("Reference", "Many2oneReference"):
                f["c"] = comodel
            if ftype == "One2many":
                inv = lit(kw["inverse_name"]) if "inverse_name" in kw else (lit(value.args[1]) if len(value.args) > 1 else None)
                if isinstance(inv, str):
                    f["inv"] = inv
        for flag in ("required", "index", "readonly", "store", "translate", "company_dependent", "tracking"):
            if flag in kw:
                v = lit(kw[flag])
                if v not in (None, False):
                    f[flag[:3]] = v if not isinstance(v, bool) else 1
        for key in ("compute", "related", "inverse", "search"):
            if key in kw:
                v = lit(kw[key])
                if isinstance(v, str):
                    f[key[:4]] = v
                elif key == "compute":
                    f["comp"] = "<callable>"
        if "string" in kw and isinstance(lit(kw["string"]), str):
            f["s"] = lit(kw["string"])
        if "groups" in kw and isinstance(lit(kw["groups"]), str):
            f["g"] = lit(kw["groups"])
        if ftype == "Selection" and value.args and isinstance(lit(value.args[0]), list):
            try:
                f["sel"] = [x[0] for x in lit(value.args[0])][:20]
            except Exception:
                pass
        return f

    @staticmethod
    def _method(fn):
        decos = [decorator_name(d) for d in fn.decorator_list]
        deco_args = []
        for d in fn.decorator_list:
            deco_args.extend(decorator_args(d))
        calls_super = False
        env_refs = set()
        writes = set()
        raises = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name) and f.value.func.id == "super":
                    calls_super = True
                if isinstance(f, ast.Attribute) and f.attr in ("create", "write", "unlink", "copy"):
                    writes.add(f.attr)
            if isinstance(n, ast.Subscript):
                v = n.value
                if isinstance(v, ast.Attribute) and v.attr == "env":
                    key = lit(n.slice)
                    if isinstance(key, str) and "." in key:
                        env_refs.add(key)
            if isinstance(n, ast.Raise) and n.exc is not None:
                e = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
                nm = e.id if isinstance(e, ast.Name) else getattr(e, "attr", None)
                if nm:
                    raises.add(nm)
        m = {"n": fn.name, "l": fn.lineno, "e": getattr(fn, "end_lineno", fn.lineno)}
        doc = ast.get_docstring(fn)
        if doc:
            first = doc.strip().split("\n\n")[0].replace("\n", " ").strip()
            m["doc"] = first[:240]
        flow, sup_line = method_flow(fn)
        if flow:
            m["calls"] = flow
        if sup_line:
            m["sl"] = sup_line
        if decos:
            m["d"] = decos
        if deco_args:
            m["da"] = deco_args[:12]
        if calls_super:
            m["sup"] = 1
        if env_refs:
            m["env"] = sorted(env_refs)
        if writes:
            m["w"] = sorted(writes)
        if raises:
            m["r"] = sorted(raises)
        return m

    def _controller(self, cls):
        routes = []
        for n in cls.body:
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for d in n.decorator_list:
                if decorator_name(d).endswith("route") and isinstance(d, ast.Call):
                    paths = []
                    if d.args:
                        v = lit(d.args[0])
                        paths = as_list(v)
                    kw = {k.arg: lit(k.value) for k in d.keywords if k.arg}
                    if not paths and "route" in kw:
                        paths = as_list(kw["route"])
                    routes.append({
                        "fn": n.name, "l": n.lineno,
                        "p": paths or ["<inherited>"],
                        "type": kw.get("type") if isinstance(kw.get("type"), str) else "http",
                        "auth": kw.get("auth") if isinstance(kw.get("auth"), str) else None,
                        "methods": kw.get("methods") if isinstance(kw.get("methods"), list) else None,
                        "website": True if kw.get("website") else None,
                    })
        return {"class": cls.name, "file": self.rel, "line": cls.lineno, "routes": routes}


def parse_xml(path, rel, module):
    """Views, actions, menus, rules, crons, groups, server actions, cross-module refs."""
    out = defaultdict(list)
    try:
        tree = etree.parse(str(path), etree.XMLParser(recover=True, remove_comments=True, resolve_entities=False, no_network=True))
    except Exception:
        return out
    root = tree.getroot()
    if root is None:
        return out
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag
        line = el.sourceline
        if tag == "record":
            model = el.get("model")
            rid = el.get("id")
            fields = {f.get("name"): f for f in el.findall("field")}

            def fv(k):
                f = fields.get(k)
                if f is None:
                    return None
                return f.get("ref") or f.get("eval") or (f.text or "").strip() or None

            if model == "ir.ui.view":
                inherit = fields.get("inherit_id")
                arch = fields.get("arch")
                if arch is not None:
                    for b in arch.iter("button"):
                        if b.get("type") == "object" and b.get("name"):
                            out["buttons"].append({"view": rid, "m": fv("model"), "inh": inherit.get("ref") if inherit is not None else None,
                                                   "meth": b.get("name"), "label": b.get("string") or b.get("title") or b.get("name"),
                                                   "f": rel, "l": b.sourceline})
                out["views"].append({
                    "id": rid, "l": line, "f": rel,
                    "m": fv("model"),
                    "type": _view_type(fields.get("arch")),
                    "inh": inherit.get("ref") if inherit is not None else None,
                })
            elif model and model.startswith("ir.actions.") and model != "ir.actions.server":
                out["actions"].append({"id": rid, "l": line, "f": rel, "type": model, "m": fv("res_model"), "name": fv("name")})
            elif model == "ir.actions.server":
                out["server_actions"].append({"id": rid, "l": line, "f": rel, "m": fv("model_id"), "name": fv("name"), "state": fv("state"), "code": (fv("code") or "")[:300]})
            elif model == "ir.rule":
                out["rules"].append({"id": rid, "l": line, "f": rel, "m": fv("model_id"), "name": fv("name"), "domain": (fv("domain_force") or "")[:300], "groups": fv("groups")})
            elif model == "ir.cron":
                out["crons"].append({"id": rid, "l": line, "f": rel, "m": fv("model_id"), "name": fv("name"), "code": (fv("code") or "")[:200], "interval": f"{fv('interval_number') or ''} {fv('interval_type') or ''}".strip()})
            elif model == "res.groups":
                out["groups"].append({"id": rid, "l": line, "f": rel, "name": fv("name"), "implied": fv("implied_ids")})
            elif model == "mail.template":
                out["templates"].append({"id": rid, "l": line, "f": rel, "m": fv("model_id")})
            elif model == "base.automation":
                out["automations"].append({"id": rid, "l": line, "f": rel, "m": fv("model_id"), "trigger": fv("trigger")})
            for f in el.iter("field"):
                for attr in ("ref",):
                    v = f.get(attr)
                    if v and "." in v:
                        out["_refs"].append(v.split(".", 1)[0])
                ev = f.get("eval")
                if ev:
                    for mod, _ in REF_RE.findall(ev):
                        out["_refs"].append(mod)
        elif tag == "menuitem":
            out["menus"].append({"id": el.get("id"), "l": line, "f": rel, "name": el.get("name"), "parent": el.get("parent"), "action": el.get("action"), "groups": el.get("groups")})
            for a in ("parent", "action"):
                v = el.get(a)
                if v and "." in v:
                    out["_refs"].append(v.split(".", 1)[0])
        elif tag == "template":
            inh = el.get("inherit_id")
            out["qweb"].append({"id": el.get("id"), "l": line, "f": rel, "inh": inh})
            if inh and "." in inh:
                out["_refs"].append(inh.split(".", 1)[0])
    return out


def _view_type(arch_field):
    if arch_field is None:
        return None
    for child in arch_field:
        if isinstance(child.tag, str):
            return child.tag
    return None


def parse_acl(path, rel):
    """Odoo 20 unified ir.access (id,name,model_id,group_id/id,operation,domain) and legacy ir.model.access."""
    rows = []
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for i, r in enumerate(csv.DictReader(fh), start=2):
                if "operation" in r:
                    perm = (r.get("operation") or "").strip()
                    model = r.get("model_id") or ""
                else:
                    perm = "".join(k for k, col in (("r", "perm_read"), ("w", "perm_write"), ("c", "perm_create"), ("u", "perm_unlink")) if (r.get(col) or "0").strip() == "1")
                    model = r.get("model_id:id") or r.get("model_id/id") or ""
                row = {"id": r.get("id"), "l": i, "f": rel, "m": model.strip(),
                       "g": (r.get("group_id/id") or r.get("group_id:id") or "").strip(), "perm": perm}
                dom = (r.get("domain") or "").strip()
                if dom:
                    row["dom"] = dom[:300]
                rows.append(row)
    except Exception:
        pass
    return rows


def count_loc(path):
    try:
        with open(path, "rb") as fh:
            return sum(1 for _ in fh)
    except Exception:
        return 0


def analyze(repo_root, roots=("odoo/addons", "addons")):
    repo_root = Path(repo_root)
    modules = {}
    for r in roots:
        base = repo_root / r
        if not base.is_dir():
            continue
        for mdir in sorted(base.iterdir()):
            man = mdir / "__manifest__.py"
            if not man.is_file():
                continue
            try:
                manifest = ast.literal_eval(man.read_text(encoding="utf-8"))
            except Exception as exc:
                manifest = {"_error": str(exc)}
            modules[mdir.name] = analyze_module(repo_root, mdir, manifest)
    return modules


def analyze_module(repo_root, mdir, manifest):
    name = mdir.name
    rel_dir = str(mdir.relative_to(repo_root))
    mod = {
        "name": name,
        "path": rel_dir,
        "title": manifest.get("name", name),
        "category": manifest.get("category", "Uncategorized"),
        "summary": manifest.get("summary") or "",
        "description": (manifest.get("description") or "").strip()[:600],
        "version": manifest.get("version"),
        "depends": list(manifest.get("depends", [])),
        "auto_install": manifest.get("auto_install", False),
        "application": bool(manifest.get("application", False)),
        "installable": manifest.get("installable", True),
        "license": manifest.get("license"),
        "external": manifest.get("external_dependencies", {}),
        "countries": manifest.get("countries", []),
        "models": [],
        "controllers": [],
        "xml": defaultdict(list),
        "acl": [],
        "js_imports": defaultdict(int),
        "stats": defaultdict(int),
    }
    if mod["auto_install"] and not isinstance(mod["auto_install"], bool):
        mod["auto_install"] = list(mod["auto_install"])
    for dirpath, dirnames, filenames in os.walk(mdir):
        dirnames[:] = [d for d in dirnames if d not in ("i18n", "node_modules", "__pycache__", "lib")]
        for fn in filenames:
            p = Path(dirpath) / fn
            rel = str(p.relative_to(repo_root))
            sub = Path(dirpath).relative_to(mdir).parts
            is_test = bool(sub) and sub[0] == "tests"
            if fn.endswith(".py"):
                mod["stats"]["py_files"] += 1
                mod["stats"]["py_loc"] += count_loc(p)
                if is_test:
                    mod["stats"]["test_files"] += 1
                    if fn.startswith("test_"):
                        try:
                            src = p.read_text(encoding="utf-8")
                            mod["stats"]["test_methods"] += len(re.findall(r"^\s+def test_", src, re.M))
                        except Exception:
                            pass
                    continue
                if fn == "__manifest__.py":
                    continue
                try:
                    v = PyFileVisitor(rel, p.read_text(encoding="utf-8")).run()
                except Exception:
                    mod["stats"]["py_parse_errors"] += 1
                    continue
                mod["models"].extend(v.models)
                mod["controllers"].extend(v.controllers)
            elif fn.endswith(".xml") and not (sub and sub[0] == "static"):
                mod["stats"]["xml_files"] += 1
                for k, items in parse_xml(p, rel, name).items():
                    mod["xml"][k].extend(items)
            elif fn.endswith(".csv") and fn.startswith(("ir.model.access", "ir.access")):
                mod["acl"].extend(parse_acl(p, rel))
            elif fn.endswith(".js") and sub and sub[0] == "static":
                if "tests" in sub:
                    mod["stats"]["js_test_files"] += 1
                    continue
                mod["stats"]["js_files"] += 1
                try:
                    for target in JS_IMPORT_RE.findall(p.read_text(encoding="utf-8", errors="ignore")):
                        if target != name:
                            mod["js_imports"][target] += 1
                except Exception:
                    pass
            elif fn.endswith((".scss", ".css")) and sub and sub[0] == "static":
                mod["stats"]["style_files"] += 1
    mod["xml"] = dict(mod["xml"])
    mod["js_imports"] = dict(mod["js_imports"])
    mod["stats"] = dict(mod["stats"])
    return mod


def main():
    args = sys.argv[1:]
    repo, out = args[0], Path(args[1])
    out.mkdir(parents=True, exist_ok=True)
    modules = analyze(repo)
    (out / "raw_facts.json").write_text(json.dumps(modules, ensure_ascii=False))
    print(f"modules={len(modules)}")


if __name__ == "__main__":
    main()
