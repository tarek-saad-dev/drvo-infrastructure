#!/usr/bin/env bash
# Genuine catalog fixture on ephemeral hosted runner only. No production credentials/network.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]]
name="drvo-reschedule-v2-schema-fixture-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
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
CREATE TABLE dbo.[Bookings] ([BookingID] int NULL,[BookingCode] int NULL,[BranchID] int NULL,[ClientID] int NULL,[AssignedEmpID] int NULL,[Status] int NULL,[BookingDate] int NULL,[StartTime] int NULL,[EndTime] int NULL,[PublicWorkDate] int NULL,[PublicDayOffset] int NULL,[AbsoluteStartUtc] int NULL,[AbsoluteEndUtc] int NULL,[Notes] int NULL,[Source] int NULL,[UpdatedAt] int NULL,[QueueTicketID] int NULL,[ConvertedInvID] int NULL,[ConvertedInvType] int NULL,[PublicCancelledAtUtc] int NULL);
CREATE TABLE dbo.[BookingServices] ([BookingServiceID] int NULL,[BookingID] int NULL,[ProID] int NULL,[EmpID] int NULL,[Qty] int NULL,[Price] int NULL,[DurationMinutes] int NULL);
CREATE TABLE dbo.[Location] ([LegacyBranchId] int NULL,[TenantId] int NULL,[Status] int NULL);
CREATE TABLE dbo.[TblClient] ([ClientID] int NULL,[TenantId] int NULL,[Mobile] int NULL);
CREATE TABLE dbo.[TblBranch] ([BranchID] int NULL,[BranchCode] int NULL,[IsActive] int NULL,[PublicBookingEnabled] int NULL,[LifecycleStatus] int NULL);
CREATE TABLE dbo.[TblEmp] ([EmpID] int NULL,[TenantId] int NULL,[EmpName] int NULL,[Job] int NULL,[isActive] int NULL,[EmploymentType] int NULL,[IsAttendanceExempt] int NULL,[DefaultCheckInTime] int NULL,[DefaultCheckOutTime] int NULL);
CREATE TABLE dbo.[TblEmpBranchAssignment] ([EmpID] int NULL,[BranchID] int NULL,[EffectiveFrom] int NULL,[EffectiveTo] int NULL,[IsActive] int NULL,[CanReceiveBookings] int NULL);
CREATE TABLE dbo.[TblPro] ([ProID] int NULL,[TenantId] int NULL,[ProName] int NULL,[ProNameAr] int NULL,[SPrice1] int NULL,[DurationMinutes] int NULL,[isDeleted] int NULL,[ProType] int NULL,[CatID] int NULL);
CREATE TABLE dbo.[TblCat] ([CatID] int NULL,[TenantId] int NULL,[CatName] int NULL,[CatType] int NULL);
CREATE TABLE dbo.[TblEmpBranchWorkSchedule] ([ScheduleID] int NULL,[EmpID] int NULL,[BranchID] int NULL,[DayOfWeek] int NULL,[IsWorking] int NULL,[StartTime] int NULL,[EndTime] int NULL,[IsActive] int NULL,[EffectiveFrom] int NULL,[EffectiveTo] int NULL);
CREATE TABLE dbo.[TblEmpTemporaryBranchTransfer] ([EmpID] int NULL,[FromBranchID] int NULL,[ToBranchID] int NULL,[WorkDate] int NULL,[IsActive] int NULL,[StartTime] int NULL,[EndTime] int NULL);
CREATE TABLE dbo.[TblEmpScheduleOverrides] ([OverrideID] int NULL,[EmpID] int NULL,[OverrideDate] int NULL,[Type] int NULL,[StartTime] int NULL,[EndTime] int NULL,[Reason] int NULL,[IsActive] int NULL,[CreatedAt] int NULL,[CreatedBy] int NULL);
CREATE TABLE dbo.[TblEmpAttendance] ([EmpID] int NULL,[WorkDate] int NULL,[Status] int NULL,[CheckInTime] int NULL,[CheckOutTime] int NULL,[ScheduledStartTime] int NULL,[ScheduledEndTime] int NULL);
CREATE TABLE dbo.[TblEmpDailyAdjustment] ([AdjustmentID] int NULL,[BranchID] int NULL,[EmpID] int NULL,[BusinessDate] int NULL,[AdjustmentType] int NULL,[ReasonCode] int NULL,[ReasonText] int NULL,[Source] int NULL,[CreatedBy] int NULL,[CreatedAt] int NULL,[Version] int NULL,[IsActive] int NULL,[CancelledAt] int NULL);
CREATE TABLE dbo.[TblEmpDailyAdjustmentWindow] ([AdjustmentWindowID] int NULL,[AdjustmentID] int NULL,[StartTime] int NULL,[EndTime] int NULL,[EndDayOffset] int NULL,[SortOrder] int NULL);
CREATE TABLE dbo.[QueueBookingSettings] ([BranchID] int NULL,[SalonName] int NULL,[Timezone] int NULL,[Currency] int NULL,[BookingEnabled] int NULL,[AllowSpecificBarber] int NULL,[AllowNearestBarber] int NULL,[DefaultMode] int NULL,[SlotIntervalMinutes] int NULL,[MaxBookingDaysAhead] int NULL,[MinNoticeMinutes] int NULL,[DefaultServiceDurationMinutes] int NULL,[DefaultServiceMinutes] int NULL);
CREATE TABLE dbo.[QueueTickets] ([QueueTicketID] int NULL,[TicketCode] int NULL,[TicketNumber] int NULL,[Status] int NULL,[EmpID] int NULL,[ServiceStartedAt] int NULL,[EstimatedStartTime] int NULL,[QueueDate] int NULL,[CreatedTime] int NULL,[DurationMinutes] int NULL);
CREATE TABLE dbo.[TblBookingHold] ([HoldID] int NULL,[BranchID] int NULL,[EmpID] int NULL,[StartAt] int NULL,[EndAt] int NULL,[Status] int NULL,[ExpiresAt] int NULL,[HoldKey] int NULL);
CREATE TABLE dbo.[TblBookingAddonTransferRequest] ([BookingID] int NULL,[RequestID] int NULL,[StartAtUtc] int NULL,[EndAtUtc] int NULL,[AssignedEmpID] int NULL,[Status] int NULL);
CREATE TABLE dbo.[TblBookingCashierHandoff] ([BookingID] int NULL);
CREATE TABLE dbo.[TblClientInventory] ([UsedBookingID] int NULL);
CREATE TABLE dbo.[BookingOfferRedemption] ([BookingID] int NULL);
CREATE TABLE dbo.[TblinvServHead] ([ClientID] int NULL,[BranchID] int NULL,[invType] int NULL,[invDate] int NULL);
CREATE TABLE dbo.[TblBookingSlotClaim] ([ClaimID] bigint NULL,[EmpID] int NULL,[BranchID] int NULL,[AbsoluteSlotStartUtc] datetime2(0) NULL,[ClaimType] nvarchar(16) NULL,[HoldToken] int NULL,[BookingID] int NULL,[OwnerKey] int NULL,[ExpiresAtUtc] datetime2(0) NULL,[CreatedAtUtc] datetime2(0) NULL);
CREATE TABLE dbo.[TblPublicBookingRescheduleRequest] ([RescheduleRequestID] bigint NULL,[IdempotencyKey] nvarchar(128) NULL,[RequestFingerprint] char(64) NULL,[BookingCode] nvarchar(32) NULL,[Status] nvarchar(24) NULL,[ResponseJson] nvarchar(max) NULL,[LastErrorCode] int NULL,[NotificationSent] int NULL,[CreatedAt] int NULL,[CompletedAt] datetime2(0) NULL);
CREATE TABLE dbo.[PlatformOutbox] ([Id] bigint NULL,[TenantId] uniqueidentifier NULL,[AggregateType] int NULL,[AggregateId] int NULL,[EventType] int NULL,[Payload] nvarchar(max) NULL,[IdempotencyKey] nvarchar(256) NULL,[CorrelationId] int NULL,[OccurredAt] datetime2(0) NULL,[Status] int NULL,[Attempts] int NULL);
CREATE TABLE dbo.[TenantAppEntitlement] ([TenantId] int NULL,[AppCode] int NULL,[Status] int NULL,[Source] int NULL,[InstalledAt] int NULL,[DisabledAt] int NULL);
CREATE UNIQUE INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim(EmpID,AbsoluteSlotStartUtc);
CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey);
SQL
# Use the same protected-principal design in the isolated synthetic DB only.
provision="$(PYTHONPATH=tools FIXTURE_READER_PASSWORD="$reader_password" python3 -B -c 'import os; from casher_metadata_provision_operator import provisioning_sql; print(provisioning_sql(os.environ["FIXTURE_READER_PASSWORD"]))')"
[[ "$(admin master <<< "$provision")" == CASHER_METADATA_PROVISIONED ]]
unset provision
query=docs/casher-reschedule-v2-schema-review/fixed-reschedule-v2-metadata.sql
check() {
 local core="$1" exceptional="$2" claim="$3" receipt="$4" label="${5:-}" state="${6:-}" scope="${7:-issues}" legacy="${8:-absent}"
 reader < "$query" | PYTHONPATH=tools python3 -B -c '
import sys
from casher_metadata_provision_operator import parse_reschedule_v2_schema_result
raw="".join(sys.stdin.read().splitlines()).strip()
start=min((i for i in (raw.find("{"),raw.find("[")) if i>=0),default=-1)
assert start>=0
r=parse_reschedule_v2_schema_result(raw[start:])
for key,want in zip(("ready","exceptionalHoursReady","claimKeyReady","receiptKeyReady"),sys.argv[1:5]):
 assert r[key] == (want=="true")
assert r["legacyDayOffState"]==sys.argv[8]
if sys.argv[5]:
 assert any(x["TableName"]+"."+x["ColumnName"]==sys.argv[5] and x["State"]==sys.argv[6] for x in r[sys.argv[7]])
print("MOVE_V2_CATALOG_EXPECTATION_PASS")
' "$core" "$exceptional" "$claim" "$receipt" "$label" "$state" "$scope" "$legacy"
}
# Core can pass with optional feature table absent; this is not feature readiness.
check true false true true TblBranchExceptionalHours.ExceptionID MISSING exceptionalHoursIssues
admin last132 <<'SQL'
CREATE TABLE dbo.TblBranchExceptionalHours ([ExceptionID] int NULL,[BranchID] int NULL,[BusinessDate] int NULL,[IsClosed] int NULL,[OpenTime] int NULL,[CloseTime] int NULL,[EndDayOffset] int NULL,[IsActive] int NULL,[CancelledAt] int NULL);
SQL
check true true true true
admin last132 <<< 'CREATE TABLE dbo.TblEmpDayOff(EmpID int NULL,OffDate date NULL,IsDeleted bit NULL);'
check true true true true '' '' issues present
admin last132 <<< 'ALTER TABLE dbo.TblEmpDayOff DROP COLUMN OffDate;'
check false true true true TblEmpDayOff.OffDate MISSING legacyDayOffIssues invalid
admin last132 <<< 'ALTER TABLE dbo.TblEmpDayOff ADD OffDate datetime2 NULL;'
check false true true true TblEmpDayOff.OffDate INCOMPATIBLE legacyDayOffIssues invalid
admin last132 <<< 'DROP TABLE dbo.TblEmpDayOff;'
admin last132 <<< 
check false true true true TblEmpDayOff.EmpID MISSING legacyDayOffIssues invalid
admin last132 <<< 'DROP VIEW dbo.TblEmpDayOff;'
check true true true true
admin last132 <<< 'ALTER TABLE dbo.QueueTickets ALTER COLUMN DurationMinutes bigint NULL;'
check false true true true QueueTickets.DurationMinutes INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.QueueTickets ALTER COLUMN DurationMinutes int NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblBranchExceptionalHours DROP COLUMN EndDayOffset;'
check true false true true TblBranchExceptionalHours.EndDayOffset MISSING exceptionalHoursIssues
admin last132 <<< 'ALTER TABLE dbo.TblBranchExceptionalHours ADD EndDayOffset int NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblEmpDailyAdjustment DROP COLUMN BusinessDate;'
check false true true true TblEmpDailyAdjustment.BusinessDate MISSING
admin last132 <<< 'ALTER TABLE dbo.TblEmpDailyAdjustment ADD BusinessDate int NULL;'
admin last132 <<< 'ALTER TABLE dbo.PlatformOutbox ALTER COLUMN IdempotencyKey nvarchar(255) NULL;'
check false true true true PlatformOutbox.IdempotencyKey INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.PlatformOutbox ALTER COLUMN IdempotencyKey nvarchar(256) NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblBookingSlotClaim ALTER COLUMN ClaimType nvarchar(15) NULL;'
check false true true true TblBookingSlotClaim.ClaimType INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblBookingSlotClaim ALTER COLUMN ClaimType nvarchar(16) NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingRescheduleRequest ALTER COLUMN RequestFingerprint varchar(64) NULL;'
check false true true true TblPublicBookingRescheduleRequest.RequestFingerprint INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingRescheduleRequest ALTER COLUMN RequestFingerprint char(64) NULL;'
admin last132 <<< 'ALTER INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim DISABLE;'
check false true false true
admin last132 <<< 'DROP INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim; CREATE UNIQUE INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim(EmpID,AbsoluteSlotStartUtc,BranchID);'
check false true false true
admin last132 <<< 'DROP INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim; CREATE UNIQUE INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim(EmpID,AbsoluteSlotStartUtc);'
admin last132 <<< 'DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey,Status);'
check false true true false
admin last132 <<< "SET QUOTED_IDENTIFIER ON; SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET CONCAT_NULL_YIELDS_NULL ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey) WHERE Status=N'COMPLETED';"
check false true true false
admin last132 <<< 'DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey);'
check true true true true
# Existing least-privilege enforcement, not just catalog output.
if reader <<< 'SELECT BookingID FROM dbo.Bookings;' >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'GRANT SELECT ON OBJECT::dbo.Bookings(BookingID) TO drvo_casher_metadata_reader;'
if reader < "$query" >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'REVOKE SELECT ON OBJECT::dbo.Bookings(BookingID) FROM drvo_casher_metadata_reader;'
admin last132 <<< 'REVOKE VIEW DEFINITION FROM drvo_casher_metadata_reader;'
if reader < "$query" >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'GRANT VIEW DEFINITION TO drvo_casher_metadata_reader;'
if admin last132 < "$query" >/dev/null 2>&1; then exit 1; fi
if sql drvo_casher_metadata_reader "$reader_password" wrong_fixture -y 0 -w 65535 < "$query" >/dev/null 2>&1; then exit 1; fi
check true true true true
echo 'ACTUAL_DISPOSABLE_RESCHEDULE_V2_CATALOG=PASS'
GO\nCREATE VIEW dbo.TblEmpDayOff AS SELECT CAST(1 AS int) AS EmpID;'
check false true true true TblEmpDayOff.EmpID MISSING legacyDayOffIssues invalid
admin last132 <<< 'DROP VIEW dbo.TblEmpDayOff;'
check true true true true
admin last132 <<< 'ALTER TABLE dbo.QueueTickets ALTER COLUMN DurationMinutes bigint NULL;'
check false true true true QueueTickets.DurationMinutes INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.QueueTickets ALTER COLUMN DurationMinutes int NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblBranchExceptionalHours DROP COLUMN EndDayOffset;'
check true false true true TblBranchExceptionalHours.EndDayOffset MISSING exceptionalHoursIssues
admin last132 <<< 'ALTER TABLE dbo.TblBranchExceptionalHours ADD EndDayOffset int NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblEmpDailyAdjustment DROP COLUMN BusinessDate;'
check false true true true TblEmpDailyAdjustment.BusinessDate MISSING
admin last132 <<< 'ALTER TABLE dbo.TblEmpDailyAdjustment ADD BusinessDate int NULL;'
admin last132 <<< 'ALTER TABLE dbo.PlatformOutbox ALTER COLUMN IdempotencyKey nvarchar(255) NULL;'
check false true true true PlatformOutbox.IdempotencyKey INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.PlatformOutbox ALTER COLUMN IdempotencyKey nvarchar(256) NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblBookingSlotClaim ALTER COLUMN ClaimType nvarchar(15) NULL;'
check false true true true TblBookingSlotClaim.ClaimType INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblBookingSlotClaim ALTER COLUMN ClaimType nvarchar(16) NULL;'
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingRescheduleRequest ALTER COLUMN RequestFingerprint varchar(64) NULL;'
check false true true true TblPublicBookingRescheduleRequest.RequestFingerprint INCOMPATIBLE
admin last132 <<< 'ALTER TABLE dbo.TblPublicBookingRescheduleRequest ALTER COLUMN RequestFingerprint char(64) NULL;'
admin last132 <<< 'ALTER INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim DISABLE;'
check false true false true
admin last132 <<< 'DROP INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim; CREATE UNIQUE INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim(EmpID,AbsoluteSlotStartUtc,BranchID);'
check false true false true
admin last132 <<< 'DROP INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim; CREATE UNIQUE INDEX UX_FixtureClaim ON dbo.TblBookingSlotClaim(EmpID,AbsoluteSlotStartUtc);'
admin last132 <<< 'DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey,Status);'
check false true true false
admin last132 <<< "SET QUOTED_IDENTIFIER ON; SET ANSI_NULLS ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET CONCAT_NULL_YIELDS_NULL ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey) WHERE Status=N'COMPLETED';"
check false true true false
admin last132 <<< 'DROP INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest; CREATE UNIQUE INDEX UX_FixtureReceipt ON dbo.TblPublicBookingRescheduleRequest(IdempotencyKey);'
check true true true true
# Existing least-privilege enforcement, not just catalog output.
if reader <<< 'SELECT BookingID FROM dbo.Bookings;' >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'GRANT SELECT ON OBJECT::dbo.Bookings(BookingID) TO drvo_casher_metadata_reader;'
if reader < "$query" >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'REVOKE SELECT ON OBJECT::dbo.Bookings(BookingID) FROM drvo_casher_metadata_reader;'
admin last132 <<< 'REVOKE VIEW DEFINITION FROM drvo_casher_metadata_reader;'
if reader < "$query" >/dev/null 2>&1; then exit 1; fi
admin last132 <<< 'GRANT VIEW DEFINITION TO drvo_casher_metadata_reader;'
if admin last132 < "$query" >/dev/null 2>&1; then exit 1; fi
if sql drvo_casher_metadata_reader "$reader_password" wrong_fixture -y 0 -w 65535 < "$query" >/dev/null 2>&1; then exit 1; fi
check true true true true
echo 'ACTUAL_DISPOSABLE_RESCHEDULE_V2_CATALOG=PASS'
