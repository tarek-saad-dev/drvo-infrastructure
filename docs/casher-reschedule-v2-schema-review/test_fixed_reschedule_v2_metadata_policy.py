"""Fixed reschedule catalog policy. No database or server connection in these tests."""
import pathlib,re,unittest
SQL=(pathlib.Path(__file__).parent/"fixed-reschedule-v2-metadata.sql").read_text(encoding="utf-8")
FIELDS={
  "Bookings": [
    "BookingID",
    "BookingCode",
    "BranchID",
    "ClientID",
    "AssignedEmpID",
    "Status",
    "BookingDate",
    "StartTime",
    "EndTime",
    "PublicWorkDate",
    "PublicDayOffset",
    "AbsoluteStartUtc",
    "AbsoluteEndUtc",
    "Notes",
    "Source",
    "UpdatedAt",
    "QueueTicketID",
    "ConvertedInvID",
    "ConvertedInvType",
    "PublicCancelledAtUtc"
  ],
  "BookingServices": [
    "BookingServiceID",
    "BookingID",
    "ProID",
    "EmpID",
    "Qty",
    "Price",
    "DurationMinutes"
  ],
  "Location": [
    "LegacyBranchId",
    "TenantId",
    "Status"
  ],
  "TblClient": [
    "ClientID",
    "TenantId",
    "Mobile"
  ],
  "TblBranch": [
    "BranchID",
    "BranchCode",
    "IsActive",
    "PublicBookingEnabled",
    "LifecycleStatus"
  ],
  "TblEmp": [
    "EmpID",
    "TenantId",
    "EmpName",
    "Job",
    "isActive",
    "EmploymentType",
    "IsAttendanceExempt",
    "DefaultCheckInTime",
    "DefaultCheckOutTime"
  ],
  "TblEmpBranchAssignment": [
    "EmpID",
    "BranchID",
    "EffectiveFrom",
    "EffectiveTo",
    "IsActive",
    "CanReceiveBookings"
  ],
  "TblPro": [
    "ProID",
    "TenantId",
    "ProName",
    "ProNameAr",
    "SPrice1",
    "DurationMinutes",
    "isDeleted",
    "ProType",
    "CatID"
  ],
  "TblCat": [
    "CatID",
    "TenantId",
    "CatName",
    "CatType"
  ],
  "TblEmpBranchWorkSchedule": [
    "ScheduleID",
    "EmpID",
    "BranchID",
    "DayOfWeek",
    "IsWorking",
    "StartTime",
    "EndTime",
    "IsActive",
    "EffectiveFrom",
    "EffectiveTo"
  ],
  "TblEmpTemporaryBranchTransfer": [
    "EmpID",
    "FromBranchID",
    "ToBranchID",
    "WorkDate",
    "IsActive",
    "StartTime",
    "EndTime"
  ],
  "TblEmpScheduleOverrides": [
    "OverrideID",
    "EmpID",
    "OverrideDate",
    "Type",
    "StartTime",
    "EndTime",
    "Reason",
    "IsActive",
    "CreatedAt",
    "CreatedBy"
  ],
  "TblEmpAttendance": [
    "EmpID",
    "WorkDate",
    "Status",
    "CheckInTime",
    "CheckOutTime",
    "ScheduledStartTime",
    "ScheduledEndTime"
  ],
  "TblEmpDailyAdjustment": [
    "AdjustmentID",
    "BranchID",
    "EmpID",
    "BusinessDate",
    "AdjustmentType",
    "ReasonCode",
    "ReasonText",
    "Source",
    "CreatedBy",
    "CreatedAt",
    "Version",
    "IsActive",
    "CancelledAt"
  ],
  "TblEmpDailyAdjustmentWindow": [
    "AdjustmentWindowID",
    "AdjustmentID",
    "StartTime",
    "EndTime",
    "EndDayOffset",
    "SortOrder"
  ],
  "QueueBookingSettings": [
    "BranchID",
    "SalonName",
    "Timezone",
    "Currency",
    "BookingEnabled",
    "AllowSpecificBarber",
    "AllowNearestBarber",
    "DefaultMode",
    "SlotIntervalMinutes",
    "MaxBookingDaysAhead",
    "MinNoticeMinutes",
    "DefaultServiceDurationMinutes",
    "DefaultServiceMinutes"
  ],
  "QueueTickets": [
    "QueueTicketID",
    "TicketCode",
    "TicketNumber",
    "Status",
    "EmpID",
    "ServiceStartedAt",
    "EstimatedStartTime",
    "QueueDate",
    "CreatedTime",
    "DurationMinutes"
  ],
  "TblBookingHold": [
    "HoldID",
    "BranchID",
    "EmpID",
    "StartAt",
    "EndAt",
    "Status",
    "ExpiresAt",
    "HoldKey"
  ],
  "TblBookingAddonTransferRequest": [
    "BookingID",
    "RequestID",
    "StartAtUtc",
    "EndAtUtc",
    "AssignedEmpID",
    "Status"
  ],
  "TblBookingCashierHandoff": [
    "BookingID"
  ],
  "TblClientInventory": [
    "UsedBookingID"
  ],
  "BookingOfferRedemption": [
    "BookingID"
  ],
  "TblinvServHead": [
    "ClientID",
    "BranchID",
    "invType",
    "invDate"
  ],
  "TblBookingSlotClaim": [
    "ClaimID",
    "EmpID",
    "BranchID",
    "AbsoluteSlotStartUtc",
    "ClaimType",
    "HoldToken",
    "BookingID",
    "OwnerKey",
    "ExpiresAtUtc",
    "CreatedAtUtc"
  ],
  "TblPublicBookingRescheduleRequest": [
    "RescheduleRequestID",
    "IdempotencyKey",
    "RequestFingerprint",
    "BookingCode",
    "Status",
    "ResponseJson",
    "LastErrorCode",
    "NotificationSent",
    "CreatedAt",
    "CompletedAt"
  ],
  "PlatformOutbox": [
    "Id",
    "TenantId",
    "AggregateType",
    "AggregateId",
    "EventType",
    "Payload",
    "IdempotencyKey",
    "CorrelationId",
    "OccurredAt",
    "Status",
    "Attempts"
  ],
  "TenantAppEntitlement": [
    "TenantId",
    "AppCode",
    "Status",
    "Source",
    "InstalledAt",
    "DisabledAt"
  ]
}
OPTIONAL={
  "TblBranchExceptionalHours": [
    "ExceptionID",
    "BranchID",
    "BusinessDate",
    "IsClosed",
    "OpenTime",
    "CloseTime",
    "EndDayOffset",
    "IsActive",
    "CancelledAt"
  ]
}
LEGACY={
  "TblEmpDayOff": [
    "EmpID",
    "OffDate",
    "IsDeleted"
  ]
}
TYPES=[
  [
    "QueueTickets",
    "DurationMinutes",
    "int",
    4
  ],
  [
    "TblBookingSlotClaim",
    "ClaimID",
    "bigint",
    8
  ],
  [
    "TblBookingSlotClaim",
    "EmpID",
    "int",
    4
  ],
  [
    "TblBookingSlotClaim",
    "BranchID",
    "int",
    4
  ],
  [
    "TblBookingSlotClaim",
    "BookingID",
    "int",
    4
  ],
  [
    "TblBookingSlotClaim",
    "AbsoluteSlotStartUtc",
    "datetime2",
    None
  ],
  [
    "TblBookingSlotClaim",
    "ExpiresAtUtc",
    "datetime2",
    None
  ],
  [
    "TblBookingSlotClaim",
    "CreatedAtUtc",
    "datetime2",
    None
  ],
  [
    "TblBookingSlotClaim",
    "ClaimType",
    "nvarchar",
    32
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "RescheduleRequestID",
    "bigint",
    8
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "IdempotencyKey",
    "nvarchar",
    256
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "RequestFingerprint",
    "char",
    64
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "BookingCode",
    "nvarchar",
    64
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "Status",
    "nvarchar",
    48
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "ResponseJson",
    "nvarchar",
    -1
  ],
  [
    "TblPublicBookingRescheduleRequest",
    "CompletedAt",
    "datetime2",
    None
  ],
  [
    "PlatformOutbox",
    "Id",
    "bigint",
    8
  ],
  [
    "PlatformOutbox",
    "TenantId",
    "uniqueidentifier",
    16
  ],
  [
    "PlatformOutbox",
    "Payload",
    "nvarchar",
    -1
  ],
  [
    "PlatformOutbox",
    "IdempotencyKey",
    "nvarchar",
    512
  ],
  [
    "PlatformOutbox",
    "OccurredAt",
    "datetime2",
    None
  ]
]
LEGACY_TYPES=[
  [
    "TblEmpDayOff",
    "EmpID",
    "int",
    4
  ],
  [
    "TblEmpDayOff",
    "OffDate",
    "date",
    None
  ],
  [
    "TblEmpDayOff",
    "IsDeleted",
    "bit",
    1
  ]
]
LABEL_RE=re.compile(r"^\s+\(N'(\w+)',N'(\w+)',([^\n]+)\)[,]?$",re.M)

