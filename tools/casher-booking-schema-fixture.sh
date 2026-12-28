#!/usr/bin/env bash
# Genuine catalog fixture on ephemeral hosted runner only. No production credentials/network.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]]
name="drvo-booking-schema-fixture-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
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
    for volume in "${volumes[@]}"; do if docker volume inspect "$volume" >/dev/null 2>&1; then rc=1; fi; done
    if docker container inspect "$name" >/dev/null 2>&1; then rc=1; fi
  fi
  echo "FIXTURE_EXIT=$rc"
  exit "$rc"
}
trap cleanup EXIT
docker run --detach --name "$name" --network none --cap-add SYS_PTRACE --memory 4g --cpus 2 \
 -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_MEMORY_LIMIT_MB=2048 \
 -e MSSQL_SA_PASSWORD="$password" mcr.microsoft.com/mssql/server@sha256:8b39805405ae65bd6342cc9e848ee8fe33f7af819b85899654610c368ebfb901 >/dev/null
created=true
[[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none && -z "$(docker port "$name")" ]]
# No host bind mounts.
[[ "$(docker inspect --format '{{range .Mounts}}{{if eq .Type "bind"}}x{{end}}{{end}}' "$name")" == '' ]]
client=''
for candidate in /opt/mssql-tools18/bin/sqlcmd /opt/mssql-tools/bin/sqlcmd; do
 if docker exec "$name" test -x "$candidate"; then client="$candidate"; break; fi
done
[[ -n "$client" ]]
sql() {
 local login="$1" secret="$2" database="$3"
 shift 3
 { printf 'SET NOCOUNT ON;\n'; cat; printf '\nGO\n'; } |
   docker exec -i -e SQLCMDPASSWORD="$secret" "$name" "$client" \
     -S 127.0.0.1 -U "$login" -d "$database" -C -b -l 5 -t 20 -r 1 "$@"
}
admin() { sql sa "$password" "$1" -h -1 -W; }
reader() { sql drvo_casher_metadata_reader "$reader_password" last132 -y 0 -w 65535; }
deadline=$((SECONDS+150))
ready=false
while (( SECONDS<deadline )); do
 if [[ "$(timeout 8s docker exec -i -e SQLCMDPASSWORD="$password" "$name" "$client" -S 127.0.0.1 -U sa -d master -C -b -l 3 -t 3 -h -1 -W -Q 'SET NOCOUNT ON; SELECT 1;' 2>/dev/null || true)" == 1 ]]; then ready=true; break; fi
 sleep 2
