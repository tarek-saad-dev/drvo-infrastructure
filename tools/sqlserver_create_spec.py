#!/usr/bin/env python3
"""Compile SQL Server creation specifications, without connecting or executing."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import PurePosixPath
import re

from database_create_plan import create_plan, verify_plan
from project_lookup import MappingError


def safe_directory(value):
    if not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]{1,180}", value):
        raise MappingError("Unsupported SQL Server directory")
    if any(part in ("", ".", "..") for part in value[1:].split("/")):
        raise MappingError("Require canonical absolute directory")
    if str(PurePosixPath(value)) != value:
        raise MappingError("Require canonical absolute directory")
    return value


def compile_spec(registry, plan, reviewed_digest, data_directory, log_directory, *, today=None):
    verified = verify_plan(registry, plan, reviewed_digest, today=today)
    if verified["engine"] != "sqlserver":
        raise MappingError("SQL Server plan required")
    budget = verified["requested_storage_budget_mib"]
    if budget < 32:
        raise MappingError("SQL Server profile requires at least 32 MiB combined budget")
    name = verified["database"]
    # The reviewed planner already restricts identifiers; repeat the boundary here.
    if not re.fullmatch(r"drvo_(?:prod|stg)_[a-z][a-z0-9_]{0,48}", name):
        raise MappingError("Invalid SQL Server identifier")
    data_max = budget * 3 // 4
    log_max = budget - data_max
    data = safe_directory(data_directory) + "/" + name + ".mdf"
    log = safe_directory(log_directory) + "/" + name + "_log.ldf"
    collision = (
        "SELECT CASE WHEN EXISTS(SELECT 1 FROM sys.databases "
        f"WHERE LOWER(name)=N'{name}') OR EXISTS(SELECT 1 FROM sys.master_files "
        f"WHERE LOWER(physical_name) IN (N'{data.lower()}',N'{log.lower()}')) "
        "THEN 1 ELSE 0 END;"
    )
    create = (
        f"CREATE DATABASE [{name}]\n"
        f" ON PRIMARY (NAME=[{name}_data], FILENAME=N'{data}',"
        f" SIZE=16MB, MAXSIZE={data_max}MB, FILEGROWTH=8MB)\n"
        f" LOG ON (NAME=[{name}_log], FILENAME=N'{log}',"
        f" SIZE=8MB, MAXSIZE={log_max}MB, FILEGROWTH=4MB);"
    )
    check = (
        "SELECT CASE WHEN COUNT(*)=2 "
        f"AND SUM(CASE WHEN type=0 AND name=N'{name}_data' AND physical_name=N'{data}' "
        f"AND size BETWEEN 2048 AND {data_max * 128} AND max_size={data_max * 128} "
        "AND growth=1024 AND is_percent_growth=0 THEN 1 ELSE 0 END)=1 "
        f"AND SUM(CASE WHEN type=1 AND name=N'{name}_log' AND physical_name=N'{log}' "
        f"AND size BETWEEN 1024 AND {log_max * 128} AND max_size={log_max * 128} "
        "AND growth=512 AND is_percent_growth=0 THEN 1 ELSE 0 END)=1 "
        f"AND EXISTS(SELECT 1 FROM sys.databases WHERE name=N'{name}' AND state=0) "
        f"THEN 1 ELSE 0 END FROM sys.master_files WHERE database_id=DB_ID(N'{name}');"
    )
    return {
        "plan_sha256": reviewed_digest,
        "database": name,
        "budget_mib": budget,
        "data_max_mib": data_max,
        "log_max_mib": log_max,
        "collision_sql": collision,
        "create_sql": create,
        "verify_sql": check,
        "identity_sql": f"SELECT CASE WHEN DB_NAME()=N'{name}' THEN 1 ELSE 0 END;",
        "execution_allowed": False,
    }


def fixture_registry():
    # Deliberately synthetic mapping, not a real application's database target.
    return {"schema_version": 2, "repositories": [{
        "repository": "fixture/sqlserver", "production_mapping": "partial",
        "production": {"environment": "staging", "staging_database": {
            "name": "fixture_existing", "engine": "sqlserver",
            "connection_verified": True,
        }},
    }]}


def fixture_spec():
    registry = fixture_registry()
    today = datetime.now(timezone.utc).date()
    plan = create_plan(registry, "fixture/sqlserver", "staging", "app",
                       "drvo_stg_fixture", "sqlserver", 64, "isolated-test",
                       (today + timedelta(days=1)).isoformat(), today=today)
    return compile_spec(registry, plan, plan["plan_sha256"],
                        "/var/opt/mssql/data", "/var/opt/mssql/data", today=today)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(fixture_spec()))


if __name__ == "__main__":
    main()
