#!/usr/bin/env python3
"""Resolve documented targets only. No network, credentials access or execution."""
import argparse
import json
import sys
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "projects" / "registry.json"


class MappingError(ValueError):
    pass


def find_project(registry, name):
    if registry.get("schema_version") != 2:
        raise MappingError("Unsupported registry schema")
    names = registry["repositories"]
    key = name.casefold()
    matches = [p for p in names if p["repository"].casefold() == key
               or p["repository"].split("/")[-1].casefold() == key]
    if len(matches) != 1:
        raise MappingError("Unknown or ambiguous repository; use exact repository name")
    return matches[0]


def database_summary(db):
    if not db or not db.get("name"):
        return None
    verified = db.get("connection_verified") is True or db.get("application_connection_verified") is True
    reader = db.get("scoped_reader") or {}
    return {
        "name": db["name"],
        "engine": db.get("engine"),
        "application_connection_verified": verified,
        "central_admin_metadata_verified": db.get("central_admin_metadata_verified") is True,
        "credential_reference": db.get("credentials_reference"),
        "connection_evidence": db.get("connection_evidence") or (db.get("application_config_probe") or {}).get("evidence"),
        "configuration_probe_status": (db.get("application_config_probe") or {}).get("status"),
        "routine_query": {
            "status": "verified_fixed_query_only",
            "operation": reader.get("verified_query"),
            "workflow": reader.get("manual_workflow"),
            "credential_reference": reader.get("credential_reference"),
            "scope": reader.get("scope"),
            "evidence": reader.get("evidence"),
        } if verified and reader.get("status") == "verified" and reader.get("database") == db["name"] and reader.get("verified_query") else {
            "status": "not_verified_for_business_queries"
        },
    }


def resolve(registry, name, environment, component="app"):
    p = find_project(registry, name)
    status = p["production_mapping"]
    result = {
        "repository": p["repository"],
        "environment": environment,
        "component": component,
        "mapping_status": status,
        "authorization": "none; informational lookup only",
        "requires_current_verification": True,
    }
    if status != "partial":
        raise MappingError(f"{p['repository']}: {status}; no registered VPS application target")
    app = p["production"]
    if environment == "staging":
        if component != "app":
            raise MappingError("No registered staging backend component")
        if app.get("environment") == "staging":
            target = app
            db = app.get("staging_database")
        elif app.get("staging"):
            target = app["staging"]
            db = target.get("database")
        else:
            raise MappingError("No registered staging target")
    elif environment == "production":
        if app.get("environment") == "staging":
            raise MappingError("Staging only; no registered production target")
        if component == "backend":
            target = app.get("backend")
            if not target:
                raise MappingError("No separately registered backend")
        else:
            target = app
        db = target.get("database")
    else:
        raise MappingError("Explicit production or staging environment required")

    result.update({
        "source_path": target.get("source_path"),
        "source_path_candidate": target.get("source_path_candidate"),
        "observed_working_directory": target.get("observed_working_directory"),
        "release_root": target.get("release_root"),
        "services": target.get("services", [target["service"]] if target.get("service") else []),
        "runtime_user": target.get("runtime_user"),
        "configured_domains": target.get("configured_domains", []),
        "domain_candidates": target.get("configured_domain_candidates", [target["domain_candidate"]] if target.get("domain_candidate") else []),
        "verified_listener": target.get("verified_listener"),
        "mapping_note": target.get("mapping_note"),
        "database": database_summary(db),
    })
    if environment == "production" and component == "app" and app.get("application_data_access"):
        route = app["application_data_access"]
        result["data_access_reference"] = {
            "repository": route["repository"],
            "database": route["database"],
            "note": route["note"],
        }
        # Do not recommend the unverified CUT Website credential or silently route SQL.
        if result["database"]:
            result["database"]["credential_reference"] = None
        result["direct_database_access"] = "unverified; resolve owning repository separately"
    route = p.get("deployment_route")
    if route and route.get("environment") == environment and route.get("component") == component:
        result["deployment_route"] = route
    else:
        result["deployment_route"] = {"status": "not_registered_for_target"}
    result["operations"] = [
        operation for operation in p.get("operations", [])
        if operation.get("environment") == environment
        and operation.get("component") == component
    ]
    result["central_inventory"] = registry.get("infrastructure", {}).get("operation_catalog", {}).get("inventory")
    if environment == "production" and component == "app" and app.get("backend"):
        result["backend_available"] = True
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--environment", required=True, choices=["production", "staging"])
    parser.add_argument("--component", choices=["app", "backend"], default="app")
    args = parser.parse_args(argv)
    try:
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        result = resolve(registry, args.repository, args.environment, args.component)
    except (MappingError, OSError, KeyError, TypeError, json.JSONDecodeError) as e:
        print(f"Lookup blocked: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