done
[[ "$ready" == true ]]
admin master <<'SQL'
CREATE DATABASE last132;
CREATE DATABASE wrong_fixture;
SQL
admin last132 <<'SQL'
CREATE TABLE dbo.DrvoSchemaMigration(MigrationId int PRIMARY KEY, MigrationKey nvarchar(64), Checksum char(64));
CREATE TABLE dbo.[Bookings] ([BookingID] int NULL,[BookingCode] int NULL,[ClientID] int NULL,[BranchID] int NULL,[AssignedEmpID] int NULL,[Status] int NULL,[Source] int NULL,[Notes] int NULL,[BookingDate] int NULL,[StartTime] int NULL,[EndTime] int NULL,[PublicWorkDate] int NULL,[PublicDayOffset] int NULL,[AbsoluteStartUtc] int NULL,[AbsoluteEndUtc] int NULL,[CancelledAt] int NULL,[ConvertedInvID] int NULL,[ConvertedInvType] int NULL,[PublicCancelledAtUtc] int NULL,[PublicCancellationReasonCode] int NULL,[PublicCancellationReasonText] int NULL,[PublicCancellationSource] int NULL,[PublicCancellationRequestID] int NULL,[UpdatedAt] int NULL,[CancelReason] int NULL);
CREATE TABLE dbo.[TblClient] ([ClientID] int NULL,[TenantId] int NULL,[Mobile] int NULL);
CREATE TABLE dbo.[Location] ([LegacyBranchId] int NULL,[TenantId] int NULL,[Status] int NULL);
CREATE TABLE dbo.[BookingServices] ([BookingID] int NULL,[Price] int NULL,[Qty] int NULL);
CREATE TABLE dbo.[TblClientInventory] ([UsedBookingID] int NULL);
CREATE TABLE dbo.[BookingOfferRedemption] ([BookingID] int NULL);
CREATE TABLE dbo.[TblBookingCashierHandoff] ([BookingID] int NULL);
CREATE TABLE dbo.[TblBookingAddonTransferRequest] ([BookingID] int NULL);
CREATE TABLE dbo.[TblBookingSlotClaim] ([BookingID] int NULL,[ClaimID] int NULL,[EmpID] int NULL,[BranchID] int NULL,[AbsoluteSlotStartUtc] int NULL,[ClaimType] int NULL,[HoldToken] int NULL,[ExpiresAtUtc] int NULL);
CREATE TABLE dbo.[TblPublicBookingCancelRequest] ([CancelRequestID] bigint IDENTITY(1,1) NOT NULL,[IdempotencyKey] nvarchar(128) NOT NULL,[RequestFingerprint] char(64) NOT NULL,[BookingCode] nvarchar(32) NOT NULL,[Status] nvarchar(24) NOT NULL,[ResponseJson] nvarchar(max) NULL,[LastErrorCode] nvarchar(64) NULL,[NotificationSent] bit NOT NULL,[CreatedAt] datetime2(0) NOT NULL,[CompletedAt] datetime2(0) NULL);
CREATE TABLE dbo.[TblinvServHead] ([BranchID] int NULL,[ClientID] int NULL,[invDate] int NULL,[invType] int NULL);
CREATE UNIQUE INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest(IdempotencyKey);
SQL
# Match the existing narrowly scoped reader provisioning in a fresh fixture only.
provision="$(PYTHONPATH=tools FIXTURE_READER_PASSWORD="$reader_password" python3 -B -c 'import os; from casher_metadata_provision_operator import provisioning_sql; print(provisioning_sql(os.environ["FIXTURE_READER_PASSWORD"]))')"
[[ "$(admin master <<< "$provision")" == CASHER_METADATA_PROVISIONED ]]
unset provision
query=docs/casher-booking-schema-review/fixed-cancellation-metadata.sql
# Use actual operator response validator against the SQL catalog response.
check() {
 local expect="$1" label="${2:-}" state="${3:-}"
 reader < "$query" | PYTHONPATH=tools python3 -B -c '
import sys
from casher_metadata_provision_operator import parse_booking_schema_result
raw="".join(sys.stdin.read().splitlines()).strip()
start=min((i for i in (raw.find("{"),raw.find("[")) if i>=0),default=-1)
assert start>=0
r=parse_booking_schema_result(raw[start:])
assert r["ready"] == (sys.argv[1]=="true")
if sys.argv[2]:
 assert any(x["TableName"]+"."+x["ColumnName"]==sys.argv[2] and x["State"]==sys.argv[3] for x in r["issues"])
elif sys.argv[1]=="true": assert r["uniqueKeyReady"] and r["issues"]==[]
else: assert not r["uniqueKeyReady"] and r["issues"]==[]
print("CATALOG_EXPECTATION_PASS")
' "$expect" "$label" "$state"
}
check true
admin last132 <<< 'ALTER TABLE dbo.TblinvServHead DROP COLUMN invType;'
check false TblinvServHead.invType MISSING
admin last132 <<< 'ALTER TABLE dbo.TblinvServHead ADD invType int NULL;'
admin last132 <<< 'ALTER TABLE dbo.Bookings DROP COLUMN EndTime;'
check false Bookings.EndTime MISSING
admin last132 <<< 'ALTER TABLE dbo.Bookings ADD EndTime int NULL;'
admin last132 <<< 'ALTER TABLE dbo.Bookings DROP COLUMN PublicWorkDate;'
check false Bookings.PublicWorkDate MISSING
admin last132 <<< 'ALTER TABLE dbo.Bookings ADD PublicWorkDate int NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingCancelRequest ALTER COLUMN LastErrorCode nvarchar(63) NULL;'
check false TblPublicBookingCancelRequest.LastErrorCode INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingCancelRequest ALTER COLUMN LastErrorCode nvarchar(64) NOT NULL;'
check false TblPublicBookingCancelRequest.LastErrorCode INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingCancelRequest ALTER COLUMN LastErrorCode nvarchar(64) NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingCancelRequest ALTER COLUMN NotificationSent tinyint NOT NULL;'
check false TblPublicBookingCancelRequest.NotificationSent INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingCancelRequest ALTER COLUMN NotificationSent bit NOT NULL;'
admin last132 <<< 'ALTER INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest DISABLE;'
check false
admin last132 <<< 'DROP INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest; CREATE UNIQUE INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest(IdempotencyKey,Status);'
check false
admin last132 <<< "SET QUOTED_IDENTIFIER ON; SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET CONCAT_NULL_YIELDS_NULL ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; DROP INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest; CREATE UNIQUE INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest(IdempotencyKey) WHERE Status=N'COMPLETED';"
check false
admin last132 <<< 'DROP INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest; CREATE UNIQUE INDEX UX_FixtureCancelKey ON dbo.TblPublicBookingCancelRequest(IdempotencyKey);'
check true
# Effective permissions must deny business data and refuse unexpected privilege, wrong principal/database.
if reader <<< 'SELECT BookingID FROM dbo.Bookings;' >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'GRANT SELECT ON OBJECT::dbo.Bookings(BookingID) TO drvo_casher_metadata_reader;'
if reader < "$query" >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'REVOKE SELECT ON OBJECT::dbo.Bookings(BookingID) FROM drvo_casher_metadata_reader;'
if admin last132 < "$query" >/dev/null 2>&1; then exit 1; fi
if sql drvo_casher_metadata_reader "$reader_password" wrong_fixture -y 0 -w 65535 < "$query" >/dev/null 2>&1; then exit 1; fi
check true
echo 'ACTUAL_DISPOSABLE_BOOKING_CATALOG=PASS'
