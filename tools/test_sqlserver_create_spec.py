import unittest
from datetime import date

from database_create_plan import create_plan
from project_lookup import MappingError
from sqlserver_create_spec import compile_spec, fixture_registry, fixture_spec, safe_directory


class SqlServerCreationSpecTests(unittest.TestCase):
    def setUp(self):
        self.registry = fixture_registry()
        self.today = date(2026, 12, 12)

    def plan(self, budget=64):
        return create_plan(self.registry, "fixture/sqlserver", "staging", "app",
                           "drvo_stg_fixture", "sqlserver", budget, "isolated-test",
                           "2026-12-19", today=self.today)

    def compile(self, plan, data="/var/opt/mssql/data", log="/var/opt/mssql/log",
                digest=None):
        return compile_spec(self.registry, plan, digest or plan["plan_sha256"],
                            data, log, today=self.today)

    def test_budget_is_bound_to_verified_plan(self):
        for budget in (32, 64, 257, 10240):
            with self.subTest(budget=budget):
                spec = self.compile(self.plan(budget))
                self.assertFalse(spec["execution_allowed"])
                self.assertEqual(spec["budget_mib"], budget)
                self.assertEqual(spec["data_max_mib"] + spec["log_max_mib"], budget)
                self.assertIn(f'MAXSIZE={spec["data_max_mib"]}MB', spec["create_sql"])
                self.assertIn(f'MAXSIZE={spec["log_max_mib"]}MB', spec["create_sql"])
                self.assertIn("is_percent_growth=0", spec["verify_sql"])

    def test_reject_altered_plan_and_digest(self):
        plan = self.plan()
        with self.assertRaises(MappingError):
            self.compile({**plan, "requested_storage_budget_mib": 128})
        with self.assertRaises(MappingError):
            self.compile(plan, digest="0"*64)
        with self.assertRaises(MappingError):
            self.compile(self.plan(16))

    def test_path_boundaries(self):
        for path in ("relative", "/", "/var/../etc", "/var//data", "/var/data/",
                     "/var/'data", "/var/data;DROP", "/var/data\n"):
            with self.subTest(path=path), self.assertRaises(MappingError):
                safe_directory(path)
        spec = self.compile(self.plan())
        self.assertIn("/var/opt/mssql/data/drvo_stg_fixture.mdf", spec["create_sql"])
        self.assertIn("/var/opt/mssql/log/drvo_stg_fixture_log.ldf", spec["collision_sql"])

    def test_fixture_is_synthetic_and_fixed(self):
        spec = fixture_spec()
        self.assertEqual(spec["database"], "drvo_stg_fixture")
        self.assertEqual(spec["budget_mib"], 64)
        self.assertIn("LOWER(name)", spec["collision_sql"])
        self.assertIn("sys.master_files", spec["collision_sql"])
        self.assertIn("state=0", spec["verify_sql"])
        self.assertNotIn("DROP ", spec["create_sql"])
        self.assertFalse(spec["execution_allowed"])


if __name__ == "__main__":
    unittest.main()
