"""Tests for the proposal (preview-mode) layer: parser, versions, approval rule. No network."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analyzers import req_doc  # noqa: E402
from core import proposals as P  # noqa: E402

SRC = ROOT / "proposals/drvo-erp-accounting/source/REQUIREMENTS_v2.0.txt"


# The real requirements document is kept out of this public repository; the parser test runs only where it exists.
SYNTH = {
    "requirements": [{"id": f"GL-{i:03d}", "group": "GL", "section": "s", "prio": "P0", "impl": ["EXTEND"], "title": "",
                      "text": f"requirement {i}", "accept": "", "links": []} for i in range(1, 6)],
    "addons": [{"name": "drvo_x", "depends": ["account"], "depends_raw": "account", "does": "d", "not": "n"}],
    "models": [{"name": "drvo.x", "fields": "f", "rule": "r"}],
    "decisions": [{"title": "t", "owner": "o"}],
    "questions": [],
}


class ProposalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed = SYNTH

    @unittest.skipUnless(SRC.exists(), "requirements document not present (kept out of the public repo)")
    def test_parser_counts(self):
        p = req_doc.parse(SRC.read_text(encoding="utf-8"))
        self.assertEqual(len(p["requirements"]), 333)
        self.assertEqual(len(p["addons"]), 11)
        self.assertEqual(len(p["models"]), 23)
        self.assertEqual(len(p["decisions"]), 9)
        self.assertEqual(len(p["questions"]), 23)
        ids = [r["id"] for r in p["requirements"]]
        self.assertEqual(len(ids), len(set(ids)))

    def _folder(self):
        d = Path(tempfile.mkdtemp())
        (d / "proposal.json").write_text(json.dumps({"id": "t", "status": "draft", "approvals": [], "versions": []}))
        return d

    def test_commit_is_idempotent_and_chained(self):
        d = self._folder()
        v1 = P.commit(d, self.parsed, "first", "me", now="2027-01-01T00:00:00Z")
        self.assertIsNotNone(v1)
        self.assertIsNone(P.commit(d, self.parsed, "again", "me"))  # unchanged -> no new version
        changed = copy.deepcopy(self.parsed)
        changed["requirements"][0]["text"] += " extra"
        v2 = P.commit(d, changed, "edit", "me")
        self.assertEqual(v2["parent"], v1["id"])
        self.assertEqual(v2["changes"]["requirements"], {"added": 0, "removed": 0, "changed": 1})
        self.assertEqual(P.check_meta(json.loads((d / "proposal.json").read_text())), [])

    def test_approval_rule(self):
        self.assertTrue(P.check_meta({"status": "approved", "approvals": [], "versions": []}))
        self.assertTrue(P.check_meta({"status": "adopted", "approvals": [{"by": "x"}], "versions": []}))
        self.assertEqual(P.check_meta({"status": "approved", "approvals": [{"by": "x", "at": "2027-01-02"}], "versions": []}), [])
        self.assertTrue(P.check_meta({"status": "bogus", "approvals": [], "versions": []}))

    def test_transitions(self):
        self.assertTrue(P.check_transition("draft", "in_review"))
        self.assertFalse(P.check_transition("draft", "adopted"))

    def test_wrong_parent_detected(self):
        meta = {"status": "draft", "approvals": [], "versions": [{"id": "a", "parent": None}, {"id": "b", "parent": "zzz"}]}
        self.assertTrue(any("wrong parent" in e for e in P.check_meta(meta)))


if __name__ == "__main__":
    unittest.main()
