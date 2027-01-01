#!/usr/bin/env python3
"""Proposal workflow (git-like, for unapproved design work).

  propose.py commit  PROPOSAL_DIR -m "message" [--author NAME]   record the source as a new version
  propose.py build   PROPOSAL_DIR... --km KM_DIR --out OUT_DIR    write OUT_DIR/proposals/*.json for the explorer
  propose.py check   PROPOSAL_DIR --km KM_DIR                     validate only (exit 1 on errors)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyzers import req_doc  # noqa: E402
from core import proposals  # noqa: E402


def parsed_of(folder):
    meta = json.loads((Path(folder) / "proposal.json").read_text())
    return req_doc.parse((Path(folder) / meta["source"]["file"]).read_text(encoding="utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("commit"); c.add_argument("folder"); c.add_argument("-m", "--message", required=True); c.add_argument("--author", default="tarek-saad-dev")
    for n in ("build", "check"):
        b = sub.add_parser(n); b.add_argument("folders", nargs="+"); b.add_argument("--km", required=True)
        if n == "build":
            b.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "commit":
        e = proposals.commit(a.folder, parsed_of(a.folder), a.message, a.author)
        print("nothing changed since the last version" if e is None else f"[{e['id']}] {e['message']}  ({e['counts']['requirements']} requirements)")
        return 0
    km = Path(a.km)
    graph = json.loads((km / "graph.json").read_text()); models = json.loads((km / "models.json").read_text())["models"]
    bad, index = 0, []
    for f in a.folders:
        built, errs = proposals.build(f, graph, models, parsed_of(f))
        for e in errs:
            print(f"{built['id']}: ERROR {e}", file=sys.stderr)
        bad += len(errs)
        if a.cmd == "build" and not errs:
            out = Path(a.out) / "proposals"; out.mkdir(parents=True, exist_ok=True)
            (out / f"{built['id']}.json").write_text(json.dumps(built, ensure_ascii=False, separators=(",", ":")))
            index.append({k: built[k] for k in ("id", "title", "status", "head")} | {"stats": built["stats"]})
    if a.cmd == "build" and not bad:
        (Path(a.out) / "proposals" / "index.json").write_text(json.dumps({"proposals": index}, ensure_ascii=False))
        print(f"built {len(index)} proposal(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
