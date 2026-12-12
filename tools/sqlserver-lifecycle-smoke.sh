#!/usr/bin/env bash
# Disposable SQL Server Developer Edition fixture, GitHub-hosted runners only.
# No production credentials, host mounts, network, VPS, or customer data.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || {
  echo 'Requires an ephemeral GitHub-hosted runner.' >&2; exit 1;
}
[[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]]
name="drvo-sqlserver-smoke-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
password="Fixture!Aa9$(openssl rand -hex 24)"
reader_password="Fixture!Bb8$(openssl rand -hex 24)"
created=false
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$created" == true ]]; then
    local -a volumes=()
    mapfile -t volumes < <(docker inspect --format '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' "$name" 2>/dev/null | sed '/^$/d')
    docker rm -fv "$name" >/dev/null || rc=1
    for volume in "${volumes[@]}"; do
      if docker volume inspect "$volume" >/dev/null 2>&1; then
        echo 'FIXTURE_VOLUME_CLEANUP=FAIL'; rc=1
      fi
    done
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo 'FIXTURE_CLEANUP=FAIL'; rc=1
    elif [[ "$rc" == 0 ]]; then
      echo 'FIXTURE_CLEANUP=PASS'
    else
      echo 'FIXTURE_REMOVED_WITH_TEST_FAILURE'
    fi
  fi
  exit "$rc"
}
trap cleanup EXIT
# Pin the exact image from the first run; use a supported LTS runner.
docker run --detach --name "$name" --network none --memory 4g --cpus 2 \
  -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_MEMORY_LIMIT_MB=2048 \
  -e MSSQL_SA_PASSWORD="$password" mcr.microsoft.com/mssql/server@sha256:aa8b3d8c1fcfbc2613c30c9f47df4cdb83cca7d1af3793809be23d9268dc8aff >/dev/null
created=true
client=''
for candidate in /opt/mssql-tools18/bin/sqlcmd /opt/mssql-tools/bin/sqlcmd; do
  if docker exec "$name" test -x "$candidate"; then client="$candidate"; break; fi
done
[[ -n "$client" ]]
sql() {
  local login="$1" secret="$2" database="$3"
  { printf 'SET NOCOUNT ON;\nGO\n'; cat; printf '\nGO\n'; } |
    docker exec -i -e SQLCMDPASSWORD="$secret" "$name" "$client" \
      -S 127.0.0.1 -U "$login" -d "$database" -C -b -l 5 -t 60 -h -1 -W -r 1
}
admin() { sql sa "$password" "$1"; }
reader() { sql drvo_stg_fixture_reader "$reader_password" drvo_stg_fixture; }
# Cap the entire readiness phase; preserve diagnostic evidence on failure.
ready=false
deadline=$((SECONDS + 150))
echo 'FIXTURE_READINESS_START'
while (( SECONDS < deadline )); do
  state="$(docker inspect --format '{{.State.Status}}' "$name")"
  if [[ "$state" != running ]]; then
    echo "FIXTURE_CONTAINER_STATE=$state"
    break
  fi
  if [[ "$(timeout 8s docker exec -i -e SQLCMDPASSWORD="$password" "$name" "$client" -S 127.0.0.1 -U sa -d master -C -b -l 3 -t 3 -h -1 -W -Q 'SET NOCOUNT ON; SELECT 1;' 2>/dev/null || true)" == 1 ]]; then
    ready=true
    break
  fi
  sleep 2
done
if [[ "$ready" != true ]]; then
  docker inspect --format 'FIXTURE_CONTAINER_STATE={{.State.Status}} OOM={{.State.OOMKilled}} EXIT={{.State.ExitCode}}' "$name"
  # Logs contain only disposable fixture data. Report known startup indicators
  # instead of dumping environment variables or complete log text.
  docker logs "$name" 2>&1 | grep -Ei 'ready for client connections|Error: [0-9]+|failed to (start|initialize)|out of memory|permission denied|not supported|fatal error|unable to allocate' | tail -25 || true
  echo 'FIXTURE_READINESS=FAIL'
  exit 1
fi
echo 'FIXTURE_READINESS=PASS'
[[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none ]]
[[ -z "$(docker port "$name")" ]]
echo 'FIXTURE_ISOLATION=PASS'
source "$(dirname -- "${BASH_SOURCE[0]}")/database-create-fixture.sh"
create_fixture_database sqlserver
if create_fixture_database sqlserver; then
  echo 'CREATE_DUPLICATE_REFUSAL=FAIL'; exit 1
else
  [[ "$?" == 73 ]]
