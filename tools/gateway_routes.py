#!/usr/bin/env python3
"""Read-only route discovery; registry evidence never grants execution authority."""
import argparse
import json
import sys

from project_lookup import REGISTRY, MappingError, find_project, resolve

CENTRAL = "tarek-saad-dev/drvo-infrastructure"
PILOT_PATH = ".github/workflows/registry-validation.yml"


def pilot_route(registry):
    project = find_project(registry, CENTRAL)
    entry = registry.get("infrastructure", {}).get("operation_catalog", {}).get("registry_validation")
    expected = {
        "status": "gateway_pilot_pending_live_acceptance",
        "repository": CENTRAL,
        "workflow": PILOT_PATH,
        "ref": "main",
        "inputs": ["expected_sha", "request_id"],
        "mutates_production": False,
    }
    if project.get("production_mapping") != "management_only" or entry != expected:
        raise MappingError("Gateway pilot route changed; separate review required")
    return entry


def route(registry, repository, environment, component, operation):
    project = find_project(registry, repository)
    name = project["repository"]
    if component not in ("app", "backend") or environment not in ("management", "production", "staging"):
        raise MappingError("Explicit environment and component required")
    result = {"repository": name, "environment": environment, "component": component,
              "operation": operation, "execution_allowed": False,
              "requires_current_verification": True}
    if name == CENTRAL and environment == "management" and component == "app":
        if operation == "registry-validation":
            entry = pilot_route(registry)
            return {**result, "transport": "github_app_dispatch_pilot", "workflow": entry["workflow"],
                    "ref": entry["ref"], "inputs": entry["inputs"],
                    "state": "BLOCKED", "reason": "LIVE_GATEWAY_ACCEPTANCE_PENDING"}
        if operation == "inventory":
            entry = registry.get("infrastructure", {}).get("operation_catalog", {}).get("inventory", {})
            if (entry.get("status") == "verified_direct_request"
                    and entry.get("repository") == CENTRAL and entry.get("issue") == 35
                    and entry.get("command") == "drvo inventory"
                    and entry.get("workflow") == ".github/workflows/production-inventory.yml"
                    and entry.get("mutates_production") is False and entry.get("evidence")):
                return {**result, "transport": "existing_fixed_owner_request",
                        "workflow": entry["workflow"], "issue": 35,
                        "command": entry["command"], "evidence": entry["evidence"],
                        "state": "REGISTERED", "reason": "USE_EXISTING_REVIEWED_ROUTE"}
        return {**result, "state": "BLOCKED", "reason": "NO_VERIFIED_MANAGEMENT_ROUTE"}
    if environment == "management":
        raise MappingError("No management route for selected project")
    target = resolve(registry, name, environment, component)
    if operation == "deploy":
        entry = target["deployment_route"]
        return {**result, "state": "BLOCKED", "reason": "DEPLOYMENT_GATEWAY_NOT_VERIFIED",
                "registered_status": entry["status"], "existing_workflow": entry.get("workflow"),
                "existing_trigger": entry.get("trigger"),
                "end_to_end_reverified": entry.get("end_to_end_reverified") is True}
    matches = [op for op in target["operations"] if op.get("name") == operation]
    if len(matches) != 1:
        return {**result, "state": "BLOCKED", "reason": "NO_UNIQUE_REGISTERED_OPERATION"}
    entry = matches[0]
    if (name == "tarek-saad-dev/drvowa-autoresponse" and environment == "production"
            and component == "app" and operation == "plan-count"
            and entry.get("status") == "verified_direct_request_and_manual_workflow"
            and entry.get("mutates_production") is False
            and entry.get("repository") == CENTRAL and entry.get("issue_number") == 35
            and entry.get("workflow") == ".github/workflows/scoped-plan-reader.yml"
            and entry.get("direct_request") == "drvo db drvowa plan-count"
            and entry.get("direct_evidence")):
        return {**result, "state": "REGISTERED", "reason": "USE_EXISTING_REVIEWED_ROUTE",
                "transport": "existing_fixed_owner_request", "workflow_repository": CENTRAL,
                "workflow": entry["workflow"], "issue": 35, "command": entry["direct_request"],
                "evidence": entry["direct_evidence"]}
    return {**result, "state": "BLOCKED", "reason": "EXECUTION_ROUTE_NOT_VERIFIED",
            "registered_status": entry.get("status"), "existing_workflow": entry.get("workflow")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--environment", choices=["management", "production", "staging"], required=True)
    parser.add_argument("--component", choices=["app", "backend"], required=True)
    parser.add_argument("--operation", required=True)
    args = parser.parse_args()
    try:
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        result = route(registry, args.repository, args.environment, args.component, args.operation)
    except (MappingError, OSError, TypeError, KeyError, ValueError):
        print(json.dumps({"state": "BLOCKED", "reason": "INVALID_OR_UNREGISTERED_TARGET",
                          "execution_allowed": False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "REGISTERED" else 2


if __name__ == "__main__":
    sys.exit(main())
