"""Tests for the DRVO Software Intelligence Odoo adapter, flow engine and diff (no network, no Odoo needed)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURE = HERE / "fixture"
sys.path.insert(0, str(ROOT))

from analyzers.odoo_flows import FlowEngine, install_set  # noqa: E402


def build(repo, out, sha="a" * 40):
    subprocess.run([sys.executable, "-I", str(ROOT / "analyzers/odoo_analyzer.py"), str(repo), str(out)], check=True, capture_output=True)
    subprocess.run([sys.executable, "-I", str(ROOT / "analyzers/odoo_normalize.py"), str(out / "raw_facts.json"), str(out / "km"), sha,
                    "https://example.invalid/repo"], check=True, capture_output=True)
    return out / "km"


class DrvoIntelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.km = build(FIXTURE, cls.tmp / "a")
        cls.g = json.loads((cls.km / "graph.json").read_text())
        cls.mods = {m["name"]: m for m in cls.g["modules"]}
        cls.edges = {(e["s"], e["t"], e["type"]) for e in cls.g["edges"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_modules_and_metrics(self):
        self.assertEqual(set(self.mods), {"base", "alpha", "beta"})
        self.assertEqual(self.mods["base"]["metrics"]["dependents_all"], 2)
        self.assertTrue(self.mods["beta"]["bridge"] is False)  # single-domain depends

    def test_typed_edges_with_evidence(self):
        for edge in [("beta", "alpha", "depends"), ("beta", "alpha", "extends"), ("alpha", "base", "relates"), ("alpha", "base", "depends")]:
            self.assertIn(edge, self.edges)
        ext = next(e for e in self.g["edges"] if (e["s"], e["t"], e["type"]) == ("beta", "alpha", "extends"))
        self.assertIn("overrides _hook", ext["ev"][0]["d"])
        self.assertTrue(ext["ev"][0]["f"].endswith("beta/models/order.py"))

    def test_models_and_explanation(self):
        models = json.loads((self.km / "models.json").read_text())["models"]
        self.assertEqual(models["x.order"]["extenders"], ["beta"])
        self.assertEqual(models["res.partner"]["explanation"], "A person or company.")
        self.assertIn(["x.order", "partner_id", "Many2one", "alpha"], models["res.partner"]["rel_in"])

    def test_flow_follows_override_chain(self):
        ent = json.loads((self.km / "flows/entries.json").read_text())
        ix = json.loads((self.km / "flows/methods.json").read_text())
        self.assertIn("x.order:action_confirm", {e["id"] for e in ent["entries"]})
        inst = install_set(["alpha"], self.mods)
        self.assertEqual(inst, {"base", "alpha", "beta"})  # beta auto-installs
        steps = FlowEngine(ix, self.mods, inst).flow("x.order", "action_confirm")
        seq = [(s["k"], s.get("mo"), s.get("me") or s.get("op"), s.get("mod")) for s in steps]
        self.assertEqual(seq, [
            ("entry", "x.order", "action_confirm", "alpha"),
            ("db", "x.order", "write", None),
            ("call", "x.order", "_hook", "beta"),
            ("db", "y.thing", "create", None),
            ("super", "x.order", "_hook", "alpha"),
            ("call", "x.order.line", "_line_hook", "alpha"),
        ])
        self.assertEqual(steps[0]["r"], ["UserError"])
        only_alpha = FlowEngine(ix, self.mods, {"base", "alpha"}).flow("x.order", "action_confirm")
        self.assertNotIn("beta", {s.get("mod") for s in only_alpha})

    def test_diff_detects_changes(self):
        repo2 = self.tmp / "repo2"
        shutil.copytree(FIXTURE, repo2)
        p = repo2 / "addons/beta/models/order.py"
        p.write_text(p.read_text().replace('    thing_id = fields.Many2one("y.thing")', '    thing_id = fields.Many2one("y.thing")\n    note = fields.Char()'))
        km2 = build(repo2, self.tmp / "b", sha="b" * 40)
        out = self.tmp / "d"
        subprocess.run([sys.executable, "-I", str(ROOT / "core/diff.py"), str(self.km), str(km2), str(out)], check=True, capture_output=True)
        d = json.loads((out / "diff.json").read_text())
        self.assertEqual([(f["model"], f["field"], f["module"]) for f in d["fields_added"]], [("x.order", "note", "beta")])
        self.assertEqual(d["modules_touched"], ["beta"])
        self.assertIn("Fields added", (out / "diff.md").read_text())


if __name__ == "__main__":
    unittest.main()
