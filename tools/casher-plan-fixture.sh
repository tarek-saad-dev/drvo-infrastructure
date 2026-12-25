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
reader_password="Casher!Aa9$(openssl rand -hex 24)"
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
docker run --detach --name "$name" --network none --cap-add SYS_PTRACE --memory 4g --cpus 2 \
  -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_MEMORY_LIMIT_MB=2048 \
  -e MSSQL_SA_PASSWORD="$password" mcr.microsoft.com/mssql/server@sha256:8b39805405ae65bd6342cc9e848ee8fe33f7af819b85899654610c368ebfb901 >/dev/null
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
# This is a fresh network-none fixture, not production despite the target name.
admin master <<SQL
CREATE DATABASE last132;
CREATE DATABASE unrelated_fixture;
SQL
admin last132 <<'SQL'
CREATE TABLE dbo.items(id int PRIMARY KEY, label nvarchar(20));
INSERT dbo.items VALUES(1,N'fixture');
CREATE TABLE dbo.DrvoSchemaMigration(MigrationId int PRIMARY KEY, MigrationKey nvarchar(64), Checksum char(64), ApprovalRef nvarchar(256), AppCommitSha char(40));
INSERT dbo.DrvoSchemaMigration VALUES(1,N'fixture-old',REPLICATE('a',64),N'private fixture approval',REPLICATE('b',40));
CREATE TABLE dbo.TblEmpLedgerEntry (ID int PRIMARY KEY, EmpID int, BranchID int, EntryDate date, EntryDirection nvarchar(20), EntryReason nvarchar(20) NOT NULL, Amount decimal(12,2), PayrollMonth nvarchar(7), RefType nvarchar(20), RefID int, CashMoveID int, AttendanceID int, Notes nvarchar(100), IsVoided bit NOT NULL, CreatedByUserID int, CreatedAt datetime2, CONSTRAINT CK_TblEmpLedgerEntry_EntryReason CHECK(EntryReason IN(N'advance',N'payout')));
SET QUOTED_IDENTIFIER ON;SET ANSI_NULLS ON;SET ANSI_PADDING ON;SET ANSI_WARNINGS ON;SET CONCAT_NULL_YIELDS_NULL ON;SET ARITHABORT ON;SET NUMERIC_ROUNDABORT OFF;
CREATE UNIQUE INDEX UX_TblEmpLedgerEntry_ActiveRefReason ON dbo.TblEmpLedgerEntry(RefType,RefID,EntryReason) WHERE IsVoided=0 AND RefType IS NOT NULL AND RefID IS NOT NULL;
SQL
provision_sql="$(PYTHONPATH="$(dirname -- "${BASH_SOURCE[0]}")" CASher_fixture_reader_password="$reader_password" python3 -B -c 'import os; from casher_metadata_provision_operator import provisioning_sql; print(provisioning_sql(os.environ["CASher_fixture_reader_password"]))')"
[[ "$(admin master <<< "$provision_sql")" == CASHER_METADATA_PROVISIONED ]]
if admin master <<< "$provision_sql" >/dev/null 2>&1; then echo 'PROVISION_REPLAY_NOT_REFUSED';exit 1;fi
echo 'METADATA_PROVISION_REPLAY_REFUSED=PASS'
reader() { sql drvo_casher_metadata_reader "$reader_password" last132; }
guard="$(dirname -- "${BASH_SOURCE[0]}")/casher_plan_metadata_guard.sql"
reader <<< "SELECT permission_name FROM sys.fn_my_permissions(NULL,'DATABASE') ORDER BY permission_name; SELECT permission_name FROM sys.fn_my_permissions(NULL,'SERVER') ORDER BY permission_name;"
[[ "$(reader < "$guard")" == CASHER_METADATA_READER_VERIFIED ]]
[[ "$(reader <<< "SELECT COUNT(MigrationId) FROM dbo.DrvoSchemaMigration WHERE MigrationId=1 AND MigrationKey=N'fixture-old';")" == 1 ]] 
for query in "SELECT ApprovalRef FROM dbo.DrvoSchemaMigration;" "SELECT AppCommitSha FROM dbo.DrvoSchemaMigration;" "SELECT * FROM dbo.DrvoSchemaMigration;" "UPDATE dbo.DrvoSchemaMigration SET Checksum=N'bad';" "SELECT * FROM dbo.items;" "UPDATE dbo.items SET label=N'wrong';" "INSERT dbo.items VALUES(2,N'bad');" "DELETE dbo.items;" "ALTER TABLE dbo.items ADD bad int;" "CREATE TABLE dbo.bad(id int);" "BACKUP DATABASE last132 TO DISK='/var/opt/mssql/data/bad.bak';" "USE unrelated_fixture;"; do
 if reader <<< "$query" >/dev/null 2>&1; then echo 'DENIAL_FAILED';exit 1;fi
