import copy
import json
import unittest

from gateway_routes import CENTRAL, pilot_route, route
from project_lookup import REGISTRY, MappingError


class GatewayRoutesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads(REGISTRY.read_text(encoding="utf-8"))

    def test_pilot_requires_exact_registry_contract(self):
        self.assertEqual(pilot_route(self.registry)["ref"], "main")
        result = route(self.registry, CENTRAL, "management", "app", "registry-validation")
        self.assertFalse(result["execution_allowed"])
        self.assertEqual(result["state"], "BLOCKED")
        for field, bad in (("ref", "other"), ("mutates_production", True),
                           ("workflow", ".github/workflows/deploy.yml"),
                           ("repository", "other/repo"), ("inputs", ["shell"])):
            changed = copy.deepcopy(self.registry)
            changed["infrastructure"]["operation_catalog"]["registry_validation"][field] = bad
            with self.subTest(field=field), self.assertRaises(MappingError):
                pilot_route(changed)

    def test_existing_fixed_read_only_routes(self):
        for project, environment, operation, command in (
            (CENTRAL, "management", "inventory", "drvo inventory"),
            ("drvowa-autoresponse", "production", "plan-count", "drvo db drvowa plan-count"),
        ):
            result = route(self.registry, project, environment, "app", operation)
            self.assertEqual(result["state"], "REGISTERED")
            self.assertEqual(result["transport"], "existing_fixed_owner_request")
            self.assertEqual(result["issue"], 35)
            self.assertEqual(result["command"], command)
            self.assertFalse(result["execution_allowed"])
            self.assertNotIn("credential_reference", json.dumps(result))

    def test_project_and_environment_isolation(self):
        for project, environment, component in (
            ("Hawai", "production", "app"), ("missing", "production", "app"),
            ("drvo-erp", "production", "app"), ("opal-hotel", "staging", "app"),
            ("drvowa-autoresponse", "management", "app"),
        ):
            with self.subTest(project=project), self.assertRaises(MappingError):
                route(self.registry, project, environment, component, "plan-count")
        for project, environment, component in (
            ("casher", "production", "app"), ("opal-hotel", "production", "backend"),
            ("drvo-erp", "staging", "app"),
        ):
            result = route(self.registry, project, environment, component, "plan-count")
            self.assertEqual(result["state"], "BLOCKED")

    def test_deploy_migration_and_creation_not_promoted(self):
        for project, environment, component, operation in (
            ("casher", "production", "app", "migration-apply"),
            ("casher", "production", "app", "migration-plan"),
            ("opal-hotel", "production", "backend", "database-create"),
            ("DRVO-Agent-Control", "production", "app", "deploy"),
            ("opal-hotel", "production", "app", "deploy"),
        ):
            result = route(self.registry, project, environment, component, operation)
            self.assertEqual(result["state"], "BLOCKED")
            self.assertFalse(result["execution_allowed"])

    def test_altered_or_duplicate_direct_route_refused(self):
        for field, bad in (("repository", "other/repo"), ("issue_number", 36),
                           ("direct_request", "unregistered"), ("mutates_production", True)):
            changed = copy.deepcopy(self.registry)
            project = next(p for p in changed["repositories"] if p["repository"] == "tarek-saad-dev/drvowa-autoresponse")
            project["operations"][0][field] = bad
            self.assertEqual(route(changed, "drvowa-autoresponse", "production", "app", "plan-count")["state"], "BLOCKED")
        changed = copy.deepcopy(self.registry)
        project = next(p for p in changed["repositories"] if p["repository"] == "tarek-saad-dev/drvowa-autoresponse")
        project["operations"].append(copy.deepcopy(project["operations"][0]))
        self.assertEqual(route(changed, "drvowa-autoresponse", "production", "app", "plan-count")["state"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
