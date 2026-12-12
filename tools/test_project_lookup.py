import json
import unittest
from project_lookup import REGISTRY, MappingError, find_project, resolve


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads(REGISTRY.read_text(encoding="utf-8"))

    def test_unique_repositories(self):
        names = [p["repository"].casefold() for p in self.registry["repositories"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 25)

    def test_case_insensitive_exact_match(self):
        self.assertEqual(find_project(self.registry, "TAREK-SAAD-DEV/Hawai")["repository"], "tarek-saad-dev/Hawai")
        with self.assertRaises(MappingError):
            find_project(self.registry, "haw")

    def test_cut_direct_endpoint_blocked(self):
        x = resolve(self.registry, "cut-salon-rtl-booking", "production")
        self.assertFalse(x["database"]["application_connection_verified"])
        self.assertIsNone(x["database"]["credential_reference"])
        self.assertEqual(x["data_access_reference"]["repository"], "tarek-saad-dev/casher")

    def test_casher_stage_separate(self):
        self.assertEqual(resolve(self.registry, "casher", "production")["database"]["name"], "last132")
        self.assertEqual(resolve(self.registry, "casher", "staging")["database"]["name"], "last132_agent")

    def test_erp_staging_only(self):
        with self.assertRaises(MappingError):
            resolve(self.registry, "drvo-erp", "production")
        x = resolve(self.registry, "drvo-erp", "staging")
        self.assertEqual(x["database"]["name"], "DRVO_ERP_STAGING")
        self.assertTrue(x["database"]["application_connection_verified"])

    def test_hotel_frontend_backend_separate(self):
        for project, db in [("opal-hotel", "opal-poolside"), ("zalina", "zalina")]:
            self.assertIsNone(resolve(self.registry, project, "production")["database"])
            x = resolve(self.registry, project, "production", "backend")
            self.assertEqual(x["database"]["name"], db)
            self.assertTrue(x["database"]["application_connection_verified"])

    def test_no_inferred_access(self):
        for project in ("Hawai", "drvo-infrastructure", "missing"):
            with self.assertRaises(MappingError):
                resolve(self.registry, project, "production")
        with self.assertRaises(MappingError):
            resolve(self.registry, "opal-hotel", "staging")
        with self.assertRaises(MappingError):
            resolve(self.registry, "whatsapp-bot", "production", "backend")

    def test_drvo_central_has_no_vps_database(self):
        x = resolve(self.registry, "DRVO-Agent-Control", "production")
        self.assertEqual(x["source_path"], "/opt/drvo")
        self.assertEqual(x["services"], ["drvo-central.service"])
        self.assertIsNone(x["database"])
        self.assertEqual(x["deployment_route"]["status"], "verified_fixed_release_activation")
        self.assertFalse(x["operations"][0]["mutates_production"])
        for environment, component in (("production", "backend"), ("staging", "app")):
            with self.assertRaises(MappingError):
                resolve(self.registry, "DRVO-Agent-Control", environment, component)

    def test_only_fixed_reader(self):
        x = resolve(self.registry, "drvowa-autoresponse", "production")
        self.assertEqual(x["database"]["routine_query"]["operation"], "plan-count")
        self.assertEqual(x["database"]["routine_query"]["status"], "verified_fixed_query_only")
        self.assertEqual(resolve(self.registry, "casher", "production")["database"]["routine_query"]["status"], "not_verified_for_business_queries")
        self.assertEqual(x["authorization"], "none; informational lookup only")

    def test_deployment_route_boundaries(self):
        for project in ("casher", "cut-salon-rtl-booking"):
            route = resolve(self.registry, project, "production")["deployment_route"]
            self.assertEqual(route["status"], "existing_workflow_observed")
            self.assertEqual(route["approval"], "routine_agent_authorized")
            self.assertFalse(route["end_to_end_reverified"])
        self.assertEqual(resolve(self.registry, "casher", "staging")["deployment_route"]["status"], "not_registered_for_target")
        self.assertEqual(resolve(self.registry, "opal-hotel", "production")["deployment_route"]["status"], "adapter_preparation_incomplete")
        self.assertEqual(resolve(self.registry, "opal-hotel", "production", "backend")["deployment_route"]["status"], "not_registered_for_target")
        self.assertEqual(resolve(self.registry, "drvo-erp", "staging")["deployment_route"]["status"], "staging_only_review_required")

    def test_operation_evidence_and_target_scope(self):
        casher = resolve(self.registry, "casher", "production")
        ops = {op["name"]: op for op in casher["operations"]}
        self.assertFalse(ops["migration-plan"]["mutates_production"])
        self.assertIn("specific_approval", ops["migration-apply"]["status"])
        self.assertEqual(resolve(self.registry, "casher", "staging")["operations"], [])
        self.assertEqual(resolve(self.registry, "opal-hotel", "production", "backend")["operations"], [])
        reader = resolve(self.registry, "drvowa-autoresponse", "production")["operations"][0]
        self.assertEqual(reader["status"], "verified_direct_request_and_manual_workflow")
        self.assertEqual(reader["direct_request"], "drvo db drvowa plan-count")
        self.assertEqual(reader["issue_number"], 35)
        self.assertEqual(reader["direct_evidence"], "https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/49000157680")
        self.assertEqual(reader["direct_verified_at"], "2026-12-12T16:52:15Z")
        self.assertEqual(reader["evidence"], "https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/48674302997")
        self.assertFalse(reader["mutates_production"])
        self.assertEqual(casher["central_inventory"]["status"], "verified_direct_request")

    def test_all_partial_targets(self):
        for p in self.registry["repositories"]:
            if p["production_mapping"] != "partial":
                continue
            env = p["production"].get("environment", "production")
            x = resolve(self.registry, p["repository"], env)
            self.assertEqual(x["repository"], p["repository"])
            self.assertTrue(x["requires_current_verification"])


if __name__ == "__main__":
    unittest.main()