done
echo 'METADATA_EFFECTIVE_GRANT_AND_DENIAL=PASS'
# Attribute-level grant must also fail closed; revoke in fixture only.
admin last132 <<< 'GRANT SELECT ON OBJECT::dbo.items(label) TO drvo_casher_metadata_reader;'
if reader < "$guard" >/dev/null 2>&1; then echo 'COLUMN_GRANT_NOT_REFUSED';exit 1;fi
admin last132 <<< 'REVOKE SELECT ON OBJECT::dbo.items(label) FROM drvo_casher_metadata_reader;'
[[ "$(reader < "$guard")" == CASHER_METADATA_READER_VERIFIED ]]
admin last132 <<< 'GRANT SELECT ON OBJECT::dbo.items(label) TO public;'
if reader < "$guard" >/dev/null 2>&1; then echo 'PUBLIC_COLUMN_GRANT_NOT_REFUSED';exit 1;fi
admin last132 <<< 'REVOKE SELECT ON OBJECT::dbo.items(label) FROM public;'
[[ "$(reader < "$guard")" == CASHER_METADATA_READER_VERIFIED ]]
echo 'EXTRA_GRANT_REFUSAL=PASS'
source "$(dirname -- "${BASH_SOURCE[0]}")/casher-plan-parity-fixture.sh"
verify_casher_plan_parity
# Exercise the exact production metadata queries against disposable SQL17.
docker exec -u 0 "$name" mkdir -p /var/opt/mssql/backup
docker exec -u 0 "$name" chmod 755 /var/opt/mssql/backup
CASher_fixture_sa_password="$password" PYTHONPATH="$(dirname -- "${BASH_SOURCE[0]}")" python3 -B - "$name" <<'PY'
import os,sys
from casher_recovery_operator import source_metadata,sql_container,NATIVE_PATH_SQL,FIXED_BACKUP_FALLBACK
name=sys.argv[1]; password=os.environ['CASher_fixture_sa_password']
q=lambda statement:sql_container(name,password,'master',statement)
major,folder,size=source_metadata(q)
assert major==17 and size>0 and folder.is_absolute()
major,folder,size=source_metadata(lambda statement:'CASHER_PATH_UNAVAILABLE' if statement==NATIVE_PATH_SQL else q(statement))
assert major==17 and str(folder)==FIXED_BACKUP_FALLBACK and size>0
major,folder,size=source_metadata(q,True,lambda statement:sql_container(name,password,'last132',statement))
assert major==17 and size>0
print('ACTUAL_SQL17_ALLOCATION_AND_USED_PAGE_DIAGNOSTIC=PASS')
print('ACTUAL_SQL17_TYPED_RECOVERY_METADATA_AND_FALLBACK_PROOF=PASS')
PY
# Disposable SQL instance: verify its real service PID/UID/GID and private child visibility.
docker exec -u 0 "$name" sh -eu -c '
 inodes=$(cat /proc/net/tcp /proc/net/tcp6 | while read -r sl local remote state tx tr retr uid timeout inode rest; do case "$local:$state" in *:0599:0A) echo "$inode";; esac; done)
 echo "FIXTURE_SQL_LISTENER_COUNT=$(printf '%s' "$inodes" | wc -w)"
 test -n "$inodes"
 match=""
 for proc in /proc/[0-9]*; do
  test -r "$proc/comm" || continue
  test "$(cat "$proc/comm")" = sqlservr || continue
  for fd in "$proc"/fd/*; do
   link=$(readlink "$fd" || true)
   for inode in $inodes; do
    if [ "$link" = "socket:[$inode]" ]; then match="$proc"; fi
   done
  done
 done
 echo "FIXTURE_SQL_LISTENER_OWNER_FOUND=$([ -n "$match" ] && echo YES || echo NO)"
 test -n "$match"
 test "$(basename "$(readlink "$match/exe")")" = sqlservr
 set -- $(grep "^Uid:" "$match/status"); uid="$3"; set -- $(grep "^Gid:" "$match/status"); gid="$3"
 test "$uid" != 0
 parent=/var/opt/mssql/backup; child="$parent/drvo-casher-private"; before=$(stat -c %a "$parent")
 test "$(stat -c %d:%i "$parent")" = "$(stat -c %d:%i "$match/root$parent")"
 test ! -e "$child"; mkdir -m 700 "$child"; chown "$uid:$gid" "$child"
 test "$(stat -c %a:%u:%g "$child")" = "700:$uid:$gid"
 test "$(stat -c %a "$parent")" = "$before"
' 
[[ "$(admin master <<< "SELECT CONVERT(int,file_is_a_directory) FROM sys.dm_os_file_exists(N'/var/opt/mssql/backup/drvo-casher-private');")" == 1 ]]
echo 'ACTUAL_SQL17_PRIVATE_DIRECTORY_AND_SERVICE_UID=PASS'
# DBA recovery identity is deliberately separate from reader.
admin master <<'SQL'
BACKUP DATABASE last132 TO DISK='/var/opt/mssql/data/casher_plan_fixture.bak' WITH COPY_ONLY,CHECKSUM,INIT;
RESTORE VERIFYONLY FROM DISK='/var/opt/mssql/data/casher_plan_fixture.bak' WITH CHECKSUM;
RESTORE DATABASE casher_plan_fixture_recovered FROM DISK='/var/opt/mssql/data/casher_plan_fixture.bak'
 WITH MOVE 'last132' TO '/var/opt/mssql/data/casher_plan_fixture_recovered.mdf',
 MOVE 'last132_log' TO '/var/opt/mssql/data/casher_plan_fixture_recovered_log.ldf', CHECKSUM,RECOVERY;
DBCC CHECKDB(N'casher_plan_fixture_recovered') WITH NO_INFOMSGS,ALL_ERRORMSGS;
SQL
[[ "$(admin casher_plan_fixture_recovered <<< "SELECT COUNT(*) FROM dbo.items WHERE id=1 AND label=N'fixture';")" == 1 ]]
[[ "$(admin master <<< "SELECT COUNT(*) FROM msdb.dbo.backupset WHERE database_name=N'last132' AND is_copy_only=1 AND has_backup_checksums=1 AND is_damaged=0;")" == 1 ]]
echo 'RECOVERY_CHECKSUM_ISOLATED_RESTORE_INTEGRITY=PASS'
# Read-only review of the already-created synthetic fixture backup only.
CASher_fixture_sa_password="$password" PYTHONPATH="$(dirname -- "${BASH_SOURCE[0]}")" python3 -B - "$name" <<'PY'
import os,sys
from casher_existing_recovery_review import execute
from casher_recovery_operator import sql_container
proof=execute(lambda statement:sql_container(sys.argv[1],os.environ['CASher_fixture_sa_password'],'master',statement))
assert proof['eligibleFullCount']>=1 and proof['backupCreated'] is False and proof['restoreVerified'] is False
print('ACTUAL_SQL17_EXISTING_BACKUP_METADATA_REVIEW=PASS')
PY
[[ "$(admin master <<< "SELECT COUNT(*) FROM msdb.dbo.restorehistory r JOIN msdb.dbo.backupset b ON b.backup_set_id=r.backup_set_id WHERE r.destination_database_name=N'casher_plan_fixture_recovered' AND b.database_name=N'last132' AND b.is_copy_only=1 AND b.has_backup_checksums=1 AND b.is_damaged=0;")" == 1 ]]
digest="$(docker exec "$name" sha256sum /var/opt/mssql/data/casher_plan_fixture.bak | cut -d' ' -f1)"
[[ "$digest" =~ ^[0-9a-f]{64}$ ]]
printf '{"scope":"fixture-only","sourceDatabase":"last132","restoreDatabase":"casher_plan_fixture_recovered","backupSha256":"%s","copyOnly":true,"checksumVerified":true,"restoreVerified":true,"integrityVerified":true}\n' "$digest"


# Exercise the actual portable restore adapter against a second isolated instance.
backup="/var/opt/mssql/backup/drvo-casher-private/casher-accounting-$(openssl rand -hex 16).bak"
sql_text="$(PYTHONPATH="$(dirname -- "${BASH_SOURCE[0]}")" python3 -B -c 'from pathlib import Path; from casher_recovery_operator import fixed_backup_sql; import sys; print(fixed_backup_sql(Path(sys.argv[1])))' "$backup")"
admin master <<< "$sql_text"
history_sql="$(PYTHONPATH="$(dirname -- "${BASH_SOURCE[0]}")" python3 -B -c 'from pathlib import Path;from casher_recovery_operator import retained_history_sql;import sys;print(retained_history_sql(Path(sys.argv[1]),300))' "$backup")"
[[ "$(admin master <<< "$history_sql")" == 1 ]]
echo 'ACTUAL_SQL17_EXACT_RETAINED_BACKUP_HISTORY=PASS'
major="$(admin master <<< "SELECT CONVERT(int,SERVERPROPERTY('ProductMajorVersion'));")"
source_version="$(admin master <<< "SELECT CONVERT(varchar(40),SERVERPROPERTY('ProductVersion'));")"
[[ "$source_version" =~ ^17\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
tmp="$(mktemp -d)"
# Keep source fixture cleanup trap; remove local backup using explicit cleanup even on failure.
docker cp "$name:$backup" "$tmp/fixture.bak"
docker stop "$name" >/dev/null
rc=0
python3 -B "$(dirname -- "${BASH_SOURCE[0]}")/casher_recovery_fixture.py" "$tmp/fixture.bak" "$major" "$source_version" || rc=$?
if [[ "$rc" == 0 ]]; then
  python3 -B "$(dirname -- "${BASH_SOURCE[0]}")/casher_external_restore_fixture.py" fixture "$tmp/fixture.bak" || rc=$?
fi
rm -rf -- "$tmp"
[[ "$rc" == 0 ]]
echo 'PORTABLE_RECOVERY_SECOND_ISOLATED_INSTANCE=PASS'
