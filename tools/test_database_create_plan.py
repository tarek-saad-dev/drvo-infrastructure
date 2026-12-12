import copy
import json
import unittest
from datetime import date

from database_create_plan import create_plan, digest, verify_plan, _unique_object
from project_lookup import REGISTRY, MappingError


class DatabaseCreatePlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads(REGISTRY.read_text(encoding="utf-8"))

    def plan(self, **changes):
        args = dict(repository="drvowa-autoresponse", environment="production",
                    component="app", name="drvo_prod_new_app", engine="sqlserver",
                    budget_mib=256, purpose="new-application", today=date(2026, 12, 12))
        args.update(changes)
        return create_plan(args.pop("registry", self.registry), **args)

    def test_production_never_executes(self):
        p = self.plan()
        self.assertFalse(p["execution_allowed"])
        self.assertFalse(p["mutates_production"])
        self.assertFalse(p["storage_budget_enforced"])
        self.assertEqual(p["status"], "blocked_pending_live_preflight_and_approval")
        self.assertEqual(p["plan_sha256"], digest({k: v for k, v in p.items() if k != "plan_sha256"}))
        self.assertNotIn("credential_reference", json.dumps(p))
        self.assertEqual(p, self.plan())
        self.assertNotEqual(p["plan_sha256"], self.plan(budget_mib=512)["plan_sha256"])

    def test_mysql_backend_only(self):
        p = self.plan(repository="opal-hotel", component="backend", engine="mysql")
        self.assertEqual(p["engine"], "mysql")
        for args in (dict(repository="opal-hotel", engine="mysql"),
                     dict(repository="opal-hotel", component="backend"),
                     dict(engine="mysql"), dict(repository="missing"),
                     dict(repository="cut-salon-rtl-booking"),
                     dict(repository="casher"), dict(repository="whatsapp-bot")):
            with self.subTest(args=args), self.assertRaises(MappingError):
                self.plan(**args)

    def test_staging_requires_expiration(self):
        args = dict(repository="drvo-erp", environment="staging",
                    name="drvo_stg_rehearsal", purpose="migration-rehearsal")
        p = self.plan(**args, expires_on="2026-12-19")
        self.assertEqual(p["expires_on"], "2026-12-19")
        for expiry in (None, "2026-12-12", "2026-11-30", "2027-02-01", "not-a-date"):
            with self.subTest(expiry=expiry), self.assertRaises(MappingError):
                self.plan(**args, expires_on=expiry)
        with self.assertRaises(MappingError):
            self.plan(expires_on="2026-12-19")

    def test_reject_unsafe_names_and_sizes(self):
        for name in ("master", "drvo_stg_wrong", "drvo_prod_A", "drvo_prod_x;DROP", "drvo_prod_" + "a"*60):
            with self.subTest(name=name), self.assertRaises(MappingError):
                self.plan(name=name)
        for size in (True, 0, 15, 10241, "256"):
            with self.subTest(size=size), self.assertRaises(MappingError):
                self.plan(budget_mib=size)

    def test_cross_engine_case_insensitive_collision(self):
        registry = copy.deepcopy(self.registry)
        registry["infrastructure"]["mysql_metadata_verification"]["databases"]["DRVO_PROD_NEW_APP"] = 0
        with self.assertRaises(MappingError):
            self.plan(registry=registry)

    def test_registry_change_invalidates_plan(self):
        registry = copy.deepcopy(self.registry)
        registry["infrastructure"]["operation_catalog"]["notes"] += " reviewed"
        self.assertNotEqual(self.plan()["plan_sha256"], self.plan(registry=registry)["plan_sha256"])


    def test_verify_reviewed_plan(self):
        plan = self.plan()
        self.assertEqual(verify_plan(self.registry, plan, plan["plan_sha256"]), plan)
        for field, value in (("execution_allowed", True), ("mutates_production", True),
                             ("database", "drvo_prod_other"), ("engine", "mysql"),
                             ("requested_storage_budget_mib", 512), ("unknown", "field"),
                             ("schema_version", True)):
            changed = {**plan, field: value}
            with self.subTest(field=field), self.assertRaises(MappingError):
                verify_plan(self.registry, changed, plan["plan_sha256"])
        changed = self.plan(name="drvo_prod_other")
        with self.assertRaises(MappingError):
            verify_plan(self.registry, changed, plan["plan_sha256"])
        for invalid in (None, "", "0"*64):
            with self.subTest(digest=invalid), self.assertRaises(MappingError):
                verify_plan(self.registry, plan, invalid)

    def test_verify_stale_registry_and_expiry(self):
        plan = self.plan()
        registry = copy.deepcopy(self.registry)
        registry["infrastructure"]["operation_catalog"]["notes"] += " changed"
        with self.assertRaises(MappingError):
            verify_plan(registry, plan, plan["plan_sha256"])
        plan = self.plan(repository="drvo-erp", environment="staging",
                         name="drvo_stg_rehearsal", purpose="migration-rehearsal",
                         expires_on="2026-12-19")
        self.assertEqual(verify_plan(self.registry, plan, plan["plan_sha256"],
                                     today=date(2026, 12, 18)), plan)
        with self.assertRaises(MappingError):
            verify_plan(self.registry, plan, plan["plan_sha256"], today=date(2026, 12, 19))

    def test_duplicate_json_keys_blocked(self):
        with self.assertRaises(MappingError):
            json.loads('{"database":"one","database":"two"}', object_pairs_hook=_unique_object)


if __name__ == "__main__":
    unittest.main()
