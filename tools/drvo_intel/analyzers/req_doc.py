"""Parser for the DRVO ERP accounting requirements document (plain-text export, tab-separated tables).

Document-specific on purpose: it lives with the analyzers, while the generic version/approval
machinery lives in core/proposals.py. Nothing here is inferred: every record is a row of the document.
"""
import re

ID = re.compile(r"^[A-Z]{2,4}-\d{3}$")
HEAD = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.+)$")
IMPL = ("NATIVE", "CONFIG", "EXTEND", "CUSTOM", "VERIFY")
GROUPS = {
    "FND": "Foundation and reference data", "GL": "General ledger", "AR": "Customers and collections", "AP": "Purchasing and vendors",
    "EXP": "Expenses and custody", "TRS": "Treasury and banks", "PRJ": "Project finance", "BUD": "Budgets", "FOR": "Forecasts",
    "MGT": "Management adjustments", "ADV": "Conditional accounting", "CTL": "Internal control", "SEC": "Security", "REC": "Reconciliation",
    "HIS": "Historical integrity", "REP": "Reports", "UX": "User experience", "INT": "Integrations", "MIG": "Excel migration",
    "NFR": "Non-functional and operations", "VIS": "Living documentation", "QA": "Acceptance tests",
}


def _prio(cell):
    m = re.match(r"\s*(P[012])", cell or "")
    return m.group(1) if m else None


def _impl(cell):
    return [t for t in re.findall(r"NATIVE|CONFIG|EXTEND|CUSTOM|VERIFY", cell or "")]


def parse(text):
    lines = text.split("\n")
    out = {"requirements": [], "addons": [], "models": [], "decisions": [], "questions": []}
    section, in_decisions, in_questions = "", False, False
    for raw in lines:
        ln = raw.rstrip()
        p = [c.strip() for c in ln.split("\t")]
        h = HEAD.match(ln) if "\t" not in ln else None
        if h and len(ln) < 120:
            section = ln.strip()
            in_decisions = section.startswith("23.4")
            in_questions = section.startswith("23.") and not in_decisions
        if ID.match(p[0]) and len(p) >= 3:
            rid = p[0]
            g = rid.split("-")[0]
            r = {"id": rid, "group": g, "section": section, "prio": None, "impl": [], "title": "", "text": "", "accept": "", "links": []}
            if g == "QA":  # id, scenario, expected, linked requirements
                r["text"], r["accept"] = p[1], p[2] if len(p) > 2 else ""
                r["links"] = re.findall(r"[A-Z]{2,4}-\d{3}", p[3]) if len(p) > 3 else []
            elif g == "REP" and len(p) >= 5 and _prio(p[2]):  # id, report, prio, source, acceptance
                r["prio"], r["title"], r["text"], r["accept"] = _prio(p[2]), p[1], p[3], p[4]
            elif _prio(p[1]) and len(p) >= 4 and (_impl(p[1]) or g in ("FND", "GL", "AR", "AP", "EXP", "TRS", "PRJ", "BUD", "FOR", "MGT", "ADV", "CTL", "SEC", "REC", "HIS")):
                r["prio"], r["impl"], r["text"], r["accept"] = _prio(p[1]), _impl(p[1]), p[2], p[3]
            elif _prio(p[1]):  # id, prio, text [, acceptance]
                r["prio"], r["text"], r["accept"] = _prio(p[1]), p[2], p[3] if len(p) > 3 else ""
            else:
                continue
            out["requirements"].append(r)
        elif p[0].startswith("drvo_") and len(p) >= 4:
            deps = [t for t in re.findall(r"[a-z][a-z0-9_]*", p[1])]
            out["addons"].append({"name": p[0], "depends": deps, "depends_raw": p[1], "does": p[2], "not": p[3]})
        elif re.match(r"^drvo\.[a-z_.]+$", p[0]) and len(p) >= 3:
            out["models"].append({"name": p[0], "fields": p[1], "rule": p[2]})
        elif in_decisions and len(p) == 2 and p[0] not in ("Decision",) and p[0]:
            out["decisions"].append({"title": p[0], "owner": p[1], "status": "open"})
        elif in_questions and ln.strip().endswith("؟"):
            out["questions"].append({"group": section, "text": ln.strip(), "status": "open"})
    ids = [r["id"] for r in out["requirements"]]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise ValueError("duplicate requirement IDs: " + ", ".join(sorted(dup)))
    return out
