#!/usr/bin/env python3
"""Offline, non-executing database creation plan for an explicitly mapped target."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import re
import sys

from project_lookup import REGISTRY, MappingError, resolve


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def mapped_databases(registry):
    for project in registry["repositories"]:
        app = project.get("production") or {}
        for db in (app.get("database"), app.get("staging_database"),
                   (app.get("staging") or {}).get("database"),
                   (app.get("backend") or {}).get("database")):
            if db and db.get("name"):
                yield project["repository"], db["name"]
    infra = registry.get("infrastructure", {})
    for name in infra.get("sql_server", {}).get("verified_databases", []):
        yield None, name
    for name in infra.get("mysql_metadata_verification", {}).get("databases", {}):
        yield None, name


def create_plan(registry, repository, environment, component, name, engine,
                budget_mib, purpose, expires_on=None, *, today=None):
    if environment not in ("production", "staging"):
        raise MappingError("Explicit production or staging required")
    if component not in ("app", "backend"):
        raise MappingError("Explicit valid component required")
    if engine not in ("sqlserver", "mysql"):
        raise MappingError("Unsupported engine")
    target = resolve(registry, repository, environment, component)
    db = target.get("database")
    if not db or not db["application_connection_verified"] or db["engine"] != engine:
        raise MappingError("Matching verified database route required; no inferred engine or endpoint")
    if target.get("data_access_reference"):
        raise MappingError("Shared data access reference is not an owning database route")
    mapped = list(mapped_databases(registry))
    owners = {owner for owner, existing in mapped if owner and existing.casefold() == db["name"].casefold()}
    if owners != {target["repository"]}:
        raise MappingError("Shared database mapping requires separate ownership review")
    prefix = "drvo_prod_" if environment == "production" else "drvo_stg_"
    if not isinstance(name, str) or not re.fullmatch(prefix + r"[a-z][a-z0-9_]{0,48}", name):
        raise MappingError("Use the environment-specific lowercase DRVO database name")
    if any(existing.casefold() == name.casefold() for _, existing in mapped):
        raise MappingError("Database name already recorded; never reuse or overwrite")
    if type(budget_mib) is not int or not 16 <= budget_mib <= 10240:
        raise MappingError("Proposed storage budget must be 16 to 10240 MiB")
    if environment == "production":
        if purpose != "new-application" or expires_on is not None:
            raise MappingError("Production plan is for a new application database, not temporary tests")
    else:
        if purpose not in ("isolated-test", "migration-rehearsal") or not expires_on:
            raise MappingError("Staging requires a temporary purpose and expiration date")
        current = today or datetime.now(timezone.utc).date()
        try:
            expiry = date.fromisoformat(expires_on)
        except (TypeError, ValueError) as exc:
            raise MappingError("Use YYYY-MM-DD for expiration") from exc
        if expires_on != expiry.isoformat() or not 1 <= (expiry - current).days <= 30:
            raise MappingError("Staging expiration must be within the next 30 days")
    plan = {
        "schema_version": 1,
        "operation": "database-create-plan",
        "repository": target["repository"],
        "environment": environment,
        "component": component,
        "engine": engine,
        "database": name,
        "purpose": purpose,
        "requested_storage_budget_mib": budget_mib,
        "expires_on": expires_on,
        "registry_digest": digest(registry),
        "status": "blocked_pending_live_preflight_and_approval",
        "execution_allowed": False,
        "mutates_production": False,
        "storage_budget_enforced": False,
        "required_checks": [
            "Revalidate registry and exact target ownership against live server",
            "Confirm name is absent, including case-equivalent names",
            "Verify engine, available disk, growth limits and enforceable storage budget",
            "Review least-privilege database owner and separate credentials",
            "Define backup/recovery policy and temporary expiration enforcement",
            "Review exact plan and obtain explicit creation/grant authorization",
            "Use a reviewed engine-specific creation adapter; verify identity and health",
        ],
    }
    return {**plan, "plan_sha256": digest(plan)}


def verify_plan(registry, plan, expected_sha256, *, today=None):
    """Validate a previously reviewed digest against the current registry; never authorize execution."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise MappingError("Exact separately reviewed SHA256 required")
    if not isinstance(plan, dict) or plan.get("plan_sha256") != expected_sha256:
        raise MappingError("Plan digest does not match reviewed digest")
    if plan.get("registry_digest") != digest(registry):
        raise MappingError("Registry changed; generate and review a fresh plan")
    try:
        rebuilt = create_plan(
            registry, plan["repository"], plan["environment"], plan["component"],
            plan["database"], plan["engine"], plan["requested_storage_budget_mib"],
            plan["purpose"], plan["expires_on"], today=today)
    except (KeyError, TypeError, AttributeError) as exc:
        raise MappingError("Invalid creation plan fields") from exc
    # Canonical JSON comparison also rejects extra keys and bool/int substitutions.
    if digest(plan) != digest(rebuilt) or rebuilt["plan_sha256"] != expected_sha256:
        raise MappingError("Plan content differs from the reviewed, reconstructed plan")
    return rebuilt


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MappingError("Duplicate JSON key in plan")
        result[key] = value
    return result


def verify_cli(argv):
    parser = argparse.ArgumentParser(description="Verify an offline plan; no SQL execution")
    parser.add_argument("--verify-plan", required=True)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        with open(args.verify_plan, "rb") as source:
            raw = source.read(16385)
        if len(raw) > 16384:
            raise MappingError("Creation plan exceeds 16 KiB")
        plan = json.loads(raw, object_pairs_hook=_unique_object)
        verified = verify_plan(registry, plan, args.expected_sha256)
    except (MappingError, OSError, KeyError, TypeError, ValueError, UnicodeError, RecursionError) as exc:
        print(f"Creation plan verification blocked: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "verified_offline_plan_only",
        "plan_sha256": verified["plan_sha256"],
        "repository": verified["repository"],
        "environment": verified["environment"],
        "component": verified["component"],
        "engine": verified["engine"],
        "database": verified["database"],
        "requested_storage_budget_mib": verified["requested_storage_budget_mib"],
        "expires_on": verified["expires_on"],
        "execution_allowed": False,
        "mutates_production": False,
        "required_checks": verified["required_checks"],
    }, indent=2))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--verify-plan":
        return verify_cli(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--environment", required=True, choices=["production", "staging"])
    parser.add_argument("--component", required=True, choices=["app", "backend"])
    parser.add_argument("--engine", required=True, choices=["sqlserver", "mysql"])
    parser.add_argument("--name", required=True)
    parser.add_argument("--storage-budget-mib", required=True, type=int)
    parser.add_argument("--purpose", required=True,
                        choices=["new-application", "isolated-test", "migration-rehearsal"])
    parser.add_argument("--expires-on")
    args = parser.parse_args(argv)
    try:
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        plan = create_plan(registry, args.repository, args.environment, args.component,
                           args.name, args.engine, args.storage_budget_mib, args.purpose,
                           args.expires_on)
    except (MappingError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Creation plan blocked: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
