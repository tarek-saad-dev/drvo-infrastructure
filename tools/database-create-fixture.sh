#!/usr/bin/env bash
# Shared creation core for the two disposable lifecycle tests only.
# Sourced after the harness has verified its task-owned, network-isolated container.
# Uses the harness's admin function; never accepts SQL, credentials or a database name.
# Do not install or invoke this on a VPS. No production executor is provided.

fixture_spec_field() {
  printf '%s' "$2" | python3 -B -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

create_fixture_database() {
  local engine="$1" count verified spec tools_dir collision_sql create_sql verify_sql identity_sql file
  [[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || return 1
  [[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]] || return 1
  [[ "${created:-false}" == true && "${name:-}" == "drvo-$engine-smoke-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" ]] || return 1
  [[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none ]] || return 1
  local ports
  ports="$(docker port "$name")" || return 1
  [[ -z "$ports" ]] || return 1
  case "$engine" in
    sqlserver)
      tools_dir="$(dirname -- "${BASH_SOURCE[0]}")"
      spec="$(python3 -B "$tools_dir/sqlserver_create_spec.py" --fixture)" || return 1
      [[ "$(fixture_spec_field database "$spec")" == drvo_stg_fixture ]] || return 1
      [[ "$(fixture_spec_field budget_mib "$spec")" == 64 ]] || return 1
      collision_sql="$(fixture_spec_field collision_sql "$spec")" || return 1
      count="$(admin master <<< "$collision_sql")" || return 1
      ;;
    mysql)
      count="$(admin -e "SELECT COUNT(*) FROM information_schema.schemata WHERE LOWER(schema_name)='drvo_fixture'")" || return 1
      ;;
    *) return 1 ;;
  esac
  if [[ "$count" =~ ^[1-9][0-9]*$ ]]; then
    echo 'CREATE_REFUSED_EXISTING_DATABASE'
    return 73
  fi
  [[ "$count" == 0 ]] || return 1
  echo 'CREATE_NAME_ABSENT=PASS'
  case "$engine" in
    sqlserver)
      # Check unregistered files as well as catalog entries; never overwrite.
      for file in drvo_stg_fixture.mdf drvo_stg_fixture_log.ldf; do
        docker exec "$name" sh -c 'test ! -e "$1" && test ! -L "$1"' sh "/var/opt/mssql/data/$file" || return 1
      done
      create_sql="$(fixture_spec_field create_sql "$spec")" || return 1
      verify_sql="$(fixture_spec_field verify_sql "$spec")" || return 1
      identity_sql="$(fixture_spec_field identity_sql "$spec")" || return 1
      admin master <<< "$create_sql" || return 1
      verified="$(admin master <<< "$verify_sql")" || return 1
      [[ "$verified" == 1 ]] || return 1
      verified="$(admin drvo_stg_fixture <<< "$identity_sql")" || return 1
      [[ "$verified" == 1 ]] || return 1
      echo 'CREATE_REVIEWED_PLAN_SPEC=PASS'
      echo 'CREATE_FILE_GROWTH_CAP_64_MIB=PASS'
      ;;
    mysql)
      admin <<'SQL' || return 1
CREATE DATABASE drvo_fixture CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
SQL
      verified="$(admin -e "SELECT COUNT(*) FROM information_schema.schemata WHERE BINARY schema_name='drvo_fixture' AND default_character_set_name='utf8mb4' AND default_collation_name='utf8mb4_0900_ai_ci'")" || return 1
      [[ "$verified" == 1 ]] || return 1
      verified="$(admin drvo_fixture -e 'SELECT DATABASE()')" || return 1
      [[ "$verified" == drvo_fixture ]] || return 1
      # MySQL schema-level quota is not enforced by CREATE DATABASE.
      echo 'CREATE_SCHEMA_STORAGE_QUOTA=NOT_ENFORCED'
      ;;
  esac
  echo 'CREATE_IDENTITY_VERIFIED=PASS'
}
