"""Proposals: versioned, *unapproved* design work kept apart from the committed knowledge model (project-agnostic).

A proposal is a folder:  proposal.json (hand-kept metadata)  +  source/ (the document)  +  versions/<id>.json
(content-addressed snapshots, like commits). The explorer shows it only in Preview mode and never merges it into
the committed graph. Status can only be 'approved' or 'adopted' when a named approval is recorded in proposal.json,
and that file changes only through a reviewed pull request - git is the audit trail.
"""
import datetime
import hashlib
import json
import re
from pathlib import Path

STATUSES = ["draft", "in_review", "approved", "adopted", "rejected", "abandoned"]
ALLOWED = {"draft": {"in_review", "abandoned"}, "in_review": {"draft", "approved", "rejected", "abandoned"},
           "approved": {"adopted", "in_review", "abandoned"}, "adopted": set(), "rejected": {"draft"}, "abandoned": {"draft"}}
NEEDS_APPROVAL = {"approved", "adopted"}


def _canon(o):
    return json.dumps(o, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def snapshot(parsed):
    """Only what defines the design; order-independent."""
    return {
        "requirements": {r["id"]: {k: r[k] for k in ("prio", "impl", "title", "text", "accept", "links")} for r in parsed["requirements"]},
        "addons": {a["name"]: {"depends": a["depends"], "does": a["does"], "not": a["not"]} for a in parsed["addons"]},
        "models": {m["name"]: {"fields": m["fields"], "rule": m["rule"]} for m in parsed["models"]},
        "decisions": {d["title"]: d["owner"] for d in parsed["decisions"]},
    }


def version_id(snap, parent):
    return hashlib.sha256((_canon(snap) + "|" + (parent or "")).encode()).hexdigest()[:10]


def diff_snapshots(a, b):
    """What changed going from snapshot a (older, may be None) to b."""
    a = a or {"requirements": {}, "addons": {}, "models": {}, "decisions": {}}
    out = {}
    for k in ("requirements", "addons", "models", "decisions"):
        ka, kb = set(a[k]), set(b[k])
        out[k] = {"added": sorted(kb - ka), "removed": sorted(ka - kb), "changed": sorted(x for x in ka & kb if a[k][x] != b[k][x])}
    return out


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit(folder, parsed, message, author, now=None):
    """Record the parsed source as a new version. Returns the version entry, or None if nothing changed."""
    folder = Path(folder)
    meta = json.loads((folder / "proposal.json").read_text())
    snap = snapshot(parsed)
    parent = meta["versions"][-1]["id"] if meta["versions"] else None
    if parent:
        prev = json.loads((folder / "versions" / f"{parent}.json").read_text())["snapshot"]
        if _canon(prev) == _canon(snap):
            return None
    vid = version_id(snap, parent)
    d = diff_snapshots(prev if parent else None, snap)
    entry = {"id": vid, "parent": parent, "message": message, "author": author, "at": now or _now(),
             "counts": {k: len(v) for k, v in snap.items()},
             "changes": {k: {t: len(v[t]) for t in v} for k, v in d.items()}}
    (folder / "versions").mkdir(exist_ok=True)
    (folder / "versions" / f"{vid}.json").write_text(json.dumps({"id": vid, "snapshot": snap}, ensure_ascii=False, indent=1))
    meta["versions"].append(entry)
    (folder / "proposal.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    return entry


def check_meta(meta):
    errs = []
    if meta.get("status") not in STATUSES:
        errs.append(f"unknown status {meta.get('status')!r}")
    if meta.get("status") in NEEDS_APPROVAL:
        ok = [a for a in meta.get("approvals", []) if a.get("by") and a.get("at")]
        if not ok:
            errs.append(f"status {meta['status']!r} requires a recorded approval (by, at)")
    for a in meta.get("approvals", []):
        if not (a.get("by") and a.get("at")):
            errs.append("every approval needs 'by' and 'at'")
    ids = [v["id"] for v in meta.get("versions", [])]
    if len(ids) != len(set(ids)):
        errs.append("duplicate version ids")
    for i, v in enumerate(meta.get("versions", [])):
        if v["parent"] != (ids[i - 1] if i else None):
            errs.append(f"version {v['id']} has the wrong parent")
    return errs


def check_transition(old, new):
    return old == new or new in ALLOWED.get(old, set())


def mentions(text, models, modules):
    """Models (dotted names) and underscore modules named verbatim in a text. Single-word modules are not guessed."""
    found_models, found_mods = set(), set()
    for tok in set(re.findall(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", text)):
        if tok in models:
            found_models.add(tok)
    for tok in set(re.findall(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", text)):
        if tok in modules:
            found_mods.add(tok)
    for m in found_models:
        found_mods.add(models[m]["module"])
    return sorted(found_models), sorted(found_mods)


def build(folder, graph, models, parsed):
    """Enrich the head version with links to the committed model. Returns (proposal_dict, errors)."""
    folder = Path(folder)
    meta = json.loads((folder / "proposal.json").read_text())
    errs = check_meta(meta)
    mods = {m["name"] for m in graph["modules"]}
    addons = {a["name"]: dict(a) for a in parsed["addons"]}
    rules = meta["addon_map"]

    def addon_of(rid):
        if rid in rules.get("ids", {}):
            return rules["ids"][rid]
        return rules["prefix"].get(rid.split("-")[0])

    reqs = []
    for r in parsed["requirements"]:
        r = dict(r)
        mm, mo = mentions(" ".join([r["title"], r["text"], r["accept"]]), models, mods)
        r["models"], r["modules"], r["addon"] = mm, mo, addon_of(r["id"])
        reqs.append(r)
    byid = {r["id"]: r for r in reqs}
    for r in reqs:
        for x in r["links"]:
            if x not in byid:
                errs.append(f"{r['id']} links to unknown requirement {x}")
    dep_checked = 0
    for a in addons.values():
        ok, note = [], []
        for d in a["depends"]:
            if d in mods or d in addons:
                ok.append(d)
            elif re.search(r"[\u0600-\u06FF]", a["depends_raw"]):
                note.append(d)
            else:
                errs.append(f"{a['name']} depends on unknown module {d}")
        a["depends"], a["depends_note"] = ok, note
        a["kind"] = ["committed" if d in mods else "proposed" for d in ok]
        dep_checked += len(ok)
        a["requirements"] = [r["id"] for r in reqs if r["addon"] == a["name"]]
        a["models"] = []
    pm = []
    for m in parsed["models"]:
        m = dict(m)
        m["addon"] = meta["model_map"].get(m["name"])
        if m["addon"] and m["addon"] not in addons:
            errs.append(f"model {m['name']} mapped to unknown add-on {m['addon']}")
        m["links"] = []
        for lk in meta["model_links"].get(m["name"], []):
            tgt = lk["to"]
            if tgt not in models and tgt not in {x["name"] for x in parsed["models"]}:
                errs.append(f"model link {m['name']} -> {tgt}: target not found")
            m["links"].append(lk)
        if m["addon"] in addons:
            addons[m["addon"]]["models"].append(m["name"])
        pm.append(m)
    cur = json.loads((folder / "versions" / f"{meta['versions'][-1]['id']}.json").read_text())["snapshot"] if meta["versions"] else None
    if cur is not None and cur != snapshot(parsed):
        errs.append("source changed since the last version: run `propose.py commit` to record it")
    prio = {}
    for r in reqs:
        prio[r["prio"] or "none"] = prio.get(r["prio"] or "none", 0) + 1
    out = {
        "id": meta["id"], "title": meta["title"], "summary": meta["summary"], "status": meta["status"], "approved": meta["status"] in NEEDS_APPROVAL,
        "base": meta["base"], "author": meta["author"], "created": meta["created"], "approvals": meta.get("approvals", []),
        "versions": meta["versions"], "head": meta["versions"][-1]["id"] if meta["versions"] else None,
        "source": meta["source"], "notes": meta.get("notes", []),
        "addons": list(addons.values()), "models": pm, "requirements": reqs,
        "decisions": parsed["decisions"], "questions": parsed["questions"],
        "stats": {"requirements": len(reqs), "priority": prio, "addons": len(addons), "models": len(pm), "decisions": len(parsed["decisions"]),
                  "questions": len(parsed["questions"]), "dependencies_checked": dep_checked,
                  "mentioned_modules": len({m for r in reqs for m in r["modules"]})},
    }
    return out, errs
