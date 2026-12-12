#!/usr/bin/env bash
# Shared creation core for the two disposable lifecycle tests only.
# Sourced after the harness has verified its task-owned, network-isolated container.
# Uses the harness's admin function; never accepts SQL, credentials or a database name.
# Do not install or invoke this on a VPS. No production executor is provided.

create_fixture_database() {
  local engine="$1" count verified
  [[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || return 1
  [[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]] || return 1
  [[ "${created:-false}" == true && "${name:-}" == "drvo-$engine-smoke-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" ]] || return 1
  [[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none ]] || return 1
  local ports
  ports="$(docker port "$name")" || return 1
  [[ -z "$ports" ]] || return 1
  case "$engine" in
    sqlserver)
      count="$(admin master <<< "SELECT COUNT(*) FROM sys.databases WHERE LOWER(name)=N'drvo_fixture';")" || return 1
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
      # Bound initial size and growth, total data/log maximum 64 MiB.
      admin master <<'SQL' || return 1
CREATE DATABASE drvo_fixture
 ON PRIMARY (NAME=drvo_fixture_data, FILENAME='/var/opt/mssql/data/drvo_fixture.mdf',
 SIZE=16MB, MAXSIZE=48MB, FILEGROWTH=8MB)
 LOG ON (NAME=drvo_fixture_log, FILENAME='/var/opt/mssql/data/drvo_fixture_log.ldf',
 SIZE=8MB, MAXSIZE=16MB, FILEGROWTH=4MB);
SQL
      verified="$(admin master <<'SQL'
SELECT CASE WHEN COUNT(*)=2
 AND SUM(CASE WHEN type=0 AND max_size=6144 AND growth=1024 AND is_percent_growth=0 THEN 1 ELSE 0 END)=1
 AND SUM(CASE WHEN type=1 AND max_size=2048 AND growth=512 AND is_percent_growth=0 THEN 1 ELSE 0 END)=1
 THEN 1 ELSE 0 END
FROM sys.master_files WHERE database_id=DB_ID(N'drvo_fixture');
SQL
      )" || return 1
      [[ "$verified" == 1 ]] || return 1
      verified="$(admin drvo_fixture <<< "SELECT CASE WHEN DB_NAME()=N'drvo_fixture' THEN 1 ELSE 0 END;")" || return 1
      [[ "$verified" == 1 ]] || return 1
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