fi
echo 'CREATE_DUPLICATE_REFUSAL=PASS'
admin drvo_stg_fixture <<'SQL'
CREATE TABLE dbo.migration_history(version INT PRIMARY KEY);
CREATE TABLE dbo.items(id INT PRIMARY KEY, label NVARCHAR(64) NOT NULL);
INSERT dbo.items VALUES(1,N'fixture-only');
SQL
[[ "$(admin master <<< "SELECT COUNT(*) FROM sys.databases WHERE name=N'drvo_stg_fixture' AND state_desc=N'ONLINE';")" == 1 ]]
echo 'DATABASE_CREATE=PASS'
# A real backup of the fixture, taken before any migration.
admin master <<'SQL'
BACKUP DATABASE drvo_stg_fixture TO DISK='/var/opt/mssql/data/drvo_stg_fixture_pre.bak' WITH COPY_ONLY, CHECKSUM, INIT;
RESTORE VERIFYONLY FROM DISK='/var/opt/mssql/data/drvo_stg_fixture_pre.bak' WITH CHECKSUM;
SQL
echo 'FIXTURE_BACKUP_VERIFY=PASS'
[[ "$(admin drvo_stg_fixture <<< 'SELECT COUNT(*) FROM dbo.migration_history WHERE version=1;')" == 0 ]]
[[ "$(admin drvo_stg_fixture <<< "SELECT COUNT(*) FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.items') AND name=N'quantity';")" == 0 ]]
echo 'MIGRATION_PLAN=PASS'
apply_migration() {
  admin drvo_stg_fixture <<'SQL'
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF NOT EXISTS(SELECT 1 FROM dbo.migration_history WHERE version=1)
BEGIN
  ALTER TABLE dbo.items ADD quantity INT NOT NULL CONSTRAINT DF_fixture_quantity DEFAULT 1;
  INSERT dbo.migration_history VALUES(1);
  SELECT N'applied';
END
ELSE SELECT N'skipped';
COMMIT TRANSACTION;
SQL
}
[[ "$(apply_migration)" == applied ]]
[[ "$(admin drvo_stg_fixture <<< 'SELECT quantity FROM dbo.items WHERE id=1;')" == 1 ]]
[[ "$(apply_migration)" == skipped ]]
[[ "$(admin drvo_stg_fixture <<< 'SELECT COUNT(*) FROM dbo.migration_history WHERE version=1;')" == 1 ]]
echo 'MIGRATION_APPLY_AND_REPEAT=PASS'
admin master <<SQL
CREATE LOGIN drvo_stg_fixture_reader WITH PASSWORD='$reader_password', DEFAULT_DATABASE=drvo_stg_fixture, CHECK_POLICY=ON;
SQL
admin drvo_stg_fixture <<'SQL'
CREATE USER drvo_stg_fixture_reader FOR LOGIN drvo_stg_fixture_reader;
GRANT SELECT ON OBJECT::dbo.items(quantity) TO drvo_stg_fixture_reader;
SQL
[[ "$(reader <<< 'SELECT SUM(quantity) FROM dbo.items;')" == 1 ]]
if reader <<< 'UPDATE dbo.items SET quantity=99 WHERE id=1;' >/dev/null 2>&1; then exit 1; fi
if reader <<< 'SELECT label FROM dbo.items;' >/dev/null 2>&1; then exit 1; fi
if reader <<< 'SELECT version FROM dbo.migration_history;' >/dev/null 2>&1; then exit 1; fi
echo 'SCOPED_READ_AND_WRITE_DENIAL=PASS'
# Restore to a DIFFERENT database; never overwrite even the migrated fixture.
admin master <<'SQL'
RESTORE DATABASE drvo_stg_fixture_recovered FROM DISK='/var/opt/mssql/data/drvo_stg_fixture_pre.bak'
 WITH MOVE 'drvo_stg_fixture_data' TO '/var/opt/mssql/data/drvo_stg_fixture_recovered.mdf',
 MOVE 'drvo_stg_fixture_log' TO '/var/opt/mssql/data/drvo_stg_fixture_recovered_log.ldf',
 CHECKSUM, RECOVERY;
SQL
[[ "$(admin drvo_stg_fixture_recovered <<< 'SELECT label FROM dbo.items WHERE id=1;')" == fixture-only ]]
[[ "$(admin drvo_stg_fixture_recovered <<< 'SELECT COUNT(*) FROM dbo.migration_history;')" == 0 ]]
[[ "$(admin drvo_stg_fixture_recovered <<< "SELECT COUNT(*) FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.items') AND name=N'quantity';")" == 0 ]]
[[ "$(admin drvo_stg_fixture <<< 'SELECT quantity FROM dbo.items WHERE id=1;')" == 1 ]]
if reader <<< 'SELECT label FROM drvo_stg_fixture_recovered.dbo.items;' >/dev/null 2>&1; then exit 1; fi
echo 'FIXTURE_RESTORE_AND_DATABASE_ISOLATION=PASS'
# Reverse only the known fixture change; actual backup restore has been tested independently.
admin drvo_stg_fixture <<'SQL'
SET XACT_ABORT ON;
BEGIN TRANSACTION;
ALTER TABLE dbo.items DROP CONSTRAINT DF_fixture_quantity;
ALTER TABLE dbo.items DROP COLUMN quantity;
DELETE dbo.migration_history WHERE version=1;
COMMIT TRANSACTION;
SQL
[[ "$(admin drvo_stg_fixture <<< 'SELECT label FROM dbo.items WHERE id=1;')" == fixture-only ]]
[[ "$(admin drvo_stg_fixture <<< 'SELECT COUNT(*) FROM dbo.migration_history;')" == 0 ]]
echo 'FIXTURE_MIGRATION_REVERSE=PASS'
echo 'SQLSERVER_LIFECYCLE_ACCEPTANCE=PASS'
