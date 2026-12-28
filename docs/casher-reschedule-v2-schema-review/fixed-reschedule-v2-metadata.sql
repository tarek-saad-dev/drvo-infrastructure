-- Fixed owner-gated metadata catalog check. Draft cannot dispatch before review/merge.
-- Casher member edit contract source 7ba45e3a05de373a1fd64677f5d99ac5d6ff0bab.
-- Existing scoped metadata principal only; no application row query/change.
SET NOCOUNT ON;
IF DB_NAME()<>N'last132' OR ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader' OR USER_NAME()<>N'drvo_casher_metadata_reader' THROW 51610,'Reader identity mismatch',1;
IF HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')<>1 THROW 51611,'Metadata visibility missing',1;
IF EXISTS(SELECT 1 FROM sys.user_token WHERE type=N'DATABASE ROLE' AND name<>N'public')
 OR EXISTS(SELECT 1 FROM sys.login_token WHERE type=N'SERVER ROLE' AND name<>N'public') THROW 51612,'Unexpected role membership',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'DATABASE') WHERE permission_name NOT IN(N'CONNECT',N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION',N'VIEW PERFORMANCE DEFINITION',N'VIEW ANY COLUMN ENCRYPTION KEY DEFINITION',N'VIEW ANY COLUMN MASTER KEY DEFINITION')) THROW 51613,'Unexpected database privilege',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'SERVER') WHERE permission_name NOT IN(N'CONNECT SQL',N'VIEW ANY DATABASE')) THROW 51614,'Unexpected server privilege',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p JOIN sys.user_token t ON t.principal_id=p.grantee_principal_id WHERE p.state IN('G','W') AND p.grantee_principal_id<>DATABASE_PRINCIPAL_ID(N'public') AND NOT((p.class=0 AND p.permission_name IN(N'CONNECT',N'VIEW DEFINITION') AND p.state='G') OR (p.class=1 AND p.major_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND p.minor_id>0 AND COL_NAME(p.major_id,p.minor_id) IN(N'MigrationId',N'MigrationKey',N'Checksum') AND p.permission_name=N'SELECT' AND p.state='G'))) THROW 51615,'Unexpected direct/object grant',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p WHERE p.grantee_principal_id=DATABASE_PRINCIPAL_ID(N'public') AND p.state IN('G','W') AND ((p.class=1 AND EXISTS(SELECT 1 FROM sys.objects o WHERE o.object_id=p.major_id AND o.is_ms_shipped=0)) OR (p.class=3 AND p.major_id=SCHEMA_ID(N'dbo')))) THROW 51619,'Unexpected public business/schema grant',1;
IF EXISTS(SELECT 1 FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE t.is_ms_shipped=0 AND ((t.object_id<>OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','SELECT')=1) OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','INSERT')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','UPDATE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','DELETE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','ALTER')=1)) THROW 51616,'Unexpected table permission',1;
IF EXISTS(SELECT 1 FROM sys.databases WHERE database_id>4 AND name<>DB_NAME() AND HAS_DBACCESS(name)=1) THROW 51617,'Unexpected cross database access',1;
IF OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') IS NULL OR (SELECT COUNT(*) FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND name IN(N'MigrationId',N'MigrationKey',N'Checksum'))<>3 THROW 51620,'Registry metadata unavailable',1;
IF EXISTS(SELECT 1 FROM sys.columns c WHERE c.object_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND ((c.name IN(N'MigrationId',N'MigrationKey',N'Checksum') AND ISNULL(HAS_PERMS_BY_NAME(N'dbo.DrvoSchemaMigration','OBJECT','SELECT',c.name,'COLUMN'),0)<>1) OR (c.name NOT IN(N'MigrationId',N'MigrationKey',N'Checksum') AND HAS_PERMS_BY_NAME(N'dbo.DrvoSchemaMigration','OBJECT','SELECT',c.name,'COLUMN')=1))) THROW 51621,'Registry column grant mismatch',1;

-- Receipt-independent: schema readiness only, no accounting/booking receipt rows.
;WITH required(TableName,ColumnName,TypeName,MaxLength,IsOptional) AS (
 SELECT * FROM (VALUES
  (N'Bookings',N'BookingID',NULL,NULL,0),
  (N'Bookings',N'BookingCode',NULL,NULL,0),
  (N'Bookings',N'BranchID',NULL,NULL,0),
  (N'Bookings',N'ClientID',NULL,NULL,0),
  (N'Bookings',N'AssignedEmpID',NULL,NULL,0),
  (N'Bookings',N'Status',NULL,NULL,0),
  (N'Bookings',N'BookingDate',NULL,NULL,0),
  (N'Bookings',N'StartTime',NULL,NULL,0),
  (N'Bookings',N'EndTime',NULL,NULL,0),
  (N'Bookings',N'PublicWorkDate',NULL,NULL,0),
  (N'Bookings',N'PublicDayOffset',NULL,NULL,0),
  (N'Bookings',N'AbsoluteStartUtc',NULL,NULL,0),
  (N'Bookings',N'AbsoluteEndUtc',NULL,NULL,0),
  (N'Bookings',N'Notes',NULL,NULL,0),
  (N'Bookings',N'Source',NULL,NULL,0),
  (N'Bookings',N'UpdatedAt',NULL,NULL,0),
  (N'Bookings',N'QueueTicketID',NULL,NULL,0),
  (N'Bookings',N'ConvertedInvID',NULL,NULL,0),
  (N'Bookings',N'ConvertedInvType',NULL,NULL,0),
  (N'Bookings',N'PublicCancelledAtUtc',NULL,NULL,0),
  (N'BookingServices',N'BookingServiceID',NULL,NULL,0),
  (N'BookingServices',N'BookingID',NULL,NULL,0),
  (N'BookingServices',N'ProID',NULL,NULL,0),
  (N'BookingServices',N'EmpID',NULL,NULL,0),
  (N'BookingServices',N'Qty',NULL,NULL,0),
  (N'BookingServices',N'Price',NULL,NULL,0),
  (N'BookingServices',N'DurationMinutes',NULL,NULL,0),
  (N'Location',N'LegacyBranchId',NULL,NULL,0),
  (N'Location',N'TenantId',NULL,NULL,0),
  (N'Location',N'Status',NULL,NULL,0),
  (N'TblClient',N'ClientID',NULL,NULL,0),
  (N'TblClient',N'TenantId',NULL,NULL,0),
  (N'TblClient',N'Mobile',NULL,NULL,0),
  (N'TblBranch',N'BranchID',NULL,NULL,0),
  (N'TblBranch',N'BranchCode',NULL,NULL,0),
  (N'TblBranch',N'IsActive',NULL,NULL,0),
  (N'TblBranch',N'PublicBookingEnabled',NULL,NULL,0),
  (N'TblBranch',N'LifecycleStatus',NULL,NULL,0),
  (N'TblEmp',N'EmpID',NULL,NULL,0),
  (N'TblEmp',N'TenantId',NULL,NULL,0),
  (N'TblEmp',N'EmpName',NULL,NULL,0),
  (N'TblEmp',N'Job',NULL,NULL,0),
  (N'TblEmp',N'isActive',NULL,NULL,0),
  (N'TblEmp',N'EmploymentType',NULL,NULL,0),
  (N'TblEmp',N'IsAttendanceExempt',NULL,NULL,0),
  (N'TblEmp',N'DefaultCheckInTime',NULL,NULL,0),
  (N'TblEmp',N'DefaultCheckOutTime',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'EmpID',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'BranchID',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'EffectiveFrom',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'EffectiveTo',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'IsActive',NULL,NULL,0),
  (N'TblEmpBranchAssignment',N'CanReceiveBookings',NULL,NULL,0),
  (N'TblPro',N'ProID',NULL,NULL,0),
  (N'TblPro',N'TenantId',NULL,NULL,0),
  (N'TblPro',N'ProName',NULL,NULL,0),
  (N'TblPro',N'ProNameAr',NULL,NULL,0),
  (N'TblPro',N'SPrice1',NULL,NULL,0),
  (N'TblPro',N'DurationMinutes',NULL,NULL,0),
  (N'TblPro',N'isDeleted',NULL,NULL,0),
  (N'TblPro',N'ProType',NULL,NULL,0),
  (N'TblPro',N'CatID',NULL,NULL,0),
  (N'TblCat',N'CatID',NULL,NULL,0),
  (N'TblCat',N'TenantId',NULL,NULL,0),
  (N'TblCat',N'CatName',NULL,NULL,0),
  (N'TblCat',N'CatType',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'ScheduleID',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'EmpID',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'BranchID',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'DayOfWeek',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'IsWorking',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'StartTime',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'EndTime',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'IsActive',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'EffectiveFrom',NULL,NULL,0),
  (N'TblEmpBranchWorkSchedule',N'EffectiveTo',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'EmpID',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'FromBranchID',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'ToBranchID',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'WorkDate',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'IsActive',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'StartTime',NULL,NULL,0),
  (N'TblEmpTemporaryBranchTransfer',N'EndTime',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'OverrideID',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'EmpID',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'OverrideDate',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'Type',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'StartTime',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'EndTime',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'Reason',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'IsActive',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'CreatedAt',NULL,NULL,0),
  (N'TblEmpScheduleOverrides',N'CreatedBy',NULL,NULL,0),
  (N'TblEmpAttendance',N'EmpID',NULL,NULL,0),
  (N'TblEmpAttendance',N'WorkDate',NULL,NULL,0),
  (N'TblEmpAttendance',N'Status',NULL,NULL,0),
  (N'TblEmpAttendance',N'CheckInTime',NULL,NULL,0),
  (N'TblEmpAttendance',N'CheckOutTime',NULL,NULL,0),
  (N'TblEmpAttendance',N'ScheduledStartTime',NULL,NULL,0),
  (N'TblEmpAttendance',N'ScheduledEndTime',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'AdjustmentID',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'BranchID',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'EmpID',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'BusinessDate',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'AdjustmentType',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'ReasonCode',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'ReasonText',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'Source',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'CreatedBy',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'CreatedAt',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'Version',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'IsActive',NULL,NULL,0),
  (N'TblEmpDailyAdjustment',N'CancelledAt',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'AdjustmentWindowID',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'AdjustmentID',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'StartTime',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'EndTime',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'EndDayOffset',NULL,NULL,0),
  (N'TblEmpDailyAdjustmentWindow',N'SortOrder',NULL,NULL,0),
  (N'QueueBookingSettings',N'BranchID',NULL,NULL,0),
  (N'QueueBookingSettings',N'SalonName',NULL,NULL,0),
  (N'QueueBookingSettings',N'Timezone',NULL,NULL,0),
  (N'QueueBookingSettings',N'Currency',NULL,NULL,0),
  (N'QueueBookingSettings',N'BookingEnabled',NULL,NULL,0),
  (N'QueueBookingSettings',N'AllowSpecificBarber',NULL,NULL,0),
  (N'QueueBookingSettings',N'AllowNearestBarber',NULL,NULL,0),
  (N'QueueBookingSettings',N'DefaultMode',NULL,NULL,0),
  (N'QueueBookingSettings',N'SlotIntervalMinutes',NULL,NULL,0),
  (N'QueueBookingSettings',N'MaxBookingDaysAhead',NULL,NULL,0),
  (N'QueueBookingSettings',N'MinNoticeMinutes',NULL,NULL,0),
  (N'QueueBookingSettings',N'DefaultServiceDurationMinutes',NULL,NULL,0),
  (N'QueueBookingSettings',N'DefaultServiceMinutes',NULL,NULL,0),
  (N'QueueTickets',N'QueueTicketID',NULL,NULL,0),
  (N'QueueTickets',N'TicketCode',NULL,NULL,0),
  (N'QueueTickets',N'TicketNumber',NULL,NULL,0),
  (N'QueueTickets',N'Status',NULL,NULL,0),
  (N'QueueTickets',N'EmpID',NULL,NULL,0),
  (N'QueueTickets',N'ServiceStartedAt',NULL,NULL,0),
  (N'QueueTickets',N'EstimatedStartTime',NULL,NULL,0),
  (N'QueueTickets',N'QueueDate',NULL,NULL,0),
  (N'QueueTickets',N'CreatedTime',NULL,NULL,0),
  (N'QueueTickets',N'DurationMinutes',N'int',4,0),
  (N'TblBookingHold',N'HoldID',NULL,NULL,0),
  (N'TblBookingHold',N'BranchID',NULL,NULL,0),
  (N'TblBookingHold',N'EmpID',NULL,NULL,0),
  (N'TblBookingHold',N'StartAt',NULL,NULL,0),
  (N'TblBookingHold',N'EndAt',NULL,NULL,0),
  (N'TblBookingHold',N'Status',NULL,NULL,0),
  (N'TblBookingHold',N'ExpiresAt',NULL,NULL,0),
  (N'TblBookingHold',N'HoldKey',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'BookingID',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'RequestID',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'StartAtUtc',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'EndAtUtc',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'AssignedEmpID',NULL,NULL,0),
  (N'TblBookingAddonTransferRequest',N'Status',NULL,NULL,0),
  (N'TblBookingCashierHandoff',N'BookingID',NULL,NULL,0),
  (N'TblClientInventory',N'UsedBookingID',NULL,NULL,0),
  (N'BookingOfferRedemption',N'BookingID',NULL,NULL,0),
  (N'TblinvServHead',N'ClientID',NULL,NULL,0),
  (N'TblinvServHead',N'BranchID',NULL,NULL,0),
  (N'TblinvServHead',N'invType',NULL,NULL,0),
  (N'TblinvServHead',N'invDate',NULL,NULL,0),
  (N'TblBookingSlotClaim',N'ClaimID',N'bigint',8,0),
  (N'TblBookingSlotClaim',N'EmpID',N'int',4,0),
  (N'TblBookingSlotClaim',N'BranchID',N'int',4,0),
  (N'TblBookingSlotClaim',N'AbsoluteSlotStartUtc',N'datetime2',NULL,0),
  (N'TblBookingSlotClaim',N'ClaimType',N'nvarchar',32,0),
  (N'TblBookingSlotClaim',N'HoldToken',NULL,NULL,0),
  (N'TblBookingSlotClaim',N'BookingID',N'int',4,0),
  (N'TblBookingSlotClaim',N'OwnerKey',NULL,NULL,0),
  (N'TblBookingSlotClaim',N'ExpiresAtUtc',N'datetime2',NULL,0),
  (N'TblBookingSlotClaim',N'CreatedAtUtc',N'datetime2',NULL,0),
  (N'TblPublicBookingRescheduleRequest',N'RescheduleRequestID',N'bigint',8,0),
  (N'TblPublicBookingRescheduleRequest',N'IdempotencyKey',N'nvarchar',256,0),
  (N'TblPublicBookingRescheduleRequest',N'RequestFingerprint',N'char',64,0),
  (N'TblPublicBookingRescheduleRequest',N'BookingCode',N'nvarchar',64,0),
  (N'TblPublicBookingRescheduleRequest',N'Status',N'nvarchar',48,0),
  (N'TblPublicBookingRescheduleRequest',N'ResponseJson',N'nvarchar',-1,0),
  (N'TblPublicBookingRescheduleRequest',N'LastErrorCode',NULL,NULL,0),
  (N'TblPublicBookingRescheduleRequest',N'NotificationSent',NULL,NULL,0),
  (N'TblPublicBookingRescheduleRequest',N'CreatedAt',NULL,NULL,0),
  (N'TblPublicBookingRescheduleRequest',N'CompletedAt',N'datetime2',NULL,0),
  (N'PlatformOutbox',N'Id',N'bigint',8,0),
  (N'PlatformOutbox',N'TenantId',N'uniqueidentifier',16,0),
  (N'PlatformOutbox',N'AggregateType',NULL,NULL,0),
  (N'PlatformOutbox',N'AggregateId',NULL,NULL,0),
  (N'PlatformOutbox',N'EventType',NULL,NULL,0),
  (N'PlatformOutbox',N'Payload',N'nvarchar',-1,0),
  (N'PlatformOutbox',N'IdempotencyKey',N'nvarchar',512,0),
  (N'PlatformOutbox',N'CorrelationId',NULL,NULL,0),
  (N'PlatformOutbox',N'OccurredAt',N'datetime2',NULL,0),
  (N'PlatformOutbox',N'Status',NULL,NULL,0),
  (N'PlatformOutbox',N'Attempts',NULL,NULL,0),
  (N'TenantAppEntitlement',N'TenantId',NULL,NULL,0),
  (N'TenantAppEntitlement',N'AppCode',NULL,NULL,0),
  (N'TenantAppEntitlement',N'Status',NULL,NULL,0),
  (N'TenantAppEntitlement',N'Source',NULL,NULL,0),
  (N'TenantAppEntitlement',N'InstalledAt',NULL,NULL,0),
  (N'TenantAppEntitlement',N'DisabledAt',NULL,NULL,0),
  (N'TblBranchExceptionalHours',N'ExceptionID',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'BranchID',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'BusinessDate',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'IsClosed',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'OpenTime',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'CloseTime',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'EndDayOffset',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'IsActive',NULL,NULL,1),
  (N'TblBranchExceptionalHours',N'CancelledAt',NULL,NULL,1),
  (N'TblEmpDayOff',N'EmpID',N'int',4,2),
  (N'TblEmpDayOff',N'OffDate',N'date',NULL,2),
  (N'TblEmpDayOff',N'IsDeleted',N'bit',1,2)
 ) AS v(TableName,ColumnName,TypeName,MaxLength,IsOptional)
), checked AS (
 SELECT r.TableName,r.ColumnName,r.IsOptional,
    CASE WHEN c.column_id IS NULL THEN N'MISSING'
         WHEN r.TypeName IS NOT NULL AND
            (TYPE_NAME(c.system_type_id)<>r.TypeName OR c.user_type_id<>c.system_type_id OR
             (r.MaxLength IS NOT NULL AND c.max_length<>r.MaxLength))
              THEN N'INCOMPATIBLE'
         ELSE N'OK' END AS State
 FROM required r
 LEFT JOIN sys.schemas s ON s.name=N'dbo'
 LEFT JOIN sys.tables t ON t.schema_id=s.schema_id AND t.name=r.TableName AND t.is_ms_shipped=0
 LEFT JOIN sys.columns c ON c.object_id=t.object_id AND c.name=r.ColumnName
), indexesReady AS (
 SELECT
 CAST(CASE WHEN EXISTS(
   SELECT 1 FROM sys.indexes i WHERE i.object_id=OBJECT_ID(N'dbo.TblBookingSlotClaim',N'U')
     AND i.is_unique=1 AND i.is_disabled=0 AND i.is_hypothetical=0 AND i.has_filter=0
     AND 2=(SELECT COUNT(*) FROM sys.index_columns k WHERE k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal>0)
     AND 2=(SELECT COUNT(*) FROM sys.index_columns k JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
       WHERE k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal>0 AND c.name IN(N'EmpID',N'AbsoluteSlotStartUtc'))
 ) THEN 1 ELSE 0 END AS bit) AS claimKeyReady,
 CAST(CASE WHEN EXISTS(
   SELECT 1 FROM sys.indexes i JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
     JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
   WHERE i.object_id=OBJECT_ID(N'dbo.TblPublicBookingRescheduleRequest',N'U')
     AND i.is_unique=1 AND i.is_disabled=0 AND i.is_hypothetical=0 AND i.has_filter=0
     AND k.key_ordinal=1 AND c.name=N'IdempotencyKey'
     AND NOT EXISTS(SELECT 1 FROM sys.index_columns extra WHERE extra.object_id=i.object_id AND extra.index_id=i.index_id AND extra.key_ordinal>1)
 ) THEN 1 ELSE 0 END AS bit) AS receiptKeyReady
), legacyState AS (
 SELECT CASE
     WHEN OBJECT_ID(N'dbo.TblEmpDayOff',N'U') IS NOT NULL
       AND NOT EXISTS(SELECT 1 FROM checked WHERE IsOptional=2 AND State<>N'OK') THEN N'present'
     WHEN OBJECT_ID(N'dbo.TblEmpDayOff') IS NULL
       AND (USER_NAME()=N'dbo' OR (
       HAS_PERMS_BY_NAME(DB_NAME(),N'DATABASE',N'VIEW DEFINITION')=1
       AND HAS_PERMS_BY_NAME(DB_NAME(),N'DATABASE',N'VIEW SECURITY DEFINITION')=1
       AND NOT EXISTS(SELECT 1 FROM sys.database_permissions p
          INNER JOIN sys.user_token tok ON tok.principal_id=p.grantee_principal_id
          WHERE p.state=N'D' AND p.permission_name IN(N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION',N'CONTROL',N'VIEW ANY DEFINITION'))
     )) THEN N'absent'
     ELSE N'invalid' END AS legacyDayOffState
)
SELECT
 CAST(CASE WHEN l.legacyDayOffState IN(N'present',N'absent') AND i.claimKeyReady=1 AND i.receiptKeyReady=1 AND NOT EXISTS(SELECT 1 FROM checked WHERE IsOptional=0 AND State<>N'OK') THEN 1 ELSE 0 END AS bit) AS ready,
 i.claimKeyReady,i.receiptKeyReady,l.legacyDayOffState,
 CAST(CASE WHEN NOT EXISTS(SELECT 1 FROM checked WHERE IsOptional=1 AND State<>N'OK') THEN 1 ELSE 0 END AS bit) AS exceptionalHoursReady,
 JSON_QUERY(COALESCE((SELECT TableName,ColumnName,State FROM checked WHERE IsOptional=0 AND State<>N'OK'
   ORDER BY TableName,ColumnName FOR JSON PATH),N'[]')) AS issues,
 JSON_QUERY(COALESCE((SELECT TableName,ColumnName,State FROM checked WHERE IsOptional=1 AND State<>N'OK'
   ORDER BY TableName,ColumnName FOR JSON PATH),N'[]')) AS exceptionalHoursIssues,
 JSON_QUERY(COALESCE((SELECT TableName,ColumnName,State FROM checked WHERE IsOptional=2 AND State<>N'OK' AND l.legacyDayOffState=N'invalid'
   ORDER BY TableName,ColumnName FOR JSON PATH),N'[]')) AS legacyDayOffIssues
FROM indexesReady i CROSS JOIN legacyState l FOR JSON PATH,WITHOUT_ARRAY_WRAPPER;