class FixedMoveMetadataPolicy(unittest.TestCase):
 def test_exact_required_and_optional_labels(self):
  found=LABEL_RE.findall(SQL)
  self.assertEqual([(t,c) for t,c,_ in found],[(t,c) for t,cs in {**FIELDS,**OPTIONAL,**LEGACY}.items() for c in cs])
  self.assertEqual(len(FIELDS),27);self.assertEqual(sum(map(len,FIELDS.values())),200)
  self.assertEqual(sum(map(len,OPTIONAL.values())),9);self.assertEqual(len(set((t,c) for t,c,_ in found)),212)
 def test_exact_critical_types_and_optional_flag(self):
  typed={(t,c):(typ,w) for t,c,typ,w in TYPES+LEGACY_TYPES}
  self.assertEqual(len(typed),24)
  for t,c,rest in LABEL_RE.findall(SQL):
   typ,w=typed.get((t,c),(None,None));flag=1 if t in OPTIONAL else 2 if t in LEGACY else 0
   expected=",".join("NULL" if v is None else "N'%s'" % v if isinstance(v,str) else str(v) for v in (typ,w,flag))
   self.assertEqual(rest,expected)
 def test_existing_guard(self):
  for required in ("DB_NAME()<>N'last132'","ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader'","VIEW DEFINITION')<>1",
   "Unexpected role membership","Unexpected database privilege","Unexpected server privilege","Unexpected direct/object grant",
   "Unexpected public business/schema grant","Unexpected table permission","Unexpected cross database access"):
   self.assertIn(required,SQL)
 def test_catalog_sources_only_and_no_mutations(self):
  allowed={"sys.user_token","sys.login_token","sys.fn_my_permissions","sys.database_permissions","sys.objects","sys.tables",
   "sys.schemas","sys.databases","sys.columns","required","checked","indexesReady","legacyState","sys.indexes","sys.index_columns"}
  self.assertTrue(set(re.findall(r"\b(?:FROM|JOIN)\s+([a-zA-Z_.][\w.]*)",SQL,re.I))<=allowed)
  self.assertNotRegex(SQL,re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+(?:dbo|sys)\.|DELETE\s+FROM|ALTER\s+TABLE|CREATE\s+TABLE|DROP\s+TABLE|EXEC(?:UTE)?\s*\(|GRANT\s+(?:SELECT|CONNECT)|BACKUP\s+DATABASE|RESTORE\s+DATABASE)\b",re.I))
  self.assertNotIn("CasherAccountingBundleReceipt",SQL)
 def test_claim_and_receipt_unique_index_contract(self):
  self.assertEqual(SQL.count("i.is_unique=1 AND i.is_disabled=0 AND i.is_hypothetical=0 AND i.has_filter=0"),2)
  self.assertIn("c.name IN(N'EmpID',N'AbsoluteSlotStartUtc')",SQL)
  self.assertEqual(SQL.count("AND 2=(SELECT COUNT(*)"),2)
  self.assertIn("k.key_ordinal=1 AND c.name=N'IdempotencyKey'",SQL)
  self.assertIn("extra.key_ordinal>1",SQL)
 def test_separate_optional_readiness(self):
  for label in ('i.claimKeyReady','i.receiptKeyReady','IsOptional=0','IsOptional=1','AS exceptionalHoursReady','AS exceptionalHoursIssues','AS ready','AS issues'):
   self.assertIn(label,SQL)
  self.assertIn("l.legacyDayOffState IN(N'present',N'absent') AND i.claimKeyReady=1 AND i.receiptKeyReady=1 AND NOT EXISTS(SELECT 1 FROM checked WHERE IsOptional=0",SQL)

 def test_legacy_absence_separate_from_invalid(self):
  self.assertIn("OBJECT_ID(N'dbo.TblEmpDayOff',N'U') IS NOT NULL",SQL)
  self.assertIn("OBJECT_ID(N'dbo.TblEmpDayOff') IS NULL",SQL)
  self.assertIn("HAS_PERMS_BY_NAME(DB_NAME(),N'DATABASE',N'VIEW SECURITY DEFINITION')=1",SQL)
  self.assertIn("p.state=N'D' AND p.permission_name IN(N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION',N'CONTROL',N'VIEW ANY DEFINITION')",SQL)
  self.assertNotIn("HAS_PERMS_BY_NAME(N'dbo',N'SCHEMA',N'VIEW DEFINITION')=1",SQL)
  self.assertIn("THEN N'absent'",SQL)
  self.assertIn("ELSE N'invalid'",SQL)
  self.assertNotIn("QueueTicketServices",SQL)
  self.assertIn("(N'QueueTickets',N'DurationMinutes',N'int',4,0)",SQL)

if __name__=="__main__":unittest.main()
